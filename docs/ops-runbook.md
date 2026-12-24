# Ops Runbook — Small Private Telegram Bot

The working document for operating the bot in `case-study.md`, and the
standard I would run for a client bot of the same shape. Where the
private deployment's current routine differs from the client-ready
standard, both are stated. Companion: `incident-playbook.md`
(symptom → diagnosis → fix), `weekly-report-template.md`,
`incident-report-template.md`.

**Roles.** *Primary user* — receives the scheduled messages.
*Supervisor* — receives a copy of every outgoing message + the nightly
digest. *Operator* — runs the bot, owns this runbook. In the private
deployment operator = supervisor (same person, no independent
oversight). In a client deployment supervisor/client ≠ operator, and
every "notify the supervisor" step below means a real second person.

**Golden rules**

1. Verify sends from evidence (supervisor copy, sent markers), never
   from "the job is scheduled".
2. Silence is information: a missing copy, digest, or heartbeat is a
   symptom, not a non-event.
3. The token never appears in config, backups, logs, alerts, reports,
   or chat. If it might have, rotate it (playbook §7).
4. No schedule/wording/allowlist change without supervisor agreement
   (in the private deployment: record the decision + inform the
   primary user if they are affected).
5. Every incident gets a log entry; escalations get a report the same
   day. Routine self-resolved issues are summarized, not hidden.

## Monitoring layer (this package, ready to deploy)

The live private deployment currently uses passive signals + human
checks. The code in `app/` is the active layer, mock-tested (111/111);
deploy it as follows (≈15 minutes) and verify live before trusting it:

1. Put the real config (from `config.example.json`, real numeric IDs)
   and state directory on the host; set `TELEGRAM_BOT_TOKEN` in the
   host secret store / environment only.
2. Make the bot write `state/heartbeat.json` every poll cycle
   (`app.core.write_heartbeat`) and record sent markers in
   `state/sent-markers.json` (`{job: [iso_timestamp, ...]}`) plus
   last-reply state in `state/last-reply.json`
   (`{"last_reply_at": "<iso timestamp>"}` written on every
   primary-user reply; the checker derives replied-today from it in
   the config timezone, counting only replies inside the
   start-to-follow-up window) — all persisted outside the process.
   Without `--last-reply` wiring the checker cannot tell a correctly
   skipped follow-up from a missed one, so every deployment example
   in this package passes it.
3. Schedule the health checker every 5 minutes (cron or systemd timer,
   examples in `ops/`):
   `python3 -m app.healthcheck --config config.json --heartbeat state/heartbeat.json --markers state/sent-markers.json --last-reply state/last-reply.json --backups backups/ --alert-state state/alerts.json --alert-chat-id <SUPERVISOR_CHAT_ID>`
   Exit codes: 0 ok, 1 warn, 2 critical. Alerts go to the supervisor
   chat as plain text, deduplicated with a 30-minute cooldown,
   escalating to level 2 after 60 minutes unresolved and level 3 after
   4 hours; one recovery notice when healthy again. Acknowledge with
   `AlertManager.acknowledge` (or delete the state entry) to silence
   repeats until the next escalation level. Alert state is committed
   only after a successful send: a failed send is recorded as pending
   delivery and retried on the next checker run regardless of
   cooldown, and a config-invalid result attempts an alert whenever
   chat/token/state are available. Malformed alert or last-reply
   state is surfaced as a warn reason, never a crash.
4. **Live verification (do not skip):** stop the bot process and
   confirm a level-1 alert arrives within one checker interval +
   heartbeat staleness (180 s); restart it and confirm the recovery
   notice; temporarily set a wrong token in a *copy* of the
   environment and confirm the checker reports critical without
   retry-storming Telegram. Only then is alerting "live" — until that
   verification, describe it as installed-but-unverified.

What the checker evaluates (`app/core.py:evaluate_health`): heartbeat
age, Telegram `getMe` reachability/auth, token env var presence (never
its value), missed/late/early (wrong-time)/duplicate scheduled jobs
(15-minute grace; follow-up expected only when the primary user has
not replied, derived from `state/last-reply.json` — a follow-up sent
despite a reply is flagged as an error), and backup age
(warn > 8 days by default). Silence from the checker must mean healthy;
every degraded signal produces an explicit reason.

## Daily checklist (≈3 minutes, three glances)

- **After the scheduled start time** — supervisor copy of the start message arrived?
  Correct wording/date? If missing by 08:15 → playbook §1.
- **After the scheduled follow-up time** — either a primary-user reply exists, or the single
  follow-up was sent and copied. Both or neither → playbook §2.
- **After the nightly digest** — digest arrived, counts look sane, no
  unexplained exceptions. Missing → playbook §3.
- Glance at alerts/incident log: anything unacknowledged?

Client standard: same checks, plus the health checker alerting between
glances; the human check verifies the automation, not replaces it.

## Weekly checklist (≈15 minutes)

- [ ] Allowlist still exactly the two intended users (config diff vs
      last week; any change explained and agreed).
- [ ] Schedule + timezone: next-run times for start / follow-up / digest
      are correct local times (watch DST transitions).
- [ ] Logs: size, rotation working, no token-shaped strings, no
      message content beyond what retention allows.
- [ ] Token storage: still only in secret store/env; who/what has
      access unchanged.
- [ ] Backup: latest archive age ≤ 8 days, `verify` passes; monthly
      restore drill done (below).
- [ ] Disk/host: space, process uptime, pending OS updates.
- [ ] Send the weekly status report (client) or file it (private:
      operator = supervisor, so it is a self-record, not sent).

## Restart procedure

1. Note current time (local + UTC) and which of today's jobs have
   already sent (markers + supervisor copies).
2. Stop the process gracefully; confirm it exited (no zombie poller —
   two pollers on one token cause `getUpdates` conflicts).
3. Start it; confirm heartbeat updates and a test round-trip with the
   supervisor account works.
4. Confirm no duplicate scheduled message was sent on startup; if the
   restart crosses start/follow-up/digest, watch that job specifically.
5. Log the restart (reason, duration, verification) in the incident
   log even if routine.

**Abort conditions — do not restart / stop and escalate instead if:**
the token returns 401 (restart cannot fix auth); the allowlist or
config differs from the agreed version and you don't know why; markers
state is corrupt/missing and a scheduled job is due within the grace
window (risk of duplicate — restore state first or send manually with
supervisor agreement); the same crash has recurred 3+ times in an hour
(crash loop — diagnose, don't bounce); a backup taken before the
change has not been verified.

## Rollback procedure (config / wording / schedule / code change)

1. Before any change: verified backup of config + templates + state
   (`app.backup_restore backup` + `verify`), note the change and the
   agreed wording/schedule in the log.
2. Apply one change at a time; verify with a supervisor test message
   and, for schedule changes, the next-run time.
3. Rollback = restore the pre-change backup (`restore --overwrite`
   only into the real location after verifying checksums), restart per
   above, verify markers so nothing resends, confirm with supervisor.
4. **Abort rollback and escalate if:** checksum verification fails;
   restored state would resend a job already sent today (reconcile
   markers manually first); the "bad" version already sent a wrong
   message to the primary user (a human correction note is needed —
   rollback does not unsend); root cause of the failure is unknown and
   rollback would destroy the evidence (snapshot logs/state first).

## Backup and restore

- **What:** config, message templates, state (markers, last-reply,
  alert state), runbook/templates. **Never** the token (`.env*`,
  credential/secret-shaped files, `*.key`, `*.pem` excluded by code in
  any directory; symlinks are refused, never followed out of the
  source tree; any token-shaped string — bare or in Bot API URL form
  — in any included file aborts the backup).
- **When:** after every configuration change, plus weekly. Keep ≥ 4
  weekly archives; store one copy off-host.
- **How:** `python3 -m app.backup_restore backup --source data/ --dest backups/bot-YYYY-MM-DD.zip`
  then `verify --archive ...` (SHA-256 manifest + CRC + unexpected-file
  + unsafe-path check; restore refuses traversal including
  prefix-sibling escapes and preflights all destinations before
  writing). The health checker warns when the newest backup is
  > 8 days. **Checksum ≠ authenticity:** verification detects
  corruption, not tampering — whoever can rewrite a file in the
  archive can rewrite its manifest hash too. If backups leave your
  control, sign the archive (or HMAC the manifest with a key held
  elsewhere) and verify the signature before restoring.
- **Restore drill (monthly, and after any backup-format change):**
  `python3 -m app.backup_restore drill --source fixtures/sample-data --workdir /tmp/drill`
  proves the mechanism; the real drill restores the latest real backup
  into a scratch directory, verifies checksums, and diffs config/state
  against expectations. Record date + result in the weekly report.
  Executed sample drill: `docs/restore-drill-report.md`.
- **Real restore:** verify first; restore into a scratch dir; inspect;
  only then `--overwrite` into place; restart per procedure; verify
  markers before the next scheduled job.

## Log rotation and retention

- Application logs: rotate at 1 MiB, gzip, keep 14 rotated files,
  prune > 30 days (`app.core.rotate_logs`; host alternative in
  `ops/logrotate.example`). Alert/health-check output follows the same
  retention.
- Logs contain timestamps, job names, statuses, counts — **no message
  content, no token, no raw user IDs beyond role labels** where
  avoidable. Supervisor copies/digests live in Telegram; decide chat
  retention with both users and record it.
- Incident log and weekly reports: keep ≥ 12 months (they are the
  audit trail); they contain no secrets by construction.

## Security and token handling

- Token from @BotFather lives only in the host secret store /
  environment (`TELEGRAM_BOT_TOKEN`); config names the variable only.
  `.env.example` shows the shape; a real `.env` is never committed,
  backed up, or pasted into chat/tickets/screenshots.
- Least access: only the operator can read the secret store; the bot
  account is in no public groups; allowlist enforced in code *and*
  config validation (exactly 2, fixed roles).
- Stranger messages are ignored (not answered, not acted on); a
  sudden volume of them is logged and reviewed weekly.
- Suspected exposure → rotate immediately via @BotFather `/revoke`,
  update the secret store, restart, verify `getMe`, incident report
  same day (playbook §7). Rotation is cheap; uncertainty is not.
- Dependencies: standard library only for the ops layer — nothing to
  supply-chain-audit beyond Python itself. Keep the host patched.

## Escalation — act and notify immediately when

Private deployment: operator = supervisor, so escalation means stop,
record the incident and decision, and inform the primary user promptly
if affected. Client deployment: notify the supervisor/client at once;
never let them discover it from the digest. Escalate when:

- Bot down and one restart does not restore it, or it crash-loops.
- A scheduled message/digest was missed, duplicated, or wrong-time.
- Wrong or duplicate messages reached the primary user.
- Token invalid, revoked, or possibly exposed (401s).
- A non-allowlisted user appears acted on, or the allowlist changed.
- Primary user reports non-receipt and playbook §6 doesn't explain it.
- A fix requires changing wording, schedule, or copy recipients.
- Root cause unknown after initial checks.

Routine self-resolved issues (one restart, verification passed) go in
the incident log and the weekly summary. When in doubt, escalate.

## Incident log entry (minimum fields)

Date/time with timezone; detected by (which check, or user report —
detection lag recorded, not hidden); symptom; impact; timeline; root
cause (or "unknown — under investigation"); action taken; verification
result; follow-up with owner and due date. Use
`incident-report-template.md` for anything sent to a supervisor/client.
