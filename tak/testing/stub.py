"""Replay-only HTTP stub server for I/O dependencies (LLM APIs, web services).

The format of a stub file is SCHEMA below (`tak schema stub`): the text for the agent that writes one. For who
changes this code: acceptance cases record their stubs through `RecordingProxy`, and replay them with `seq=True`.
"""

from __future__ import annotations

import hashlib
import json
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from tak.core.util import read_json, write_json

# The format, as the agent that writes these files reads it: `tak schema <name>` prints this text (tak/testing/schemas.py).
# It names no file and no function of the kit. It is one of the words an agent reads: a change to it is measured
# first (the step run again 5 times, before and after). Notes for who changes the code are in the module docstring.
SCHEMA = r"""Replay-only HTTP stub server for I/O dependencies (LLM APIs, web services).

.tak/difftest/stubs/*.json, each one response or a list of them:
  {"method": "POST", "path": "/v1/chat/completions",   # path without the query string
   "body_sha256": "<optional: hash of the exact request body>",
   "status": 200, "headers": {"content-type": "application/json"},
   "body": {...} | "raw text"}
The first stub matching method + path (+ body hash when given) answers. No match -> 404 with
the list of known routes. Difftest starts it on a free port and sets `stub_server.env` (with {port})
for BOTH the source and the target run, so both sides talk to the same canned service.

Acceptance cases record their stubs instead: the first live run on the source goes
through a proxy that forwards to the real service and saves one stub per exchange (`0000.json`, ...).
Later runs replay them: each stub answers once, in order; a request whose body hash
matches no unused stub gets the next unused stub for the same method + path (the target's request
bodies are rarely byte-equal to the source's); when all are used, the last match answers again.

Streamed answers (`text/event-stream`, e.g. an LLM API with `stream: true`) are passed on chunk by chunk
while recording and saved whole with `"stream": true`; replay sends them back one event at a time.
"""

KEEP_HEADERS = ("content-type",)      # recorded response headers (never auth, cookies, request ids)
SKIP_HEADERS = ("content-length", "transfer-encoding", "connection", "content-encoding")


def is_stream(headers: dict) -> bool:
    return any(k.lower() == "content-type" and "text/event-stream" in v.lower() for k, v in headers.items())


def events(text: str) -> list[str]:
    """Split a recorded event stream back into its events (each ends with a blank line)."""
    parts = text.replace("\r\n", "\n").split("\n\n")
    out = [p + "\n\n" for p in parts[:-1]]
    return out + ([parts[-1]] if parts[-1] else [])


def load_stubs(d: Path) -> list[dict]:
    out: list[dict] = []
    for p in sorted(d.glob("*.json")) if d.exists() else []:
        data = read_json(p)
        out += data if isinstance(data, list) else [data]
    return out


def match(stubs: list[dict], method: str, path: str, body: bytes) -> dict | None:
    digest = hashlib.sha256(body).hexdigest()
    for s in stubs:
        if s.get("method", "GET").upper() != method or s.get("path") != path:
            continue
        if s.get("body_sha256") and s["body_sha256"] != digest:
            continue
        return s
    return None


class SeqMatcher:
    """Replay of recorded traffic: every stub answers once, in recorded order (see the module docstring)."""

    def __init__(self, stubs: list[dict]):
        self.stubs = stubs
        self.used: set[int] = set()
        self.lock = threading.Lock()

    def __call__(self, stubs, method: str, path: str, body: bytes) -> dict | None:
        digest = hashlib.sha256(body).hexdigest()
        same = [i for i, s in enumerate(self.stubs) if s.get("method", "GET").upper() == method and s.get("path") == path]
        if not same:
            return None
        with self.lock:
            free = [i for i in same if i not in self.used]
            pick = next((i for i in free if self.stubs[i].get("body_sha256") in (None, digest)), None)
            if pick is None:
                pick = free[0] if free else same[-1]
            self.used.add(pick)
        return self.stubs[pick]


def _handler(stubs: list[dict], matcher=match):
    class H(BaseHTTPRequestHandler):
        def _serve(self):
            n = int(self.headers.get("content-length") or 0)
            body = self.rfile.read(n) if n else b""
            path = urlsplit(self.path).path
            s = matcher(stubs, self.command, path, body)
            if s is None:
                payload = json.dumps({"error": "no stub for this request", "method": self.command, "path": path,
                                      "known": sorted({f"{x.get('method', 'GET')} {x.get('path')}" for x in stubs})})
                status, headers, raw = 404, {"content-type": "application/json"}, payload.encode()
            else:
                b = s.get("body", "")
                raw = b.encode() if isinstance(b, str) else json.dumps(b).encode()
                headers = {"content-type": "application/json" if not isinstance(b, str) else "text/plain",
                           **{k.lower(): v for k, v in (s.get("headers") or {}).items()}}
                status = s.get("status", 200)
                if s.get("stream") and isinstance(b, str):
                    self.send_response(status)
                    for k, v in headers.items():
                        self.send_header(k, v)
                    self.send_header("connection", "close")     # the body ends when the connection closes
                    self.end_headers()
                    for ev in events(b):
                        self.wfile.write(ev.encode())
                        self.wfile.flush()
                    return
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.send_header("content-length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _serve

        def log_message(self, *a):
            pass
    return H


class _Local:
    """A local HTTP server on a thread of its own (started by `with`, stopped when it ends)."""

    def _listen(self, port: int, handler) -> None:
        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *a):
        self.httpd.shutdown()
        self.httpd.server_close()
        return False


class StubServer(_Local):
    def __init__(self, stubs_dir: Path, port: int = 0, seq: bool = False):
        stubs = load_stubs(stubs_dir)
        self._listen(port, _handler(stubs, SeqMatcher(stubs) if seq else match))

    def serve_forever(self):
        self.httpd.serve_forever()


def _proxy_handler(rec: RecordingProxy):
    class H(BaseHTTPRequestHandler):
        def _serve(self):
            n = int(self.headers.get("content-length") or 0)
            body = self.rfile.read(n) if n else b""
            headers = {k: v for k, v in self.headers.items()
                       if k.lower() not in ("host", "content-length", "accept-encoding", "connection")}
            req = urllib.request.Request(rec.origin + self.path, data=body if n else None, method=self.command,
                                         headers={**headers, "accept-encoding": "identity"})
            try:
                with urllib.request.urlopen(req, timeout=rec.timeout) as r:
                    status, rh = r.status, dict(r.headers.items())
                    if is_stream(rh):
                        self._stream(r, status, rh, body)
                        return
                    raw = r.read()
            except urllib.error.HTTPError as e:
                status, rh, raw = e.code, dict(e.headers.items()), e.read()
            except (urllib.error.URLError, OSError) as e:
                status, rh, raw = 502, {"content-type": "text/plain"}, f"proxy: upstream unreachable: {e}".encode()
            rec.save(self.command, urlsplit(self.path).path, body, status, rh, raw)
            self.send_response(status)
            for k, v in rh.items():
                if k.lower() not in SKIP_HEADERS:
                    self.send_header(k, v)
            self.send_header("content-length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _stream(self, r, status: int, rh: dict, body: bytes):
            """Pass a streamed answer on as it arrives; save it whole once it ends."""
            self.send_response(status)
            for k, v in rh.items():
                if k.lower() not in SKIP_HEADERS:
                    self.send_header(k, v)
            self.send_header("connection", "close")
            self.end_headers()
            got = []
            try:
                while chunk := r.read1(65536):
                    got.append(chunk)
                    self.wfile.write(chunk)
                    self.wfile.flush()
            finally:
                rec.save(self.command, urlsplit(self.path).path, body, status, rh, b"".join(got), stream=True)

        do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _serve

        def log_message(self, *a):
            pass
    return H


class RecordingProxy(_Local):
    """Forward to the real `upstream` and save each exchange as a replayable stub in `stubs_dir`.
    `redact` maps text to text (secret values out); request auth headers are never saved."""

    def __init__(self, stubs_dir: Path, upstream: str, redact=None, timeout: int = 600):
        u = urlsplit(upstream)
        self.origin = f"{u.scheme}://{u.netloc}"
        self.base_path = u.path.rstrip("/")
        self.dir = stubs_dir
        self.redact = redact or (lambda t: t)
        self.timeout = timeout
        self.n = len(list(stubs_dir.glob("*.json"))) if stubs_dir.exists() else 0
        self.lock = threading.Lock()
        self._listen(0, _proxy_handler(self))

    @property
    def url(self) -> str:
        """What the program's base-URL env var points at (the upstream's path prefix is kept)."""
        return f"http://127.0.0.1:{self.port}{self.base_path}"

    def save(self, method: str, path: str, body: bytes, status: int, headers: dict, raw: bytes,
             stream: bool = False) -> None:
        stub = {"method": method, "path": path, "body_sha256": hashlib.sha256(body).hexdigest(), "status": status,
                "headers": {k.lower(): v for k, v in headers.items() if k.lower() in KEEP_HEADERS},
                "body": self.redact(raw.decode("utf-8", errors="replace"))}
        if stream:
            stub["stream"] = True
        with self.lock:
            write_json(self.dir / f"{self.n:04d}.json", stub)
            self.n += 1
