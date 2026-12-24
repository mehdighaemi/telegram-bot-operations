#!/usr/bin/env python3
"""Static package verification: required files, config validity,
placeholder/secret hygiene, anonymization, honest-claims wording.
Exit 1 on any failure. This checks the package, not a live deployment."""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from app.core import TOKEN_SHAPE, validate_config  # noqa: E402

REQUIRED = [
    "README.md", "config.example.json", ".env.example", "test-report.md",
    "app/core.py", "app/telegram_client.py", "app/mocks.py",
    "app/healthcheck.py", "app/backup_restore.py", "app/run_demo.py",
    "docs/case-study.md", "docs/ops-runbook.md", "docs/incident-playbook.md",
    "docs/weekly-report-template.md", "docs/incident-report-template.md",
    "docs/architecture.png", "docs/architecture.svg", "docs/cover.png",
    "docs/demo.mp4", "docs/demo.srt", "docs/demo-script.md",
    "docs/restore-drill-report.md", "docs/build_assets.py",
    "ops/crontab.example", "ops/bot-healthcheck.service.example",
    "ops/bot-healthcheck.timer.example", "ops/logrotate.example",
    "tests/test_unit.py", "tests/test_integration.py", "tests/test_failure.py",
    "fixtures/sample-data/config.json",
]
# Terms that must never appear (anonymization + no invented claims).
FORBIDDEN = ["enterprise clients", "fortune 500",
             "family member", "99.9% uptime",
             "thousands of users", "guaranteed uptime"]
checks = []


def check(name, ok, detail=""):
    checks.append((name, bool(ok), detail))


for rel in REQUIRED:
    check(f"exists {rel}", (ROOT / rel).exists())

example = json.loads((ROOT / "config.example.json").read_text())
check("config.example.json valid (example mode)",
      validate_config(example, example=True) == [])
check("allowlist exactly two placeholder users",
      len(example["allowlist"]) == 2 and
      all(str(e["user_id"]).startswith("<") for e in example["allowlist"]))
check("token only as env var name",
      example["deployment"]["token_env_var"] == "TELEGRAM_BOT_TOKEN")

text_files = [p for p in ROOT.rglob("*")
              if p.is_file() and p.suffix in (".md", ".py", ".json", ".txt",
                                              ".example", ".srt", ".svg")
              and "__pycache__" not in p.parts
              and p.name != "verify_package.py"]
for p in text_files:
    raw = p.read_text(encoding="utf-8", errors="ignore")
    check(f"no token-shaped string in {p.relative_to(ROOT)}",
          not TOKEN_SHAPE.search(raw))
    low = raw.lower()
    for term in FORBIDDEN:
        check(f"no forbidden term '{term}' in {p.relative_to(ROOT)}",
              term not in low)

# Silence-rule wiring: every deployment example must pass the
# persisted last-reply state to the checker, or a correctly skipped
# follow-up is reported missed (audit major M3).
for rel in ["README.md", "docs/ops-runbook.md", "ops/crontab.example",
            "ops/bot-healthcheck.service.example"]:
    text = (ROOT / rel).read_text(encoding="utf-8", errors="ignore") \
        if (ROOT / rel).exists() else ""
    check(f"last-reply wired in {rel}",
          "--last-reply state/last-reply.json" in text)

readme = (ROOT / "README.md").read_text() if (ROOT / "README.md").exists() else ""
for phrase in ["operator", "supervisor", "not work for a paying client",
               "contract-tested", "not claimed to be running live"]:
    check(f"README states '{phrase}'", phrase.lower() in readme.lower())
report = json.loads((ROOT / "test-report.json").read_text()) \
    if (ROOT / "test-report.json").exists() else {}
if report:
    check("README test count matches executed report",
          f"{report['passed']}/{report['total']}" in readme)
    check("restore drill ok in report", report["restore_drill"]["ok"])

failed = [(n, d) for n, ok, d in checks if not ok]
for name, detail in failed:
    print(f"FAIL {name} {detail}")
print(f"{len(checks) - len(failed)}/{len(checks)} static checks passed")
sys.exit(1 if failed else 0)
