#!/usr/bin/env python3
"""The command with real Docker and the image's real Claude Code, but a made-up sign-in: Claude's service is a stand-in.

  XDG_STATE_HOME=<throwaway> python3 test/real/try.py setup | run ... | watch <id> | stop <id> | ...

The words are the command's own. Two things differ, in the door's container alone: test/real/door.py runs in place of the
image's door.py (which it loads), and test/stand-ins/service.py answers there on loopback as Claude's service. `setup`
stores the made-up token. What the stand-in was asked is in <run>/door-out/asked.jsonl. See test/real.md."""
import importlib.machinery
import importlib.util
import io
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.dont_write_bytecode = True
MADE_UP = "sk-ant-oat01-the-owners-" + "x" * 40


def command():
    loader = importlib.machinery.SourceFileLoader("airlock", os.path.join(ROOT, "bin", "agent-airlock"))
    m = importlib.util.module_from_spec(importlib.util.spec_from_loader("airlock", loader))
    loader.exec_module(m)
    return m


def main(argv):
    if not os.environ.get("XDG_STATE_HOME"):
        sys.exit("Set XDG_STATE_HOME to a throwaway folder first: this must not touch your own state.")
    m = command()
    m.ensure_state()
    tls = m.state("try-tls")
    if not os.path.isdir(tls):
        os.mkdir(tls)
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "30", "-subj", "/CN=" + m.CLAUDE_HOST,
                        "-addext", "subjectAltName=DNS:" + m.CLAUDE_HOST, "-keyout", tls + "/key.pem", "-out", tls + "/cert.pem"],
                       check=True, capture_output=True)
    real = m.door_args

    def door_args(*args):
        a = real(*args)
        at = a.index(a[-2])
        more = []
        for src, dst in ((HERE + "/door.py", "/iso-image/door.py"), (ROOT + "/image/door.py", "/iso-image/real_door.py"),
                         (ROOT + "/test/stand-ins/service.py", "/iso-image/service.py"), (tls, "/iso-image/tls")):
            more += ["--mount", m.mount(src, dst, True)]
        return a[:at] + more + a[at:]

    m.door_args = door_args
    if argv[:1] == ["setup"]:
        sys.stdin = io.TextIOWrapper(io.BytesIO(MADE_UP.encode()))
    return m.main(argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
