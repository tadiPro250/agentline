"""Results Claude saves for you: look-ups, summaries, lists. They show up in the app's Saved tab.

Each note is also written as a Markdown file in ~/.agentline/notes/, so you can open it on the computer.
"""
import re
import secrets
import time

from . import config, proto

NOTES_DIR = config.HOME / "notes"
MAX_BODY = 60_000


def _load():
    return proto.read_json(config.NOTES_FILE, [])


def _slug(title):
    return (re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-") or "note")[:48]


def add(title, body, source="call"):
    title = (title or "").strip()[:120] or "Saved result"
    body = (body or "").strip()[:MAX_BODY]
    note = {"id": secrets.token_hex(4), "title": title, "body": body, "source": source, "at": time.time()}
    NOTES_DIR.mkdir(parents=True, exist_ok=True)
    path = NOTES_DIR / f"{time.strftime('%Y-%m-%d')}-{_slug(title)}-{note['id']}.md"
    path.write_text(f"# {title}\n\n{body}\n")
    note["file"] = str(path)
    notes = _load()
    notes.append(note)
    proto.write_json(config.NOTES_FILE, notes[-200:])
    return note


def delete(note_id):
    notes = _load()
    keep = [n for n in notes if n["id"] != note_id]
    for n in notes:
        if n["id"] == note_id and n.get("file"):
            try:
                from pathlib import Path
                Path(n["file"]).unlink(missing_ok=True)
            except OSError:
                pass
    proto.write_json(config.NOTES_FILE, keep)
    return len(keep) != len(notes)


def recent(n=25, body_limit=8000):
    """Newest first, trimmed for the phone."""
    return [{"id": x["id"], "title": x["title"], "body": x["body"][:body_limit], "source": x.get("source", ""),
             "at": x["at"]} for x in reversed(_load()[-n:])]


def titles(n=8):
    return [x["title"] for x in reversed(_load()[-n:])]
