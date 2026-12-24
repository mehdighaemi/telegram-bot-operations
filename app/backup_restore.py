#!/usr/bin/env python3
"""Backup / verify / restore CLI with SHA-256 manifest.

  python3 -m app.backup_restore backup  --source data/ --dest backups/bot-2026-01-01.zip
  python3 -m app.backup_restore verify  --archive backups/bot-2026-01-01.zip
  python3 -m app.backup_restore restore --archive backups/bot-2026-01-01.zip --target restore-test/
  python3 -m app.backup_restore drill   --source fixtures/sample-data --workdir /tmp/drill

The token is never backed up: .env* / credential-shaped files /
*.key / *.pem are excluded, symlinks are refused rather than
followed, and any included file containing a token-shaped string
(bare or in Bot API URL form) aborts the backup. Restore verifies
checksums before writing, refuses path traversal (including
prefix-sibling escapes) and (unspecified) overwrites, and preflights
every destination before writing any file. Checksums detect
corruption, not tampering: signing/HMAC is the upgrade path.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from .core import create_backup, restore_backup, verify_backup


def drill(source, workdir) -> dict:
    """Full restore drill on sample data: backup -> verify -> restore ->
    byte-compare every file -> corrupt a copy and prove detection."""
    work = Path(workdir)
    work.mkdir(parents=True, exist_ok=True)
    archive = work / "drill-backup.zip"
    manifest = create_backup(source, archive)
    verify = verify_backup(archive)
    restored = restore_backup(archive, work / "restored")
    # Corruption test: alter one file's bytes in a copy while keeping the
    # manifest unchanged; checksum verification must fail.
    import zipfile
    corrupt = work / "drill-backup-corrupt.zip"
    with zipfile.ZipFile(archive) as zin, \
            zipfile.ZipFile(corrupt, "w", zipfile.ZIP_DEFLATED) as zout:
        altered = False
        for name in zin.namelist():
            data = zin.read(name)
            if not altered and name != "MANIFEST.json":
                data = data + b"\nCORRUPTED"
                altered = True
            zout.writestr(name, data)
    corrupt_check = verify_backup(corrupt)
    return {
        "drill_at": datetime.now(timezone.utc).isoformat(),
        "source": str(source),
        "files_backed_up": manifest["file_count"],
        "archive_bytes": manifest["archive_bytes"],
        "archive_sha256": manifest["archive_sha256"],
        "verify_ok": verify["ok"], "verify_checked": verify["checked"],
        "restored_count": restored["count"],
        "post_restore_mismatches": restored["post_restore_mismatches"],
        "corrupt_copy_detected": not corrupt_check["ok"],
        "ok": bool(verify["ok"] and restored["ok"] and not corrupt_check["ok"]),
    }


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Checksum-verified backup/restore")
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("backup"); b.add_argument("--source", required=True); b.add_argument("--dest", required=True)
    v = sub.add_parser("verify"); v.add_argument("--archive", required=True)
    r = sub.add_parser("restore"); r.add_argument("--archive", required=True)
    r.add_argument("--target", required=True); r.add_argument("--overwrite", action="store_true")
    d = sub.add_parser("drill"); d.add_argument("--source", required=True); d.add_argument("--workdir", required=True)
    args = p.parse_args(argv)
    try:
        if args.cmd == "backup":
            out = create_backup(args.source, args.dest)
            out.pop("files", None)
        elif args.cmd == "verify":
            out = verify_backup(args.archive)
        elif args.cmd == "restore":
            out = restore_backup(args.archive, args.target, overwrite=args.overwrite)
        else:
            out = drill(args.source, args.workdir)
    except (ValueError, FileExistsError, OSError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        return 1
    print(json.dumps(out, indent=2))
    return 0 if out.get("ok", True) else 1


if __name__ == "__main__":
    sys.exit(main())
