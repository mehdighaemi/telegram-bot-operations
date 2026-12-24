# Test report (executed locally, contract-double Telegram Bot API)

**111/111 tests passed** (0 failures/errors).

| Suite | Passed | Total | Seconds |
|---|---|---|---|
| unit | 76 | 76 | 0.04 |
| integration | 17 | 17 | 0.92 |
| failure | 18 | 18 | 0.74 |

## Restore drill (executed on shipped sample data)

- Files backed up: 8 (2382 bytes, SHA-256 `b40f199e73b9fd13…`)
- Manifest verification: OK (8 files checksum-checked)
- Restored: 8 files, post-restore mismatches: 0
- Corrupted copy detected: True

Local contract doubles only; live Telegram was NOT tested (no real token was used). The monitoring code is ready to deploy, not claimed to be running live. See `docs/restore-drill-report.md`.
