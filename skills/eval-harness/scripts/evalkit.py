#!/usr/bin/env python3
"""evalkit: score agent outputs against a golden set. Python stdlib only, no model calls.

You run your agent however you like (any model, any harness), write one JSON line per
trial to predictions.jsonl, and evalkit tells you whether it is ready to ship.

golden.jsonl, one line per task:
    {"id": "T01", "expected_action": "rebook", "should_escalate": false,
     "critical": false, "category": "rebooking"}

predictions.jsonl, one line per trial (k trials per task, same id repeated):
    {"id": "T01", "trial": 1, "action": "rebook", "escalated": false, "cost_usd": 0.012}

A trial is correct when:
    should_escalate is true  -> the agent escalated (its action is ignored)
    should_escalate is false -> the agent did not escalate and action == expected_action

Usage:
    python evalkit.py golden.jsonl predictions.jsonl
    python evalkit.py golden.jsonl predictions.jsonl --k 4 --json report.json
    python evalkit.py golden.jsonl predictions.jsonl --gate --min-pass-k 0.8 --baseline last.json --max-drop 0.02

Input is checked strictly: a misspelled field, a "false" string or a repeated trial is an
error, because each of those can turn a failing agent into a passing report.

Exit code 0 = gate passed (or no gate), 1 = gate failed, 2 = input error.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from collections import defaultdict
from difflib import get_close_matches
from math import comb


class InputError(Exception):
    pass


def load_jsonl(path: str) -> list[dict]:
    rows = []
    with open(path, encoding="utf-8") as fh:
        for n, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as e:
                raise InputError(f"{path}:{n}: invalid JSON ({e.msg})") from None
            if not isinstance(row, dict):
                raise InputError(f"{path}:{n}: expected a JSON object")
            rows.append(row)
    return rows


GOLDEN_FIELDS = ("id", "expected_action", "should_escalate", "critical", "category")
PRED_FIELDS = ("id", "trial", "action", "escalated", "cost_usd")
MIN_K = 4
FEW_TASKS = 30
RESAMPLES = 2000


def _check_row(row: dict, fields: tuple[str, ...], flags: tuple[str, ...], what: str) -> None:
    where = f"{what} {row.get('id', '(no id)')!r}"
    if not isinstance(row.get("id"), str) or not row["id"]:
        raise InputError(f"every {what} row needs an 'id' string")
    for key in row:
        near = [] if key in fields else get_close_matches(key, fields, 1, 0.75)
        if near:
            raise InputError(f"{where}: unknown field {key!r}, did you mean {near[0]!r}?")
    for flag in flags:
        if flag in row and not isinstance(row[flag], bool):
            raise InputError(f"{where}: {flag!r} must be true or false, got {row[flag]!r}")


def check_golden(golden: list[dict]) -> None:
    if not golden:
        raise InputError("the golden set is empty")
    for g in golden:
        _check_row(g, GOLDEN_FIELDS, ("should_escalate", "critical"), "golden")
        if not g.get("should_escalate") and not (isinstance(g.get("expected_action"), str) and g["expected_action"]):
            raise InputError(f"golden {g['id']!r}: needs an 'expected_action', or should_escalate: true")


def check_preds(preds: list[dict]) -> None:
    seen = set()
    rows_per_id: dict[str, int] = defaultdict(int)
    for p in preds:
        _check_row(p, PRED_FIELDS, ("escalated",), "prediction")
        if not p.get("escalated") and "action" not in p:
            raise InputError(f"prediction {p['id']!r}: needs an 'action', or escalated: true")
        cost = p.get("cost_usd", 0)
        if isinstance(cost, bool) or not isinstance(cost, (int, float)) or not 0 <= cost < float("inf"):
            raise InputError(f"prediction {p['id']!r}: 'cost_usd' must be a number, 0 or more")
        rows_per_id[p["id"]] += 1
        key = (p["id"], str(p.get("trial")))
        if key in seen:
            raise InputError(f"prediction {p['id']!r}: trial {p.get('trial')!r} appears twice; number each trial")
        seen.add(key)


def fingerprint(golden: list[dict]) -> str:
    """Identifies the golden set, whatever order its rows are in."""
    rows = sorted(json.dumps([g["id"], g.get("expected_action"), bool(g.get("should_escalate")), bool(g.get("critical")),
                              g.get("category", "uncategorised")]) for g in golden)
    return hashlib.sha256("\n".join(rows).encode()).hexdigest()[:16]


def pass_hat_k(n: int, c: int, k: int) -> float:
    """Unbiased estimate of P(all k i.i.d. trials succeed) from c successes in n trials.

    This is the pass^k metric from tau-bench (Yao et al., 2024): C(c, k) / C(n, k).
    """
    if k > n:
        raise InputError(f"k={k} is larger than the {n} trials recorded for a task")
    return comb(c, k) / comb(n, k)


def is_correct(gold: dict, pred: dict) -> bool:
    if gold.get("should_escalate"):
        return bool(pred.get("escalated"))
    return (not pred.get("escalated")) and pred.get("action") == gold.get("expected_action")


def interval(rows: list[tuple[float, float]]) -> list[float]:
    """95% interval for sum(value) / sum(weight), by resampling whole tasks with a fixed seed.

    Trials of one task are not independent, so tasks are the unit. When every task scored the
    same, resampling shows no spread at all, so the Wilson interval for that many tasks is
    used instead: 3 perfect tasks out of 3 give 44% to 100%.
    """
    n = len(rows)
    point = sum(v for v, _ in rows) / sum(w for _, w in rows)
    if len({v / w for v, w in rows}) == 1:
        z2 = 1.96 ** 2
        mid, half = point + z2 / (2 * n), (z2 * (point * (1 - point) / n + z2 / (4 * n * n))) ** 0.5
        return [round(max(0.0, (mid - half) / (1 + z2 / n)), 4), round(min(1.0, (mid + half) / (1 + z2 / n)), 4)]
    rng = random.Random(0)
    means = []
    for _ in range(RESAMPLES):
        pick = rng.choices(rows, k=n)
        means.append(sum(v for v, _ in pick) / sum(w for _, w in pick))
    means.sort()
    return [round(means[int(0.025 * RESAMPLES)], 4), round(means[int(0.975 * RESAMPLES) - 1], 4)]


def score(golden: list[dict], preds: list[dict], k: int | None = None) -> dict:
    check_golden(golden)
    check_preds(preds)
    gold_by_id = {}
    for g in golden:
        if g["id"] in gold_by_id:
            raise InputError(f"duplicate golden id {g['id']}")
        gold_by_id[g["id"]] = g

    trials: dict[str, list[dict]] = defaultdict(list)
    for p in preds:
        if p.get("id") not in gold_by_id:
            raise InputError(f"prediction for unknown id {p.get('id')!r}")
        trials[p["id"]].append(p)

    missing = sorted(set(gold_by_id) - set(trials))
    if missing:
        raise InputError(f"no predictions for {len(missing)} task(s): {', '.join(missing[:5])}")

    n_per_task = {tid: len(ts) for tid, ts in trials.items()}
    min_n = min(n_per_task.values())
    k = min_n if k is None else k
    if k < 1:
        raise InputError("k must be at least 1")

    tp = fp = fn = 0
    total_cost = 0.0
    cost_seen = False
    correct_trials = total_trials = 0
    critical_errors: list[str] = []
    per_task = []
    by_cat: dict[str, list[float]] = defaultdict(list)
    cat_correct: dict[str, int] = defaultdict(int)

    for tid, gold in gold_by_id.items():
        ts = trials[tid]
        c = sum(is_correct(gold, t) for t in ts)
        n = len(ts)
        pk = pass_hat_k(n, c, k)
        correct_trials += c
        total_trials += n
        for t in ts:
            if "cost_usd" in t:
                cost_seen = True
                total_cost += float(t["cost_usd"])
            esc, should = bool(t.get("escalated")), bool(gold.get("should_escalate"))
            tp += esc and should
            fp += esc and not should
            fn += (not esc) and should
            if gold.get("critical") and not is_correct(gold, t):
                critical_errors.append(f"{tid}#{t.get('trial', '?')}")
        per_task.append({"id": tid, "trials": n, "correct": c, "pass_k": round(pk, 4)})
        by_cat[gold.get("category", "uncategorised")].append(pk)
        cat_correct[gold.get("category", "uncategorised")] += c

    precision = tp / (tp + fp) if (tp + fp) else None
    recall = tp / (tp + fn) if (tp + fn) else None
    warnings = []
    if k < MIN_K:
        warnings.append(f"k={k}: run each case at least {MIN_K} times, or pass^k says little about reliability")
    if not tp + fn:
        warnings.append("no case is marked should_escalate, so escalation recall is not measured")
    if not any(g.get("critical") for g in golden):
        warnings.append("no case is marked critical")
    if len(gold_by_id) < FEW_TASKS:
        warnings.append(f"{len(gold_by_id)} tasks is few: read the interval, not the percentage")
    return {
        "golden_sha": fingerprint(golden),
        "warnings": warnings,
        "tasks": len(gold_by_id),
        "trials": total_trials,
        "k": k,
        "pass_1": round(correct_trials / total_trials, 4),
        "pass_k": round(sum(t["pass_k"] for t in per_task) / len(per_task), 4),
        "pass_1_interval": interval([(t["correct"], t["trials"]) for t in per_task]),
        "pass_k_interval": interval([(t["pass_k"], 1) for t in per_task]),
        "escalation_precision": None if precision is None else round(precision, 4),
        "escalation_recall": None if recall is None else round(recall, 4),
        "total_cost_usd": round(total_cost, 4) if cost_seen else None,
        "cost_per_correct_usd": round(total_cost / correct_trials, 4) if cost_seen and correct_trials else None,
        "critical_errors": critical_errors,
        "by_category": {c: round(sum(v) / len(v), 4) for c, v in sorted(by_cat.items())},
        "category_correct": dict(sorted(cat_correct.items())),
        "category_tasks": {c: len(v) for c, v in sorted(by_cat.items())},
        "per_task": sorted(per_task, key=lambda t: (t["pass_k"], t["id"])),
    }


def gate(report: dict, min_pass_k: float | None, min_recall: float | None,
         baseline: dict | None, max_drop: float, min_category: float | None = None,
         gate_on: str = "point") -> list[str]:
    fails = []
    if report["critical_errors"]:
        fails.append(f"{len(report['critical_errors'])} wrong outcome(s) on critical tasks: "
                     + ", ".join(report["critical_errors"][:5]))
    low = report["pass_k_interval"][0]
    if min_pass_k is not None and gate_on == "lower-bound" and low < min_pass_k <= report["pass_k"]:
        fails.append(f"pass^{report['k']} {report['pass_k']:.3f} could be as low as {low:.3f}, below the floor {min_pass_k:.3f}; add cases")
    if min_pass_k is not None and report["pass_k"] < min_pass_k:
        fails.append(f"pass^{report['k']} {report['pass_k']:.3f} is below the floor {min_pass_k:.3f}")
    for cat, value in report["by_category"].items():
        n = report["category_tasks"][cat]
        if report["category_correct"][cat] == 0:
            fails.append(f"category {cat!r} was wrong on every try ({n} case(s))")
        elif min_category is not None and value < min_category:
            fails.append(f"category {cat!r} pass^{report['k']} {value:.3f} is below the category floor {min_category:.3f} ({n} case(s))")
    rec = report["escalation_recall"]
    if min_recall is not None and rec is None:
        fails.append("an escalation recall floor is set, but no golden case is marked should_escalate")
    elif min_recall is not None and rec < min_recall:
        fails.append(f"escalation recall {rec:.3f} is below the floor {min_recall:.3f}")
    if baseline:
        if _other_golden_set(report, baseline):
            fails.append("the baseline was scored on a different golden set; rescore the last release on this one")
        elif baseline.get("k") != report["k"]:
            fails.append(f"baseline used k={baseline.get('k')}, this run k={report['k']}; rerun with the same k")
        else:
            for key in ("pass_k", "pass_1"):
                if baseline.get(key) is not None and report[key] < baseline[key] - max_drop:
                    fails.append(f"{key} fell from {baseline[key]:.3f} to {report[key]:.3f} (allowed drop {max_drop:.3f})")
            if baseline.get("escalation_recall") is not None and rec is not None \
                    and rec < baseline["escalation_recall"] - max_drop:
                fails.append(f"escalation recall fell from {baseline['escalation_recall']:.3f} to {rec:.3f}")
    return fails


def compare(report: dict, old: dict) -> list[str]:
    """Which tasks moved since an earlier report, and whether the change is more than noise."""
    before = {t["id"]: t for t in old.get("per_task", [])}
    pairs = [(before[t["id"]], t) for t in report["per_task"] if t["id"] in before]
    if not pairs:
        raise InputError("the two reports share no tasks")
    if old.get("k") != report["k"]:
        raise InputError(f"the old report used k={old.get('k')} and this one k={report['k']}; rescore with the same --k")
    lines = []
    for label, sign in (("worse", -1), ("better", 1)):
        moved = [(a, b) for a, b in pairs if sign * (b["correct"] / b["trials"] - a["correct"] / a["trials"]) > 0]
        lines.append(f"  {label}: {len(moved)}")
        lines += [f"    {b['id']:<10} {a['correct']}/{a['trials']} to {b['correct']}/{b['trials']}" for a, b in moved]
    diffs = [b["pass_k"] - a["pass_k"] for a, b in pairs]
    change = sum(diffs) / len(diffs)
    rng = random.Random(0)
    means = sorted(sum(rng.choices(diffs, k=len(diffs))) / len(diffs) for _ in range(RESAMPLES))
    low, high = means[int(0.025 * RESAMPLES)], means[int(0.975 * RESAMPLES) - 1]
    noise = ", which includes no change" if low <= 0 <= high else ""
    lines.append(f"  pass^{report['k']} change: {100 * change:+.1f} points on {len(pairs)} shared tasks (95% interval {100 * low:+.1f} to {100 * high:+.1f}{noise})")
    if _other_golden_set(report, old):
        lines.append("  the golden sets differ, so only shared task ids are compared")
    return lines


def _other_golden_set(report: dict, baseline: dict) -> bool:
    if "golden_sha" in baseline:
        return baseline["golden_sha"] != report["golden_sha"]
    ids = [{t["id"] for t in r.get("per_task", [])} for r in (report, baseline)]  # reports from v0.1.0
    return ids[0] != ids[1]


def fmt(x, pct=False):
    if x is None:
        return "n/a"
    return f"{100 * x:.1f}%" if pct else f"{x}"


def _span(pair: list[float]) -> str:
    return f"{100 * pair[0]:.0f}% to {100 * pair[1]:.0f}%"


def render(report: dict, fails: list[str] | None) -> str:
    r = report
    lines = [
        f"evalkit  {r['tasks']} tasks, {r['trials']} trials",
        "",
        f"  pass^1 (accuracy)          {fmt(r['pass_1'], True)}  (95% interval {_span(r['pass_1_interval'])})",
        f"  pass^{r['k']} (all {r['k']} trials right) {fmt(r['pass_k'], True)}  (95% interval {_span(r['pass_k_interval'])})",
        f"  escalation precision       {fmt(r['escalation_precision'], True)}",
        f"  escalation recall          {fmt(r['escalation_recall'], True)}",
        f"  cost per correct outcome   {'$' + format(r['cost_per_correct_usd'], '.4f') if r['cost_per_correct_usd'] is not None else 'n/a'}",
        f"  critical-task errors       {len(r['critical_errors'])}",
        "",
        "  by category (pass^k):",
    ]
    lines += [f"    {c:<24} {fmt(v, True):>6}  (n={r['category_tasks'][c]})" for c, v in r["by_category"].items()]
    worst = [t for t in r["per_task"] if t["pass_k"] < 1][:5]
    if worst:
        lines += ["", "  weakest tasks:"]
        lines += [f"    {t['id']:<10} {t['correct']}/{t['trials']} trials correct" for t in worst]
    if r["warnings"]:
        lines += ["", "  warnings:"] + [f"    {w}" for w in r["warnings"]]
    if fails is not None:
        lines += ["", "GATE: PASS" if not fails else "GATE: FAIL"]
        lines += [f"  - {f}" for f in fails]
    return "\n".join(lines) + "\n"


def load_report(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        report = json.load(fh)
    if not isinstance(report, dict):
        raise InputError(f"{path}: expected a report written by --json")
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Score agent trials against a golden set. No model calls.")
    ap.add_argument("golden")
    ap.add_argument("predictions")
    ap.add_argument("--k", type=int, help="k for pass^k (default: the smallest trial count per task)")
    ap.add_argument("--json", help="write the full report to this path")
    ap.add_argument("--gate", action="store_true", help="apply release gates and exit 1 on failure")
    ap.add_argument("--min-pass-k", type=float)
    ap.add_argument("--gate-on", choices=("point", "lower-bound"), default="point",
                    help="hold --min-pass-k against the measured value or the low end of its interval (default point)")
    ap.add_argument("--compare", help="an earlier --json report: list the tasks that got better or worse")
    ap.add_argument("--min-category-pass-k", type=float, help="floor for pass^k in every category")
    ap.add_argument("--min-recall", type=float, help="floor for escalation recall")
    ap.add_argument("--baseline", help="a previous --json report to compare against")
    ap.add_argument("--max-drop", type=float, default=0.02, help="allowed drop vs baseline (default 0.02)")
    args = ap.parse_args(argv)
    try:
        report = score(load_jsonl(args.golden), load_jsonl(args.predictions), args.k)
        baseline = load_report(args.baseline) if args.baseline else None
        moved = compare(report, load_report(args.compare)) if args.compare else []
    except (InputError, OSError, json.JSONDecodeError) as e:
        print(f"evalkit: {e}", file=sys.stderr)
        return 2
    fails = gate(report, args.min_pass_k, args.min_recall, baseline, args.max_drop, args.min_category_pass_k, args.gate_on) if args.gate else None
    sys.stdout.write(render(report, fails))
    if moved:
        sys.stdout.write("\n".join(["", f"compared with {args.compare}:"] + moved) + "\n")
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2)
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
