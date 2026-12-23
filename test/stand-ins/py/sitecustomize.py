"""Stand-in for the name lookup of Claude's service: $FAKE_CLAUDE_ADDRS, addresses with commas; empty fails as a lookup does."""
import os
import socket


def getaddrinfo(host, port, *_, **__):
    found = [a for a in os.environ.get("FAKE_CLAUDE_ADDRS", "160.79.104.10").split(",") if a]
    if host != "api.anthropic.com" or not found:
        raise socket.gaierror(-2, "Name or service not known")
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, port)) for a in found]


socket.getaddrinfo = getaddrinfo
