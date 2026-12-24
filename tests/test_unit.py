import json
import os
import tempfile
import time
import unittest
from datetime import timedelta
from pathlib import Path

from app.core import (AlertManager, backup_age_hours, check_schedules,
                      create_backup, evaluate_health, follow_up_due,
                      format_alert, heartbeat_age_seconds, is_allowlisted,
                      load_last_reply_state, redact, replied_today_from_state,
                      reply_counts, restore_backup, role_of, rotate_logs,
                      token_from_env, validate_config, verify_backup,
                      weekly_report, write_heartbeat)
from tests.helpers import at, cfg, mutated

ROOT = Path(__file__).resolve().parent.parent


class ConfigTests(unittest.TestCase):
    def test_valid_config(self):
        self.assertEqual(validate_config(cfg()), [])

    def test_example_config_file_valid(self):
        example = json.loads((ROOT / "config.example.json").read_text())
        self.assertEqual(validate_config(example, example=True), [])

    def test_three_users_rejected(self):
        c = mutated(lambda c: c["allowlist"].append({"role": "x", "user_id": 333}))
        self.assertIn("allowlist_must_have_exactly_two_users", validate_config(c))

    def test_one_user_rejected(self):
        c = mutated(lambda c: c["allowlist"].pop())
        self.assertTrue(validate_config(c))

    def test_wrong_roles_rejected(self):
        c = mutated(lambda c: c["allowlist"][1].update(role="admin"))
        self.assertTrue(any("roles" in e for e in validate_config(c)))

    def test_duplicate_ids_rejected(self):
        c = mutated(lambda c: c["allowlist"][1].update(user_id=111111))
        self.assertIn("allowlist_user_ids_must_be_unique", validate_config(c))

    def test_placeholder_id_rejected_in_real_config(self):
        c = mutated(lambda c: c["allowlist"][0].update(user_id="<PRIMARY_USER_ID>"))
        self.assertIn("user_id_must_be_positive_integer", validate_config(c))

    def test_token_value_in_config_rejected(self):
        fake = "123456789:" + "A" * 35
        c = mutated(lambda c: c["deployment"].update(token=fake))
        errors = validate_config(c)
        self.assertIn("token_shaped_value_in_config", errors)
        self.assertIn("token_value_must_not_be_in_config", errors)

    def test_token_env_var_must_be_name(self):
        c = mutated(lambda c: c["deployment"].update(token_env_var="my token!"))
        self.assertIn("token_env_var_must_be_env_var_name_only", validate_config(c))

    def test_bad_timezone_rejected(self):
        c = mutated(lambda c: c["deployment"].update(timezone="Mars/Olympus"))
        self.assertIn("timezone_must_be_valid_iana_name", validate_config(c))

    def test_follow_up_before_start_rejected(self):
        c = mutated(lambda c: c["schedule_local_time"].update(silence_follow_up="07:00"))
        self.assertIn("silence_follow_up_must_be_after_start_of_day", validate_config(c))

    def test_bad_schedule_format_rejected(self):
        c = mutated(lambda c: c["schedule_local_time"].update(start_of_day="8am"))
        self.assertTrue(any("start_of_day" in e for e in validate_config(c)))

    def test_supervisor_copy_off_rejected(self):
        c = mutated(lambda c: c["routing"].update(
            supervisor_copy_of_every_outgoing_message=False))
        self.assertIn("supervisor_copy_must_be_on", validate_config(c))

    def test_consent_off_rejected(self):
        c = mutated(lambda c: c["routing"].update(
            copy_and_digest_agreed_with_both_users=False))
        self.assertIn("copy_and_digest_must_be_agreed_with_both_users", validate_config(c))

    def test_allowlist_membership_and_roles(self):
        self.assertTrue(is_allowlisted(cfg(), 111111))
        self.assertFalse(is_allowlisted(cfg(), 999999))
        self.assertEqual(role_of(cfg(), 222222), "supervisor_operator")
        self.assertIsNone(role_of(cfg(), 999999))

    def test_token_from_env_only(self):
        self.assertEqual(token_from_env(cfg(), {"TELEGRAM_BOT_TOKEN": "x"}), "x")
        self.assertIsNone(token_from_env(cfg(), {}))
        self.assertIsNone(token_from_env(cfg(), {"TELEGRAM_BOT_TOKEN": ""}))

    def test_redact_token(self):
        fake = "123456789:" + "B" * 35
        self.assertNotIn(fake, redact(f"error with {fake} inside"))


class SilenceRuleTests(unittest.TestCase):
    def test_primary_reply_in_window_counts(self):
        self.assertTrue(reply_counts(cfg(), 111111, at(9), at(8), at(10)))

    def test_supervisor_message_does_not_count(self):
        self.assertFalse(reply_counts(cfg(), 222222, at(9), at(8), at(10)))

    def test_reply_before_start_does_not_count(self):
        self.assertFalse(reply_counts(cfg(), 111111, at(7, 59), at(8), at(10)))

    def test_reply_at_follow_up_time_does_not_count(self):
        self.assertFalse(reply_counts(cfg(), 111111, at(10), at(8), at(10)))

    def test_follow_up_due_after_10_no_reply(self):
        self.assertTrue(follow_up_due(cfg(), at(10, 1), replied=False, already_sent=False))

    def test_follow_up_not_due_if_replied_or_sent(self):
        self.assertFalse(follow_up_due(cfg(), at(10, 1), replied=True, already_sent=False))
        self.assertFalse(follow_up_due(cfg(), at(10, 1), replied=False, already_sent=True))
        self.assertFalse(follow_up_due(cfg(), at(9, 59), replied=False, already_sent=False))


class ScheduleTests(unittest.TestCase):
    def status(self, markers, now, replied=False):
        return {r.job: r.status for r in check_schedules(cfg(), markers, now,
                                                         replied_today=replied)}

    def test_all_ok(self):
        markers = {"start_of_day": [at(8, 1).isoformat()],
                   "silence_follow_up": [at(10, 1).isoformat()]}
        s = self.status(markers, at(12))
        self.assertEqual(s["start_of_day"], "ok")
        self.assertEqual(s["silence_follow_up"], "ok")
        self.assertEqual(s["nightly_digest"], "not_due")

    def test_missed_start(self):
        self.assertEqual(self.status({}, at(9))["start_of_day"], "missed")

    def test_pending_inside_grace(self):
        self.assertEqual(self.status({}, at(8, 10))["start_of_day"], "pending")

    def test_late_send(self):
        markers = {"start_of_day": [at(8, 40).isoformat()]}
        self.assertEqual(self.status(markers, at(9))["start_of_day"], "late")

    def test_duplicate_send(self):
        markers = {"start_of_day": [at(8, 1).isoformat(), at(8, 2).isoformat()]}
        self.assertEqual(self.status(markers, at(9))["start_of_day"], "duplicate")

    def test_follow_up_correctly_skipped_after_reply(self):
        s = self.status({"start_of_day": [at(8, 1).isoformat()]}, at(12), replied=True)
        self.assertEqual(s["silence_follow_up"], "not_due")

    def test_follow_up_sent_despite_reply_is_error(self):
        markers = {"start_of_day": [at(8, 1).isoformat()],
                   "silence_follow_up": [at(10, 1).isoformat()]}
        s = self.status(markers, at(12), replied=True)
        self.assertEqual(s["silence_follow_up"], "duplicate")

    def test_yesterdays_marker_does_not_count(self):
        markers = {"start_of_day": [at(8, 1, day=14).isoformat()]}
        self.assertEqual(self.status(markers, at(9))["start_of_day"], "missed")

    def test_corrupt_marker_ignored_then_missed(self):
        markers = {"start_of_day": ["not-a-date"]}
        self.assertEqual(self.status(markers, at(9))["start_of_day"], "missed")


class HeartbeatHealthTests(unittest.TestCase):
    def test_heartbeat_roundtrip_age(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "hb.json"
            write_heartbeat(p, now=at(8))
            self.assertAlmostEqual(heartbeat_age_seconds(p, now=at(8, 2)), 120, places=0)

    def test_missing_and_corrupt_heartbeat(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertIsNone(heartbeat_age_seconds(Path(td) / "nope.json", now=at(8)))
            p = Path(td) / "hb.json"
            p.write_text("{broken")
            self.assertIsNone(heartbeat_age_seconds(p, now=at(8)))

    def health(self, **kw):
        base = dict(now=at(9), heartbeat_age=30, telegram_ok=True,
                    job_results=check_schedules(
                        cfg(), {"start_of_day": [at(8, 1).isoformat()]}, at(9)),
                    backup_age_hours=10, token_present=True)
        base.update(kw)
        return evaluate_health(cfg(), **base)

    def test_healthy_is_ok_and_silent(self):
        h = self.health()
        self.assertEqual((h.status, h.reasons), ("ok", []))

    def test_stale_heartbeat_critical(self):
        h = self.health(heartbeat_age=3600)
        self.assertEqual(h.status, "critical")
        self.assertTrue(any("heartbeat_stale" in r for r in h.reasons))

    def test_missing_heartbeat_critical(self):
        self.assertEqual(self.health(heartbeat_age=None).status, "critical")

    def test_future_heartbeat_warns_clock_skew(self):
        h = self.health(heartbeat_age=-60)
        self.assertEqual(h.status, "warn")

    def test_telegram_down_critical_unchecked_warns(self):
        self.assertEqual(self.health(telegram_ok=False).status, "critical")
        self.assertEqual(self.health(telegram_ok=None).status, "warn")

    def test_missing_token_critical(self):
        self.assertEqual(self.health(token_present=False).status, "critical")

    def test_missed_job_critical_late_warns(self):
        missed = check_schedules(cfg(), {}, at(9))
        self.assertEqual(self.health(job_results=missed).status, "critical")
        late = check_schedules(cfg(), {"start_of_day": [at(8, 40).isoformat()]}, at(9))
        self.assertEqual(self.health(job_results=late).status, "warn")

    def test_stale_or_missing_backup_warns(self):
        self.assertEqual(self.health(backup_age_hours=500).status, "warn")
        self.assertEqual(self.health(backup_age_hours=None).status, "warn")

    def test_alert_format_has_no_token(self):
        fake = "123456789:" + "C" * 35
        h = self.health()
        h.reasons.append(f"critical:test:{fake}")
        self.assertNotIn(fake, format_alert(h, bot_label="b", now=at(9)))


class AlertManagerTests(unittest.TestCase):
    def mgr(self, td):
        return AlertManager(Path(td) / "alerts.json", cfg())

    def test_first_alert_then_cooldown_suppression(self):
        with tempfile.TemporaryDirectory() as td:
            m = self.mgr(td)
            self.assertEqual(m.observe("health", True, at(9))["level"], 1)
            self.assertIsNone(m.observe("health", True, at(9, 5)))

    def test_realert_after_cooldown(self):
        with tempfile.TemporaryDirectory() as td:
            m = self.mgr(td)
            m.observe("health", True, at(9))
            self.assertIsNotNone(m.observe("health", True, at(9, 31)))

    def test_escalation_levels_2_and_3(self):
        with tempfile.TemporaryDirectory() as td:
            m = self.mgr(td)
            m.observe("health", True, at(9))
            self.assertEqual(m.observe("health", True, at(10, 1))["level"], 2)
            self.assertEqual(m.observe("health", True, at(13, 1))["level"], 3)

    def test_acknowledge_suppresses_until_escalation(self):
        with tempfile.TemporaryDirectory() as td:
            m = self.mgr(td)
            m.observe("health", True, at(9))
            self.assertTrue(m.acknowledge("health", at(9, 2)))
            self.assertIsNone(m.observe("health", True, at(9, 40)))
            self.assertEqual(m.observe("health", True, at(10, 1))["level"], 2)

    def test_recovery_notice_once(self):
        with tempfile.TemporaryDirectory() as td:
            m = self.mgr(td)
            m.observe("health", True, at(9))
            self.assertEqual(m.observe("health", False, at(9, 30))["kind"], "recovered")
            self.assertIsNone(m.observe("health", False, at(9, 31)))

    def test_state_persists_across_instances(self):
        with tempfile.TemporaryDirectory() as td:
            self.mgr(td).observe("health", True, at(9))
            self.assertIsNone(self.mgr(td).observe("health", True, at(9, 5)))


class LogRotationTests(unittest.TestCase):
    def test_rotate_by_size_and_compress(self):
        with tempfile.TemporaryDirectory() as td:
            log = Path(td) / "bot.log"
            log.write_text("x" * 5000)
            r = rotate_logs(log, max_bytes=1024, keep=3, retention_days=30, now=at(9))
            self.assertTrue(r["rotated"])
            self.assertEqual(log.stat().st_size, 0)
            self.assertEqual(len(list(Path(td).glob("bot.log.*.gz"))), 1)

    def test_no_rotate_under_size(self):
        with tempfile.TemporaryDirectory() as td:
            log = Path(td) / "bot.log"
            log.write_text("small")
            self.assertFalse(rotate_logs(log, max_bytes=1024, keep=3,
                                         retention_days=30, now=at(9))["rotated"])

    def test_retention_prunes_old_and_excess(self):
        with tempfile.TemporaryDirectory() as td:
            log = Path(td) / "bot.log"
            log.write_text("small")
            for i in range(5):
                f = Path(td) / f"bot.log.2026010{i}T000000.gz"
                f.write_text("old")
                old = at(9).timestamp() - (40 + i) * 86400
                os.utime(f, (old, old))
            r = rotate_logs(log, max_bytes=10**9, keep=3, retention_days=30, now=at(9))
            self.assertEqual(len(r["pruned"]), 5)


class BackupTests(unittest.TestCase):
    def make_source(self, td):
        src = Path(td) / "data"
        (src / "state").mkdir(parents=True)
        (src / "config.json").write_text('{"a": 1}')
        (src / "state" / "markers.json").write_text('{"start_of_day": []}')
        return src

    def test_backup_verify_restore_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            src = self.make_source(td)
            m = create_backup(src, Path(td) / "b.zip")
            self.assertEqual(m["file_count"], 2)
            self.assertTrue(verify_backup(Path(td) / "b.zip")["ok"])
            r = restore_backup(Path(td) / "b.zip", Path(td) / "restored")
            self.assertTrue(r["ok"])
            self.assertEqual((Path(td) / "restored" / "config.json").read_text(),
                             '{"a": 1}')

    def test_env_and_key_files_excluded(self):
        with tempfile.TemporaryDirectory() as td:
            src = self.make_source(td)
            (src / ".env").write_text("TELEGRAM_BOT_TOKEN=whatever")
            (src / "private.key").write_text("secret")
            m = create_backup(src, Path(td) / "b.zip")
            self.assertEqual(m["file_count"], 2)

    def test_token_shaped_content_aborts_backup(self):
        with tempfile.TemporaryDirectory() as td:
            src = self.make_source(td)
            (src / "notes.txt").write_text("token is 123456789:" + "D" * 35)
            with self.assertRaises(ValueError):
                create_backup(src, Path(td) / "b.zip")

    def test_restore_refuses_overwrite_by_default(self):
        with tempfile.TemporaryDirectory() as td:
            src = self.make_source(td)
            create_backup(src, Path(td) / "b.zip")
            restore_backup(Path(td) / "b.zip", Path(td) / "restored")
            with self.assertRaises(FileExistsError):
                restore_backup(Path(td) / "b.zip", Path(td) / "restored")
            r = restore_backup(Path(td) / "b.zip", Path(td) / "restored", overwrite=True)
            self.assertTrue(r["ok"])

    def test_backup_age(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertIsNone(backup_age_hours(td, now=at(9)))
            (Path(td) / "b.zip").write_text("x")
            self.assertLess(backup_age_hours(td), 1)


class WeeklyReportTests(unittest.TestCase):
    def test_report_counts_and_missing_backup_flag(self):
        events = [{"type": "scheduled_sent", "job": "start_of_day", "date": "2026-01-15"},
                  {"type": "scheduled_missed", "job": "nightly_digest",
                   "date": "2026-01-15", "detail": "host down"}]
        out = weekly_report(events, bot_label="demo-bot", week_of="2026-01-12")
        self.assertIn("1 scheduled sends recorded, 1 missed", out)
        self.assertIn("NO BACKUP RECORDED", out)
        self.assertIn("Nothing needed this week", out)


class AuditRegressionUnitTests(unittest.TestCase):
    """Regressions for the independent audit majors M1-M4 + minors."""

    # M2: token in Bot API URL form
    def test_redact_token_in_bot_api_url_form(self):
        fake = "123456789:" + "E" * 35
        url = f"https://api.telegram.org/bot{fake}/getMe"
        out = redact(f"request failed: {url}")
        self.assertNotIn(fake, out)
        self.assertNotIn("E" * 35, out)
        self.assertIn("<REDACTED_TOKEN>", out)

    def test_config_with_bot_url_token_rejected(self):
        fake = "123456789:" + "F" * 35
        c = mutated(lambda c: c["deployment"].update(
            note=f"https://api.telegram.org/bot{fake}/getMe"))
        self.assertIn("token_shaped_value_in_config", validate_config(c))

    def test_backup_aborts_on_bot_url_token_in_notes(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "data"
            src.mkdir()
            fake = "123456789:" + "G" * 35
            (src / "notes.txt").write_text(
                f"debug url https://api.telegram.org/bot{fake}/getMe")
            with self.assertRaises(ValueError):
                create_backup(src, Path(td) / "b.zip")

    def test_backup_excludes_env_variants_and_credentials(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "data"
            (src / "credentials").mkdir(parents=True)
            (src / "config.json").write_text('{"a": 1}')
            (src / ".env.production").write_text("SECRET=1")
            (src / ".env.local").write_text("SECRET=2")
            (src / "credentials.json").write_text('{"k": "v"}')
            (src / "credentials" / "config.json").write_text('{"k": "v"}')
            (src / "secrets.yaml").write_text("k: v")
            m = create_backup(src, Path(td) / "b.zip")
            self.assertEqual(m["file_count"], 1)
            self.assertEqual(list(m["files"]), ["config.json"])

    def test_backup_refuses_symlink_to_outside_file(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "data"
            src.mkdir()
            (src / "config.json").write_text('{"a": 1}')
            outside = Path(td) / "outside.txt"
            outside.write_text("outside the source tree")
            (src / "link.txt").symlink_to(outside)
            with self.assertRaises(ValueError):
                create_backup(src, Path(td) / "b.zip")

    # M1: prefix-sibling traversal
    def _craft_archive(self, td, entries):
        import hashlib
        import zipfile
        archive = Path(td) / "crafted.zip"
        manifest = {"created_at": "2026-01-15T00:00:00+00:00",
                    "file_count": len(entries),
                    "files": {rel: {"sha256": hashlib.sha256(data).hexdigest(),
                                    "bytes": len(data)}
                              for rel, data in entries.items()}}
        with zipfile.ZipFile(archive, "w") as z:
            for rel, data in entries.items():
                z.writestr(rel, data)
            z.writestr("MANIFEST.json", json.dumps(manifest))
        return archive

    def test_restore_prefix_sibling_traversal_refused(self):
        with tempfile.TemporaryDirectory() as td:
            archive = self._craft_archive(
                td, {"../restore-evil/pwned.txt": b"pwned"})
            self.assertFalse(verify_backup(archive)["ok"])
            with self.assertRaises(ValueError):
                restore_backup(archive, Path(td) / "restore")
            self.assertFalse((Path(td) / "restore-evil").exists())

    def test_restore_partial_refusal_writes_nothing(self):
        with tempfile.TemporaryDirectory() as td:
            archive = self._craft_archive(
                td, {"a.txt": b"alpha", "z.txt": b"zeta"})
            target = Path(td) / "out"
            target.mkdir()
            (target / "z.txt").write_text("existing")
            with self.assertRaises(FileExistsError):
                restore_backup(archive, target)
            self.assertFalse((target / "a.txt").exists())
            self.assertEqual((target / "z.txt").read_text(), "existing")

    # M3: replied-today derivation from persisted state
    def test_last_reply_timestamp_in_window_counts(self):
        state = {"last_reply_at": at(9, 30).isoformat()}
        replied, detail = replied_today_from_state(cfg(), state, at(10, 30))
        self.assertTrue(replied, detail)

    def test_last_reply_yesterday_or_outside_window_does_not_count(self):
        yesterday = {"last_reply_at": at(9, 30, day=14).isoformat()}
        self.assertFalse(replied_today_from_state(cfg(), yesterday, at(10, 30))[0])
        early = {"last_reply_at": at(7, 30).isoformat()}
        self.assertFalse(replied_today_from_state(cfg(), early, at(10, 30))[0])
        late = {"last_reply_at": at(10, 0).isoformat()}
        self.assertFalse(replied_today_from_state(cfg(), late, at(10, 30))[0])

    def test_last_reply_date_only_form_and_malformed(self):
        self.assertTrue(replied_today_from_state(
            cfg(), {"last_reply_date": "2026-01-15"}, at(10, 30))[0])
        self.assertFalse(replied_today_from_state(
            cfg(), {"last_reply_date": "2026-01-14"}, at(10, 30))[0])
        self.assertFalse(replied_today_from_state(
            cfg(), {"nonsense": 1}, at(10, 30))[0])
        self.assertFalse(replied_today_from_state(cfg(), None, at(10, 30))[0])
        with tempfile.TemporaryDirectory() as td:
            state, warning = load_last_reply_state(Path(td) / "missing.json")
            self.assertIsNone(state)
            self.assertIsNotNone(warning)

    # M4: delivery commit / pending retry / malformed state
    def test_failed_delivery_retries_inside_cooldown(self):
        with tempfile.TemporaryDirectory() as td:
            m = AlertManager(Path(td) / "alerts.json", cfg())
            alert = m.plan("health", True, at(9))
            self.assertEqual(alert["level"], 1)
            m.mark_delivery_failed("health", alert, at(9), "network")
            # Next run, well inside the 30-min cooldown: must retry,
            # because the first alert was never delivered.
            retry = AlertManager(Path(td) / "alerts.json", cfg()).plan(
                "health", True, at(9, 5))
            self.assertIsNotNone(retry)
            self.assertTrue(retry.get("retry"))
            m2 = AlertManager(Path(td) / "alerts.json", cfg())
            m2.commit("health", retry, at(9, 5))
            # After a successful delivery, cooldown suppresses again.
            self.assertIsNone(AlertManager(
                Path(td) / "alerts.json", cfg()).plan("health", True, at(9, 10)))

    def test_failed_recovery_retries_and_undelivered_alert_clears(self):
        with tempfile.TemporaryDirectory() as td:
            m = AlertManager(Path(td) / "alerts.json", cfg())
            m.observe("health", True, at(9))  # delivered level 1
            rec = m.plan("health", False, at(9, 30))
            m.mark_delivery_failed("health", rec, at(9, 30), "server")
            retry = AlertManager(Path(td) / "alerts.json", cfg()).plan(
                "health", False, at(9, 35))
            self.assertEqual(retry["kind"], "recovered")
            m.commit("health", retry, at(9, 35))
            self.assertIsNone(m.plan("health", False, at(9, 40)))
        with tempfile.TemporaryDirectory() as td:
            m = AlertManager(Path(td) / "alerts.json", cfg())
            alert = m.plan("health", True, at(9))
            m.mark_delivery_failed("health", alert, at(9), "network")
            # Problem resolved before the alert ever went out: no
            # lone RECOVERED notice, state cleared.
            self.assertIsNone(m.plan("health", False, at(9, 5)))

    def test_malformed_alert_state_dropped_with_warning(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "alerts.json"
            p.write_text(json.dumps({"health": {"active": True}}))
            m = AlertManager(p, cfg())  # must not raise KeyError later
            self.assertTrue(m.state_warnings)
            self.assertEqual(m.plan("health", True, at(9))["level"], 1)
            p.write_text("{not json")
            m = AlertManager(p, cfg())
            self.assertTrue(m.state_warnings)
            self.assertEqual(m.plan("health", True, at(9))["level"], 1)

    # Minors: bool IDs, secret fields, early sends, naive markers,
    # far-future heartbeat
    def test_bool_user_id_rejected_and_not_allowlisted(self):
        c = mutated(lambda c: c["allowlist"][0].update(user_id=True))
        self.assertIn("user_id_must_be_positive_integer", validate_config(c))
        self.assertFalse(is_allowlisted(c, 1))
        self.assertFalse(is_allowlisted(cfg(), True))

    def test_unknown_secret_field_rejected(self):
        c = mutated(lambda c: c["deployment"].update(api_key="not-a-token-shape"))
        errors = validate_config(c)
        self.assertTrue(any(e.startswith("secret_shaped_field_in_config")
                            for e in errors), errors)

    def test_early_send_flagged_wrong_time(self):
        markers = {"start_of_day": [at(3, 0).isoformat()]}
        results = {r.job: r.status
                   for r in check_schedules(cfg(), markers, at(9))}
        self.assertEqual(results["start_of_day"], "early")

    def test_naive_marker_interpreted_in_config_timezone(self):
        # 08:01 naive = 08:01 Berlin (config tz), not host-local time.
        markers = {"start_of_day": ["2026-01-15T08:01:00"]}
        results = {r.job: r.status
                   for r in check_schedules(cfg(), markers, at(9))}
        self.assertEqual(results["start_of_day"], "ok")

    def test_far_future_heartbeat_is_critical(self):
        jobs = check_schedules(cfg(), {"start_of_day": [at(8, 1).isoformat()]},
                               at(9))
        h = evaluate_health(cfg(), now=at(9), heartbeat_age=-86400 * 365,
                            telegram_ok=True, job_results=jobs,
                            backup_age_hours=10, token_present=True)
        self.assertEqual(h.status, "critical")


if __name__ == "__main__":
    unittest.main()
