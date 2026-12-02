"""Stand-in for the `codex` and `gemini` CLIs in the end-to-end test.

Run as `fake_agent.py codex ...` or `fake_agent.py gemini ...`. It reads the prompt from stdin, logs how it was
called, and answers the way the real tool does: Codex writes its final message to the -o file, Gemini prints a
{"response": ...} object. Jobs (Codex with -C, Gemini without -o json) write a short summary.
"""
import json
import os
import sys
import time

kind, args = sys.argv[1], sys.argv[2:]
prompt = sys.stdin.read()
home = os.environ["AGENTLINE_HOME"]
with open(os.path.join(home, f"{kind}-runs.jsonl"), "a") as f:
    f.write(json.dumps({"args": args, "cwd": os.getcwd(), "prompt": prompt[-4000:],
                        "env": os.environ.get("AGENTLINE_ASSISTANT"), "job": os.environ.get("AGENTLINE_JOB")}) + "\n")


def arg(flag):
    return args[args.index(flag) + 1] if flag in args else None


is_job = ("-C" in args) if kind == "codex" else ("json" not in args)
if is_job:
    time.sleep(1)
    summary = "Added the wiring section to the README and pushed a branch."
    if kind == "codex":
        open(arg("-o"), "w").write(summary)
        print("…working…")
    else:
        print(summary)
    sys.exit(0)

if "Find it now" in " ".join(args) or "web_search" in " ".join(args):
    reply = {"say": "It'll be sunny tomorrow.", "title": "Weather", "details": "Sunny, 24 °C."}
else:
    reply = {"say": f"Hello from {kind}, the line works.", "action": "none"}
if kind == "codex":
    schema = json.load(open(arg("--output-schema")))
    assert schema.get("additionalProperties") is False and set(schema["required"]) == set(schema["properties"])
    reply = {k: reply.get(k, "" if schema["properties"][k].get("type") == "string" else False)
             for k in schema["properties"]}
    open(arg("-o"), "w").write(json.dumps(reply))
else:
    print(json.dumps({"response": "Sure! Here you go:\n```json\n" + json.dumps(reply) + "\n```", "stats": {}}))
