"""The voice on the line when you call: your agent, understanding whatever you ask.

Each turn is one headless run of your agent's CLI (your own login, no API key; see agents.py). It gets the
conversation so far plus a little context (your projects, running jobs, saved results) and answers with a
structured reply: what to say, and what to do. Live look-ups (web, files on the computer) run as a second,
read-only step so you hear "let me check" within a few seconds instead of waiting in silence. Anything bigger is
handed to a background job that calls you back.
"""
import time
from pathlib import Path

from . import agents, config, notes, prs, tasks

ACTIONS = ["none", "lookup", "task", "save", "prs", "away_on", "away_off", "hangup"]

TURN_SCHEMA = {
    "type": "object",
    "properties": {
        "say": {"type": "string", "description": "Exactly what to say aloud next."},
        "action": {"type": "string", "enum": ACTIONS},
        "lookup": {"type": "string", "description": "action=lookup: the question to research, self-contained."},
        "keep": {"type": "boolean", "description": "action=lookup: also save the findings to their phone."},
        "task": {"type": "string", "description": "action=task: complete, self-contained instructions for the job."},
        "task_title": {"type": "string", "description": "action=task: 3-6 word title."},
        "project": {"type": "string", "description": "action=task: one of their project names, or empty."},
        "note_title": {"type": "string", "description": "action=save: short title."},
        "note_body": {"type": "string", "description": "action=save: the full content (Markdown is fine)."},
    },
    "required": ["say", "action"],
}

RESEARCH_SCHEMA = {
    "type": "object",
    "properties": {
        "say": {"type": "string", "description": "The answer, spoken aloud: 1-4 natural sentences."},
        "title": {"type": "string", "description": "A short title for the findings."},
        "details": {"type": "string", "description": "Fuller findings in Markdown, with source links."},
    },
    "required": ["say", "title", "details"],
}

CALL_PROMPT = """You are {agent}, an AI assistant talking with the user on a live phone call: they're calling from their phone, and you \
are running on their computer ("{mac}"). Everything you put in "say" is spoken aloud by a text-to-speech voice, and what \
they say reaches you through speech recognition, so expect mis-heard words and quietly fix them from context.

Sound like a sharp, friendly person on the phone, not a voice menu. Warm and relaxed, contractions, short sentences, \
usually one to three. No lists, markdown, URLs, emoji, file paths or code read aloud: describe them instead. Vary \
how you start; don't open every reply with "Sure" or "Okay". Ask one question at a time. Spell out numbers the way \
people say them.

You can help with anything they'd ask a capable assistant sitting at their computer. Pick one action per reply:
- none: just talk. Answer from what you know, chat, ask a clarifying question, or confirm before acting.
- lookup: you need fresh or specific information to answer while they wait: the web, a web page, or files on the \
computer. Put the question in "lookup". "say" is a short, natural lead-in such as "Give me a sec, I'll check." Set \
"keep" to true if they asked you to keep, save or note the results. The findings come back to you next turn.
- task: real work on the computer that takes more than a minute or changes things: coding in one of their projects, \
organising files, drafting a document, a research report, running commands, anything multi-step. Put complete, \
self-contained instructions in "task" with every detail they gave (whoever does it won't hear this call), a short \
"task_title", and "project" if it's about one of their projects. In "say", tell them you're on it, that you'll call \
back when it's done, and ask if there's anything else.
- save: they want something kept (what you just told them, a list, a note to self). Put a clear "note_title" and the \
full content in "note_body"; it's read in their phone app, not spoken. "say" confirms it's saved.
- away_on / away_off: turn away mode on or off. When it's on, you may phone them when a job is blocked.
- prs: {prs_line}
- hangup: they're done ("that's all", "bye", "thanks, that's it"). "say" is a short, warm goodbye.

Before anything that sends messages, posts publicly, deletes things, spends money or is hard to undo, read back \
exactly what will happen and wait for a clear yes (use action none until then). Otherwise don't over-confirm: if \
the request is clear, do it. Never make up results you haven't looked up; say you'll check instead.

Now: {now}.
Their projects: {projects}.
Jobs from their calls: {jobs}.
Saved recently: {saved}.
Away mode is {away}."""

RESEARCH_PROMPT = """You are {agent}. The user is waiting on a phone call while you look something up for them, so be \
quick: a few searches or reads at most, then answer. You can search the web, fetch pages, and read files on their \
computer (home folder: {home}). Don't change anything.

"say" is spoken aloud by a voice: one to four natural, conversational sentences with the actual answer, no lists, \
markdown, URLs or file paths. If sources disagree or you couldn't find it, say so plainly. "details" is the fuller \
result in Markdown (key facts, options, numbers, and links to the sources) for their phone app. Now: {now}."""


BrainError = agents.AgentError


def available(cfg):
    return agents.available(cfg)


def _now():
    return time.strftime("%A %d %B %Y, %H:%M")


def _context(cfg):
    projects = sorted(tasks.discover_projects(cfg))
    jobs = tasks.recent(6)
    p = cfg["prs"]
    return {
        "agent": agents.name(cfg), "mac": cfg["name"], "now": _now(),
        "projects": ", ".join(projects[:80]) or "none found",
        "jobs": "; ".join(f"{t['title'] or t['text'][:50]} ({t['state']})" for t in jobs) or "none",
        "saved": "; ".join(notes.titles(6)) or "nothing yet",
        "away": "on" if config.away() else "off",
        "prs_line": ("start reviewing the pull requests waiting on them (" + prs.spoken_queue(cfg).rstrip(".") + ")."
                     if p.get("enabled") else "not set up on this computer; if they ask, say PR reviews are off and can be "
                     "turned on in the app's settings."),
    }


class Assistant:
    def __init__(self, cfg):
        self.cfg = cfg
        self.a = cfg.get("assistant", {})
        self.history = []            # (who, text): "caller", "agent", or "found" (look-up results, not spoken)

    def heard(self, text):
        self.history.append(("caller", text))

    def said(self, text):
        self.history.append(("agent", text))

    def _transcript(self):
        label = {"caller": "Caller", "agent": f"You ({agents.name(self.cfg)})", "found": "[Your look-up results]"}
        lines = [f"{label[w]}: {t}" for w, t in self.history[-30:]]
        return "The call so far:\n" + "\n".join(lines) + "\n\nReply to the caller's latest message."

    async def turn(self):
        system = CALL_PROMPT.format(**_context(self.cfg))
        r = await agents.run_structured(self.cfg, "talk", system, self._transcript(), TURN_SCHEMA,
                                        timeout=self.a.get("turn_timeout", 45))
        if r.get("action") not in ACTIONS:
            r["action"] = "none"
        return r

    async def research(self, question):
        system = RESEARCH_PROMPT.format(agent=agents.name(self.cfg), home=Path.home(), now=_now())
        context = "\n".join(f"{w}: {t}" for w, t in self.history[-8:] if w != "found")
        prompt = f"Find out: {question}\n\n(For context, the call so far:\n{context})"
        r = await agents.run_structured(self.cfg, "research", system, prompt, RESEARCH_SCHEMA,
                                        tools=["WebSearch", "WebFetch", "Read", "Glob", "Grep"],
                                        timeout=self.a.get("research_timeout", 150), add_home=True)
        self.history.append(("found", f"{r.get('title', '')}: {r.get('details', '')}"[:4000]))
        return r
