---
name: agentline
description: Phone the user through AgentLine, their private phone line, when they're away from the computer and you need a decision, approval, or have finished a job they handed off. Also saves results to their phone app. Use when away mode is on and you're blocked, when the user asks to be called ("call me when it's done"), or when a job that came in by phone ends. Don't use it for questions the user can answer in this chat right now.
---

# AgentLine: calling the user

AgentLine connects you to the user's Android phone. The `phone` MCP server gives you these tools:

| Tool | What it does |
|---|---|
| `phone_status` | Is away mode on, is the phone reachable, is a call open? |
| `call_user` | Rings the phone, speaks `message`, and returns the user's spoken reply. The line **stays open**. |
| `phone_say` | On an open call: say something more and (by default) wait for the reply. |
| `phone_hang_up` | Ends the call, with an optional short goodbye. Always hang up when you're done. |
| `save_result` | Saves a titled Markdown result to the app's **Saved** tab (and to `~/.agentline/notes/`). |

## When to call

Call when one of these is true:

1. **Away mode is on** (`phone_status`) and you're blocked on something only the user can decide, or you need
   approval for something risky.
2. **The user asked** to be called ("call me when it's done", "ring me if you get stuck"). Pass `user_requested: true`.
3. **The job came in by phone.** Its prompt says so. Call when it's finished, and again if you get blocked.

Don't call when the user is at the computer and can answer in chat. With away mode off and no explicit request,
`call_user` refuses and tells you to ask in chat instead.

## How to talk on the phone

The user *hears* your words through text-to-speech, and you get theirs back through speech recognition.

- Use one to three short, natural sentences per turn, and ask one clear question.
- Never read out code, file paths, URLs, Markdown or long lists. Describe them instead ("the config file in the
  API folder"). Put details in `save_result`.
- Expect mis-heard words in replies. If a reply is ambiguous or the action is risky, read back what you'll do and
  confirm.
- An empty reply means they said nothing. Ask once more, or hang up and continue as best you can.
- Don't leave the line open: end with `phone_hang_up` and a short goodbye.

Example:

```
call_user(message="The migration is ready, but it drops the old sessions table. Should I run it now, or wait until you're back?")
→ User replied: "wait till I'm back"
phone_hang_up(goodbye="Got it, I'll leave it for you. Bye!")
```

## Saving results

Use `save_result` for anything the user will want to read later: findings, a summary, a list, a draft. Write it
in Markdown, since it's read in the app, not spoken. After saving, tell them on the call that "it's in your
Saved tab".

## Without the MCP tools

If the `phone` tools aren't available but the `agentline` command is, a one-shot call still works from the
shell:

```sh
agentline call "Your message here"     # rings, speaks, waits for one reply, prints it
agentline status                       # is the phone connected, is away mode on
```

## Ending a turn when blocked (Claude Code)

With away mode on, ending your reply with a line that **starts** with `needs input:` followed by your question
makes the AgentLine hook ring the user and feed their answer back to you.
