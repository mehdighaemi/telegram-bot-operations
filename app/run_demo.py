#!/usr/bin/env python3
"""One-command local demo against the mock Telegram API (no real token).

Scenarios: healthy check -> heartbeat goes stale -> missed start message
-> alert level 1, cooldown suppression, escalation to level 2 ->
recovery notice -> backup/restore drill on the sample fixtures.
"""
from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .backup_restore import drill
from .core import (AlertManager, check_schedules, evaluate_health,
                   format_alert, validate_config, write_heartbeat,
                   heartbeat_age_seconds)
from .mocks import MockTelegram
from .telegram_client import TelegramClient

ROOT = Path(__file__).resolve().parent.parent

CFG = {
    "allowlist": [{"role": "primary_user", "user_id": 111111},
                  {"role": "supervisor_operator", "user_id": 222222}],
    "deployment": {"platform": "Telegram Bot API", "message_checking": "polling",
                   "check_interval_minutes": 1, "timezone": "UTC",
                   "token_env_var": "TELEGRAM_BOT_TOKEN"},
    "schedule_local_time": {"start_of_day": "09:00", "silence_follow_up": "11:00",
                            "nightly_digest": "22:30"},
    "routing": {"supervisor_copy_of_every_outgoing_message": True,
                "nightly_digest_to_supervisor": True,
                "copy_and_digest_agreed_with_both_users": True},
    "monitoring": {"heartbeat_stale_after_seconds": 180, "schedule_grace_minutes": 15,
                   "alert_cooldown_minutes": 30, "escalate_after_minutes": 60,
                   "backup_max_age_hours": 192},
    "logging": {"rotate_max_bytes": 1048576, "retention_days": 30,
                "keep_rotated_files": 14},
}


def main():
    assert validate_config(CFG) == [], validate_config(CFG)
    mock = MockTelegram(valid_token="TESTTOKEN").start()
    try:
        client = TelegramClient("TESTTOKEN", base_url=mock.base_url,
                                sleep=lambda s: None)
        tz = ZoneInfo(CFG["deployment"]["timezone"])
        day = datetime(2026, 1, 15, 8, 5, tzinfo=tz)  # fictional demo date
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            hb = td / "heartbeat.json"
            write_heartbeat(hb, now=day)
            markers = {"start_of_day": [day.replace(hour=8, minute=1).isoformat()]}
            jobs = check_schedules(CFG, markers, day)
            health = evaluate_health(
                CFG, now=day, heartbeat_age=heartbeat_age_seconds(hb, now=day),
                telegram_ok=bool(client.get_me()), job_results=jobs,
                backup_age_hours=5.0, token_present=True)
            print("1) healthy:", health.status, health.reasons)

            later = day + timedelta(hours=2, minutes=30)  # 10:35, no follow-up sent
            jobs = check_schedules(CFG, markers, later, replied_today=False)
            health = evaluate_health(
                CFG, now=later, heartbeat_age=heartbeat_age_seconds(hb, now=later),
                telegram_ok=True, job_results=jobs, backup_age_hours=5.0,
                token_present=True)
            print("2) degraded:", health.status)
            print(format_alert(health, bot_label="demo-bot", now=later))

            mgr = AlertManager(td / "alerts.json", CFG)
            for label, when in [("first", later), ("cooldown", later + timedelta(minutes=5)),
                                ("escalated", later + timedelta(minutes=65))]:
                alert = mgr.observe("health", True, when)
                print(f"3) alert {label}:", alert["message"] if alert else "suppressed (cooldown)")
                if alert:
                    client.send_message(222222, alert["message"])
            rec = mgr.observe("health", False, later + timedelta(minutes=90))
            print("4) recovery:", rec["message"] if rec else None)
            print("   mock Telegram received", len(mock.sent), "alert message(s)")

            result = drill(ROOT / "fixtures" / "sample-data", td / "drill")
            print("5) restore drill:", json.dumps(
                {k: result[k] for k in ("files_backed_up", "verify_ok",
                                        "restored_count", "corrupt_copy_detected", "ok")}))
    finally:
        mock.stop()


if __name__ == "__main__":
    main()
