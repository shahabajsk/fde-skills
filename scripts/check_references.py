#!/usr/bin/env python3
"""List regulatory sources that nobody has rechecked lately.

Usage: python3 scripts/check_references.py [--days 90]

Exits 1 when any source is older than the limit. It never changes a date: someone has to
read the source first.
"""
from __future__ import annotations

import argparse
import re
from datetime import date
from pathlib import Path

REFERENCES = Path(__file__).resolve().parents[1] / "skills" / "regulated-readiness" / "references.md"


def rows(text: str) -> list[tuple[str, date]]:
    found = []
    for line in text.splitlines():
        m = re.match(r"\| (.+?) \| .* \| (\d{4}-\d{2}-\d{2}) \|$", line)
        if m:
            found.append((m.group(1), date.fromisoformat(m.group(2))))
    return found


def stale(found: list[tuple[str, date]], today: date, days: int) -> list[tuple[str, int]]:
    return [(point, (today - checked).days) for point, checked in found if (today - checked).days > days]


def main() -> int:
    ap = argparse.ArgumentParser(description="List regulatory sources due for a recheck.")
    ap.add_argument("--days", type=int, default=90)
    args = ap.parse_args()
    old = stale(rows(REFERENCES.read_text(encoding="utf-8")), date.today(), args.days)
    for point, age in old:
        print(f"{age} days: {point}")
    print(f"{len(old)} source(s) not checked in the last {args.days} days")
    return 1 if old else 0


if __name__ == "__main__":
    raise SystemExit(main())
