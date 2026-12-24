#!/usr/bin/env python3
"""Mock Telegram Bot API server with failure injection (stdlib only).

Implements getMe / getUpdates / sendMessage under /bot<token>/<method>
exactly as the client calls them. Failure modes are queued per method:
('status', code, retry_after?) or ('malformed',) or ('slow', seconds).
Every sendMessage is recorded so tests can assert supervisor copies.
"""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class MockTelegram:
    def __init__(self, valid_token="TESTTOKEN"):
        self.valid_token = valid_token
        self.sent = []            # [{chat_id, text}]
        self.updates = []         # queued update dicts for getUpdates
        self.failures = {}        # method -> list of failure tuples
        self.calls = []           # method names in order
        self._server = None
        self._thread = None

    def queue_failure(self, method, failure):
        self.failures.setdefault(method, []).append(failure)

    @property
    def base_url(self):
        host, port = self._server.server_address
        return f"http://{host}:{port}"

    def start(self):
        mock = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _reply(self, code, obj):
                body = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                try:
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError):
                    pass  # client timed out on purpose in failure tests

            def do_POST(self):
                parts = self.path.strip("/").split("/")
                if len(parts) != 2 or not parts[0].startswith("bot"):
                    return self._reply(404, {"ok": False, "description": "not found"})
                token, method = parts[0][3:], parts[1]
                mock.calls.append(method)
                length = int(self.headers.get("Content-Length") or 0)
                try:
                    payload = json.loads(self.rfile.read(length) or b"{}")
                except ValueError:
                    payload = {}
                if token != mock.valid_token:
                    return self._reply(401, {"ok": False,
                                             "description": "Unauthorized"})
                queue = mock.failures.get(method) or []
                if queue:
                    failure = queue.pop(0)
                    if failure[0] == "status":
                        code = failure[1]
                        body = {"ok": False, "description": f"injected {code}"}
                        if len(failure) > 2 and failure[2] is not None:
                            body["parameters"] = {"retry_after": failure[2]}
                        return self._reply(code, body)
                    if failure[0] == "malformed":
                        return self._reply(200, b"<html>not json</html>")
                    if failure[0] == "slow":
                        time.sleep(failure[1])
                if method == "getMe":
                    return self._reply(200, {"ok": True, "result": {
                        "id": 424242, "is_bot": True, "username": "ops_sample_bot"}})
                if method == "getUpdates":
                    offset = payload.get("offset")
                    ups = [u for u in mock.updates
                           if offset is None or u["update_id"] >= offset]
                    return self._reply(200, {"ok": True, "result": ups})
                if method == "sendMessage":
                    mock.sent.append({"chat_id": payload.get("chat_id"),
                                      "text": payload.get("text")})
                    return self._reply(200, {"ok": True, "result": {
                        "message_id": len(mock.sent),
                        "chat": {"id": payload.get("chat_id")},
                        "text": payload.get("text")}})
                return self._reply(404, {"ok": False, "description": "unknown method"})

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=lambda: self._server.serve_forever(poll_interval=0.05), daemon=True)
        self._thread.start()
        return self

    def stop(self):
        if self._server:
            self._server.shutdown()
            self._server.server_close()
