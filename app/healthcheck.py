#!/usr/bin/env python3
"""Health checker CLI — run from cron/systemd timer every few minutes.

Checks: config validity, token present in env, heartbeat freshness,
Telegram getMe reachability, missed/late/early/duplicate scheduled
jobs, backup age. Prints one JSON object; exit 0 ok, 1 warn,
2 critical. With --alert-chat-id, sends the alert (and one recovery
notice) to that chat via the same bot, deduplicated/cooled-down/
escalated by AlertManager state. Alert state is committed only after
a successful send; a failed send is recorded as pending delivery and
retried on the next run regardless of cooldown. A config-invalid
result also attempts an alert when chat/token/state are available.
Plain text only; the token is never printed.

The silence rule is wired to persisted state: pass
--last-reply state/last-reply.json (the bot records the primary
user's last reply there) and the checker derives replied-today from
it in the config timezone, so a correctly skipped follow-up is not
reported missed. --replied-today remains as a manual override.

Example:
  TELEGRAM_BOT_TOKEN=... python3 -m app.healthcheck \
      --config config.json --heartbeat state/heartbeat.json \
      --markers state/sent-markers.json \
      --last-reply state/last-reply.json --backups backups/ \
      --alert-state state/alerts.json --alert-chat-id <SUPERVISOR_CHAT_ID>
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from .core import (AlertManager, Health, backup_age_hours, check_schedules,
                   evaluate_health, format_alert, heartbeat_age_seconds,
                   load_config, load_last_reply_state, redact,
                   replied_today_from_state, token_from_env,
                   validate_config)
from .telegram_client import TelegramClient, TelegramError


def _make_client(args, token, client_factory):
    factory = client_factory or (lambda t: TelegramClient(
        t, base_url=args.telegram_base_url, timeout=args.timeout))
    return factory(token)


def _token_for_alert(cfg) -> str | None:
    """Token for alerting even when the config is invalid: use the
    config's env-var name when it is a valid name, else the default."""
    dep = cfg.get("deployment", {}) if isinstance(cfg, dict) else {}
    name = dep.get("token_env_var") if isinstance(dep, dict) else None
    if not isinstance(name, str) \
            or not re.fullmatch(r"[A-Z][A-Z0-9_]{2,63}", name):
        name = "TELEGRAM_BOT_TOKEN"
    return os.environ.get(name) or None


def _deliver_alert(report, mgr, client, chat_id, *, active, now, text_for):
    """Plan -> send -> commit only on success. On failure the alert
    stays pending delivery and the next run retries it."""
    alert = mgr.plan("health", active, now)
    if not alert:
        return
    text = text_for(alert)
    try:
        client.send_message(chat_id, text)
    except TelegramError as exc:
        mgr.mark_delivery_failed("health", alert, now, exc.kind)
        report["alert_send_failed"] = exc.kind
        report["alert_pending_delivery"] = {
            "level": alert["level"], "kind": alert["kind"],
            "will_retry_next_run": True}
        return
    mgr.commit("health", alert, now)
    report["alert_sent"] = {"level": alert["level"], "kind": alert["kind"]}


def _alert_setup(args, cfg, client_factory, token=None):
    """Return (manager, client) if alerting is fully configured, else
    (None, None). Alerting needs chat id + state path + token."""
    chat_id = getattr(args, "alert_chat_id", None)
    state_path = getattr(args, "alert_state", None)
    if not chat_id or not state_path:
        return None, None
    token = token if token is not None else _token_for_alert(cfg)
    if not token:
        return None, None
    mgr = AlertManager(state_path, cfg if isinstance(cfg, dict) else {})
    return mgr, _make_client(args, token, client_factory)


def run(args, *, now=None, client_factory=None) -> tuple[dict, int]:
    now = now or datetime.now(timezone.utc)
    cfg = load_config(args.config)
    errors = validate_config(cfg, example=getattr(args, "example_config", False))
    if errors:
        reasons = [f"critical:config_invalid:{e}" for e in errors]
        report = {"status": "critical", "reasons": reasons, "checks": {},
                  "checked_at": now.astimezone(timezone.utc).isoformat(),
                  "jobs": []}
        # Config-invalid is exactly when the supervisor most needs an
        # alert: attempt one whenever chat/token/state are available.
        mgr, client = _alert_setup(args, cfg, client_factory)
        if mgr is not None:
            if mgr.state_warnings:
                report["alert_state_warnings"] = mgr.state_warnings
                report["reasons"] += [f"warn:{w}"
                                       for w in mgr.state_warnings]
            health = Health(status="critical", reasons=report["reasons"])
            _deliver_alert(
                report, mgr, client, args.alert_chat_id, active=True,
                now=now,
                text_for=lambda alert: format_alert(
                    health, bot_label=getattr(args, 'bot_label', 'telegram-bot'), now=now))
        elif getattr(args, "alert_chat_id", None) \
                or getattr(args, "alert_state", None):
            report["alert_not_attempted"] = \
                "missing_alert_chat_id_state_or_token"
        return report, 2

    token = token_from_env(cfg)
    telegram_ok = None
    client = None
    if token:
        client = _make_client(args, token, client_factory)
        try:
            client.get_me()
            telegram_ok = True
        except TelegramError:
            telegram_ok = False
    markers = {}
    if getattr(args, "markers", None) and Path(args.markers).exists():
        try:
            markers = json.loads(Path(args.markers).read_text(encoding="utf-8"))
        except ValueError:
            markers = {}
    if not isinstance(markers, dict):
        markers = {}

    # Silence rule wiring: derive replied-today from the persisted
    # last-reply state the bot maintains; --replied-today is only a
    # manual override on top.
    replied_today = bool(getattr(args, "replied_today", False))
    replied_source = "manual_flag" if replied_today else "none"
    last_reply_detail = None
    last_reply_warning = None
    last_reply_path = getattr(args, "last_reply", None)
    if last_reply_path:
        state, warning = load_last_reply_state(last_reply_path)
        if warning:
            last_reply_warning = warning
            last_reply_detail = warning
        else:
            derived, last_reply_detail = replied_today_from_state(
                cfg, state, now)
            if derived and not replied_today:
                replied_today = True
                replied_source = "last_reply_state"
            if last_reply_detail == "last_reply_state_malformed":
                last_reply_warning = last_reply_detail

    jobs = check_schedules(cfg, markers, now, replied_today=replied_today)
    health = evaluate_health(
        cfg, now=now,
        heartbeat_age=heartbeat_age_seconds(args.heartbeat, now=now)
        if getattr(args, "heartbeat", None) else None,
        telegram_ok=telegram_ok, job_results=jobs,
        backup_age_hours=backup_age_hours(args.backups, now=now)
        if getattr(args, "backups", None) else None,
        token_present=bool(token))
    if last_reply_warning:
        health.reasons.append(f"warn:{last_reply_warning}")
        if health.status == "ok":
            health.status = "warn"
    health.checks["replied_today"] = replied_today
    health.checks["replied_today_source"] = replied_source
    if last_reply_detail:
        health.checks["last_reply_detail"] = last_reply_detail

    # Malformed alert state is surfaced as a warn reason (and the
    # entry dropped), never a crash and never silent.
    mgr = None
    if getattr(args, "alert_chat_id", None) \
            and getattr(args, "alert_state", None) and client is not None:
        mgr = AlertManager(args.alert_state, cfg)
        if mgr.state_warnings:
            health.reasons += [f"warn:{w}" for w in mgr.state_warnings]
            if health.status == "ok":
                health.status = "warn"

    report = health.to_dict()
    report["checked_at"] = now.astimezone(timezone.utc).isoformat()
    report["jobs"] = [{"job": j.job, "status": j.status, "detail": j.detail}
                      for j in jobs]
    if mgr is not None and mgr.state_warnings:
        report["alert_state_warnings"] = mgr.state_warnings

    if mgr is not None:
        _deliver_alert(
            report, mgr, client, args.alert_chat_id,
            active=health.status != "ok", now=now,
            text_for=lambda alert: format_alert(
                health, bot_label=getattr(args, 'bot_label', 'telegram-bot'), now=now)
            if alert["kind"] == "alert"
            else f"RECOVERED: {getattr(args, 'bot_label', 'telegram-bot')} health ok")
    elif getattr(args, "alert_chat_id", None) \
            or getattr(args, "alert_state", None):
        if client is None:
            report["alert_not_attempted"] = "missing_token_or_client"
    # Belt and braces: no reason/check value may carry a token.
    report["reasons"] = [redact(r) for r in report["reasons"]]
    return report, {"ok": 0, "warn": 1, "critical": 2}[health.status]


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Telegram bot health check")
    p.add_argument("--config", required=True)
    p.add_argument("--example-config", action="store_true",
                   help="config uses placeholder IDs (config.example.json)")
    p.add_argument("--heartbeat")
    p.add_argument("--markers")
    p.add_argument("--last-reply",
                   help="persisted last-reply state JSON "
                        "(state/last-reply.json); replied-today is "
                        "derived from it in the config timezone")
    p.add_argument("--backups")
    p.add_argument("--replied-today", action="store_true",
                   help="manual override; normally derived from "
                        "--last-reply state")
    p.add_argument("--alert-state")
    p.add_argument("--alert-chat-id", type=int)
    p.add_argument("--bot-label", default="telegram-bot")
    p.add_argument("--telegram-base-url", default="https://api.telegram.org")
    p.add_argument("--timeout", type=float, default=10.0)
    args = p.parse_args(argv)
    report, code = run(args)
    print(json.dumps(report, indent=2))
    return code


if __name__ == "__main__":
    sys.exit(main())
