"""When you call your agent: ask for anything.

It answers questions, looks things up while you wait, saves results to your phone, hands bigger jobs to a
background run of your agent (which calls you back), and switches away mode, all in plain conversation.
If the agent can't hold the conversation itself (not set up, or failing), a simpler built-in flow takes over:
say what you want done, confirm, and it starts as a background job.
"""
import asyncio
import random
import re
from pathlib import Path

from . import agents, brain, config, notes, prs, tasks

YES = re.compile(r"\b(yes|yeah|yep|yup|sure|go ahead|go for it|do it|start|okay|ok|correct|right|please|sounds good)\b", re.I)
NO = re.compile(r"\b(no|nope|cancel|never ?mind|stop|wait|don't|do not|not that)\b", re.I)
BYE = re.compile(r"^\W*(no|nope|nothing|that'?s (it|all)|that is (it|all)|bye|goodbye|no thanks?|i'?m good|all good|"
                 r"nothing else|that'?ll be all)\b", re.I)

GREETINGS = ["Hey, it's {agent}. What can I do for you?", "Hi, {agent} here. What's up?",
             "Hey! It's {agent}. What do you need?"]
HOLD = ["One sec.", "Hmm, give me a moment.", "Let me think.", "Just a second."]
STILL = ["Still on it.", "Bear with me, nearly there.", "Still looking, almost done."]


def quick_bye(text):
    """A plain goodbye doesn't need a round trip to the model."""
    return len(text.split()) <= 5 and bool(BYE.search(text)) and not re.search(r"\b(and|but|also|wait)\b", text, re.I)


async def _with_hold(d, call, coro, first=3.5, later=(18.0, 45.0), lines=None):
    """Run `coro`; if it's slow, fill the silence the way a person would."""
    task = asyncio.ensure_future(coro)
    try:
        for i, wait in enumerate((first, *later)):
            done, _ = await asyncio.wait({task}, timeout=wait)
            if done:
                return task.result()
            await d.say(call, random.choice((lines or HOLD) if i == 0 else STILL), listen=False)
            await d.phase(call, "thinking")
        return await task
    finally:
        if not task.done():
            task.cancel()


async def converse(d, call, intent=None):
    if not brain.available(d.cfg):
        return await converse_basic(d, call)
    a = brain.Assistant(d.cfg)

    async def say(text, listen=True):
        a.said(text)
        return await d.say(call, text, listen)

    heard = await say(random.choice(GREETINGS).format(agent=agents.name(d.cfg)))
    misses = 0
    for _ in range(60):
        if not heard:
            misses += 1
            if misses >= 2 or call.ended.is_set():
                return await d.hangup(call, "I'll let you go. Call me anytime. Bye!")
            heard = await say("Sorry, I didn't catch that. Could you say it again?")
            continue
        misses = 0
        if quick_bye(heard):
            return await d.hangup(call, random.choice(["Talk soon. Bye!", "Okay, bye for now!", "Anytime. Bye!"]))
        a.heard(heard)
        try:
            r = await _with_hold(d, call, a.turn())
        except (brain.BrainError, asyncio.TimeoutError, OSError) as e:
            from .daemon import log
            log("assistant turn failed:", repr(e))
            await say("Sorry, I'm having trouble thinking right now. Let me take this the simple way.", listen=False)
            return await converse_basic(d, call, first=heard)
        heard = await _act(d, call, a, say, r)
        if heard is False:          # hung up
            return
    await d.hangup(call, "That's plenty for one call. Talk soon. Bye!")


async def _act(d, call, a, say, r):
    """Carry out one reply. Returns what the caller said next, or False if the call is over."""
    act, text = r["action"], r["say"].strip()
    if act == "hangup":
        a.said(text)
        await d.hangup(call, text)
        return False
    if act == "lookup":
        await say(text, listen=False)
        await d.phase(call, "thinking")
        try:
            found = await _with_hold(d, call, a.research(r.get("lookup") or text), first=16.0, later=(45.0, 90.0),
                                     lines=STILL)
        except (brain.BrainError, asyncio.TimeoutError, OSError):
            return await say("Sorry, I couldn't find that just now. Want me to keep digging as a background job and "
                             "call you back?")
        answer = found["say"].strip()
        if r.get("keep"):
            notes.add(found.get("title") or r.get("lookup", "")[:80], found.get("details") or answer, "call")
            await d.push_state()
            answer += " I've saved the details to your phone."
        return await say(answer)
    if act == "task":
        request = (r.get("task") or "").strip() or text
        project = (r.get("project") or "").strip()
        job = await _with_hold(d, call, asyncio.to_thread(start_job, d.cfg, request, r.get("task_title"), project))
        await d.push_state()
        if job["state"] == "failed":
            return await say("Hmm, I couldn't start that job on the computer. It's in the log there. Anything else?")
        return await say(text)
    if act == "save":
        notes.add(r.get("note_title") or "Note", r.get("note_body") or text, "call")
        await d.push_state()
        return await say(text)
    if act == "prs":
        if not d.cfg["prs"].get("enabled"):
            return await say("Pull request reviews aren't turned on for this computer. You can switch them on in the app's "
                             "settings. Anything else?")
        msg = await asyncio.to_thread(prs.start_batch, d.cfg, "you asked on a call")
        await d.push_state()
        return await say(msg + " Anything else?")
    if act in ("away_on", "away_off"):
        config.set_away(act == "away_on")
        await d.push_state()
    return await say(text)


def start_job(cfg, request, title=None, project=""):
    """Hand a job to a background run of your agent: in the named project, or the general workspace."""
    projects = tasks.discover_projects(cfg)
    found = tasks.match_project(project, projects) if project else None
    if found:
        name, path = found
        return tasks.launch(cfg, request, name, path, name=title and f"☎ {title}"[:60])
    work = Path(cfg["workspace"]).expanduser()
    work.mkdir(parents=True, exist_ok=True)
    return tasks.launch(cfg, request, "", str(work), name=title and f"☎ {title}"[:60], general=True)


# ---------------- the simple flow (when the agent can't hold the conversation) ----------------
def classify(text, cfg=None):
    t = text.lower()
    words = len(t.split())
    if words <= 6 and BYE.search(t):
        return "bye"
    if (cfg is None or cfg["prs"].get("enabled")) and words <= 14 \
            and re.search(r"\b(pull requests?|p\.? ?r'?s?|reviews?)\b", t) \
            and re.search(r"\b(review|check|look|go through|handle)\b", t):
        return "prs"
    if re.search(r"\b(status|what are you (working on|doing)|how('?s| is| are) (it|things|the tasks?|my tasks?|the jobs?) "
                 r"going|progress)\b", t) and words <= 12:
        return "status"
    if re.search(r"\baway mode\b", t):
        return "away_off" if re.search(r"\b(off|disable|stop)\b", t) else "away_on"
    return "task"


async def converse_basic(d, call, first=None):
    say = lambda text, listen=True: d.say(call, text, listen)
    heard = first or await say(f"Hi, it's {agents.name(d.cfg)}. What can I do for you?")
    if not heard:
        heard = await say("Sorry, I didn't catch that. What can I do for you?")
    for _ in range(6):
        if not heard:
            return await d.hangup(call, "I'll be here when you need me. Bye.")
        kind = classify(heard, d.cfg)
        if kind == "bye":
            return await d.hangup(call, "Talk soon. Bye.")
        if kind == "prs":
            msg = await asyncio.to_thread(prs.start_batch, d.cfg, "you asked on a call")
            await d.push_state()
            heard = await say(msg + " Anything else?")
        elif kind == "status":
            summary = tasks.spoken_status() + (" " + prs.spoken_queue(d.cfg) if d.cfg["prs"].get("enabled") else "")
            heard = await say(summary + " Anything else?")
        elif kind in ("away_on", "away_off"):
            config.set_away(kind == "away_on")
            await d.push_state()
            heard = await say(("Away mode is on. I'll call you when I need you." if kind == "away_on"
                               else "Away mode is off. I'll only call if you ask me to.") + " Anything else?")
        else:
            heard = await _basic_task(d, call, say, heard)
    await d.hangup(call, "Okay, that's plenty for now. Bye.")


async def _basic_task(d, call, say, text):
    projects = tasks.discover_projects(d.cfg)
    found = tasks.match_project(text, projects)
    where = f"for {re.sub(r'[-_]+', ' ', found[0])}" if found else "on your computer"
    for _ in range(2):
        text = text.strip().rstrip(".!?")
        answer = await say(f"Okay, {where}: {text}. Should I start?")
        if answer and YES.search(answer) and not NO.search(answer):
            job = await asyncio.to_thread(start_job, d.cfg, text, None, found[0] if found else "")
            await d.push_state()
            if job["state"] == "failed":
                return await say("Hmm, I couldn't start that job. It's logged on the computer. Anything else?")
            return await say("On it. I'll call you when it's done, or if I need you. Anything else?")
        if answer and len(answer.split()) > 4 and not YES.search(answer):
            text = answer                       # they restated it
            found = tasks.match_project(text, projects) or found
            continue
        return await say("Okay, I won't start that. Anything else?")
    return await say("Let's leave that one for now. Anything else?")
