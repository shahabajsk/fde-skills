import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import check_references as cr  # noqa: E402

TEXT = cr.REFERENCES.read_text(encoding="utf-8")


def test_every_source_row_has_a_checked_date():
    table = [line for line in TEXT.splitlines() if line.startswith("| ") and not line.startswith("| Point")]
    assert table and len(cr.rows(TEXT)) == len(table)


def test_stale_lists_only_old_sources():
    found = [("old", date(2026, 1, 1)), ("new", date(2026, 5, 1))]
    assert cr.stale(found, date(2026, 5, 2), 90) == [("old", 121)]
