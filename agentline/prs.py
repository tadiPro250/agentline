"""Pull requests waiting on your review: collect them, review them in one batch, then phone you.

Nothing is posted to GitHub until you approve it on the call.
"""
import json
import re
import subprocess
import time
from datetime import datetime
from pathlib import Path

from . import config, proto, tasks

FIELDS = "number,title,url,repository,author,updatedAt,isDraft"

REVIEW_PROMPT = """You're reviewing a batch of pull requests that are waiting on the user's review, so they can be \
handled in one sitting. The user is probably away from the computer; you'll brief them by phone at the end.

Pull requests:
{listing}

For each one:
1. Read it: `gh pr view <n> --repo <repo> --json title,body,author,files,commits,reviews,comments` and \
`gh pr diff <n> --repo <repo>`.
2. If a local clone is listed, check the PR out in a throwaway git worktree of that clone (never touch the user's \
main checkout or uncommitted work) and run the checks that matter for the files it touches, following the repo's \
CLAUDE.md / AGENTS.md / CONTRIBUTING.md. Remove the worktree when done.
3. Write a draft to {dir}/<repo-name>-<n>.md: a one-line summary, what it changes, problems found (file:line), \
what you ran and the results, a verdict (APPROVE, REQUEST_CHANGES or COMMENT), and under a "## Review body" heading \
the exact text you'd post.

During this phase do NOT post, approve, comment, merge or push anything on GitHub.

When every draft is written, write {dir}/SUMMARY.md, then phone the user with the call_user tool \
(user_requested=true). Say how many PRs you reviewed; then for each: number, author, one sentence, your verdict. \
Ask which reviews to post. Post (`gh pr review <n> --repo <repo> --approve|--request-changes|--comment \
--body-file <file with the review body>`) ONLY the ones they clearly approve; if anything they say is ambiguous, \
read it back and confirm before posting. Leave the rest as drafts and tell them the folder. Finish with \
phone_hang_up, then note in SUMMARY.md exactly what was posted."""


def _load():
    return proto.read_json(config.PRS_FILE, {"queue": {}, "reviewed": {}, "batches": [], "last_poll": 0})


def _save(state):
    proto.write_json(config.PRS_FILE, state)


def search(cfg):
    p = cfg["prs"]
    cmd = ["gh", "search", "prs", *p["query"].split(), "--state=open", "--json", FIELDS, "--limit", "100"]
    for repo in p["repos"]:
        cmd += ["--repo", repo]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip()[-300:])
    out = []
    for pr in json.loads(r.stdout or "[]"):
        if pr.get("isDraft"):
            continue
        repo = pr["repository"]["nameWithOwner"]
        out.append({"key": f"{repo}#{pr['number']}", "repo": repo, "number": pr["number"], "title": pr["title"],
                    "author": (pr.get("author") or {}).get("login", "?"), "url": pr["url"],
                    "updated": pr["updatedAt"]})
    return out


def _batch_running(state):
    live = {t["id"]: t["state"] for t in tasks._load() if t.get("kind") == "prs"}
    return any(live.get(b.get("task")) in ("running", "blocked") for b in state["batches"][-3:])


def poll_and_maybe_batch(cfg):
    """Refresh the queue from GitHub and start a batch if it's time. Returns True if anything changed."""
    state = _load()
    now = time.time()
    try:
        found = search(cfg)
    except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired):
        return False
    before = json.dumps(state["queue"], sort_keys=True)
    current = {pr["key"]: pr for pr in found}
    for key, pr in current.items():
        if state["reviewed"].get(key) == pr["updated"]:
            continue                                   # already reviewed this version
        pr["first_seen"] = state["queue"].get(key, {}).get("first_seen", now)
        state["queue"][key] = pr
    for key in list(state["queue"]):
        if key not in current:                         # closed, merged, or no longer asking you
            del state["queue"][key]
    last, state["last_poll"] = state.get("last_poll", 0), now
    changed = json.dumps(state["queue"], sort_keys=True) != before
    _save(state)
    reason = _trigger(cfg, state, last, now)
    if reason and not _batch_running(state):
        start_batch(cfg, reason)
        return True
    return changed


def _trigger(cfg, state, last, now):
    q = state["queue"]
    p = cfg["prs"]
    if not q:
        return None
    if len(q) >= p["batch_min"]:
        return f"{len(q)} waiting"
    oldest = min(pr["first_seen"] for pr in q.values())
    if now - oldest >= p["batch_max_wait_hours"] * 3600:
        return "one has waited a while"
    for hhmm in p["batch_times"]:
        h, m = map(int, hhmm.split(":"))
        t = datetime.fromtimestamp(now).replace(hour=h, minute=m, second=0).timestamp()
        if last < t <= now:
            return f"scheduled {hhmm} batch"
    return None


def local_clone(cfg, repo):
    if repo in cfg["prs"]["local_paths"]:
        return str(Path(cfg["prs"]["local_paths"][repo]).expanduser())
    name = repo.split("/")[-1].lower()
    for pname, path in tasks.discover_projects(cfg).items():
        gitcfg = Path(path) / ".git" / "config"
        try:
            text = gitcfg.read_text().lower()
        except OSError:
            continue
        if re.search(rf"github\.com[:/]{re.escape(repo.lower())}(\.git)?\s", text) or pname.lower() == name:
            return path
    return None


def start_batch(cfg, reason="requested"):
    """Launch one background review session for everything queued. Returns a sentence to say/show."""
    state = _load()
    if _batch_running(state):
        return "A review batch is already running; I'll call you when it's done."
    if not state["queue"]:
        try:
            found = search(cfg)
            for pr in found:
                if state["reviewed"].get(pr["key"]) != pr["updated"]:
                    pr["first_seen"] = time.time()
                    state["queue"][pr["key"]] = pr
        except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired):
            pass
    prs = sorted(state["queue"].values(), key=lambda p: (p["repo"], p["number"]))
    if not prs:
        _save(state)
        return "No pull requests are waiting for your review right now."
    batch_id = time.strftime("%Y%m%d-%H%M")
    out_dir = config.REVIEWS_DIR / batch_id
    out_dir.mkdir(parents=True, exist_ok=True)
    clones = {pr["repo"]: local_clone(cfg, pr["repo"]) for pr in prs}
    listing = "\n".join(
        f"- {pr['repo']}#{pr['number']} \"{pr['title']}\" by {pr['author']} ({pr['url']})"
        f" — local clone: {clones[pr['repo']] or 'none, review from the diff only'}" for pr in prs)
    home = next((c for c in clones.values() if c), str(Path.home()))
    task = tasks.launch(cfg, f"review {len(prs)} pull requests", Path(home).name, home,
                        prompt=REVIEW_PROMPT.format(listing=listing, dir=out_dir), kind="prs",
                        name=f"☎ PR batch: {len(prs)} reviews")
    for pr in prs:
        state["reviewed"][pr["key"]] = pr["updated"]
    state["queue"] = {}
    state["batches"].append({"id": batch_id, "task": task.get("id"), "reason": reason, "started": time.time(),
                             "prs": [pr["key"] for pr in prs], "dir": str(out_dir)})
    state["batches"] = state["batches"][-30:]
    _save(state)
    n = len(prs)
    return f"Okay, I'm reviewing {n} pull request{'s' if n != 1 else ''} now. I'll call you when they're ready."


def summary(cfg):
    state = _load()
    q = sorted(state["queue"].values(), key=lambda p: p["first_seen"])
    return {
        "enabled": cfg["prs"]["enabled"], "queued": len(q),
        "items": [{"key": p["key"], "title": p["title"], "author": p["author"]} for p in q[:10]],
        "batch_running": _batch_running(state),
        "rule": f"reviews start at {cfg['prs']['batch_min']} waiting, after {cfg['prs']['batch_max_wait_hours']} h, "
                f"or at {', '.join(cfg['prs']['batch_times'])}",
    }


def spoken_queue(cfg):
    s = summary(cfg)
    if s["batch_running"]:
        return "A review batch is running right now."
    if not s["queued"]:
        return "No pull requests are waiting for you."
    return f"{s['queued']} pull request{'s are' if s['queued'] != 1 else ' is'} waiting for your review."
