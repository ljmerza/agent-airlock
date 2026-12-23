"""image/fetch.py's own tests: what lock files come to, and what is kept. No network: `get` is a stand-in."""
import base64
import hashlib
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("fetch", os.path.join(ROOT, "image", "fetch.py"))
fetch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fetch)
fetch.CPU = "x64"

NPM = "https://registry.npmjs.org/%s/-/%s-1.0.0.tgz"
PYPI = "https://files.pythonhosted.org/packages/aa/bb/cc/"
ORDER = {"cp312-cp312-manylinux_2_17_x86_64": 0, "cp312-abi3-manylinux_2_17_x86_64": 1, "py3-none-any": 2}
sri = lambda data: "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode()
sha = lambda data: hashlib.sha256(data).hexdigest()


class Npm(unittest.TestCase):
    def wanted(self, lock):
        left_out = []
        return [w[2] for w in fetch.npm_wanted(lock, left_out)], left_out

    def test_what_a_lock_file_names(self):
        one = lambda name, **more: dict({"version": "1.0.0", "resolved": NPM % (name, name), "integrity": sri(name.encode())}, **more)
        found, left_out = self.wanted({"lockfileVersion": 3, "packages": {
            "": {"name": "me"}, "packages/mine": {"name": "mine"}, "node_modules/mine": {"link": True, "resolved": "packages/mine"},
            "node_modules/a": one("a"), "node_modules/x/node_modules/@s/b": one("@s/b"), "node_modules/dev": one("dev", dev=True),
            "node_modules/mac": one("mac", os=["darwin"]), "node_modules/arm": one("arm", cpu=["arm64"]), "node_modules/musl": one("musl", libc=["musl"]),
            "node_modules/here": one("here", os=["linux"], cpu=["x64"], libc=["glibc"]), "node_modules/notwin": one("notwin", os=["!win32"]),
            "node_modules/inb": {"version": "1", "inBundle": True},
            "node_modules/git": one("git", resolved="git+ssh://git@github.com/a/b.git#1"), "node_modules/evil": one("evil", resolved="https://evil.test/a.tgz"),
            "node_modules/evil2": one("evil2", resolved="https://registry.npmjs.org@evil.test/a.tgz"), "node_modules/up": one("up", resolved="https://registry.npmjs.org/../a.tgz"),
            "node_modules/old": one("old", integrity="sha1-aaaa"), "node_modules/none": {"version": "1.0.0"}}})
        self.assertEqual(found, [NPM % (n, n) for n in ("a", "@s/b", "dev", "here", "notwin")])
        self.assertEqual(sorted(x.split(":")[0] for x in left_out), ["npm evil", "npm evil2", "npm git", "npm none", "npm old", "npm up"])

    def test_the_first_kind_of_lock_file(self):
        found, _ = self.wanted({"lockfileVersion": 1, "dependencies": {"a": {"resolved": NPM % ("a", "a"), "integrity": sri(b"a"), "dependencies": {
            "b": {"resolved": NPM % ("b", "b"), "integrity": sri(b"b")}, "c": {"version": "1", "bundled": True}}}}})
        self.assertEqual(sorted(found), [NPM % ("a", "a"), NPM % ("b", "b")])


class Pip(unittest.TestCase):
    def test_uv_lock_takes_the_wheel_that_fits(self):
        wheel = lambda name, at=PYPI: '{ url = "%s%s", hash = "sha256:%s" }' % (at, name, "a" * 64)
        text = """
[[package]]
name = "me"
source = { editable = "." }
[[package]]
name = "a"
source = { registry = "https://pypi.org/simple" }
sdist = { url = "%sa-1.tar.gz", hash = "sha256:%s" }
wheels = [%s]
[[package]]
name = "onlysource"
source = { registry = "https://pypi.org/simple" }
sdist = { url = "%sonlysource-1.tar.gz", hash = "sha256:%s" }
[[package]]
name = "elsewhere"
source = { registry = "https://evil.test/simple" }
wheels = [%s]
""" % (PYPI, "b" * 64, ", ".join(map(wheel, ("a-1-py3-none-any.whl", "a-1-cp312-cp312-manylinux_2_17_x86_64.manylinux2014_x86_64.whl", "a-1-cp312-cp312-win_amd64.whl"))),
       PYPI, "c" * 64, wheel("elsewhere-1-py3-none-any.whl", "https://evil.test/packages/aa/"))
        left_out = []
        found = fetch.uv_wanted(text, left_out, ORDER)
        self.assertEqual([f[1] for f in found], ["a-1-cp312-cp312-manylinux_2_17_x86_64.manylinux2014_x86_64.whl"])
        self.assertEqual([x.split(":")[0] for x in left_out], ["pip onlysource", "pip elsewhere"])

    def test_requirements_only_pinned_with_sums(self):
        page = {"files": [{"filename": n, "url": PYPI + n, "hashes": {"sha256": h * 64}} for n, h in (
            ("a_b-1.0-py3-none-any.whl", "1"), ("a_b-2.0-py3-none-any.whl", "2"), ("a_b-1.0.tar.gz", "3"))]}
        asked, left_out = [], []

        def get(url, accept="*/*"):
            asked.append(url)
            return json.dumps(page).encode()
        text = """# made by hand
--index-url https://evil.test/simple
-r other.txt
A.b[extra]==1.0 ; python_version >= "3.8" \\
    --hash=sha256:%s \\
    --hash=sha256:%s   # via x
plain==1.0
loose>=1.0 --hash=sha256:%s
c @ https://evil.test/c.whl --hash=sha256:%s
A.b==1.0 --hash=sha256:%s
""" % ("1" * 64, "3" * 64, "1" * 64, "1" * 64, "3" * 64)
        with mock.patch.object(fetch, "get", get):
            found = fetch.requirements_wanted(text, left_out, ORDER)
        self.assertEqual([(f[1], f[2]) for f in found], [("a_b-1.0-py3-none-any.whl", "1" * 64)])
        self.assertEqual(asked, ["https://pypi.org/simple/a-b/"] * 2)
        self.assertEqual(len(left_out), 6)
        self.assertIn("a source form isn't fetched", left_out[-1])


class Kept(unittest.TestCase):
    def test_only_what_has_the_lock_files_sum_is_kept(self):
        tmp = tempfile.mkdtemp(prefix="airlock-fetch-")
        self.addCleanup(shutil.rmtree, tmp)
        for d in ("in", "out"):
            os.mkdir(os.path.join(tmp, d))
        lock = {"packages": {"node_modules/%s" % n: {"resolved": NPM % (n, n), "integrity": sri(n.encode())} for n in ("good", "bad", "gone", "had")}}
        with open(os.path.join(tmp, "in", "package-lock.json"), "w") as f:
            json.dump(lock, f)
        with open(os.path.join(tmp, "in", "uv.lock"), "w") as f:
            f.write("not [toml")
        with open(os.path.join(tmp, "in", "have.json"), "w") as f:
            json.dump([hashlib.sha512(b"had").hexdigest()], f)
        asked = []

        def get(url, accept="*/*"):
            asked.append(url.split("/")[3])
            if "gone" in url:
                raise OSError("404")
            return b"swapped" if "bad" in url else url.split("/")[3].encode()
        with mock.patch.multiple(fetch, IN=tmp + "/in", OUT=tmp + "/out", get=get), mock.patch.object(fetch, "tag_order", dict):
            fetch.main()
        self.assertEqual(os.listdir(os.path.join(tmp, "out", "npm")), [hashlib.sha512(b"good").hexdigest()])
        self.assertNotIn("had", asked)
        with open(os.path.join(tmp, "out", "report.json")) as f:
            said = " | ".join(json.load(f)["leftOut"])
        for words in ("bad-1.0.0.tgz: ITS SUM ISN'T THE LOCK FILE'S", "gone-1.0.0.tgz: couldn't be fetched", "uv.lock: couldn't be read"):
            self.assertIn(words, said)


if __name__ == "__main__":
    unittest.main()
