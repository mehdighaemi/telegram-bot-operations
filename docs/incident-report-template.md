# Incident Report — Template

What a client or supervisor receives when something goes wrong: what
happened, who was affected, what was done, how the fix was verified,
and what changes so it does not happen again. Send the same day for
anything on the runbook's escalation list; routine self-resolved
issues can be summarized in the weekly report. In the private
deployment the operator is also the supervisor, so incidents are
logged and the primary user is informed if affected; this template
and example are the client-shaped standard.

**Rules:** facts first, cause second (confirmed vs "unknown — under
investigation"); times carry a timezone and separate start /
detection / resolution (detection lag is information, not
embarrassment); impact is specific (which messages, who saw what);
verification is evidence, not "should be fixed"; no secrets, raw IDs,
or message content beyond what the recipient already legitimately
sees; follow-up has an owner and a date.

---

## Template (copy and fill in)

**Subject:** Incident report — `<bot name>` — `<short symptom>` — `<YYYY-MM-DD>`

Hi `<name>`,

**Summary**
`<Two or three sentences: what happened, impact, current status.>`

**Impact**

- Affected: `<who>`
- Messages: `<missed / delayed / duplicated / wrong-time, with times; or "no messages affected">`
- Duration: `<start to verified resolution>`
- Data/security: `<none / precise description>`

**Timeline** (all times `<timezone>`)

- `<HH:MM>` — `<started / first symptom>`
- `<HH:MM>` — `<detected, and how>`
- `<HH:MM>` — `<action taken>`
- `<HH:MM>` — `<verified resolved, and how>`

**Root cause**
`<Confirmed cause with evidence — or "Unknown — under investigation", what was ruled out, next diagnostic step.>`

**Action taken**
`<What was done, in order. Include anything sent manually.>`

**Verification**
`<Evidence: test round-trip, supervisor copy received, next scheduled job observed, health check green.>`

**Prevention / follow-up**

- `<Concrete change, owner, due date — or "no follow-up needed because …">`

---

## Fictional example (illustrative only — not real data)

**Subject:** Incident report — Example Assistant Bot — missed scheduled follow-up — 2026-01-14

Hi Alex,

**Summary**
The scheduled follow-up was not sent today because the bot restarted at
09:40 and lost its last-reply state. It was resent manually at 10:22
after your confirmation. The bot is verified working and the state is
now persisted across restarts.

**Impact**

- Affected: primary user (follow-up 22 minutes late); supervisor
  (copy trail gap, which is how it was detected).
- Messages: one follow-up delayed; no duplicates, no wrong content.
- Duration: 09:00–09:22 local (fictional example times).
- Data/security: none.

**Timeline** (all times Europe/Berlin, fictional example)

- 09:40 — bot restarted during host maintenance.
- 10:15 — detected: no supervisor copy of the follow-up at the
  daily check.
- 10:18 — cause identified in state handling; you confirmed a manual
  resend.
- 10:22 — follow-up resent manually; copy received.
- 11:05 — fix deployed; verified with a test restart (no duplicate).

**Root cause**
Confirmed: last-reply state was held in memory only, so the restart
made the bot believe a reply had been received. Logs and the state
file timestamps support this; scheduler and Telegram delivery were
ruled out (start message and copies were normal).

**Action taken**
Manual resend with your confirmation; state persisted to disk;
restart procedure updated to check markers before/after.

**Verification**
Test restart produced no duplicate; Thu and Fri follow-ups sent and
copied normally; health check green.

**Prevention / follow-up**

- Regression test for restart-during-window added (operator, done
  2026-01-14).
- Missed-job detection in the health checker covers this class of
  failure once deployed and live-verified (operator, due 2026-01-21).
