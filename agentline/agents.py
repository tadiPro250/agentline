"""Which AI agent picks up the phone.

AgentLine doesn't ship a model. It drives the coding agent you already use, through that agent's own
command-line tool and your own login: no API keys. It does three things with it:

  talk      one quick, tool-free turn of the phone conversation; the reply is a small JSON object
  research  a read-only look-up while you wait (web search, files on the computer)
  job       a long background job you handed off on a call; it phones you back through the MCP tools

Presets cover Claude Code, Codex and Gemini CLI. Anything else works through "custom": give the three command
lines in config.json (see README, "Bring your own agent"), then check them with `agentline doctor`.

Command templates are lists of arguments. These placeholders are filled in:
  {bin} the agent's executable   {model} the model for this step ("" = the agent's default)
  {schema_file} JSON Schema of the reply   {out_file} where the agent may write its final message
  {cwd} the working folder        {title} a short job title
The prompt always arrives on stdin. Arguments that end up empty after filling in are dropped, and a "-m" or
"--model" followed by an empty model is dropped too.
"""
import asyncio
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path

PRESETS = {
    "claude": {
        "name": "Claude",
        "bin": "claude",
        "talk_model": "haiku",
        "research_model": "haiku",
        # Claude Code is driven natively (agents._claude_run / tasks): structured output, tool allow-lists, and
        # `claude --bg` jobs you can attach to. Templates are only used if you override them.
        "talk_cmd": None, "research_cmd": None, "job_cmd": None,
        "job_permission": "auto",
    },
    "codex": {
        "name": "Codex",
        "bin": "codex",
        "talk_model": "", "research_model": "",
        "talk_cmd": ["{bin}", "exec", "--skip-git-repo-check", "--ephemeral", "--sandbox", "read-only",
                     "-m", "{model}", "--output-schema", "{schema_file}", "-o", "{out_file}", "-"],
        "research_cmd": ["{bin}", "exec", "--skip-git-repo-check", "--ephemeral", "--sandbox", "read-only",
                         "-c", 'web_search="live"', "-m", "{model}", "--output-schema", "{schema_file}",
                         "-o", "{out_file}", "-"],
        "job_cmd": ["{bin}", "exec", "--skip-git-repo-check", "--sandbox", "workspace-write", "-C", "{cwd}",
                    "-o", "{out_file}", "-"],
        "strict_schema": True,          # OpenAI structured output: every property required, no extras
    },
    "gemini": {
        "name": "Gemini",
        "bin": "gemini",
        "talk_model": "flash", "research_model": "flash",
        "talk_cmd": ["{bin}", "-o", "json", "-m", "{model}", "-p", "Reply now, as described above."],
        "research_cmd": ["{bin}", "-o", "json", "-m", "{model}", "-p", "Find it now and reply as described above."],
        "job_cmd": ["{bin}", "-o", "text", "--approval-mode", "auto_edit", "-p", "Do the job described above."],
    },
    "custom": {
        "name": "Assistant",
        "bin": "",
        "talk_model": "", "research_model": "",
        "talk_cmd": None, "research_cmd": None, "job_cmd": None,
    },
}

JSON_ONLY = ("\n\nReply with ONLY one JSON object (no prose, no code fences) that matches this JSON Schema:\n{schema}")


class AgentError(Exception):
    pass


def settings(cfg):
    """The agent settings with the preset's defaults filled in."""
    a = dict(cfg.get("agent") or {})
    preset = a.get("preset") or "claude"
    base = PRESETS.get(preset, PRESETS["custom"])
    out = dict(base)
    out.update({k: v for k, v in a.items() if v not in (None, "")})   # unset/empty = the preset's default
    out["preset"] = preset
    out["name"] = a.get("name") or base["name"]
    out["bin"] = resolve_bin(a.get("bin") or base.get("bin") or "")
    return out


def resolve_bin(name):
    if not name:
        return ""
    if "/" in name:
        return os.path.expanduser(name)
    found = shutil.which(name)
    if found:
        return found
    for d in (Path.home() / ".local" / "bin", Path("/opt/homebrew/bin"), Path("/usr/local/bin"),
              Path.home() / ".npm-global" / "bin", Path.home() / ".bun" / "bin"):
        if (d / name).exists():
            return str(d / name)
    return name


def name(cfg):
    return settings(cfg)["name"]


def available(cfg):
    s = settings(cfg)
    if not (cfg.get("assistant") or {}).get("enabled", True):
        return False
    if s["preset"] != "claude" and not s.get("talk_cmd"):
        return False
    return bool(s["bin"]) and Path(s["bin"]).exists()


def can_run_jobs(cfg):
    s = settings(cfg)
    return bool(s["bin"]) and Path(s["bin"]).exists() and (s["preset"] == "claude" or bool(s.get("job_cmd")))


# ---------------------------------------------------------------- templates
PLACEHOLDER = re.compile(r"\{(bin|model|schema_file|out_file|cwd|title)\}")


def fill(template, **values):
    out = []
    for arg in template:
        v = PLACEHOLDER.sub(lambda m: str(values.get(m.group(1), "")), arg)   # other braces stay as written
        if v == "" and arg != "":
            if out and out[-1] in ("-m", "--model"):
                out.pop()
            continue
        out.append(v)
    return out


def strict(schema):
    """OpenAI-style strict JSON Schema: every property required, no additional properties."""
    s = json.loads(json.dumps(schema))
    if s.get("type") == "object":
        s["required"] = list(s.get("properties", {}))
        s["additionalProperties"] = False
    return s


def extract_json(text):
    """The reply object from whatever the agent printed: plain JSON, a wrapper, or JSON inside prose/fences."""
    text = (text or "").strip()
    if not text:
        return None
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    if isinstance(data, dict):
        for k in ("structured_output", "response", "result", "output", "text", "message"):
            inner = data.get(k)
            if isinstance(inner, dict) and "say" in inner:
                return inner
            if isinstance(inner, str) and inner.strip():
                got = extract_json(inner)
                if got:
                    return got
        if "say" in data:
            return data
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    if fence:
        try:
            return json.loads(fence.group(1))
        except ValueError:
            pass
    start = text.find("{")
    while start != -1:                              # first balanced {...} that parses
        depth, i, in_str, esc = 0, start, False, False
        while i < len(text):
            c = text[i]
            if in_str:
                esc = (c == "\\" and not esc)
                if c == '"' and not esc:
                    in_str = False
            elif c == '"':
                in_str = True
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    try:
                        obj = json.loads(text[start:i + 1])
                        if isinstance(obj, dict):
                            return obj
                    except ValueError:
                        pass
                    break
            i += 1
        start = text.find("{", start + 1)
    return None


# ---------------------------------------------------------------- talk / research
async def _proc(cmd, stdin_text, cwd, env, timeout):
    proc = await asyncio.create_subprocess_exec(*cmd, cwd=cwd, env=env, stdin=asyncio.subprocess.PIPE,
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(stdin_text.encode()), timeout)
    except (asyncio.TimeoutError, asyncio.CancelledError):
        proc.kill()
        await proc.wait()
        raise
    return proc.returncode, out.decode(errors="replace"), err.decode(errors="replace")


def _env():
    return dict(os.environ, AGENTLINE_ASSISTANT="1")     # hooks see this and never ring from inside a call


async def _claude_run(cfg, s, system, prompt, schema, model, tools, timeout, add_home):
    """Claude Code, natively: structured output, no MCP servers/hooks/plugins, exact tool allow-list."""
    work = Path(cfg["workspace"]).expanduser()
    work.mkdir(parents=True, exist_ok=True)
    cmd = [s["bin"], "-p", "--model", model, "--output-format", "json",
           "--json-schema", json.dumps(schema), "--system-prompt", system,
           "--setting-sources", "project", "--strict-mcp-config", "--no-session-persistence"]
    cmd += ["--allowedTools", ",".join(tools)] if tools else ["--tools", ""]
    if add_home:
        cmd += ["--add-dir", str(Path.home())]
    cmd += ["--", prompt]
    proc = await asyncio.create_subprocess_exec(*cmd, cwd=str(work), env=_env(), stdin=asyncio.subprocess.DEVNULL,
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except (asyncio.TimeoutError, asyncio.CancelledError):
        proc.kill()
        await proc.wait()
        raise
    result = extract_json(out.decode(errors="replace"))
    if result is None:
        raise AgentError(f"claude exited {proc.returncode}: {(err or out).decode(errors='replace')[-300:]}")
    return result


async def run_structured(cfg, step, system, prompt, schema, tools=None, timeout=60, add_home=False):
    """One turn: system + prompt in, a dict matching `schema` out. step is "talk" or "research"."""
    s = settings(cfg)
    model = s.get(f"{step}_model") or ""
    template = s.get(f"{step}_cmd")
    if s["preset"] == "claude" and not template:
        result = await _claude_run(cfg, s, system, prompt, schema, model or "haiku", tools, timeout, add_home)
    else:
        if not template:
            raise AgentError(f"no {step}_cmd set for agent '{s['preset']}' (see README: Bring your own agent)")
        work = Path(cfg["workspace"]).expanduser()
        work.mkdir(parents=True, exist_ok=True)
        sch = strict(schema) if s.get("strict_schema") else schema
        with tempfile.TemporaryDirectory(prefix="agentline-") as tmp:
            schema_file, out_file = Path(tmp) / "schema.json", Path(tmp) / "out.txt"
            schema_file.write_text(json.dumps(sch))
            cmd = fill(template, bin=s["bin"], model=model, schema_file=str(schema_file), out_file=str(out_file),
                       cwd=str(work), title="")
            stdin = f"{system}\n\n---\n\n{prompt}" + JSON_ONLY.format(schema=json.dumps(schema))
            code, out, err = await _proc(cmd, stdin, str(work), _env(), timeout)
            text = out_file.read_text(errors="replace") if out_file.exists() and out_file.stat().st_size else out
        result = extract_json(text)
        if result is None:
            raise AgentError(f"{Path(s['bin']).name} exited {code} without a JSON reply: {(err or out)[-300:]}")
    if not isinstance(result, dict) or not str(result.get("say", "")).strip():
        raise AgentError(f"empty reply: {result!r}"[:200])
    return result


# ---------------------------------------------------------------- background jobs (non-Claude presets)
def _jobs_dir():
    from . import config
    d = config.HOME / "jobs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def start_job(cfg, prompt, cwd, title, job_id):
    """Start a detached job: `<job_cmd> < prompt`, output in ~/.agentline/jobs/<id>.log, exit code in <id>.rc.
    It survives daemon restarts; refresh_job() notices when it ends."""
    s = settings(cfg)
    if not s.get("job_cmd"):
        raise AgentError(f"no job_cmd set for agent '{s['preset']}'")
    d = _jobs_dir()
    prompt_file, out_file = d / f"{job_id}.prompt", d / f"{job_id}.out"
    log_file, rc_file = d / f"{job_id}.log", d / f"{job_id}.rc"
    prompt_file.write_text(prompt)
    cmd = fill(s["job_cmd"], bin=s["bin"], model=s.get("job_model") or "", schema_file="", out_file=str(out_file),
               cwd=cwd, title=title)
    wrapper = '"$@" < "$AL_PROMPT" > "$AL_LOG" 2>&1; echo $? > "$AL_RC"'
    env = dict(os.environ, AL_PROMPT=str(prompt_file), AL_LOG=str(log_file), AL_RC=str(rc_file),
               AGENTLINE_JOB=job_id)
    p = subprocess.Popen(["/bin/sh", "-c", wrapper, "agentline-job", *cmd], cwd=cwd, env=env,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    return p.pid


def job_state(job_id, pid):
    """running | done | failed, and the job's final message (if any)."""
    d = _jobs_dir()
    rc_file = d / f"{job_id}.rc"
    if rc_file.exists():
        rc = rc_file.read_text().strip()
        out = d / f"{job_id}.out"
        final = out.read_text(errors="replace") if out.exists() else ""
        if not final.strip():
            log = d / f"{job_id}.log"
            final = log.read_text(errors="replace")[-3000:] if log.exists() else ""
        return ("done" if rc == "0" else "failed"), final.strip()
    if pid:
        try:
            os.kill(int(pid), 0)
            return "running", ""
        except (OSError, ValueError):
            return "failed", "The job stopped without finishing (the computer may have restarted)."
    return "running", ""


def stop_job(pid):
    try:
        os.killpg(int(pid), signal.SIGTERM)
        return True
    except (OSError, ValueError):
        return False


# ---------------------------------------------------------------- doctor
async def selftest(cfg):
    """One real talk turn, to prove the agent's command works. Returns (ok, seconds, detail)."""
    schema = {"type": "object", "properties": {"say": {"type": "string"}, "action": {"type": "string",
              "enum": ["none"]}}, "required": ["say", "action"]}
    t = time.time()
    try:
        r = await run_structured(cfg, "talk", "You are a phone assistant running a quick self-test.",
                                 'Say "hello, the line works" in "say", and set action to "none".', schema,
                                 timeout=120)
        return True, time.time() - t, r.get("say", "")
    except (AgentError, asyncio.TimeoutError, OSError) as e:
        return False, time.time() - t, str(e) or type(e).__name__
