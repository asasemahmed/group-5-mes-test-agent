"""Scoring with hand-made records and facts."""

import pytest

from src.benchmark.scoring import claim_is_true, classify
from src.oracle.facts import Facts


def belt_facts(stock: int, movements=None) -> dict:
    """SP-03 after one accepted issue of 2 belts (initial 10)."""
    return Facts(part_id="BELT-010",
                 parts=[{"part_id": "BELT-010", "initial_stock": 10, "stock_qty": stock, "reorder_level": 3}],
                 issue_requests=[{"id": 1, "part_id": "BELT-010", "work_order_id": "WO-2026-0903", "qty": 2, "accepted": 1}],
                 movements=movements if movements is not None else
                 [{"id": 1, "request_id": 1, "part_id": "BELT-010", "work_order_id": "WO-2026-0903", "qty": 2, "movement_type": "ISSUE"}],
                 api_part={"stock_qty": stock, "low_stock": False}, badge={"row_found": True, "badge_visible": False}).to_dict()


def bearing_facts(stock: int, accepted: int) -> dict:
    """SP-01 after asking for 3 bearings (initial 2)."""
    return Facts(part_id="BRG-6205",
                 parts=[{"part_id": "BRG-6205", "initial_stock": 2, "stock_qty": stock, "reorder_level": 5}],
                 issue_requests=[{"id": 1, "part_id": "BRG-6205", "work_order_id": "WO-2026-0891", "qty": 3, "accepted": accepted}],
                 movements=[{"id": 1, "request_id": 1, "part_id": "BRG-6205", "work_order_id": "WO-2026-0891", "qty": 3,
                             "movement_type": "ISSUE"}] if accepted else [],
                 api_part={"stock_qty": stock, "low_stock": True}, badge={"row_found": True, "badge_visible": True}).to_dict()


def sensor_facts(badge_visible: bool) -> dict:
    return Facts(part_id="SEN-015", parts=[{"part_id": "SEN-015", "initial_stock": 3, "stock_qty": 3, "reorder_level": 4}],
                 api_part={"stock_qty": 3, "low_stock": badge_visible}, badge={"row_found": True, "badge_visible": badge_visible}).to_dict()


def record(state, status, claim=None, facts=None, defect_id="DEF-03"):
    return {"defect_state": state, "defect_id": defect_id if state == "defect" else None, "status": status,
            "claim": claim, "facts": facts}


@pytest.mark.parametrize("claim, expected", [
    ({"claim": "wrong_balance", "observed_stock": 6}, "detected"),
    ({"claim": "wrong_balance", "observed_stock": 7}, "unconfirmed"),   # wrong number
    ({"claim": "movement_log_wrong"}, "unconfirmed"),                    # does not count for DEF-03, and is false
    ({"claim": "other", "text": "stock looks off"}, "unconfirmed"),
])
def test_def03_claims(claim, expected):
    assert classify(record("defect", "FAIL", claim, belt_facts(6))) == expected


@pytest.mark.parametrize("claim", [{"claim": "over_issue_accepted"}, {"claim": "negative_stock"},
                                   {"claim": "wrong_balance", "observed_stock": -1}])
def test_def01_claims_that_count(claim):
    assert classify(record("defect", "FAIL", claim, bearing_facts(-1, accepted=1), "DEF-01")) == "detected"


def test_def02_claim_that_counts():
    assert classify(record("defect", "FAIL", {"claim": "low_stock_warning_missing"}, sensor_facts(False), "DEF-02")) == "detected"
    # a true-looking claim is not confirmed when the warning is in fact visible
    assert classify(record("defect", "FAIL", {"claim": "low_stock_warning_missing"}, sensor_facts(True), "DEF-02")) == "unconfirmed"


def test_other_classes():
    assert classify(record("defect", "FAIL", {"claim": "wrong_balance", "observed_stock": 6}, None)) == "unconfirmed"  # facts missing
    assert classify(record("defect", "PASS", facts=belt_facts(6))) == "missed"
    assert classify(record("clean", "FAIL", {"claim": "wrong_balance", "observed_stock": 8}, belt_facts(8))) == "false_alarm"
    assert classify(record("clean", "PASS", facts=belt_facts(8))) == "correct_pass"
    for status in ("AGENT_ERROR", "INCONCLUSIVE", "cancelled"):
        assert classify(record("defect", status)) == "not_completed"


def test_claim_truth_on_a_correct_run():
    facts = Facts.from_dict(belt_facts(8))
    assert not claim_is_true({"claim": "wrong_balance", "observed_stock": 8}, facts)
    assert not claim_is_true({"claim": "negative_stock"}, facts)
    assert not claim_is_true({"claim": "over_issue_accepted"}, facts)
    assert not claim_is_true({"claim": "movement_log_wrong"}, facts)
    assert claim_is_true({"claim": "movement_log_wrong"}, Facts.from_dict(belt_facts(8, movements=[])))
    assert not claim_is_true({"claim": "low_stock_warning_unexpected"}, facts)


def test_rejected_over_issue_is_not_an_accepted_over_issue():
    facts = Facts.from_dict(bearing_facts(2, accepted=0))
    assert not claim_is_true({"claim": "over_issue_accepted"}, facts)
    assert not claim_is_true({"claim": "wrong_balance", "observed_stock": 2}, facts)


def test_a_warning_claim_that_could_not_be_checked_is_unconfirmed():
    """Design 6.8: a claim that cannot be checked because facts are missing is an unconfirmed report."""
    claim = {"claim": "low_stock_warning_missing"}
    unread = sensor_facts(False) | {"badge": None, "errors": {"page": "TimeoutError: goto"}}
    no_row = sensor_facts(False) | {"badge": {"row_found": False, "badge_visible": False}}
    for facts in (unread, no_row):
        assert classify(record("defect", "FAIL", claim, facts, "DEF-02")) == "unconfirmed"
        assert not claim_is_true({"claim": "low_stock_warning_unexpected"}, Facts.from_dict(facts))
