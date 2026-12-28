# Telegram Bot Operations — a bot that is watched, not just installed

![Cover](docs/cover.png)

**▶ [Watch the narrated demo](docs/demo.mp4)** — animated explainer with synthetic English voice-over and burned captions (not a screen recording, not a client result).

**A bot that is watched, not just installed.** An anonymized case study
of a private two-user assistant Telegram bot I set up and operate for
two authorized users — one primary user, and me. **I hold both
remaining roles: I am the operator who runs the bot and the supervisor
who receives a copy of every outgoing message and the nightly digest.
There is no third person and no independent oversight in this
deployment.** The bot sends an scheduled start-of-day message, checks
incoming messages every 1 minute, follows up gently at a scheduled time if there
is no reply, and reports nightly. This package shows how it is run —
and ships the implementable monitoring layer (health checker,
heartbeat, missed-schedule detection, alert escalation,
checksum-verified backup/restore) as tested code, not just prose.

![Architecture](docs/architecture.png)

| | |
|---|---|
| **What this is** | Anonymized case study (`docs/case-study.md`) + operations package: runbook with daily/weekly checklists, restart/rollback with abort conditions (`docs/ops-runbook.md`), incident playbook symptom→diagnosis→fix (`docs/incident-playbook.md`), weekly status + incident report templates with labeled fictional examples, placeholder config (`config.example.json`, exactly 2 allowlisted users, token only as an env-var name), cron/systemd/logrotate examples (`ops/`), architecture diagram, cover, and a narrated animated demo (`docs/demo.mp4`, English synthetic voice-over, burned captions + `demo.srt`/`demo.vtt` (WebVTT), −14 LUFS). |
| **Evidence (executed)** | **111/111 local tests pass** against a contract-faithful Telegram Bot API double with failure injection — 76 unit, 17 integration, 18 failure-mode (`test-report.md`, regenerated on every run). Covered: config validation (exactly-2 allowlist, roles, consent flags, token-in-config rejection), silence rule (only primary-user replies in the start-to-follow-up window count), missed/late/early/duplicate schedule detection, heartbeat staleness/clock-skew, health evaluation, alert dedupe/cooldown/escalation levels 1→2→3 + acknowledgment + recovery notice, log rotation/retention, backup/restore with SHA-256 manifest, Telegram client retries (429 + Retry-After honored, 5xx/network backoff+jitter, 401/other-4xx never retried, malformed/timeout handling), health-checker CLI end-to-end (healthy → alert → cooldown suppression → recovery), plus audit regressions: prefix-sibling restore traversal, token redaction/backup-abort in Bot API URL form, `.env*`/credential exclusion and symlink refusal in backups, silence rule derived from persisted last-reply state in the deployed checker shape (reply recorded → no missed-follow-up alert; no reply → alert), failed alert send retried next run instead of cooldown-swallowed, malformed alert state handled, config-invalid alert attempt. **Restore drill executed** on the shipped sample data: 8 files backed up, checksum-verified, restored with 0 mismatches, corrupted copy detected (`docs/restore-drill-report.md`). |
| **Verification status** | A private/personal project, **not work for a paying client**, and a recent one — early daily operation, not a long track record. **No scale, uptime, revenue, or outcome claims**; timings describe configuration, not measured performance. The live deployment currently relies on passive signals (missing supervisor copy/digest found at the next human check); the monitoring code here is **contract-tested and ready to deploy, not claimed to be running live** — deploying it and live-verifying alerts is the explicit first step in the runbook. Live Telegram was not tested (no real token used). Anonymized: no names, bot name, user/chat IDs, or message content. The demo is an animated explainer, not a live recording. |
| **Paid trial** | I deploy this ops layer on your bot: real config + allowlist, token into your secret store, heartbeat + sent markers, health checker on a 5-minute timer alerting your supervisor chat, backup job + first restore drill — then we live-verify together (stop the bot, watch the alert; restart, watch the recovery) and you receive the first weekly status report in the format shown here. |

## How it works

```
scheduled start ──► copy to supervisor ──► 1-min polls ──► reply before follow-up?
                                                      │ no          │ yes
                                              one gentle follow-up  (skip)
Nightly digest ──► supervisor        Heartbeat every poll cycle
Health checker (5 min): heartbeat age · getMe · token env present ·
  missed/late/early/duplicate jobs (15-min grace) · backup age
  └─► alert (dedupe, 30-min cooldown, L2 at 60 min, L3 at 4 h)
      └─► recovery notice when healthy again
Backup: SHA-256 manifest zip, token excluded, monthly restore drill
```

| Component | File | Role |
|---|---|---|
| Core ops logic | `app/core.py` | Config validation, allowlist, silence rule, heartbeat, missed-schedule detection, health evaluation, alert escalation, log rotation/retention, checksum backup/restore, weekly-report generator (stdlib only) |
| Telegram client | `app/telegram_client.py` | Bot API `getMe`/`getUpdates`/`sendMessage`, backoff + full jitter, Retry-After, 4xx (except 429) never retried, token redacted from errors, plain-text sends |
| Health checker CLI | `app/healthcheck.py` | Cron/systemd-ready; JSON report; exit 0/1/2; optional supervisor-chat alerts with escalation state |
| Backup/restore CLI | `app/backup_restore.py` | `backup` / `verify` / `restore` / `drill`; refuses traversal (incl. prefix-sibling) + unspecified overwrites, preflights before writing |
| Contract-double Bot API | `app/contract doubles.py` | Failure injection (500/429/401/malformed/slow) for tests and demo |
| Demo | `app/run_demo.py` | Healthy → stale heartbeat + missed follow-up → alert/cooldown/escalation → recovery → restore drill |

```bash
python3 -m app.run_demo        # contract double API demo, no token needed
python3 -m tests.run_all       # 111 tests + restore drill + reports
python3 verify_package.py      # static hygiene/anonymization checks
python3 -m app.backup_restore drill --source fixtures/sample-data --workdir /tmp/drill
TELEGRAM_BOT_TOKEN=... python3 -m app.healthcheck --config config.json \
  --heartbeat state/heartbeat.json --markers state/sent-markers.json --last-reply state/last-reply.json \
  --backups backups/ --alert-state state/alerts.json \
  --alert-chat-id <SUPERVISOR_CHAT_ID>
```

## Key operating rules (full text in the runbook)

- **Exactly two allowlisted users**, enforced in config validation;
  strangers are ignored, never engaged. Supervisor copy + nightly
  digest are on, and agreed with both users (config enforces the
  consent flag).
- **Silence means "no reply yet"**, never a conclusion about the user.
  Only a primary-user message in the start-to-follow-up window resets the
  follow-up; supervisor messages do not. A follow-up sent despite a
  reply is flagged as an error by the checker.
- **State persists outside the process** (sent markers, last-reply,
  alert state), so a restart cannot resend a scheduled message. The
  health checker derives replied-today from `state/last-reply.json`
  (wired in every deployment example), so a correctly skipped
  follow-up is never reported missed; alert state is committed only
  after a successful send, with failed deliveries retried next run.
  Restart/rollback have explicit abort conditions (401, unknown
  allowlist change, corrupt markers near a due job, crash loop,
  unverified backup, checksum failure, already-sent wrong message).
- **Token handling:** only in the host secret store / environment;
  config names the variable (`TELEGRAM_BOT_TOKEN`) and nothing else;
  backups exclude `.env*`/credential-shaped files/`*.key`/`*.pem`,
  refuse symlinks, and abort if any included file contains a
  token-shaped string (bare or in Bot API URL form); alerts/logs/
  reports never contain it; suspected exposure → rotate via
  @BotFather immediately.
- **Logs:** rotate at 1 MiB, gzip, keep 14, prune after 30 days
  (`app.core.rotate_logs` or `ops/logrotate.example`); no message
  content or token in logs.
- **Escalation:** missed/duplicated/wrong-time scheduled messages,
  token problems, allowlist anomalies, unknown root cause — act and
  notify the same day (client shape), never let the supervisor
  discover it from the digest. In this private deployment that means
  record it and inform the primary user if affected, since
  operator = supervisor.

## Configuration

Copy `config.example.json` (placeholders) to `config.json` with real
numeric user IDs, your IANA timezone, and schedule; copy `.env.example`
into your secret store. Monitoring defaults: heartbeat stale > 180 s,
schedule grace 15 min, alert cooldown 30 min, escalation at 60 min
(level 3 at 4 h), backup-age warning > 8 days. Validate any config
with the same code the tests run:
`python3 -c "import json;from app.core import validate_config;print(validate_config(json.load(open('config.json'))))"`
(empty list = valid).

## Live activation checklist (deploying the ops layer on a client bot)

1. Create the real config from `config.example.json`: exactly the
   allowlisted users with roles; token only as an environment variable
   in the client's secret store — never in config, chat, or backups.
2. Wire heartbeat + sent markers + last-reply state paths; confirm the
   bot writes them on every poll cycle.
3. Install the health checker on a 5-minute cron/systemd timer
   (`ops/` examples) alerting the supervisor chat; set timezone
   explicitly and confirm scheduled-job windows.
4. Run the first backup + restore drill on the client's data shape;
   verify checksums and that credentials are excluded.
5. Live-verify together: stop the bot → expect a stale-heartbeat alert;
   restart → expect the recovery notice; miss a scheduled job in a
   test window → expect the missed-schedule alert.
6. Only then describe monitoring as live, and start the weekly status
   report (`docs/weekly-report-template.md`).

## Limitations — live vs contract double, stated plainly

- **Contract-tested, not live-proven.** Health checking, escalation,
  retries, and backup/restore are tested against a local contract double Bot
  API. Real Telegram behavior (rate limits at your volume, delivery
  semantics, host scheduler quirks) is verified in the deployment
  step, which includes deliberately stopping the bot to watch an
  alert fire and recover.
- **The bot itself is not in this package** — by design (it would
  identify a private deployment). What ships is the operations layer
  around it plus the case study; integrating heartbeat/markers into
  an existing bot is small, specified work (runbook), not zero work.
- **Polling shape:** right for two users, wrong for a public bot.
  Webhook + database-backed state is the scale-up path; nothing here
  claims scale.
- **Detection lag today:** until the checker is deployed and
  live-verified, detection depends on the daily human glances and
  the copy/digest trail. That is the current routine, stated rather
  than dressed up as automation.
- The demo video is an animated explainer with synthetic narration —
  not a screen recording and not a client result. Its narration cites
  the current 111-test count, matching `test-report.md`.
- **Checksum ≠ authenticity.** Backup verification detects
  corruption, not tampering (a rewritten file can carry a rewritten
  manifest hash). Signing/HMAC is the upgrade path if archives leave
  your control (runbook, Backup and restore).

## Roadmap

1. Deploy + live-verify the health checker on the private deployment
   (alert/recovery drill), then describe it as live only with that
   evidence.
2. Dead-man's-switch external ping (checker itself monitored) for
   client deployments where the host is a single point of failure.
3. Webhook variant + database state if a client bot outgrows polling
   and file markers.

## Files

| Path | Contents |
|---|---|
| `docs/case-study.md` | Deployment, exact roles, decisions and trade-offs, lessons |
| `docs/ops-runbook.md` | Daily/weekly checklists, monitoring deploy, restart/rollback + abort conditions, backup/restore, log retention, token security, escalation |
| `docs/sop-one-page.md` | One-page SOP: daily/weekly routine, breakage table, non-negotiable rules |
| `docs/loom-script-90s.md` | 90-second Loom demo script (to be recorded; no recording yet) |
| `prompt-log.md` | Asset provenance + SHA-256 |
| `docs/incident-playbook.md` | 10 scenarios: symptom → diagnosis → fix → verify → escalate |
| `docs/weekly-report-template.md` / `incident-report-template.md` | Templates + labeled fictional examples |
| `docs/restore-drill-report.md` / `.json` | Executed drill evidence |
| `docs/architecture.png` / `.svg`, `docs/cover.png` | Diagram + cover |
| `docs/demo.mp4` / `demo.srt` / `demo.vtt` / `demo-script.md` | Narrated animated demo + captions + script |
| `docs/build_assets.py` | Regenerates diagram + cover (`--video` also rebuilds the demo; needs Pillow, ffmpeg and a TTS CLI via `TTS_CLI`) |
| `.gitignore` / `.github/workflows/tests.yml` | Secret/state exclusions + CI test workflow (not yet run on GitHub) |
| `app/` | Core ops logic, Telegram client, health checker, backup/restore, contract double API, demo |
| `ops/` | crontab, systemd service+timer, logrotate examples |
| `tests/` | Unit / integration / failure suites + report generator |
| `test-report.md` / `.json` | Executed test results with numbers |
| `verify_package.py` | Static package verification |
| `config.example.json`, `.env.example` | Placeholder config (2 users, token env var only) |
| `fixtures/sample-data/` | Fictional data for the restore drill |
