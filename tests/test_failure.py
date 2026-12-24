"""Failure modes: auth, rate limit, server errors, malformed, timeout,
corrupt backup, path traversal, stranger messages, alert delivery failure."""
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from app.core import (create_backup, is_allowlisted, restore_backup,
                      verify_backup)
from app.mocks import MockTelegram
from app.telegram_client import TelegramClient, TelegramError
from tests.helpers import cfg


class ClientFailureTests(unittest.TestCase):
    def setUp(self):
        self.mock = MockTelegram(valid_token="TESTTOKEN").start()
        self.sleeps = []
        self.client = TelegramClient("TESTTOKEN", base_url=self.mock.base_url,
                                     sleep=self.sleeps.append, base_delay=0.01)

    def tearDown(self):
        self.mock.stop()

    def test_wrong_token_401_not_retried(self):
        bad = TelegramClient("WRONGTOKEN", base_url=self.mock.base_url,
                             sleep=lambda s: None)
        with self.assertRaises(TelegramError) as ctx:
            bad.get_me()
        self.assertEqual(ctx.exception.kind, "auth")
        self.assertEqual(self.mock.calls.count("getMe"), 1)  # no retry storm

    def test_429_honours_retry_after_then_succeeds(self):
        self.mock.queue_failure("sendMessage", ("status", 429, 7))
        self.client.send_message(222222, "hi")
        self.assertEqual(self.sleeps, [7.0])
        self.assertEqual(len(self.mock.sent), 1)

    def test_persistent_500_exhausts_attempts(self):
        for _ in range(10):
            self.mock.queue_failure("getMe", ("status", 500))
        with self.assertRaises(TelegramError) as ctx:
            self.client.get_me()
        self.assertEqual(ctx.exception.kind, "server")
        self.assertEqual(self.mock.calls.count("getMe"), self.client.max_attempts)

    def test_400_client_error_not_retried(self):
        self.mock.queue_failure("sendMessage", ("status", 400))
        with self.assertRaises(TelegramError) as ctx:
            self.client.send_message(222222, "hi")
        self.assertEqual(ctx.exception.kind, "client")
        self.assertEqual(self.mock.calls.count("sendMessage"), 1)

    def test_malformed_response(self):
        self.mock.queue_failure("getMe", ("malformed",))
        with self.assertRaises(TelegramError) as ctx:
            self.client.get_me()
        self.assertEqual(ctx.exception.kind, "malformed")

    def test_timeout_is_network_error_and_retried(self):
        self.mock.queue_failure("getMe", ("slow", 1.5))
        impatient = TelegramClient("TESTTOKEN", base_url=self.mock.base_url,
                                   timeout=0.2, max_attempts=2,
                                   sleep=lambda s: None, base_delay=0.01)
        # First attempt times out, second (no failure queued) succeeds.
        self.assertTrue(impatient.get_me()["is_bot"])

    def test_unreachable_host_network_error(self):
        dead = TelegramClient("TESTTOKEN", base_url="http://127.0.0.1:9",
                              timeout=0.3, max_attempts=2, sleep=lambda s: None)
        with self.assertRaises(TelegramError) as ctx:
            dead.get_me()
        self.assertEqual(ctx.exception.kind, "network")

    def test_error_never_contains_token(self):
        bad = TelegramClient("SECRETTOKENVALUE", base_url=self.mock.base_url,
                             sleep=lambda s: None)
        with self.assertRaises(TelegramError) as ctx:
            bad.get_me()
        self.assertNotIn("SECRETTOKENVALUE", str(ctx.exception))

    def test_empty_token_rejected_at_construction(self):
        with self.assertRaises(ValueError):
            TelegramClient("", base_url=self.mock.base_url)


class BackupFailureTests(unittest.TestCase):
    def make(self, td):
        src = Path(td) / "data"
        src.mkdir()
        (src / "a.txt").write_text("alpha")
        (src / "b.txt").write_text("beta")
        archive = Path(td) / "b.zip"
        create_backup(src, archive)
        return archive

    def rewrite(self, archive, dest, transform):
        with zipfile.ZipFile(archive) as zin, \
                zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zout:
            for name in zin.namelist():
                data = transform(name, zin.read(name))
                if data is not None:
                    zout.writestr(name, data)

    def test_altered_file_detected_by_checksum(self):
        with tempfile.TemporaryDirectory() as td:
            archive = self.make(td)
            bad = Path(td) / "bad.zip"
            self.rewrite(archive, bad,
                         lambda n, d: d + b"X" if n == "a.txt" else d)
            result = verify_backup(bad)
            self.assertFalse(result["ok"])
            self.assertIn("a.txt", result["mismatches"])
            with self.assertRaises(ValueError):
                restore_backup(bad, Path(td) / "out")

    def test_missing_file_detected(self):
        with tempfile.TemporaryDirectory() as td:
            archive = self.make(td)
            bad = Path(td) / "bad.zip"
            self.rewrite(archive, bad, lambda n, d: None if n == "b.txt" else d)
            result = verify_backup(bad)
            self.assertFalse(result["ok"])
            self.assertIn("b.txt", result["missing"])

    def test_extra_unexpected_file_detected(self):
        with tempfile.TemporaryDirectory() as td:
            archive = self.make(td)
            bad = Path(td) / "bad.zip"
            self.rewrite(archive, bad, lambda n, d: d)
            with zipfile.ZipFile(bad, "a") as z:
                z.writestr("evil.txt", "planted")
            self.assertFalse(verify_backup(bad)["ok"])

    def test_path_traversal_refused(self):
        with tempfile.TemporaryDirectory() as td:
            evil = Path(td) / "evil.zip"
            import hashlib
            payload = b"pwned"
            manifest = {"created_at": "2026-01-15T00:00:00+00:00", "file_count": 1,
                        "files": {"../escape.txt": {
                            "sha256": hashlib.sha256(payload).hexdigest(),
                            "bytes": len(payload)}}}
            with zipfile.ZipFile(evil, "w") as z:
                z.writestr("../escape.txt", payload)
                z.writestr("MANIFEST.json", json.dumps(manifest))
            with self.assertRaises(ValueError):
                restore_backup(evil, Path(td) / "out")
            self.assertFalse((Path(td) / "escape.txt").exists())

    def test_not_a_zip(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "x.zip"
            p.write_text("definitely not a zip")
            self.assertFalse(verify_backup(p)["ok"])


class AccessFailureTests(unittest.TestCase):
    def test_stranger_not_allowlisted(self):
        self.assertFalse(is_allowlisted(cfg(), 999999))
        self.assertFalse(is_allowlisted(cfg(), None))
        self.assertFalse(is_allowlisted(cfg(), "111111"))  # string ID != int ID


class AuditRegressionFailureTests(unittest.TestCase):
    """M1/M2 failure-mode regressions + Retry-After clamp."""

    def _craft(self, td, rel):
        import hashlib
        payload = b"pwned"
        manifest = {"created_at": "2026-01-15T00:00:00+00:00",
                    "file_count": 1,
                    "files": {rel: {
                        "sha256": hashlib.sha256(payload).hexdigest(),
                        "bytes": len(payload)}}}
        archive = Path(td) / "crafted.zip"
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr(rel, payload)
            z.writestr("MANIFEST.json", json.dumps(manifest))
        return archive

    def test_absolute_and_backslash_paths_refused_in_verify(self):
        with tempfile.TemporaryDirectory() as td:
            for rel in ("/tmp/escape.txt", "..\\escape.txt",
                        "a/../../escape.txt"):
                archive = self._craft(td, rel)
                self.assertFalse(verify_backup(archive)["ok"], rel)
                with self.assertRaises(ValueError):
                    restore_backup(archive, Path(td) / "out")

    def test_retry_after_clamped_and_negative_safe(self):
        mock_api = MockTelegram(valid_token="TESTTOKEN").start()
        try:
            sleeps = []
            client = TelegramClient("TESTTOKEN", base_url=mock_api.base_url,
                                    sleep=sleeps.append, base_delay=0.01)
            mock_api.queue_failure("sendMessage", ("status", 429, 999999))
            client.send_message(222222, "hi")
            mock_api.queue_failure("sendMessage", ("status", 429, -5))
            client.send_message(222222, "hi again")
            self.assertEqual(sleeps, [60.0, 0.0])
        finally:
            mock_api.stop()

    def test_error_description_with_bot_url_token_redacted(self):
        fake = "123456789:" + "H" * 35
        err = TelegramError(
            "server", 500,
            f"POST https://api.telegram.org/bot{fake}/sendMessage failed")
        self.assertNotIn(fake, str(err))
        self.assertNotIn(fake, err.description)


if __name__ == "__main__":
    unittest.main()
