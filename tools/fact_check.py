#!/usr/bin/env python3
"""fact_check.py — Flag common space & physics misconceptions in scripts.

Reads rules from research/fact_rules.json.

Usage:
  python tools/fact_check.py episodes/test-01-short/assets/script.txt
  python tools/fact_check.py --json file.txt
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RULES_FILE = ROOT / "research" / "fact_rules.json"


def check_text(text: str, rules: list[dict]) -> list[dict]:
    findings = []
    for idx, line in enumerate(text.splitlines(), start=1):
        for rule in rules:
            if re.search(rule["pattern"], line, flags=re.IGNORECASE):
                findings.append({
                    "line": idx,
                    "id": rule["id"],
                    "severity": rule.get("severity", "WARN"),
                    "message": rule["message"],
                    "excerpt": line.strip()[:140],
                })
    return findings


def main() -> int:
    ap = argparse.ArgumentParser(description="Check scripts against research/fact_rules.json.")
    ap.add_argument("files", nargs="+", type=Path)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--strict", action="store_true", help="Exit 1 on WARN as well as ERROR.")
    args = ap.parse_args()

    rules = json.loads(RULES_FILE.read_text(encoding="utf-8")) if RULES_FILE.is_file() else []
    all_findings: dict[str, list[dict]] = {}
    has_fail = False

    for path in args.files:
        if not path.is_file():
            print(f"error: file not found: {path}", file=sys.stderr)
            return 2
        hits = check_text(path.read_text(encoding="utf-8", errors="ignore"), rules)
        all_findings[str(path)] = hits
        for h in hits:
            if h["severity"] == "ERROR" or args.strict:
                has_fail = True

    if args.json:
        print(json.dumps(all_findings, indent=2))
    else:
        for fname, hits in all_findings.items():
            if not hits:
                print(f"OK   {fname} (0 aerospace/physics flags)")
            for h in hits:
                print(f"{h['severity']:5s} {fname}:L{h['line']} [{h['id']}] {h['message']}")

    return 1 if has_fail else 0


if __name__ == "__main__":
    raise SystemExit(main())
