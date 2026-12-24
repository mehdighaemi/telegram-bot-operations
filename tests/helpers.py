import copy
from datetime import datetime
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Berlin")  # fictional example timezone for tests


def cfg():
    return {
        "allowlist": [{"role": "primary_user", "user_id": 111111},
                      {"role": "supervisor_operator", "user_id": 222222}],
        "deployment": {"platform": "Telegram Bot API", "message_checking": "polling",
                       "check_interval_minutes": 1, "timezone": "Europe/Berlin",
                       "token_env_var": "TELEGRAM_BOT_TOKEN"},
        "schedule_local_time": {"start_of_day": "08:00", "silence_follow_up": "10:00",
                                "nightly_digest": "23:00"},
        "routing": {"supervisor_copy_of_every_outgoing_message": True,
                    "nightly_digest_to_supervisor": True,
                    "copy_and_digest_agreed_with_both_users": True},
        "monitoring": {"heartbeat_stale_after_seconds": 180, "schedule_grace_minutes": 15,
                       "alert_cooldown_minutes": 30, "escalate_after_minutes": 60,
                       "backup_max_age_hours": 192},
        "logging": {"rotate_max_bytes": 1024, "retention_days": 30,
                    "keep_rotated_files": 3},
    }


def mutated(fn):
    c = copy.deepcopy(cfg())
    fn(c)
    return c


def at(hour, minute=0, day=15):
    return datetime(2026, 1, day, hour, minute, tzinfo=TZ)
