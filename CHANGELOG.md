# Changelog

## 0.2.0 (2026-12-22)

evalkit now says how sure it is.

### Added

- A 95% interval on both pass rates, found by resampling whole cases. The README example is 50% on 12 cases; the interval is 25% to 75%.
- `--gate-on lower-bound` holds the floor against the low end of the interval. The new banking example scores 90%, passes a floor of 85%, and fails it this way.
- `--compare old.json` lists the cases that got worse and better, and says when the change is within noise.
- A second invented example: 20 cases from a retail bank.
- [Evals](evals/README.md) that compare answers with and without the skills. They scored 32 of 32 with and 26 of 32 without. Most of the gap is the RBI guidance, and `eval-harness` made no difference on its case.

### Changed

- Sets under 30 cases get a warning to read the interval, not the percentage.

## 0.1.1 (2026-12-22)

The release gate in `evalkit.py` could pass an agent it should have stopped. These six bad inputs all passed in v0.1.0. Each one now fails or is refused, and each is a test.

| Input | v0.1.0 | v0.1.1 |
|---|---|---|
| One category wrong every time, 90% overall | pass | fail |
| Recall floor set, no escalation cases to measure | pass | fail |
| Baseline from a different golden set | pass | fail |
| One trial pasted four times | pass | error |
| `expected_action` misspelled | pass | error |
| `"escalated": "false"` as text, read as true | pass | error |

### Added

- `--min-category-pass-k`, a floor for every category. The skill already asked for one, and the tool could not enforce it.
- Warnings when k is below 4, or when no case is marked `should_escalate` or `critical`.
- `regulated-readiness`: a checklist for the RBI's model risk guidance of 3 December 2026, written from the RBI's own text, with paragraph numbers.
- A checked date for every regulatory source, and a monthly job that flags any older than 90 days.

### Changed

- `unattended-readiness` works on its own. It used to need a scanner that is not public yet, so its first step failed for everyone else.
- DPDP and EU AI Act dates are more precise. One US source could not be reopened and keeps its October date.

### Upgrading

Scripts that relied on loose input may now exit with code 2. The message names the row and field. Reports saved by v0.1.0 still work as baselines if the case ids match.

## 0.1.0 (2026-10-31)

First release: seven skills and `evalkit.py`.
