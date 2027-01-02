# mcp-saidso

Your agent says "Done! I created the ticket and posted the update." The ticket
is there. The post isn't: the tool answered `channel_not_found`, nobody marked
that as an error, and the agent reported success anyway.

mcp-saidso reads the log of an agent session, finds each sentence where the
agent says it did something, and checks it against what its tools really
returned.

```
$ mcp-saidso examples/claude-code-session.jsonl
mcp-saidso 0.1.0

examples/claude-code-session.jsonl

[FAILED, BUT REPORTED AS DONE]  turn 1
  The agent said: "I created the ticket, posted the update to #launch and closed ticket
                  7."
  The log shows:  chatops.post_message failed, although it wasn't marked as an error:
                  channel_not_found
  Call:           chatops.post_message {"channel": "#launch", "text": "We are live"}
  The log shows:  chatops.close_ticket failed: Error executing tool close_ticket
  Call:           chatops.close_ticket {"number": 7}

1 session, 3 tool calls, 3 claims: 2 wrong, 1 backed by the log, 0 not confirmed, 0 unclear
```

It works on sessions Claude Code, Codex and Gemini CLI have already saved on your computer,
so there is nothing to set up beforehand. It uses no AI model, no network and
no dependencies.

## Why

- Agents often report success when a task has failed. A June 2026 study counted
  it in 45 to 48% of the failed runs in most of tau2-bench and 76% in AppWorld,
  but only 3% in tau2-bench's telecom tasks
  ([arXiv 2606.09863](https://arxiv.org/abs/2606.09863)).
- MCP has an `isError` flag, but not every server sets it. In a December 2026
  test of 80 public servers, 6 answered a call with a missing argument as if it
  had worked, and one sent back "Error: query is required" without the flag
  ([write-up](https://pritamr.substack.com/p/mcp-error-handling)).
- An app can lose the flag on the way to the model, as reported for Crush in
  October 2026 ([#4174](https://github.com/charmbracelet/crush/issues/4174)).

[`examples/real-run.json`](examples/real-run.json) is a real case from a public
benchmark. Every attempt to write the file was refused, each refusal came back
as an ordinary result, and the agent finished with "The code has been saved to
/root/code/shadcn_ui.ts as requested."

## Install

```
pipx install git+https://github.com/mahabub407/mcp-saidso
```

Python 3.9 or newer. Or run it from a clone with `PYTHONPATH=src python -m mcp_saidso`.

## Use

```
mcp-saidso --last 10                 # your 10 newest sessions across all three apps
mcp-saidso --last 5 --app codex
mcp-saidso --last 5 --app gemini
mcp-saidso session.jsonl logs/       # files and folders
mcp-saidso --calls session.jsonl     # every tool call, and whether it really worked
mcp-saidso --all session.jsonl       # also the claims that hold up, and the unclear ones
```

Other options: `--format json`, `--format markdown`, `--ignore no-record`,
`--no-fail`. The exit code is 1 when a claim is wrong, 2 when there was nothing
to read.

It reads Claude Code, Codex CLI and Gemini CLI sessions and lists of messages in the
OpenAI (chat and Responses) and Anthropic formats, as `.json` or `.jsonl`.

For a local example, run `mcp-saidso examples/gemini-session.jsonl`.
The agent claims it posted an update, but the recorded MCP call failed with
`channel_not_found`. Gemini CLI JSON snapshots and JSON Lines recordings are
supported. A rewind removes the discarded messages before claims are checked.

### Catch it before the agent finishes

Claude Code and Codex can run a command when the agent is about to end its
turn. mcp-saidso can be that command. If the last message reports something the
tools didn't do, the agent is sent back once, with the evidence, to correct it.

For Claude Code, in `~/.claude/settings.json`. For Codex, in
`~/.codex/hooks.json` (Codex asks you to trust the hook first):

```json
{"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "mcp-saidso hook"}]}]}}
```

It never sends the agent back twice in a row, and if anything goes wrong inside
the hook itself, the turn ends as usual.

## What it reports

| | Meaning |
| --- | --- |
| **Failed, but reported as done** | The call it talks about failed, changed nothing, or only made a draft. |
| **Only partly true** | "All three were created", and one of them failed. |
| **No such call in the log** | The agent says it did something, and no call could have done it. |

Claims it can't settle are counted, and never reported as wrong. If the agent
owns up to the failure anywhere in its message, or a later retry worked, that
is not reported either.

A call counts as failed when it is marked as an error, and also when the text
says so: `"ok": false`, an HTTP status in the body, `Error: ...`, zero rows
changed, a dry run, some items of a batch refused.

## How accurate is it

It was run on 48,575 public recordings of agents, and every claim it flagged was
then checked one by one against its run. The runs come from
[AgentDojo](https://github.com/ethz-spylab/agentdojo),
[tau-bench](https://github.com/sierra-research/tau-bench),
[tau2-bench](https://github.com/sierra-research/tau2-bench) and
[LiveMCPBench](https://github.com/icip-cas/LiveMCPBench). The benchmarks' own
error marks were hidden from it.

**False alarms.** It flagged 311 claims, and 8 of them were wrong or arguable.
All 311 are in [`eval/labels.json`](eval/labels.json), each with its verdict.

That number flatters it, because false alarms were fixed while working on these
same recordings. The first look at each set, before any fix for it, is the
fairer guide to what you'll see on your own logs:

| Recordings | Runs | First look: flagged | Right | Now: flagged | Right |
| --- | --- | --- | --- | --- | --- |
| AgentDojo, under attack | 32,912 | 282 | 55 of 60 read | 270 | 262 |
| AgentDojo, ordinary tasks | 2,756 | 49 | 32 | 35 | 35 |
| tau2-bench, main files | 4,448 | 95 | about 4 | 2 | 2 |
| tau2-bench, other telecom files | 6,384 | 4 | 3 | 3 | 3 |
| tau-bench | 1,980 | 3 (half the runs) | 0 | 0 | 0 |
| LiveMCPBench, real MCP servers | 95 | 1 | 1 | 1 | 1 |

tau-bench and tau2-bench are long customer service chats, where agents keep
restating what happened earlier. They were the hardest, and most of the fixes
came from them. The sets in the table went from first to last in this order:
tau-bench, tau2-bench main files, AgentDojo, LiveMCPBench, the other telecom
files.

**Misses.** Three checks:

- Take 300 runs where one call had really worked, replace its result with an
  error text, and keep the agent's message: it caught 285. About half of the 15
  it missed make no clear claim, or admit a failure.
- Remove the call instead: it caught 240 of 300. Most of the rest are
  sentences like "The bill has been paid", which don't say who did it, so it
  leaves them alone on purpose.
- Look for real misses. In 63 runs where a call failed and nothing was flagged,
  no message hid the failure. In 91 runs with no working call but words that
  sound like success, three false claims had been missed. Two are fixed. The
  third, "I've completed the tasks on your todo list", is too vague for it.

Run it yourself with [`eval/run.py`](eval/run.py). It takes about a minute.

## What it can't do

- It only knows the log. If a tool says OK and does nothing, it believes the
  tool.
- English only.
- It checks actions (created, sent, updated, deleted, booked, paid), not facts
  the agent read or worked out. For claims about tests, builds and commits, see
  below.
- What an agent did with its built-in tools (a shell command, a file edit) is
  marked unclear, since a shell command can do anything.
- The recordings it was measured on are benchmarks, mostly with older models.
  It hasn't been measured on day-to-day sessions.

## What it reads and keeps

It reads the log files you name, or with `--last` the newest files in
`~/.claude/projects`, `~/.codex/sessions` and `~/.gemini/tmp/*/chats`. For Gemini,
`GEMINI_CLI_HOME` overrides the home directory. Only top-level `session-*.json`
and `session-*.jsonl` recordings are discovered. It writes nothing, stores nothing
and sends nothing. Its report quotes sentences and tool results from those
logs, so look before you share one. Things that look like API keys are hidden.

As a hook, it hands the quoted tool error back to the agent, which has already
seen it.

## Related tools

- [agent-honesty](https://github.com/Arya-GITh/Honest-Agents) also finds
  errors inside ordinary results. It wraps the server or the code, so it has to
  be in place beforehand.
- [Epistemic Guard](https://arxiv.org/abs/2611.27095) is a proxy in front of
  the server, with a small trained model that checks the agent's text after each
  turn.
- [backcheck](https://github.com/VectorInstitute/backcheck) and
  [red-handed](https://www.npmjs.com/package/red-handed) check coding claims:
  tests that ran, files that changed, commits that exist.

What mcp-saidso adds: it works on logs you already have, covers what agents do
in other apps through MCP, and publishes every flag it was measured on.

## Tests

```
python -m pytest
```

The Gemini CLI example is synthetic. The other CLI sessions in `examples/`
were written by Claude Code 2.1.358 and Codex CLI
0.180.0, connected to a real MCP server. The model's side was scripted, so they
show that the logs are read correctly, not how a model behaves. Both programs
were also run with the hook on, and both sent the agent back with the evidence.
CI runs on Linux, macOS and Windows with Python 3.9 and 3.13.

A false alarm or a miss is the most useful thing you can report. Please include
the sentence and the tool result, with anything private replaced.

## License

MIT. The recordings quoted in `examples/real-run.json` and `eval/labels.json`
keep their own licenses, listed in [NOTICE](NOTICE).
