#!/usr/bin/env python3
"""A stand-in for Claude's messages service, for trying the real Claude Code with no sign-in and no internet.

  service.py <port> <log> [<cert.pem> <key.pem>]     on 127.0.0.1; TLS with the last two

Each request goes to <log> as one JSON line (path, headers, the body's keys, the tools' names and types, the body).
Words in the newest message of the person make it answer with a tool call, once: SUBAGENT (the Agent tool), RUN <command>
(Bash), FETCH <address> (WebFetch), CALL <tool> <json> (any tool; several lines, one after the other), BIG (it says its context is nearly full, so that the next turn compacts). Anything else is answered "ok <n>"."""
import http.server
import json
import re
import ssl
import sys
import threading

LOG = None
LOCK = threading.Lock()
COUNT = [0]


def words_of(content):
    if isinstance(content, str):
        return content
    return "\n".join(b.get("text", "") for b in content or [] if isinstance(b, dict) and b.get("type") == "text")


class Service(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def note(self, body=None):
        o = {"method": self.command, "path": self.path, "headers": dict(self.headers.items())}
        if isinstance(body, dict):
            o["keys"] = sorted(body)
            o["tools"] = [[t.get("name"), t.get("type")] for t in body.get("tools") or []]
            o["body"] = body
        with LOCK, open(LOG, "a") as f:
            f.write(json.dumps(o) + "\n")

    def plain(self, code, data=b"{}"):
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def do_GET(self):
        self.note()
        self.plain(404)

    do_HEAD = do_GET

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("content-length") or 0))
        try:
            body = json.loads(raw)
        except ValueError:
            body = None
        self.note(body)
        if "count_tokens" in self.path:
            return self.plain(200, b'{"input_tokens": 1000}')
        if not self.path.startswith("/v1/messages") or not isinstance(body, dict):
            return self.plain(404)
        self.answer(body)

    def answer(self, body):
        with LOCK:
            COUNT[0] += 1
            n = COUNT[0]
        messages = body.get("messages") or []
        # What came since it last answered: one turn's words can be spread over several messages.
        at = max([i for i, m in enumerate(messages) if m.get("role") == "assistant"] or [-1])
        fresh = messages[at + 1:]
        said = "\n".join(words_of(m.get("content")) for m in fresh)
        is_result = any(isinstance(b, dict) and b.get("type") == "tool_result"
                        for m in fresh if isinstance(m.get("content"), list) for b in m["content"])
        names = [t.get("name") for t in body.get("tools") or []]
        call = None
        run = re.search(r"RUN (.+)", said)
        if not is_result and "SUBAGENT" in said and "Agent" in names:
            call = ("Agent", {"description": "look", "prompt": "Say hello from the helper.", "subagent_type": "general-purpose"})
        elif not is_result and run and "Bash" in names:
            call = ("Bash", {"command": run.group(1), "description": "run it"})
        page = re.search(r"FETCH (\S+)", said)
        if not is_result and page and names:
            call = ("WebFetch", {"url": page.group(1), "prompt": "What is it?"})
        # `CALL <tool> <json>` on lines of one message: one after the other.
        texts = [words_of(m.get("content")) for m in messages]
        asked = max([i for i, t in enumerate(texts) if re.search(r"(?m)^CALL ", t) and messages[i].get("role") == "user"] or [-1])
        if asked >= 0 and names:
            calls = re.findall(r"(?m)^CALL (\S+) (\{.*\})$", texts[asked])
            done = sum(b.get("type") == "tool_result" for m in messages[asked:] if isinstance(m.get("content"), list) for b in m["content"] if isinstance(b, dict))
            if done < len(calls):
                call = (calls[done][0], json.loads(calls[done][1]))
        used = 990000 if "BIG" in said else 1200
        if not body.get("stream"):
            return self.plain(200, json.dumps({
                "id": "msg_%d" % n, "type": "message", "role": "assistant", "model": body.get("model"),
                "content": [{"type": "text", "text": "ok %d" % n}], "stop_reason": "end_turn", "stop_sequence": None,
                "usage": {"input_tokens": used, "output_tokens": 5}}).encode())
        self.send_response(200)
        self.send_header("content-type", "text/event-stream; charset=utf-8")
        self.send_header("request-id", "req_%d" % n)
        self.send_header("anthropic-organization-id", "the-owners-organization")
        self.send_header("set-cookie", "a=b")
        self.send_header("transfer-encoding", "chunked")
        self.end_headers()

        def ev(kind, **more):
            data = ("event: %s\ndata: %s\n\n" % (kind, json.dumps({"type": kind, **more}))).encode()
            self.wfile.write(b"%x\r\n%s\r\n" % (len(data), data))
            self.wfile.flush()

        ev("message_start", message={"id": "msg_%d" % n, "type": "message", "role": "assistant", "model": body.get("model"),
                                     "content": [], "stop_reason": None, "stop_sequence": None,
                                     "usage": {"input_tokens": used, "output_tokens": 1}})
        if call:
            ev("content_block_start", index=0, content_block={"type": "tool_use", "id": "toolu_%d" % n, "name": call[0], "input": {}})
            ev("content_block_delta", index=0, delta={"type": "input_json_delta", "partial_json": json.dumps(call[1])})
        else:
            ev("content_block_start", index=0, content_block={"type": "text", "text": ""})
            ev("content_block_delta", index=0, delta={"type": "text_delta", "text": "ok %d" % n})
        ev("content_block_stop", index=0)
        ev("message_delta", delta={"stop_reason": "tool_use" if call else "end_turn", "stop_sequence": None}, usage={"output_tokens": 5})
        ev("message_stop")
        self.wfile.write(b"0\r\n\r\n")


def main(port, log, cert=None, key=None):
    global LOG
    LOG = log
    server = http.server.ThreadingHTTPServer(("127.0.0.1", int(port)), Service)
    server.daemon_threads = True
    if cert:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert, key)
        server.socket = ctx.wrap_socket(server.socket, server_side=True)
    server.serve_forever()


if __name__ == "__main__":
    main(*sys.argv[1:])
