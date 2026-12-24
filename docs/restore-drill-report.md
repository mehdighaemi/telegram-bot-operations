# Restore drill report (executed)

Run by `python3 -m tests.run_all` (or directly: `python3 -m app.backup_restore drill --source fixtures/sample-data --workdir /tmp/drill`) on the fictional sample data shipped in `fixtures/sample-data/`.

- Drill at (UTC): 2026-12-24T15:20:11.963748+00:00
- Files backed up: 8
- Archive: 2382 bytes, SHA-256 `b40f199e73b9fd13c145f96a74c1c131610afdb44706ba8bf3b486a14455fb1c`
- Manifest verify: ok=True, 8 files checksum-checked
- Restored: 8 files, post-restore mismatches: []
- Altered/corrupted copy detected by checksum: True
- Overall: PASS

This proves the backup/restore mechanism on sample data. It does not prove anything about a live deployment's data — run the same drill monthly on real backups (see runbook).
