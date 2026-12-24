"""Integration: health checker + Telegram client against the mock Bot API."""
import argparse
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app import healthcheck
from app.backup_restore import drill
from app.core import write_heartbeat
from app.mocks import MockTelegram
from app.telegram_client import TelegramClient
from tests.helpers import at, cfg

ROOT = Path(__file__).resolve().parent.parent


class MockTelegramCase(unittest.TestCase):
    def setUp(self):
        self.mock = MockTelegram(valid_token="TESTTOKEN").start()
        self.client = TelegramClient("TESTTOKEN", base_url=self.mock.base_url,
                                     sleep=lambda s: None)

    def tearDown(self):
        self.mock.stop()

    def run_health(self, td, now, markers, *, heartbeat_at=None, alert=False,
                   last_reply=None):
        td = Path(td)
        config_path = td / "config.json"
        config_path.write_text(json.dumps(cfg()))
        hb = td / "heartbeat.json"
        if heartbeat_at is not None:
            write_heartbeat(hb, now=heartbeat_at)
        markers_path = td / "markers.json"
        markers_path.write_text(json.dumps(markers))
        backups = td / "backups"
        backups.mkdir(exist_ok=True)
        (backups / "b.zip").write_text("x")
        last_reply_path = None
        if last_reply is not None:
            last_reply_path = td / "last-reply.json"
            last_reply_path.write_text(
                last_reply if isinstance(last_reply, str)
                else json.dumps(last_reply))
        args = argparse.Namespace(
            config=str(config_path), example_config=False, heartbeat=str(hb),
            markers=str(markers_path), backups=str(backups), replied_today=False,
            last_reply=str(last_reply_path) if last_reply_path else None,
            alert_state=str(td / "alerts.json") if alert else None,
            alert_chat_id=222222 if alert else None, bot_label="demo-bot",
            telegram_base_url=self.mock.base_url, timeout=5.0)
        with mock.patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "TESTTOKEN"}):
            return healthcheck.run(args, now=now)



class ClientIntegrationTests(MockTelegramCase):
    def test_get_me(self):
        me = self.client.get_me()
        self.assertTrue(me["is_bot"])
        self.assertEqual(me["username"], "ops_sample_bot")

    def test_send_message_recorded(self):
        self.client.send_message(222222, "supervisor copy: start message sent")
        self.assertEqual(self.mock.sent, [{"chat_id": 222222,
                                           "text": "supervisor copy: start message sent"}])

    def test_get_updates_offset_filtering(self):
        self.mock.updates = [{"update_id": 1}, {"update_id": 2}, {"update_id": 3}]
        self.assertEqual(len(self.client.get_updates()), 3)
        self.assertEqual([u["update_id"] for u in self.client.get_updates(offset=2)],
                         [2, 3])

    def test_transient_500_then_success(self):
        self.mock.queue_failure("getMe", ("status", 500))
        self.mock.queue_failure("getMe", ("status", 502))
        self.assertTrue(self.client.get_me()["is_bot"])
        self.assertEqual(self.mock.calls.count("getMe"), 3)


class HealthcheckIntegrationTests(MockTelegramCase):
    def test_healthy_exit_0_no_alert(self):
        with tempfile.TemporaryDirectory() as td:
            report, code = self.run_health(
                td, at(8, 5), {"start_of_day": [at(8, 1).isoformat()]},
                heartbeat_at=at(8, 4), alert=True)
            self.assertEqual((report["status"], code), ("ok", 0))
            self.assertEqual(self.mock.sent, [])

    def test_missed_job_and_stale_heartbeat_alert_sent(self):
        with tempfile.TemporaryDirectory() as td:
            report, code = self.run_health(td, at(10, 35), {},
                                           heartbeat_at=at(8, 0), alert=True)
            self.assertEqual((report["status"], code), ("critical", 2))
            self.assertEqual(len(self.mock.sent), 1)
            self.assertEqual(self.mock.sent[0]["chat_id"], 222222)
            self.assertIn("scheduled_job_missed:start_of_day", self.mock.sent[0]["text"])

    def test_second_run_suppressed_by_cooldown(self):
        with tempfile.TemporaryDirectory() as td:
            self.run_health(td, at(10, 35), {}, heartbeat_at=at(8, 0), alert=True)
            self.run_health(td, at(10, 40), {}, heartbeat_at=at(8, 0), alert=True)
            self.assertEqual(len(self.mock.sent), 1)

    def test_recovery_notice_after_fix(self):
        with tempfile.TemporaryDirectory() as td:
            self.run_health(td, at(10, 35), {}, heartbeat_at=at(8, 0), alert=True)
            markers = {"start_of_day": [at(8, 1).isoformat()],
                       "silence_follow_up": [at(10, 1).isoformat()]}
            report, code = self.run_health(td, at(11, 0), markers,
                                           heartbeat_at=at(10, 59), alert=True)
            self.assertEqual(report["status"], "ok")
            self.assertEqual(len(self.mock.sent), 2)
            self.assertIn("RECOVERED", self.mock.sent[1]["text"])

    def test_invalid_config_exit_2(self):
        with tempfile.TemporaryDirectory() as td:
            bad = cfg()
            bad["allowlist"].append({"role": "extra", "user_id": 333333})
            p = Path(td) / "config.json"
            p.write_text(json.dumps(bad))
            args = argparse.Namespace(
                config=str(p), example_config=False, heartbeat=None, markers=None,
                backups=None, replied_today=False, last_reply=None, alert_state=None,
                alert_chat_id=None, bot_label="demo-bot",
                telegram_base_url=self.mock.base_url, timeout=5.0)
            report, code = healthcheck.run(args, now=at(9))
            self.assertEqual((report["status"], code), ("critical", 2))
            self.assertTrue(any("config_invalid" in r for r in report["reasons"]))

    def test_missing_token_env_critical_no_api_call(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            p = td / "config.json"
            p.write_text(json.dumps(cfg()))
            args = argparse.Namespace(
                config=str(p), example_config=False, heartbeat=None, markers=None,
                backups=None, replied_today=False, last_reply=None, alert_state=None,
                alert_chat_id=None, bot_label="demo-bot",
                telegram_base_url=self.mock.base_url, timeout=5.0)
            with mock.patch.dict(os.environ, {}, clear=True):
                report, code = healthcheck.run(args, now=at(9))
            self.assertEqual(code, 2)
            self.assertTrue(any("token_env_var_missing" in r for r in report["reasons"]))
            self.assertEqual(self.mock.calls, [])


class AuditRegressionIntegrationTests(MockTelegramCase):
    """M3/M4 regressions through the deployed health-checker shape:
    no --replied-today flag, state files only."""

    def test_reply_recorded_in_state_no_missed_follow_up_alert(self):
        # 10:30, start sent, follow-up correctly skipped because the
        # primary user replied at 09:30 (recorded in last-reply state).
        with tempfile.TemporaryDirectory() as td:
            report, code = self.run_health(
                td, at(10, 30), {"start_of_day": [at(8, 1).isoformat()]},
                heartbeat_at=at(10, 29), alert=True,
                last_reply={"last_reply_at": at(9, 30).isoformat()})
            self.assertEqual((report["status"], code), ("ok", 0), report)
            self.assertTrue(report["checks"]["replied_today"])
            self.assertEqual(report["checks"]["replied_today_source"],
                             "last_reply_state")
            jobs = {j["job"]: j["status"] for j in report["jobs"]}
            self.assertEqual(jobs["silence_follow_up"], "not_due")
            self.assertEqual(self.mock.sent, [])

    def test_no_reply_in_state_missed_follow_up_alerts(self):
        with tempfile.TemporaryDirectory() as td:
            report, code = self.run_health(
                td, at(10, 30), {"start_of_day": [at(8, 1).isoformat()]},
                heartbeat_at=at(10, 29), alert=True,
                last_reply={"last_reply_at": at(9, 30, day=14).isoformat()})
            self.assertEqual((report["status"], code), ("critical", 2))
            jobs = {j["job"]: j["status"] for j in report["jobs"]}
            self.assertEqual(jobs["silence_follow_up"], "missed")
            self.assertEqual(len(self.mock.sent), 1)
            self.assertIn("silence_follow_up", self.mock.sent[0]["text"])

    def test_malformed_last_reply_state_warns_not_crashes(self):
        with tempfile.TemporaryDirectory() as td:
            report, code = self.run_health(
                td, at(8, 30), {"start_of_day": [at(8, 1).isoformat()]},
                heartbeat_at=at(8, 29), alert=True,
                last_reply="{broken json")
            self.assertEqual(report["status"], "warn", report)
            self.assertTrue(any("last_reply" in r for r in report["reasons"]))

    def test_failed_alert_send_retried_next_run_not_cooldown_swallowed(self):
        with tempfile.TemporaryDirectory() as td:
            # First send fails hard (400, not retried by the client).
            self.mock.queue_failure("sendMessage", ("status", 400))
            report, code = self.run_health(td, at(10, 35), {},
                                           heartbeat_at=at(8, 0), alert=True)
            self.assertEqual(code, 2)
            self.assertIn("alert_send_failed", report)
            self.assertIn("alert_pending_delivery", report)
            self.assertNotIn("alert_sent", report)
            self.assertEqual(self.mock.sent, [])
            # Five minutes later, inside the 30-min cooldown, the
            # undelivered alert must be retried — and now succeeds.
            report, code = self.run_health(td, at(10, 40), {},
                                           heartbeat_at=at(8, 0), alert=True)
            self.assertIn("alert_sent", report)
            self.assertEqual(len(self.mock.sent), 1)
            # After successful delivery, cooldown suppresses repeats.
            self.run_health(td, at(10, 45), {}, heartbeat_at=at(8, 0),
                            alert=True)
            self.assertEqual(len(self.mock.sent), 1)

    def test_config_invalid_attempts_alert(self):
        with tempfile.TemporaryDirectory() as td:
            bad = cfg()
            bad["allowlist"].append({"role": "extra", "user_id": 333333})
            p = Path(td) / "config.json"
            p.write_text(json.dumps(bad))
            args = argparse.Namespace(
                config=str(p), example_config=False, heartbeat=None,
                markers=None, backups=None, replied_today=False,
                last_reply=None, alert_state=str(Path(td) / "alerts.json"),
                alert_chat_id=222222, bot_label="demo-bot",
                telegram_base_url=self.mock.base_url, timeout=5.0)
            with mock.patch.dict(os.environ,
                                 {"TELEGRAM_BOT_TOKEN": "TESTTOKEN"}):
                report, code = healthcheck.run(args, now=at(9))
                self.assertEqual((report["status"], code), ("critical", 2))
                self.assertIn("alert_sent", report)
                self.assertEqual(len(self.mock.sent), 1)
                self.assertIn("config_invalid", self.mock.sent[0]["text"])
                # Cooldown: a second run does not re-alert.
                healthcheck.run(args, now=at(9, 5))
                self.assertEqual(len(self.mock.sent), 1)

    def test_malformed_alert_state_no_crash_alert_still_sent(self):
        with tempfile.TemporaryDirectory() as td:
            Path(td, "alerts.json").write_text(
                json.dumps({"health": {"active": True}}))
            report, code = self.run_health(td, at(10, 35), {},
                                           heartbeat_at=at(8, 0), alert=True)
            self.assertEqual((report["status"], code), ("critical", 2))
            self.assertTrue(report.get("alert_state_warnings"), report)
            self.assertEqual(len(self.mock.sent), 1)


class DrillIntegrationTests(unittest.TestCase):
    def test_restore_drill_on_shipped_fixtures(self):
        with tempfile.TemporaryDirectory() as td:
            result = drill(ROOT / "fixtures" / "sample-data", Path(td) / "drill")
            self.assertTrue(result["ok"], result)
            self.assertEqual(result["files_backed_up"], 8)
            self.assertEqual(result["restored_count"], 8)
            self.assertTrue(result["corrupt_copy_detected"])


if __name__ == "__main__":
    unittest.main()
