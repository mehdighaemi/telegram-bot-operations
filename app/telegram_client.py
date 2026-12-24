#!/usr/bin/env python3
"""Minimal Telegram Bot API client (stdlib urllib) with safe retries.

Retry policy: exponential backoff + full jitter, honours Retry-After,
retries 429 and 5xx and network errors, never retries other 4xx
(a 401 means the token is wrong/revoked — retrying cannot fix it and
the runbook treats it as an escalation). The token is placed in the
request path per the Bot API design and is redacted from every error.
"""
from __future__ import annotations

import json
import random
import time
import urllib.error
import urllib.request

from .core import redact


class TelegramError(Exception):
    def __init__(self, kind, status=None, description=""):
        super().__init__(redact(f"{kind} status={status} {description}"))
        self.kind = kind          # auth | rate_limited | server | client | network | malformed
        self.status = status
        self.description = redact(description)


class TelegramClient:
    def __init__(self, token, *, base_url="https://api.telegram.org",
                 timeout=10.0, max_attempts=4, base_delay=0.5,
                 sleep=time.sleep, rng=None):
        if not token:
            raise ValueError("token is required (read it from the environment)")
        self._token = token
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_attempts = max_attempts
        self.base_delay = base_delay
        self.sleep = sleep
        self.rng = rng or random.Random()
        self.attempts_made = 0

    def _call(self, method, payload=None):
        url = f"{self.base_url}/bot{self._token}/{method}"
        data = json.dumps(payload or {}).encode()
        last = None
        for attempt in range(1, self.max_attempts + 1):
            self.attempts_made += 1
            req = urllib.request.Request(
                url, data=data, headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    body = json.loads(resp.read().decode())
                if not body.get("ok"):
                    raise TelegramError("client", None, str(body.get("description", "")))
                return body.get("result")
            except urllib.error.HTTPError as exc:
                status = exc.code
                retry_after = None
                try:
                    body = json.loads(exc.read().decode())
                    desc = str(body.get("description", ""))
                    retry_after = (body.get("parameters") or {}).get("retry_after")
                except Exception:
                    desc = ""
                if status == 401:
                    raise TelegramError("auth", status, desc) from None
                if status == 429:
                    last = TelegramError("rate_limited", status, desc)
                    try:
                        delay = float(retry_after)
                    except (TypeError, ValueError):
                        delay = self._backoff(attempt)
                    # Clamp: a huge/negative Retry-After must neither
                    # block the checker for hours nor crash sleep().
                    delay = min(max(delay, 0.0), 60.0)
                elif status >= 500:
                    last = TelegramError("server", status, desc)
                    delay = self._backoff(attempt)
                else:
                    raise TelegramError("client", status, desc) from None
            except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
                last = TelegramError("network", None, type(exc).__name__)
                delay = self._backoff(attempt)
            except (ValueError, UnicodeDecodeError):
                raise TelegramError("malformed", None, "non-JSON response") from None
            if attempt < self.max_attempts:
                self.sleep(delay)
        raise last

    def _backoff(self, attempt):
        cap = self.base_delay * (2 ** (attempt - 1))
        return self.rng.uniform(0, cap)  # full jitter

    def get_me(self):
        return self._call("getMe")

    def get_updates(self, *, offset=None, timeout=0):
        payload = {"timeout": timeout}
        if offset is not None:
            payload["offset"] = offset
        return self._call("getUpdates", payload)

    def send_message(self, chat_id, text):
        # Plain text only: no parse_mode, so alert text can never break
        # formatting or inject markup.
        return self._call("sendMessage", {"chat_id": chat_id, "text": text})
