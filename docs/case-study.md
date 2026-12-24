# Case Study — Private Two-User Assistant Telegram Bot (Anonymized)

## The deployment, in one paragraph

A private Telegram bot that supports one primary user's daily routine. It
sends a start-of-day message at a **scheduled local start time** (exact time not published), checks for incoming
messages **every 1 minute** (polling), sends **one gentle scheduled follow-up** if the primary user has not replied since the start message, and
sends a **nightly activity digest** to the supervisor. Every outgoing
message is copied to the supervisor. Exactly **two users are
allowlisted**: the primary user and the supervisor/operator. No one else
is acted on.

## My role — stated exactly

I set the bot up and I operate it. I also hold the supervisor seat: I
receive the copy of every outgoing message and the nightly digest.
**Operator and supervisor are the same person in this deployment.**
There is no third person and no independent oversight, and this package
does not pretend otherwise. In a client deployment the supervisor/client
is normally a separate person from the operator; the runbook, templates,
and monitoring code here are written for that shape as well, and each
document says which parts are this deployment's current routine and
which are the client-ready standard.

## Honest status

- A **private/personal project, not work for a paying client**, and a
  recent one: early daily operation, not a long track record. I do not
  present it as months of proven running.
- **No claims about scale, uptime percentages, revenue, or user
  outcomes** — none were measured for publication. Timings in this
  package describe configuration (1-minute checks, scheduled start/follow-up), not measured performance.
- Stack, at the level I can state without identifying the deployment:
  Telegram Bot API, polling-based message checks, scheduled jobs pinned
  to local time, minimal configuration/templates/logs, built and
  maintained with AI tooling. Host and runtime specifics are not
  published; the runbook is host-agnostic with placeholders.
- Anonymized: no names, no bot name, no user or chat IDs, no message
  content, no exact digest time. The demo video is an animated
  explainer with synthetic narration, **not a live recording**, with no
  real user data.
- **Monitoring, precisely:** the live private deployment currently
  relies on *passive* signals — a missing supervisor copy or digest,
  found at the next human check. This package adds the
  implementable monitoring layer that was previously only described:
  a health checker, heartbeat freshness, missed-schedule detection,
  alert escalation, and checksum-verified backup/restore, all
  **executed against a mock Telegram API (111/111 tests)**. That code is
  ready to deploy; it is **not claimed to be running live** against
  this deployment yet. Deploying it (cron/systemd timer + alert chat)
  is a ~15-minute step in the runbook, and live verification is part
  of that step.

## Design decisions and why

| Decision | Why | Trade-off accepted |
|---|---|---|
| **Allowlist of exactly 2 users** | A private assistant bot has no public surface; strangers are ignored, not engaged. Config validation rejects any other size/roles. | Adding a user is a deliberate config change + verification, never a runtime toggle. |
| **Supervisor copy of every outgoing message** | The supervisor sees exactly what was sent, when — "sent" is evidence, not an assumption. A missing copy is itself a failure signal. | Doubles message volume to the supervisor; agreed with both users in advance (config enforces the consent flag). |
| **Nightly activity digest** | One scannable summary instead of watching the bot all day; exceptions surface within a day at worst. | Detection lag for non-urgent issues; mitigated by the daily check and (once deployed) active alerting. |
| **Silence follow-up, exactly once** | A gentle nudge if there is no reply in the start-to-follow-up window. Silence means "no reply yet", never a conclusion about the user — they may be working offline. Only a primary-user reply resets the check; supervisor messages do not. | A follow-up can occasionally arrive when the user was simply busy; wording stays gentle and it never repeats. |
| **1-minute polling checks** | Fast response feel for a two-user bot without webhook infrastructure (public URL, TLS, secret path). | Polling is not instant and wastes calls at scale — irrelevant at two users, wrong shape for a public bot. |
| **State persisted outside the process** (last-reply date, sent markers) | A restart must never resend the start message or the follow-up. Sent markers are also what missed/duplicate detection reads. | One more thing to back up — covered by the backup set. |
| **Token only in host secret store / environment** | Config files get copied, backed up, and shared; tokens must not ride along. Config names only the env var; backups exclude `.env*`/credential-shaped files/`*.key`, refuse symlinks, and abort if a token-shaped string (bare or Bot API URL form) appears in any included file. | Slightly more setup than pasting a token into a file. Worth it. |
| **Plain-text alerts, no parse mode** | Error text can never break message formatting or inject markup into an alert. | Alerts are unstyled. Reliability beats styling at 3 a.m. |
| **Human checks + passive signals first, automation second** | For two users, a daily human glance at the copy trail caught real issues (including a missed morning follow-up, found because the mechanism only reacted to incoming messages and had no instruction for silence). | Detection depends on the human routine until the health checker is deployed — stated plainly, with the fix shipped and tested in this package. |

## Failure lessons baked into the runbook

1. **"Sent" ≠ "seen", and "configured" ≠ "executed".** A scheduled job
   existing is not proof it ran; only the supervisor copy / sent marker
   is. The health checker therefore verifies markers, not schedules.
2. **Silence needs an explicit mechanism.** A bot that only reacts to
   incoming messages will never notice the absence of a reply. The
   scheduled follow-up and missed-job detection exist because of this.
3. **A restart is a change.** Without persisted markers, restarting
   after the start time can duplicate the start message. Restart/rollback in
   the runbook includes marker checks and abort conditions.
4. **Backups you have not restored are a hope, not a backup.** Hence
   checksum manifest + monthly restore drill, executed here on sample
   data with a corruption-detection test.
5. **401 is not retryable.** A revoked/wrong token needs a human and
   BotFather, not a retry loop. The client retries 429 (honoring
   Retry-After) and 5xx/network with backoff + jitter, never other 4xx.

## What you can and cannot inspect

You can inspect: the decision quality (`case-study.md`), the procedures
(`ops-runbook.md`, `incident-playbook.md`), the working code
(`app/` — health checker, alert escalation, backup/restore, Telegram
client with safe retries), the executed evidence (`test-report.md`,
`docs/restore-drill-report.md`), the configuration shape
(`config.example.json`, validated by the same code the tests run), the
report templates with labeled fictional examples, the diagram, and the
demo. You cannot inspect, by design: the live bot, real messages, or
real logs. Documented behavior of the live deployment is a claim, not
proof; the code and its mock tests are proof of the mechanism, not of
the live deployment.
