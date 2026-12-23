"""The door: the one way out of an isolated session, in a container of its own beside it. It holds the owner's sign-in,
which the session never gets, and answers two things on one port, to the session alone:

  - Claude's service: POST /v1/messages and its count_tokens. It drops the sign-in that came with a request (which must be
    this session's made-up one), puts the owner's on, passes only headers it knows, and streams the answer.
  - the web, as a proxy (CONNECT, and plain http), as far as the session's reach goes: the internet, the websites the owner
    approved (by the name asked for and the name in the TLS opening, which must agree), or none.

It runs with no capabilities and no packages. The firewall around it (firewall.sh) refuses the home network, this
machine and link-local addresses whatever this program does. What it is told is in /iso-in, which the session never sees:
door.json (its reach), key (the session's made-up sign-in), token (the owner's), go. What it writes in /iso-out, which the
session never sees either: ready, open, and reached (one line for each host asked for: how often, how much, passed or refused).
"""
import hmac
import http.client
import ipaddress
import json
import os
import re
import signal
import socket
import ssl
import sys
import threading
import time

IN, OUT = "/iso-in", "/iso-out"
SERVICE = "api.anthropic.com"
SERVICE_PORT = 443
OAUTH_BETA = "oauth-2025-04-20"
HEAD_MAX = 64 * 1024
BODY_MAX = 64 * 1024 * 1024
CONNECTIONS_MAX = 256
# How long the session's own line to the door may be gone before the door takes it that the session is.
GONE_AFTER = 20
CONNECT_WAIT, ANSWER_WAIT = 20, 1800
HELLO_WAIT, HELLO_MAX = 20, 64 * 1024

NAME = re.compile(r"^(?=.{1,253}$)([a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9_])?\.)*[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")
IPV4 = re.compile(r"^(\d{1,3}\.){3}\d{1,3}$")
TOKEN_CHARS = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]+$")

# Of a request to Claude's service, and of its answer: what is passed on. Anything else is dropped.
ASK_HEADERS = re.compile(r"^(accept|accept-encoding|content-type|user-agent|x-app|x-client-request-id|anthropic-version|"
                         r"anthropic-beta|anthropic-dangerous-direct-browser-access|x-stainless-[a-z-]+|x-claude-code-[a-z-]+)$")
ANSWER_HEADERS = re.compile(r"^(content-type|content-encoding|request-id|retry-after|retry-after-ms|x-should-retry|"
                            r"anthropic-(?!organization)[a-z0-9-]+)$")
# The tools that are run by Claude Code itself, or that only search the list of tools. Any other type is the service's own.
OWN_TOOLS = re.compile(r"^(custom|(bash|text_editor|computer|memory|advisor)_\d{8}|tool_search_tool_(regex|bm25)(_\d{8})?)$")
WEB_BETAS = re.compile(r"^(web-|code-execution|mcp-|files-api|skills-)")
HOP = {"connection", "keep-alive", "te", "trailer", "transfer-encoding", "upgrade", "host", "expect"}


class No(Exception):
    """A refusal: the words go to the session, with a status."""

    def __init__(self, status, words):
        super().__init__(words)
        self.status, self.words = status, words


# ── What a request would have Claude's service do ──────────────────────────────────────────────

def web_asked(body):
    """Why this request would have Claude's service itself reach the web (or a machine of its own); None when it wouldn't.
    Tools are let through by a list of those known not to, so a new kind of the service's own is refused."""
    if not isinstance(body, dict):
        return "a body that isn't an object"
    for k in body:
        if k.lower() in ("mcp_servers", "container") and body[k]:
            return "%s in the request" % k.lower()
        if k.lower() in ("tools", "messages", "system", "mcp_servers", "container") and k != k.lower():
            return "a key it doesn't know"

    todo = [body]
    while todo:
        o = todo.pop()
        if isinstance(o, list):
            todo += o
            continue
        if not isinstance(o, dict):
            continue
        kind = o.get("type")
        if kind == "url" and "url" in o:
            return "a picture or document by web address"
        if isinstance(kind, str) and (kind == "mcp_toolset" or (re.search(r"_\d{8}$", kind) and not OWN_TOOLS.match(kind))):
            return "the tool %s" % kind[:60]
        for k, v in o.items():
            if k == "tools" and isinstance(v, list):
                for t in v:
                    given = t.get("type") if isinstance(t, dict) else None
                    if given is not None and not (isinstance(given, str) and OWN_TOOLS.match(given)):
                        return "the tool %s" % str(given)[:60]
            # What a tool was called with is only words to the service; what to drop from a long talk isn't a tool.
            if not (k in ("input", "input_schema", "context_management") and isinstance(v, dict)):
                todo.append(v)
    return None


# ── One connection from the session ────────────────────────────────────────────────────────────

class Line:
    """A socket with what was read ahead of it."""

    def __init__(self, sock):
        self.sock, self.buf = sock, b""

    def more(self):
        data = self.sock.recv(65536)
        self.buf += data
        return bool(data)

    def head(self):
        """The bytes up to the empty line; None when the other end closed before a request."""
        while b"\r\n\r\n" not in self.buf:
            if len(self.buf) > HEAD_MAX:
                raise No(431, "the request's head is too long")
            if not self.more():
                return None
        head, self.buf = self.buf.split(b"\r\n\r\n", 1)
        if len(head) > HEAD_MAX:
            raise No(431, "the request's head is too long")
        return head

    def body(self, n):
        while len(self.buf) < n:
            if not self.more():
                raise OSError("the request stopped half way")
        data, self.buf = self.buf[:n], self.buf[n:]
        return data


def parse_head(raw):
    """(method, target, [(name in small letters, value)])."""
    lines = raw.decode("latin-1").split("\r\n")
    first = lines[0].split(" ")
    if len(first) != 3 or not first[2].startswith("HTTP/1.") or not TOKEN_CHARS.match(first[0]):
        raise No(400, "not a request it can read")
    headers = []
    for line in lines[1:]:
        name, colon, value = line.partition(":")
        value = value.strip(" \t")
        if not colon or not TOKEN_CHARS.match(name) or re.search(r"[\x00-\x08\x0a-\x1f\x7f]", value):
            raise No(400, "not a request it can read")
        headers.append((name.lower(), value))
    return first[0], first[1], headers


def body_length(headers):
    lengths = {v for k, v in headers if k == "content-length"}
    if any(k == "transfer-encoding" for k, _ in headers):
        raise No(411, "a request must say its length")
    if len(lengths) > 1 or any(not re.match(r"^\d{1,12}$", v) for v in lengths):
        raise No(400, "not a request it can read")
    n = int(lengths.pop()) if lengths else 0
    return n


def split_target(text, port):
    """(host in small letters, port) of `host[:port]`."""
    m = re.match(r"^([^:/@\[\]]+)(?::(\d{1,5}))?$", text)
    if not m:
        raise No(400, "not an address it can read")
    host = m.group(1).lower()
    host = host[:-1] if host.endswith(".") else host
    number = int(m.group(2) or port)
    if not 0 < number < 65536:
        raise No(400, "not an address it can read")
    if IPV4.match(host):
        return host, number
    # A last label of digits only is another way to write an address: never passed on to a resolver.
    if not NAME.match(host) or re.match(r"^(0x[0-9a-f]*|\d+)$", host.rsplit(".", 1)[-1]):
        raise No(400, "not an address it can read")
    return host, number


def is_public(address):
    a = ipaddress.ip_address(address)
    return a.version == 4 and a.is_global and not a.is_multicast and not a.is_reserved


def open_public(host, port):
    """A connection to [host], at an address looked at first; the one looked at is the one used."""
    try:
        found = [host] if IPV4.match(host) else [
            a[4][0] for a in socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)]
        bad = [a for a in found if not is_public(a)]
    except (OSError, ValueError, UnicodeError):
        raise No(502, "%s couldn't be looked up" % host)
    if bad or not found:
        raise No(403, "%s isn't at a public address" % host)
    last = None
    for a in list(dict.fromkeys(found))[:4]:
        try:
            s = socket.create_connection((a, port), timeout=CONNECT_WAIT)
            s.settimeout(None)
            keep_alive(s)
            return s
        except OSError as e:
            last = e
    raise No(502, "%s didn't answer (%s)" % (host, last))


def hello_name(data):
    """The one name in the TLS opening [data] begins with; None while more of it is needed. The name is sent in the clear,
    and a server answers for the name it reads there: so this, not the CONNECT line, says which site is being talked to."""
    said, at = b"", 0
    while len(said) < 4 or len(said) < 4 + int.from_bytes(said[1:4], "big"):
        if len(data) < at + 5:
            return None if data[:3] in (b"", b"\x16", b"\x16\x03") or data[:2] == b"\x16\x03" else not_tls()
        size = int.from_bytes(data[at + 3:at + 5], "big")
        if data[at:at + 2] != b"\x16\x03" or not 0 < size <= 16640 or len(said) > HELLO_MAX:
            not_tls()
        if len(data) < at + 5 + size:
            return None
        said += data[at + 5:at + 5 + size]
        at += 5 + size
        if said[0] != 1:
            not_tls()
    body = said[4:4 + int.from_bytes(said[1:4], "big")]

    def take(b, at, width):
        """(the bytes a length of [width] at [at] says, where they end)."""
        n = int.from_bytes(b[at:at + width], "big")
        end = at + width + n
        if len(b) < end or len(b) < at + width:
            not_tls()
        return b[at + width:end], end

    at = 34  # version and random
    for width in (1, 2, 1):  # session id, ciphers, compression
        _, at = take(body, at, width)
    more, _ = take(body, at, 2)
    names, at, seen = [], 0, set()
    while at < len(more):
        kind = int.from_bytes(more[at:at + 2], "big")
        data, at = take(more, at + 2, 2)
        if kind in seen:
            not_tls()
        seen.add(kind)
        if kind in (0xFE0D, 0xFFCE):
            raise No(403, "the TLS opening hides a name (ECH), so it can't be told which website it is for")
        if kind == 0:
            entries, _ = take(data, 0, 2)
            i = 0
            while i < len(entries):
                name, end = take(entries, i + 1, 2)
                if entries[i] != 0:
                    not_tls()
                names.append(name)
                i = end
    if len(names) != 1:
        raise No(403, "the TLS opening names no website")
    try:
        return names[0].decode("ascii").lower().rstrip(".")
    except UnicodeDecodeError:
        not_tls()


def not_tls():
    raise No(403, "only TLS with a website's name passes to approved websites")


def keep_alive(s):
    s.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    for name, value in (("TCP_KEEPIDLE", 10), ("TCP_KEEPINTVL", 5), ("TCP_KEEPCNT", 3)):
        if hasattr(socket, name):
            s.setsockopt(socket.IPPROTO_TCP, getattr(socket, name), value)


class Ledger:
    """What was asked for, by host: names and numbers only, never what was said."""
    HOSTS_MAX = 500

    def __init__(self):
        self.lock = threading.RLock()  # a stop may come in the middle of writing it
        self.hosts, self.is_new = {}, False

    def add(self, host, **more):
        """[more]: passed, refused, failed (each a number of times), sent, received (bytes, from the session's side)."""
        with self.lock:
            if host not in self.hosts and len(self.hosts) >= self.HOSTS_MAX:
                host = "(others)"
            row = self.hosts.setdefault(host, {"passed": 0, "refused": 0, "failed": 0, "sent": 0, "received": 0})
            for k, n in more.items():
                row[k] += n
            self.is_new = True

    def save(self):
        with self.lock:
            if self.is_new:
                self.is_new = False
                write("reached", "".join(json.dumps({"host": h, **row}) + "\n" for h, row in self.hosts.items()))


# Claude's service in the ledger: not a host's name, so it is never taken for a place the session asked for.
CLAUDE = "(claude)"


def pour(a, b, count):
    """Everything [a] sends goes to [b], until it stops; then [b] is told so. [count] hears of each piece's size."""
    try:
        while True:
            data = a.recv(65536)
            if not data:
                break
            b.sendall(data)
            count(len(data))
    except OSError:
        for s in (a, b):  # cut off: the other direction ends too
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        return
    try:
        b.shutdown(socket.SHUT_WR)
    except OSError:
        pass


class Door:
    """[reach] is "internet", "sites" (only [sites]: names, or `*.name` for all below one) or "none". [token] is the owner's sign-in, [key] the session's made-up one."""

    def __init__(self, reach, key, token, sites=()):
        self.reach, self.key, self.token = reach, key, token
        self.sites = set(sites)
        self.ledger = Ledger()
        self.context = ssl.create_default_context()
        self.room = threading.Semaphore(CONNECTIONS_MAX)
        self.lock = threading.Lock()
        self.held, self.held_ever, self.left_at = 0, False, 0.0

    # What it answers itself

    def say(self, line, status, words, kind="text/plain; charset=utf-8", close=True):
        data = words.encode()
        reason = http.client.responses.get(status, "Refused")
        line.sock.sendall(("HTTP/1.1 %d %s\r\ncontent-type: %s\r\ncontent-length: %d\r\n%s\r\n" % (
            status, reason, kind, len(data), "connection: close\r\n" if close else "")).encode() + data)

    def refuse_service(self, line, status, words):
        self.ledger.add(CLAUDE, refused=1)
        kind = "authentication_error" if status == 401 else "permission_error" if status == 403 else "invalid_request_error"
        self.say(line, status, json.dumps({"type": "error", "error": {
            "type": kind, "message": "Agent Airlock's door: %s" % words}}), "application/json")

    def serve(self, sock):
        line = Line(sock)
        try:
            keep_alive(sock)
            while self.one(line):
                pass
        except No as e:
            try:
                self.say(line, e.status, "Agent Airlock's door: %s.\n" % e.words)
            except OSError:
                pass
        except (OSError, http.client.HTTPException):
            pass
        finally:
            sock.close()

    def one(self, line):
        """Answers one request; whether another may follow on this line."""
        raw = line.head()
        if raw is None:
            return False
        method, target, headers = parse_head(raw)
        if method == "CONNECT":
            return self.connect(line, target)
        if target.lower().startswith("http://"):
            return self.plain(line, method, target, headers)
        path, _, query = target.partition("?")
        if method == "GET" and path == "/airlock":
            self.say(line, 200, "airlock %s\n" % self.reach, close=False)
            return True
        if method == "GET" and path == "/airlock/hold":
            return self.hold(line)
        return self.service(line, method, path, query, headers)

    def hold(self, line):
        """The session's supervisor keeps this open as long as it lives."""
        line.sock.sendall(b"HTTP/1.1 200 OK\r\ncontent-type: text/plain\r\nconnection: close\r\n\r\n")
        with self.lock:
            self.held, self.held_ever = self.held + 1, True
        try:
            while line.sock.recv(1024):
                pass
        except OSError:
            pass
        finally:
            with self.lock:
                self.held, self.left_at = self.held - 1, time.monotonic()
        return False

    def is_left(self):
        with self.lock:
            return self.held_ever and self.held == 0 and time.monotonic() - self.left_at > GONE_AFTER

    # The web

    def is_approved(self, host):
        parts = host.split(".")
        return host in self.sites or any("*." + ".".join(parts[i:]) in self.sites for i in range(1, len(parts)))

    def reach_out(self, host, port, is_plain=False):
        """A connection to [host], where the session's reach holds it; noted either way."""
        try:
            self.allow(host, port, is_plain)
            return open_public(host, port)
        except No as e:
            self.ledger.add(host, **{"refused" if e.status == 403 else "failed": 1})
            raise

    def allow(self, host, port, is_plain):
        """Refuses what the session's reach doesn't hold. Approved websites are for TLS alone, on port 443."""
        if self.reach == "internet":
            return
        if self.reach != "sites":
            raise No(403, "this session has no internet, so not %s" % host)
        if IPV4.match(host) or not self.is_approved(host):
            raise No(403, "%s isn't one of this session's websites" % host)
        if is_plain or port != 443:
            raise No(403, "only https, on port 443, passes to %s" % host)

    def connect(self, line, target):
        host, port = split_target(target, 443)
        there = self.reach_out(host, port)
        sent = lambda n: self.ledger.add(host, sent=n)
        received = lambda n: self.ledger.add(host, received=n)
        try:
            line.sock.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            if self.reach == "sites":
                self.check_opening(line, host)  # before a byte of it goes on
            self.ledger.add(host, passed=1)
            if line.buf:
                there.sendall(line.buf)
                sent(len(line.buf))
            back = threading.Thread(target=pour, args=(there, line.sock, received), daemon=True)
            back.start()
            pour(line.sock, there, sent)
            back.join(600)  # the session said its last: the rest of the answer, and no waiting for ever
        except No:
            self.ledger.add(host, refused=1)
            # The tunnel is open: nothing can be said in it any more, only closed.
        finally:
            there.close()
        return False

    def check_opening(self, line, host):
        line.sock.settimeout(HELLO_WAIT)
        name = hello_name(line.buf)
        while name is None:
            if len(line.buf) > HELLO_MAX or not line.more():
                not_tls()
            name = hello_name(line.buf)
        if name != host:
            raise No(403, "the TLS opening is for another website than the one asked for")
        line.sock.settimeout(None)

    def plain(self, line, method, target, headers):
        """A plain http request, sent on with only the name it was asked for; one on each line."""
        place, slash, path = target[len("http://"):].partition("/")
        if "?" in place:
            raise No(400, "not an address it can read")
        host, port = split_target(place, 80)
        n = body_length(headers)
        there = self.reach_out(host, port, is_plain=True)
        self.ledger.add(host, passed=1)
        try:
            head = ["%s /%s HTTP/1.1" % (method, path), "Host: %s%s" % (host, "" if port == 80 else ":%d" % port)]
            head += ["%s: %s" % (k, v) for k, v in headers if k not in HOP and not k.startswith("proxy-")]
            first = "\r\n".join(head + ["Connection: close", "", ""]).encode("latin-1")
            there.sendall(first)
            self.ledger.add(host, sent=len(first))
            if any(k == "expect" for k, _ in headers):
                line.sock.sendall(b"HTTP/1.1 100 Continue\r\n\r\n")
            while n:
                if not line.buf and not line.more():
                    raise OSError("the request stopped half way")
                data = line.body(min(n, len(line.buf)))
                there.sendall(data)
                self.ledger.add(host, sent=len(data))
                n -= len(data)
            while True:
                data = there.recv(65536)
                if not data:
                    break
                line.sock.sendall(data)
                self.ledger.add(host, received=len(data))
        finally:
            there.close()
        return False

    # Claude's service

    def service(self, line, method, path, query, headers):
        given = dict(headers)
        sent_key = given.get("authorization", "")
        sent_key = sent_key[7:] if sent_key[:7].lower() == "bearer " else given.get("x-api-key", "")
        if not self.token or not hmac.compare_digest(sent_key.encode(), self.key.encode()):
            self.refuse_service(line, 401, "not this session's sign-in")
            return False
        if method != "POST" or path not in ("/v1/messages", "/v1/messages/count_tokens") or query not in ("", "beta=true"):
            self.refuse_service(line, 403, "only messages to Claude pass here")
            return False
        n = body_length(headers)
        if n > BODY_MAX or given.get("content-encoding", "identity") != "identity":
            self.refuse_service(line, 413, "too long, or packed")
            return False
        if "expect" in given:
            line.sock.sendall(b"HTTP/1.1 100 Continue\r\n\r\n")
        body = line.body(n)
        if self.reach != "internet":
            try:
                asked = json.loads(body)
                why = web_asked(asked)
                # Sent as it was read here: no two readings of one text (a key given twice, say).
                body = json.dumps(asked, separators=(",", ":")).encode()
            except (ValueError, RecursionError):
                why = "a body that can't be read"
            if why:
                self.refuse_service(line, 403, "this session's reach doesn't let Claude's service go to the web for it (%s)" % why)
                return False
        out = {k: v for k, v in headers if ASK_HEADERS.match(k)}
        betas = [b.strip() for b in ",".join(v for k, v in headers if k == "anthropic-beta").split(",") if b.strip()]
        if self.reach != "internet":
            betas = [b for b in betas if not WEB_BETAS.match(b)]
        if OAUTH_BETA not in betas:
            betas.append(OAUTH_BETA)
        out.update({"anthropic-beta": ",".join(betas), "authorization": "Bearer " + self.token})
        return self.pass_on(line, path + ("?" + query if query else ""), out, body)

    def pass_on(self, line, target, headers, body):
        c = http.client.HTTPSConnection(SERVICE, SERVICE_PORT, timeout=ANSWER_WAIT)
        try:
            try:
                s = open_public(SERVICE, SERVICE_PORT)
                s.settimeout(ANSWER_WAIT)
                c.sock = self.context.wrap_socket(s, server_hostname=SERVICE)
                c.request("POST", target, body, headers)
                r = c.getresponse()
                self.ledger.add(CLAUDE, passed=1, sent=len(body))
            except (No, OSError, http.client.HTTPException) as e:
                self.ledger.add(CLAUDE, failed=1)
                self.say(line, 502, json.dumps({"type": "error", "error": {
                    "type": "api_error", "message": "Agent Airlock's door couldn't reach Claude: %s" % type(e).__name__}}), "application/json")
                return False
            head = ["HTTP/1.1 %d %s" % (r.status, http.client.responses.get(r.status, "Answer"))]
            head += ["%s: %s" % (k, v) for k, v in r.getheaders() if ANSWER_HEADERS.match(k.lower())]
            line.sock.sendall("\r\n".join(head + ["transfer-encoding: chunked", "", ""]).encode("latin-1"))
            while True:
                data = r.read1(65536)
                if not data:
                    break
                line.sock.sendall(b"%x\r\n%s\r\n" % (len(data), data))
                self.ledger.add(CLAUDE, received=len(data))
            line.sock.sendall(b"0\r\n\r\n")  # not sent when the answer broke off, so the session sees that it did
            return True
        finally:
            c.close()

    def run(self, server):
        while True:
            sock, _ = server.accept()
            if not self.room.acquire(blocking=False):
                sock.close()
                continue
            threading.Thread(target=self.serve_one, args=(sock,), daemon=True).start()

    def serve_one(self, sock):
        try:
            self.serve(sock)
        finally:
            self.room.release()


def read(name):
    with open(os.path.join(IN, name), encoding="ascii") as f:
        return f.read().strip()


def write(name, text):
    tmp = os.path.join(OUT, name + ".tmp")
    with open(tmp, "w") as f:
        f.write(text)
    os.rename(tmp, os.path.join(OUT, name))


def main(address, port):
    while not os.path.exists(os.path.join(IN, "go")):  # the command checks this container first
        time.sleep(0.05)
    told = json.loads(read("door.json"))
    door = Door(told["reach"], read("key"), read("token") if told["service"] else "",
                told.get("sites", ()))
    server = socket.create_server((address, port), backlog=128)

    def stop(*_):
        door.ledger.save()
        os._exit(0)

    signal.signal(signal.SIGTERM, stop)
    threading.Thread(target=door.run, args=(server,), daemon=True).start()
    write("open", "ok\n")
    while not door.is_left():
        door.ledger.save()
        time.sleep(1)
    stop()


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]))
