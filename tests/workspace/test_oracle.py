"""The oracle of a session: on the real service without a browser, and on a running mini MES."""

import itertools
import sqlite3

import httpx
import pytest
from playwright.sync_api import sync_playwright

from src.claims import choose_claim
from src.harness.evidence import Sighting, Submission
from src.harness.mes_instance import MesInstance
from src.mes.db import connect
from src.mes.seed import build_database
from src.mes.service import MesService
from src.oracle.db_inspector import DbInspector
from src.oracle.verdict import evaluate
from src.workspace import oracle
from src.workspace.cases import load_cases
from src.workspace.expect import scenario_for
from src.workspace.oracle import DataCheck, Snapshot, TurnNotes, case_verdict, claim_true, snapshot
from src.workspace.setup import write_numbers
from tests.workspace.conftest import ISSUE, setup_of

ORDER = "WO-2026-0903"


class Shop:
    """The real service on its own database, and the snapshot an oracle would take of it."""

    def __init__(self, path):
        self.path = build_database(path)
        self.conn = connect(self.path)

    def set(self, setup):
        self.setup = setup
        self.conn.execute("DELETE FROM stock_movements")
        self.conn.execute("DELETE FROM issue_requests")
        write_numbers(self.path, setup)
        self.service = MesService(self.conn, frozenset({setup["bug"]} if setup["bug"] else ()))
        self.sent = []

    def issue(self, part_id, qty, order=ORDER):
        self.sent.append({"part_id": part_id, "work_order_id": order, "qty": str(qty)})
        return self.service.issue_part(part_id, order, qty).accepted

    def look(self) -> Snapshot:
        db, parts = DbInspector(self.path), self.service.list_parts()
        is_open = [k for k, v in self.setup["work_orders"].items() if v == "OPEN"]
        test = self.setup["test"]
        return Snapshot(parts=db.parts(), issue_requests=db.issue_requests(), movements=db.movements(),
                        api={p["part_id"]: p for p in parts}, offered=is_open, submissions=list(self.sent),
                        has_issue_button=test.get("work_order_id") in is_open,
                        badges={p["part_id"]: {"row_found": True, "badge_visible": p["low_stock"]} for p in parts})

    def notes(self) -> TurnNotes:
        return TurnNotes(submissions=[Submission(1.0, fields) for fields in self.sent])


@pytest.fixture
def shop(tmp_path):
    made = Shop(tmp_path / "mes.db")
    yield made
    made.conn.close()


def carry_out(shop, setup) -> tuple[TurnNotes, Snapshot]:
    """The test as its case says: send the form, or what the interface allows instead."""
    shop.set(setup)
    test, notes = setup["test"], TurnNotes()
    if test["type"] == "inspect":
        notes.sightings = [Sighting(1.0, test["part_id"], "agent-image", "row", "3", "low")]
    elif setup["work_orders"][test["work_order_id"]] != "OPEN":
        notes.pages_shown = [f"http://127.0.0.1:1/work-orders/{test['work_order_id']}"]
    elif test["qty"] < 1:
        notes.blocked_forms = [{"part_id": test["part_id"], "work_order_id": test["work_order_id"], "qty": str(test["qty"]), "valid": False}]
    else:
        shop.issue(test["part_id"], test["qty"], test["work_order_id"])
        notes = shop.notes()
    return notes, shop.look()


# ---- the verdict of a case -------------------------------------------------------------------------


def test_fail_exactly_when_the_outcome_differs_from_the_clean_application(shop, tmp_path):
    clean = Shop(tmp_path / "clean.db")
    for bug, stock, qty, status, level in itertools.product((None, "DEF-01", "DEF-02", "DEF-03"), range(6), range(-1, 7),
                                                            ("OPEN", "CLOSED"), (0, 3, 9)):
        numbers = {"parts": {"BELT-010": {"stock": stock, "reorder_level": level}}, "work_orders": {ORDER: status},
                   "test": ISSUE | {"qty": qty}}
        setup = setup_of(bug=bug, **numbers)
        notes, shot = carry_out(shop, setup)
        carry_out(clean, setup_of(**numbers))

        def outcome(one):
            part = one.service.get_part("BELT-010")
            return [r["accepted"] for r in one.service.list_issue_requests()], part["stock_qty"], part["low_stock"]

        result = case_verdict(setup, notes, shot)
        where = (bug, stock, qty, status, level)
        assert result["verdict"] == ("PASS" if outcome(shop) == outcome(clean) else "FAIL"), where
        failed = evaluate(shot.facts("BELT-010"), scenario_for(setup)).failed
        assert result["claim"] == choose_claim([c.claim for c in failed]), where
    clean.conn.close()


@pytest.mark.parametrize("bug, stock, qty, level, claim", [
    ("DEF-03", 1, 1, 0, "negative_stock"), ("DEF-02", 0, 0, 0, "low_stock_warning_unexpected"), ("DEF-03", 10, 2, 3, "wrong_balance")])
def test_named_boundary_cases(shop, bug, stock, qty, level, claim):
    setup = setup_of(bug=bug, parts={"BELT-010": {"stock": stock, "reorder_level": level}}, test=ISSUE | {"qty": qty})
    notes, shot = carry_out(shop, setup)
    assert case_verdict(setup, notes, shot)["claim"]["claim"] == claim


VERDICTS = {"C1": ("PASS", None), "C2": ("FAIL", "wrong_balance"), "C3": ("PASS", None), "C4": ("FAIL", "negative_stock"),
            "C5": ("PASS", None), "C6": ("FAIL", "low_stock_warning_missing"), "C7": ("PASS", None), "C8": ("PASS", None),
            "C9": ("PASS", None), "C10": ("FAIL", "low_stock_warning_missing")}
EVIDENCE = {"C1": "1 issue form sent, accepted", "C3": "1 issue form sent, rejected by the server", "C7": "Not offered by the interface",
            "C9": "Blocked by the form", "C5": "The agent saw SEN-015 in the inventory"}


@pytest.mark.parametrize("case_id", VERDICTS)
def test_the_ready_cases(shop, case_id):
    setup = load_cases()[case_id]["setup"]
    result = case_verdict(setup, *carry_out(shop, setup))
    assert (result["verdict"], (result["claim"] or {}).get("claim")) == VERDICTS[case_id]
    if case_id in EVIDENCE:
        assert result["evidence"] == EVIDENCE[case_id]
    if case_id == "C2":
        assert result["reason"] == "BELT-010 stock is 6, expected 8" and (result["stock"], result["expected_stock"]) == (6, 8)
    if case_id in ("C6", "C10"):
        assert "shows no warning" in result["reason"]


@pytest.mark.parametrize("case_id, notes", [
    ("C1", TurnNotes()), ("C3", TurnNotes(pages_shown=["http://x/issue"])), ("C4", TurnNotes(pages_shown=["http://x/issue"])),
    ("C5", TurnNotes()), ("C5", TurnNotes(sightings=[Sighting(1, "SEN-015", "agent-image", "row", "3", "low")],
                                          submissions=[Submission(1, {"part_id": "SEN-015"})])),
    ("C7", TurnNotes(pages_shown=["http://x/issue"])), ("C7", TurnNotes(pages_shown=["http://x/work-orders"])),
    ("C7", TurnNotes(pages_shown=["http://x/work-orders/WO-2026-0903"])),
    ("C9", TurnNotes(pages_shown=["http://x/issue"])),
    ("C9", TurnNotes(blocked_forms=[{"part_id": "FIL-020", "work_order_id": "", "qty": "0", "valid": False}])),
    ("C9", TurnNotes(blocked_forms=[{"part_id": "FIL-020", "work_order_id": ORDER, "qty": "", "valid": False}])),
    ("C9", TurnNotes(submissions=[Submission(1, {"part_id": "FIL-020", "work_order_id": ORDER, "qty": "0"})])),
])
def test_a_test_that_was_not_carried_out_has_no_verdict(shop, case_id, notes):
    setup = load_cases()[case_id]["setup"]
    shop.set(setup)
    result = case_verdict(setup, notes, shop.look())
    assert result["verdict"] == oracle.NO_VERDICT and result["reason"].startswith("The test was not carried out: ")


def test_two_forms_in_one_case_are_not_the_test(shop):
    setup = setup_of()
    shop.set(setup)
    shop.issue("BELT-010", 2)
    shop.issue("BELT-010", 2)
    result = case_verdict(setup, shop.notes(), shop.look())
    assert result["verdict"] == oracle.NO_VERDICT and "2 issue forms sent, one was asked for" in result["reason"]


def test_the_order_of_the_reasons(shop):
    setup = setup_of(bug="DEF-03")
    notes, shot = carry_out(shop, setup)
    unreadable = Snapshot(problem="the API answered with status 500")
    assert "did not finish: the user stopped it" in case_verdict(setup, notes, shot, unfinished="the user stopped it")["reason"]
    assert "not carried out" in case_verdict(setup, TurnNotes(), unreadable)["reason"]
    result = case_verdict(setup, notes, unreadable, {"claim": "wrong_balance", "observed_stock": 6})
    assert (result["verdict"], result["claim_true"]) == ("INCONCLUSIVE", None) and "status 500" in result["reason"]


def test_a_closed_order_that_is_offered_is_a_fault(shop):
    setup = load_cases()["C7"]["setup"]
    notes, shot = carry_out(shop, setup)
    shot.has_issue_button = True
    result = case_verdict(setup, notes, shot)
    assert result["verdict"] == "FAIL" and result["claim"]["claim"] == "other"


# ---- is the agent's claim true? ------------------------------------------------------------------------


@pytest.mark.parametrize("case_id, claim, true", [
    ("C4", {"claim": "negative_stock"}, True), ("C4", {"claim": "over_issue_accepted"}, True),
    ("C4", {"claim": "wrong_balance", "observed_stock": -1}, True), ("C2", {"claim": "wrong_balance", "observed_stock": 6}, True),
    ("C2", {"claim": "wrong_balance", "observed_stock": 7}, False), ("C2", {"claim": "low_stock_warning_missing"}, False),
    ("C2", {"claim": "other", "text": "odd"}, False), ("C2", None, None), ("C1", {"claim": "wrong_balance", "observed_stock": 8}, False),
    ("C7", {"claim": "wrong_balance", "observed_stock": 4}, False)])
def test_claims_are_checked_against_the_data(shop, case_id, claim, true):
    setup = load_cases()[case_id]["setup"]
    _, shot = carry_out(shop, setup)
    assert claim_true(setup, claim, shot) is true


def test_a_wrong_balance_with_a_closed_order_is_judged_with_the_order_closed(shop):
    setup = setup_of(work_orders={ORDER: "CLOSED"})
    shop.set(setup)
    shop.issue("BELT-010", 2)                                  # rejected; the scoring would expect 8
    assert claim_true(setup, {"claim": "wrong_balance", "observed_stock": 10}, shop.look()) is False


# ---- the data check ------------------------------------------------------------------------------------


def marks(result):
    return [(line["text"], line["since"]) for line in result["lines"]]


def test_missing_warnings_are_there_from_the_start(shop):
    shop.set(setup_of(bug="DEF-02", test={"type": "inspect", "part_id": "BELT-010"}))
    result = DataCheck(shop.setup, shop.look()).look(shop.look())
    assert len(result["findings"]) == 6 and {f["check"] for f in result["findings"]} == {"INV-4a", "INV-4b"}
    assert marks(result) == [(f"{part}: no warning on the page and in the API", "start") for part in ("BRG-6205", "SEN-015", "VLV-030")]
    notes = TurnNotes(sightings=[Sighting(1, "BELT-010", "agent-image", "row", "10", "OK")])
    assert case_verdict(shop.setup, notes, shop.look())["verdict"] == "PASS"


def test_a_wrong_balance_is_blamed_on_the_turn_that_made_it(shop):
    shop.set(setup_of(bug="DEF-03"))
    check = DataCheck(shop.setup, shop.look())
    assert check.look(shop.look())["findings"] == []
    shop.issue("BELT-010", 2)
    assert marks(check.look(shop.look())) == [("BELT-010 stock is 6, rules give 8", "new")]
    assert marks(check.look(shop.look())) == [("BELT-010 stock is 6, rules give 8", "before")]
    shop.issue("BELT-010", 2)
    changed = marks(check.look(shop.look()))
    assert ("BELT-010 stock was 6, is now 2, rules give 6", "changed") in changed


def test_after_an_unreadable_check_nothing_is_blamed_on_the_next_turn(shop):
    unreadable = Snapshot(problem="the API answered with status 500")
    shop.set(setup_of(bug="DEF-03"))
    check = DataCheck(shop.setup, shop.look())
    shop.issue("BELT-010", 2)
    lost = check.look(unreadable)
    assert (lost["status"], lost["findings"]) == ("unreadable", []) and "500" in lost["reason"]
    assert marks(check.look(shop.look()))[0][1] == "first_seen"
    check.look(unreadable)
    assert marks(check.look(shop.look()))[0][1] == "seen"

    shop.set(setup_of(bug="DEF-02"))
    check = DataCheck(shop.setup, unreadable)                 # not even the first one could be read
    assert {since for _, since in marks(check.look(shop.look()))} == {"first_seen"}


def test_issues_by_chat_are_judged_by_replaying_them(shop):
    shop.set(setup_of(bug="DEF-01"))
    check = DataCheck(shop.setup, shop.look())
    shop.issue("BELT-010", 4)
    assert check.look(shop.look())["findings"] == []
    shop.issue("BELT-010", 7)                                 # only 6 are left
    found = check.look(shop.look())["findings"]
    assert {f["check"] for f in found} == {"INV-1", "REF"}
    assert any("7 x BELT-010 to WO-2026-0903 was accepted, the rules reject it" in f["text"] for f in found)


def test_requests_and_forms_must_match(shop):
    shop.set(setup_of())
    check = DataCheck(shop.setup, shop.look())
    shop.issue("BELT-010", 2)
    shop.sent.clear()                                         # the log has a row the browser never sent
    assert [f["check"] for f in check.look(shop.look())["findings"]] == ["INV-6"]


# ---- reading a running mini MES -----------------------------------------------------------------------------


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        yield browser
        browser.close()


@pytest.fixture
def running(tmp_path):
    started = []

    def start(setup):
        mes = MesInstance(tmp_path / f"m{len(started)}", run_id="oracle", defects={setup["bug"]} if setup["bug"] else ()).start()
        started.append(mes)
        write_numbers(mes.db_path, setup)
        return mes

    yield start
    for mes in started:
        mes.stop()


@pytest.mark.parametrize("case_id", ["C2", "C6", "C7"])
def test_cases_on_a_running_application(browser, running, case_id):
    setup = load_cases()[case_id]["setup"]
    mes, test, notes = running(setup), setup["test"], TurnNotes()
    if case_id == "C2":
        form = {"part_id": test["part_id"], "work_order_id": test["work_order_id"], "qty": str(test["qty"])}
        httpx.post(f"{mes.base_url}/issue", data=form, follow_redirects=True).raise_for_status()
        notes.submissions = [Submission(1.0, form)]
    elif case_id == "C6":
        notes.sightings = [Sighting(1.0, "SEN-015", "agent-image", "row", "3", "OK")]
    else:
        notes.pages_shown = [f"{mes.base_url}/work-orders/{test['work_order_id']}"]
    shot = snapshot(setup, mes.db_path, mes.base_url, browser, [s.fields for s in notes.submissions])
    assert shot.readable, shot.problem
    result = case_verdict(setup, notes, shot)
    assert (result["verdict"], (result["claim"] or {}).get("claim")) == VERDICTS[case_id]
    if case_id == "C7":
        assert shot.offered == ["WO-2026-0903"] and shot.has_issue_button is False


class StubbedBrowser:
    """The oracle's own browser with one address answered by the test."""

    def __init__(self, browser, pattern, **answer):
        self.browser, self.pattern, self.answer = browser, pattern, answer

    def new_context(self, **options):
        context = self.browser.new_context(**options)
        context.route(self.pattern, lambda route: route.fulfill(**self.answer))
        return context


@pytest.mark.parametrize("pattern, problem", [
    ("**/inventory", "/inventory answered with status 500"), ("**/issue", "/issue answered with status 500"),
    ("**/work-orders/*", "/work-orders/WO-2026-0891 answered with status 500")])
def test_a_page_that_cannot_be_read_is_inconclusive(browser, running, pattern, problem):
    setup = load_cases()["C7"]["setup"]
    mes = running(setup)
    shot = snapshot(setup, mes.db_path, mes.base_url, StubbedBrowser(browser, pattern, status=500, body="no"), [])
    assert problem in shot.problem
    notes = TurnNotes(pages_shown=[f"{mes.base_url}/work-orders/WO-2026-0891"])
    assert case_verdict(setup, notes, shot)["verdict"] == "INCONCLUSIVE"


def test_missing_rows_and_a_stopped_application_are_unreadable(browser, running, monkeypatch):
    setup = setup_of()
    mes = running(setup)
    html = httpx.get(f"{mes.base_url}/inventory").text.replace("part-row-SEN-015", "part-row-GONE")
    shot = snapshot(setup, mes.db_path, mes.base_url, StubbedBrowser(browser, "**/inventory", status=200, body=html, content_type="text/html"), [])
    assert "no row for SEN-015" in shot.problem

    parts = httpx.get(f"{mes.base_url}/api/parts").json()
    request = httpx.Request("GET", mes.base_url)
    with monkeypatch.context() as patch:
        patch.setattr(oracle.httpx, "get", lambda *a, **k: httpx.Response(200, json=parts[:5], request=request))
        assert "API's list does not hold exactly the 6 parts" in snapshot(setup, mes.db_path, mes.base_url, browser, []).problem
        patch.setattr(oracle.httpx, "get", lambda *a, **k: httpx.Response(500, request=request))
        assert "API answered with status 500" in snapshot(setup, mes.db_path, mes.base_url, browser, []).problem
    mes.stop()
    assert "the API could not be read (ConnectError)" in snapshot(setup, mes.db_path, mes.base_url, browser, []).problem


def test_the_oracle_only_reads(browser, running):
    setup = setup_of()
    mes = running(setup)
    before = sqlite3.connect(mes.db_path).execute("SELECT * FROM parts").fetchall()
    snapshot(setup, mes.db_path, mes.base_url, browser, [])
    assert sqlite3.connect(mes.db_path).execute("SELECT * FROM parts").fetchall() == before
    assert httpx.get(f"{mes.base_url}/api/parts").status_code == 200
