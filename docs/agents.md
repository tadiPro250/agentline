# Agents: presets and bringing your own

AgentLine doesn't ship a model. It drives the agent you already use, through that agent's own command-line
tool and your own login. There are two separate pieces:

1. **The phone tools** (MCP server `phone` + the AgentLine skill). Any agent you give them to can **call you**.
   Several agents can share one line: install with `--agent claude,codex,gemini`.
2. **The agent that answers** when *you* call. Exactly one is set, in `"agent"` in `~/.agentline/config.json`.
   It runs three kinds of steps:

| Step | When | What it must do |
|---|---|---|
| `talk` | every turn of a call | read a prompt on stdin, reply with one small JSON object (`say`, `action`, …), fast and tool-free |
| `research` | "look it up while I wait" | the same, but may search the web and read files, read-only |
| `job` | "go do this, call me back" | a long run in a project folder with write access; it calls you back with the phone tools |

## Presets

```sh
agentline agent                    # what's set now
agentline agent set codex          # claude | codex | gemini | custom
agentline agent name "Jarvis"      # what it calls itself on the phone
agentline agent test               # one real test turn, with timing
```

| Preset | talk / research | job | Notes |
|---|---|---|---|
| `claude` | `claude -p --json-schema … --tools ""` (look-ups allow WebSearch, WebFetch, Read) | `claude --bg --permission-mode auto` | Default models: `haiku` for talk and look-ups. Jobs show up in `claude agents`. |
| `codex` | `codex exec --sandbox read-only --output-schema … -o …` (look-ups add `-c web_search="live"`) | `codex exec --sandbox workspace-write -C <project>` | Uses your default Codex model unless `talk_model` is set. |
| `gemini` | `gemini -o json -m flash -p …` | `gemini --approval-mode auto_edit -p …` | Jobs can edit files; shell commands that need approval are refused in headless mode. Set `yolo` yourself if you want that. |
| `custom` | yours | yours | See below. |

For every preset except `claude`, AgentLine runs each job as a detached process, with its log in
`~/.agentline/jobs/<id>.log`. When the job ends, its final message is saved to the app's **Saved** tab (unless
the agent already saved something). The app also gets a notice.

## Changing a preset's commands

Override any part in `~/.agentline/config.json`. Unset keys keep the preset's values:

```json
{
  "agent": {
    "preset": "codex",
    "talk_model": "gpt-5-mini",
    "job_cmd": ["{bin}", "exec", "--skip-git-repo-check", "--sandbox", "workspace-write", "-C", "{cwd}", "-o", "{out_file}", "-"]
  }
}
```

Commands are argument lists, not shell strings. These placeholders get filled in:

| Placeholder | Value |
|---|---|
| `{bin}` | the agent's executable (`agent.bin`, else found on PATH) |
| `{model}` | `talk_model` / `research_model` / `job_model` (an empty value drops a preceding `-m` / `--model`) |
| `{schema_file}` | a JSON Schema file describing the reply |
| `{out_file}` | a file the agent may write its final message to; read instead of stdout if it's not empty |
| `{cwd}` | the working folder (the project, or `~/.agentline/workspace`) |
| `{title}` | a short job title |

The prompt always arrives on **stdin**, and ends with the JSON Schema the reply must match. AgentLine accepts:

- plain JSON
- a JSON wrapper such as `{"response": "…"}` or `{"result": "…"}`
- JSON in a code fence
- the first JSON object inside prose

So most CLIs work without any special output flag.

After any change, run `agentline agent test`. A turn should take a few seconds. Much over 10 seconds feels slow
on a call, so pick a faster model.

## A custom agent

Anything that reads a prompt on stdin and prints text works. Two examples:

**A local model through Ollama** (talk and look-ups only; no web access):

```json
{
  "agent": {
    "preset": "custom",
    "name": "Llama",
    "bin": "ollama",
    "talk_cmd": ["{bin}", "run", "llama3.2"],
    "research_cmd": ["{bin}", "run", "llama3.2"]
  }
}
```

**Antigravity CLI, or another agent's CLI with a headless mode:** check its `--help` for how it takes a prompt
from stdin (or a flag) and runs without asking for approval. Then fill in all three:

```json
{
  "agent": {
    "preset": "custom",
    "name": "Gemini",
    "bin": "<your-cli>",
    "talk_cmd": ["{bin}", "<headless flag>", "<read-only/plan flag>"],
    "research_cmd": ["{bin}", "<headless flag>", "<read-only flag>"],
    "job_cmd": ["{bin}", "<headless flag>", "<auto-approve-edits flag>"]
  }
}
```

If no `job_cmd` is set, calls still work, but you can't hand off background jobs on a call. If the talk step
fails, AgentLine falls back to a simple built-in flow: you say what you want done, it reads it back, and starts
it as a job.

## The phone tools in agents AgentLine doesn't know

Register this as an MCP server (stdio) named `phone`:

```
command: /path/to/python3
args:    ["/path/to/agentline/bin/agentline", "mcp", "--as", "YourAgentName"]
```

Give the MCP server a long tool timeout (10 minutes): `call_user` rings the phone and waits for the spoken
answer. Then copy `skills/agentline/` into that agent's skills folder, or paste the "When to call" and "How to
talk on the phone" parts of `skills/agentline/SKILL.md` into its rules or instructions file.

With no MCP support at all, the agent can still run `agentline call "message"` in a shell. It rings, speaks,
waits for one reply, and prints it.
