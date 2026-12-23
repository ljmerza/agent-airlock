"""Fetches what a project's lock files name, for `agent-airlock packages fill`: in a container of its own, with no sign-in, whose door
passes only npm's and PyPI's hosts. Nothing that is fetched is run or unpacked: each file is downloaded whole, its sum
is checked against the lock file's, and it is written under that sum (npm) or its own name (pip). The command checks the
sums again, against the lock files' own text, before anything goes into the store.

/iso-in has the lock files (package-lock.json, uv.lock, requirements.txt) and have.json (the names in the store already), /iso-out gets npm/<sha512>, pip/<wheel> and report.json.
"""
import base64
import concurrent.futures
import hashlib
import json
import os
import platform
import re
import sys
import tomllib
import urllib.request

IN, OUT = "/iso-in", "/iso-out"
ONE_MAX, ALL_MAX = 400 * 1024 * 1024, 6 * 1024 * 1024 * 1024
NPM = re.compile(r"^https://registry\.npmjs\.org/[A-Za-z0-9@%._~/+-]+\.tgz$")
WHEEL_AT = re.compile(r"^https://files\.pythonhosted\.org/packages/[0-9a-f/]+/([A-Za-z0-9_.+!-]+\.whl)$")
CPU = {"x86_64": "x64", "aarch64": "arm64"}.get(platform.machine(), platform.machine())


def is_for_here(entry):
    """npm's os, cpu and libc fields: whether this machine's container would use the package."""
    for key, mine in (("os", "linux"), ("cpu", CPU), ("libc", "glibc")):
        said = entry.get(key)
        said = [said] if isinstance(said, str) else said
        if said and ("!" + mine in said or (mine not in said and not all(str(x).startswith("!") for x in said))):
            return False
    return True


def npm_entries(lock):
    """Every package a package-lock.json names: the flat list of version 2 and 3, or the tree of version 1."""
    if isinstance(lock.get("packages"), dict):
        for path, e in lock["packages"].items():
            if path and isinstance(e, dict) and not e.get("link") and not e.get("inBundle"):
                yield path.rsplit("node_modules/", 1)[-1], e
        return
    todo = [lock]
    while todo:
        for name, e in (todo.pop().get("dependencies") or {}).items():
            if isinstance(e, dict):
                todo.append(e)
                if not e.get("bundled"):
                    yield name, e


def npm_wanted(lock, left_out):
    found = {}
    for name, e in npm_entries(lock):
        if not ("resolved" in e or "integrity" in e) and "node_modules/" not in name and not e.get("version"):
            continue  # a folder of the project itself
        if not is_for_here(e):
            continue
        url, sums = str(e.get("resolved", "")), [s[7:] for s in str(e.get("integrity", "")).split() if s.startswith("sha512-")]
        if not NPM.match(url) or ".." in url:
            left_out.append("npm %s: not from registry.npmjs.org" % name)
        elif not sums:
            left_out.append("npm %s: the lock file has no sha512 sum for it" % name)
        else:
            try:
                found[base64.b64decode(sums[0].split("?")[0], validate=True).hex()] = url
            except ValueError:
                left_out.append("npm %s: its sum can't be read" % name)
    return [("npm", h, url) for h, url in found.items()]


def tag_order():
    from pip._vendor.packaging import tags
    return {str(t): i for i, t in enumerate(tags.sys_tags())}


def best(files, order):
    """Of [(wheel's file name, ...)], the one pip would take here; None when none fits."""
    ranked = []
    for f in files:
        parts = f[0][:-4].split("-")
        if len(parts) in (5, 6):
            ranks = [order[t] for t in ("%s-%s-%s" % (a, b, c) for a in parts[-3].split(".") for b in parts[-2].split(".") for c in parts[-1].split(".")) if t in order]
            if ranks:
                ranked.append((min(ranks), f))
    return min(ranked)[1] if ranked else None


def uv_wanted(text, left_out, order):
    found = []
    for p in tomllib.loads(text).get("package") or []:
        name, source = p.get("name", "?"), p.get("source") or {}
        if any(k in source for k in ("editable", "virtual", "directory", "path", "workspace")):
            continue  # the project itself
        wheels = []
        for w in p.get("wheels") or []:
            m = WHEEL_AT.match(str(w.get("url", "")))
            h = re.match(r"^sha256:([0-9a-f]{64})$", str(w.get("hash", "")))
            if m and h:
                wheels.append((m.group(1), h.group(1), w["url"]))
        one = best(wheels, order)
        if one:
            found.append(("pip",) + one)
        else:
            left_out.append("pip %s: no ready-built wheel from PyPI with a sum fits here (a source form isn't fetched: building it would run it)" % name)
    return found


PINNED = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[[^\]]*\])?\s*==\s*([A-Za-z0-9._+!-]+)\s*(?:;.*?)?((?:\s*--hash[= ]sha256:[0-9a-f]{64})+)$")


def requirements_wanted(text, left_out, order):
    found = []
    for line in re.sub(r"\\\r?\n", " ", text).splitlines():
        line = re.sub(r"(^|\s)#.*$", "", line).strip()
        if not line:
            continue
        m = PINNED.match(line)
        if not m:
            left_out.append("requirements.txt: %s (only `name==version --hash=sha256:...` is fetched)" % line[:80])
            continue
        name, version, sums = m.group(1), m.group(2), set(re.findall(r"sha256:([0-9a-f]{64})", m.group(3)))
        try:
            page = json.loads(get("https://pypi.org/simple/%s/" % re.sub(r"[-_.]+", "-", name).lower(), "application/vnd.pypi.simple.v1+json"))
        except (OSError, ValueError) as e:
            left_out.append("pip %s: PyPI's list of its files couldn't be had (%s)" % (name, e))
            continue
        wheels = []
        for f in page.get("files") or []:
            h, at = (f.get("hashes") or {}).get("sha256"), WHEEL_AT.match(str(f.get("url", "")))
            if at and h in sums:
                wheels.append((at.group(1), h, f["url"]))
        one = best(wheels, order)
        if one:
            found.append(("pip",) + one)
        else:
            left_out.append("pip %s %s: no ready-built wheel whose sum is listed fits here (a source form isn't fetched: building it would run it)" % (name, version))
    return found


def get(url, accept="*/*"):
    req = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": "agent-airlock"})
    with urllib.request.urlopen(req, timeout=60) as r:
        data = r.read(ONE_MAX + 1)
    if len(data) > ONE_MAX:
        raise OSError("too large")
    return data


def fetch(item):
    """Downloads one, and keeps it only when its sum is the lock file's; what went wrong in words, or its size."""
    kind, name, *rest = item
    want, url = (name, rest[0]) if kind == "npm" else rest
    for attempt in range(3):
        try:
            data = get(url)
            break
        except OSError as e:
            if attempt == 2:
                return "%s %s: couldn't be fetched (%s)" % (kind, url.rsplit("/", 1)[-1], e)
    if hashlib.new("sha512" if kind == "npm" else "sha256", data).hexdigest() != want:
        return "%s %s: ITS SUM ISN'T THE LOCK FILE'S: not kept" % (kind, url.rsplit("/", 1)[-1])
    with open(os.path.join(OUT, kind, name), "xb") as f:
        f.write(data)
    return len(data)


def main():
    left_out, wanted = [], []

    def lock(name, read):
        try:
            with open(os.path.join(IN, name), encoding="utf-8") as f:
                text = f.read()
        except FileNotFoundError:
            return
        try:
            wanted.extend(read(text))
        except (ValueError, TypeError, AttributeError, KeyError, RecursionError) as e:
            left_out.append("%s: couldn't be read (%s)" % (name, type(e).__name__))

    lock("package-lock.json", lambda t: npm_wanted(json.loads(t), left_out))
    lock("uv.lock", lambda t: uv_wanted(t, left_out, tag_order()))
    lock("requirements.txt", lambda t: requirements_wanted(t, left_out, tag_order()))
    for kind in ("npm", "pip"):
        os.makedirs(os.path.join(OUT, kind), exist_ok=True)
    try:
        with open(os.path.join(IN, "have.json")) as f:
            have = set(json.load(f))
    except FileNotFoundError:
        have = set()
    wanted = [w for w in dict.fromkeys(wanted) if w[1] not in have]
    total = 0
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        for got in pool.map(fetch, wanted):
            if isinstance(got, str):
                left_out.append(got)
            else:
                total += got
            if total > ALL_MAX:
                left_out.append("the rest: more than %d GB in all" % (ALL_MAX >> 30))
                pool.shutdown(cancel_futures=True)
                break
    with open(os.path.join(OUT, "report.json"), "w") as f:
        json.dump({"wanted": len(wanted), "leftOut": left_out}, f)


if __name__ == "__main__":
    sys.exit(main())
