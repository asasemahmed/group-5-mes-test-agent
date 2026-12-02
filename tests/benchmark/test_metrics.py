"""Metrics with exact expected values. Denominators come from the planned runs."""

import pytest

from src.benchmark import metrics_calculator as metrics
from tests.benchmark.test_scoring import belt_facts

DETECTED = ("FAIL", {"claim": "wrong_balance", "observed_stock": 6}, 6)
UNCONFIRMED = ("FAIL", {"claim": "movement_log_wrong"}, 6)
MISSED = ("PASS", None, 6)
CORRECT = ("PASS", None, 8)
FALSE_ALARM = ("FAIL", {"claim": "wrong_balance", "observed_stock": 8}, 8)


def plan(approaches=("a1",), repeats=5, states=("clean", "defect")):
    return {"experiment_id": "exp", "planned_runs": [
        {"run_id": f"{a}-{s}-{r}", "approach": a, "scenario_id": "SP-03", "defect_state": s, "repeat": r}
        for a in approaches for s in states for r in range(1, repeats + 1)]}


def rec(run_id, state, outcome, act=10.0, judge=0.5, cost=0.002, censored=False):
    status, claim, stock = outcome if isinstance(outcome, tuple) else (outcome, None, 8)
    timing = {"phases": {"act": act, "judge": judge}, "end_to_end": act + judge + 2}
    if censored:
        timing["censored"] = True
    return {"run_id": run_id, "experiment_id": "exp", "defect_state": state, "defect_id": "DEF-03" if state == "defect" else None,
            "status": status, "claim": claim, "facts": belt_facts(stock),
            "timing": timing, "usage": {"calls": 7, "cost_usd": cost, "budget_usd": cost or 0.003, "tokens_in": 100, "tokens_out": 10}}


def full_run(clean_outcomes, defect_outcomes, approach="a1"):
    return ([rec(f"{approach}-clean-{i + 1}", "clean", o) for i, o in enumerate(clean_outcomes)] +
            [rec(f"{approach}-defect-{i + 1}", "defect", o) for i, o in enumerate(defect_outcomes)])


def test_full_plan_with_known_outcomes():
    records = full_run([CORRECT] * 4 + [FALSE_ALARM], [DETECTED] * 3 + [UNCONFIRMED, MISSED])
    summary = metrics.summarise(plan(), records, [])
    a = summary["approaches"]["a1"]
    assert (a["planned"], a["terminal"], a["pending"], summary["partial"]) == (10, 10, 0, False)
    assert a["TCR"] == 100.0
    assert a["DDR"] == 60.0                      # 3 of 5 defect runs
    assert a["DRP"] == pytest.approx(60.0)      # 3 detected of 5 FAILs (3 + 1 unconfirmed + 1 false alarm)
    assert a["FPR"] == 20.0                      # 1 of 5 clean runs
    assert a["classes"] == {"detected": 3, "unconfirmed": 1, "missed": 1, "false_alarm": 1, "correct_pass": 4, "not_completed": 0}
    assert a["time_s"] == {"n": 10, "mean": 10.5, "stdev": 0.0, "median": 10.5}
    assert a["cost_usd"]["mean"] == pytest.approx(0.002) and a["cost_usd"]["runs_with_unknown_cost"] == 0


def test_one_repeat_perfect_approach_scores_100_percent():
    summary = metrics.summarise(plan(repeats=1), full_run([CORRECT], [DETECTED]), [])
    a = summary["approaches"]["a1"]
    assert (a["TCR"], a["DDR"], a["DRP"], a["FPR"]) == (100.0, 100.0, 100.0, 0.0)


def test_filtered_plan_uses_its_own_denominators():
    summary = metrics.summarise(plan(repeats=2, states=("defect",)), full_run([], [DETECTED, MISSED]), [])
    a = summary["approaches"]["a1"]
    assert (a["planned"], a["DDR"], a["FPR"]) == (2, 50.0, None)  # no clean runs planned: FPR has no value


def test_interrupted_plan_is_partial_and_counts_pending_and_cancelled():
    records = full_run([CORRECT, CORRECT], [DETECTED])
    records.append({"run_id": "a1-defect-2", "experiment_id": "exp", "defect_state": "defect", "status": "cancelled"})
    summary = metrics.summarise(plan(), records, [])
    a = summary["approaches"]["a1"]
    assert summary["partial"] and (a["terminal"], a["cancelled"], a["pending"]) == (3, 1, 7)
    assert a["TCR"] == 30.0 and a["DDR"] == 20.0  # planned runs stay the denominator


def test_no_fail_at_all_gives_drp_none():
    a = metrics.summarise(plan(repeats=1), full_run([CORRECT], [MISSED]), [])["approaches"]["a1"]
    assert a["DRP"] is None and a["DDR"] == 0.0


def test_not_completed_runs_are_timed_separately_and_censoring_is_counted():
    records = full_run([CORRECT, "AGENT_ERROR"], [DETECTED])
    records[1] = rec("a1-clean-2", "clean", "AGENT_ERROR", act=180.0, censored=True)
    a = metrics.summarise(plan(repeats=2), records, [])["approaches"]["a1"]
    assert a["time_s"]["n"] == 2 and a["time_s"]["median"] == 10.5
    assert a["time_not_completed_s"] == {"n": 1, "mean": 180.5, "stdev": None, "median": 180.5, "censored": 1}  # one value: no spread
    assert a["TCR"] == 50.0


def test_unknown_cost_is_never_zero():
    records = full_run([CORRECT], [DETECTED])
    records[0]["usage"]["cost_usd"] = None
    a = metrics.summarise(plan(repeats=1), records, [])["approaches"]["a1"]
    assert a["cost_usd"]["mean"] == pytest.approx(0.002) and a["cost_usd"]["runs_with_unknown_cost"] == 1


def test_interventions_with_and_without_an_approach():
    interventions = [{"text": "restarted laptop"}, {"text": "fixed browser", "approach": "a1"}]
    summary = metrics.summarise(plan(repeats=1), full_run([CORRECT], [DETECTED]), interventions)
    assert summary["interventions"] == {"total": 2, "unattributed": 1}
    assert summary["approaches"]["a1"]["interventions"] == 1


def test_records_of_another_experiment_are_ignored():
    records = full_run([CORRECT], [DETECTED])
    records[0]["experiment_id"] = "other"
    a = metrics.summarise(plan(repeats=1), records, [])["approaches"]["a1"]
    assert (a["terminal"], a["pending"]) == (1, 1)


def test_helpers_return_none_for_an_empty_denominator():
    assert metrics.false_positive_rate(0, 0) is None and metrics.defect_detection_recall(1, 2) == 50.0


def test_an_approach_without_model_calls_has_no_cost_value():
    records = full_run([CORRECT], [DETECTED])
    for r in records:
        r["usage"] = {"calls": 0, "cost_usd": 0.0, "budget_usd": 0.0, "tokens_in": 0, "tokens_out": 0}
    a = metrics.summarise(plan(repeats=1), records, [])["approaches"]["a1"]
    assert a["cost_usd"]["mean"] is None and a["cost_usd"]["total_known"] == 0


def test_a_killed_run_with_its_ledger_usage_counts_in_cost_and_tokens():
    """The supervisor fills usage from the ledger for a run it had to stop (see tests/harness)."""
    records = full_run([CORRECT, "AGENT_ERROR"], [])
    records[1]["usage"] = {"calls": 15, "cost_usd": None, "budget_usd": 0.02, "tokens_in": 9000, "tokens_out": 300}
    a = metrics.summarise(plan(repeats=2, states=("clean",)), records, [])["approaches"]["a1"]
    assert a["cost_usd"]["runs_with_unknown_cost"] == 1 and a["cost_usd"]["budget_total"] == pytest.approx(0.022)
    assert a["tokens_per_run"]["mean"] == pytest.approx((110 + 9300) / 2)
