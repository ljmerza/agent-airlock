# Agent Airlock

Agent Airlock is a Claude Code mod that lets a session start, follow, message and stop an **isolated session**: a separate Claude Code
in a Docker container on this machine, which can change one folder and use the internet, with nobody asking it for
permission.

It needs Claude Code, Docker, Python 3 and git, on Linux or a Mac. No server, daemon or app: no process of its own
stays running. Each call of its command does its work and exits.

## Setup

1. Install the mod. From its folder:
   ```sh
   claude --plugin-dir /path/to/agent-airlock
   ```
2. Run setup once, in a terminal. It takes the token `claude setup-token` prints (paste it at the prompt, it isn't
   shown) and builds the image:
   ```sh
   claude setup-token
   /path/to/agent-airlock/bin/agent-airlock setup
   ```
   `/airlock status` in Claude Code prints this command with the right path while setup is missing.
3. Ask for one: "do this in an isolated session".

## What it adds

**Tools for the model** (listed as `mcp__agent-airlock__<name>`):

| Tool | What it does | Permission |
|---|---|---|
| `airlock_guide` | The guide (how to make the git copy, write the task, follow it, take the work back), and whether a start would go now | engine default |
| `airlock_status` | Whether Agent Airlock is on, and which sessions run | engine default |
| `airlock_start` | `{ folder, task, minutes?, read? }`: starts one. The task goes on stdin, so it stays out of the process list | **always asks** |
| `airlock_watch` | `{ id }`: the steps since the last call, and how it ended once it has. Waits 3 s at most | engine default |
| `airlock_tell` | `{ id, message }`: a message, or the number of a choice while it asks a question | **always asks** |
| `airlock_stop` | `{ id }`: ends it and removes its container | **always asks** |

Start, tell and stop are marked destructive. A `tool.check` hook turns any allow (a rule or a mode) into an ask, so the
person says yes each time. A deny still stands. Where nobody can be asked, Claude Code itself turns that ask into a
deny. A call that is only asked about (a plugin's query) or would go straight out without a prompt (a settings hook's
own MCP call, a Monitor watch) has no tool-use id, and is denied. If the hook fails, it denies.

The guide tells the model to use the tools, never the command's `run`, `tell` or `stop` in a shell. As a
backstop, a Bash command or a Monitor watch's command is turned into an ask when its text names the mod's command or
the configured one (its name, or any path ending in it, quoted or not) followed by `run`, `tell` or `stop`,
or by `setup` or a new `limit` (both change what a start may do), lines joined with a backslash included. That is all the matcher sees. It does not catch the command behind a variable
(`$CMD run`), an alias or a shell function, `eval` or text built at run time, another interpreter that
builds the command itself, or a script file that runs it, or Docker run by hand. If that hook fails, it asks.

The start tool tells the model to start one only when the owner asked for it or agreed to it in this conversation,
and to give it a git copy made as the guide says, never the real folder.

**A pane** (`Agent Airlock`) that opens when a start succeeds. It shows the id, the folder, the minutes left and the
latest steps, coloured by kind. Its Stop button asks for confirmation in Claude Code's own dialog before it stops anything.
If the pane can't be shown (a narrow terminal) the start's result says so and points to `/airlock watch`.
The steps come from `watch --json`, run in the background from the session's start. Each time a session is followed,
the command replays it from the start. Where a step line carries the command's `key`, the mod skips the keys it has
already taken. It keeps them in a compact form, for the current session only: the highest step number per
transcript file, plus a list of reports (`types/index.d.ts` says what it assumes of the keys). Where a line has no
key, it skips by the number of steps taken. If the replay doesn't line up where it left off, it says the replay may
be off. `ended`, `checks`, lines that are no JSON and kinds it doesn't know are shown once and never counted as
steps. After a reload of the mod, it carries on from where it was. A toast and a native notification say when the
followed session waits for you or has ended. They use fixed words, never the agent's. Watching another id doesn't take the pane over until that id's
`watch` says it started; then the old `watch` is ended.

**`/airlock`**: `status` (the default), `watch [id]` (opens the pane, and follows `id` if given), `stop <id>`,
`context on|off|show` (above).
`stop` runs only when the person types it (or sends it through Remote Control); the model's way is `airlock_stop`.

**Telling sessions about it** (off at first). With the option `tellSessions` on, every session that has the mod loaded
gets a system-prompt section of under 80 words: it can run a separate agent shut in its own container with the airlock
tools, what that is good for, that the owner must ask or agree first, and to read `airlock_guide` before the first one.
`tellSessionsAlso` adds your own words after it (at most 1000 characters). Nothing is said unless Docker answers, the
image is built and a sign-in is stored (looked at when the session starts, and each minute while telling). Set both in
`/config`. `/airlock context on|off` changes it for this session from the next prompt, and `/airlock context show`
prints exactly what is being said. Off, the prompt has nothing of it and the tools are still there.

What `watch` prints is the isolated session's own words. The mod labels it so everywhere it hands it to the model.

## The command

`bin/agent-airlock` is one Python 3 program with no packages to install. Python rather than Node, because Claude
Code is a native program and Node may not be on the machine; rather than bash, because it reads JSON and handles files
a session wrote, which needs `jq` and much care in a shell.

```
agent-airlock setup [--update] | status | guide | limit [1|3|5|10|unlimited]
agent-airlock run --folder <dir> [--read <dir>]... [--minutes N] [--json] "<task>"
agent-airlock watch <id> [--json] | tell <id> "<message>" | stop <id>
```

Its state is in `$XDG_STATE_HOME/agent-airlock` (or `~/.local/state/agent-airlock`), 0700: the token (0600),
and one folder per session with its events, patch and anything the end check set aside. It never reads your
`~/.claude`, your Claude credentials or your settings. Nothing removes old session folders: delete `runs/<id>` yourself.

The mod's option `command`: empty uses the mod's own command; otherwise another program with the same words.

## What a session gets

- **Files:** the one folder, writable, and each `--read` folder, read-only, at the same paths. The folder's
  `.git/config`, hooks and info are read-only. Two small folders of the session's own state carry messages in and events
  out. The home and Claude Code's settings are the container's own and are thrown away: no MCP servers, memory or
  CLAUDE.md of yours.
- **Refused as a folder:** your home or anything holding it, dot folders and `Library` in your home, folders with keys
  in them, system folders, this mod and its state, and a folder another session writes to. A writable folder must also
  be a git copy of its own with a commit: no worktree, shared or hard-linked objects, or programs on your PATH.
- **Container:** all capabilities dropped but NET_ADMIN, NET_RAW, CHOWN, SETUID, SETGID and SETPCAP, which only the
  entry uses (Claude Code runs as your user id with none), no-new-privileges, read-only root, 8 GB, 1024 processes,
  4 CPUs, no Docker socket. What Docker mounted is checked before the token goes in.
- **Network:** internet only, public resolvers. Private, link-local, gateway and host addresses are refused, and so is
  the public address your network is reached at, and IPv6. Tries at these must be refused or it doesn't start.
- **Public address:** to learn it, the command sends one plain GET to `https://api.ipify.org/` at a start (and every 10
  minutes while a session is watched). Set `AGENT_AIRLOCK_PUBLIC_ADDRS` (addresses with commas, or `none`) to say
  it yourself and send nothing.
- **Time:** 30 minutes unless said, at most 240. The agent is warned 10 minutes before (a third of the time, under 30
  minutes). At the end what it left uncommitted is kept as a patch. A root process in the container ends it 2 minutes
  after its time, and Docker's health check does 30 seconds after that.
- **End check:** hooks, `.claude` settings, skills, commands and agents, `.mcp.json`, `.envrc`, git config and hooks,
  editor tasks and the like that are new or changed are moved aside and the originals put back. Compose files,
  Dockerfiles, services, workflows, `bin/*` and CLAUDE.md are reported.

## What to know

- A session can read its own sign-in token and has the internet. Give it no task or files you don't trust with that.
- A session stops on time by itself, but its container is removed and its folder is checked only by the next `watch`,
  `status`, `stop`, `tell` or `run`. **Don't use the copy before one of them said it ended.**
- There is no disk quota: a session can fill the disk through its folder.
- A change of your public address reaches a running session's firewall only while it is watched.
- The patch leaves out new files over 1 MB (they are named) and is dropped whole over 20 MB. The folder keeps all of it.
- Rootless Docker, user-namespace remapping and a remote Docker are refused. SELinux hosts are not handled.
- Not there: a queue of starts (`--queue`; it would have to start a session from inside `status` or `watch`, without
  anyone asked, which is not small), a local-network mode, and dialogs: the agent asks in its own words and waits.

## Checking it

```sh
claude plugin validate .
claude plugin test .
python3 -m unittest discover -s test -p '*_test.py'
```

The mod's tests (`test/*.test.ts(x)`) run against a stand-in for the command. `claude plugin test` runs no processes,
so `test/fake.ts` answers the mod's process calls the way `test/fake-cmd` would. `test/fake-cmd` is a bash script
that prints lines of the command's shapes and exit codes and starts nothing. To try the mod by hand without Docker, set
the `command` option to that script's absolute path. `FAKE_ISO_STATE` (`on`, `off`, `busy`, `command-off`),
`FAKE_ISO_WATCH_EXIT` (`0`, `1`, `10`, `11`, `12`, `waiting`) and `FAKE_ISO_MENU` pick what it does.

The command's tests (`test/command_test.py`) use a stand-in `docker` and `claude` (`test/stand-ins`) and a throwaway
home and state folder. Nothing in them signs in or uses Docker or the network. What only real Docker shows is in
`test/real.md`.

To type-check, use the `tsconfig.json` from the header of the API's `claude-code.d.ts`, with its `include` naming that
file and this folder's `hooks`, `types` and `test`. Once a session has loaded the mod, `tsc -p .` also works.
