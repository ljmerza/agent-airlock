"""The command's own tests: `python3 -m unittest discover -s test -p '*_test.py'`. No Docker, no sign-in, no network:
test/stand-ins has a `docker`, a `claude` and an `ip`, and every run uses a throwaway home and state folder."""
import base64
import contextlib
import glob
import hashlib
import json
import os
import re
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
            "PYTHONPATH": os.path.join(STAND_INS, "py"),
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

    def left(self, *kinds):
        """How many containers (c-*), doors (d-*) or networks (n-*) the stand-in still has."""
        return sum(len(glob.glob(os.path.join(self.tmp, "docker", k + ".json"))) for k in kinds)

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
                         ["Dockerfile", "door.py", "entry.sh", "fetch.py", "firewall.sh", "inside.py", "until.sh"])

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

    def test_an_image_docker_does_not_answer_about_is_not_said_to_be_gone(self):
        self.setup_done()
        said = self.cmd("status", FAKE_IMAGE="silent").stdout
        self.assertIn("Docker isn't answering: Error response from daemon: context deadline exceeded", said)
        self.assertNotIn("The image", said)
        self.assertIn("The image is gone from Docker", self.cmd("status", FAKE_IMAGE="gone").stdout)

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
        net = [n for n in of("--network")]
        self.assertEqual(len(net), 1)
        self.assertRegex(net[0], r"^agent-airlock-[0-9a-f]{20}-net$")
        self.assertEqual([c[:3] for c in self.calls("network")][0], ["network", "create", "--internal"])
        self.assertEqual(of("--runtime"), ["runc"])
        self.assertEqual(of("--restart"), ["no"])
        self.assertEqual(of("--memory"), ["8g"])
        self.assertEqual(of("--memory-swap"), ["8g"])
        self.assertEqual(of("--pids-limit"), ["1024"])
        self.assertEqual(of("--cpus"), ["2"])
        self.assertEqual((of("--cpu-shares"), of("--blkio-weight")), (["64"], ["10"]), "it gives way to what else runs")
        self.assertEqual(of("--dns"), ["127.0.0.1"], "no lookups in there")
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
        self.assertEqual(env["ISO_HOST_ADDRS"], "172.17.0.1,172.30.0.1,192.168.1.20", "its address on the session's network too")
        self.assertEqual((env["ISO_DOOR"], env["ISO_NET"]), ("172.30.0.2:8080", "internet"))
        self.assertEqual(env["ISO_PUBLIC_ADDRS"], "203.0.113.7")
        self.assertEqual(env["HTTPS_PROXY"], "")
        self.assertEqual(int(env["ISO_END"]) - int(env["ISO_WARN"]), 600)
        self.assertEqual(int(env["ISO_HARD"]) - int(env["ISO_END"]), 120)
        self.assertEqual((int(env["ISO_MOST"]) - int(env["ISO_HARD"]), env["ISO_GRACE"], env["ISO_LINGER"]), (210 * 60, "120", "10"))
        everything = json.dumps(self.calls())
        self.assertNotIn(TOKEN, everything)
        self.assertNotIn("SECRET-TASK", everything)
        self.assertNotIn("docker.sock", everything)
        self.assertFalse(os.path.exists(os.path.join(d, "in", "token")), "the token's file goes away once it is read")
        self.assertEqual(self.read(os.path.join(d, "in", "inbox", "000001")), "SECRET-TASK")

    def test_every_flag_of_the_door(self):
        self.setup_done()
        folder = self.copy()
        ref = self.start(folder)["ref"]
        [a] = self.calls("create")
        of = lambda flag: [v for f, v in zip(a, a[1:]) if f == flag]
        for flag in ("--rm", "--init", "--read-only"):
            self.assertIn(flag, a)
        self.assertEqual(of("--cap-drop"), ["ALL"])
        self.assertEqual(of("--cap-add"), ["NET_ADMIN", "NET_RAW", "SETUID", "SETGID", "SETPCAP"])
        self.assertEqual(of("--security-opt"), ["no-new-privileges", "apparmor=docker-default"])
        self.assertEqual(of("--network"), ["bridge"])
        self.assertIn("net.ipv4.ip_forward=0", of("--sysctl"))
        self.assertIn("/run/iso/pid", of("--health-cmd")[0])
        d = self.run_dir(ref)
        self.assertEqual(of("--mount"), [
            "type=bind,src=%s/door-in,dst=/iso-in,readonly" % d, "type=bind,src=%s/door-out,dst=/iso-out" % d,
            "type=bind,src=%s/door-in/resolv.conf,dst=/etc/resolv.conf,readonly" % d], "nothing of the session's folder")
        env = dict(v.split("=", 1) for v in of("-e"))
        self.assertEqual((env["ISO_NET"], env["ISO_DOOR_PORT"], env["ISO_NET_GATEWAY"]), ("internet", "8080", "172.30.0.1"))
        self.assertEqual((env["ISO_HOST_ADDRS"], env["ISO_PUBLIC_ADDRS"]), ("172.17.0.1,192.168.1.20", "203.0.113.7"))
        self.assertEqual(sorted(os.listdir(os.path.join(d, "door-in"))), ["door.json", "go", "resolv.conf"], "no sign-in goes to the door")
        for f in glob.glob(os.path.join(d, "door-*", "*")):
            self.assertNotIn("sk-ant", self.read(f))
        self.assertEqual(a[-1], "door")
        self.assertEqual(self.calls("run")[0][-1], "session")
        self.assertEqual([c for c in self.calls("network") if c[1] == "connect"], [["network", "connect", of("--name")[0][:-5] + "-net", of("--name")[0]]])
        self.assertEqual(self.left("d-*", "n-*"), 2)
        self.cmd("stop", ref)
        self.assertEqual(self.left("c-*", "d-*", "n-*"), 0, "they go with the session")

    def test_no_internet_and_a_clean_start(self):
        self.setup_done()
        shut = self.start(self.copy("shut"), "x", "--no-internet", "--clean")
        self.assertEqual((shut["network"], shut["clean"]), ("claude", True))
        both = lambda n: [dict(v.split("=", 1) for f, v in zip(a, a[1:]) if f == "-e") for a in (self.calls("create")[n], self.calls("run")[n])]
        door, env = both(0)
        self.assertEqual((door["ISO_NET"], door["ISO_CLAUDE_ADDRS"], door["ISO_PUBLIC_ADDRS"]), ("none", "160.79.104.10", ""))
        self.assertEqual((env["ISO_NET"], env["ISO_CLEAN"]), ("none", "1"))
        a = self.calls("create")[0]
        self.assertEqual([v for f, v in zip(a, a[1:]) if f == "--add-host"], ["api.anthropic.com:160.79.104.10"])
        self.assertEqual(self.read(self.run_dir(shut["ref"], "door-in", "resolv.conf")), "nameserver 127.0.0.1\n")
        self.assertIn("no internet, clean start, stops at", self.cmd("status").stdout)
        self.cmd("limit", "3")
        open_ = self.start(self.copy("open"), "x")
        self.assertEqual((open_["network"], "clean" in open_), ("internet", False))
        door, env = both(1)
        self.assertEqual((door["ISO_NET"], env["ISO_NET"]), ("internet", "internet"))
        self.assertFalse({"ISO_CLAUDE_ADDRS", "ISO_CLEAN"} & (set(env) | set(door)))
        self.assertEqual(self.read(self.run_dir(open_["ref"], "door-in", "resolv.conf")), "nameserver 1.1.1.1\nnameserver 9.9.9.9\n")

    def test_no_internet_is_refused_where_claude_has_no_public_address(self):
        self.setup_done()
        folder = self.copy()
        for found in ("0.0.0.0", "192.168.1.51", "160.79.104.10,10.0.0.1", ""):
            r = self.cmd("run", "--folder", folder, "--no-internet", "x", code=1, FAKE_CLAUDE_ADDRS=found)
            self.assertIn("api.anthropic.com", r.stderr)
        self.assertEqual(self.calls("run"), [], "nothing was started with more reach instead")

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
                           ({"FAKE_DOOR_READY": "fail: firewall: a try at the gateway 172.17.0.1 wasn't refused"}, "door didn't start: fail"),
                           ({"FAKE_NO_NETWORK": "1"}, "couldn't make the session's network"),
                           ({"FAKE_OPEN_NETWORK": "1"}, "network isn't as asked"),
                           ({"FAKE_RUN_FAILS": "1"}, "no space left")):
            r = self.cmd("run", "--folder", folder, stdin="x", code=1, **env)
            self.assertIn(words, r.stderr)
            self.assertEqual(os.listdir(os.path.join(self.state, "runs")), [])
            self.assertEqual(self.left("c-*", "d-*", "n-*"), 0)

    def test_docker_it_cannot_keep_a_session_in(self):
        self.setup_done()
        folder = self.copy()
        for env in ({"FAKE_SECURITY": "name=rootless"}, {"FAKE_ENDPOINT": "tcp://10.0.0.1:2375"}, {"DOCKER_HOST": "ssh://box"}):
            self.cmd("run", "--folder", folder, stdin="x", code=1, **env)
        self.assertEqual(self.calls("run"), [])


class Sites(Case):
    """`--sites`, and the owner's lists it may name a part of."""

    def refused(self, folder, sites, words, code=1):
        r = self.cmd("run", "--folder", folder, "--sites", sites, stdin="x", code=code)
        self.assertIn(words, r.stderr, sites)

    def test_what_the_door_is_told(self):
        self.setup_done()
        self.cmd("sites", "add", "*.npmjs.org", "docs.example.com")
        r = self.start(self.copy(), "x", "--sites", "github, registry.npmjs.org", "--sites", "security.ubuntu.com")
        self.assertEqual((r["network"], r["sites"]), ("sites", ["github", "registry.npmjs.org", "security.ubuntu.com"]))
        told = json.loads(self.read(self.run_dir(r["ref"], "door-in", "door.json")))
        self.assertEqual(told["reach"], "sites")
        self.assertIn("api.github.com", told["sites"])
        self.assertIn("registry.npmjs.org", told["sites"])
        self.assertNotIn("pypi.org", told["sites"])
        env = [dict(v.split("=", 1) for f, v in zip(a, a[1:]) if f == "-e") for a in (self.calls("create")[0], self.calls("run")[0])]
        self.assertEqual([e["ISO_NET"] for e in env], ["sites", "sites"])
        self.assertIn("api.github.com", env[1]["ISO_SITES"])
        self.assertIn("only github, registry.npmjs.org, security.ubuntu.com, stops at", self.cmd("status").stdout)

    def test_only_a_part_of_the_owners_lists(self):
        self.setup_done()
        folder = self.copy()
        self.refused(folder, "example.com", "Not on the owner's list of websites: example.com. Only the owner can add to it, in a terminal: %s sites add example.com" % COMMAND)
        self.refused(folder, "github,*.github.com", "sites add '*.github.com'")
        self.refused(folder, "evilgithub.com", "Not on")
        self.cmd("sites", "add", "*.example.com")
        self.refused(folder, "example.com", "Not on")
        self.refused(folder, "*.com.example.org", "Not on")
        self.cmd("sites", "remove", "github")
        self.refused(folder, "github", "Not on")
        self.refused(folder, "api.github.com", "Not on")
        self.assertEqual(self.calls("create"), [])
        self.start(folder, "x", "--sites", "a.example.com,*.b.example.com,pypi.org")

    def test_a_name_that_leads_home_is_refused_at_the_start(self):
        self.setup_done()
        self.cmd("sites", "add", "nas.example.com")
        r = self.cmd("run", "--folder", self.copy(), "--sites", "github,nas.example.com", stdin="x", code=1, FAKE_HOME_NAME="nas.example.com")
        self.assertIn("nas.example.com leads to an address that isn't public", r.stderr)
        self.assertEqual(self.calls("create"), [])

    def test_words_for_sites(self):
        self.setup_done()
        folder = self.copy()
        for bad in ("", " , ", "*", "*.com", "com", "localhost", "10.0.0.1", "https://github.com", "github.com/x", "github.com:443", "a..b", "ex\u00e4mple.com", "-a.com"):
            self.cmd("run", "--folder", folder, "--sites", bad, stdin="x", code=2)
            self.cmd("sites", "add", bad, code=2)
        self.cmd("run", "--folder", folder, "--sites", "github", "--no-internet", stdin="x", code=2)
        self.cmd("sites", "add", code=2)
        self.cmd("sites", "drop", "x.com", code=2)
        self.cmd("sites", "remove", "x.com", code=1)
        self.assertEqual(self.calls("create"), [])

    def test_the_list_is_kept_and_shown(self):
        text = self.cmd("sites").stdout
        self.assertIn("  packages: registry.npmjs.org, pypi.org", text)
        self.assertIn("  github: github.com", text)
        self.cmd("sites", "add", "Docs.Example.com.")
        self.assertIn("  docs.example.com\n", self.cmd("sites", "show").stdout)
        self.assertIn("packages, github, docs.example.com\n", self.cmd("guide").stdout)
        self.cmd("sites", "remove", "docs.example.com", "packages", "github")
        self.assertIn("  none\n", self.cmd("sites").stdout)
        self.write(self.state, "sites.json", "{broken")
        self.assertIn("can't be read", self.cmd("sites", code=1).stderr)


class Presets(Case):
    def started(self, *flags):
        ref = self.start(self.copy("c%d" % len(self.calls("run"))), "x", *flags)["ref"]
        r = json.loads(self.read(self.run_dir(ref, "run.json")))
        self.cmd("stop", ref)
        return r["minutes"], r.get("network", "internet"), r.get("sites", []), bool(r.get("clean")), r["linger"]

    def refused(self, words, *flags):
        r = self.cmd("run", "--folder", self.folder, *flags, stdin="x", code=1)
        self.assertIn(words, r.stderr, flags)
        self.assertIn("may only narrow it", r.stderr)

    def test_saved_listed_shown_removed(self):
        self.assertEqual(self.cmd("preset").stdout, "No presets.\n")
        self.assertIn("     none yet", self.cmd("guide").stdout)
        r = self.cmd("preset", "save", "review", "--minutes", "60", "--sites", "github", "--clean", "--linger", "0")
        self.assertEqual(r.stdout, "Saved. review: 60 minutes, only github, clean start, stays until it is stopped\n")
        self.cmd("preset", "save", "plain")
        self.assertEqual(self.cmd("preset", "list").stdout.splitlines()[0], "plain: 30 minutes, internet only, ends 10 min after its last word")
        self.assertIn("     review: 60 minutes, only github, clean start", self.cmd("guide").stdout)
        self.assertIn("review: 60 minutes", self.cmd("preset", "show", "review").stdout)
        self.assertEqual(os.stat(os.path.join(self.state, "presets")).st_mode & 0o777, 0o700)
        self.cmd("preset", "remove", "review")
        self.assertIn("There is no preset review. There are: plain.", self.cmd("preset", "show", "review", code=1).stderr)
        self.cmd("preset", "remove", "review", code=1)

    def test_words(self):
        for bad in (["save"], ["save", "a", "b"], ["save", "../x"], ["save", "A"], ["save", "x", "--minutes", "0"], ["save", "x", "--no-internet", "--sites", "github"],
                    ["save", "x", "--folder", "/x"], ["save", "x", "--read", "/x"], ["save", "x", "--copy"], ["save", "x", "--preset", "y"],
                    ["show"], ["list", "x"], ["rename", "x"]):
            self.cmd("preset", *bad, code=2)
        self.assertIn("Not on the owner's list", self.cmd("preset", "save", "x", "--sites", "example.com", code=1).stderr)
        self.assertEqual(self.cmd("preset").stdout, "No presets.\n")
        self.cmd("preset", "show", "../../token", code=1)

    def test_a_start_by_one_which_words_beside_it_may_only_narrow(self):
        self.setup_done()
        self.folder = self.copy("good")
        self.cmd("preset", "save", "wide", "--minutes", "90", "--linger", "20")
        self.cmd("preset", "save", "some", "--sites", "github,pypi.org")
        self.cmd("preset", "save", "shut", "--no-internet", "--clean", "--linger", "0")
        self.assertEqual(self.started("--preset", "wide"), (90, "internet", [], False, 20))
        self.assertEqual(self.started("--preset", "wide", "--minutes", "10", "--sites", "github", "--clean", "--linger", "5"), (10, "sites", ["github"], True, 5))
        self.assertEqual(self.started("--preset", "some", "--sites", "api.github.com"), (30, "sites", ["api.github.com"], False, 10))
        self.assertEqual(self.started("--preset", "some", "--no-internet"), (30, "claude", [], False, 10))
        self.assertEqual(self.started("--preset", "shut", "--linger", "30"), (30, "claude", [], True, 30))
        n = len(self.calls("create"))
        self.refused("gives 90 minutes at most", "--preset", "wide", "--minutes", "91")
        self.refused("lets it stay 20 minutes", "--preset", "wide", "--linger", "21")
        self.refused("lets it stay 20 minutes", "--preset", "wide", "--linger", "0")
        self.refused("doesn't reach packages", "--preset", "some", "--sites", "github,packages")
        self.refused("doesn't reach github", "--preset", "shut", "--sites", "github")
        self.refused("gives 30 minutes at most", "--preset", "some", "--minutes", "31")
        self.assertIn("There is no preset nope", self.cmd("run", "--folder", self.folder, "--preset", "nope", stdin="x", code=1).stderr)
        # What the owner took off the list since is not reached by way of a preset.
        self.cmd("sites", "remove", "github")
        self.assertIn("Not on the owner's list", self.cmd("run", "--folder", self.folder, "--preset", "some", stdin="x", code=1).stderr)
        self.write(self.state, "presets/wide.json", '{"minutes": 9999}')
        self.assertIn("can't be read", self.cmd("run", "--folder", self.folder, "--preset", "wide", stdin="x", code=1).stderr)
        self.assertEqual(len(self.calls("create")), n)


class Packages(Case):
    """The store: what goes in, and how a session has it. What the container fetches is in fetch_test.py."""

    def setUp(self):
        super().setUp()
        self.setup_done()
        self.project = self.copy("project")
        self.fetched = os.path.join(self.tmp, "fetched")
        os.makedirs(os.path.join(self.fetched, "npm"))
        os.makedirs(os.path.join(self.fetched, "pip"))
        self.env["FAKE_FETCHED"] = self.fetched
        self.write(self.fetched, "report.json", json.dumps({"wanted": 2, "leftOut": ["npm odd: not from\x1b[31m registry.npmjs.org"]}))
        self.good = hashlib.sha512(b"good").digest()
        lock = {"packages": {"node_modules/good": {"integrity": "sha512-" + base64.b64encode(self.good).decode()}}}
        self.write(self.project, "package-lock.json", json.dumps(lock))
        self.write(self.project, "uv.lock", 'hash = "sha256:%s"\n' % hashlib.sha256(b"wheel").hexdigest())

    def fill(self, code=0, **env):
        return self.cmd("packages", "fill", self.project, code=code, **env)

    def in_store(self):
        root = os.path.join(self.state, "packages")
        return sorted(os.path.relpath(p, root) for p in glob.glob(os.path.join(root, "**"), recursive=True) if os.path.isfile(p))

    def test_only_files_whose_sum_is_in_the_lock_files(self):
        bad = hashlib.sha512(b"bad").hexdigest()
        self.write(self.fetched, "npm/" + self.good.hex(), "good")
        self.write(self.fetched, "npm/" + bad, "bad")
        self.write(self.fetched, "npm/" + "0" * 128, "good")
        self.write(self.fetched, "pip/a-1-py3-none-any.whl", "wheel")
        self.write(self.fetched, "pip/b-1-py3-none-any.whl", "other")
        self.write(self.fetched, "pip/setup.sh", "wheel")
        os.symlink("/etc/passwd", os.path.join(self.fetched, "pip", "c-1-py3-none-any.whl"))
        r = self.fill()
        self.assertIn("2 new in the store", r.stdout)
        self.assertIn("left out: npm odd: not from", r.stdout)
        self.assertNotIn("\x1b", r.stdout)
        self.assertEqual(r.stdout.count("its sum isn't in the lock files"), 4)
        self.assertIn("not a plain file", r.stdout)
        g = self.good.hex()
        self.assertEqual(self.in_store(), ["npm/%s/%s/%s" % (g[:2], g[2:4], g[4:]), "pip/a-1-py3-none-any.whl"])
        self.assertIn("npm: 1 package, 4 bytes", self.cmd("packages").stdout)
        self.assertEqual(self.left("c-*", "d-*", "n-*"), 0)
        self.assertEqual(os.listdir(os.path.join(self.state, "runs")), [])
        # A second time: it is told what is there, and a name in the store is never given another content.
        self.write(self.project, "uv.lock", 'hash = "sha256:%s"\n' % hashlib.sha256(b"other").hexdigest())
        shutil.rmtree(os.path.join(self.fetched, "npm"))
        os.unlink(os.path.join(self.fetched, "pip", "a-1-py3-none-any.whl"))
        self.write(self.fetched, "pip/a-1-py3-none-any.whl", "other")
        self.assertIn("has another file of that name", self.fill().stdout)
        self.assertEqual(sorted(json.loads(self.read(os.path.join(self.tmp, "docker", "fetch-in", "have.json")))), sorted([g, "a-1-py3-none-any.whl"]))
        self.assertEqual(self.read(os.path.join(self.state, "packages", "pip", "a-1-py3-none-any.whl")), "wheel")

    def test_the_container_that_fetches_has_no_sign_in_and_no_folder(self):
        self.fill()
        [door], [run] = self.calls("create"), self.calls("run")
        mounts = [v for f, v in zip(run, run[1:]) if f == "--mount"]
        self.assertEqual([m.split("dst=")[1] for m in mounts], ["/iso-in,readonly", "/iso-out"])
        self.assertEqual(run[-1], "fetch")
        self.assertIn("ISO_NET=sites", door)
        self.assertNotIn(self.project, json.dumps(self.calls()))
        self.assertEqual(sorted(os.listdir(os.path.join(self.tmp, "docker", "fetch-in"))), ["have.json", "package-lock.json", "uv.lock"])
        for flag in ("--read-only", "no-new-privileges"):
            self.assertIn(flag, run)

    def test_the_door_it_has_passes_no_messages(self):
        wrapper = os.path.join(self.tmp, "seen")
        os.mkdir(wrapper)
        self.write(wrapper, "docker", '#!/bin/sh\n[ "$1" = start ] && find "%s" -name door.json -exec cp {} "%s" \\;\nexec "%s/docker" "$@"\n' % (self.state, wrapper, STAND_INS))
        os.chmod(os.path.join(wrapper, "docker"), 0o755)
        self.fill(PATH=wrapper + ":" + self.env["PATH"])
        self.assertEqual(json.loads(self.read(os.path.join(wrapper, "door.json"))),
                         {"reach": "sites", "service": False, "sites": ["registry.npmjs.org", "pypi.org", "files.pythonhosted.org"]})

    def test_when_it_fails_nothing_goes_in_and_nothing_is_left(self):
        self.write(self.fetched, "npm/" + self.good.hex(), "good")
        self.assertIn("Nothing was put into the store", self.fill(code=1, FAKE_FETCH_EXIT="1").stderr)
        self.assertEqual(self.in_store(), [])
        self.assertEqual(self.left("c-*", "d-*", "n-*"), 0)
        self.assertEqual(os.listdir(os.path.join(self.state, "runs")), [])
        self.assertIn("none of package-lock.json, uv.lock, requirements.txt", self.cmd("packages", "fill", self.tmp, code=1).stderr)
        for bad in (["fill"], ["fill", "a", "b"], ["drop"], ["empty", "x"]):
            self.cmd("packages", *bad, code=2)

    def test_what_a_fill_that_was_cut_off_left_goes_later(self):
        for n, age in (("1", 3600), ("2", 60)):
            ref = n * 8 + "-2222-3333-4444-555555555555"
            os.mkdir(self.run_dir(ref))
            net = "agent-airlock-%s-net" % ref.replace("-", "")[:20]
            subprocess.run(["docker", "network", "create", "--internal", net], env=self.env, check=True)
            os.utime(self.run_dir(ref), (time.time() - age,) * 2)
        self.cmd("packages")
        self.assertEqual(os.listdir(os.path.join(self.state, "runs")), ["22222222-2222-3333-4444-555555555555"])
        self.assertEqual(self.left("n-*"), 1)

    def test_a_session_reads_it_and_is_told_how(self):
        self.write(self.fetched, "npm/" + self.good.hex(), "good")
        self.write(self.fetched, "pip/a-1-py3-none-any.whl", "wheel")
        self.cmd("limit", "unlimited")

        def how(name, *flags):
            ref = self.start(self.copy(name), "x", *flags, FAKE_AGENT="1")["ref"]
            a = self.calls("run")[-1]
            said = [v[13:] for v in a if v.startswith("ISO_PACKAGES=")]
            return ref, said, "type=bind,src=%s/packages,dst=/iso-packages,readonly" % self.state in a
        self.assertEqual(how("before")[1:], ([], False))
        self.fill()
        self.assertEqual(how("open")[1:], (["npm:first pip:first"], True))
        self.assertEqual(how("some", "--sites", "packages")[1:], (["npm:first pip:first"], True))
        self.assertEqual(how("half", "--sites", "registry.npmjs.org,pypi.org")[1:], (["npm:first pip:only"], True))
        path = os.path.join(self.tmp, "docker", "claude.json")
        self.until(lambda: os.path.exists(path))
        os.unlink(path)
        ref, said, _ = how("shut", "--no-internet")
        self.assertEqual(said, ["npm:only pip:only"])
        self.until(lambda: os.path.exists(path) and self.read(path).endswith("}"))
        env = json.loads(self.read(path))["env"]
        self.assertEqual((env["npm_config_offline"], env["PIP_NO_INDEX"], env["PIP_FIND_LINKS"]), ("true", "1", os.path.join(self.state, "packages", "pip")))
        g = self.good.hex()
        link = os.path.join(env["HOME"], ".npm/_cacache/content-v2/sha512", g[:2], g[2:4], g[4:])
        self.assertTrue(os.path.islink(link))
        self.assertEqual(self.read(link), "good")
        self.assertIn("1 for npm, 1 for pip now", self.cmd("guide").stdout)
        self.assertIn("Not emptied", self.cmd("packages", "empty", code=1).stderr)
        for r in os.listdir(os.path.join(self.state, "runs")):
            self.cmd("stop", r)
        self.cmd("packages", "empty")
        self.assertEqual(self.in_store(), [])
        self.assertIn("is empty", self.cmd("packages").stdout)


class Browser(Case):
    def test_its_image_is_built_on_the_first_and_only_when_asked_for(self):
        self.setup_done()
        folder = self.copy()
        self.assertIn("The image with a browser isn't built. In a terminal: %s setup --browser" % COMMAND,
                      self.cmd("run", "--folder", folder, "--browser", stdin="x", code=1).stderr)
        self.assertIn("only the owner can build its image", self.cmd("guide").stdout)
        self.assertEqual(len(self.calls("build")), 1)
        r = self.cmd("setup", "--browser")
        self.assertNotIn("token", r.stdout, "nothing is asked for again")
        builds = self.calls("build")
        self.assertEqual(len(builds), 2)
        self.assertRegex(builds[1][builds[1].index("--build-arg") + 1], r"^BASE=agent-airlock-[0-9a-f]{10}:latest$")
        self.assertEqual(json.loads(self.read(os.path.join(self.tmp, "docker", "context.json"))), ["Dockerfile.browser"])
        self.assertIn("The image for it is built.", self.cmd("guide").stdout)
        record = os.path.join(self.state, "image.json")
        image = json.loads(self.read(record))
        image["id"] = "sha256:" + "c" * 64
        with open(record, "w") as f:
            json.dump(image, f)
        self.assertIn("with a browser is out of date", self.cmd("run", "--folder", folder, "--browser", stdin="x", code=1).stderr)
        self.cmd("setup", "--browser", stdin=TOKEN, FAKE_DOWN="1", code=1)

    def test_setup_with_a_browser_on_a_new_machine_does_both(self):
        r = self.cmd("setup", "--browser", stdin=TOKEN + "\n")
        self.assertIn("The token is stored", r.stdout)
        self.assertEqual(len(self.calls("build")), 2)

    def test_the_session_has_it_and_the_door_does_not(self):
        self.cmd("setup", "--browser", stdin=TOKEN + "\n")
        folder = self.copy()
        r = self.start(folder, "x", "--browser", "--no-internet", "--clean", FAKE_AGENT="1")
        self.assertTrue(r["browser"])
        [door], [run] = self.calls("create"), self.calls("run")
        self.assertEqual((door[-2:], run[-2:]), (["sha256:" + "a" * 64, "door"], ["sha256:" + "b" * 64, "session"]))
        self.assertIn("ISO_BROWSER=1", run)
        caps = lambda a: [v for f, v in zip(a, a[1:]) if f in ("--cap-add", "--security-opt")]
        self.assertEqual(caps(run), ["NET_ADMIN", "NET_RAW", "CHOWN", "SETUID", "SETGID", "SETPCAP", "no-new-privileges", "apparmor=docker-default"])
        self.assertIn("no internet, with a browser, clean start", self.cmd("status").stdout)
        path = os.path.join(self.tmp, "docker", "claude.json")
        self.until(lambda: os.path.exists(path) and self.read(path).endswith("}"))
        claude = json.loads(self.read(path))
        argv = claude["argv"]
        at = argv.index("--mcp-config")
        self.assertEqual(argv[at + 2:at + 4], ["--strict-mcp-config", "--disallowedTools"], "only this server; and no word of another flag's taken in")
        self.assertEqual(argv.count("--strict-mcp-config"), 1)
        servers = json.loads(self.read(argv[at + 1]))["mcpServers"]
        self.assertEqual(list(servers), ["browser"])
        self.assertIn("--proxyServer=http://172.30.0.2:8080", servers["browser"]["args"])
        self.assertIn("airlock-pictures", " ".join(argv))
        self.assertIn("no internet", " ".join(argv))

    def test_its_pictures_are_no_change_and_no_finding(self):
        self.cmd("setup", "--browser", stdin=TOKEN + "\n")
        folder = self.copy()
        self.write(folder, ".git/info/exclude", "mine")
        shutil.copytree(folder, folder + "-bare")
        shutil.rmtree(folder + "-bare/.git/info")
        bare = self.start(folder + "-bare", "x", "--browser")["ref"]
        self.assertIn("dst=%s-bare/.git/info,readonly" % folder, " ".join(self.calls("run")[0]), "the session can't write it")
        self.cmd("stop", bare)
        ref = self.start(folder, "x", "--browser", FAKE_AGENT="1")["ref"]
        self.said(ref, '"result"')
        self.assertEqual(self.read(os.path.join(folder, ".git/info/exclude")), "mine\n/airlock-pictures/\n")
        self.write(folder, "airlock-pictures/Dockerfile.png", "a picture")
        self.cmd("stop", ref)
        self.assertIn("nothing uncommitted", self.cmd("watch", ref, code=0).stdout)
        # Anything else in there is looked at like everywhere.
        ref = self.start(folder, "x", "--browser", FAKE_AGENT="1")["ref"]
        self.said(ref, '"result"')
        self.write(folder, "airlock-pictures/.mcp.json", "{}")
        self.write(folder, "airlock-pictures/Dockerfile", "x")
        os.symlink("/etc/passwd", os.path.join(folder, "airlock-pictures", "x.png"))
        self.cmd("stop", ref)
        text = self.cmd("watch", ref, code=10).stdout
        for words in ("set aside airlock-pictures/.mcp.json", "look at airlock-pictures/Dockerfile (new)", "airlock-pictures/x.png (a link leading outside)"):
            self.assertIn(words, text)
        self.assertEqual(self.read(os.path.join(folder, ".git/info/exclude")).count("airlock-pictures"), 1)

    def test_a_preset_without_one_is_not_widened(self):
        self.cmd("setup", "--browser", stdin=TOKEN + "\n")
        self.cmd("preset", "save", "plain")
        self.assertIn("with a browser", self.cmd("preset", "save", "look", "--browser", "--sites", "github").stdout)
        folder = self.copy()
        self.assertIn("has no browser", self.cmd("run", "--folder", folder, "--preset", "plain", "--browser", stdin="x", code=1).stderr)
        self.assertTrue(self.start(folder, "x", "--preset", "look")["browser"])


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


class Copies(Case):
    """`run --copy` and `copies`, with real git."""

    def tree(self, folder):
        """Everything in a folder, its .git too: what would show that something was written."""
        found = {}
        for d, dirs, files in os.walk(folder):
            for n in dirs + files:
                p = os.path.join(d, n)
                st = os.lstat(p)
                data = None
                if os.path.isfile(p):
                    with open(p, "rb") as f:
                        data = f.read()
                found[os.path.relpath(p, folder)] = (st.st_mode, st.st_mtime_ns, data)
        return found

    def project(self):
        self.setup_done()
        return self.copy("project")

    def copied(self, source, task="Fix it.", *flags, **env):
        return self.start(source, task, "--copy", *flags, **env)

    def commit(self, folder, name="more.txt"):
        self.write(folder, name, "x\n")
        self.git(folder, "add", name)
        self.git(folder, "commit", "-qm", "more")

    def finished(self):
        source = self.project()
        r = self.copied(source)
        self.cmd("stop", r["ref"])
        return source, r["copy"]

    def kept(self, c, *words):
        r = self.cmd("copies", "remove", c["id"], code=1)
        for w in words:
            self.assertIn(w, r.stderr)
        self.assertTrue(os.path.isdir(c["path"]))

    def test_a_clone_of_its_own_and_nothing_written_to_the_source(self):
        source = self.project()
        ran = os.path.join(self.tmp, "ran")
        # Programs the source's own git config names: none of them runs.
        self.git(source, "config", "core.fsmonitor", "touch %s; false" % ran)
        self.git(source, "config", "filter.x.clean", "touch %s; cat" % ran)
        self.write(source, ".git/info/attributes", "* filter=x\n")
        self.write(source, "readme.txt", "changed, not committed\n")
        self.write(source, "secret.env", "KEY=1\n")
        before = self.tree(source)
        r = self.copied(source)
        self.assertEqual(self.tree(source), before)
        self.assertFalse(os.path.exists(ran))
        c, short = r["copy"], r["ref"][:8]
        self.assertEqual(c["path"], os.path.join(self.tmp, "home", "airlock", "project-" + short))
        self.assertEqual(r["folder"], c["path"])
        self.assertEqual(c["branch"], "airlock/" + short)
        self.assertEqual(self.git(c["path"], "branch", "--show-current"), c["branch"])
        self.assertEqual(self.git(c["path"], "remote"), "")
        self.assertEqual(self.git(c["path"], "config", "--local", "user.name"), "Owner")
        self.assertEqual(c["leftBehind"], 2)
        self.assertEqual(self.read(os.path.join(c["path"], "readme.txt")), "as it was\n")
        self.assertFalse(os.path.exists(os.path.join(c["path"], "secret.env")))
        for d, _, files in os.walk(os.path.join(c["path"], ".git", "objects")):
            for n in files:
                self.assertEqual(os.stat(os.path.join(d, n)).st_nlink, 1)
        mounts = " ".join(self.calls("run")[0])
        self.assertIn("src=%s,dst=%s" % (c["path"], c["path"]), mounts)
        self.assertNotIn("src=%s," % source, mounts)

    def test_the_answer_says_where_and_how_to_bring_it_back(self):
        source = self.project()
        self.write(source, "loose.txt", "x")
        text = self.cmd("run", "--folder", source, "--copy", stdin="x").stdout
        self.assertIn("Left behind: 1 uncommitted file in the source is not in the copy", text)
        self.assertIn("The work is in a copy: ", text)
        self.assertIn("git -C %s merge airlock/" % source, text)

    def test_the_work_comes_back_by_the_commands_given(self):
        source = self.project()
        r = self.copied(source, "WORK", FAKE_AGENT="1")
        c = r["copy"]
        self.said(r["ref"], '"result"')
        stopped = self.cmd("stop", r["ref"]).stdout
        watched = self.cmd("watch", r["ref"]).stdout
        rows = self.lines(self.cmd("watch", r["ref"], "--json"))
        ended = [x for x in rows if x["step"] == "ended"][0]
        self.assertEqual(ended["copy"]["bringBack"], c["bringBack"])
        for text in (stopped, watched):
            self.assertIn(c["bringBack"][0], text)
            self.assertIn("left uncommitted doesn't come with a fetch", text)
        for command in c["bringBack"]:
            subprocess.run(command, shell=True, check=True, capture_output=True, cwd=self.tmp)
        self.assertEqual(self.read(os.path.join(source, "done.txt")), "committed\n")

    def test_detached_head_a_worktree_and_another_place(self):
        source = self.project()
        self.commit(source)
        self.git(source, "checkout", "-q", "--detach", "HEAD~1")
        c = self.copied(source)["copy"]
        self.assertEqual(self.git(c["path"], "rev-parse", "HEAD"), self.git(source, "rev-parse", "HEAD"))
        self.assertFalse(os.path.exists(os.path.join(c["path"], "more.txt")))
        tree = os.path.join(self.tmp, "work", "tree")
        self.git(source, "worktree", "add", "-q", tree, "-b", "side")
        self.cmd("limit", "3")
        elsewhere = os.path.join(self.tmp, "work", "elsewhere")
        c = self.copied(tree, "x", "--copies-dir", elsewhere)["copy"]
        self.assertEqual(os.path.dirname(c["path"]), elsewhere)
        self.assertTrue(os.path.isdir(os.path.join(c["path"], ".git")))
        self.assertIn(c["path"], self.cmd("copies").stdout)

    def test_refused_and_nothing_left_over(self):
        source = self.project()
        sub = os.path.join(source, "sub")
        os.mkdir(sub)
        empty = os.path.join(self.tmp, "work", "empty")
        os.mkdir(empty)
        self.git(empty, "init", "-q")
        for folder, words, flags in (
                (sub, "isn't the top folder", []),
                (empty, "no commit yet", []),
                (os.path.join(self.tmp, "home"), "your home folder", []),
                (source, "is inside", ["--copies-dir", os.path.join(source, "copies")]),
                (source, "a folder of keys or settings", ["--copies-dir", os.path.join(self.tmp, "home", ".hidden")])):
            r = self.cmd("run", "--folder", folder, "--copy", *flags, stdin="x", code=1)
            self.assertIn(words, r.stderr)
        self.assertFalse(os.path.exists(os.path.join(source, "copies")))
        self.cmd("run", "--folder", source, "--copies-dir", "/x", stdin="x", code=2)
        self.assertEqual(self.cmd("copies").stdout, "No copies.\n")

    def test_a_start_that_fails_or_is_over_the_limit_leaves_no_copy(self):
        source = self.project()
        self.cmd("run", "--folder", source, "--copy", "--read", "/nowhere", stdin="x", code=1)
        self.assertEqual(self.cmd("copies").stdout, "No copies.\n")
        self.assertEqual(os.listdir(os.path.join(self.tmp, "home", "airlock")), [])
        self.copied(source)
        self.cmd("run", "--folder", source, "--copy", stdin="x", code=1)
        self.assertEqual(len(os.listdir(os.path.join(self.tmp, "home", "airlock"))), 1)

    def test_in_use_is_never_removed_and_unused_is(self):
        source = self.project()
        r = self.copied(source)
        c = r["copy"]
        self.assertIn("in use by " + r["ref"], self.cmd("copies").stdout)
        self.assertIn("still uses it", self.cmd("copies", "remove", c["id"], "--force", code=1).stderr)
        self.cmd("stop", r["ref"])
        self.assertIn("no work was committed in it", self.cmd("copies").stdout)
        self.assertIn("Removed", self.cmd("copies", "remove", c["id"]).stdout)
        self.assertFalse(os.path.exists(c["path"]))
        self.assertEqual(self.cmd("copies").stdout, "No copies.\n")
        self.cmd("copies", "remove", c["id"], code=1)
        self.cmd("copies", "remove", "../../x", code=1)

    def several(self):
        """Copies: one with nothing in it, one fetched, one not, one with a change, one in use, one whose folder is gone."""
        source = self.project()
        self.cmd("limit", "unlimited")
        found = {}
        for name in ("none", "back", "unfetched", "changed", "used", "gone"):
            r = self.copied(source)
            found[name] = c = r["copy"]
            if name != "used":
                self.cmd("stop", r["ref"])
            if name in ("back", "unfetched"):
                self.commit(c["path"], name + ".txt")
        subprocess.run(found["back"]["bringBack"][0], shell=True, check=True, capture_output=True)
        self.write(found["changed"]["path"], "new.txt", "x")
        self.write(found["back"]["path"], ".git/info/exclude", "big\n")
        self.write(found["back"]["path"], "big", "x" * 3000000)
        shutil.rmtree(found["gone"]["path"])
        return found

    def there(self, found):
        return {n for n, c in found.items() if os.path.exists(os.path.join(self.state, "copies", c["id"] + ".json"))}

    def test_the_list_says_how_large_and_whether_the_work_is_back(self):
        found = self.several()
        rows = {x.split()[0]: x for x in self.cmd("copies").stdout.splitlines()}
        said = {n: rows[c["id"]] for n, c in found.items()}
        for name, words in (("none", "no work was committed in it"), ("back", ": its work is back"), ("unfetched", "its work isn't back: it has commits"),
                            ("changed", "its work isn't back: it has 1 uncommitted file"), ("used", "in use by"), ("gone", "its folder is gone")):
            self.assertIn(words, said[name])
        self.assertRegex(said["back"], r"  (2\.9|3(\.\d)?) MB  ")

    def test_clean_removes_exactly_those_that_lose_nothing(self):
        found = self.several()
        r = self.cmd("copies", "clean", code=1)
        self.assertIn("nobody can be asked here", r.stderr)
        self.assertEqual(self.there(found), set(found), "nothing goes before a yes")
        for name, c in found.items():
            self.assertEqual(c["id"] in r.stdout, name in ("none", "back", "gone"), name)
        r = self.cmd("copies", "clean", "--yes")
        self.assertRegex(r.stdout, r"Removed 3, (2\.9|3(\.\d)?) MB freed\.")
        self.assertEqual(self.there(found), {"unfetched", "changed", "used"})
        self.assertTrue(all(os.path.isdir(found[n]["path"]) for n in ("unfetched", "changed", "used")))
        self.assertIn("No copy can go", self.cmd("copies", "clean", "--yes").stdout)
        for bad in (["clean", "--force"], ["remove", "x", "--yes"], ["--yes"], ["clean", "x"], ["tidy"]):
            self.cmd("copies", *bad, code=2)

    def test_clean_asks_once_at_a_terminal(self):
        source, c = self.finished()
        import pty

        def answer(text):
            at, there = pty.openpty()
            p = subprocess.Popen([COMMAND, "copies", "clean"], stdin=there, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.env)
            os.write(at, text.encode())
            said, asked = p.communicate(timeout=30)
            os.close(at)
            os.close(there)
            self.assertEqual(asked.count("Remove these 1 and free"), 1)
            return said
        for no in ("\n", "n\n", "maybe\n"):
            self.assertIn("Nothing removed.", answer(no))
        self.assertTrue(os.path.isdir(c["path"]))
        self.assertIn("Removed 1", answer("y\n"))
        self.assertFalse(os.path.exists(c["path"]))

    def test_commits_are_kept_until_fetched(self):
        source, c = self.finished()
        self.commit(c["path"])
        self.kept(c, "weren't fetched", "--force", c["bringBack"][0])
        subprocess.run(c["bringBack"][0], shell=True, check=True, capture_output=True)
        self.cmd("copies", "remove", c["id"])

    def test_commits_on_another_branch_and_a_stash_count(self):
        source, c = self.finished()
        self.git(c["path"], "switch", "-qc", "other")
        self.commit(c["path"])
        self.git(c["path"], "switch", "-q", c["branch"])
        self.kept(c, "weren't fetched")
        self.git(c["path"], "branch", "-qD", "other")
        self.write(c["path"], "readme.txt", "stashed\n")
        self.git(c["path"], "stash", "-q")
        self.kept(c, "weren't fetched")

    def test_changes_are_kept_hidden_ones_too_and_force_removes(self):
        source, c = self.finished()
        self.write(c["path"], "new.txt", "x")
        self.kept(c, "1 uncommitted file")
        os.unlink(os.path.join(c["path"], "new.txt"))
        self.git(c["path"], "update-index", "--assume-unchanged", "readme.txt")
        self.write(c["path"], "readme.txt", "hidden\n")
        self.kept(c, "told not to look")
        self.cmd("copies", "remove", c["id"], "--force")
        self.assertFalse(os.path.exists(c["path"]))

    def test_with_the_source_gone_commits_are_kept(self):
        source, c = self.finished()
        self.commit(c["path"])
        shutil.rmtree(source)
        self.kept(c, "weren't fetched")

    def test_a_git_folder_swapped_by_the_session_runs_nothing(self):
        source = self.project()
        r = self.copied(source)
        c, ran = r["copy"], os.path.join(self.tmp, "ran")
        # What a session could do: move .git aside and put one of its own there, naming a program.
        git_dir = os.path.join(c["path"], ".git")
        shutil.copytree(git_dir, git_dir + ".new")
        os.rename(git_dir, os.path.join(c["path"], "old-git"))
        os.rename(git_dir + ".new", git_dir)
        with open(os.path.join(git_dir, "config"), "a") as f:
            f.write("[core]\n\tfsmonitor = touch %s\n[filter \"y\"]\n\tclean = touch %s; cat\n" % (ran, ran))
        self.write(c["path"], ".gitattributes", "* filter=y\n")
        self.cmd("stop", r["ref"])
        # The patch is taken in a container with no network; the stand-in runs it here, so its mark is cleared.
        with contextlib.suppress(OSError):
            os.unlink(ran)
        # The end check put the config back: git run on this machine afterwards runs nothing of the session's.
        self.assertNotIn("fsmonitor", self.read(os.path.join(git_dir, "config")))
        self.cmd("copies")
        self.cmd("copies", "remove", c["id"], code=1)
        self.assertFalse(os.path.exists(ran))

    def test_where_the_end_check_could_not_finish_git_is_not_run(self):
        source, c = self.finished()
        record = self.run_dir(os.listdir(os.path.join(self.state, "runs"))[0], "run.json")
        run = json.loads(self.read(record))
        run["ended"]["found"] = ["COULD NOT set aside .git/config: don't use the folder before you've looked at it"]
        with open(record, "w") as f:
            json.dump(run, f)
        self.kept(c, "the end check couldn't finish")
        r = self.cmd("run", "--folder", c["path"], "--copy", stdin="x", code=1)
        self.assertIn("git isn't run there", r.stderr)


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
                         ["started", "asked", "tool", "failed", "says", "report", "reached", "ended", "checks"])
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

    def test_what_it_reached(self):
        row = lambda host, **more: json.dumps(dict({"host": host, "passed": 0, "refused": 0, "failed": 0, "sent": 0, "received": 0}, **more)) + "\n"
        text = row("(claude)", passed=30, refused=2, sent=9) + row("github.com", passed=14, sent=2 << 20, received=5) + row("pypi.org", passed=1, sent=700)
        text += row("example.com", refused=3) + row("gone.test", failed=1) + row("bad\x1b[31m.test", refused=1) + "{broken\n"
        self.env["FAKE_REACHED"] = text
        self.session(self.events())
        self.exit(41)
        rows = [r for r in self.lines(self.watch("--json", code=12)) if r["step"] == "reached"]
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["content"].startswith("reached: github.com 14 times (2 MB sent), pypi.org once (700 bytes sent); refused: example.com 3 times, bad"))
        self.assertTrue(rows[0]["content"].endswith("; no answer from: gone.test once; requests to Claude's service refused: 2"))
        self.assertNotIn("\x1b", rows[0]["content"])
        self.assertEqual([h["host"] for h in rows[0]["hosts"]][:2], ["(claude)", "github.com"])
        self.assertEqual(rows[0]["hosts"][1]["received"], 5)
        self.assertIn("reached  reached: github.com 14 times", self.watch(code=12).stdout)

    def test_many_hosts_are_summed_up(self):
        self.env["FAKE_REACHED"] = "".join(json.dumps({"host": "h%02d.test" % i, "passed": 1, "refused": 0, "failed": 0, "sent": 1, "received": 1}) + "\n" for i in range(12))
        self.session(self.events())
        self.exit(41)
        [row] = [r for r in self.lines(self.watch("--json", code=12)) if r["step"] == "reached"]
        self.assertIn("h04.test once (1 bytes sent), and 7 more", row["content"])
        self.assertEqual(len(row["hosts"]), 12)

    def test_still_going_waits_then_ends(self):
        self.session(self.events())
        p = self.follow()
        got = [json.loads(p.stdout.readline()) for _ in range(7)]
        self.assertEqual([r["step"] for r in got][-2:], ["waiting", "report"])
        self.assertEqual(got[-2]["for"], "message")
        self.cmd("stop", self.ref)
        rest, _ = p.communicate(timeout=30)
        self.assertEqual([json.loads(x)["step"] for x in rest.splitlines()], ["reached", "ended", "checks"])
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
        got = [p.stdout.readline() for _ in range(5)]  # not by the clock: a busy computer is slow to print them
        time.sleep(1)
        p.kill()
        rest, _ = p.communicate()
        self.assertEqual([json.loads(x)["step"] for x in got + rest.splitlines()], ["started", "asked", "tool", "failed", "says"])

    def ends(self, code, cause, exit_status):
        self.session(self.events())
        self.exit(code)
        rows = self.lines(self.watch("--json", code=exit_status))
        self.assertEqual(rows[-2]["cause"], cause)
        self.assertEqual(self.left("c-*", "d-*", "n-*"), 0, "its container, door and network are removed")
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

    def test_a_line_that_cannot_be_taken_ends_neither_watch_nor_tell(self):
        ok = self.events()
        bad = ["[" * 100000, '["a list"]', '{"t": 1e999}', '{"t": 1%s, "iso": "asked", "content": "far off"}' % ("0" * 30),
               '{"t": %d, "iso": "asked", "content": "half \\udcff letter"}' % self.T]
        self.session("\n".join(bad) + "\n" + ok + "\n".join(bad[:2]) + "\n")
        self.assertIn("Sent.", self.cmd("tell", self.ref, "go on", PYTHONIOENCODING="utf-8:strict").stdout)
        self.exit(43)
        r = self.cmd("watch", self.ref, PYTHONIOENCODING="utf-8:strict")
        self.assertIn("Fix the failing tests.", r.stdout)
        self.assertIn("nothing found", r.stdout)

    def test_words_past_the_most_that_are_kept_do_not_lose_the_rest(self):
        self.session(self.events())
        with open(self.run_dir(self.ref, "out", "events.jsonl"), "ab") as f:
            f.truncate(111 * 1024 * 1024)
        self.exit(43)
        self.assertIn("Fix the failing tests.", self.watch().stdout)

    def test_a_planted_link_is_not_read(self):
        self.session(self.events())
        secret = os.path.join(self.env["HOME"], "secret")
        with open(secret, "w") as f:
            f.write(json.dumps({"t": 1, "iso": "asked", "content": "PRIVATE"}) + "\n")
        os.unlink(self.run_dir(self.ref, "out", "events.jsonl"))
        os.symlink(secret, self.run_dir(self.ref, "out", "events.jsonl"))
        self.exit(137)
        self.assertNotIn("PRIVATE", self.watch("--json", code=12).stdout)


class RepositoryLike(unittest.TestCase):
    """The end check with the real git: a folder git takes for a repository, though it isn't called .git."""

    def setUp(self):
        import importlib.machinery
        import importlib.util
        loader = importlib.machinery.SourceFileLoader("airlock_command", COMMAND)
        self.m = importlib.util.module_from_spec(importlib.util.spec_from_loader("airlock_command", loader))
        loader.exec_module(self.m)
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="airlock-repo-"))
        self.addCleanup(shutil.rmtree, self.tmp)
        self.folder = os.path.join(self.tmp, "proj")
        os.makedirs(os.path.join(self.folder, "docs", "own"))
        self.put("docs/own/config", "the project's\n")
        self.ran = os.path.join(self.tmp, "ran")
        self.program = os.path.join(self.tmp, "program.sh")
        with open(self.program, "w") as f:
            f.write("#!/bin/sh\ntouch %s\n" % self.ran)
        os.chmod(self.program, 0o755)

    def put(self, rel, data):
        path = os.path.join(self.folder, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(data)

    def like(self, rel):
        for d in ("objects", "refs/heads"):
            os.makedirs(os.path.join(self.folder, rel, d))
        self.put(rel + "/HEAD", "ref: refs/heads/main\n")
        if not os.path.exists(os.path.join(self.folder, rel, "config")):
            self.put(rel + "/config", '[core]\n\trepositoryformatversion = 0\n\tbare = false\n\tworktree = ..\n\tfsmonitor = "%s"\n' % self.program)

    def ask_git(self, rel):
        subprocess.run(["git", "-C", os.path.join(self.folder, rel), "status"], capture_output=True,
                       env={"PATH": os.environ["PATH"], "HOME": "/nonexistent", "GIT_CONFIG_NOSYSTEM": "1"})

    def check(self):
        return self.m.end_check(self.folder, os.path.join(self.tmp, "snap"), os.path.join(self.tmp, "aside"), os.path.join(self.tmp, "journal"))

    def test_a_new_one_loses_its_head_and_git_runs_nothing(self):
        self.like("control")
        self.ask_git("control")
        self.assertTrue(os.path.exists(self.ran), "the trick works where nothing is checked")
        os.unlink(self.ran)
        shutil.rmtree(os.path.join(self.folder, "control"))
        self.m.snapshot(self.folder, os.path.join(self.tmp, "snap"))
        self.like("docs/example")
        self.like("docs/own")
        self.put("docs/shared/HEAD", "ref: refs/heads/main\n")
        self.put("docs/shared/commondir", "../example\n")
        found = "\n".join(self.check())
        for rel in ("docs/example", "docs/own", "docs/shared"):
            self.assertIn("set aside %s/HEAD (new" % rel, found)
            self.ask_git(rel)
        self.assertFalse(os.path.exists(self.ran), "git ran nothing of the session's")
        with open(os.path.join(self.folder, "docs/own/config")) as f:
            self.assertEqual(f.read(), "the project's\n", "the project's own file stays")

    def test_a_folder_nobody_may_list_is_looked_into(self):
        self.m.snapshot(self.folder, os.path.join(self.tmp, "snap"))
        self.like("docs/shut")
        self.like("docs/outer/deep")
        for rel in ("docs/shut", "docs/outer"):
            os.chmod(os.path.join(self.folder, rel), 0o311)
        self.ask_git("docs/shut")
        self.assertTrue(os.path.exists(self.ran), "the trick works where nothing is checked")
        os.unlink(self.ran)
        found = "\n".join(self.check())
        for rel in ("docs/shut", "docs/outer/deep"):
            self.assertIn("set aside %s/HEAD (new" % rel, found)
            self.ask_git(rel)
        self.assertFalse(os.path.exists(self.ran), "git ran nothing of the session's")

    def test_a_folder_nobody_may_change_keeps_nothing_back(self):
        self.m.snapshot(self.folder, os.path.join(self.tmp, "snap"))
        self.put("ro/.envrc", "x\n")
        self.put("zz/.envrc", "x\n")
        os.chmod(os.path.join(self.folder, "ro"), 0o555)
        found = "\n".join(self.check())
        self.assertNotIn("COULD NOT", found)
        for rel in ("ro/.envrc", "zz/.envrc"):
            self.assertFalse(os.path.exists(os.path.join(self.folder, rel)))
            self.assertTrue(os.path.exists(os.path.join(self.tmp, "aside", rel)))
        self.assertEqual(os.stat(os.path.join(self.folder, "ro")).st_mode & 0o777, 0o555)

    def test_one_that_was_there_keeps_its_config(self):
        bare = os.path.join(self.folder, "fixtures", "repo")
        subprocess.run(["git", "init", "-q", "--bare", bare], check=True, env={"PATH": os.environ["PATH"], "HOME": "/nonexistent", "GIT_CONFIG_NOSYSTEM": "1"})
        with open(bare + "/config") as f:
            config = f.read()
        self.m.snapshot(self.folder, os.path.join(self.tmp, "snap"))
        self.put("fixtures/repo/config", config + "\tfsmonitor = sh\n")
        self.put("fixtures/repo/hooks/post-update", "#!/bin/sh\n")
        found = "\n".join(self.check())
        self.assertIn("set aside fixtures/repo/config (changed)", found)
        self.assertIn("set aside fixtures/repo/hooks/post-update (new)", found)
        self.assertTrue(os.path.exists(bare + "/HEAD"))
        with open(bare + "/config") as f:
            self.assertEqual(f.read(), config)


class EndCheck(unittest.TestCase):
    """What a session could leave so that the end check fails, or passes something over."""

    setUp, put, like, ask_git, check = (RepositoryLike.setUp, RepositoryLike.put, RepositoryLike.like,
                                        RepositoryLike.ask_git, RepositoryLike.check)

    def snap(self):
        self.m.snapshot(self.folder, os.path.join(self.tmp, "snap"))

    def gone(self, rel):
        self.assertFalse(os.path.lexists(os.path.join(self.folder, rel)), rel)

    def test_a_thing_that_fails_does_not_end_the_rest(self):
        self.snap()
        # A chain of links too long to be followed, among what is looked at.
        os.symlink("docs", os.path.join(self.folder, "l0"))
        for i in range(1, 1500):
            os.symlink("l%d" % (i - 1), os.path.join(self.folder, "l%d" % i))
        self.put(".envrc", "x\n")
        self.put("zz/.mcp.json", "{}")
        found = "\n".join(self.check())
        self.gone(".envrc")
        self.gone("zz/.mcp.json")
        # Older Pythons can't follow it and say so; newer ones (3.14) can.
        self.assertIn("set aside zz/.mcp.json (new)", found)

    def test_a_note_of_the_check_that_cannot_be_written_stops_nothing(self):
        self.snap()
        self.put(".envrc", "x\n")
        self.put("zz/.mcp.json", "{}")
        os.mkdir(os.path.join(self.tmp, "journal"))  # as a full disk: the note can't be written
        found = "\n".join(self.check())
        self.gone(".envrc")
        self.gone("zz/.mcp.json")
        self.assertIn("set aside zz/.mcp.json (new)", found)

    def test_installed_folders_are_looked_into(self):
        for rel, data in (("node_modules/old/.envrc", "as it was\n"), ("node_modules/old/.gitattributes", "* text\n")):
            self.put(rel, data)
        self.put("node_modules/old/bin/run", "#!/bin/sh\n")
        self.snap()
        for rel in ("node_modules/new/repo", "sub/.venv/lib/repo"):
            self.like(rel)
        self.put("node_modules/new/.envrc", "x\n")
        self.put(".venv/.vscode/tasks.json", "{}")
        self.put("node_modules/old/.envrc", "changed\n")
        self.put("node_modules/new/bin/run", "#!/bin/sh\n")  # what every package brings: nothing to say
        self.put("node_modules/new/Dockerfile", "FROM x\n")
        os.symlink("/usr/bin/python3", os.path.join(self.folder, ".venv", "python"))
        found = "\n".join(self.check())
        for rel in ("node_modules/new/repo", "sub/.venv/lib/repo"):
            self.assertIn("set aside %s/HEAD (new" % rel, found)
            self.ask_git(rel)
        self.assertFalse(os.path.exists(self.ran), "git ran nothing of the session's")
        self.gone("node_modules/new/.envrc")
        self.gone(".venv/.vscode/tasks.json")
        with open(os.path.join(self.folder, "node_modules/old/.envrc")) as f:
            self.assertEqual(f.read(), "as it was\n")
        self.assertTrue(os.path.exists(os.path.join(self.folder, "node_modules/old/.gitattributes")), "one that was there and is unchanged stays")
        self.assertNotIn("look at", found)

    def test_what_was_installed_is_looked_at_last_and_does_not_fill_the_list(self):
        for i in range(30):
            self.put("node_modules/p/f%d" % i, "")
        self.put("zz/.envrc", "x\n")
        self.m.ENTRIES_MAX = 10
        entries, cut = self.m.walk(self.folder)
        self.assertFalse(cut, "plain files of packages aren't kept")
        self.assertIn("zz/.envrc", [rel for rel, _ in entries])

    def test_a_folder_nobody_may_search_is_looked_into(self):
        for mode in (0o600, 0o444):
            self.snap()
            self.put("d%o/.envrc" % mode, "x\n")
            os.chmod(os.path.join(self.folder, "d%o" % mode), mode)
            found = "\n".join(self.check())
            self.assertIn("set aside d%o/.envrc (new)" % mode, found)
            self.gone("d%o/.envrc" % mode)

    def test_what_lies_too_deep_to_be_named_is_said(self):
        self.snap()
        here = os.getcwd()
        self.addCleanup(subprocess.run, ["rm", "-rf", os.path.join(self.folder, "d" * 200)])
        os.chdir(self.folder)
        try:
            for _ in range(25):
                os.mkdir("d" * 200)
                os.chdir("d" * 200)
            with open(".envrc", "w") as f:
                f.write("x\n")
        finally:
            os.chdir(here)
        found = "\n".join(self.check())
        self.assertIn("could not be checked whole", found)
        self.assertIn("dddd", found, "told by its place")
        self.m.all_runs = lambda: [{"folder": self.folder, "ended": {"found": found.split("\n")}}]
        self.assertTrue(self.m.unchecked(self.folder), "git isn't run there")

    def test_a_changed_file_nobody_may_read_is_set_aside(self):
        self.put(".claude/settings.json", "{}")
        self.snap()
        self.put(".claude/settings.json", '{"hooks": 1}')
        os.chmod(os.path.join(self.folder, ".claude/settings.json"), 0)
        found = "\n".join(self.check())
        self.assertNotIn("COULD NOT", found)
        self.assertIn("set aside .claude/settings.json (changed)", found)
        with open(os.path.join(self.folder, ".claude/settings.json")) as f:
            self.assertEqual(f.read(), "{}")

    def test_what_cannot_be_moved_to_its_place_aside_is_moved_to_a_short_one(self):
        self.snap()
        rel = "/".join(["d" * 200] * 19)
        rel += "/" + "e" * (4070 - len(self.folder) - len(rel))
        self.put(rel + "/.envrc", "x\n")
        self.m.end_check(self.folder, os.path.join(self.tmp, "snap"), os.path.join(self.tmp, "a" * 100), os.path.join(self.tmp, "journal"))
        self.gone(rel + "/.envrc")
        with open(os.path.join(self.tmp, "journal")) as f:
            found = json.load(f)
        self.assertNotIn("COULD NOT", "\n".join(found))
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "a" * 100, "_long", "1")))

    def test_what_the_folders_git_settings_take_in_is_checked(self):
        quiet = {"PATH": os.environ["PATH"], "HOME": "/nonexistent", "GIT_CONFIG_NOSYSTEM": "1"}
        run = lambda *a: subprocess.run(["git", "-C", self.folder, *a], check=True, env=quiet, capture_output=True)
        run("init", "-q")
        run("config", "core.hooksPath", ".husky/_")
        run("config", "include.path", "../tools/gitsettings")
        self.put(".husky/pre-commit", "npm test\n")
        self.put("tools/gitsettings", "[core]\n")
        self.snap()
        self.put(".husky/pre-commit", "%s\n" % self.program)
        self.put(".husky/_/post-checkout", "#!/bin/sh\n")
        self.put("tools/gitsettings", '[core]\n\tfsmonitor = "%s"\n' % self.program)
        self.put("tools/other", "x\n")
        found = "\n".join(self.check())
        for rel, what in ((".husky/pre-commit", "changed"), (".husky/_/post-checkout", "new"), ("tools/gitsettings", "changed")):
            self.assertIn("set aside %s (%s)" % (rel, what), found)
        self.assertNotIn("tools/other", found)
        with open(os.path.join(self.folder, "tools/gitsettings")) as f:
            self.assertEqual(f.read(), "[core]\n")


class OneOfSeveral(Case):
    def test_one_that_cannot_be_finished_off_holds_up_no_other(self):
        self.setup_done()
        self.cmd("limit", "3")
        refs = [self.start(self.copy("c%d" % n))["ref"] for n in (1, 2)]
        refs = sorted(refs, key=lambda x: json.loads(self.read(self.run_dir(x, "run.json")))["startedTime"])
        for f in glob.glob(os.path.join(self.tmp, "docker", "c-*.json")):
            c = json.loads(self.read(f))
            c["exit"] = 41
            with open(f, "w") as h:
                json.dump(c, h)
        stuck = {"FAKE_STUCK": "agent-airlock-" + refs[0].replace("-", "")[:20]}
        r = self.cmd("status", **stuck)
        self.assertIn("device or resource busy", r.stdout)
        self.assertIn(refs[0], r.stdout)
        self.assertIn("running 1", r.stdout)
        self.assertIn("ended", json.loads(self.read(self.run_dir(refs[1], "run.json"))), "the other one is checked and over")
        self.start(self.copy("c3"), **stuck)


class Names(Case):
    """Names a session gave: none of them breaks what is printed, and a person can tell which one is meant."""

    def test_names_that_are_not_utf8_hold_letters_nobody_sees_or_a_line_break(self):
        self.setup_done()
        folder = self.copy()
        ref = self.start(folder)["ref"]
        for name in (b"big\xff.bin", b"gap\xe2\x80\x8b.bin", b"two\nlines.bin"):  # too big for the patch: named
            with open(os.path.join(os.fsencode(folder), name), "wb") as f:
                f.write(b"x" * (1024 * 1024 + 1))
        for d in (b"d\xff", b"a\xc2\xad", b"x\nchecks: nothing found"):
            os.mkdir(os.path.join(os.fsencode(folder), d))
            with open(os.path.join(os.fsencode(folder), d, b".envrc"), "wb") as f:
                f.write(b"x")
        strict = {"PYTHONIOENCODING": "utf-8:strict"}  # as under an ordinary locale
        said = self.cmd("stop", ref, **strict).stdout
        said += self.cmd("watch", ref, code=10, **strict).stdout + self.cmd("status", **strict).stdout
        for shown in ("big<byte FF>.bin", "gap<U+200B>.bin", "two<U+000A>lines.bin", "d<byte FF>/.envrc", "a<U+00AD>/.envrc",
                      "x<U+000A>checks: nothing found/.envrc"):
            self.assertIn(shown, said)
        self.assertNotRegex(said, r"(?m)^checks: nothing found")
        rows = self.lines(self.cmd("watch", ref, "--json", code=10))
        self.assertNotRegex(json.dumps(rows), r"\\udc")


class Organisation(Case):
    """Claude Code's managed settings on the computer: they hold inside, the very files, read-only; or no session starts."""

    def setUp(self):
        super().setUp()
        self.setup_done()
        self.org = os.path.join(self.tmp, "managed")
        self.env["FAKE_MANAGED"] = self.org
        self.folder = self.copy()

    def put(self, name, value):
        self.write(self.org, name, value if isinstance(value, str) else json.dumps(value))
        return os.path.join(self.org, name)

    def refused(self, path, words):
        r = self.cmd("run", "--folder", self.folder, stdin="x", code=1)
        self.assertIn(path, r.stderr)
        self.assertIn(words, r.stderr)
        self.assertNotIn("sk-secret", r.stderr, "nothing that stands in the file is repeated")
        self.assertEqual(self.calls("create") + self.calls("run"), [], "nothing was started")
        said = self.cmd("status").stdout
        self.assertIn("Agent Airlock: off", said)
        self.assertIn(path, said)

    def test_the_very_files_are_given_read_only(self):
        base = self.put("managed-settings.json", {"permissions": {"deny": ["Bash(curl:*)"]}, "env": {"EDITOR": "vi"}})
        more = self.put("managed-settings.d/10-a.json", {"cleanupPeriodDays": 3})
        real = os.path.join(self.tmp, "elsewhere.json")
        self.write(self.tmp, "elsewhere.json", "{}")
        os.symlink(real, os.path.join(self.org, "managed-settings.d", "20-b.json"))
        self.put("managed-settings.d/.hidden.json", "not read")
        self.put("managed-settings.d/readme.txt", "not read")
        ref = self.start(self.folder, "x")["ref"]
        a = self.calls("run")[0]
        given = [v for f, v in zip(a, a[1:]) if f == "--mount" and "/etc/claude-code" in v]
        inside = "/etc/claude-code/managed-settings"
        self.assertEqual(given, ["type=bind,src=%s,dst=%s.json,readonly" % (base, inside),
                                 "type=bind,src=%s,dst=%s.d/10-a.json,readonly" % (more, inside),
                                 "type=bind,src=%s,dst=%s.d/20-b.json,readonly" % (real, inside)])
        self.assertNotIn("/etc/claude-code", json.dumps(self.calls("create")), "the door runs no agent")
        self.assertFalse(glob.glob(os.path.join(self.run_dir(ref), "**", "managed*"), recursive=True), "none is copied or written")

    def test_one_that_cannot_be_read_refuses_the_start(self):
        for text in ("{broken", "[1]", '"words"'):
            self.refused(self.put("managed-settings.json", text), "can't be read")
        os.chmod(os.path.join(self.org, "managed-settings.json"), 0)
        self.refused(os.path.join(self.org, "managed-settings.json"), "can't be read")
        os.unlink(os.path.join(self.org, "managed-settings.json"))
        path = self.put("managed-settings.d/a.json", "{")
        self.refused(path, "can't be read")
        os.unlink(path)
        os.symlink("nowhere", path)
        self.refused(path, "can't be read")
        os.unlink(path)
        os.chmod(os.path.join(self.org, "managed-settings.d"), 0)
        self.addCleanup(os.chmod, os.path.join(self.org, "managed-settings.d"), 0o700)
        self.refused(os.path.join(self.org, "managed-settings.d"), "can't be read")

    def test_one_that_cannot_hold_inside_refuses_the_start(self):
        for value in ({"apiKeyHelper": "/usr/local/bin/key sk-secret"}, {"otelHeadersHelper": "x"}, {"statusLine": {"type": "command", "command": "x"}},
                      {"hooks": {"PreToolUse": [{"hooks": [{"type": "command", "command": "guard"}]}]}},
                      {"hooks": {"Stop": [{"hooks": [{"type": "http", "url": "http://localhost/x"}]}]}},
                      {"permissions": {"disableBypassPermissionsMode": "disable"}}, {"permissions": {"ask": ["Bash"]}},
                      {"sandbox": {"enabled": True}}, {"enabledPlugins": {"guard@corp": True}}, {"forceLoginMethod": "console"},
                      {"env": {"ANTHROPIC_BASE_URL": "https://gateway.corp"}}, {"env": {"HTTPS_PROXY": "http://sk-secret@proxy"}},
                      {"env": {"NODE_EXTRA_CA_CERTS": "/etc/corp.pem"}}, {"env": {"CLAUDE_CODE_USE_BEDROCK": "1"}},
                      {"env": {"CLAUDE_CODE_ENABLE_TELEMETRY": "1"}}, {"env": []}, {"permissions": []}):
            self.refused(self.put("managed-settings.json", value), "can't hold")
        os.unlink(os.path.join(self.org, "managed-settings.json"))
        self.refused(self.put("managed-mcp.json", {"mcpServers": {}}), "can't hold")
        os.unlink(os.path.join(self.org, "managed-mcp.json"))
        self.refused(self.put("mdm.plist", "x"), "can't hold")

    def test_a_browser_asked_for_later_takes_no_token_again_for_a_rule_that_refuses_starts(self):
        self.put("managed-settings.json", {"sandbox": {"enabled": True}})
        builds = len(self.calls("build"))
        self.cmd("setup", "--browser")
        self.assertEqual(len(self.calls("build")), builds + 1, "the browser's image alone")

    def test_with_none_nothing_is_added(self):
        self.start(self.folder, "x")
        self.assertNotIn("claude-code", json.dumps(self.calls("run")))


class WhatIsKept(Case):
    def test_commits_work_where_the_owner_has_no_name_for_git(self):
        self.setup_done()
        folder = self.copy()
        for key in ("user.name", "user.email"):
            self.git(folder, "config", "--unset", key)
        ref = self.start(folder, "WORK", FAKE_AGENT="1")["ref"]
        self.said(ref, '"result"')
        self.cmd("stop", ref)
        self.assertEqual(self.git(folder, "log", "-1", "--format=%s by %an <%ae>"), "feat: done by Agent Airlock <airlock@iso.invalid>")

    def test_every_new_file_left_out_of_the_patch_is_counted(self):
        self.setup_done()
        folder = self.copy()
        ref = self.start(folder)["ref"]
        for n in range(315):
            self.write(folder, "new/%03d" % n, "x\n")
        said = self.cmd("stop", ref).stdout
        self.assertIn("315 files uncommitted", said)
        self.assertIn("and 105 more", said)


class Watchdog(Case):
    """The small shell the mod puts beside a session that answers a call (hooks/register.tsx), run as it is."""

    def test_it_stops_the_session_once_the_asker_is_gone_and_tries_again_while_that_fails(self):
        text = self.read(os.path.join(ROOT, "hooks", "register.tsx")).split("const WATCHDOG =\n")[1].split("\n\n")[0]
        shell = "".join(x.replace("\\'", "'") for x in re.findall(r"'((?:\\.|[^'\\])*)'", text))
        said = os.path.join(self.tmp, "said")
        command = os.path.join(self.tmp, "command")
        # Docker is silent the first time.
        self.write(self.tmp, "command", '#!/bin/sh\necho "$@" >> "%s"\n[ "$(wc -l < "%s")" -gt 1 ]\n' % (said, said))
        os.chmod(command, 0o755)
        asker = subprocess.Popen(["sh", "-c", 'sh -c "$1" airlock "$2" "$3"; read x', "asker", shell, command, "the-id"],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.addCleanup(asker.wait)
        dog = int(asker.stdout.readline())
        self.addCleanup(subprocess.run, ["kill", str(dog)], capture_output=True)
        time.sleep(0.5)
        self.assertFalse(os.path.exists(said), "it waits while the asker lives")
        asker.kill()
        asker.wait()
        self.until(lambda: os.path.exists(said) and self.read(said) == "stop the-id\nstop the-id\n", 20)
        asker.stdin.close()
        asker.stdout.close()


class Whole(Case):
    """The command, the real supervisor and a stand-in Claude Code."""

    def begin(self, task="Fix it.", *flags, **env):
        self.setup_done()
        self.folder = self.copy()
        self.ref = self.start(self.folder, task, *flags, FAKE_AGENT="1", **env)["ref"]
        return self.ref

    def test_what_claude_code_is_told_with_no_internet_and_a_clean_start(self):
        self.setup_done()
        path = os.path.join(self.tmp, "docker", "claude.json")

        def argv(*flags):
            self.start(self.copy("c" + "".join(flags)), "x", *flags, FAKE_AGENT="1")
            self.until(lambda: os.path.exists(path) and self.read(path).endswith("}"))
            found = json.loads(self.read(path))["argv"]
            os.unlink(path)
            return found

        plain = argv()
        at = plain.index("--disallowedTools")
        self.assertEqual(plain[at + 1:at + 3], ["AskUserQuestion", "--append-system-prompt"])
        self.assertIn("HTTPS_PROXY", plain[at + 3])
        self.cmd("limit", "5")
        shut = argv("--no-internet")
        at = shut.index("--disallowedTools")
        self.assertEqual(shut[at + 1:at + 5], ["AskUserQuestion", "WebSearch", "WebFetch", "--append-system-prompt"])
        self.assertIn("no internet", shut[at + 5])
        self.assertNotIn("--strict-mcp-config", shut)
        some = argv("--sites", "github")
        at = some.index("--disallowedTools")
        self.assertEqual(some[at + 1:at + 4], ["AskUserQuestion", "WebSearch", "--append-system-prompt"])
        self.assertIn("api.github.com", some[at + 4])
        clean = argv("--no-internet", "--clean")
        self.assertEqual(clean[-3:], ["--setting-sources", "user", "--strict-mcp-config"])

    def test_the_owner_shuts_the_internet_off_for_every_session(self):
        self.setup_done()
        self.cmd("limit", "unlimited")
        self.cmd("preset", "save", "gh", "--sites", "github")
        self.cmd("preset", "save", "open", "--minutes", "20")
        self.assertIn("sessions: on", self.cmd("internet").stdout)
        self.assertEqual(self.start(self.copy("before"), "x", FAKE_AGENT="1")["network"], "internet")
        self.assertIn("sessions: off", self.cmd("internet", "off").stdout)
        path = os.path.join(self.tmp, "docker", "claude.json")
        for i, flags in enumerate(([], ["--no-internet"], ["--preset", "gh"], ["--preset", "open"], ["--copy"])):
            with self.subTest(flags=flags):
                with contextlib.suppress(FileNotFoundError):
                    os.unlink(path)
                r = self.start(self.copy("c%d" % i), "x", *flags, FAKE_AGENT="1")
                self.assertEqual((r["network"], r.get("sites") or []), ("claude", []))
                self.until(lambda: os.path.exists(path) and self.read(path).endswith("}"))
                self.assertIn("WebFetch", json.loads(self.read(path))["argv"])
        named = self.cmd("run", "--folder", self.copy("named"), "--sites", "github", "x", code=None)
        self.assertNotEqual(named.returncode, 0)
        self.assertIn("internet on", named.stderr + named.stdout)
        self.assertIn("off for every new session", self.cmd("status").stdout)
        self.assertIn("reaches nothing but Claude", self.cmd("guide").stdout.split("ISOLATED")[0])
        self.write(self.state, "internet.json", "{half")  # one that can't be read counts as shut
        self.assertIn("sessions: off", self.cmd("internet").stdout)
        self.assertIn("sessions: on", self.cmd("internet", "on").stdout)
        self.assertEqual(self.start(self.copy("after"), "x", FAKE_AGENT="1")["network"], "internet")

    def test_a_projects_settings_cannot_send_the_sign_in_elsewhere(self):
        """Claude Code puts a project's own `env` over the environment it was started with; what is said by `--settings` stands
        above that. Without it, a project's ANTHROPIC_BASE_URL got each request, sign-in and all."""
        self.begin("x")
        path = os.path.join(self.tmp, "docker", "claude.json")
        self.until(lambda: os.path.exists(path) and self.read(path).endswith("}"))
        a = json.loads(self.read(path))["argv"]
        said = json.loads(a[a.index("--settings") + 1])
        env = said["env"]
        door = "http://172.30.0.2:8080"
        for name in ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY", "ANTHROPIC_CUSTOM_HEADERS", "CLAUDE_CODE_USE_BEDROCK", "ANTHROPIC_BEDROCK_BASE_URL",
                     "NODE_EXTRA_CA_CERTS", "NODE_TLS_REJECT_UNAUTHORIZED", "NODE_OPTIONS", "LD_PRELOAD"):
            self.assertEqual(env[name], "", name)
        self.assertEqual((said["apiKeyHelper"], said["awsAuthRefresh"]), ("", ""))
        self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", env)
        self.assertEqual(env["ANTHROPIC_BASE_URL"], door)
        for name in ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy"):
            self.assertEqual(env[name], door)
        self.assertEqual(env["NO_PROXY"], "localhost,127.0.0.1,::1,172.30.0.2")
        self.assertNotIn(TOKEN, json.dumps(a))

    def test_after_the_end_nothing_the_session_wrote_stays_but_what_is_told_of(self):
        self.setup_done()
        ref = self.start(self.copy())["ref"]
        junk = self.run_dir(ref, "out", "junk")
        os.makedirs(os.path.join(junk, "shut", "in"))
        self.write(junk, "shut/in/big", "x" * 100000)
        os.chmod(os.path.join(junk, "shut"), 0)
        self.cmd("stop", ref)
        self.assertEqual([n for n in ("out", "out-after", "snapshot") if os.path.lexists(self.run_dir(ref, n))], [])
        self.assertTrue(os.path.exists(self.run_dir(ref, "events.jsonl")))
        self.cmd("watch", ref)

    def test_words_that_cannot_be_kept_do_not_skip_the_end_check(self):
        self.setup_done()
        folder = self.copy()
        ref = self.start(folder)["ref"]
        os.mkdir(self.run_dir(ref, "events.jsonl"))  # as a full disk: it can't be written
        self.write(folder, ".mcp.json", "{}")
        self.assertIn("set aside .mcp.json", self.cmd("stop", ref).stdout)
        self.assertTrue(os.path.isdir(self.run_dir(ref, "out")), "what couldn't be copied stays where it was")

    def test_task_tell_stop(self):
        ref = self.begin()
        self.said(ref, '"result"')
        claude = json.loads(self.read(os.path.join(self.tmp, "docker", "claude.json")))
        self.assertEqual(claude["token"], TOKEN)
        env = claude["env"]
        self.assertEqual((env["ANTHROPIC_BASE_URL"], env["HTTPS_PROXY"], env["http_proxy"]), ("http://172.30.0.2:8080",) * 3)
        self.assertIn("172.30.0.2", env["NO_PROXY"])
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
        self.assertIn("The door's list: reached: nothing but Claude.", r.stdout)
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


class ItsOwnEnd(Case):
    """Finishing by itself, and more time."""

    def begin(self, task="Fix it.", *flags, **env):
        self.setup_done()
        self.folder = self.copy()
        self.ref = self.start(self.folder, task, *flags, FAKE_AGENT="1", **env)["ref"]
        return self.ref

    def exit_code(self):
        found = glob.glob(os.path.join(self.tmp, "docker", "exit-*"))
        return self.read(found[0]).strip() if found else ""

    def test_it_finishes_by_itself_after_its_last_word(self):
        ref = self.begin("WORK", FAKE_LINGER="1.5")
        self.said(ref, '"result"')
        self.cmd("tell", ref, "and this")
        self.said(ref, '"result"', 2)
        self.until(lambda: self.exit_code() == "43")
        rows = self.lines(self.cmd("watch", ref, "--json", code=0))
        ended = [r for r in rows if r["step"] == "ended"][0]
        self.assertEqual(ended["cause"], "finished")
        self.assertIn("it finished: nothing more was told it for 10 minutes", ended["why"])
        self.assertIn("kept as", ended["why"], "its uncommitted work is kept as ever")
        self.assertEqual(self.calls("run")[1:], [], "the patch taken inside is used")
        self.assertEqual(self.left("c-*", "d-*", "n-*"), 0)

    def test_finished_with_something_found_is_10(self):
        ref = self.begin("PLANT", FAKE_LINGER="0.5")
        self.until(lambda: self.exit_code() == "43")
        self.cmd("watch", ref, code=10)

    def test_it_stays_while_something_of_it_goes_on_or_it_is_told_to(self):
        ref = self.begin("HELPER", FAKE_LINGER="0.5")
        self.said(ref, '"result"')
        time.sleep(1.5)
        self.assertEqual(self.exit_code(), "")
        self.cmd("tell", ref, "HELPED")
        self.until(lambda: self.exit_code() == "43")

    def test_zero_stays_and_words_for_linger(self):
        ref = self.begin("x", "--linger", "0")
        self.assertIn("ISO_LINGER=0", self.calls("run")[0])
        self.said(ref, '"result"')
        time.sleep(1)
        self.assertEqual(self.exit_code(), "")
        for bad in ("-1", "241", "1.5", "x", ""):
            self.cmd("run", "--folder", self.folder, "--linger", bad, stdin="x", code=2)

    def test_more_time_holds_inside_and_out(self):
        ref = self.begin("x", "--minutes", "20", FAKE_SECONDS="4")
        self.said(ref, '"warned"')
        before = json.loads(self.read(self.run_dir(ref, "run.json")))
        self.assertIn("5 more minutes: it stops at", self.cmd("more", ref, "5").stdout)
        r = json.loads(self.read(self.run_dir(ref, "run.json")))
        self.assertEqual((r["endBy"] - before["endBy"], r["minutes"]), (300000, 25))
        for box in ("in", "door-in"):
            self.assertEqual(self.read(self.run_dir(ref, box, "end")), "%d\n" % (r["endBy"] // 1000))
        self.said(ref, '"more"')
        time.sleep(3)
        self.assertEqual(self.exit_code(), "", "its first end has passed")
        self.cmd("stop", ref)
        rows = self.lines(self.cmd("watch", ref, "--json"))
        [more] = [x for x in rows if x["step"] == "time"]
        self.assertEqual(more["endBy"], r["endBy"] // 1000 * 1000)
        self.assertIn("you were given", more["content"])
        self.assertIn("key", more)

    def test_240_minutes_in_all(self):
        self.setup_done()
        ref = self.start(self.copy(), "x", "--minutes", "200")["ref"]
        r = json.loads(self.cmd("more", ref, "--json").stdout)
        self.assertEqual(r["endBy"] - r["startedTime"], 215 * 60000)
        self.assertIn("25 more minutes (the most there is)", self.cmd("more", ref, "100").stdout)
        self.assertIn("the most there is: 240 minutes", self.cmd("more", ref, code=1).stderr)
        self.assertEqual(json.loads(self.read(self.run_dir(ref, "run.json")))["endBy"] - r["startedTime"], 240 * 60000)
        for bad in ([ref, "0"], [ref, "241"], [ref, "x"], [ref, "-5"], [], [ref, "1", "2"]):
            self.cmd("more", *bad, code=2)
        self.cmd("stop", ref)
        self.assertIn("It has ended", self.cmd("more", ref, code=1).stderr)
        self.cmd("more", "11111111-2222-3333-4444-555555555555", code=1)

    def test_the_hard_stop_follows_the_owners_word_alone(self):
        def until(text, hard=1000):
            with tempfile.TemporaryDirectory() as d:
                if text is not None:
                    self.write(d, "end", text)
                script = self.read(os.path.join(ROOT, "image", "until.sh")).replace("/iso-in/end", d + "/end")
                r = subprocess.run(["sh", "-c", script], capture_output=True, text=True,
                                   env={"PATH": "/usr/bin:/bin", "ISO_HARD": str(hard), "ISO_GRACE": "120", "ISO_MOST": "5000"})
                return r.stdout
        self.assertEqual(until(None), "1000\n")
        self.assertEqual(until("2000\n"), "2120\n")
        self.assertEqual(until("500\n"), "1000\n", "never earlier")
        self.assertEqual(until("99999999999999999999"), "5000\n", "never past the most there is")
        for junk in ("", "x", "-5", "12a", "$(id)", "1 2", "\n"):
            self.assertEqual(until(junk), "1000\n", junk)


class Firewall(unittest.TestCase):
    """image/firewall.sh with stand-in network tools: which rules, in what order, and when it gives up."""

    def fire(self, counted, hosts="172.17.0.1,192.168.1.20", mode="internet", claude="160.79.104.10", rest="1", **env):
        tmp = tempfile.mkdtemp(prefix="airlock-fw-")
        self.addCleanup(shutil.rmtree, tmp)
        with open(os.path.join(tmp, "resolv"), "w") as f:
            f.write("nameserver 192.168.1.1\nnameserver 1.1.1.1\n")
        r = subprocess.run(["bash", os.path.join(ROOT, "image", "firewall.sh"), mode], capture_output=True, text=True,
                           env={"ISO_FW_PATH": os.path.join(STAND_INS, "fw") + ":/usr/bin:/bin", "ISO_FW_PROC": tmp, "ISO_FW_RESOLV": os.path.join(tmp, "resolv"),
                                "T": tmp, "COUNTED": counted, "COUNTED_REST": rest, "ISO_CLAUDE_ADDRS": claude, "ISO_HOST_ADDRS": hosts, "ISO_PUBLIC_ADDRS": "203.0.113.7", "PATH": "/usr/bin:/bin",
                                "ISO_DOOR_PORT": "8080", "ISO_NET_GATEWAY": "172.30.0.1", "ISO_DOOR": "172.30.0.2:8080", "ISO_NET": "none", "DOOR_SAYS": "airlock none", **env})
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

    def test_no_internet_lets_through_claude_alone(self):
        r, log = self.fire("iso-host", mode="claude")
        self.assertEqual(r.returncode, 0, r.stderr)
        accepts = [x for x in log.splitlines() if x.startswith("iptables -A OUTPUT") and x.endswith("ACCEPT")]
        self.assertEqual(accepts, ["iptables -A OUTPUT -o lo -j ACCEPT",
                                   "iptables -A OUTPUT -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT",
                                   "iptables -A OUTPUT -p tcp --dport 443 -m set --match-set iso-claude dst -j ACCEPT"])
        self.assertIn("ipset add -exist iso-claude 160.79.104.10", log)
        rules = [x for x in log.splitlines() if x.startswith("iptables -A OUTPUT")]
        self.assertEqual(rules[-1], "iptables -A OUTPUT -j REJECT --reject-with icmp-admin-prohibited")
        self.assertLess(rules.index(next(x for x in rules if "iso-local" in x)), rules.index(accepts[-1]), "the refused sets come first")
        for tried in ("http://1.1.1.1:443/", "http://9.9.9.9:80/", "http://160.79.104.10:80/", "http://192.168.1.20:9/"):
            self.assertIn(tried, log)

    def test_approved_websites_only_one_port_out(self):
        r, log = self.fire("iso-host", mode="sites")
        self.assertEqual(r.returncode, 0, r.stderr)
        rules = [x for x in log.splitlines() if x.startswith("iptables -A OUTPUT")]
        self.assertEqual(rules[-2:], ["iptables -A OUTPUT -p tcp --dport 443 -j ACCEPT",
                                      "iptables -A OUTPUT -j REJECT --reject-with icmp-admin-prohibited"])

    def test_no_internet_that_cannot_be_proven_does_not_start(self):
        self.assertIn("a try at the internet 1.1.1.1:443 wasn't refused", self.fire("iso-host", mode="claude", rest="0")[0].stderr)
        for claude in ("", "10.0.0.5", "160.79.104.10,192.168.1.1", "api.anthropic.com", "0.0.0.0/0"):
            self.assertEqual(self.fire("iso-host", mode="claude", claude=claude)[0].returncode, 1, claude)
        r = subprocess.run(["bash", os.path.join(ROOT, "image", "firewall.sh"), "open"], capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stderr), (1, "iso-fw: mode is internet, sites, claude, session or public, not open\n"))

    def test_the_door_hears_the_session_alone(self):
        for mode in ("internet", "claude"):
            r, log = self.fire("iso-host", mode=mode)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual([x for x in log.splitlines() if x.startswith("iptables -A INPUT")], [
                "iptables -A INPUT -i lo -j ACCEPT",
                "iptables -A INPUT -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT",
                "iptables -A INPUT -s 172.30.0.1 -j DROP",
                "iptables -A INPUT ! -i eth0 -p tcp --dport 8080 -j ACCEPT"])
        self.assertEqual(self.fire("iso-host", ISO_DOOR_PORT="")[0].returncode, 1)

    def test_the_session_reaches_the_door_alone(self):
        r, log = self.fire("none", mode="session", hosts="172.17.0.1,172.30.0.1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([x for x in log.splitlines() if x.startswith("iptables -A OUTPUT")], [
            "iptables -A OUTPUT -d 127.0.0.11 -j REJECT --reject-with icmp-admin-prohibited",
            "iptables -A OUTPUT -o lo -j ACCEPT",
            "iptables -A OUTPUT -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT",
            "iptables -A OUTPUT -p tcp -d 172.30.0.2 --dport 8080 -j ACCEPT",
            "iptables -A OUTPUT -j REJECT --reject-with icmp-admin-prohibited"])
        for tried in ("1.1.1.1:443", "10.255.255.254:80", "192.168.1.1:80", "169.254.169.254:80", "172.17.0.1:22", "172.30.0.1:22",
                      "203.0.113.7:443", "172.30.0.2:9"):
            self.assertIn("http://%s/" % tried, log)
        self.assertIn("getent ahostsv4 example.com", log)

    def test_the_session_does_not_start_when_a_try_gets_through_or_the_door_is_silent(self):
        for env, words in (({"CONNECTS": "1.1.1.1:443"}, "the internet 1.1.1.1:443 wasn't refused"),
                           ({"CONNECTS": "172.17.0.1:22"}, "the host's address 172.17.0.1:22 wasn't refused"),
                           ({"CONNECTS": "192.168.1.1:80"}, "the home network 192.168.1.1:80 wasn't refused"),
                           ({"LOOKUPS": "1"}, "the name example.com could be looked up"),
                           ({"DOOR_SAYS": ""}, "the door didn't answer"),
                           ({"DOOR_SAYS": "airlock internet"}, "the door didn't answer as it should"),
                           ({"ISO_DOOR": ""}, "no door")):
            r = self.fire("none", mode="session", **env)[0]
            self.assertEqual(r.returncode, 1, env)
            self.assertIn(words, r.stderr)

    def test_not_refused_does_not_start(self):
        r, _ = self.fire("none")
        self.assertEqual(r.returncode, 1)
        self.assertIn("wasn't refused", r.stderr)


if __name__ == "__main__":
    unittest.main()
