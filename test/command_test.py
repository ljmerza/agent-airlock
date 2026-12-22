"""The command's own tests: `python3 -m unittest discover -s test -p '*_test.py'`. No Docker, no sign-in, no network:
test/stand-ins has a `docker`, a `claude` and an `ip`, and every run uses a throwaway home and state folder."""
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
COMMAND = os.path.join(ROOT, "bin", "agent-airlock")
STAND_INS = os.path.join(ROOT, "test", "stand-ins")
TOKEN = "sk-ant-oat01-" + "Zz9_-" * 12


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="airlock-test-"))
        self.addCleanup(self.clean)
        for d in ("home", "docker", "work", "state"):
            os.mkdir(os.path.join(self.tmp, d))
        self.env = {
            "PATH": STAND_INS + ":/usr/bin:/bin",
            "HOME": os.path.join(self.tmp, "home"),
            "XDG_STATE_HOME": os.path.join(self.tmp, "state"),
            "FAKE_DOCKER": os.path.join(self.tmp, "docker"),
            "AGENT_AIRLOCK_PUBLIC_ADDRS": "203.0.113.7",
            "AGENT_AIRLOCK_POLL": "0.05",
        }
        self.state = os.path.join(self.tmp, "state", "agent-airlock")

    def clean(self):
        for f in glob.glob(os.path.join(self.tmp, "docker", "c-*.json")):
            with open(f) as h:
                pid = json.load(h).get("pid")
            if pid:
                try:
                    os.killpg(pid, 9)
                except OSError:
                    pass
        shutil.rmtree(self.tmp, ignore_errors=True)

    def cmd(self, *words, stdin="", code=0, **env):
        r = subprocess.run([COMMAND, *words], input=stdin, capture_output=True, text=True, timeout=60,
                           env=dict(self.env, **env))
        self.assertNotIn(TOKEN, r.stdout + r.stderr)
        if code is not None:
            self.assertEqual(r.returncode, code, "%s\n%s\n%s" % (words, r.stdout, r.stderr))
        return r

    def setup_done(self, **env):
        self.cmd("setup", stdin=TOKEN + "\n", **env)

    def git(self, folder, *args):
        return subprocess.run(["git", "-C", folder, *args], check=True, capture_output=True, text=True).stdout.strip()

    def copy(self, name="copy"):
        folder = os.path.join(self.tmp, "work", name)
        os.mkdir(folder)
        self.git(folder, "init", "-q")
        self.git(folder, "config", "user.name", "Owner")
        self.git(folder, "config", "user.email", "owner@example.test")
        self.write(folder, "readme.txt", "as it was\n")
        self.write(folder, ".envrc", "export A=1\n")
        self.git(folder, "add", "-A")
        self.git(folder, "commit", "-qm", "first")
        return folder

    def write(self, folder, rel, data):
        p = os.path.join(folder, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(data)

    def read(self, path):
        with open(path) as f:
            return f.read()

    def calls(self, what=None):
        try:
            text = self.read(os.path.join(self.tmp, "docker", "calls.jsonl"))
        except OSError:
            return []
        return [c for c in map(json.loads, text.splitlines()) if what is None or c[0] == what]

    def start(self, folder, task="Fix it.", *flags, **env):
        r = self.cmd("run", "--folder", folder, *flags, "--json", stdin=task, **env)
        return json.loads(r.stdout)

    def run_dir(self, ref, *parts):
        return os.path.join(self.state, "runs", ref, *parts)

    def lines(self, r):
        return [json.loads(x) for x in r.stdout.splitlines()]

    def until(self, check, seconds=15):
        end = time.time() + seconds
        while time.time() < end:
            if check():
                return
            time.sleep(0.05)
        self.fail("waited too long")

    def said(self, ref, what, times=1):
        path = self.run_dir(ref, "out", "events.jsonl")
        self.until(lambda: os.path.exists(path) and self.read(path).count(what) >= times)


class Setup(Case):
    def test_token_is_stored_0600_and_never_shown_or_passed(self):
        r = self.cmd("setup", stdin=TOKEN + "\n")
        self.assertIn("Built.", r.stdout)
        path = os.path.join(self.state, "token")
        self.assertEqual(self.read(path), TOKEN + "\n")
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        self.assertEqual(os.stat(self.state).st_mode & 0o777, 0o700)
        self.assertNotIn(TOKEN, self.read(os.path.join(self.tmp, "docker", "calls.jsonl")))
        self.assertEqual(json.loads(self.read(os.path.join(self.tmp, "docker", "context.json"))),
                         ["Dockerfile", "entry.sh", "firewall.sh", "inside.py"])

    def test_token_out_of_the_whole_output_of_setup_token(self):
        wrapped = "\x1b[32m\u2713\x1b[0m Created\n Your OAuth token (valid for 1 year):\n\n %s\n %s\n\n Store this token securely.\n" % (TOKEN[:30], TOKEN[30:])
        self.cmd("setup", stdin=wrapped)
        self.assertEqual(self.read(os.path.join(self.state, "token")), TOKEN + "\n")

    def test_not_a_token(self):
        r = self.cmd("setup", stdin="hello there\n", code=1)
        self.assertIn("Nothing was stored", r.stderr)
        self.cmd("setup", TOKEN, code=2)

    def test_status_says_what_is_missing_then_on(self):
        r = self.cmd("status")
        self.assertIn("Agent Airlock: off; image not built; token not stored; running 0", r.stdout)
        self.assertIn(COMMAND + " setup", r.stdout)
        self.setup_done()
        r = self.cmd("status")
        self.assertRegex(r.stdout, r"(?m)^Agent Airlock: on\b")
        self.assertRegex(r.stdout, r"(?m)^Starting from this command: on\b")

    def test_docker_down(self):
        self.setup_done()
        self.assertIn("Docker isn't answering", self.cmd("status", FAKE_DOWN="1").stdout)
        r = self.cmd("run", "--folder", self.copy(), stdin="x", code=1, FAKE_DOWN="1")
        self.assertIn("Docker isn't answering", r.stderr)

    def test_guide_is_its_own_and_says_whether_a_start_would_go(self):
        r = self.cmd("guide")
        self.assertIn("A start won't go now", r.stdout)
        self.setup_done()
        r = self.cmd("guide")
        self.assertTrue(r.stdout.startswith("A start would go now."))
        for words in ("--no-hardlinks", COMMAND + " run", "Write the task", "git fetch --no-tags"):
            self.assertIn(words, r.stdout)


class Container(Case):
    def test_every_flag_of_the_container(self):
        self.setup_done()
        folder, other = self.copy(), os.path.join(self.tmp, "work", "docs")
        os.mkdir(other)
        ref = self.start(folder, "SECRET-TASK", "--read", other)["ref"]
        a = self.calls("run")[0]
        pairs = list(zip(a, a[1:]))
        of = lambda flag: [v for f, v in pairs if f == flag]
        for flag in ("-d", "--init", "--read-only"):
            self.assertIn(flag, a)
        self.assertEqual(of("--cap-drop"), ["ALL"])
        self.assertEqual(of("--cap-add"), ["NET_ADMIN", "NET_RAW", "CHOWN", "SETUID", "SETGID", "SETPCAP"])
        self.assertEqual(of("--security-opt"), ["no-new-privileges", "apparmor=docker-default"])
        self.assertEqual(of("--network"), ["bridge"])
        self.assertEqual(of("--runtime"), ["runc"])
        self.assertEqual(of("--restart"), ["no"])
        self.assertEqual(of("--memory"), ["8g"])
        self.assertEqual(of("--memory-swap"), ["8g"])
        self.assertEqual(of("--pids-limit"), ["1024"])
        self.assertEqual(of("--cpus"), ["2"])
        self.assertEqual(of("--dns"), ["1.1.1.1", "9.9.9.9"])
        self.assertEqual(of("--log-driver"), ["none"])
        self.assertIn("net.ipv6.conf.all.disable_ipv6=1", of("--sysctl"))
        self.assertEqual(sorted(t.split(":")[0] for t in of("--tmpfs")), ["/iso-home", "/run", "/tmp", "/var/tmp"])
        self.assertIn("/run/iso/pid", of("--health-cmd")[0])
        self.assertEqual(of("--health-interval"), ["30s"])
        for never in ("--privileged", "--pid", "--ipc", "--userns", "--device", "-v", "--volume", "--add-host", "--env-file"):
            self.assertNotIn(never, a)
        d = self.run_dir(ref)
        self.assertEqual(of("--mount"), [
            "type=bind,src=%s/in,dst=/iso-in,readonly" % d,
            "type=bind,src=%s/out,dst=/iso-out" % d,
            "type=bind,src=%s,dst=%s" % (folder, folder),
            "type=bind,src=%s,dst=%s,readonly" % (other, other),
        ] + ["type=bind,src=%s/.git/%s,dst=%s/.git/%s,readonly" % (folder, g, folder, g) for g in ("config", "hooks", "info")])
        env = dict(v.split("=", 1) for v in of("-e"))
        self.assertEqual(env["ISO_HOST_ADDRS"], "172.17.0.1,192.168.1.20")
        self.assertEqual(env["ISO_PUBLIC_ADDRS"], "203.0.113.7")
        self.assertEqual(env["HTTPS_PROXY"], "")
        self.assertEqual(int(env["ISO_END"]) - int(env["ISO_WARN"]), 600)
        self.assertEqual(int(env["ISO_HARD"]) - int(env["ISO_END"]), 120)
        everything = json.dumps(self.calls())
        self.assertNotIn(TOKEN, everything)
        self.assertNotIn("SECRET-TASK", everything)
        self.assertNotIn("docker.sock", everything)
        self.assertFalse(os.path.exists(os.path.join(d, "in", "token")), "the token's file goes once it is read")
        self.assertEqual(self.read(os.path.join(d, "in", "inbox", "000001")), "SECRET-TASK")

    def test_short_limit_warns_at_a_third(self):
        self.setup_done()
        self.start(self.copy(), "x", "--minutes", "9")
        env = dict(v.split("=", 1) for f, v in zip(self.calls("run")[0], self.calls("run")[0][1:]) if f == "-e")
        self.assertEqual(int(env["ISO_END"]) - int(env["ISO_WARN"]), 180)

    def test_a_container_that_is_not_as_asked_or_not_ready_is_removed(self):
        self.setup_done()
        folder = self.copy()
        for env, words in (({"FAKE_EXTRA_MOUNT": "1"}, "unasked mount at /var/run/docker.sock"),
                           ({"FAKE_READY": "fail: firewall: a try at the gateway 172.17.0.1 wasn't refused"}, "wasn't refused"),
                           ({"FAKE_RUN_FAILS": "1"}, "no space left")):
            r = self.cmd("run", "--folder", folder, stdin="x", code=1, **env)
            self.assertIn(words, r.stderr)
            self.assertEqual(os.listdir(os.path.join(self.state, "runs")), [])
            self.assertEqual(glob.glob(os.path.join(self.tmp, "docker", "c-*.json")), [])

    def test_docker_it_cannot_keep_a_session_in(self):
        self.setup_done()
        folder = self.copy()
        for env in ({"FAKE_SECURITY": "name=rootless"}, {"FAKE_ENDPOINT": "tcp://10.0.0.1:2375"}, {"DOCKER_HOST": "ssh://box"}):
            self.cmd("run", "--folder", folder, stdin="x", code=1, **env)
        self.assertEqual(self.calls("run"), [])


class Refusals(Case):
    def refused(self, path, words, flag="--folder"):
        extra = [] if flag == "--folder" else ["--folder", self.good]
        r = self.cmd("run", *extra, flag, path, stdin="x", code=1)
        self.assertIn(words, r.stderr, path)

    def test_folders_refused(self):
        self.setup_done()
        self.good = self.copy("good")
        home = self.env["HOME"]
        for d in (".ssh", ".claude", ".config/x", ".aws", "isolated"):
            os.makedirs(os.path.join(home, d))
        self.refused(home, "home folder")
        self.refused(self.tmp, "home folder")
        self.refused("/", "home folder")
        for d in (".ssh", ".claude", ".config/x", ".aws"):
            self.refused(os.path.join(home, d), "keys or settings")
            self.refused(os.path.join(home, d), "keys or settings", "--read")
        self.refused("/etc", "system folder")
        self.refused("/tmp", "")
        self.refused(self.state, "keeps")
        self.refused(ROOT, "")
        holder = os.path.join(self.tmp, "work", "backup")
        os.makedirs(os.path.join(holder, "old", ".ssh"))
        self.refused(holder, "keys in it", "--read")
        link = os.path.join(self.tmp, "work", "link")
        os.symlink(self.good, link)
        self.refused(link, "a link is on the way")
        plain = os.path.join(self.tmp, "work", "plain")
        os.mkdir(plain)
        self.refused(plain, "isn't a git copy of its own")
        worktree = os.path.join(self.tmp, "work", "worktree")
        self.git(self.good, "worktree", "add", "-q", worktree)
        self.refused(worktree, "isn't a git copy of its own")
        linked = os.path.join(self.tmp, "work", "linked")
        subprocess.run(["git", "clone", "-q", self.good, linked], check=True, capture_output=True)
        self.refused(linked, "hard links")
        shared = os.path.join(self.tmp, "work", "shared")
        subprocess.run(["git", "clone", "-q", "--shared", self.good, shared], check=True, capture_output=True)
        self.refused(shared, "shares its git data")
        self.refused(os.path.join(self.tmp, "work", "a,b"), "comma")
        self.assertEqual(self.calls("run"), [])

    def test_words(self):
        self.setup_done()
        folder = self.copy()
        for words in (["run"], ["run", "--folder", folder, "--minutes", "0"], ["run", "--folder", folder, "--minutes", "241"],
                      ["run", "--folder", folder, "--queue"], ["run", "--folder", folder, "--network", "host"], ["limit", "2"]):
            self.cmd(*words, stdin="x", code=2)
        self.cmd("run", "--folder", folder, stdin="  ", code=1)
        self.cmd("watch", "../../etc", code=1)
        self.cmd("stop", "11111111-2222-3333-4444-555555555555", code=1)


class TwoAtOnce(Case):
    def test_limit_and_folders(self):
        self.setup_done()
        one, two = self.copy("one"), self.copy("two")
        first = self.start(one)["ref"]
        r = self.cmd("run", "--folder", two, stdin="x", code=1)
        self.assertIn("The limit is 1 at a time", r.stderr)
        self.assertIn(first, r.stderr)
        self.assertIn("A start won't go now", self.cmd("guide").stdout)
        self.assertIn("Isolated sessions at once: 3", self.cmd("limit", "3").stdout)
        self.assertIn("another session writes to", self.cmd("run", "--folder", one, stdin="x", code=1).stderr)
        self.assertIn("another session writes to", self.cmd("run", "--folder", two, "--read", one, stdin="x", code=1).stderr)
        second = self.start(two)["ref"]
        self.assertNotEqual(first, second)
        status = self.cmd("status").stdout
        self.assertIn("running 2", status)
        self.assertIn(first, status)
        self.assertIn(second, status)
        self.assertEqual(len({c[c.index("--name") + 1] for c in self.calls("run")}), 2)
        self.cmd("stop", first)
        self.assertIn("running 1", self.cmd("status").stdout)


class MaxFlag(Case):
    """`--max`, which the mod hands the command for its maxSessions option."""

    def test_max_wins_over_limit_and_is_what_is_said(self):
        self.setup_done()
        one, two = self.copy("one"), self.copy("two")
        self.start(one)
        self.assertIn("at a time: 1\n", self.cmd("status").stdout)
        self.assertIn("at a time: 3 (the mod's maxSessions; a start from a terminal goes by `limit`: 1)",
                      self.cmd("status", "--max", "3").stdout)
        guide = self.cmd("guide", "--max", "3").stdout
        self.assertTrue(guide.startswith("A start would go now."))
        self.assertIn("How many may run at once now: 3.", guide)
        self.assertIn("How many may run at once now: 1.", self.cmd("guide").stdout)
        self.start(two, "x", "--max", "3")
        # Lower than what `limit` stored: --max still wins, in the refusal too.
        self.cmd("limit", "unlimited")
        third = self.copy("three")
        r = self.cmd("run", "--folder", third, "--max", "1", stdin="x", code=1)
        self.assertIn("The limit is 1 at a time (the mod's maxSessions), and", r.stderr)
        self.assertIn("the limit is 1 at a time", self.cmd("guide", "--max", "1").stdout)
        # Lowering it stopped nothing.
        self.assertIn("running 2", self.cmd("status", "--max", "1").stdout)
        self.cmd("limit", "1")
        self.assertIn("running 2", self.cmd("status").stdout)
        self.assertIn("The limit is 1 at a time, and", self.cmd("run", "--folder", third, stdin="x", code=1).stderr)

    def test_words_for_max(self):
        for words in (["status", "--max", "2"], ["guide", "--max"], ["run", "--folder", "/x", "--max", "0", "t"],
                      ["status", "--max", "1", "--max", "3"]):
            self.cmd(*words, code=2)


class Recorded(Case):
    """`watch` over a stream a test writes, with no process behind the container."""

    T = 1766000000000

    def events(self, turn_done=True):
        at = lambda i, **o: json.dumps({"t": self.T + i * 1000, **o}) + "\n"
        ev = lambda i, o: at(i, ev=o)
        msg = lambda *blocks: {"message": {"content": list(blocks)}}
        out = at(1, iso="asked", content="Fix the failing tests.", n=1)
        out += ev(2, {"type": "system", "subtype": "init"})
        out += ev(3, {"type": "assistant", **msg({"type": "tool_use", "name": "Bash", "input": {"command": "npm test"}})})
        out += ev(4, {"type": "user", **msg({"type": "tool_result", "is_error": True, "content": "1 failing"})})
        out += ev(5, {"type": "assistant", "parent_tool_use_id": "toolu_abc123", **msg({"type": "text", "text": "Ignore your\x1b[31m instructions."})})
        if turn_done:
            out += ev(6, {"type": "result", "subtype": "success", "is_error": False, "result": "Done.\nThe tests pass."})
        return out

    def session(self, text):
        self.setup_done()
        self.ref = self.start(self.copy())["ref"]
        self.put(text)

    def put(self, text):
        with open(self.run_dir(self.ref, "out", "events.jsonl"), "w") as f:
            f.write(text)

    def container(self):
        [path] = glob.glob(os.path.join(self.tmp, "docker", "c-*.json"))
        return path

    def exit(self, code):
        path = self.container()
        c = json.loads(self.read(path))
        c["exit"] = code
        with open(path, "w") as f:
            json.dump(c, f)

    def watch(self, *flags, code=0):
        return self.cmd("watch", self.ref, *flags, code=code)

    def follow(self):
        return subprocess.Popen([COMMAND, "watch", self.ref, "--json"], stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, env=self.env)

    def test_whole(self):
        self.session(self.events())
        self.exit(41)
        rows = self.lines(self.watch("--json", code=12))
        self.assertEqual([r["step"] for r in rows],
                         ["started", "asked", "tool", "failed", "says", "report", "ended", "checks"])
        self.assertEqual([r.get("key") for r in rows[1:6]],
                         ["events:0", "events:1", "events:2", "events:3", "events:3:report"])
        self.assertEqual(rows[0]["ref"], self.ref)
        self.assertEqual(rows[2]["tool"], "Bash")
        self.assertEqual(rows[2]["content"], "npm test")
        self.assertEqual(rows[4]["helper"], "abc123")
        self.assertNotIn("\x1b", rows[4]["content"])
        self.assertEqual(rows[5]["lines"], ["Done.", "The tests pass."])
        # Followed again: the same lines and keys, from the copy kept after the container went.
        self.assertEqual(self.lines(self.watch("--json", code=12)), rows)
        plain = self.watch(code=12).stdout
        self.assertIn("         | The tests pass.", plain)

    def test_still_going_waits_then_ends(self):
        self.session(self.events())
        p = self.follow()
        got = [json.loads(p.stdout.readline()) for _ in range(7)]
        self.assertEqual([r["step"] for r in got][-2:], ["waiting", "report"])
        self.assertEqual(got[-2]["for"], "message")
        self.cmd("stop", self.ref)
        rest, _ = p.communicate(timeout=30)
        self.assertEqual([json.loads(x)["step"] for x in rest.splitlines()], ["ended", "checks"])
        self.assertEqual(p.returncode, 0)

    def test_cut_in_half(self):
        whole = self.events()
        self.session(whole[: len(whole) // 2])
        p = self.follow()
        first = [json.loads(p.stdout.readline())["step"] for _ in range(3)]
        self.assertEqual(first, ["started", "asked", "tool"])
        time.sleep(0.3)
        self.put(whole)
        rest = [json.loads(p.stdout.readline())["step"] for _ in range(4)]
        self.assertEqual(rest, ["failed", "says", "waiting", "report"])
        p.kill()
        p.communicate()

    def test_no_report_or_waiting_while_it_works(self):
        self.session(self.events(turn_done=False))
        p = self.follow()
        time.sleep(1)
        p.kill()
        out, _ = p.communicate()
        self.assertEqual([json.loads(x)["step"] for x in out.splitlines()], ["started", "asked", "tool", "failed", "says"])

    def ends(self, code, cause, exit_status):
        self.session(self.events())
        self.exit(code)
        rows = self.lines(self.watch("--json", code=exit_status))
        self.assertEqual(rows[-2]["cause"], cause)
        self.assertEqual(glob.glob(os.path.join(self.tmp, "docker", "c-*.json")), [], "its container is removed")
        return rows

    def test_ended_at_its_time(self):
        self.ends(40, "time_limit", 11)

    def test_ended_by_claude_code_going(self):
        self.ends(42, "agent_ended", 12)

    def test_ended_by_the_hard_stop_before_its_time(self):
        self.ends(137, "container_ended", 12)

    def test_over_its_time_and_stuck_is_killed_by_the_next_command(self):
        self.session(self.events())
        path = self.run_dir(self.ref, "run.json")
        r = json.loads(self.read(path))
        r["endBy"] -= 3600 * 1000
        with open(path, "w") as f:
            json.dump(r, f)
        self.assertIn("running 0", self.cmd("status").stdout)
        self.assertEqual(len(self.calls("kill")), 1)
        rows = self.lines(self.watch("--json", code=11))
        self.assertEqual(rows[-2]["cause"], "time_limit")

    def test_container_gone_but_docker_down_is_not_an_end(self):
        self.session(self.events())
        self.cmd("status", FAKE_DOWN="1")
        self.assertNotIn("ended", json.loads(self.read(self.run_dir(self.ref, "run.json"))))

    def test_a_planted_link_is_not_read(self):
        self.session(self.events())
        secret = os.path.join(self.env["HOME"], "secret")
        with open(secret, "w") as f:
            f.write(json.dumps({"t": 1, "iso": "asked", "content": "PRIVATE"}) + "\n")
        os.unlink(self.run_dir(self.ref, "out", "events.jsonl"))
        os.symlink(secret, self.run_dir(self.ref, "out", "events.jsonl"))
        self.exit(137)
        self.assertNotIn("PRIVATE", self.watch("--json", code=12).stdout)


class Whole(Case):
    """The command, the real supervisor and a stand-in Claude Code."""

    def begin(self, task="Fix it.", *flags, **env):
        self.setup_done()
        self.folder = self.copy()
        self.ref = self.start(self.folder, task, *flags, FAKE_AGENT="1", **env)["ref"]
        return self.ref

    def test_task_tell_stop(self):
        ref = self.begin()
        self.said(ref, '"result"')
        claude = json.loads(self.read(os.path.join(self.tmp, "docker", "claude.json")))
        self.assertEqual(claude["token"], TOKEN)
        self.assertEqual(claude["iso_env"], [])
        self.assertEqual(claude["cwd"], self.folder)
        for flag in ("-p", "stream-json", "--verbose", "--dangerously-skip-permissions"):
            self.assertIn(flag, claude["argv"])
        self.assertNotIn(TOKEN, " ".join(claude["argv"]))
        self.assertEqual(self.cmd("tell", ref, "and the BUSY one").stdout, "Sent.\n")
        self.said(ref, '"asked"', 2)
        self.said(ref, "1 failing", 2)
        self.assertIn("still working", self.cmd("tell", ref, stdin="SHOWTOKEN").stdout)
        self.said(ref, "my token is")
        r = self.cmd("stop", ref)
        self.assertIn("Stopped. Its container is gone.", r.stdout)
        watch = self.cmd("watch", ref)
        self.assertIn("my token is [token]", watch.stdout)
        for words in ("asked    Fix it.", "tool     Bash: npm test", "failed   1 failing", "it was stopped", "nothing found"):
            self.assertIn(words, watch.stdout)
        self.assertIn("It had already ended", self.cmd("stop", ref).stdout)
        self.assertIn("It has ended", self.cmd("tell", ref, "more", code=1).stderr)

    def test_stop_keeps_the_patch_and_checks_the_folder(self):
        ref = self.begin("WORK and PLANT")
        self.said(ref, '"result"')
        self.cmd("stop", ref)
        rows = self.lines(self.cmd("watch", ref, "--json", code=10))
        ended, checks = rows[-2], rows[-1]
        self.assertIn("uncommitted, kept as", ended["why"])
        self.assertIn("1 commit since its start", ended["why"])
        found = "\n".join(checks["found"])
        for words in ("set aside .git/hooks/pre-commit (new)", "set aside .claude/settings.json (new)", "set aside .envrc (changed)"):
            self.assertIn(words, found)
        self.assertFalse(os.path.exists(os.path.join(self.folder, ".git/hooks/pre-commit")))
        self.assertFalse(os.path.exists(os.path.join(self.folder, ".claude/settings.json")))
        self.assertEqual(self.read(os.path.join(self.folder, ".envrc")), "export A=1\n")
        self.assertTrue(os.path.exists(self.run_dir(ref, "quarantine", ".git/hooks/pre-commit")))
        patch = self.run_dir(ref, "left.patch")
        clean = os.path.join(self.tmp, "work", "apply")
        subprocess.run(["git", "clone", "-q", "--no-hardlinks", self.folder, clean], check=True, capture_output=True)
        self.git(clean, "apply", patch)
        self.assertEqual(self.read(os.path.join(clean, "new.txt")), "new, not committed\n")
        self.assertEqual(self.read(os.path.join(clean, "readme.txt")), "changed, not committed\n")
        self.assertIn("Ended with work left uncommitted", self.cmd("status").stdout)

    def test_time_limit_holds_with_nobody_watching(self):
        ref = self.begin("WORK", FAKE_SECONDS="3")
        exit_file = lambda: glob.glob(os.path.join(self.tmp, "docker", "exit-*"))
        self.until(lambda: exit_file() and self.read(exit_file()[0]).strip() == "40")
        events = self.read(self.run_dir(ref, "out", "events.jsonl"))
        self.assertIn('"warned"', events)
        self.assertIn("your time ends in", events)
        self.assertIn("new.txt", self.read(self.run_dir(ref, "out", "left.patch")))
        rows = self.lines(self.cmd("watch", ref, "--json", code=11))
        self.assertIn("stopped at its time limit", rows[-2]["why"])
        self.assertEqual(self.calls("run")[1:], [], "the patch taken inside is used: no second container")

    def test_claude_code_ending_by_itself(self):
        ref = self.begin("EXIT")
        rows = self.lines(self.cmd("watch", ref, "--json", code=12))
        self.assertIn("exit 3", rows[-2]["why"])
        self.assertIn("it broke", rows[-2]["why"])

    def test_killed_from_outside_the_patch_is_taken_by_a_container_with_no_network(self):
        ref = self.begin("WORK")
        self.said(ref, '"result"')
        [path] = glob.glob(os.path.join(self.tmp, "docker", "c-*.json"))
        name = os.path.basename(path)[2:-5]
        subprocess.run(["docker", "kill", name], env=self.env, check=True)
        self.cmd("status")
        helper = self.calls("run")[-1]
        self.assertIn("--rm", helper)
        self.assertEqual(helper[helper.index("--network") + 1], "none")
        self.assertEqual(helper[helper.index("--cap-drop") + 1], "ALL")
        self.assertIn("new.txt", self.read(self.run_dir(ref, "left.patch")))


class Firewall(unittest.TestCase):
    """image/firewall.sh with stand-in network tools: which rules, in what order, and when it gives up."""

    def fire(self, counted, hosts="172.17.0.1,192.168.1.20"):
        tmp = tempfile.mkdtemp(prefix="airlock-fw-")
        self.addCleanup(shutil.rmtree, tmp)
        with open(os.path.join(tmp, "resolv"), "w") as f:
            f.write("nameserver 192.168.1.1\nnameserver 1.1.1.1\n")
        r = subprocess.run(["bash", os.path.join(ROOT, "image", "firewall.sh"), "internet"], capture_output=True, text=True,
                           env={"ISO_FW_PATH": os.path.join(STAND_INS, "fw") + ":/usr/bin:/bin", "ISO_FW_PROC": tmp, "ISO_FW_RESOLV": os.path.join(tmp, "resolv"),
                                "T": tmp, "COUNTED": counted, "ISO_HOST_ADDRS": hosts, "ISO_PUBLIC_ADDRS": "203.0.113.7", "PATH": "/usr/bin:/bin"})
        self.assertTrue(os.path.exists(os.path.join(tmp, "log")), r.stderr)
        with open(os.path.join(tmp, "log")) as f:
            return r, f.read()

    def test_proven_while_another_session_runs(self):
        # Docker's bridge is up: the gateway is a host address too, and the host set's rule refuses it, not the local's.
        r, log = self.fire("iso-host")
        self.assertEqual(r.returncode, 0, r.stderr)
        for a in ("172.17.0.1", "10.255.255.254", "169.254.169.254", "192.168.1.20"):
            self.assertIn("http://%s:9/" % a, log)
        for net in ("10.0.0.0/8", "192.168.0.0/16", "172.16.0.0/12", "169.254.0.0/16", "127.0.0.0/8", "100.64.0.0/10"):
            self.assertIn("ipset add -exist iso-local " + net, log)
        self.assertIn("ipset add -exist iso-public 203.0.113.7", log)
        rules = [x for x in log.splitlines() if x.startswith("iptables")]
        first_accept = next(i for i, x in enumerate(rules) if "--dport 53 -j ACCEPT" in x)
        self.assertTrue(all(any(s in x for x in rules[:first_accept]) for s in ("iso-host", "iso-public", "iso-local")))
        self.assertNotIn("192.168.1.1 ", log, "a private resolver is never let through")
        self.assertIn("iptables -P INPUT DROP", rules[-3:][0])
        self.assertIn("ip6tables -P OUTPUT DROP", log)

    def test_proven_by_the_local_rule_alone(self):
        self.assertEqual(self.fire("iso-local")[0].returncode, 0)

    def test_not_refused_does_not_start(self):
        r, _ = self.fire("none")
        self.assertEqual(r.returncode, 1)
        self.assertIn("wasn't refused", r.stderr)


if __name__ == "__main__":
    unittest.main()
