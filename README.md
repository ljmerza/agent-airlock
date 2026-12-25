# Agent Airlock

Not made by, connected with or endorsed by Anthropic. It runs the unmodified Claude Code, with your own sign-in.

Agent Airlock is a Claude Code mod that lets a session start, follow, message and stop an **isolated session**: a separate Claude Code
in a Docker container on this machine, which can change one folder and use the internet (or not, as you or Claude choose), with nobody asking it for
permission.

It needs Claude Code, Docker, Python 3 and git, on Linux or a Mac. No server, daemon or app: each call of its command does
its work and exits, and all that runs meanwhile is a session's two containers: its own, and [the door](#the-door) beside it,
started and removed with it.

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
| `airlock_start` | `{ folder, task, minutes?, read?, copy?, sites?, no_internet?, clean?, preset?, browser? }`: starts one, on a [copy](#copies) unless `copy` is false; [reach, a clean start, presets](#how-far-it-reaches-and-a-clean-start) and [a browser](#a-browser-of-its-own) are Claude's to choose. The task goes on stdin, so it stays out of the process list | **asks** (but see always) |
| `airlock_watch` | `{ id }`: the steps since the last call, and how it ended once it has. Waits 3 s at most | engine default |
| `airlock_tell` | `{ id, message }`: a message, or the number of a choice while it asks a question | **asks** (but see always) |
| `airlock_more` | `{ id, minutes? }`: [more time](#its-end-and-more-time), 15 minutes unless said | **asks** (but see always) |
| `airlock_stop` | `{ id }`: ends it and removes its container | **asks** (but see always) |

Start, tell, more and stop are marked destructive. Unless you turned [always](#using-isolated-sessions-off-can-always) on, a
`tool.check` hook turns any allow (a rule or a mode) into an ask, so the person says yes each time. A deny still stands. Where nobody can be asked, Claude Code itself turns that ask into a
deny. A call that is only asked about (a plugin's query) or would go straight out without a prompt (a settings hook's
own MCP call, a Monitor watch) has no tool-use id, and is denied. If the hook fails, it denies.

The guide tells the model to use the tools, never the command's `run`, `tell`, `more` or `stop` in a shell. As a
backstop, a Bash command or a Monitor watch's command is turned into an ask when its text names the mod's command or
the configured one (its name, or any path ending in it, quoted or not) followed by `run`, `tell`, `more` or `stop`,
or by `setup`, a new `limit`, `sites add` or `remove`, `copies remove` or `clean`, `preset save` or `remove`, or `packages fill` or `empty`, lines joined with a backslash included. That is all the matcher sees. It does not catch the command behind a variable
(`$CMD run`), an alias or a shell function, `eval` or text built at run time, another interpreter that
builds the command itself, or a script file that runs it, or Docker run by hand. If that hook fails, it asks.

The start tool tells the model to start one only when the owner asked for it or agreed to it in this conversation,
and to give it a git copy made as the guide says, never the real folder.

**A pane** (`Agent Airlock`) that opens when a start succeeds. It shows the id, the folder, the minutes left and the
latest steps, coloured by kind. Its Stop button asks for confirmation in Claude Code's own dialog before it stops anything. With 10 minutes or less to go, another gives it 15 more.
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

**`/airlock`**: `status` (the default), `watch [id]` (opens the pane, and follows `id` if given), `stop <id or name>`,
`copies [clean]`, `limit [n]`, `internet [on|off]`, `context off|can|always|show` (below).
`stop`, `copies clean`, `limit <n>` and `context always` run only when the person types them (or sends them through Remote Control);
the model's way to stop one is `airlock_stop`.

What `watch` prints is the isolated session's own words. The mod labels it so everywhere it hands it to the model.

## How many at once

Set the option `maxSessions` in `/config`, or type `/airlock limit 3`: 1, 3, 5, 10 or unlimited. **Which wins:** for
sessions the mod starts, `maxSessions` wins over `agent-airlock limit`; while it is "not set" (the default), the
command's limit holds (1 at first). A start from a terminal always goes by `agent-airlock limit`. Either number is
compared with everything running on this machine, whoever started it. Lowering it stops nothing that runs.

## Using isolated sessions: off, can, always

The option `tellSessions` in `/config`, or `/airlock context off|can|always` for this session only:

- **off** (the default): sessions are told nothing. The tools are still there, and start, tell, more and stop ask.
- **can**: Claude is told it may use an isolated session when you ask or agree. Start, tell, more and stop ask.
- **always**: you say yes beforehand. Claude is told to use isolated sessions, without asking each time, for work it
  would hand to a sub-agent or that can run by itself, to check it and to bring it back (a push or pull request still
  needs your yes). Small things, and what needs the real folder, a sign-in or your local network, it does itself.

**What always means.** Agents start by themselves, up to the limit, and each uses your plan. Calls to the Agent tool are answered by
them too (below). Start no longer asks, and
when the folder to change is the project folder or a [copy](#copies) Airlock made, and every `--read` folder is such
a copy (any other asks). Nor do tell, more and stop for a session this Claude session started (after `/clear`, a restart or a resume they ask again).
Any other session still asks. A deny rule still wins, and an ask rule of yours, or a hook's ask, still asks.

In this mode it always works on a copy, so it never has your real folder to change. A `--read` of a real folder, your
project's too, asks as before, since that would show it your uncommitted and ignored files. Only you can turn always on, with the option
or by typing `/airlock context always`. The mod doesn't watch your settings files: if Claude may edit them without
asking, it could set the option.

**Calls to the Agent tool.** In always mode, a call to the Agent tool that doesn't only read is answered by an isolated
session: no sub-agent starts and nothing is shown as an error. The session works on a copy, gets the call's own task with
a few words more (it has a copy, it commits, it never pushes, it can't see your conversation), and stays 1 minute after
its report. The call's row says how far it is. What comes back is its report, where its work is and how to bring it back.
The call's `model`, `isolation` and name are not carried over, and neither are the own instructions of the agent type.

- **Foreground and background.** A background call is answered at once and its report comes later as a message. In a
  terminal, Claude Code 2.1.357 runs every agent in the background, so that is what you see there. A call is waited for in
  `claude -p`, inside another agent, and where background tasks are switched off. When calls are made at once, Claude Code
  draws them as one group with no words of ours on it; a status line says how far each is.
- **Those that only read go through** as they are. That is told by the tools Claude Code lists for the type: only tools
  that read, or else one of `Explore`, `Plan`, `claude-code-guide`, `web-fetch` whose list has no editing tool (they may
  have a shell). Where no list is found, those four names go through.
- **Work that can't be shut in** (Docker, the real folder, the home network, a sign-in): Claude puts a line
  `Outside Airlock: <why>` in the task, and you are asked with those words. A yes lets that one call through. Sending the
  same call again changes nothing.
- **When no session can start** (not set up, Docker down, no git repository with a commit at the project folder, a deny
  rule on `airlock_start`), you are asked with the reason. The same when the mod itself fails. Where nobody can be asked,
  as in `claude -p`, the call isn't let through.
- **Over the limit** it waits for a place and says so. Esc gives up a call that is waited for, `/airlock stop <name>` a
  background one (the name is on its row and in `/airlock status`).
- **It never says it went well when it didn't.** An answer starts with `NOT FINISHED` when the time ran out, its container
  or Claude Code ended by itself, it was stopped, its turn ended in an error, or it couldn't be followed (then it is
  stopped). A question it asks that only an answer gets it past stops it, and the question is the answer. What the end check
  found comes first. A question it merely writes in its report is not told apart from any other report. Docker not
  answering is no reason to stop one: it is followed again until Docker answers.

**What becomes of the session.** In every case its copy stays, with what was done.

| What happens | The isolated session |
|---|---|
| It gives its report | ends by itself a minute later, and the call gets the report |
| Esc while the call is waited for | stopped |
| Esc while a background one runs | runs on, as a background agent does; `/airlock stop <id>` ends it |
| `/airlock stop`, `airlock_stop`, the pane's Stop | stopped; the answer says it did not finish |
| `/clear`, another session resumed, `/exit` | stopped, and nothing more is said of it |
| Claude Code is killed or its terminal closes | a small shell of its own beside the session sees it and stops it |
| A reload of the mod | a background one is followed on; one a call waits for keeps going, as the reload waits for the call |
| The mod is switched off mid-way | nothing follows it: it ends by itself as any session does, and `agent-airlock status` shows it |

That shell is gone if the machine restarts or it is killed too; the session's own time limit still holds. It tries again
while its stop fails, with Docker silent say. A kill while a session is still starting (it can take a minute or more)
leaves one without that shell: it ends by itself a minute after its report, or at its time; `/airlock status` shows it.
The shell is for sessions that answer an Agent call. One started by `airlock_start` or in a terminal runs on when its
asker goes, until [its end](#its-end-and-more-time).

**What still gets past.** It is not a wall around Claude:

- the agents of the Workflow tool, which never reach the mod;
- a skill or command that forks, and a message to an agent already running;
- Claude doing the work itself;
- what a read-only type does with a shell, and an agent of your project's that describes itself as reading only;
- another mod's own agents, which are let through;
- work in another folder than the project's: the session gets a copy of the project.

The person's permission rules on the Agent tool and settings hooks run before the answer. The answer itself starts a
session without asking: that is the yes "always" stands for.

While `can` or `always`, the words go in a system-prompt section (under 80 words for `can`), followed by your own from
`tellSessionsAlso` (at most 1000 characters). Nothing is said unless Docker answers, the image is built and a sign-in
is stored (looked at when the session starts, and each minute). `/airlock context show` prints exactly what is said.

## How far it reaches, and a clean start

Two choices for each start: how far it reaches (the internet, approved websites, none), and whether it starts clean. Claude makes them
(`sites`, `no_internet` and `clean` of `airlock_start`; the guide says when to choose which), or you do: say so when you ask for a session,
or use `--sites`, `--no-internet` and `--clean` in a terminal.

- **Approved websites.** `--sites github.com,*.npmjs.org` (`*.` is all below a name, not the name itself), or the ready lists `packages`
  (npm, PyPI, crates, Go, Maven and Ubuntu's apt) and `github`. [The door](#the-door) passes only these, only https on port 443, and only when
  the TLS opening is for the name that was asked for. Claude's own web search is off, since it would go past the list. You keep the lists:
  `agent-airlock sites` shows them, `sites add <name>` and `sites remove <name>` change them. A start may name any part of what they hold;
  a name on none of them is refused with words that say how you add it, and so is a name that leads to an address that isn't public. At first they hold the two ready lists.

- **No internet.** It reaches Claude's service and nothing else: no web pages, downloads or package installs, no name lookups, none
  of your network. Claude's own web search and page reading are off too. For private code, for files you don't trust, and for work
  that must not look something up. The start proves it from inside the container, or there is no session.
  **For every session:** `/airlock internet off`, or `agent-airlock internet off` in a terminal. From then on each new session is
  started so, whatever Claude, a preset or the start says, those that answer an Agent call too, and one that names websites is
  refused. `internet on` allows it again. Those that already run keep what they have. It is a setting, not a wall against a
  program that runs as you outside a session: that could change it.
- **A clean start.** The project tells it nothing: its CLAUDE.md files, rules, settings, hooks, skills, agents and MCP servers aren't
  used, though it can still read them as files. For a fresh opinion. Your own were never in there, with or without this.

[The door](#the-door) holds this, not the agent's good will: it passes nothing but messages to Claude, and refuses one that would have
Claude's service reach the web for it (web search, page reading, code execution, MCP servers, pictures or documents by web address).
If the address of Claude's service (looked up on your machine at the start) changes while a session runs, the session loses Claude and
nothing else opens.

**Presets.** `agent-airlock preset save review --minutes 60 --sites github --clean` keeps a way to start one under a name: the minutes,
[how long it stays](#its-end-and-more-time), its reach and a clean start. What you leave out is kept as it is without a preset (30 minutes, 10 to stay,
the internet). `run --preset review`, or `preset` of `airlock_start`, starts one so; what is said beside it may only narrow it (less time,
less reach, clean), and more is refused. `preset list`, `show` and `remove` do the rest. They are kept in the state folder, never in a project, and the guide lists them for
Claude. A preset holds no folders: those are said, and asked about, at each start.

**What a list of websites doesn't stop.** It holds where a session goes, not what it says there: a site that takes uploads takes them from
a session too. And a site behind a shared front (some large content networks) can be asked, inside the encrypted connection, for another
site of the same front; the door can't see that. Add names you'd trust with the files the session can read.

**What it reached.** The door counts, for each host asked for, how often, how many bytes went each way, and whether it passed. `watch` and `stop`
sum it up at the end ("reached: github.com 14 times (2 MB sent); refused: example.com 3 times"); `watch --json` has it whole. Names
only: not which page, and nothing of what was said. It is kept with the session (`runs/<id>`). The door writes it down once a second, so should the
door itself die (a session can make it run out of memory, and then has no way out at all), the last second is missing.

## The door

A second small container for each session, from the same image, and the session's one way out: its own container is on a Docker network
of its own (`--internal`) with only the door on it. The door answers two things:

- **Claude's service.** Only `POST /v1/messages` and its `count_tokens`; Claude Code inside is pointed at the door with
  `ANTHROPIC_BASE_URL` (a project's own settings can't change that, nor the proxy variables). The door passes a request on as it came, or refuses it: every header and the body are untouched, and so is the
  answer. (`Host` and `Connection`, which are about each connection and not the request, are the door's own.) It has no sign-in, adds
  none, and keeps none of what passes; it counts requests and bytes.
- **The web**, as a proxy (`HTTPS_PROXY`, `HTTP_PROXY`), as far as the session's reach goes. It looks a name up itself, and goes only to public addresses.

**Your sign-in is in the session**, as Claude Code needs it there: the token of `claude setup-token`, handed over in a file that goes away once
it is read. The session can read it (Claude Code leaves it out of its commands' environment, but a command can look into Claude Code's
own process), and what it can do with it depends on its reach:

- with the internet: use it anywhere the token is good for, and send it anywhere;
- with approved websites: ask Claude through the door, and write it to any of those websites that takes what is sent;
- with no internet: ask Claude through the door, and nothing else. It could still write the token into its folder, so look at what
  comes back before you push it.

What `watch` prints has the token blanked. If you think it got out, revoke it in your Claude account and run setup with a new one.

What the door costs: **a tool that doesn't use the proxy variables can't connect**, and names can't be looked up directly. curl, git, npm, pip,
cargo, go and most others do use them; Java and Maven need their own settings, and ssh, databases and anything on UDP don't work.

The door goes when the session does; should nothing remove it, it ends by itself about half a minute after the session's container.

## Packages once

`agent-airlock packages fill <project>` fetches what the project's lock files name into a store in the state folder, so that sessions can install it
without the internet: `package-lock.json` for npm; `uv.lock`, or `requirements.txt` with `name==version --hash=sha256:...`, for pip. It reads those at
the top of the folder. `packages` says what is there, `packages empty` clears it. In a session, `npm ci` and `pip install` find it by themselves.

- **Fetching** runs in a container of its own, with no sign-in, none of your folders, and a door that passes only npm's and PyPI's hosts. Nothing fetched
  is run or unpacked, so no install scripts. Each file's sum is checked against the lock file, and again outside before it goes in.
- **Sessions** get the store on a read-only mount, and none ever writes to it. An install in a session does run install scripts, there, as it always did.
- **npm** looks in the store first and on its website for the rest. **pip can't be told that:** where PyPI is in a session's reach, pip takes a file from there even when
  the store has it; where it isn't, pip uses the store alone.
- **Left out**, and said: anything not from registry.npmjs.org or PyPI, npm packages with only an old sha1 sum, packages for other systems, and Python packages with no
  ready-built wheel for the image's Python (building one would run it). uv isn't in the image.

One store serves all projects: a session can see which public packages your other projects use.

## A browser of its own

`agent-airlock setup --browser` builds a second image on the first (about 1.5 GB more) with Chromium and the Chrome DevTools MCP server, at the versions
pinned in `image/Dockerfile.browser`. `run --browser`, or `browser` of `airlock_start`, uses it: the session then has that one MCP server and no other, the project's
own left out. For looking at pages it builds, or at websites. Its reach is the session's: Chromium goes through [the door](#the-door), and servers the session starts on localhost work.

- **Chromium's own sandbox is off.** It needs rights that nothing in the container has, and the container keeps its rights as they are. So a page that breaks into
  Chromium has what the session has: its folder, its sign-in, its reach. It is still in the container, with no way out but the door. With a browser, prefer approved
  websites or no internet to all of it.
- **Pictures** go to `airlock-pictures/` in the copy. A line in the copy's `.git/info/exclude` keeps them out of commits, the patch and the count of changes, and plain
  pictures there are no finding of the end check. They go when the copy is removed, so take what you want first.
- Chromium asks Google's servers for a few things by itself at a start; what the reach doesn't hold is refused, and shows in what it reached.
- After `setup --update`, or a new version of the mod, build it again: `setup` and a start say so.

## Its end, and more time

A session ends when you or Claude stop it, when its time is up, or **by itself, 10 minutes after its last word** if it is told nothing
further. Another number: `--linger <minutes>` in a terminal, the option `lingerMinutes` in the mod; 0 means it stays until it is stopped or its
time is up. One that answers an Agent call stays 1 minute, whatever the option says. While something it left running goes on (a helper, a command in the background), the 10 minutes don't count, so a server it
forgot to end keeps it until its time is up. Ending so is as good as a stop: the work is kept the same way, and `watch` exits with 0 or 10.

`agent-airlock more <id> [minutes]`, `airlock_more`, or the pane's button gives a running session more time: 15 minutes unless said, 240 in
all. It is told so if it had been warned. The two hard stops (root's timer in the container, Docker's health check) read the new
end from a file on a mount that is read-only in there, and never go past 240 minutes. The session can't write it, so it can't give itself time.

## Copies

`run --copy` (the tool's default, and always so in always mode) makes a clone of the last commit of the project's
checked-out branch: its own objects, no remote, on a branch `airlock/<id>`, in `~/airlock/<name>-<id>` (move it with
the option `copiesFolder`). Nothing is written to your project. **Uncommitted, untracked and ignored files stay
behind**, and the answer says how many: they are where secrets tend to be, and carrying them would mean running your
repository's git filters. It commits under your git name; where you have none, as `Agent Airlock <airlock@iso.invalid>`. `run`, `watch` and `stop` say where the copy is and how to bring the work back: `git fetch`
from the copy, look, then merge.

Copies stay until you remove them. `agent-airlock copies` lists them, with how large each is and whether its work is back;
`agent-airlock copies remove <id>` refuses one a session uses, and one with changes, or commits that are in no branch or tag of the source,
unless you add `--force`. `agent-airlock copies clean` shows all those it would take without `--force`, with the room they free, asks
once (`--yes` for scripts), and removes exactly those. Ignored files don't count as changes and go with a copy. In Claude Code, `/airlock copies`
shows the list, and `/airlock copies clean` removes; only you can type that, and the model has no tool for it.

## The command

`bin/agent-airlock` is one Python 3 program with no packages to install. Python rather than Node, because Claude
Code is a native program and Node may not be on the machine; rather than bash, because it reads JSON and handles files
a session wrote, which needs `jq` and much care in a shell.

```
agent-airlock setup [--update] [--browser] | status | guide | limit [1|3|5|10|unlimited]
agent-airlock run --folder <dir> [--copy [--copies-dir <dir>]] [--read <dir>]... [--minutes N] [--linger N] [--no-internet | --sites <list>] [--browser] [--clean] [--preset <name>] [--json] "<task>"
agent-airlock watch <id> [--json] | tell <id> "<message>" | more <id> [minutes] | stop <id>
agent-airlock copies | copies remove <id> [--force] | copies clean [--yes]
agent-airlock preset save <name> [the flags from --minutes to --clean] | preset [list] | preset show <name> | preset remove <name>
agent-airlock packages | packages fill <project> | packages empty
agent-airlock sites [show] | sites add <name>... | sites remove <name>...
agent-airlock internet [on|off]
```

`run`, `status` and `guide` also take `--max <n>`, which is how the mod hands over `maxSessions`. Another program named
by the `command` option has to take it too, once `maxSessions` is set, and `--copy`, `--linger`, `more`, `--no-internet`, `--sites`, `--browser`, `--clean`, `--preset` and `copies --json`.

Its state is in `$XDG_STATE_HOME/agent-airlock` (or `~/.local/state/agent-airlock`), 0700: the token (0600),
and one folder per session with its events, patch and anything the end check set aside. It never reads your
`~/.claude`, your Claude credentials or your settings (an organisation's [managed settings](#an-organisations-rules) aren't yours, and are read).
After a session's end its folder keeps what you are told of, the record, the door's list and the messages sent to it: what the session
wrote beside that goes. Nothing removes old session folders: delete `runs/<id>` yourself.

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
  4 CPUs, no Docker socket. It gives way: other containers get the processor and the disk first. The door is held the same way, with
  512 MB and 2 CPUs and none of your folders. What Docker made is checked before the token goes in.
- **Network:** only [the door](#the-door), and through it the internet (or [part of it, or none](#how-far-it-reaches-and-a-clean-start)). The door's own firewall refuses private,
  link-local, gateway and host addresses, the public address your network is reached at, and IPv6; the session's refuses all but the
  door. Each start proves it from inside: from the door, tries at those must be refused; from the session, tries at the internet, your
  machine, the home network and a name must fail and the door must answer, or it doesn't start.
- **Public address:** to learn it (not for a session with no internet), the command sends one plain GET to `https://api.ipify.org/` at a start (and every 10
  minutes while a session is watched). Set `AGENT_AIRLOCK_PUBLIC_ADDRS` (addresses with commas, or `none`) to say
  it yourself and send nothing.
- **Time:** 30 minutes unless said, at most 240. The agent is warned 10 minutes before (a third of the time, under 30
  minutes). At the end what it left uncommitted is kept as a patch. A root process in the container ends it 2 minutes
  after its time, and Docker's health check does 30 seconds after that. [Its end, and more time](#its-end-and-more-time) says the rest.
- **End check:** a folder made to look like a git repository (it loses its `HEAD`), hooks, `.claude` settings, skills, commands and agents, `.mcp.json`, `.envrc`, git config and hooks,
  the hooks folder and included files that the folder's own git config names, editor tasks and the like that are new or changed are moved
  aside and the originals put back. That goes for `node_modules` and `.venv` too, where the rest of what packages bring isn't
  looked at. Compose files, Dockerfiles, services, workflows, `bin/*` and CLAUDE.md are reported. Where part couldn't be looked at
  (too big, too deep to be named, not yours) it says so: don't take that for nothing found. A byte that isn't UTF-8 or a letter nobody sees in a
  name is shown as its number. **It looks at the files, not at commits:** what a session committed comes with a fetch even where the file was
  set aside, so read the log before you merge. Programs your own tools run from elsewhere in the folder (a script a hook calls, a
  `Makefile`, a package's scripts) are the project's code, and aren't judged.

## An organisation's rules

Where this computer has Claude Code's managed settings (`/etc/claude-code/managed-settings.json` and `managed-settings.d/`; on a Mac
`/Library/Application Support/ClaudeCode/`), a session gets the very files, read-only, at `/etc/claude-code/`. None is copied or written.
Where one can't hold in there, **no session starts**, and the refusal names it: one that can't be read; a program to run (helpers, status
lines, hooks of the `command` kind) or an address to call (`http` hooks); `permissions.ask` or a forbidden bypass mode, as nobody is asked
in a session; the sandbox; plugins switched on; an `env` that names a proxy, a gateway, a sign-in, telemetry or a path of this computer;
`forceLoginMethod` `console`; `managed-mcp.json`; a Mac's managed preferences (`com.anthropic.claudecode.plist`). `permissions.deny` and
the rest hold as they are. Not carried: an organisation's `CLAUDE.md` there. What Anthropic's site holds for an organisation is for
Claude Code to ask for itself: the door passes messages only, and nobody answers in its place.

## What to know

- A session has the internet unless you shut it off, and can read all it was given: with the internet, it can send that anywhere.
- A session can read its own sign-in token ([what it can do with it](#the-door)). Give it no task or files you don't trust together with the internet.
- Each session takes one Docker network. Docker has room for about 30 of its default size; then a start says it couldn't make one.
- A session stops on time by itself, but its container is removed and its folder is checked only by the next `watch`,
  `status`, `stop`, `tell` or `run`. **Don't use the copy before one of them said it ended.**
- There is no disk quota, and nothing counts what a session writes: it can fill the disk through its folder, and through the folder in the
  state folder that its words and patch come out in (that one is removed at its end).
- A change of your public address reaches the firewall of a running session's door only while it is watched.
- The patch leaves out new files over 1 MB and new files past the first 200 (ten are named, the rest counted), and over 20 MB it has no changes
  to files git knows. The folder keeps all of it.
- Rootless Docker, user-namespace remapping and a remote Docker are refused. SELinux hosts are not handled.
- Not there: a queue of starts (`--queue`; it would have to start a session from inside `status` or `watch`, without
  anyone asked, which is not small), a local-network mode, and dialogs: the agent asks in its own words and waits.

## Checking it

```sh
claude plugin validate .
claude plugin test .
python3 -m unittest discover -s test -p '*_test.py'      # or `sh test/run.sh`: the same, side by side
```

The mod's tests (`test/*.test.ts(x)`) run against a stand-in for the command. `claude plugin test` runs no processes,
so `test/fake.ts` answers the mod's process calls the way `test/fake-cmd` would. `test/fake-cmd` is a bash script
that prints lines of the command's shapes and exit codes and starts nothing. To try the mod by hand without Docker, set
the `command` option to that script's absolute path. `FAKE_ISO_STATE` (`on`, `off`, `busy`, `command-off`),
`FAKE_ISO_WATCH_EXIT` (`0`, `1`, `10`, `11`, `12`, `waiting`) and `FAKE_ISO_MENU` pick what it does.

The command's tests (`test/command_test.py`) use a stand-in `docker` and `claude` (`test/stand-ins`) and a throwaway
home and state folder; the door's (`test/door_test.py`) a stand-in for Claude's service. Nothing in them signs in or uses Docker
or the network. What only real Docker shows is in `test/real.md`; `test/real/try.py` runs the command there with the real Claude Code
and a made-up sign-in.

To type-check, use the `tsconfig.json` from the header of the API's `claude-code.d.ts`, with its `include` naming that
file and this folder's `hooks`, `types` and `test`. Once a session has loaded the mod, `tsc -p .` also works.
