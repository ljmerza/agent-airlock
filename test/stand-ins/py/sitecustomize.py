"""Stand-in for the name lookup of Claude's service: $FAKE_CLAUDE_ADDRS, addresses with commas; empty fails as a lookup does."""
import os
import socket
import sys

# The organisation's rules of the computer the tests run on are never looked at: $FAKE_MANAGED stands for its folder.
_managed = os.environ.get("FAKE_MANAGED", "/nonexistent/claude-code")
sys.airlock_managed = (_managed, [_managed + "/mdm.plist"])


def getaddrinfo(host, port, *_, **__):
    if host == os.environ.get("FAKE_HOME_NAME"):  # a public name that leads into the home network
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.1", port))]
    found = [a for a in os.environ.get("FAKE_CLAUDE_ADDRS", "160.79.104.10").split(",") if a]
    if host != "api.anthropic.com" or not found:
        raise socket.gaierror(-2, "Name or service not known")
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, port)) for a in found]


socket.getaddrinfo = getaddrinfo
