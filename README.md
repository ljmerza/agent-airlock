# isolated-sessions

A Claude Code mod that lets a session start, follow, message and stop an **isolated session**: a separate Claude Code
that the server runs in a container on one folder. The mod is a thin front end on the server's own command
(`<command> isolated run | watch | tell | stop | status | guide`). The command does all of the isolation: the
container, the copy rules, the network, the time limit and the end check. The mod decides nothing about safety and
never runs docker. It runs the command, shows what the command prints and passes the command's refusals on.

## What it adds

**Tools for the model** (listed as `mcp__isolated-sessions__<name>`):

| Tool | What it does | Permission |
|---|---|---|
| `isolated_guide` | The guide (how to make the git copy, write the task, follow it, take the work back), and whether a start would go now | engine default |
| `isolated_status` | Whether isolated sessions are on, and which one runs | engine default |
| `isolated_start` | `{ folder, task, minutes?, read? }`: starts one. The task goes on stdin, so it stays out of the process list | **always asks** |
| `isolated_watch` | `{ id }`: the steps since the last call, and how it ended once it has. Waits 3 s at most | engine default |
| `isolated_tell` | `{ id, message }`: a message, or the number of a choice while it asks a question | **always asks** |
| `isolated_stop` | `{ id }`: ends it and removes its container | **always asks** |

Start, tell and stop are marked destructive. A `tool.check` hook turns any allow (a rule or a mode) into an ask, so the
person says yes each time. A deny still stands. The start tool tells the model to start one only when the owner asked
for it or agreed to it in this conversation, and to give it a git copy made as the guide says, never the real folder.

**A pane** (`Isolated session`) that opens when a start succeeds. It shows the id, the folder, the minutes left and the
latest steps, coloured by kind. Its Stop button asks for confirmation in Claude Code's own dialog before it stops anything.
The steps come from `watch --json`, run in the background. The server replays a session from the start each time it is
followed, so the mod skips the steps it already took. After a reload of the mod, it carries on from where it was.

**`/isolated`**: `status` (the default), `watch [id]` (opens the pane, and follows `id` if given), `stop <id>`.

**A system-prompt section** of under 80 words that names the tools and the yes-first rule. It is added only when
`<command> isolated status` says isolated sessions are on at session start.

What `watch` prints is the isolated agent's own words. The mod labels it so everywhere it hands it to the model.

## Setup

One option, `command`: the server command to run, a name on the PATH or an absolute path. The default is `hypernova`.
The product may be renamed; when it is, change this option. Nothing else in the mod names it.

To try the mod from its folder:

```sh
claude --plugin-dir /path/to/isolated-sessions-mod
```

If the command is missing, or the server refuses (sessions off, one already running, starting from the server not
allowed), the tool returns the command's own words as an error. The mod never retries. If following a session is cut
off part way, it is picked up again at most 3 times. After that, or after `watch` itself gives up, it waits until
`isolated_watch` or `/isolated watch` is called again.

## Checking it

```sh
claude plugin validate .
claude plugin test .
```

The tests (`test/*.test.ts(x)`) run against a stand-in for the server command. `claude plugin test` runs no processes,
so `test/fake.ts` answers the mod's process calls the way `test/fake-cmd` would. `test/fake-cmd` is a bash script
that prints what the real command prints (the same shapes, words and exit codes) and starts nothing. To try the mod
by hand without a real server, set the `command` option to that script's absolute path. `FAKE_ISO_STATE`
(`on`, `off`, `busy`, `command-off`) and `FAKE_ISO_WATCH_EXIT` (`0`, `1`, `10`, `11`, `12`) pick what it does.

To type-check, use the `tsconfig.json` from the header of the API's `claude-code.d.ts`, with its `include` naming that
file and this folder's `hooks`, `types` and `test`. Once a session has loaded the mod, `tsc -p .` also works.
