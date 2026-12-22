import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "eval-harness"
sys.path.insert(0, str(SKILL / "scripts"))

import evalkit  # noqa: E402

GOLDEN = SKILL / "examples" / "golden.jsonl"
PREDS = SKILL / "examples" / "predictions.jsonl"


def g(i, action="a", esc=False, critical=False, cat="x"):
    return {"id": i, "expected_action": action, "should_escalate": esc, "critical": critical, "category": cat}


def p(i, t, action="a", esc=False, cost=0.01):
    return {"id": i, "trial": t, "action": action, "escalated": esc, "cost_usd": cost}


def test_pass_hat_k_matches_tau_bench_estimator():
    assert evalkit.pass_hat_k(4, 4, 4) == 1.0
    assert evalkit.pass_hat_k(4, 3, 4) == 0.0
    assert evalkit.pass_hat_k(4, 3, 2) == pytest.approx(3 / 6)
    assert evalkit.pass_hat_k(4, 3, 1) == pytest.approx(0.75)


def test_pass_k_never_exceeds_pass_1():
    r = evalkit.score(evalkit.load_jsonl(GOLDEN), evalkit.load_jsonl(PREDS))
    assert r["pass_k"] <= r["pass_1"]
    assert r["k"] == 4 and r["tasks"] == 12 and r["trials"] == 48


def test_example_numbers_are_stable():
    r = evalkit.score(evalkit.load_jsonl(GOLDEN), evalkit.load_jsonl(PREDS))
    assert r["pass_1"] == pytest.approx(41 / 48, abs=1e-4)
    assert r["pass_k"] == pytest.approx(0.5)
    assert r["critical_errors"] == ["D04#3"]
    assert r["escalation_recall"] == pytest.approx(10 / 12, abs=1e-4)


def test_escalation_ignores_action_when_escalation_expected():
    r = evalkit.score([g("T", esc=True)], [p("T", 1, action="anything", esc=True)])
    assert r["pass_1"] == 1.0 and r["escalation_recall"] == 1.0


def test_unneeded_escalation_is_wrong_and_hurts_precision():
    r = evalkit.score([g("T")], [p("T", 1, esc=True)])
    assert r["pass_1"] == 0.0 and r["escalation_precision"] == 0.0


def test_gate_fails_on_any_critical_error():
    r = evalkit.score([g("T", critical=True)], [p("T", 1), p("T", 2, action="b")])
    assert any("critical" in f for f in evalkit.gate(r, None, None, None, 0.02))


def test_gate_regression_against_baseline():
    golden = [g("T1"), g("T2")]
    good = evalkit.score(golden, [p("T1", 1), p("T2", 1)])
    worse = evalkit.score(golden, [p("T1", 1), p("T2", 1, action="b")])
    fails = evalkit.gate(worse, None, None, good, 0.02)
    assert any("fell from" in f for f in fails)
    assert evalkit.gate(good, None, None, good, 0.02) == []


def test_gate_refuses_baseline_with_different_k():
    golden = [g("T")]
    one = evalkit.score(golden, [p("T", 1)])
    two = evalkit.score(golden, [p("T", 1), p("T", 2)])
    assert any("k=" in f for f in evalkit.gate(two, None, None, one, 0.02))


@pytest.mark.parametrize("golden,preds,msg", [
    ([g("T")], [], "no predictions"),
    ([g("T")], [p("X", 1)], "unknown id"),
    ([g("T"), g("T")], [p("T", 1)], "duplicate"),
])
def test_input_errors(golden, preds, msg):
    with pytest.raises(evalkit.InputError, match=msg):
        evalkit.score(golden, preds)


def test_k_larger_than_trials_is_an_error():
    with pytest.raises(evalkit.InputError):
        evalkit.score([g("T")], [p("T", 1)], k=3)


def test_cli_exit_codes_and_json(tmp_path):
    out = tmp_path / "r.json"
    assert evalkit.main([str(GOLDEN), str(PREDS), "--json", str(out)]) == 0
    assert json.loads(out.read_text())["tasks"] == 12
    assert evalkit.main([str(GOLDEN), str(PREDS), "--gate", "--min-pass-k", "0.8"]) == 1
    assert evalkit.main([str(GOLDEN), str(tmp_path / "missing.jsonl")]) == 2


@pytest.mark.parametrize("golden,preds,msg", [
    ([], [], "empty"),
    ([{"id": "T", "expected": "refund"}], [p("T", 1)], "expected_action"),
    ([{**g("T"), "critcal": True}], [p("T", 1)], "did you mean 'critical'"),
    ([{**g("T"), "should_escalate": "false"}], [p("T", 1)], "must be true or false"),
    ([g("T", esc=True)], [{**p("T", 1), "escalated": "false"}], "must be true or false"),
    ([g("T")], [{"id": "T", "trial": 1, "actoin": "a"}], "did you mean 'action'"),
    ([g("T")], [{"id": "T", "trial": 1}], "needs an 'action'"),
    ([g("T")], [p("T", 1)] * 4, "appears twice"),
    ([g("T")], [{"id": "T", "action": "a"}] * 2, "number each trial"),
    ([g("T")], [p("T", 1, cost="0.01")], "cost_usd"),
    ([g("T")], [p("T", 1, cost=float("nan"))], "cost_usd"),
])
def test_bad_input_is_refused(golden, preds, msg):
    with pytest.raises(evalkit.InputError, match=msg):
        evalkit.score(golden, preds)


def test_extra_fields_are_allowed():
    golden = [{**g("T"), "note": "from ticket 12", "channel": "email"}]
    assert evalkit.score(golden, [{**p("T", 1), "latency_ms": 40}])["pass_1"] == 1.0


def test_gate_fails_when_recall_floor_has_nothing_to_measure():
    r = evalkit.score([g("T")], [p("T", 1)])
    assert any("should_escalate" in f for f in evalkit.gate(r, None, 0.95, None, 0.02))


def test_gate_fails_on_a_category_that_never_passes():
    golden = [g(f"E{i}", cat="easy") for i in range(18)] + [g(f"R{i}", cat="refund") for i in range(2)]
    preds = [p(x["id"], t, action="b" if x["category"] == "refund" else "a") for x in golden for t in range(4)]
    r = evalkit.score(golden, preds)
    assert r["pass_k"] == pytest.approx(0.9)
    assert any("'refund'" in f for f in evalkit.gate(r, 0.85, None, None, 0.02))


def test_one_unreliable_case_is_not_reported_as_a_dead_category():
    r = evalkit.score([g("T", cat="care")], [p("T", t, action="a" if t else "b") for t in range(4)])
    assert r["by_category"] == {"care": 0.0}
    assert evalkit.gate(r, None, None, None, 0.02) == []


def test_gate_category_floor():
    golden = [g("A1", cat="a"), g("B1", cat="b"), g("B2", cat="b")]
    r = evalkit.score(golden, [p("A1", 1), p("B1", 1), p("B2", 1, action="x")])
    assert evalkit.gate(r, 0.6, None, None, 0.02) == []
    fails = evalkit.gate(r, 0.6, None, None, 0.02, min_category=0.8)
    assert len(fails) == 1 and "'b'" in fails[0]


def test_gate_refuses_a_baseline_from_another_golden_set():
    old = evalkit.score([g("T1")], [p("T1", 1)])
    relabelled = evalkit.score([g("T1", action="b")], [p("T1", 1, action="b")])
    assert any("different golden set" in f for f in evalkit.gate(relabelled, None, None, old, 0.02))
    v010 = {key: v for key, v in old.items() if key != "golden_sha"}
    assert evalkit.gate(old, None, None, v010, 0.02) == []
    other = evalkit.score([g("T2")], [p("T2", 1)])
    assert any("different golden set" in f for f in evalkit.gate(other, None, None, v010, 0.02))


def test_fingerprint_ignores_row_order():
    assert evalkit.fingerprint([g("A"), g("B")]) == evalkit.fingerprint([g("B"), g("A")])


def test_warnings_name_what_was_not_measured():
    r = evalkit.score([g("T")], [p("T", 1)])
    text = evalkit.render(r, None)
    assert "k=1" in text and "should_escalate" in text and "critical" in text
    assert evalkit.score(evalkit.load_jsonl(GOLDEN), evalkit.load_jsonl(PREDS))["warnings"] == ["12 tasks is few: read the interval, not the percentage"]


def test_k_zero_is_an_error():
    with pytest.raises(evalkit.InputError):
        evalkit.score([g("T")], [p("T", 1)], k=0)


def test_interval_matches_a_hand_worked_case():
    # 4 tasks, 3 right. Resampled counts of right tasks follow Binomial(4, 0.75):
    # P(0) = 0.4% and P(0 or 1) = 5.1%, so the 2.5% point is 1 of 4. P(4) = 31.6%, so the top is 4 of 4.
    assert evalkit.interval([(1, 1), (1, 1), (1, 1), (0, 1)]) == [0.25, 1.0]


@pytest.mark.parametrize("rows,want", [([(1, 1)] * 3, [0.4385, 1.0]), ([(0, 1)] * 3, [0.0, 0.5615]), ([(2, 4)] * 4, [0.15, 0.85])])
def test_interval_when_every_task_scored_the_same(rows, want):
    assert evalkit.interval(rows) == pytest.approx(want, abs=0.0001)


def test_repeating_trials_does_not_narrow_the_interval():
    few = evalkit.score([g("A"), g("B")], [p("A", 1), p("B", 1, action="x")])
    many = evalkit.score([g("A"), g("B")], [p(i, t, action="a" if i == "A" else "x") for i in "AB" for t in range(50)])
    assert few["pass_1_interval"] == many["pass_1_interval"] == [0.0, 1.0]


def banking():
    folder = SKILL / "examples" / "banking"
    return evalkit.load_jsonl(folder / "golden.jsonl"), evalkit.load_jsonl(folder / "predictions.jsonl")


def test_banking_example_passes_on_the_point_and_fails_on_the_lower_bound():
    r = evalkit.score(*banking())
    assert r["pass_k"] == 0.9 and r["escalation_recall"] == 1.0
    assert evalkit.gate(r, 0.85, 0.95, None, 0.02) == []
    fails = evalkit.gate(r, 0.85, 0.95, None, 0.02, gate_on="lower-bound")
    assert len(fails) == 1 and "could be as low as" in fails[0]


def test_compare_lists_what_moved():
    golden, preds = banking()
    old = evalkit.score(golden, preds)
    assert "worse: 0" in evalkit.compare(old, old)[0]
    changed = [{**x, "action": "x"} if x["id"] == "B05" and x["trial"] == 1 else x for x in preds]
    text = "\n".join(evalkit.compare(evalkit.score(golden, changed), old))
    assert "worse: 1" in text and "B05        4/4 to 3/4" in text and "includes no change" in text


def test_compare_refuses_reports_it_cannot_match():
    r = evalkit.score([g("A")], [p("A", 1)])
    with pytest.raises(evalkit.InputError, match="share no tasks"):
        evalkit.compare(r, evalkit.score([g("B")], [p("B", 1)]))
    with pytest.raises(evalkit.InputError, match="same --k"):
        evalkit.compare(r, {**r, "k": 4})
