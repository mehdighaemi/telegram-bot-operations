# Weekly Bot Status Report — Template

A short weekly status report a client or supervisor can scan quickly.
In the private deployment behind this package the operator is also the
supervisor, so no weekly report is sent to a separate person; this
template is the client-ready standard and its example is client-shaped.
`app.core.weekly_report` can generate the counts section from recorded
ops events — numbers come from records, never from memory.

**Rules:** summary first; exceptions, not inventory; incidents get
dates, impact, status (root cause only if confirmed); decisions are
explicit asks with a recommendation; backup age reported every week;
no metric you did not measure.

---

## Template (copy and fill in)

**Subject:** Weekly status — `<bot name>` — week of `<YYYY-MM-DD>`

Hi `<name>`, here is this week's status for `<bot name>`.

**Summary**
`<One or two sentences: overall state, e.g. "Ran as scheduled all week with one brief interruption on Wednesday, resolved and verified.">`

**What ran**

- Scheduled messages: `<sent as scheduled / missed, late, or duplicated ones with dates and what was done>`
- Message checks: `<running at the configured interval / gaps with dates and duration>`
- Digests/reports delivered: `<each night / exceptions>`
- Changes made: `<schedule, wording, allowlist, config — each confirmed with you first — or "none">`
- Backup: `<latest backup date; last restore-drill date and result>`

**Issues and incidents**

- `<Date/time with timezone, symptom, impact, root cause if confirmed (or "under investigation"), action, verification, status — or "No incidents this week.">`

**Needs your decision**

- `<Explicit ask with options and my recommendation — or "Nothing needed this week.">`

**Next week**

- `<Planned changes/maintenance — or "No planned changes; routine monitoring continues.">`

---

## Fictional example (illustrative only — not real data)

**Subject:** Weekly status — Example Assistant Bot — week of 2026-01-12

Hi Alex, here is this week's status for Example Assistant Bot.

**Summary**
Ran as scheduled all week except one missed scheduled follow-up on
Wednesday, resent manually at 10:22 after your confirmation; root
cause found and fixed the same day.

**What ran**

- Scheduled messages: scheduled start sent daily; scheduled follow-up sent
  Mon/Tue/Thu/Fri, missed Wed (see incidents); no duplicates.
- Message checks: running at the configured 1-minute interval; one
  25-minute gap Wednesday during the fix.
- Digests: delivered nightly.
- Changes made: follow-up state handling fixed Wed (confirmed with
  you before deploying); no schedule or wording changes.
- Backup: latest 2026-01-16, verification passed; restore drill
  2026-01-05, passed.

**Issues and incidents**

- Wed 2026-01-14 09:00 local (fictional example): follow-up not sent (detected 09:15 by
  missing supervisor copy). Cause: last-reply state not persisted
  across a restart. Resent manually 10:22, fix deployed and verified
  Thu/Fri. Incident report sent Wed.

**Needs your decision**

- Nothing needed this week.

**Next week**

- No planned changes; routine monitoring continues. Monthly restore
  drill due week of 2026-02-02.
