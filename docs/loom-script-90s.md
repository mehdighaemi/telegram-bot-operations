# Loom demo script — 90 seconds (English, to be recorded by Mehdi)

> Script only — no recording exists yet. Record screen + face cam, show
> the demo terminal and the architecture diagram. Say the honest status
> line out loud; do not skip it. The animated `demo.mp4` is a separate
> explainer with synthetic narration, not this recording. The case
> study stays anonymized: no names, no bot name, no message content.

**0:00–0:10 — Hook.**
"This is my Telegram Bot Operations package. Most bots are installed
and forgotten. Mine is watched: heartbeat, health checks, escalation,
and verified backups."
*(Show cover / architecture diagram.)*

**0:10–0:35 — Live local demo.**
"Here is the ops layer running against a mock Telegram API."
*(Run `python3 -m app.run_demo`.)*
"Healthy first. Then I simulate a stale heartbeat and a missed
scheduled message: an alert fires, repeats are suppressed by cooldown,
escalation levels rise if nobody acknowledges, and a recovery notice
closes the loop when the bot is healthy again. Finally a backup
restore drill with checksum verification."

**0:35–0:58 — The engineering.**
"Three things employers ask about. One: silence is a signal — a
missing scheduled message or digest is detected, not discovered by
accident. Two: security — exactly two allowlisted users, the token
lives only in an environment variable, and backups refuse to include
credentials. Three: recovery — restores are checksum-verified and
drilled, not assumed."

**0:58–1:15 — Evidence.**
"One hundred eleven local tests pass against the mock API, including
failure injection — 429s, outages, malformed responses — plus an
executed restore drill: eight files, zero mismatches, corruption
detected."
*(Show test-report.md + restore-drill-report.md.)*

**1:15–1:30 — Honest close.**
"Honest status: the case study is a private project, anonymized, not
client work, and this monitoring layer is mock-tested and ready to
deploy — I do not claim it is live yet. A paid trial deploys it on
your bot and we verify alerts together by stopping and restarting it.
If that sounds useful, I would love to do it."
