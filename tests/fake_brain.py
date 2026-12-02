"""Stand-in for `claude -p` in the end-to-end test: a scripted conversation partner.

It answers the way the real call brain would (structured JSON on stdout), keyed on words in the caller's latest
line, and logs every run so the test can check how it was invoked.
"""
import json
import os
import sys

args = sys.argv[1:]
prompt = args[-1]
log = os.path.join(os.environ["AGENTLINE_HOME"], "claude-p.jsonl")
with open(log, "a") as f:
    f.write(json.dumps({"args": args, "cwd": os.getcwd(), "env": os.environ.get("AGENTLINE_ASSISTANT")}) + "\n")


def reply(obj):
    print(json.dumps({"type": "result", "result": "", "structured_output": obj}))
    sys.exit(0)


if "--allowedTools" in args:          # the look-up step
    reply({"say": "Tomorrow in Testville it'll be sunny, about twenty four degrees, with no rain.",
           "title": "Testville weather tomorrow", "details": "**Sunny**, 24 °C, 0% rain.\n\nSource: [test](https://example.com)"})

last = [l for l in prompt.splitlines() if l.startswith("Caller:")][-1].lower()
if "fail please" in last:
    print("not json at all")
    sys.exit(1)
if "weather" in last:
    reply({"say": "Give me a sec, I'll check.", "action": "lookup", "keep": True,
           "lookup": "Weather in Testville tomorrow"})
if "wiring" in last:
    reply({"say": "On it. I'll add the wiring section and call you when it's done. Anything else?",
           "action": "task", "task": "In the garden-bot project, add a wiring section to the README.",
           "task_title": "Add README wiring section", "project": "garden-bot"})
if "downloads" in last:
    reply({"say": "Sure, I'll tidy your Downloads folder and call you back. Anything else?", "action": "task",
           "task": "Sort the loose files in ~/Downloads into subfolders by type.", "task_title": "Tidy Downloads",
           "project": ""})
if "pull request" in last:
    reply({"say": "Starting the reviews.", "action": "prs"})
if "remember" in last:
    reply({"say": "Saved it to your phone.", "action": "save", "note_title": "Parking spot",
           "note_body": "Level 3, bay 42."})
reply({"say": "Got it. Anything else?", "action": "none"})
