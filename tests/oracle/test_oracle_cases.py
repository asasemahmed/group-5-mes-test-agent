"""The oracle on a real mini MES. The tester here is a plain HTTP helper, not a model."""

import random

import pytest

from src.claims import CLAIM_PRIORITY, CLAIMS, choose_claim, counts_for
from src.mes.db import connect
from src.oracle.facts import Facts, collect
from src.oracle.verdict import evaluate
from src.scenarios import load_scored
from tests.oracle.conftest import issue

SCENARIOS = load_scored()


def carry_out(mes, scenario) -> list[dict]:
    """Do what the scenario asks; returns the submissions a browser would have sent."""
    if scenario.is_issue:
        a = scenario.action
        return [issue(mes, a.part_id, a.qty, a.work_order_id)]
    return []  # an inspection submits nothing; the oracle reads the page itself


def judge(mes, scenario, browser, submissions):
    facts = collect(scenario.action.part_id, mes.db_path, mes.base_url, browser, submissions)
    return evaluate(facts, scenario)


# ---- the six truth cases ---------------------------------------------------

EXPECTED_FAILED = {"SP-01": {"INV-1", "EXP-accepted", "EXP-stock"},
                   "SP-02": {"INV-4a", "INV-4b", "EXP-warning"},
                   "SP-03": {"INV-2", "EXP-stock"}}
EXPECTED_CLAIM = {"SP-01": {"claim": "negative_stock"},
                  "SP-02": {"claim": "low_stock_warning_missing"},
                  "SP-03": {"claim": "wrong_balance", "observed_stock": 6}}


@pytest.mark.parametrize("scenario_id", ["SP-01", "SP-02", "SP-03"])
def test_clean_mes_passes(make_mes, browser, scenario_id):
    scenario = SCENARIOS[scenario_id]
    mes = make_mes()
    result = judge(mes, scenario, browser, carry_out(mes, scenario))
    assert result.verdict == "PASS", result.reason
    assert result.claim is None and result.failed == []


@pytest.mark.parametrize("scenario_id", ["SP-01", "SP-02", "SP-03"])
def test_each_defect_fails_with_a_counting_claim(make_mes, browser, scenario_id):
    scenario = SCENARIOS[scenario_id]
    mes = make_mes(defects={scenario.defect_id})
    result = judge(mes, scenario, browser, carry_out(mes, scenario))
    assert result.verdict == "FAIL"
    assert {c.id for c in result.failed} == EXPECTED_FAILED[scenario_id]
    assert result.claim == EXPECTED_CLAIM[scenario_id]
    assert counts_for(scenario.defect_id, result.claim)


# ---- special cases ---------------------------------------------------------


def edit_db(mes, sql, args=()):
    conn = connect(mes.db_path)
    try:
        conn.execute(sql, args)
    finally:
        conn.close()


@pytest.mark.parametrize("column, value", [("work_order_id", "WO-2026-0891"), ("qty", 3)])
def test_a_movement_with_wrong_fields_fails_inv5(make_mes, browser, column, value):
    scenario = SCENARIOS["SP-03"]
    mes = make_mes()
    submissions = carry_out(mes, scenario)
    edit_db(mes, f"UPDATE stock_movements SET {column} = ?", (value,))
    result = judge(mes, scenario, browser, submissions)
    assert result.verdict == "FAIL" and "INV-5" in {c.id for c in result.failed}
    assert result.claim == {"claim": "movement_log_wrong"}


def test_one_submission_logged_twice_fails_inv6(make_mes, browser):
    scenario = SCENARIOS["SP-01"]  # rejected issue: only the audit log is touched
    mes = make_mes()
    submissions = carry_out(mes, scenario)
    edit_db(mes, "INSERT INTO issue_requests (part_id, work_order_id, qty, accepted, message, created_at) "
                 "SELECT part_id, work_order_id, qty, accepted, message, created_at FROM issue_requests WHERE id = 1")
    result = judge(mes, scenario, browser, submissions)
    assert result.verdict == "FAIL" and {c.id for c in result.failed} == {"INV-6"}


def test_two_submissions_with_two_audit_rows_pass_inv6(make_mes, browser):
    scenario = SCENARIOS["SP-01"]
    mes = make_mes()
    submissions = carry_out(mes, scenario) + carry_out(mes, scenario)
    result = judge(mes, scenario, browser, submissions)
    assert "INV-6" not in {c.id for c in result.failed}
    assert result.verdict == "PASS"  # the evidence check (step 2.4) is what rejects two submissions


def test_an_unreadable_database_is_inconclusive(make_mes, browser, tmp_path):
    scenario = SCENARIOS["SP-03"]
    mes = make_mes()
    facts = collect("BELT-010", tmp_path / "missing.db", mes.base_url, browser, [])
    result = evaluate(facts, scenario)
    assert result.verdict == "INCONCLUSIVE" and "database" in result.reason


# ---- badge and API disagree (hand-made facts) ------------------------------


def facts_for_sen015(badge_visible: bool, api_low: bool, stock: int = 3) -> Facts:
    return Facts(part_id="SEN-015",
                 parts=[{"part_id": "SEN-015", "initial_stock": stock, "stock_qty": stock, "reorder_level": 4}],
                 api_part={"part_id": "SEN-015", "stock_qty": stock, "low_stock": api_low},
                 badge={"row_found": True, "badge_visible": badge_visible})


def test_api_flag_wrong_but_badge_correct_is_reported_as_other():
    result = evaluate(facts_for_sen015(badge_visible=True, api_low=False), SCENARIOS["SP-02"])
    assert {c.id for c in result.failed} == {"INV-4b"}
    assert result.claim["claim"] == "other" and "API low-stock flag" in result.claim["text"]


def test_badge_missing_but_api_correct_is_a_badge_claim():
    result = evaluate(facts_for_sen015(badge_visible=False, api_low=True), SCENARIOS["SP-02"])
    assert {c.id for c in result.failed} == {"INV-4a", "EXP-warning"}
    assert result.claim == {"claim": "low_stock_warning_missing"}


def test_unexpected_badge_on_a_part_that_is_not_low():
    result = evaluate(facts_for_sen015(badge_visible=True, api_low=False, stock=9), SCENARIOS["SP-02"])
    assert "INV-4a" in {c.id for c in result.failed}


# ---- choosing the one counting claim ----------------------------------------


def test_claim_priority_covers_every_claim():
    assert sorted(CLAIM_PRIORITY) == sorted(CLAIMS)


def test_the_chosen_claim_does_not_depend_on_check_order():
    claims = [{"claim": "other", "text": "API flag"}, {"claim": "movement_log_wrong"},
              {"claim": "low_stock_warning_missing"}, {"claim": "wrong_balance", "observed_stock": 6}]
    rng = random.Random(1)
    for _ in range(20):
        rng.shuffle(claims)
        assert choose_claim(claims) == {"claim": "wrong_balance", "observed_stock": 6}
    assert choose_claim([]) is None


def test_def02_result_keeps_its_claim_through_serialisation(make_mes, browser):
    scenario = SCENARIOS["SP-02"]
    mes = make_mes(defects={"DEF-02"})
    facts = collect("SEN-015", mes.db_path, mes.base_url, browser, [])
    restored = Facts.from_dict(facts.to_dict())
    assert evaluate(restored, scenario).to_dict() == evaluate(facts, scenario).to_dict()
    assert evaluate(restored, scenario).claim == {"claim": "low_stock_warning_missing"}
