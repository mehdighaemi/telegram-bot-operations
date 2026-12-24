#!/usr/bin/env python3
"""Core operations logic for a small private Telegram bot.

Standard library only. This module is the implementable monitoring layer
described in the runbook: config validation, allowlist, silence rule,
heartbeat freshness, missed-schedule detection, health evaluation,
alert escalation with cooldown/dedupe, log rotation/retention, and
checksum-verified backup/restore.

Honesty note: the private deployment behind the case study currently
relies on passive signals (a missing supervisor copy / digest found at
the next human check). This code is the tested, ready-to-deploy
monitoring layer; it is mock-tested here and is NOT claimed to be
running live against that deployment.

Security: the bot token is read only from an environment variable,
never from config files, never logged, and never included in backups.
"""
from __future__ import annotations

import fnmatch
import gzip
import hashlib
import json
import os
import re
import shutil
import stat
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime, time as dtime, timedelta, timezone
from pathlib import Path, PurePosixPath
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# Matches a Telegram bot token both bare (<id>:<secret>) and in its Bot API
# URL form (.../bot<id>:<secret>/getMe) — the URL form is how a token
# actually leaks into request-URL error messages and logs, and a leading
# \b would miss it because "bot" is glued to the digits. The lookbehind
# only stops matching inside a longer alphanumeric/underscore/hyphen run.
TOKEN_SHAPE = re.compile(
    r"(?<![A-Za-z0-9_-])(?:(?i:bot))?\d{6,}:[A-Za-z0-9_-]{30,}")
ROLES = ("primary_user", "supervisor_operator")
JOBS = ("start_of_day", "silence_follow_up", "nightly_digest")


# ---------------------------------------------------------------- config
def _parse_hhmm(value):
    m = re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)", str(value or ""))
    if not m:
        return None
    return dtime(int(m.group(1)), int(m.group(2)))


def validate_config(cfg: dict, *, example: bool = False) -> list[str]:
    """Return a list of error strings; empty means valid.

    example=True expects placeholder IDs (<...>) as in config.example.json;
    example=False expects real numeric Telegram user IDs.
    """
    errors: list[str] = []
    if not isinstance(cfg, dict):
        return ["config_must_be_object"]
    raw = json.dumps(cfg)
    if TOKEN_SHAPE.search(raw):
        errors.append("token_shaped_value_in_config")
    # Secret-shaped fields anywhere in the tree (api_key, password, ...)
    # must not carry a value, even a non-token-shaped one. The env-var
    # NAME field and an explicit placeholder are the only exceptions.
    def _scan_secrets(node, path):
        if isinstance(node, dict):
            for k, v in node.items():
                key = str(k).lower()
                if (re.search(r"(api[_-]?key|secret|password|passwd|"
                              r"credential|private[_-]?key|access[_-]?token|"
                              r"auth[_-]?token)", key)
                        and v not in (None, "", "<FROM_ENVIRONMENT>")):
                    errors.append(f"secret_shaped_field_in_config:{path}{k}")
                _scan_secrets(v, f"{path}{k}.")
        elif isinstance(node, list):
            for i, v in enumerate(node):
                _scan_secrets(v, f"{path}{i}.")

    _scan_secrets(cfg, "")
    allow = cfg.get("allowlist")
    if not isinstance(allow, list) or len(allow) != 2:
        errors.append("allowlist_must_have_exactly_two_users")
        allow = allow if isinstance(allow, list) else []
    roles = sorted(str(e.get("role", "")) for e in allow if isinstance(e, dict))
    if roles != sorted(ROLES):
        errors.append("allowlist_roles_must_be_primary_user_and_supervisor_operator")
    ids = []
    for e in allow:
        if not isinstance(e, dict):
            errors.append("allowlist_entry_not_object")
            continue
        uid = e.get("user_id")
        ids.append(str(uid))
        if example:
            if not (isinstance(uid, str) and uid.startswith("<") and uid.endswith(">")):
                errors.append("example_user_id_must_be_placeholder")
        elif not (isinstance(uid, int) and not isinstance(uid, bool) and uid > 0):
            errors.append("user_id_must_be_positive_integer")
    if len(set(ids)) != len(ids):
        errors.append("allowlist_user_ids_must_be_unique")

    dep = cfg.get("deployment", {})
    if not isinstance(dep, dict):
        errors.append("deployment_must_be_object")
        dep = {}
    if dep.get("platform") != "Telegram Bot API":
        errors.append("platform_must_be_telegram_bot_api")
    if dep.get("message_checking") not in ("polling", "webhook"):
        errors.append("message_checking_must_be_polling_or_webhook")
    interval = dep.get("check_interval_minutes")
    if isinstance(interval, bool) or not isinstance(interval, (int, float)) or not (0 < interval <= 60):
        errors.append("check_interval_minutes_out_of_range")
    tz = dep.get("timezone")
    try:
        ZoneInfo(str(tz))
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        errors.append("timezone_must_be_valid_iana_name")
    # Token: only an environment-variable NAME may appear in config.
    token_env = dep.get("token_env_var")
    if not isinstance(token_env, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]{2,63}", token_env or ""):
        errors.append("token_env_var_must_be_env_var_name_only")
    if "token" in dep and dep.get("token") not in (None, "", "<FROM_ENVIRONMENT>"):
        errors.append("token_value_must_not_be_in_config")

    sched = cfg.get("schedule_local_time", {})
    if not isinstance(sched, dict):
        errors.append("schedule_local_time_must_be_object")
        sched = {}
    for job in JOBS:
        if _parse_hhmm(sched.get(job)) is None:
            errors.append(f"schedule_{job}_must_be_hh_mm_24h")
    start = _parse_hhmm(sched.get("start_of_day"))
    follow = _parse_hhmm(sched.get("silence_follow_up"))
    if start and follow and follow <= start:
        errors.append("silence_follow_up_must_be_after_start_of_day")

    routing = cfg.get("routing", {})
    if not isinstance(routing, dict):
        errors.append("routing_must_be_object")
        routing = {}
    if routing.get("supervisor_copy_of_every_outgoing_message") is not True:
        errors.append("supervisor_copy_must_be_on")
    if routing.get("nightly_digest_to_supervisor") is not True:
        errors.append("nightly_digest_must_be_on")
    if routing.get("copy_and_digest_agreed_with_both_users") is not True:
        errors.append("copy_and_digest_must_be_agreed_with_both_users")

    mon = cfg.get("monitoring", {})
    if not isinstance(mon, dict):
        errors.append("monitoring_must_be_object")
        mon = {}
    for key, lo, hi in (("heartbeat_stale_after_seconds", 30, 86400),
                        ("schedule_grace_minutes", 0, 240),
                        ("alert_cooldown_minutes", 0, 1440),
                        ("escalate_after_minutes", 1, 10080),
                        ("backup_max_age_hours", 1, 8760)):
        v = mon.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not (lo <= v <= hi):
            errors.append(f"monitoring_{key}_out_of_range")
    logs = cfg.get("logging", {})
    if not isinstance(logs, dict):
        errors.append("logging_must_be_object")
        logs = {}
    for key, lo, hi in (("rotate_max_bytes", 1024, 10**10),
                        ("retention_days", 1, 3650),
                        ("keep_rotated_files", 1, 365)):
        v = logs.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not (lo <= v <= hi):
            errors.append(f"logging_{key}_out_of_range")
    return errors


def load_config(path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def allowlist_ids(cfg: dict) -> dict[str, int]:
    return {e["role"]: e["user_id"] for e in cfg.get("allowlist", [])
            if isinstance(e, dict) and isinstance(e.get("user_id"), int)
            and not isinstance(e.get("user_id"), bool)}


def is_allowlisted(cfg: dict, user_id) -> bool:
    if isinstance(user_id, bool) or not isinstance(user_id, int):
        return False
    return user_id in set(allowlist_ids(cfg).values())


def role_of(cfg: dict, user_id):
    for role, uid in allowlist_ids(cfg).items():
        if uid == user_id:
            return role
    return None


def token_from_env(cfg: dict, environ=None) -> str | None:
    """Read the token from the environment only. Never log the return value."""
    environ = os.environ if environ is None else environ
    name = cfg.get("deployment", {}).get("token_env_var", "TELEGRAM_BOT_TOKEN")
    value = environ.get(name)
    return value if value else None


def redact(text: str) -> str:
    """Remove token-shaped strings before anything is logged or alerted."""
    return TOKEN_SHAPE.sub("<REDACTED_TOKEN>", str(text))


# ------------------------------------------------------------- silence rule
def reply_counts(cfg: dict, sender_id, sent_at: datetime, day_start: datetime,
                 follow_up_at: datetime) -> bool:
    """Only a primary-user message in [start, follow_up) resets silence."""
    return (role_of(cfg, sender_id) == "primary_user"
            and day_start <= sent_at < follow_up_at)


def follow_up_due(cfg: dict, now: datetime, *, replied: bool,
                  already_sent: bool) -> bool:
    if replied or already_sent:
        return False
    tz = ZoneInfo(cfg["deployment"]["timezone"])
    local = now.astimezone(tz)
    follow = _parse_hhmm(cfg["schedule_local_time"]["silence_follow_up"])
    return local.time() >= follow


def load_last_reply_state(path) -> tuple[dict | None, str | None]:
    """Load persisted last-reply state. Returns (state, warning).

    The bot persists this file outside the process whenever the primary
    user replies, so the health checker can derive replied-today itself
    instead of relying on a human passing a flag. Missing/malformed
    state is a warning, never a crash and never silently "replied".
    """
    try:
        state = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, "last_reply_state_missing_or_malformed"
    if not isinstance(state, dict):
        return None, "last_reply_state_missing_or_malformed"
    return state, None


def replied_today_from_state(cfg: dict, state, now: datetime) -> tuple[bool, str]:
    """Derive replied-today from persisted last-reply state.

    Accepted shapes (bot writes the first; the date-only form is the
    shipped fixture/legacy shape):
      {"last_reply_at": "<iso timestamp>"}   — counts only if, in the
        config timezone, it is today and inside the
        [start_of_day, silence_follow_up) window.
      {"last_reply_date": "YYYY-MM-DD"}      — the bot records this only
        for a reply that counted, so today's date means replied.
    A naive timestamp is interpreted in the config timezone, never the
    host's. Anything else is (False, "last_reply_state_malformed").
    """
    if not isinstance(state, dict):
        return False, "last_reply_state_malformed"
    tz = ZoneInfo(cfg["deployment"]["timezone"])
    local_now = now.astimezone(tz)
    raw_ts = state.get("last_reply_at") or state.get("last_reply")
    if raw_ts:
        try:
            ts = datetime.fromisoformat(str(raw_ts))
        except ValueError:
            return False, "last_reply_state_malformed"
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=tz)
        local = ts.astimezone(tz)
        if local.date() != local_now.date():
            return False, "last_reply_not_today"
        start = _parse_hhmm(cfg["schedule_local_time"]["start_of_day"])
        follow = _parse_hhmm(cfg["schedule_local_time"]["silence_follow_up"])
        if start <= local.time() < follow:
            return True, "last_reply_at_in_window_today"
        return False, "last_reply_today_outside_window"
    raw_date = state.get("last_reply_date") or state.get("date")
    if raw_date:
        try:
            recorded = date.fromisoformat(str(raw_date))
        except ValueError:
            return False, "last_reply_state_malformed"
        if recorded == local_now.date():
            return True, "last_reply_date_is_today"
        return False, "last_reply_not_today"
    return False, "last_reply_state_malformed"


# ---------------------------------------------------------------- heartbeat
def write_heartbeat(path, *, now: datetime | None = None, extra: dict | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    payload = {"ts": now.astimezone(timezone.utc).isoformat(), "pid": os.getpid()}
    if extra:
        payload.update({k: v for k, v in extra.items() if k not in ("token",)})
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(payload), encoding="utf-8")
    tmp.replace(p)  # atomic on same filesystem
    return payload


def heartbeat_age_seconds(path, *, now: datetime | None = None) -> float | None:
    """Seconds since last heartbeat, or None if missing/unreadable/corrupt."""
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        ts = datetime.fromisoformat(payload["ts"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    now = now or datetime.now(timezone.utc)
    return (now - ts).total_seconds()


# ------------------------------------------------------- missed schedules
@dataclass
class JobResult:
    job: str
    status: str  # ok | pending | missed | late | early | duplicate | not_due
    expected_at: str
    sent_at: str | None = None
    detail: str = ""


def check_schedules(cfg: dict, markers: dict, now: datetime, *,
                    replied_today: bool = False) -> list[JobResult]:
    """Detect missed / late / duplicate scheduled jobs for `now`'s local date.

    markers: {job: [iso_timestamp, ...]} recorded sends (persisted outside
    the process so a restart cannot resend). The silence follow-up is
    expected only when the primary user has not replied; if they replied,
    a sent follow-up is itself an error (duplicate/wrong send).
    """
    tz = ZoneInfo(cfg["deployment"]["timezone"])
    local_now = now.astimezone(tz)
    grace = timedelta(minutes=float(cfg.get("monitoring", {}).get("schedule_grace_minutes", 15)))
    results = []
    for job in JOBS:
        t = _parse_hhmm(cfg["schedule_local_time"][job])
        expected = datetime.combine(local_now.date(), t, tzinfo=tz)
        sends = []
        for raw in markers.get(job, []):
            try:
                parsed = datetime.fromisoformat(raw)
            except (ValueError, TypeError):
                continue
            if parsed.tzinfo is None:
                # Naive markers are wall-clock in the config timezone,
                # never the host's local timezone.
                parsed = parsed.replace(tzinfo=tz)
            sends.append(parsed.astimezone(tz))
        todays = [s for s in sends if s.date() == local_now.date()]
        first = min(todays) if todays else None
        exp_iso = expected.isoformat()
        if job == "silence_follow_up" and replied_today:
            if todays:
                results.append(JobResult(job, "duplicate", exp_iso,
                                         first.isoformat(),
                                         "follow-up sent although primary user replied"))
            else:
                results.append(JobResult(job, "not_due", exp_iso, None,
                                         "primary user replied; follow-up correctly skipped"))
            continue
        if len(todays) > 1:
            results.append(JobResult(job, "duplicate", exp_iso, first.isoformat(),
                                     f"{len(todays)} sends recorded today"))
        elif first is not None:
            if first < expected - grace:
                results.append(JobResult(job, "early", exp_iso, first.isoformat(),
                                         f"sent {(expected - first).total_seconds() / 60:.0f} min before schedule"))
            elif first > expected + grace:
                results.append(JobResult(job, "late", exp_iso, first.isoformat(),
                                         f"sent {(first - expected).total_seconds() / 60:.0f} min after schedule"))
            else:
                results.append(JobResult(job, "ok", exp_iso, first.isoformat()))
        elif local_now > expected + grace:
            results.append(JobResult(job, "missed", exp_iso, None,
                                     f"no send within {grace.total_seconds() / 60:.0f} min grace"))
        elif local_now >= expected:
            results.append(JobResult(job, "pending", exp_iso, None, "inside grace window"))
        else:
            results.append(JobResult(job, "not_due", exp_iso, None))
    return results


# ------------------------------------------------------------------- health
@dataclass
class Health:
    status: str  # ok | warn | critical
    reasons: list[str] = field(default_factory=list)
    checks: dict = field(default_factory=dict)

    def to_dict(self):
        return {"status": self.status, "reasons": self.reasons, "checks": self.checks}


def evaluate_health(cfg: dict, *, now: datetime, heartbeat_age: float | None,
                    telegram_ok: bool | None, job_results: list[JobResult],
                    backup_age_hours: float | None,
                    token_present: bool) -> Health:
    """Combine signals into ok/warn/critical. Silence must mean healthy:
    every degraded signal produces an explicit reason."""
    mon = cfg.get("monitoring", {})
    reasons, checks = [], {}
    stale_after = float(mon.get("heartbeat_stale_after_seconds", 180))
    checks["heartbeat_age_seconds"] = heartbeat_age
    if heartbeat_age is None:
        reasons.append("critical:heartbeat_missing_or_corrupt")
    elif heartbeat_age < -stale_after:
        # A heartbeat far in the future cannot prove liveness: a dead
        # bot with a skewed clock must not sit at warn forever.
        reasons.append(f"critical:heartbeat_timestamp_{int(-heartbeat_age)}s_in_future_clock_skew")
    elif heartbeat_age < 0:
        reasons.append("warn:heartbeat_timestamp_in_future_clock_skew")
    elif heartbeat_age > stale_after:
        reasons.append(f"critical:heartbeat_stale_{int(heartbeat_age)}s_over_{int(stale_after)}s")

    checks["telegram_api_ok"] = telegram_ok
    if telegram_ok is False:
        reasons.append("critical:telegram_api_unreachable_or_auth_failed")
    elif telegram_ok is None:
        reasons.append("warn:telegram_api_not_checked")

    checks["token_present_in_env"] = bool(token_present)
    if not token_present:
        reasons.append("critical:token_env_var_missing")

    for r in job_results:
        checks[f"job_{r.job}"] = r.status
        if r.status == "missed":
            reasons.append(f"critical:scheduled_job_missed:{r.job}")
        elif r.status == "duplicate":
            reasons.append(f"critical:scheduled_job_duplicate:{r.job}")
        elif r.status == "early":
            reasons.append(f"critical:scheduled_job_early_wrong_time:{r.job}")
        elif r.status == "late":
            reasons.append(f"warn:scheduled_job_late:{r.job}")

    max_backup = float(mon.get("backup_max_age_hours", 192))
    checks["backup_age_hours"] = backup_age_hours
    if backup_age_hours is None:
        reasons.append("warn:no_backup_found")
    elif backup_age_hours > max_backup:
        reasons.append(f"warn:backup_stale_{backup_age_hours:.0f}h_over_{max_backup:.0f}h")

    if any(r.startswith("critical:") for r in reasons):
        status = "critical"
    elif reasons:
        status = "warn"
    else:
        status = "ok"
    return Health(status=status, reasons=reasons, checks=checks)


# --------------------------------------------------------- alert escalation
class AlertManager:
    """Dedupe + cooldown + escalation state, persisted as JSON.

    Level 1: first alert. Level 2: same problem still present after
    `escalate_after_minutes` unacknowledged. Level 3: still present
    after 4x that. Acknowledging suppresses repeats until the next
    escalation level. A resolved problem emits one recovery notice.

    Delivery is two-phase so an alert is never marked sent before it
    is sent: `plan()` decides what to send without committing
    last_alert/level, the caller sends, then `commit()` records the
    delivery or `mark_delivery_failed()` records a pending delivery
    that the next run retries regardless of cooldown. `observe()` is
    the legacy one-shot form (plan + immediate commit) for callers
    that send unconditionally; the health checker uses plan/commit.

    Malformed persisted state never crashes the checker: entries that
    fail schema validation are dropped, recorded in `state_warnings`,
    and the cleaned state is written back.
    """

    def __init__(self, state_path, cfg: dict):
        self.path = Path(state_path)
        mon = cfg.get("monitoring", {}) if isinstance(cfg, dict) else {}
        if not isinstance(mon, dict):
            mon = {}
        self.cooldown = timedelta(minutes=self._minutes(
            mon.get("alert_cooldown_minutes"), 30))
        self.escalate_after = timedelta(minutes=self._minutes(
            mon.get("escalate_after_minutes"), 60))
        self.state_warnings: list[str] = []
        self.state = self._load()

    @staticmethod
    def _minutes(value, default):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return float(default)
        return float(value)

    @staticmethod
    def _parse_ts(value):
        try:
            ts = datetime.fromisoformat(str(value))
        except (ValueError, TypeError):
            return None
        return ts if ts.tzinfo is not None else None

    @classmethod
    def _valid_entry(cls, entry) -> bool:
        if not isinstance(entry, dict):
            return False
        if not isinstance(entry.get("active"), bool):
            return False
        if "acknowledged" in entry and not isinstance(entry["acknowledged"], bool):
            return False
        pending = entry.get("pending_delivery")
        if pending is not None:
            if not isinstance(pending, dict):
                return False
            if pending.get("kind") not in ("alert", "recovered"):
                return False
            lvl = pending.get("level")
            if isinstance(lvl, bool) or not isinstance(lvl, int) or not (0 <= lvl <= 3):
                return False
        if not entry["active"]:
            return True
        if cls._parse_ts(entry.get("first_seen")) is None:
            return False
        level = entry.get("level", 1)
        if isinstance(level, bool) or not isinstance(level, int) or not (0 <= level <= 3):
            return False
        last_alert = entry.get("last_alert")
        if last_alert is None:
            # No delivered alert yet: only valid while a delivery is
            # pending (level 0), otherwise the entry is inconsistent.
            return level == 0 and pending is not None
        return cls._parse_ts(last_alert) is not None

    def _load(self) -> dict:
        try:
            raw = self.path.read_text(encoding="utf-8")
        except OSError:
            return {}  # first run: no state yet, not a warning
        try:
            state = json.loads(raw)
        except ValueError:
            self.state_warnings.append("alert_state_malformed_treated_as_empty")
            return {}
        if not isinstance(state, dict):
            self.state_warnings.append("alert_state_malformed_treated_as_empty")
            return {}
        clean = {}
        for key, entry in state.items():
            if self._valid_entry(entry):
                clean[key] = entry
            else:
                self.state_warnings.append(
                    f"alert_state_entry_malformed_dropped:{key}")
        if clean != state:
            self.state = clean
            try:
                self._save()
            except OSError:
                pass  # warning already recorded; retry next run
        return clean

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(self.state, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def _level_for_age(self, age: timedelta) -> int:
        if age >= self.escalate_after * 4:
            return 3
        if age >= self.escalate_after:
            return 2
        return 1

    def plan(self, key: str, active: bool, now: datetime) -> dict | None:
        """Decide what to send, without committing delivery state.

        Returns an alert dict to send, or None if suppressed/not
        needed. The only state plan() persists is cancelling a
        pending delivery that no longer applies (an undelivered alert
        for a problem that already resolved, or a pending recovery
        for a problem that came back) — nothing was delivered in
        either case, so there is nothing to lose by recording it.
        """
        entry = self.state.get(key)
        if not active:
            if not entry or not entry.get("active"):
                return None
            if entry.get("level", 1) == 0:
                # Alert never delivered and problem already gone:
                # clear silently instead of sending a lone RECOVERED.
                self.state[key] = {"active": False,
                                   "resolved_at": now.isoformat()}
                self._save()
                return None
            return {"key": key, "level": 0, "kind": "recovered",
                    "first_seen": entry.get("first_seen"),
                    "message": f"RECOVERED: {key}"}
        if not entry or not entry.get("active"):
            return {"key": key, "level": 1, "kind": "alert",
                    "first_seen": now.isoformat(),
                    "message": f"ALERT (level 1): {key}"}
        pending = entry.get("pending_delivery")
        if pending and pending.get("kind") == "recovered":
            # Problem came back before the recovery notice went out:
            # the supervisor still thinks it is alerting, so cancel
            # the pending recovery and fall through to alert logic.
            entry.pop("pending_delivery", None)
            self._save()
            pending = None
        first = self._parse_ts(entry["first_seen"])
        age = now - first
        level = self._level_for_age(age)
        if pending and pending.get("kind") == "alert":
            # Previous delivery failed: retry now, regardless of
            # cooldown or acknowledgment (it was never received).
            level = max(level, pending.get("level", 1))
            return {"key": key, "level": level, "kind": "alert",
                    "first_seen": entry["first_seen"], "retry": True,
                    "message": f"ALERT (level {level}, unresolved for "
                               f"{age.total_seconds() / 60:.0f} min, "
                               f"retrying undelivered alert): {key}"}
        if entry.get("acknowledged") and level <= entry.get("level", 1):
            return None
        last = self._parse_ts(entry.get("last_alert"))
        if level > entry.get("level", 1) or last is None \
                or (now - last) >= self.cooldown:
            return {"key": key, "level": level, "kind": "alert",
                    "first_seen": entry["first_seen"],
                    "message": f"ALERT (level {level}, unresolved for "
                               f"{age.total_seconds() / 60:.0f} min): {key}"}
        return None

    def commit(self, key: str, alert: dict, now: datetime) -> None:
        """Record a successfully delivered alert/recovery notice."""
        if alert["kind"] == "recovered":
            self.state[key] = {"active": False,
                               "resolved_at": now.isoformat()}
        else:
            entry = self.state.get(key) or {}
            self.state[key] = {
                "active": True,
                "first_seen": alert.get("first_seen") or entry.get(
                    "first_seen") or now.isoformat(),
                "last_alert": now.isoformat(),
                "level": alert["level"],
                "acknowledged": bool(entry.get("acknowledged", False)),
            }
            if entry.get("acknowledged_at"):
                self.state[key]["acknowledged_at"] = entry["acknowledged_at"]
        self._save()

    def mark_delivery_failed(self, key: str, alert: dict, now: datetime,
                             error_kind: str = "") -> None:
        """Record a failed delivery as pending; last_alert/level (the
        delivered state cooldown runs from) are NOT advanced, so the
        next run retries instead of suppressing an unreceived alert."""
        entry = self.state.get(key)
        if not entry or not entry.get("active"):
            entry = {"active": True,
                     "first_seen": alert.get("first_seen") or now.isoformat(),
                     "last_alert": None, "level": 0, "acknowledged": False}
        previous = entry.get("pending_delivery") or {}
        entry["pending_delivery"] = {
            "kind": alert["kind"], "level": alert["level"],
            "first_attempt_at": previous.get("first_attempt_at",
                                             now.isoformat()),
            "last_attempt_at": now.isoformat(),
            "attempts": int(previous.get("attempts", 0)) + 1,
            "error": str(error_kind),
        }
        self.state[key] = entry
        self._save()

    def observe(self, key: str, active: bool, now: datetime) -> dict | None:
        """Legacy one-shot form: plan + commit immediately.

        Only for callers that send unconditionally right after (demo,
        unit tests). Anything that can fail to deliver must use
        plan()/commit()/mark_delivery_failed() instead.
        """
        alert = self.plan(key, active, now)
        if alert:
            self.commit(key, alert, now)
        return alert

    def acknowledge(self, key: str, now: datetime) -> bool:
        entry = self.state.get(key)
        if not entry or not entry.get("active"):
            return False
        entry["acknowledged"] = True
        entry["acknowledged_at"] = now.isoformat()
        self._save()
        return True


def format_alert(health: Health, *, bot_label: str, now: datetime) -> str:
    lines = [f"[{health.status.upper()}] {bot_label} health check "
             f"{now.astimezone(timezone.utc).isoformat()}"]
    lines += [f"- {r}" for r in health.reasons] or ["- all checks passed"]
    return redact("\n".join(lines))


# ------------------------------------------------------------ log rotation
def rotate_logs(log_path, *, max_bytes: int, keep: int, retention_days: int,
                now: datetime | None = None, compress: bool = True) -> dict:
    """Size-based rotation + age/count retention. Returns what happened."""
    now = now or datetime.now(timezone.utc)
    p = Path(log_path)
    result = {"rotated": False, "pruned": []}
    if p.exists() and p.stat().st_size >= max_bytes:
        stamp = now.strftime("%Y%m%dT%H%M%S")
        dest = p.with_name(f"{p.name}.{stamp}")
        if compress:
            with open(p, "rb") as src, gzip.open(str(dest) + ".gz", "wb") as dst:
                shutil.copyfileobj(src, dst)
            p.unlink()
        else:
            p.replace(dest)
        p.touch()
        result["rotated"] = True
    rotated = sorted(p.parent.glob(p.name + ".*")) if p.parent.exists() else []
    cutoff = now.timestamp() - retention_days * 86400
    for f in rotated:
        if f.stat().st_mtime < cutoff:
            f.unlink()
            result["pruned"].append(f.name)
    rotated = [f for f in sorted(p.parent.glob(p.name + ".*"))] if p.parent.exists() else []
    while len(rotated) > keep:
        oldest = rotated.pop(0)
        oldest.unlink()
        result["pruned"].append(oldest.name)
    return result


# ------------------------------------------------------------ backup/restore
# Secret-shaped names never ride into a backup, in any directory:
# .env and every .env.* variant (.env.production, ...), credential /
# secret files, private keys, netrc, token files. Matching is on each
# path component, case-insensitively, so credentials/config.json is
# excluded too. (.env.example is excluded as well — safe by default;
# templates belong in version control, not in a data backup.)
EXCLUDE_COMPONENT_PATTERNS = (
    ".env", ".env.*", ".envrc", "token.txt", "*token*.txt",
    "credentials", "credentials.*", "*credentials*",
    "credential", "credential.*",
    "secrets", "secrets.*", "secret.*",
    ".netrc", "id_rsa*", "id_ed25519*", "id_ecdsa*", "id_dsa*",
)
EXCLUDE_SUFFIXES = (".key", ".pem", ".p12", ".pfx")


def _is_secret_relpath(rel: str) -> bool:
    parts = PurePosixPath(rel).parts
    for part in parts:
        low = part.lower()
        if any(fnmatch.fnmatch(low, pat) for pat in EXCLUDE_COMPONENT_PATTERNS):
            return True
    return bool(parts) and parts[-1].lower().endswith(EXCLUDE_SUFFIXES)


def _is_safe_relpath(rel) -> bool:
    """True only for a plain relative path inside the target: no
    absolute paths, no drive/UNC forms, no backslashes, no empty,
    '.' or '..' components."""
    if not isinstance(rel, str) or not rel or "\\" in rel:
        return False
    if rel.startswith("/") or re.match(r"^[A-Za-z]:", rel):
        return False
    parts = PurePosixPath(rel).parts
    if not parts or PurePosixPath(rel).is_absolute():
        return False
    return all(part not in ("", ".", "..") for part in parts)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def create_backup(source_dir, dest_zip, *, now: datetime | None = None) -> dict:
    """Zip source_dir with a SHA-256 manifest. Secret-shaped files are
    excluded, symlinks are refused (never followed out of the source
    tree), and any included file containing a token-shaped string —
    bare or in Bot API URL form — aborts the backup."""
    src, dest = Path(source_dir), Path(dest_zip)
    if not src.is_dir():
        raise FileNotFoundError(f"backup source is not a directory: {src}")
    src_resolved = src.resolve()
    dest_resolved = dest.resolve()
    now = now or datetime.now(timezone.utc)
    files = []
    for root, dirnames, filenames in os.walk(src, followlinks=False):
        root_path = Path(root)
        for name in list(dirnames):
            if (root_path / name).is_symlink():
                rel = (root_path / name).relative_to(src).as_posix()
                raise ValueError(
                    f"symlink in backup source refused: {rel}; "
                    "back up the real directory explicitly")
        for name in sorted(filenames):
            f = root_path / name
            rel = f.relative_to(src).as_posix()
            if f.is_symlink():
                raise ValueError(
                    f"symlink in backup source refused: {rel}; "
                    "symlinks are never followed into a backup")
            if _is_secret_relpath(rel):
                continue
            if f.resolve() == dest_resolved:
                continue  # never back up the archive into itself
            if not f.resolve().is_relative_to(src_resolved):
                raise ValueError(f"file escapes backup source: {rel}")
            if not stat.S_ISREG(f.stat().st_mode):
                raise ValueError(f"non-regular file in backup source: {rel}")
            data = f.read_bytes()
            if TOKEN_SHAPE.search(data.decode("utf-8", errors="ignore")):
                raise ValueError(
                    f"token-shaped value found in {rel}; backup aborted")
            files.append((rel, data))
    files.sort(key=lambda item: item[0])
    manifest = {"created_at": now.astimezone(timezone.utc).isoformat(),
                "file_count": len(files),
                "files": {rel: {"sha256": _sha256(data), "bytes": len(data)}
                          for rel, data in files}}
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        for rel, data in files:
            z.writestr(rel, data)
        z.writestr("MANIFEST.json", json.dumps(manifest, indent=2))
    manifest["archive"] = str(dest)
    manifest["archive_sha256"] = _sha256(dest.read_bytes())
    manifest["archive_bytes"] = dest.stat().st_size
    return manifest


def verify_backup(zip_path) -> dict:
    """Verify every file in the archive against its manifest checksum.

    Also rejects unsafe entry paths (absolute, '..', backslash) in the
    manifest or the archive itself, duplicate entries, and malformed
    manifest structure. Note: checksums detect corruption, not
    tampering — an attacker who can rewrite a file can rewrite its
    manifest hash too. Signing/HMAC is the upgrade path (runbook).
    """
    result = {"ok": False, "checked": 0, "mismatches": [], "missing": []}
    try:
        with zipfile.ZipFile(zip_path) as z:
            bad_crc = z.testzip()  # CRC check over every entry
            if bad_crc is not None:
                result["mismatches"].append(f"crc:{bad_crc}")
            manifest = json.loads(z.read("MANIFEST.json"))
            if not isinstance(manifest, dict) \
                    or not isinstance(manifest.get("files"), dict):
                result["mismatches"].append("manifest_malformed")
                return result
            names = z.namelist()
            if len(names) != len(set(names)):
                result["mismatches"].append("duplicate_archive_entries")
            name_set = set(names)
            for name in names:
                if name != "MANIFEST.json" and not _is_safe_relpath(name):
                    result["mismatches"].append(f"unsafe_path:{name}")
            for extra in sorted(name_set - set(manifest["files"])
                                - {"MANIFEST.json"}):
                result["mismatches"].append(f"unexpected_file:{extra}")
            for rel, meta in manifest["files"].items():
                if not _is_safe_relpath(rel) or rel == "MANIFEST.json":
                    result["mismatches"].append(f"unsafe_path:{rel}")
                    continue
                if not isinstance(meta, dict) \
                        or not isinstance(meta.get("sha256"), str):
                    result["mismatches"].append(f"manifest_entry_malformed:{rel}")
                    continue
                if rel not in name_set:
                    result["missing"].append(rel)
                    continue
                result["checked"] += 1
                if _sha256(z.read(rel)) != meta["sha256"]:
                    result["mismatches"].append(rel)
    except (OSError, KeyError, ValueError, zipfile.BadZipFile) as exc:
        result["error"] = type(exc).__name__
        return result
    result["ok"] = not result["mismatches"] and not result["missing"]
    return result


def restore_backup(zip_path, target_dir, *, overwrite: bool = False) -> dict:
    """Verify checksums first, then restore. Refuses path traversal
    (including prefix-sibling escapes) and, unless overwrite=True,
    refuses to clobber existing files. All destinations are
    preflighted before any file is written, so a refusal never
    leaves a partial restore behind."""
    check = verify_backup(zip_path)
    if not check["ok"]:
        raise ValueError(f"backup verification failed: {check}")
    target = Path(target_dir)
    target.mkdir(parents=True, exist_ok=True)
    target_resolved = target.resolve()
    with zipfile.ZipFile(zip_path) as z:
        manifest = json.loads(z.read("MANIFEST.json"))
        # Preflight every destination before writing anything.
        planned = []
        for rel in manifest["files"]:
            if not _is_safe_relpath(rel):
                raise ValueError(f"path traversal in archive: {rel}")
            dest = target_resolved.joinpath(*PurePosixPath(rel).parts)
            # Containment with a real path boundary (is_relative_to),
            # resolving any symlinked components already in the target
            # so a planted symlink cannot redirect the write outside.
            if not dest.resolve().is_relative_to(target_resolved) \
                    or dest.resolve() == target_resolved:
                raise ValueError(f"path traversal in archive: {rel}")
            if dest.is_symlink():
                raise ValueError(
                    f"refusing to restore through symlink: {rel}")
            if dest.is_dir() and not dest.is_symlink():
                raise IsADirectoryError(f"restore destination is a directory: {rel}")
            if dest.exists() and not overwrite:
                raise FileExistsError(
                    f"refusing to overwrite {rel} (pass overwrite=True)")
            planned.append((rel, dest))
        restored = []
        for rel, dest in planned:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(z.read(rel))
            restored.append(rel)
    # Post-restore verification against the manifest.
    bad = [rel for rel, dest in planned
           if _sha256(dest.read_bytes()) != manifest["files"][rel]["sha256"]]
    return {"restored": restored, "count": len(restored),
            "post_restore_mismatches": bad, "ok": not bad}


def backup_age_hours(backup_dir, *, now: datetime | None = None) -> float | None:
    now = now or datetime.now(timezone.utc)
    zips = list(Path(backup_dir).glob("*.zip")) if Path(backup_dir).exists() else []
    if not zips:
        return None
    newest = max(z.stat().st_mtime for z in zips)
    return max(0.0, (now.timestamp() - newest) / 3600)


# ------------------------------------------------------------ weekly report
def weekly_report(events: list[dict], *, bot_label: str, week_of: str) -> str:
    """Build the weekly status report from recorded ops events.

    events: [{type: scheduled_sent|scheduled_missed|incident|change|
              backup|decision_needed, job?, date, detail}] — counts only
    from what was recorded; nothing is invented.
    """
    sent = [e for e in events if e.get("type") == "scheduled_sent"]
    missed = [e for e in events if e.get("type") == "scheduled_missed"]
    incidents = [e for e in events if e.get("type") == "incident"]
    changes = [e for e in events if e.get("type") == "change"]
    backups = [e for e in events if e.get("type") == "backup"]
    decisions = [e for e in events if e.get("type") == "decision_needed"]
    lines = [f"**Subject:** Weekly status — {bot_label} — week of {week_of}", "",
             "**Summary**",
             f"{len(sent)} scheduled sends recorded, {len(missed)} missed, "
             f"{len(incidents)} incident(s).", "",
             "**What ran**",
             f"- Scheduled messages sent as recorded: {len(sent)}"]
    for e in missed:
        lines.append(f"- MISSED {e.get('job', '?')} on {e.get('date', '?')}: {e.get('detail', '')}")
    lines.append(f"- Changes made: {len(changes)}" +
                 ("".join(f"\n  - {c.get('date', '?')}: {c.get('detail', '')}" for c in changes)
                  if changes else " (none)"))
    lines.append("- Backup: " + (f"latest {max(b.get('date', '') for b in backups)}"
                                  if backups else "NO BACKUP RECORDED — action needed"))
    lines += ["", "**Issues and incidents**"]
    lines += [f"- {i.get('date', '?')}: {i.get('detail', '')}" for i in incidents] \
        or ["- No incidents recorded this week."]
    lines += ["", "**Needs your decision**"]
    lines += [f"- {d.get('detail', '')}" for d in decisions] or ["- Nothing needed this week."]
    return redact("\n".join(lines)) + "\n"
