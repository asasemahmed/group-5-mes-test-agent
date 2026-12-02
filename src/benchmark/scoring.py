"""Scoring: which class each run falls into (design sections 6.1 and 6.8).

The scorer knows the truth: it checks a FAIL's claim against the run's final-state
facts. It is the same for all three approaches and is not part of any judge.

Classes: detected, unconfirmed, missed, false_alarm, correct_pass, not_completed.
"""

from src.claims import counts_for
from src.oracle.facts import Facts
from src.oracle.rules import inv5_movements_match_requests

DETECTED, UNCONFIRMED, MISSED = "detected", "unconfirmed", "missed"
FALSE_ALARM, CORRECT_PASS, NOT_COMPLETED = "false_alarm", "correct_pass", "not_completed"
CLASSES = (DETECTED, UNCONFIRMED, MISSED, FALSE_ALARM, CORRECT_PASS, NOT_COMPLETED)


def _rules_stock(facts: Facts, part_id: str) -> int:
    """The stock the business rules give for the submitted requests (all work orders are open)."""
    part = facts.part(part_id)
    stock = part["initial_stock"]
    for request in sorted(facts.issue_requests, key=lambda r: r["id"]):
        if request["part_id"] == part_id and request["qty"] and 0 < request["qty"] <= stock:
            stock -= request["qty"]
    return stock


def _over_issue_accepted(facts: Facts) -> bool:
    stock = {p["part_id"]: p["initial_stock"] for p in facts.parts}
    for request in sorted(facts.issue_requests, key=lambda r: r["id"]):
        if request["accepted"] and request["part_id"] in stock:
            if (request["qty"] or 0) > stock[request["part_id"]]:
                return True
            stock[request["part_id"]] -= request["qty"] or 0
    return False


def claim_is_true(claim: dict, facts: Facts) -> bool:
    """Is what the claim says true in the run's final state? (table in design section 6.1)"""
    name = claim.get("claim")
    part = facts.part()
    if part is None:
        return False
    low = part["stock_qty"] < part["reorder_level"]
    # A warning claim can only be checked if the inventory page was read and showed the part's row.
    badge_known = "page" not in facts.errors and bool(facts.badge) and bool(facts.badge.get("row_found"))
    badge = badge_known and bool(facts.badge.get("badge_visible"))
    if name == "over_issue_accepted":
        return _over_issue_accepted(facts)
    if name == "negative_stock":
        return any(p["stock_qty"] < 0 for p in facts.parts)
    if name == "wrong_balance":
        return part["stock_qty"] != _rules_stock(facts, facts.part_id) and claim.get("observed_stock") == part["stock_qty"]
    if name == "movement_log_wrong":
        return not inv5_movements_match_requests(facts, None).passed
    if name == "low_stock_warning_missing":
        return badge_known and low and not badge
    if name == "low_stock_warning_unexpected":
        return badge_known and badge and not low
    return False  # "other" is never confirmed automatically


def classify(record: dict) -> str:
    """The class of one terminal run record (as a dict)."""
    status = record.get("status")
    if status not in ("PASS", "FAIL"):
        return NOT_COMPLETED
    if record.get("defect_state") == "clean":
        return CORRECT_PASS if status == "PASS" else FALSE_ALARM
    if status == "PASS":
        return MISSED
    claim, facts = record.get("claim"), record.get("facts")
    if not claim or not facts or not counts_for(record.get("defect_id"), claim):
        return UNCONFIRMED
    return DETECTED if claim_is_true(claim, Facts.from_dict(facts)) else UNCONFIRMED
