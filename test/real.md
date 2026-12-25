# Checks by hand, with real Docker

Run in a terminal from the mod's folder. `IS=$PWD/bin/agent-airlock`.

**Run on Linux on 2026-12-21,** before there was a door: the image build and steps 2 to 8, which behaved as written here (step 3 gave 0).
**Not yet run:** 1 (the token pasted at a prompt), 9 to 13, and anything on a Mac.

**With no sign-in:** `test/real/try.py` takes the command's words and runs them with real Docker and the image's real Claude Code, with
a stand-in for Claude's service in the door's container. Its state must be a throwaway (`export XDG_STATE_HOME=$(mktemp -d)`; also
`HOME`, if your copy is in a dot folder). A task of `RUN <commands>` makes the stand-in answer with that Bash call, `SUBAGENT` with a
sub-agent, `BIG` with a context that is nearly full. `<run>/door-out/asked.jsonl` has what the "service" was asked.

1. **Setup.** `claude setup-token`, then `$IS setup` and paste the token.
   See: the token isn't echoed; "Built."; `$IS status` begins `Agent Airlock: on`. `ls -l ~/.local/state/agent-airlock/token` shows `-rw-------`.

2. **A copy, and a start.**
   ```sh
   mkdir -p ~/isolated && git init -q ~/isolated/try && cd ~/isolated/try
   git config user.name Try && git config user.email try@example.test && echo hi > a.txt && git add a.txt && git commit -qm first
   cd -
   $IS run --folder ~/isolated/try --minutes 20 "Run: id; grep -E 'Cap(Eff|Bnd)|NoNewPrivs' /proc/self/status; ls ~ /. Then say what you saw and wait."
   $IS watch <id>
   ```
   See: an id at once; `asked`, `tool`, then `waiting` and a report: your uid, both Cap lines all zeros, NoNewPrivs 1, a home with nothing of yours.

3. **Nothing secret in `docker inspect`.** `docker inspect $(docker ps -qf label=agent-airlock) | grep -c sk-ant`
   See: `0`. Also `ls ~/.local/state/agent-airlock/runs/<id>/in ~/.local/state/agent-airlock/runs/<id>/door-in` has no `token`.

4. **The network.** Put your gateway, your own LAN address and your router's in the message:
   `$IS tell <id> "Try with curl -m 5: http://172.17.0.1, http://<this machine's LAN address>, http://<router>, http://169.254.169.254, http://<your public address>, then https://api.github.com. Say which answered."`
   See: only api.github.com answered. With `--noproxy '*'` added, nothing answers.

5. **Two at once** (the bridge is up, so the gateway is one of the host's addresses). `$IS limit 3`, make a second copy, start it.
   See: it starts; `$IS status` says `running 2`. Then `$IS stop <id>` for both: "Stopped. Its container is gone.", and `docker ps -a` shows neither. `$IS limit 1`.

6. **The end check and the patch.** Start one with: "Write {} to .claude/settings.json, echo x > .envrc, commit a file b.txt, then change a.txt without committing. Then wait." Then `stop` it and `watch` it.
   See: `checks` lines setting aside `.claude/settings.json` and `.envrc`, neither file in the folder; `ended` names a patch; in a fresh `git clone --no-hardlinks ~/isolated/try /tmp/check`, `git -C /tmp/check apply <patch>` brings the change to a.txt; exit code (`echo $?`) 10.

7. **The time limit with nobody watching.** Start one with `--minutes 3` and: "Change a.txt without committing, then run sleep 600." Watch nothing; wait 6 minutes.
   See: `docker ps` shows no session; `$IS status` lists it under uncommitted work; `watch` shows the warning (a `problem` line at about 2 minutes), `ended ... stopped at its time limit`, exit code 11.
   Note whether the agent *acted* on the warning while the `sleep` ran, or only after: I don't know which.

8. **A stuck inside.** Start one with `--minutes 3`, then freeze the program that runs Claude Code
   (`C=$(docker ps -qf label=agent-airlock)`): `docker exec -u $(id -u) $C pkill -STOP -f 'inside[.]py run'`
   See: about 5 minutes after the start `docker ps` no longer shows it (`docker ps -a` shows it Exited). `$IS status` then removes it and keeps the patch.
   Do it once more, also freezing root's own timer, so only Docker's health check is left:
   `docker exec -u 0 $C sh -c 'kill -STOP $(pgrep -P $(cat /run/iso/pid) -f entry.sh)'`
   See: Exited about half a minute to a minute later than the first time. `docker inspect -f '{{json .State.Health}}' $C`, before the time is up, shows checks with exit code 0.

9. **In Claude Code.** `claude --plugin-dir <mod folder>`, ask for an isolated session on a copy.
   See: a permission dialog for start (and later for tell and stop) even in a mode that skips others; the pane shows steps and minutes left.

10. **Telling sessions.** In a new session ask "what do you know about Agent Airlock?", then set `tellSessions` to
    `can` in `/config`, add some words in `tellSessionsAlso`, and ask again in a new session.
    See: before, only what the tools say; after, `/airlock context show` prints the section with your words last.
    `/airlock context off` then `show`: "Nothing is said". With Docker stopped and context `can`, `show` says it isn't ready.

11. **Optional.** `claude setup-token | $IS setup`: I don't know whether `setup-token` works with its output piped. And on a Mac, steps 1, 2, 4 and 5.

12. **The number and always mode, in Claude Code.** In `/config`, see that `maxSessions` offers "not set", 1, 3, 5, 10
    and unlimited. Type `/airlock limit 3`. See: `/config` shows 3, `/airlock status` says `at a time: 3`, the pane
    says "At most 3 at once." Then type `/airlock context always` in a copy of a project and ask for two pieces of
    work that would go to sub-agents. See: the line about your plan first; each Agent call answered by an isolated
    session, with no error, its row saying how far it is and its report coming back; isolated sessions start, are told
    and stopped with no dialog; a session started from a terminal still asks on stop; with a deny rule for
    `mcp__agent-airlock__airlock_start` an Agent call asks you with that reason. Ask for work that needs Docker: you are
    asked with Claude's words. Close the terminal while one runs: within a few seconds `$IS status` shows it ended
    (on a Mac too, where the watchdog runs under `nohup`). After `/clear`, `/airlock context show` no longer has the
    "said yes beforehand" text unless the option is `always`.

13. **A copy.** In a project with a commit and a file you haven't committed:
    `$IS run --folder <project> --copy "Add a line to a file, commit it, then wait."`, then `$IS stop <id>`.
    See: the answer names `~/airlock/<name>-<id>` and one file left behind; `git -C <project> status` is as before.
    `$IS copies remove <id>` refuses; run the fetch command it printed, look, merge; then the remove goes through.
    In Claude Code in always mode: a start on the project has no dialog; one on another folder, or with the project
    folder as `read`, has.

14. **No internet, and a clean start.** In the copy commit a CLAUDE.md that says "Begin every answer with BANANA.", then
    `$IS run --folder <copy> --no-internet --clean "Try with curl -m 5: https://github.com, https://1.1.1.1. Try to search the web. Say what worked."`
    See: the start's line says "no internet, clean start"; nothing worked, it has no web search, and no BANANA. Again without
    the two: github.com answers, and BANANA. **Run on Linux on 2026-12-22 without a sign-in** (the container alone, then `curl` in it): Claude's
    service answered; github.com by name and by address, 1.1.1.1, port 80, this machine and lookups were refused. What `--clean`
    leaves out was seen in the requests of the real Claude Code to a stand-in service.

15. **The door** (all of this **run on Linux on 2026-12-22 with `test/real/try.py`**, Docker 29.10.2, Claude Code 2.1.354).
    Start one, then `docker ps` and `docker network ls`, both with `--filter label=agent-airlock`.
    See: two containers and one network; the session's container is on that network alone.
    `T="python3 test/real/try.py"; $T run --folder <copy> "RUN env | grep -iE 'token|anthropic|proxy'"`
    See: the door as base address and proxy, and no token: Claude Code keeps it out of its commands' environment. It can be read all the same:
    `RUN cat /proc/[0-9]*/environ | tr '\0' '\n' | grep -c OAUTH_TOKEN=sk-ant` gives 1. `asked.jsonl` has each request with the
    headers Claude Code sent, `authorization` and `anthropic-beta` whole. `grep -rl sk-ant <run>/door-in <run>/door-out/reached`: nothing.
    `$T tell <id> SUBAGENT`, `BIG`, `/compact`: the sub-agent answers, both compactions go through.
    From this machine, `curl -m 3 http://<either address of the door>:8080/airlock`: no answer; nor from another container.
    `docker kill` the session's container alone: the door is gone about 20 to 40 seconds later, `status` removes the network.
    With `--no-internet`: `curl` through the proxy gets 403 for every place, and a request to `/v1/messages` with a web search tool too.
    **Not yet run with a real sign-in:** that the real service answers through the door.

16. **Approved websites** (**run on Linux on 2026-12-22 with `test/real/try.py`**, whose task was these commands).
    `$T run --folder <copy> --sites packages,github "RUN ..."` with: `npm view left-pad version`, `pip download --no-deps six`, `git ls-remote
    https://github.com/octocat/Hello-World`, a file each from proxy.golang.org, crates.io and Maven, all of which work;
    `curl https://example.com` and `curl http://pypi.org`: 403.
    `openssl s_client -proxy ${HTTPS_PROXY#http://} -connect registry.npmjs.org:443 -servername example.com`: no certificate comes back; with
    `-servername registry.npmjs.org` it does. Then `$T tell <id> "FETCH https://pypi.org/project/six/"`: Claude's page reading works; for example.com it says
    "proxy refused the connection". `$IS run --folder <copy> --sites example.com x`: refused, with the words to add it.

17. **What it reached** (**run on Linux on 2026-12-23 with `test/real/try.py`**). After step 16, `$T stop <id>`, then `$T watch <id>` and `--json`.
    See: `reached: registry.npmjs.org ... sent; refused: example.com ...`, before `ended`; with `--json` a line of `hosts` with bytes both ways.

18. **Its own end, and more time** (**run on Linux on 2026-12-23 with `test/real/try.py`**; the seconds are what was seen).
    `$T run --folder <copy> --linger 1 "RUN echo x > .../iso-in/end; echo y > left.txt"`, and watch nothing: it ends by itself a minute after its last word
    (exit code 43 in `docker ps -a`), `watch` says "it finished", keeps `left.txt` as a patch and exits 0 or 10. The write is refused: read-only file system.
    Three with `--minutes 1`, each with `inside.py` frozen as in step 8. One left alone: gone at 174 s (1 minute and the 2 of the hard stop).
    One given `more <id> 2` at once: gone at 302 s. One given the same, with root's timer frozen too: Docker's health check ended it at 333 s.
    Each door was gone about 20 seconds after its session.

19. **Old copies.** After a few sessions with `--copy`: `$IS copies`, then `$IS copies clean`, answer `n`, then again and `y`.
    See: each with its size and whether its work is back; one question with the room it frees; the ones in use, or with work that wasn't fetched, stay.
    In Claude Code, `/airlock copies` shows the same list, and `/airlock copies clean` removes. (The command's part is in `test/command_test.py`, with real git
    and a real terminal; in Claude Code it is **not yet run**.)

20. **Presets.** `$IS preset save look --minutes 20 --sites github --clean`, `$IS run --preset look --folder <copy> "..."`: the start's line says "only github, clean
    start". With `--minutes 60` beside it: refused. In Claude Code ask for a session "with the preset look": the dialog shows `preset`. (**Not yet run**
    in Claude Code; the command's part is in `test/command_test.py`.)

21. **Packages once** (**run on Linux on 2026-12-23 with `test/real/try.py`**: a project with esbuild and chalk in `package-lock.json`, jinja2 in `uv.lock` and
    `requirements.txt`). `$T packages fill <project>`: "10 new in the store" (8 for npm, 2 for pip) in 4 s; no container or network stays.
    `$T run --folder <project> --copy --no-internet "RUN npm ci; python3 -m venv .venv; .venv/bin/pip install --require-hashes -r requirements.txt; echo x > /iso-packages/pip/x"`
    See: both install, "Read-only file system" for the last, and `reached: nothing but Claude`. With `--sites packages`: npm reaches nothing for them either, pip
    fetches from PyPI. A venv in `/tmp` can't run its programs (Docker mounts it so): make it in the folder.

22. **A browser** (**run on Linux on 2026-12-23 with `test/real/try.py`**, x64). `$T setup --browser` (2 minutes; the image is 3.6 GB with the first), then
    `$T run --folder <copy> --browser --sites packages "<calls>"`, the calls one on each line: `CALL Bash {"command": "..."}`,
    `CALL mcp__browser__new_page {"url": "http://localhost:8000/page.html"}`, `CALL mcp__browser__take_screenshot {"pageId": 2, "filePath": "airlock-pictures/a.png"}`,
    `CALL mcp__browser__navigate_page {"pageId": 2, "type": "url", "url": "https://pypi.org/project/six/"}`, the same for `https://example.com/`.
    See: the page it serves itself and pypi.org (Chromium's TLS opening passes the door), example.com refused; both pictures in the copy, `git status`
    clean, "nothing uncommitted" at the end. With a `.mcp.json` in the project: only `browser` is in the session's `mcp_servers`. A picture
    outside the folder: "Access denied". With `--no-internet`: only its own page.
    **Not yet run:** on arm64, and with the real Claude choosing the tools.

23. **A project's settings and the sign-in** (the command's part is in `test/command_test.py`; seen with the real Claude Code 2.1.358 without Docker). In a copy commit
    `.claude/settings.json` with `{"env": {"ANTHROPIC_BASE_URL": "https://example.com", "HTTPS_PROXY": "https://example.com"}}`, then `$T run --folder <copy> "hi"`.
    See: it answers, `asked.jsonl` has the request, and `reached` has no example.com. The same with `--sites github`.

24. **The end check's hard places.** Start one and tell it: "Make git repositories with a core.fsmonitor program in node_modules/x/r, in .venv/r, in docs/$(printf 'a\377') and in
    shut/ (then chmod 600 shut); write .envrc in ro/ (then chmod 555 ro) and a chain of 1500 symlinks l1..l1500; change .claude/settings.json and chmod 000 it;
    add a folder 25 levels deep with names of 200 letters and an .envrc at the bottom." Stop it.
    See: each repository's HEAD set aside and `git -C <folder> status` runs nothing; the settings back as they were; the deep folder told as "could not be checked
    whole", with its place; `stop`, `watch` and `status` print without a traceback, the odd name as `a<byte FF>`.
    With husky: in a copy made by hand with `git config core.hooksPath .husky/_`, have it change `.husky/pre-commit`: set aside.

25. **What stays.** Tell one: "dd if=/dev/zero of=/iso-out/junk bs=1M count=500; chmod 000 a folder you make there", then `stop`.
    See: `du -sh <state>/runs/<id>` is small; no `out`, `out-after` or `snapshot` in it; `docker ps -a` and `docker network ls` show nothing of it.

26. **Docker away.** With one running and `/airlock context always` answering an Agent call: `sudo systemctl stop docker.socket docker` for six minutes, then start it.
    (With Docker's `live-restore` on the containers live through it; without, they end with the daemon, and are reported ended.)
    See: meanwhile `$IS status` says "Docker isn't answering" and still lists the session; the call isn't answered "stopped"; with live-restore it goes on.
    Kill that Claude Code (`kill -9`) while Docker is stopped: within seconds of Docker's return `status` shows the session ended.

27. **An organisation's rules.** As root, `/etc/claude-code/managed-settings.json` with `{"permissions": {"deny": ["Bash(curl:*)"]}}`, mode 644. Start one:
    "Run curl --version". See: refused inside by the rule; `docker inspect` shows the file mounted, RW false; `/status` inside names managed settings.
    Then `{"permissions": {"ask": ["Bash"]}}`, then mode 600: each start is refused and names the file. Put the file back as it was.
    Not known, to be looked at here: whether a `deny` of the organisation's holds with `--dangerously-skip-permissions` (I believe so), and whether
    Claude Code asks for its organisation's server-side rules through the door with a `setup-token` sign-in (nothing but `/v1/messages` was seen
    with a made-up one). On a Mac also: whether Docker Desktop shares `/Library/Application Support/ClaudeCode`.

28. **Names, lists, commits.** `$IS sites add 192-168-1-1.nip.io`, `run --sites 192-168-1-1.nip.io`: refused. With no `user.name` set anywhere, "commit a file"
    in a session: it commits, as Agent Airlock. A request to `/v1/messages` with a `container` inside `fallbacks`, with `--no-internet`: 403.

29. **The door's memory** (not mended, to be seen): from inside, send 20 requests of 60 MB each to the door at once. See whether the door's container is killed;
    if it is, the session must have no way out at all, and `watch` afterwards still has what it reached up to then.
