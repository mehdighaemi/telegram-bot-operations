# SOP — Telegram Bot Operations (one page)

**Purpose:** a private assistant bot is watched, not just installed:
heartbeat + health checker detect stale/missed/duplicate jobs, alerts
escalate until acknowledged, backups are checksum-verified and
restore-drilled. Anonymized case study; monitoring code is mock-tested
and ready to deploy, not claimed live. Full detail:
`docs/ops-runbook.md`, `docs/incident-playbook.md`.

## Daily (2 min)
1. Confirm the nightly digest arrived; a missing digest is a signal.
2. Confirm scheduled messages were copied to the supervisor.
3. Acknowledge any health alert; note it in the weekly report.

## Weekly (15 min)
1. Send the weekly status report (`docs/weekly-report-template.md`).
2. Check backup age and log rotation; prune per retention.
3. Review alert/cooldown history: repeated alerts = fix the cause.

## When something breaks
| Symptom | Likely cause | Action |
|---|---|---|
| Stale-heartbeat alert | Bot process/host down or polling stuck | Check host + process; restart per runbook; watch for recovery notice |
| Missed-schedule alert | Scheduler/host clock issue | Check cron/systemd timer + timezone; do not backfill sends blindly |
| 401 from Bot API | Token revoked/rotated | Rotate token in secret store only; never paste into config/chat |
| 429s | Rate limit | Client honours Retry-After; check for send loops |
| Backup verify fails | Corruption or tampering | Do not restore blindly; follow runbook backup/restore + abort conditions |

## Rules that must not be "simplified" away
- Exactly the allowlisted users are acted on; adding a user is a
  deliberate config change + verification.
- Token only in an environment variable / secret store; backups
  exclude credentials and refuse symlinks/traversal.
- Every outgoing message is copied to the supervisor.
- Monthly restore drill; a backup never drilled is not a backup.
- Ops-code changes ship with a test run attached
  (`python3 -m tests.run_all`, `python3 verify_package.py`).

## Escalation
Operator → incident playbook (symptom → diagnosis → fix → verify →
escalate); file an incident report from the template for anything
user-visible.
