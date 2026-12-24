# Demo script — Telegram Bot Operations

Animated explainer with English synthetic narration (TTS), burned-in
captions + `demo.srt`, loudness normalized to −14 LUFS. **Not a live
recording and not a client result**; no real user data, names, or IDs
appear. Regenerate with `python3 docs/build_assets.py --video`
(requires Pillow, ffmpeg, platform TTS CLI).

| # | Scene | Narration |
|---|---|---|
| 1 | The bot | "A private Telegram bot sends a morning message, follows up if there is no reply, and reports every night. Two users only. Everyone else is ignored." |
| 2 | My role, exactly | "I operate it, and I am also the supervisor who receives a copy of every message. That is stated plainly: no third person, no independent oversight." |
| 3 | Evidence, not assumptions | "So the operations have to be evidence based. A missing copy is a signal. Silence is never treated as a conclusion about the user." |
| 4 | Monitoring layer | "This package adds the monitoring layer: a health checker, heartbeat freshness, and missed schedule detection with a grace window." |
| 5 | Alert escalation | "Alerts are deduplicated, cooled down, and escalated if nobody acts. A recovery notice closes the loop. Plain text, so errors cannot break formatting." |
| 6 | Backup and restore | "Backups carry checksums for every file. A restore drill on sample data proved recovery, and a corrupted copy was detected." |
| 7 | The package | "One hundred eleven tests against a mock Telegram API. Honest status: private project, not a paying client, monitoring ready to deploy and verify live." |

Narration cites the current 111-test count (see `README.md` /
`test-report.md`).
