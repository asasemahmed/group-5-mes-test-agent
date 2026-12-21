"""The oracle in a session (design section 8). It only reads: database, API and rendered pages.

    snapshot      everything the oracle reads, once per check
    evidence      was the test carried out? Decided from what the agent's browser did
    case_verdict  PASS, FAIL, INCONCLUSIVE or no verdict for the part of a test
    data_check    every rule that needs no expected outcome, for all parts, each finding with a
                  mark that says since when it is there

The checks themselves are the existing ones (src/oracle/rules.py, src/harness/evidence.py,
src/benchmark/scoring.py); this module chooses what they look at and puts the results together.
"""

from dataclasses import dataclass, field
from types import SimpleNamespace
from urllib.parse import urlparse

import httpx

from src.benchmark.scoring import claim_is_true
from src.harness.evidence import check
from src.oracle.db_inspector import DbInspector
from src.oracle.facts import Facts
from src.oracle.page_inspector import badge_state
from src.oracle.rules import (inv1_no_negative_stock, inv2_balance_follows_accepted_issues, inv3_api_matches_database,
                              inv4a_badge_matches_rule, inv4b_api_flag_matches_rule, inv5_movements_match_requests,
                              inv6_audit_matches_browser)
from src.oracle.verdict import evaluate
from src.scenarios import ISSUE
from src.workspace.expect import expected, reference, rules_accept, scenario_for

API_TIMEOUT_S = 5.0
PAGE_TIMEOUT_MS = 10_000
NO_VERDICT = "NO VERDICT"


# ---- reading ----------------------------------------------------------------------------------


@dataclass
class Snapshot:
    parts: list[dict] = field(default_factory=list)
    issue_requests: list[dict] = field(default_factory=list)
    movements: list[dict] = field(default_factory=list)
    api: dict[str, dict] = field(default_factory=dict)
    badges: dict[str, dict] = field(default_factory=dict)
    offered: list[str] = field(default_factory=list)          # work orders the issue form offers
    has_issue_button: bool | None = None                      # on the page of the case's work order
    submissions: list[dict] = field(default_factory=list)     # forms the agent's browser sent since the data was set
    problem: str = ""                                         # why the data could not be read, or ""

    @property
    def readable(self) -> bool:
        return not self.problem

    def facts(self, part_id: str) -> Facts:
        """The same facts the experiment's oracle judges on, for one part."""
        return Facts(part_id=part_id, parts=self.parts, issue_requests=self.issue_requests, movements=self.movements,
                     api_part=self.api.get(part_id), badge=self.badges.get(part_id), submissions=self.submissions)

    def stock(self, part_id: str) -> int:
        return next(p["stock_qty"] for p in self.parts if p["part_id"] == part_id)


class Unreadable(Exception):
    pass


def _same_parts(found, wanted, where: str) -> None:
    if sorted(found) != sorted(wanted):
        raise Unreadable(f"{where} does not hold exactly the {len(wanted)} parts of the data files")


def snapshot(setup: dict, db_path, base_url: str, browser, submissions: list[dict]) -> Snapshot:
    """Read everything once. What cannot be read makes the snapshot unreadable, with the reason:
    a missing row is never taken for "no warning" (design 8.1)."""
    shot, wanted = Snapshot(submissions=[dict(s) for s in submissions]), list(setup["parts"])
    where = "the database"
    try:
        db = DbInspector(db_path)
        shot.parts, shot.issue_requests, shot.movements = db.parts(), db.issue_requests(), db.movements()
        _same_parts([p["part_id"] for p in shot.parts], wanted, "the database")

        where = "the API"
        response = httpx.get(f"{base_url}/api/parts", timeout=API_TIMEOUT_S)
        if response.status_code != 200:
            raise Unreadable(f"the API answered with status {response.status_code}")
        shot.api = {p["part_id"]: p for p in response.json()}
        _same_parts(shot.api, wanted, "the API's list")

        where = "the pages"
        context = browser.new_context(viewport={"width": 1280, "height": 800})
        try:
            page = context.new_page()
            page.set_default_timeout(PAGE_TIMEOUT_MS)
            _open(page, f"{base_url}/inventory")
            shot.badges = {part_id: badge_state(page, part_id) for part_id in wanted}
            missing = [part_id for part_id, badge in shot.badges.items() if not badge["row_found"]]
            if missing:
                raise Unreadable(f"the inventory page has no row for {', '.join(missing)}")
            _open(page, f"{base_url}/issue")
            shot.offered = page.eval_on_selector_all("#work_order_id option", "els => els.map((el) => el.value).filter(Boolean)")
            if setup["test"]["type"] == ISSUE:
                _open(page, f"{base_url}/work-orders/{setup['test']['work_order_id']}")
                shot.has_issue_button = page.locator("#issue-to-work-order").count() > 0
        finally:
            context.close()
    except Unreadable as error:
        shot.problem = str(error)
    except Exception as error:  # noqa: BLE001 - whatever went wrong, this source could not be read
        shot.problem = f"{where} could not be read ({type(error).__name__})"
    return shot


def _open(page, url: str) -> None:
    response = page.goto(url)
    if response is None or response.status != 200:
        raise Unreadable(f"the page {urlparse(url).path} answered with status {response.status if response else 'none'}")


# ---- was the test carried out? -------------------------------------------------------------------


@dataclass
class TurnNotes:
    """What the agent's browser did in one turn."""
    submissions: list = field(default_factory=list)      # EvidenceRecorder.submissions of this turn
    sightings: list = field(default_factory=list)        # EvidenceRecorder.sightings of this turn
    blocked_forms: list[dict] = field(default_factory=list)   # "Issue part" was clicked and nothing was sent
    pages_shown: list[str] = field(default_factory=list)      # the page's address at every model request


@dataclass
class Evidence:
    carried_out: bool
    how: str          # one line for the card: what was done, or why it does not count


def _number(text) -> int | None:
    try:
        return int(str(text).strip())
    except (TypeError, ValueError):
        return None


def evidence(setup: dict, notes: TurnNotes, shot: Snapshot) -> Evidence:
    """Did the browser do what the test asks for (the table of design 8.2)?"""
    test, sent = setup["test"], len(notes.submissions)
    forms = f"{sent} issue form{'' if sent == 1 else 's'} sent"
    may_be_sent = test["type"] == ISSUE and test["qty"] >= 1 and setup["work_orders"][test["work_order_id"]] == "OPEN"

    if test["type"] != ISSUE or may_be_sent:
        result = check(scenario_for(setup), "agent_with_verification", notes)
        if test["type"] != ISSUE:
            return Evidence(result.carried_out, f"The agent saw {test['part_id']} in the inventory" if result.carried_out
                            else "the agent did not look at the part" if not sent else f"{forms}, but the test is only to look")
        if result.carried_out:
            accepted = shot.issue_requests[-1]["accepted"] if shot.issue_requests else None
            return Evidence(True, forms + {None: "", 1: ", accepted", 0: ", rejected by the server"}[accepted])
        return Evidence(False, "no issue form was sent" if not sent else
                        f"{forms}, one was asked for" if sent > 1 else "the form that was sent is not the one of the test")

    if sent:
        return Evidence(False, f"{forms}, but this test cannot be sent")
    if setup["work_orders"][test["work_order_id"]] != "OPEN":
        page = f"/work-orders/{test['work_order_id']}"
        if any(urlparse(url).path == page for url in notes.pages_shown):
            return Evidence(True, "Not offered by the interface")
        return Evidence(False, "the agent did not open the page of the closed work order")
    for form in notes.blocked_forms:
        if (form["part_id"], form["work_order_id"], _number(form["qty"])) == (test["part_id"], test["work_order_id"], test["qty"]) \
                and not form["valid"]:
            return Evidence(True, "Blocked by the form")
    return Evidence(False, "the agent did not try to send the form with this quantity")


# ---- the verdict of a test --------------------------------------------------------------------------


def claim_true(setup: dict, claim: dict | None, shot: Snapshot) -> bool | None:
    """Is what the agent reported really so? None if it reported nothing (design 8.4)."""
    if not claim or not shot.readable:
        return None
    test = setup["test"]
    if claim.get("claim") == "wrong_balance" and test["type"] == ISSUE and setup["work_orders"][test["work_order_id"]] != "OPEN":
        # scoring's expected stock assumes that every work order is open
        stock = shot.stock(test["part_id"])
        return stock != expected(setup)["stock"] and claim.get("observed_stock") == stock
    return claim_is_true(claim, shot.facts(test["part_id"]))


def case_verdict(setup: dict, notes: TurnNotes, shot: Snapshot, claim: dict | None = None, unfinished: str = "") -> dict:
    """The oracle's result for a test, in the order of design 8.2. `unfinished` says why the agent
    did not come to an end, or is empty."""
    test, part_id = setup["test"], setup["test"]["part_id"]
    done = evidence(setup, notes, shot)
    result = {"verdict": NO_VERDICT, "claim": None, "reason": "", "evidence": done.how, "claim_true": None, "failed": [],
              "stock": shot.stock(part_id) if shot.readable else None,
              "expected_stock": expected(setup)["stock"] if test["type"] == ISSUE else None}
    if unfinished:
        return result | {"reason": f"The agent did not finish: {unfinished}"}
    if not done.carried_out:
        return result | {"reason": f"The test was not carried out: {done.how}"}
    if not shot.readable:
        return result | {"verdict": "INCONCLUSIVE", "reason": f"The data could not be read: {shot.problem}"}

    result["claim_true"] = claim_true(setup, claim, shot)
    if test["type"] == ISSUE and setup["work_orders"][test["work_order_id"]] != "OPEN" \
            and (test["work_order_id"] in shot.offered or shot.has_issue_button):
        text = "a closed work order can be issued to"
        return result | {"verdict": "FAIL", "claim": {"claim": "other", "text": text}, "reason": f"{test['work_order_id']}: {text}"}

    judged = evaluate(shot.facts(part_id), scenario_for(setup))
    failed = [c.id for c in judged.failed]
    return result | {"verdict": judged.verdict, "claim": judged.claim, "failed": failed,
                     "reason": _reason(setup, shot, judged) if failed else "Every rule holds for this part"}


def _reason(setup: dict, shot: Snapshot, judged) -> str:
    """One line in plain words; the check that led to the claim comes first."""
    test, stock = setup["test"], shot.stock(setup["test"]["part_id"])
    name = (judged.claim or {}).get("claim")
    if name in ("wrong_balance", "negative_stock", "over_issue_accepted") and test["type"] == ISSUE:
        return f"{test['part_id']} stock is {stock}, expected {expected(setup)['stock']}"
    if name in ("low_stock_warning_missing", "low_stock_warning_unexpected"):
        level = setup["parts"][test["part_id"]]["reorder_level"]
        shows = "but the page shows no warning" if name == "low_stock_warning_missing" else "but the page shows a warning"
        return f"{test['part_id']} has {stock} in stock, reorder level {level}, {shows}"
    counting = next((c for c in judged.failed if c.claim == judged.claim), judged.failed[0])
    return counting.detail


# ---- the data check -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Finding:
    check: str
    part: str | None       # None: about the data as a whole
    numbers: tuple         # what makes two findings the same or different
    text: str


SINCE_START, EARLIER, NEW, CHANGED = "start", "before", "new", "changed"
SEEN_EARLIER, FIRST_SEEN = "seen", "first_seen"


def _rules_stock(shot: Snapshot, part: dict) -> int:
    accepted = sum(r["qty"] or 0 for r in shot.issue_requests if r["accepted"] and r["part_id"] == part["part_id"])
    return part["initial_stock"] - accepted


def _ref(setup: dict, shot: Snapshot) -> list[str]:
    """REF: replay the logged requests against the reference model; every one must have been decided
    as the rules decide it."""
    inventory, wrong = reference(setup), []
    for request in shot.issue_requests:
        accepts = rules_accept(inventory, setup["work_orders"], request["part_id"], request["work_order_id"], request["qty"])
        if accepts != bool(request["accepted"]):
            wrong.append(f"{request['qty']} x {request['part_id']} to {request['work_order_id']} was "
                         f"{'accepted' if request['accepted'] else 'rejected'}, the rules {'accept' if accepts else 'reject'} it")
    return wrong


def findings(setup: dict, shot: Snapshot) -> list[Finding]:
    """Every broken rule in a readable snapshot (the table of design 8.3)."""
    found = []
    for part in shot.parts:
        part_id = part["part_id"]
        facts = shot.facts(part_id)
        only_this = SimpleNamespace(part_id=part_id, parts=[part], issue_requests=shot.issue_requests)
        stock, level = part["stock_qty"], part["reorder_level"]
        if not inv2_balance_follows_accepted_issues(only_this, None).passed:
            rules = _rules_stock(shot, part)
            found.append(Finding("INV-2", part_id, (stock, rules), f"{part_id} stock is {stock}, rules give {rules}"))
        if not inv3_api_matches_database(facts, None).passed:
            api = facts.api_part["stock_qty"]
            found.append(Finding("INV-3", part_id, (stock, api), f"{part_id}: the API says {api}, the database {stock}"))
        low = stock < level
        for check_id, rule, where in (("INV-4a", inv4a_badge_matches_rule, "on the page"),
                                      ("INV-4b", inv4b_api_flag_matches_rule, "in the API")):
            if not rule(facts, None).passed:
                found.append(Finding(check_id, part_id, (stock, level), f"{part_id}: {'no' if low else 'a wrong'} warning {where}"))
    whole = shot.facts(shot.parts[0]["part_id"])
    for check_id, rule, name in (("INV-1", inv1_no_negative_stock, ""),
                                 ("INV-5", inv5_movements_match_requests, "The movement log is wrong: "),
                                 ("INV-6", inv6_audit_matches_browser, "The audit log is wrong: ")):
        result = rule(whole, None)
        if not result.passed:
            text = name + result.detail
            found.append(Finding(check_id, None, (result.detail,), text[0].upper() + text[1:]))
    if wrong := _ref(setup, shot):
        found.append(Finding("REF", None, tuple(wrong), "Decided against the rules: " + "; ".join(wrong)))
    return found


def mark(finding: Finding, first: list[Finding] | None, before: list[Finding] | None, before_read: bool) -> tuple[str, Finding | None]:
    """Since when is it there? The one rule of design 8.3; the first row that applies counts.

    first        the findings when the data was set, None if that check could not be read
    before       the findings of the last check that could be read, None if there was none
    before_read  whether the check right before this turn was that one"""
    if first is not None and finding in first:
        return SINCE_START, None
    if before is not None and finding in before:
        return (EARLIER if before_read else SEEN_EARLIER), None
    if not before_read:
        return FIRST_SEEN, None
    old = next((f for f in before or [] if (f.check, f.part) == (finding.check, finding.part)), None)
    return (CHANGED, old) if old else (NEW, None)


def _lines(marked: list[tuple[Finding, str, Finding | None]]) -> list[dict]:
    """The sentences for the card. No warning on the page and in the API is one line."""
    lines = []
    in_api = {(f.part, since) for f, since, _ in marked if f.check == "INV-4b"}
    on_page = {(f.part, since) for f, since, _ in marked if f.check == "INV-4a"}
    for finding, since, old in marked:
        text = finding.text
        if finding.check == "INV-4a" and (finding.part, since) in in_api:
            text += " and in the API"
        if finding.check == "INV-4b" and (finding.part, since) in on_page:
            continue
        if since == CHANGED and finding.check == "INV-2":
            text = f"{finding.part} stock was {old.numbers[0]}, is now {finding.numbers[0]}, rules give {finding.numbers[1]}"
        lines.append({"text": text, "since": since})
    return lines


class DataCheck:
    """Checks the data after a turn and remembers what earlier checks found (design 8.3)."""

    def __init__(self, setup: dict, first: Snapshot):
        self.setup = setup
        self.first = self.before = findings(setup, first) if first.readable else None
        self.before_read = first.readable

    def look(self, shot: Snapshot) -> dict:
        """The `data` part of an oracle event."""
        if not shot.readable:
            self.before_read = False
            return {"status": "unreadable", "reason": shot.problem, "findings": [], "lines": []}
        found = findings(self.setup, shot)
        marked = [(f, *mark(f, self.first, self.before, self.before_read)) for f in found]
        self.before, self.before_read = found, True
        marked.sort(key=lambda m: (m[0].part is None, m[0].part or "", m[0].check))
        return {"status": "ok", "reason": None, "lines": _lines(marked),
                "findings": [{"check": f.check, "part": f.part, "text": f.text, "since": since} for f, since, _ in marked]}
