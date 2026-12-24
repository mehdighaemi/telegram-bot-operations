#!/usr/bin/env python3
"""Run all suites, execute the restore drill, write test-report.md/.json
and docs/restore-drill-report.md/.json. Exit 1 on any failure."""
import io
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.backup_restore import drill  # noqa: E402
from tests import test_failure, test_integration, test_unit  # noqa: E402

SUITES = [("unit", test_unit), ("integration", test_integration),
          ("failure", test_failure)]


def main():
    rows, total_pass, total = [], 0, 0
    ok = True
    for name, module in SUITES:
        suite = unittest.defaultTestLoader.loadTestsFromModule(module)
        stream = io.StringIO()
        start = time.time()
        result = unittest.TextTestRunner(stream=stream, verbosity=1).run(suite)
        secs = time.time() - start
        passed = result.testsRun - len(result.failures) - len(result.errors)
        rows.append({"suite": name, "passed": passed, "total": result.testsRun,
                     "seconds": round(secs, 2)})
        total_pass += passed
        total += result.testsRun
        if not result.wasSuccessful():
            ok = False
            print(stream.getvalue())
        print(f"{name}: {passed}/{result.testsRun} in {secs:.2f}s")

    with tempfile.TemporaryDirectory() as td:
        drill_result = drill(ROOT / "fixtures" / "sample-data", Path(td) / "drill")
        drill_result["source"] = "fixtures/sample-data"
    print(f"restore drill: ok={drill_result['ok']} "
          f"files={drill_result['files_backed_up']} "
          f"corrupt_detected={drill_result['corrupt_copy_detected']}")
    ok = ok and drill_result["ok"]

    report = {"passed": total_pass, "total": total, "suites": rows,
              "restore_drill": drill_result,
              "note": "Local contract-double Telegram API only. Live Telegram was NOT tested "
                      "(no real token used)."}
    (ROOT / "test-report.json").write_text(json.dumps(report, indent=2) + "\n")
    lines = ["# Test report (executed locally, contract-double Telegram Bot API)", "",
             f"**{total_pass}/{total} tests passed** "
             f"({total - total_pass} failures/errors).", "",
             "| Suite | Passed | Total | Seconds |", "|---|---|---|---|"]
    lines += [f"| {r['suite']} | {r['passed']} | {r['total']} | {r['seconds']} |"
              for r in rows]
    lines += ["", "## Restore drill (executed on shipped sample data)", "",
              f"- Files backed up: {drill_result['files_backed_up']} "
              f"({drill_result['archive_bytes']} bytes, "
              f"SHA-256 `{drill_result['archive_sha256'][:16]}…`)",
              f"- Manifest verification: {'OK' if drill_result['verify_ok'] else 'FAILED'} "
              f"({drill_result['verify_checked']} files checksum-checked)",
              f"- Restored: {drill_result['restored_count']} files, "
              f"post-restore mismatches: {len(drill_result['post_restore_mismatches'])}",
              f"- Corrupted copy detected: {drill_result['corrupt_copy_detected']}",
              "", "Local contract doubles only; live Telegram was NOT tested (no real token "
              "was used). The monitoring code is ready to deploy, not claimed "
              "to be running live. See `docs/restore-drill-report.md`."]
    (ROOT / "test-report.md").write_text("\n".join(lines) + "\n")

    (ROOT / "docs" / "restore-drill-report.json").write_text(
        json.dumps(drill_result, indent=2) + "\n")
    (ROOT / "docs" / "restore-drill-report.md").write_text(
        "# Restore drill report (executed)\n\n"
        "Run by `python3 -m tests.run_all` (or directly: "
        "`python3 -m app.backup_restore drill --source fixtures/sample-data "
        "--workdir /tmp/drill`) on the fictional sample data shipped in "
        "`fixtures/sample-data/`.\n\n"
        f"- Drill at (UTC): {drill_result['drill_at']}\n"
        f"- Files backed up: {drill_result['files_backed_up']}\n"
        f"- Archive: {drill_result['archive_bytes']} bytes, "
        f"SHA-256 `{drill_result['archive_sha256']}`\n"
        f"- Manifest verify: ok={drill_result['verify_ok']}, "
        f"{drill_result['verify_checked']} files checksum-checked\n"
        f"- Restored: {drill_result['restored_count']} files, "
        f"post-restore mismatches: {drill_result['post_restore_mismatches']}\n"
        f"- Altered/corrupted copy detected by checksum: "
        f"{drill_result['corrupt_copy_detected']}\n"
        f"- Overall: {'PASS' if drill_result['ok'] else 'FAIL'}\n\n"
        "This proves the backup/restore mechanism on sample data. It does "
        "not prove anything about a live deployment's data — run the same "
        "drill monthly on real backups (see runbook).\n")
    print(f"TOTAL {total_pass}/{total}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
