# Incident Playbook — Symptom → Diagnosis → Fix

Companion to `ops-runbook.md`. Each scenario: how you notice, what to
check in order, the fix, how to verify, and when to escalate. Times are
local unless stated. "Copy" = the supervisor copy of an outgoing
message. In the private deployment operator = supervisor; "notify the
supervisor" then means record it and inform the primary user if
affected. In a client deployment it means message the client now.

## §1 Start-of-day message missing — no copy within the grace window

1. Is the process alive? Heartbeat age (`heartbeat.json` timestamp;
   health checker reports `heartbeat_stale` > 180 s).
2. Did it send but the copy failed? Check sent markers + logs for
   `start_of_day` today; check Telegram `getMe` (auth/network).
3. Host clock/timezone correct? A DST or timezone change moves
   wall-clock jobs. Compare host local time to a known-good source.
4. Scheduler alive? Next-run times sane; no stuck previous run.
**Fix:** restart per runbook if the process is dead (check abort
conditions first — especially markers, so the restart cannot
duplicate). If the job simply didn't fire and it's still morning,
send the start message manually once, with supervisor agreement,
and record the marker so automation won't resend. **Verify:** copy
received, marker recorded, heartbeat fresh, scheduled follow-up logic
still armed. **Escalate:** cause unknown, or it recurs next day.

## §2 Follow-up wrong: sent despite a reply, duplicated, or missing

1. Reconstruct the window: primary-user messages between the scheduled start and
   follow-up times (only those count; supervisor messages never reset silence).
2. Check last-reply state and sent markers — stale/corrupt state is
   the usual cause; a restart without persisted state is the classic.
3. Duplicate: two pollers/processes running? Check for zombie
   processes; `getUpdates` conflict errors in logs.
**Fix:** kill the extra process; repair state from markers/copies;
if a wrong follow-up reached the primary user, send a brief human
correction — do not silently move on. **Verify:** state files
consistent, one process, next day's window watched. **Escalate:**
any wrong message to the primary user (same-day incident report).

## §3 Nightly digest missing or wrong

1. Copy trail for the day exists? If yes, digest generation/reporting
   failed, not the bot. Check digest job markers and logs.
2. Counts wrong: compare digest inputs (markers, reply state) with
   the copy trail; a timezone boundary bug puts events on the wrong
   day.
**Fix:** regenerate/send the digest manually from markers + copies,
labeled as a manual resend with the reason. Fix the boundary bug
before the next night; add the case to tests. **Verify:** supervisor
confirms receipt and sane counts. **Escalate:** digest missing two
nights running, or counts cannot be reconciled.

## §4 Bot unresponsive to messages (polling stalled)

1. Heartbeat fresh? Process alive but stuck (blocked call, no timeout)
   vs dead.
2. Telegram reachable? `getMe` via health checker; 429s (rate limit —
   honour Retry-After, check for a send loop), 5xx (Telegram-side —
   wait, monitor), network/DNS from the host.
3. `getUpdates` offset stuck or conflict (another instance polling
   the same token — see §2.3).
**Fix:** restart once per runbook; if 429, find and stop the loop
before restarting into it. **Verify:** test round-trip from the
supervisor account, heartbeat advancing, backlog processed without
duplicates. **Escalate:** restart doesn't restore, or crash-loops
(3+ in an hour → stop bouncing, diagnose from logs).

## §5 Scheduled messages at the wrong time

1. Host timezone vs config timezone; recent DST transition; job
   defined in UTC by mistake after an edit.
2. Config diff vs last agreed version (weekly check catches this).
**Fix:** correct timezone/schedule, confirm next-run times in local
time, inform the primary user if today's message was early/late.
**Verify:** next two jobs observed at correct times. **Escalate:**
wrong-time message already reached the primary user.

## §6 Primary user reports not receiving messages

1. Copies arriving to supervisor? If yes, sends are happening —
   check the primary user's chat (blocked bot? muted? changed
   account/phone?) and Telegram delivery errors in logs (403 = bot
   blocked by user).
2. If copies also missing → §1/§4.
**Fix:** depends on cause; never "fix" by resending repeatedly.
One manual test message with agreement, then diagnose.
**Verify:** primary user confirms receipt. **Escalate:** unexplained
after these checks — same day, with what was ruled out.

## §7 Token invalid / possibly exposed (401s, token seen anywhere)

1. Treat as exposure until proven otherwise: where did it appear
   (log, screenshot, backup, chat, repo)? Who could have seen it?
2. Rotate immediately: @BotFather `/revoke` → new token into the
   secret store only → restart → verify `getMe` + test round-trip.
3. Check for abuse during the exposure window: unknown sends in the
   copy trail, allowlist/config changes, stranger activity.
**Verify:** old token rejected (401), new token works, copy trail
clean. **Escalate:** always, same day, incident report — including
in the private deployment (inform the primary user).

## §8 Allowlist anomaly (stranger acted on, or list changed)

1. Freeze: stop the bot if a stranger is being answered.
2. Diff config vs last agreed version + backup; check who/what
   changed it and when (host access logs).
3. Review what the stranger received/sent; assume token/host
   compromise until ruled out (§7 rotation is cheap — do it).
**Verify:** allowlist restored to exactly the two agreed users,
config validation passes, stranger test message ignored.
**Escalate:** always, immediately.

## §9 Backup missing, stale, or verification fails

1. Health checker warns > 8 days. Check the backup job's own logs —
   a silently failing backup job is exactly what the age check is for.
2. Verification failure: do **not** restore from it. Take a fresh
   backup from the live data, verify it, then investigate the bad
   archive (disk errors, partial copy, tampering — checksum mismatch
   means the bytes changed; find out why).
**Verify:** fresh archive verifies; restore drill into scratch dir
passes. **Escalate:** no verifiable backup exists at all.

## §10 Host/disk problems (disk full, host rebooted, clock skew)

1. Disk full usually = logs. Rotate/prune per retention; find what
   grew (a send loop filling logs is a §4 incident too).
2. After any host reboot: confirm bot auto-started (or start it),
   heartbeat fresh, markers intact, no duplicate sends, next-run
   times correct.
3. Clock skew: heartbeat "from the future" warns in the checker;
   fix NTP before trusting schedule behavior.
**Verify:** daily-check glances pass for the rest of the day.
**Escalate:** data loss, or reboot cause unknown and recurring.

## After every incident

Log entry (runbook fields) → incident report if on the escalation
list → one concrete prevention (test, check, or procedure change)
with an owner and date → mention in the weekly report. An incident
without a prevention step is a scheduled repeat.
