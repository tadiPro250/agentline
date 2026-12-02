"""Jobs you phone in. Each runs as a background job of your agent, which calls you back when it's done.

Claude Code: a normal background session (`claude --bg`): watch or take over with `claude agents` /
`claude attach <id>`. Other agents: a detached headless run (agents.start_job), output in ~/.agentline/jobs/.
"""
import json
import re
import secrets
import subprocess
import time
from pathlib import Path

from . import agents, config, proto

TASK_PROMPT = """The user asked for this on a phone call while away from the computer (it came through speech \
recognition, so names and numbers may be mis-heard):

{text}

{where}

Do it end to end. Make reasonable calls on small decisions yourself. Don't push to main/master, force-push, merge, \
deploy, send messages or email, post anything publicly, buy anything, or delete things beyond what the job needs, \
unless the request explicitly asked for it.

If the job produces something worth keeping (findings, a list, a summary, a draft), save it with the save_result \
tool so it shows up in their phone app's Saved tab; files can go wherever makes sense too.

When you're finished, phone the user with the call_user tool (user_requested=true): two or three spoken sentences \
on what you did, what's left, and anything they need to decide; ask if they want anything else, act on the answer, \
then end with phone_hang_up. If you get blocked on a decision only they can make, call them the same way and ask.

Finish with a short plain-text summary of what you did as your final message: it is saved to their phone if you \
didn't save anything yourself (and is all they get if the phone tools aren't available to you)."""

WHERE_PROJECT = ("Project: {project} ({path}). Follow the project's own instructions (AGENTS.md, CLAUDE.md, "
                 "GEMINI.md, CONTRIBUTING.md).")
WHERE_GENERAL = ("This isn't tied to one project. Your scratch folder is {path}; work anywhere in their home folder "
                 "({home}) that the job needs.")


def _norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def discover_projects(cfg):
    found = {}
    for root in cfg["project_roots"]:
        root = Path(root).expanduser()
        if not root.is_dir():
            continue
        for child in sorted(root.iterdir()):
            if child.name.startswith(".") or not (child / ".git").exists():
                continue
            found.setdefault(child.name, str(child))
    for name, path in cfg.get("projects", {}).items():
        found[name] = str(Path(path).expanduser())
    return found


def match_project(text, projects):
    """Best project named in `text` ('notes app' matches notesApp), or None."""
    said = _norm(text)
    best = None
    for name, path in projects.items():
        n = _norm(name)
        if len(n) >= 3 and n in said and (best is None or len(n) > len(_norm(best[0]))):
            best = (name, path)
    return best


def _load():
    return proto.read_json(config.TASKS_FILE, [])


def _save(tasks):
    proto.write_json(config.TASKS_FILE, tasks[-100:])


def launch(cfg, text, project, path, prompt=None, kind="task", name=None, general=False):
    """Start a background job with your agent. Returns the task record."""
    words = re.findall(r"[A-Za-z0-9]+", text)
    short = " ".join(words[:7])
    title = name or f"☎ {short}"[:60]
    where = (WHERE_GENERAL.format(path=path, home=Path.home()) if general
             else WHERE_PROJECT.format(project=project, path=path))
    prompt = prompt or TASK_PROMPT.format(text=text, where=where)
    s = agents.settings(cfg)
    task = {"kind": kind, "project": project, "path": path, "text": text, "title": title, "started": time.time(),
            "agent": s["preset"], "id": None, "pid": None, "state": "running", "error": None}
    if s["preset"] == "claude" and not s.get("job_cmd"):
        cmd = [s["bin"], "--bg", "--permission-mode", s.get("job_permission") or "auto", "-n", title]
        if general:
            cmd += ["--add-dir", str(Path.home())]
        elif (Path(path) / ".git").exists():
            cmd += ["-w", f"phone-{_norm(short)[:24]}-{secrets.token_hex(2)}"]
        cmd.append(prompt)
        try:
            r = subprocess.run(cmd, cwd=path, capture_output=True, text=True, timeout=120)
            m = re.search(r"\b([0-9a-f]{8})\b", r.stdout + r.stderr)
            task["id"] = m.group(1) if m else None
            if r.returncode != 0:
                task.update(state="failed", error=(r.stderr or r.stdout)[-300:])
        except (OSError, subprocess.SubprocessError) as e:
            task.update(state="failed", error=str(e))
    else:
        task["id"] = f"j{int(time.time())}{secrets.token_hex(2)}"
        try:
            task["pid"] = agents.start_job(cfg, prompt, path, title, task["id"])
        except (OSError, agents.AgentError) as e:
            task.update(state="failed", error=str(e))
    tasks = _load()
    tasks.append(task)
    _save(tasks)
    return task


def refresh(cfg):
    """Update job states. Returns (anything changed, jobs that just finished)."""
    tasks = _load()
    live = [t for t in tasks if t.get("id") and t["state"] in ("running", "blocked")]
    if not live:
        return False, []
    finished = []
    claude_jobs = [t for t in live if not t.get("pid")]
    sessions = {}
    if claude_jobs:
        try:
            bin_ = agents.resolve_bin("claude") if agents.settings(cfg)["preset"] != "claude" \
                else agents.settings(cfg)["bin"]
            r = subprocess.run([bin_, "agents", "--json", "--all"], capture_output=True, text=True, timeout=60)
            sessions = {s["id"]: s for s in json.loads(r.stdout or "[]")}
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass
    changed = False
    for t in live:
        if t.get("pid"):
            state, final = agents.job_state(t["id"], t["pid"])
            if state != "running":
                t["result"] = final[-4000:]
        else:
            s = sessions.get(t["id"])
            if not s:
                continue
            state = {"done": "done", "blocked": "blocked"}.get(s.get("state"), "running")
        if state != t["state"]:
            t["state"] = state
            t["updated"] = time.time()
            changed = True
            if state in ("done", "failed"):
                finished.append(t)
    if changed:
        _save(tasks)
    return changed, finished


def headless_running():
    return any(t.get("pid") and t["state"] == "running" for t in _load())


def stop(task_id):
    for t in _load():
        if t.get("id") == task_id and t.get("pid") and t["state"] == "running":
            return agents.stop_job(t["pid"])
    return False


def recent(n=10):
    return [{k: t.get(k) for k in ("id", "kind", "project", "text", "title", "started", "state")}
            for t in reversed(_load()[-n:])]


def _label(t):
    title = (t.get("title") or "").lstrip("☎ ").strip()
    return title or (f"{t['project']}: " if t.get("project") else "") + t["text"][:60]


def spoken_status():
    tasks = _load()
    running = [t for t in tasks if t["state"] == "running"]
    blocked = [t for t in tasks if t["state"] == "blocked"]
    done = [t for t in tasks if t["state"] == "done" and time.time() - t.get("updated", t["started"]) < 86400]
    if not (running or blocked or done):
        return "There's nothing running from your calls right now."
    parts = []
    if running:
        parts.append(f"{len(running)} running: " + "; ".join(_label(t) for t in running[-3:]))
    if blocked:
        parts.append(f"{len(blocked)} waiting on you: " + "; ".join(_label(t) for t in blocked[-3:]))
    if done:
        parts.append(f"{len(done)} finished today")
    return ". ".join(parts) + "."
