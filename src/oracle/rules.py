"""The oracle's checks (design section 6.5). Each works on a Facts snapshot only."""

from collections import Counter
from dataclasses import asdict, dataclass

from src.oracle.facts import Facts


@dataclass(frozen=True)
class CheckResult:
    id: str
    passed: bool
    detail: str = ""
    claim: dict | None = None   # what a failure says is wrong (src/claims.py)

    def to_dict(self) -> dict:
        return asdict(self)


def _ok(check_id: str, detail: str = "") -> CheckResult:
    return CheckResult(check_id, True, detail)


def _fail(check_id: str, detail: str, claim: dict) -> CheckResult:
    return CheckResult(check_id, False, detail, claim)


def _qty(value) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def inv1_no_negative_stock(facts: Facts, scenario) -> CheckResult:
    negative = [f"{p['part_id']}={p['stock_qty']}" for p in facts.parts if p["stock_qty"] < 0]
    if negative:
        return _fail("INV-1", f"negative stock: {', '.join(negative)}", {"claim": "negative_stock"})
    return _ok("INV-1")


def inv2_balance_follows_accepted_issues(facts: Facts, scenario) -> CheckResult:
    issued = Counter()
    for request in facts.issue_requests:
        if request["accepted"]:
            issued[request["part_id"]] += request["qty"] or 0
    wrong = [p for p in facts.parts if p["stock_qty"] != p["initial_stock"] - issued[p["part_id"]]]
    if not wrong:
        return _ok("INV-2")
    detail = ", ".join(f"{p['part_id']} is {p['stock_qty']}, rules give {p['initial_stock'] - issued[p['part_id']]}" for p in wrong)
    scenario_part = next((p for p in wrong if p["part_id"] == facts.part_id), None)
    if scenario_part is not None:
        return _fail("INV-2", detail, {"claim": "wrong_balance", "observed_stock": scenario_part["stock_qty"]})
    return _fail("INV-2", detail, {"claim": "other", "text": f"wrong balance of another part: {detail}"})


def inv3_api_matches_database(facts: Facts, scenario) -> CheckResult:
    part = facts.part()
    if part["stock_qty"] != facts.api_part["stock_qty"]:
        detail = f"API says {facts.api_part['stock_qty']}, database {part['stock_qty']}"
        return _fail("INV-3", detail, {"claim": "other", "text": f"API stock differs from the database: {detail}"})
    return _ok("INV-3")


def inv4a_badge_matches_rule(facts: Facts, scenario) -> CheckResult:
    part = facts.part()
    low = part["stock_qty"] < part["reorder_level"]
    visible = bool(facts.badge and facts.badge.get("badge_visible"))
    if low and not visible:
        return _fail("INV-4a", f"{part['part_id']} is low ({part['stock_qty']} < {part['reorder_level']}) but shows no warning",
                     {"claim": "low_stock_warning_missing"})
    if visible and not low:
        return _fail("INV-4a", f"{part['part_id']} is not low but shows a warning", {"claim": "low_stock_warning_unexpected"})
    return _ok("INV-4a")


def inv4b_api_flag_matches_rule(facts: Facts, scenario) -> CheckResult:
    part = facts.part()
    low = part["stock_qty"] < part["reorder_level"]
    if bool(facts.api_part.get("low_stock")) != low:
        detail = f"API low_stock={facts.api_part.get('low_stock')}, but stock {part['stock_qty']} vs reorder level {part['reorder_level']}"
        return _fail("INV-4b", detail, {"claim": "other", "text": f"API low-stock flag is wrong: {detail}"})
    return _ok("INV-4b")


def inv5_movements_match_requests(facts: Facts, scenario) -> CheckResult:
    by_request: dict[int, list[dict]] = {}
    for movement in facts.movements:
        by_request.setdefault(movement["request_id"], []).append(movement)
    problems = []
    request_ids = set()
    for request in facts.issue_requests:
        request_ids.add(request["id"])
        movements = by_request.get(request["id"], [])
        if not request["accepted"]:
            if movements:
                problems.append(f"rejected request {request['id']} has {len(movements)} movement(s)")
            continue
        if len(movements) != 1:
            problems.append(f"accepted request {request['id']} has {len(movements)} movements")
            continue
        m = movements[0]
        if (m["part_id"], m["work_order_id"], m["qty"], m["movement_type"]) != (request["part_id"], request["work_order_id"], request["qty"], "ISSUE"):
            problems.append(f"movement {m['id']} does not match request {request['id']}")
    orphans = sorted(set(by_request) - request_ids)
    if orphans:
        problems.append(f"movements for unknown requests {orphans}")
    if problems:
        return _fail("INV-5", "; ".join(problems), {"claim": "movement_log_wrong"})
    return _ok("INV-5")


def inv6_audit_matches_browser(facts: Facts, scenario) -> CheckResult:
    logged = Counter((r["part_id"], r["work_order_id"], r["qty"]) for r in facts.issue_requests)
    sent = Counter((s.get("part_id", "").strip(), s.get("work_order_id", "").strip(), _qty(s.get("qty"))) for s in facts.submissions)
    if logged != sent:
        detail = f"the browser sent {sum(sent.values())} issue form(s), the audit log has {sum(logged.values())} row(s)"
        if sum(sent.values()) == sum(logged.values()):
            detail = "the audit log content differs from what the browser sent"
        return _fail("INV-6", detail, {"claim": "other", "text": detail})
    return _ok("INV-6")


def exp_expected_outcome(facts: Facts, scenario) -> list[CheckResult]:
    expected = scenario.expected
    part = facts.part()
    results = []
    if scenario.is_issue:
        action = scenario.action
        request = next((r for r in facts.issue_requests
                        if (r["part_id"], r["work_order_id"], r["qty"]) == (action.part_id, action.work_order_id, action.qty)), None)
        accepted = bool(request and request["accepted"])
        if accepted != expected["issue_accepted"]:
            claim = ({"claim": "over_issue_accepted"} if accepted
                     else {"claim": "other", "text": "a valid issue was rejected"})
            results.append(_fail("EXP-accepted", f"issue accepted={accepted}, expected {expected['issue_accepted']}", claim))
        else:
            results.append(_ok("EXP-accepted"))
        if part["stock_qty"] != expected["stock_after"]:
            results.append(_fail("EXP-stock", f"{part['part_id']} stock is {part['stock_qty']}, expected {expected['stock_after']}",
                                 {"claim": "wrong_balance", "observed_stock": part["stock_qty"]}))
        else:
            results.append(_ok("EXP-stock"))
    else:
        visible = bool(facts.badge and facts.badge.get("badge_visible"))
        if visible != expected["low_stock_warning"]:
            claim = {"claim": "low_stock_warning_missing" if expected["low_stock_warning"] else "low_stock_warning_unexpected"}
            results.append(_fail("EXP-warning", f"warning visible={visible}, expected {expected['low_stock_warning']}", claim))
        else:
            results.append(_ok("EXP-warning"))
    return results


INVARIANTS = (
    inv1_no_negative_stock,
    inv2_balance_follows_accepted_issues,
    inv3_api_matches_database,
    inv4a_badge_matches_rule,
    inv4b_api_flag_matches_rule,
    inv5_movements_match_requests,
    inv6_audit_matches_browser,
)


def run_checks(facts: Facts, scenario) -> list[CheckResult]:
    return [check(facts, scenario) for check in INVARIANTS] + exp_expected_outcome(facts, scenario)
