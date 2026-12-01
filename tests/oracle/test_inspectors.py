import sqlite3

import httpx
import pytest

from src.oracle.api_inspector import ApiInspector
from src.oracle.db_inspector import DbInspector
from src.oracle.facts import Facts, collect
from src.oracle.page_inspector import PageInspector, badge_state
from tests.oracle.conftest import issue


def test_db_and_api_agree_with_a_running_instance(make_mes):
    mes = make_mes(defects={"DEF-03"})
    issue(mes, "BELT-010", 2, "WO-2026-0903")

    db = DbInspector(mes.db_path)
    assert db.stock_of("BELT-010") == 6
    assert ApiInspector(mes.base_url).part("BELT-010")["stock_qty"] == 6
    [request] = db.issue_requests()
    assert (request["part_id"], request["qty"], request["accepted"]) == ("BELT-010", 2, 1)
    [movement] = db.movements()
    assert (movement["request_id"], movement["qty"], movement["movement_type"]) == (request["id"], 2, "ISSUE")
    assert len(db.parts()) == 6


def test_the_database_connection_is_read_only(make_mes):
    mes = make_mes()
    conn = DbInspector(mes.db_path)._connect()
    try:
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            conn.execute("UPDATE parts SET stock_qty = 0")
    finally:
        conn.close()
    assert DbInspector(mes.db_path).stock_of("BELT-010") == 10


def test_a_missing_database_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        DbInspector(tmp_path / "nope.db").parts()


def test_page_inspector_sees_the_badge_and_def02_hides_it(make_mes, browser):
    clean = make_mes()
    assert PageInspector(browser, clean.base_url).badge("SEN-015") == {"row_found": True, "badge_visible": True}
    assert PageInspector(browser, clean.base_url).badge("BELT-010") == {"row_found": True, "badge_visible": False}

    defective = make_mes(defects={"DEF-02"})
    assert PageInspector(browser, defective.base_url).badge("SEN-015") == {"row_found": True, "badge_visible": False}


@pytest.mark.parametrize("style", ["display: none", "visibility: hidden", "opacity: 0"])
def test_a_badge_hidden_by_css_is_not_visible(browser, style):
    context = browser.new_context()
    page = context.new_page()
    page.set_content(f"""
        <table><tr data-testid="part-row-SEN-015"><td>SEN-015</td>
        <td><span data-testid="low-stock-badge-SEN-015" style="{style}">Low stock</span></td></tr></table>""")
    assert "Low stock" in page.content()
    assert badge_state(page, "SEN-015") == {"row_found": True, "badge_visible": False}
    context.close()


def test_collect_reads_everything_and_round_trips_through_json(make_mes, browser):
    mes = make_mes()
    submission = issue(mes, "BELT-010", 2, "WO-2026-0903")
    facts = collect("BELT-010", mes.db_path, mes.base_url, browser, [submission])

    assert facts.complete
    assert facts.part()["stock_qty"] == 8 and facts.api_part["stock_qty"] == 8
    assert facts.badge == {"row_found": True, "badge_visible": False}
    assert facts.submissions == [submission]
    assert Facts.from_dict(facts.to_dict()) == facts


def test_collect_notes_each_unreadable_source(make_mes, browser, tmp_path):
    mes = make_mes()
    facts = collect("BELT-010", tmp_path / "missing.db", mes.base_url, browser, [])
    assert set(facts.errors) == {"database"} and not facts.complete

    mes.stop()
    facts = collect("BELT-010", mes.db_path, mes.base_url, browser, [])
    assert {"api", "page"} <= set(facts.errors)
