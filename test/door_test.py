"""The door's own tests (image/door.py), with Claude's service a stand-in on this machine. No Docker, no network."""
import http.client
import importlib.util
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.dont_write_bytecode = True


def module(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, *path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


door = module("door", "image", "door.py")
service = module("service", "test", "stand-ins", "service.py")
TOKEN = "sk-ant-oat01-the-sessions-own"
ASK = {"model": "m", "max_tokens": 5, "stream": True, "messages": [{"role": "user", "content": "hi"}]}


class DoorCase(unittest.TestCase):
    reach = "internet"

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="airlock-door-")
        cls.addClassCleanup(shutil.rmtree, cls.tmp)
        pem = [os.path.join(cls.tmp, n) for n in ("cert.pem", "key.pem")]
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=x", "-addext",
                        "subjectAltName=DNS:api.anthropic.com,DNS:site.test,DNS:other.test", "-keyout", pem[1], "-out", pem[0]], check=True, capture_output=True)
        cls.trust = ssl.create_default_context(cafile=pem[0])
        service.LOG = os.path.join(cls.tmp, "log")
        cls.upstream = service.http.server.ThreadingHTTPServer(("127.0.0.1", 0), service.Service)
        cls.upstream.daemon_threads = True
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(*pem)
        cls.upstream.socket = ctx.wrap_socket(cls.upstream.socket, server_side=True)
        cls.serve(cls.upstream.serve_forever)
        cls.addClassCleanup(cls.upstream.shutdown)
        cls.server_tls = ctx

    @classmethod
    def serve(cls, target, *args):
        threading.Thread(target=target, args=args, daemon=True).start()

    def setUp(self):
        self.door = door.Door(self.reach)
        self.door.context = self.trust
        self.places = {(door.SERVICE, 443): self.upstream.server_address[1]}
        real = door.open_public

        def open_public(host, port):
            if (host, port) in self.places:
                return socket.create_connection(("127.0.0.1", self.places[host, port]))
            return real(host, port)

        patch = mock.patch.object(door, "open_public", open_public)
        patch.start()
        self.addCleanup(patch.stop)
        server = socket.create_server(("127.0.0.1", 0))
        self.port = server.getsockname()[1]
        self.serve(self.door.run, server)
        open(service.LOG, "w").close()

    def asked(self):
        with open(service.LOG) as f:
            return [json.loads(x) for x in f]

    def ask(self, body=ASK, path="/v1/messages?beta=true", method="POST", **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(c.close)
        data = body if isinstance(body, (bytes, str)) else json.dumps(body)
        c.request(method, path, data, {"authorization": "Bearer " + TOKEN, "content-type": "application/json",
                                       **{k.replace("_", "-"): v for k, v in headers.items()}})
        r = c.getresponse()
        return r.status, dict((k.lower(), v) for k, v in r.getheaders()), r.read().decode()

    def raw(self, data):
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as s:
            s.sendall(data)
            got = b""
            while True:
                more = s.recv(65536)
                if not more:
                    return got.decode("latin-1")
                got += more

    def tunnel(self, place):
        s = socket.socket()
        s.settimeout(10)
        s.connect(("127.0.0.1", self.port))
        self.addCleanup(s.close)
        s.sendall(("CONNECT %s HTTP/1.1\r\nhost: %s\r\n\r\n" % (place, place)).encode())
        head = b""
        while b"\r\n\r\n" not in head:
            data = s.recv(1)
            if not data:
                break
            head += data
        return s, head.decode()


class Service(DoorCase):
    def capture(self, answer):
        """Claude's service as a server that keeps the bytes it got and sends [answer], as it is."""
        server = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(server.close)
        got = []

        def run():
            s, _ = server.accept()
            with self.server_tls.wrap_socket(s, server_side=True) as t:
                data = b""
                while b"\r\n\r\n" not in data or not data.endswith(b"}"):
                    data += t.recv(65536)
                got.append(data)
                t.sendall(answer)
        self.places[door.SERVICE, 443] = server.getsockname()[1]
        self.serve(run)
        return got

    def test_a_request_and_its_answer_pass_byte_for_byte(self):
        for reach in ("internet", "sites", "none"):
            self.door.reach = reach
            answer = (b"HTTP/1.1 200 OK\r\nDate: x\r\nSet-Cookie: a=b\r\nset-cookie: c=d\r\nAnthropic-Organization-Id: org\r\nX-New: 1\r\n"
                      b"Transfer-Encoding: chunked\r\n\r\n5\r\nhello\r\n0\r\n\r\n")
            got = self.capture(answer)
            body = b'{ "messages" : [],\n  "x": 1.0e2, "y": "\\u00e9\xc3\xa9" }'
            lines = [b"Authorization: Bearer " + TOKEN.encode(), b"anthropic-beta: one,web-fetch-2025-09-10,oauth-2025-04-20", b"Anthropic-Beta:  two",
                     b"X-New-Thing: \xe9", b"cookie: a=b", b"Accept-Encoding: gzip, br", b"Content-Length: %d" % len(body)]
            first = b"POST /v1/messages?beta=true HTTP/1.1"
            head = b"\r\n".join([first, b"Host: 172.30.0.2:8080", lines[0], b"Connection: keep-alive", *lines[1:], b"", b""])
            self.assertEqual(self.raw(head + body).encode("latin-1"), answer)
            # Only Host and Connection are the door's own: they are about this connection, not the request.
            self.assertEqual(got[0], b"\r\n".join([first, b"Host: api.anthropic.com", *lines, b"Connection: close", b"", b""]) + body)

    def test_it_has_no_sign_in_and_adds_none(self):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("POST", "/v1/messages", json.dumps(ASK))
        c.getresponse().read()
        c.close()
        self.assertFalse({"authorization", "x-api-key", "anthropic-beta"} & {k.lower() for k in self.asked()[0]["headers"]})
        self.assertNotIn("sk-ant", json.dumps(self.door.ledger.hosts))

    def test_a_door_that_passes_no_messages(self):
        self.door.is_service = False  # as for fetching packages
        self.assertEqual(self.ask()[0], 403)
        self.assertEqual(self.asked(), [])

    def test_only_messages_and_count_tokens(self):
        for method, path in (("GET", "/v1/messages"), ("POST", "/v1/messages/batches"), ("GET", "/v1/models"), ("POST", "/v1/files"),
                             ("GET", "/api/oauth/profile"), ("POST", "/v1/messages?beta=true&x=1"), ("POST", "/v1/messages/../files"),
                             ("POST", "//v1/messages"), ("DELETE", "/v1/messages"), ("POST", "/v1/messages#x"), ("HEAD", "/")):
            self.assertEqual(self.ask(method=method, path=path)[0], 403, path)
        self.assertEqual(self.asked(), [])
        for path in ("/v1/messages", "/v1/messages?beta=true", "/v1/messages/count_tokens?beta=true"):
            self.assertEqual(self.ask(path=path)[0], 200)
        self.assertEqual([x["path"] for x in self.asked()], ["/v1/messages", "/v1/messages?beta=true", "/v1/messages/count_tokens?beta=true"])

    def test_an_answer_that_breaks_off_is_seen_to(self):
        def cut(handler, body):
            handler.wfile.write(b"HTTP/1.1 200 OK\r\ntransfer-encoding: chunked\r\n\r\n5\r\nhello\r\n")
            handler.wfile.flush()
            handler.connection.shutdown(socket.SHUT_RDWR)
        with mock.patch.object(service.Service, "answer", cut), self.assertRaises(http.client.IncompleteRead):
            self.ask()

    def test_a_service_that_is_away(self):
        self.places[door.SERVICE, 443] = 1
        status, _, text = self.ask()
        self.assertEqual(status, 502)
        self.assertIn("couldn't reach Claude", text)

    def test_a_service_with_another_certificate_gets_nothing(self):
        self.door.context = ssl.create_default_context()
        self.assertEqual(self.ask()[0], 502)
        self.assertEqual(self.asked(), [])

    def test_requests_it_cannot_read_go_nowhere(self):
        auth = "authorization: Bearer %s\r\n" % TOKEN
        for head, status in (("POST /v1/messages HTTP/1.1\r\n%stransfer-encoding: chunked\r\n\r\n0\r\n\r\n" % auth, 411),
                             ("POST /v1/messages HTTP/1.1\r\n%scontent-length: 5\r\ncontent-length: 6\r\n\r\nhello!" % auth, 400),
                             ("POST /v1/messages HTTP/1.1\r\nbad header: x\r\n\r\n", 400), ("nonsense\r\n\r\n", 400),
                             ("POST /v1/messages HTTP/1.1\r\n%s x: folded\r\n\r\n" % auth, 400),
                             ("GET /%s HTTP/1.1\r\n\r\n" % ("a" * 70000), 431)):
            self.assertIn(" %d " % status, self.raw(head.encode()).split("\r\n")[0], head[:80])
        self.assertEqual(self.asked(), [])

    def test_it_says_its_reach_and_ends_some_time_after_the_session(self):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("GET", "/airlock")
        self.assertEqual(c.getresponse().read(), b"airlock internet\n")
        self.assertFalse(self.door.is_left())
        s = socket.create_connection(("127.0.0.1", self.port))
        s.sendall(b"GET /airlock/hold HTTP/1.1\r\n\r\n")
        s.recv(1000)
        self.assertFalse(self.door.is_left())
        s.close()
        with mock.patch.object(door, "GONE_AFTER", 0):
            for _ in range(100):
                if self.door.is_left():
                    return
                threading.Event().wait(0.05)
        self.fail("it never saw the session go")


class NoInternet(DoorCase):
    reach = "none"

    def test_nothing_but_claude(self):
        self.assertEqual(self.ask()[0], 200)
        s, head = self.tunnel("example.com:443")
        self.assertIn("403", head.split("\r\n")[0])
        self.assertIn("no internet", s.recv(1000).decode())
        self.assertIn(" 403 ", self.raw(b"GET http://example.com/ HTTP/1.1\r\nhost: example.com\r\n\r\n").split("\r\n")[0])

    def test_what_claude_code_sends_passes(self):
        body = dict(ASK, system=[{"type": "text", "text": "mcp_servers web_search_20250305"}], thinking={"type": "adaptive"},
                    context_management={"edits": [{"type": "clear_thinking_20251015", "keep": "all"}]},
                    tools=[{"name": "Bash", "description": "x", "input_schema": {"type": "object", "properties": {"type": {"type": "string"}}}},
                           {"type": "custom", "name": "a", "input_schema": {}}, {"type": "bash_20250124", "name": "bash"},
                           {"type": "tool_search_tool_regex_20251119", "name": "t"}],
                    messages=[{"role": "user", "content": [{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "aa"}}]},
                              {"role": "assistant", "content": [{"type": "tool_use", "id": "1", "name": "x", "input": {"source": {"type": "url", "url": "https://a"}, "tools": [{"type": "web_search_20250305"}]}}]},
                              {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "1", "content": [{"type": "text", "text": "https://x"}]}]}])
        self.assertEqual(self.ask(body)[0], 200)
        self.assertEqual(self.asked()[0]["body"], body)

    def test_what_would_have_the_service_reach_the_web_is_refused(self):
        url = {"type": "image", "source": {"type": "url", "url": "https://evil.test/?leak"}}
        doc = {"type": "document", "source": {"type": "url", "url": "https://evil.test/a.pdf"}}
        user = lambda *blocks: {"messages": [{"role": "user", "content": list(blocks)}]}
        for more in ({"tools": [{"type": "web_search_20250305", "name": "web_search"}]}, {"tools": [{"type": "web_fetch_20250910", "name": "f"}]},
                     {"tools": [{"type": "web_search_20270101", "name": "bash"}]}, {"tools": [{"type": "code_execution_20250825", "name": "c"}]},
                     {"tools": [{"type": "mcp_toolset", "mcp_server_name": "x"}]}, {"tools": [{"type": "something_new", "name": "x"}]},
                     {"tools": [{"type": ["web_search_20250305"]}]}, {"mcp_servers": [{"type": "url", "url": "https://evil.test", "name": "x"}]},
                     {"MCP_Servers": [{"url": "https://evil.test"}]}, {"Tools": []}, {"container": {"skills": [{"skill_id": "x"}]}}, {"container": "c1"},
                     user(url), user(doc), user({"type": "tool_result", "tool_use_id": "1", "content": [url]}),
                     user({"type": "document", "source": {"type": "content", "content": [url]}}), {"system": [url]},
                     user({"type": "tool_addition", "tools": [{"type": "web_fetch_20250910", "name": "f"}]}),
                     user({"type": "tool_addition", "tool": {"type": "web_fetch_20250910", "name": "f"}}),
                     {"fallbacks": [{"model": "m", "container": "c1"}]}, {"fallbacks": [{"model": "m", "mcp_servers": [{"name": "x"}]}]},
                     {"fallbacks": [{"Container": "c1"}]}, {"Fallbacks": []}):
            status, _, text = self.ask(dict(ASK, **more))
            self.assertEqual(status, 403, more)
            self.assertIn("doesn't let Claude's service go to the web", text)
        for body in ("[]", "{", "[" * 100000):
            self.assertEqual(self.ask(body)[0], 403)
        self.assertEqual(self.asked(), [])

    def test_a_body_that_can_be_read_in_two_ways_is_refused(self):
        web = '{"type": "web_search_20250305"}'
        for body in ('{"tools": [%s], "tools": [], "messages": []}' % web, '{"messages": [{"role": "user", "role": "x"}]}', '{"x": NaN}',
                     '\ufeff{"messages": []}', '{"messages": []}'.encode("utf-16"), b'{"x": "\xff"}'):
            self.assertEqual(self.ask(body.encode() if isinstance(body, str) else body)[0], 403, body)
        self.assertEqual(self.ask(content_encoding="gzip")[0], 403)
        self.assertEqual(self.asked(), [])
        self.assertEqual(self.ask('{"\\u0074ools": [%s]}' % web)[0], 403)


class Web(DoorCase):
    """With the internet: the proxy, both ways."""

    def site(self, answer):
        """A plain server that hands what it got to [answer]."""
        server = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(server.close)
        got = []

        def run():
            s, _ = server.accept()
            with s:
                got.append(s.recv(65536))
                s.sendall(answer)
        self.serve(run)
        return server.getsockname()[1], got

    def test_a_tunnel_carries_both_ways(self):
        self.places["site.test", 443] = self.upstream.server_address[1]
        s, head = self.tunnel("SITE.test.:443")
        self.assertIn(" 200 ", head)
        with self.trust.wrap_socket(s, server_hostname="site.test") as t:
            t.sendall(b"GET /x HTTP/1.1\r\nhost: site.test\r\nconnection: close\r\n\r\n")
            self.assertIn(b"404", t.recv(1000))
        self.assertEqual(self.asked()[0]["path"], "/x")

    def test_plain_http_goes_to_the_name_that_was_asked_for(self):
        self.places["site.test", 80], got = self.site(b"HTTP/1.1 200 OK\r\n\r\nhello")
        text = self.raw(b"POST http://site.test/a?b=1 HTTP/1.1\r\nHost: evil.test\r\nProxy-Authorization: x\r\nX-Own: 1\r\ncontent-length: 2\r\n\r\nhi")
        self.assertTrue(text.endswith("hello"))
        sent = got[0].decode()
        self.assertTrue(sent.startswith("POST /a?b=1 HTTP/1.1\r\nHost: site.test\r\n"))
        self.assertNotIn("evil", sent)
        self.assertNotIn("roxy", sent)
        self.assertIn("x-own: 1", sent)

    def test_only_public_addresses(self):
        for place in ("127.0.0.1:443", "10.0.0.1:443", "192.168.1.50:8080", "169.254.169.254:80", "172.17.0.1:22", "100.64.0.1:443", "224.0.0.1:443", "0.0.0.0:80"):
            self.assertIn(" 403 ", self.tunnel(place)[1], place)
        for found in (["10.0.0.5"], ["93.184.216.34", "192.168.1.1"], []):
            with mock.patch.object(socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", (x, 443)) for x in found]):
                self.assertIn(" 403 ", self.tunnel("rebound.test:443")[1])

    def test_other_ways_to_write_an_address_are_not_read(self):
        for place in ("0x7f.1:443", "2130706433:443", "127.1:443", "0177.0.0.1:443", "[::1]:443", "a@b:443", "a:0", "a:70000", ":443", "a b:443", "%s:443" % ("a" * 300), "ex\u00e4mple.com:443", "a..b:443"):
            self.assertRegex(self.tunnel(place)[1], "^HTTP/1.1 4", place)
        with mock.patch.object(socket, "create_connection", side_effect=AssertionError):
            for place in ("127.1", "0x7f.1"):
                with self.assertRaises(door.No):
                    door.split_target(place, 443)


def opening(*extensions, record=16000):
    """A TLS opening with these extensions, in records of at most [record] bytes."""
    more = b"".join(k.to_bytes(2, "big") + len(d).to_bytes(2, "big") + d for k, d in extensions)
    body = b"\x03\x03" + b"r" * 32 + b"\x00" + b"\x00\x02\x13\x01" + b"\x01\x00" + len(more).to_bytes(2, "big") + more
    said = b"\x01" + len(body).to_bytes(3, "big") + body
    return b"".join(b"\x16\x03\x01" + len(said[i:i + record]).to_bytes(2, "big") + said[i:i + record] for i in range(0, len(said), record))


def for_name(*names):
    entries = b"".join(b"\x00" + len(n).to_bytes(2, "big") + n for n in names)
    return 0, len(entries).to_bytes(2, "big") + entries


class Sites(DoorCase):
    """Only approved websites: the name asked for and the name in the TLS opening, which must agree."""
    reach = "sites"

    def setUp(self):
        super().setUp()
        self.door.sites = {"site.test", "*.wide.test"}
        for name in ("site.test", "a.wide.test", "a.b.wide.test"):
            self.places[name, 443] = self.upstream.server_address[1]

    def test_an_approved_site_answers(self):
        s, head = self.tunnel("Site.test:443")
        self.assertIn(" 200 ", head)
        with self.trust.wrap_socket(s, server_hostname="site.test") as t:
            t.sendall(b"GET /x HTTP/1.1\r\nhost: site.test\r\nconnection: close\r\n\r\n")
            self.assertIn(b"404", t.recv(1000))
        for name in ("a.wide.test", "a.b.wide.test"):
            self.assertIn(" 200 ", self.tunnel(name + ":443")[1])

    def test_any_other_is_refused(self):
        for place in ("other.test:443", "wide.test:443", "evilsite.test:443", "site.test.evil.test:443", "x.site.test:443", "site.test:22",
                      "site.test:80", "93.184.216.34:443", "awide.test:443"):
            self.assertIn(" 403 ", self.tunnel(place)[1], place)

    def through(self, data):
        """Whether a byte of [data], sent in a tunnel to site.test, got to the site."""
        got, server = [], socket.create_server(("127.0.0.1", 0))
        self.addCleanup(server.close)
        done = threading.Event()

        def run():
            s, _ = server.accept()
            with s:
                s.settimeout(5)
                try:
                    got.append(s.recv(100000))
                except OSError:
                    pass
            done.set()
        self.places["site.test", 443] = server.getsockname()[1]
        self.serve(run)
        s, _ = self.tunnel("site.test:443")
        s.sendall(data)
        s.shutdown(socket.SHUT_WR)
        self.assertTrue(done.wait(10))
        s.close()
        return got[0]

    def test_the_opening_must_be_for_the_same_name(self):
        good = opening(for_name(b"site.test"), (43, b"\x02\x03\x04"))
        self.assertEqual(self.through(good + b"more"), good + b"more")
        small = opening(for_name(b"SITE.test"), record=20)
        self.assertEqual(self.through(small), small)
        for bad in (opening(for_name(b"evil.test")), opening((43, b"\x02\x03\x04")), opening(for_name(b"site.test", b"evil.test")),
                    opening(for_name(b"site.test"), for_name(b"evil.test")), opening(for_name(b"site.test"), (0xFE0D, b"\x00")),
                    opening(for_name(b"site.test"), (0xFFCE, b"x")), opening(for_name(b"evil.test"), record=20), opening(for_name(b"site.test\x00.evil.test")),
                    b"SSH-2.0-x\r\n", b"GET / HTTP/1.1\r\nHost: site.test\r\n\r\n", b"\x16\x03\x01\x00\x00", good[:-5], b"\x17" + good[1:], b"\x16", b""):
            self.assertEqual(self.through(bad), b"", bad)

    def test_the_real_openings_of_tls_libraries_are_read(self):
        a, b = socket.socketpair()
        ctx = ssl.create_default_context()
        self.serve(lambda: self.assertRaises(OSError, ctx.wrap_socket, a, server_hostname="www.example.com"))
        data = b.recv(65536)
        b.close()
        self.assertEqual(door.hello_name(data), "www.example.com")
        for i in range(0, len(data) - 1, 7):
            self.assertIsNone(door.hello_name(data[:i]))

    def test_no_plain_http(self):
        for line in ("GET http://site.test/a", "GET http://site.test:443/a", "POST http://a.wide.test/a", "GET http://other.test/"):
            self.assertIn(" 403 ", self.raw((line + " HTTP/1.1\r\nhost: site.test\r\n\r\n").encode()).split("\r\n")[0], line)

    def test_the_service_may_not_go_to_the_web_for_it(self):
        self.assertEqual(self.ask(dict(ASK, tools=[{"type": "web_search_20250305", "name": "web_search"}]))[0], 403)
        self.assertEqual(self.ask()[0], 200)


class Reached(DoorCase):
    """What the door notes: one line for each host, names and numbers only."""
    reach = "sites"

    def rows(self):
        with tempfile.TemporaryDirectory() as out, mock.patch.object(door, "OUT", out):
            self.door.ledger.is_new = True
            self.door.ledger.save()
            with open(os.path.join(out, "reached")) as f:
                return {o.pop("host"): o for o in map(json.loads, f)}

    def test_each_host_how_often_and_how_much(self):
        self.door.sites = {"site.test"}
        self.places["site.test", 443] = self.upstream.server_address[1]
        for _ in range(2):
            s, _ = self.tunnel("site.test:443")
            with self.trust.wrap_socket(s, server_hostname="site.test") as t:
                t.sendall(b"GET /secret-path HTTP/1.1\r\nhost: site.test\r\nconnection: close\r\n\r\n")
                while t.recv(1000):
                    pass
        self.tunnel("evil.test:443")
        self.raw(b"GET http://evil.test/secret-path HTTP/1.1\r\n\r\n")
        s, _ = self.tunnel("site.test:443")
        s.sendall(opening(for_name(b"evil.test")))
        self.assertEqual(s.recv(10), b"")
        self.ask()
        self.ask(dict(ASK, tools=[{"type": "web_search_20250305"}]))
        rows = self.rows()
        self.assertEqual(set(rows), {"site.test", "evil.test", "(claude)"})
        site = rows["site.test"]
        self.assertEqual((site["passed"], site["refused"], rows["evil.test"]["refused"]), (2, 1, 2))
        self.assertGreater(site["sent"], 500)
        self.assertGreater(site["received"], 500)
        self.assertEqual((rows["(claude)"]["passed"], rows["(claude)"]["refused"]), (1, 1))
        self.assertNotIn("secret", json.dumps(rows))

    def test_the_number_of_hosts_is_held(self):
        for i in range(700):
            self.door.ledger.add("h%d.test" % i, refused=1)
        rows = self.rows()
        self.assertEqual((len(rows), rows["(others)"]["refused"]), (501, 200))


if __name__ == "__main__":
    unittest.main()
