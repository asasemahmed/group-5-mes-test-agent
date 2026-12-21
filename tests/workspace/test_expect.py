import itertools

import pytest
import yaml

from src.mes.db import connect
from src.mes.seed import build_database
from src.mes.service import MesService
from src.workspace.cases import CASES_PATH, DEFAULT_CASE, load_cases, title_for
from src.workspace.expect import expected, scenario_for
from src.workspace.setup import write_numbers
from tests.workspace.conftest import ISSUE, setup_of


@pytest.fixture(scope="module")
def database(tmp_path_factory):
    path = build_database(tmp_path_factory.mktemp("db") / "mes.db")
    conn = connect(path)
    yield path, conn
    conn.close()


def test_the_expected_outcome_is_what_the_clean_application_does(database):
    path, conn = database
    service = MesService(conn)
    for stock, qty, status, level in itertools.product(range(6), range(-1, 7), ("OPEN", "CLOSED"), (0, 3, 9)):
        setup = setup_of(parts={"BELT-010": {"stock": stock, "reorder_level": level}}, work_orders={"WO-2026-0903": status},
                         test=ISSUE | {"qty": qty})
        write_numbers(path, setup)
        accepted = service.issue_part("BELT-010", "WO-2026-0903", qty).accepted
        part = service.get_part("BELT-010")
        assert expected(setup) == {"accepted": accepted, "stock": part["stock_qty"], "warning": part["low_stock"]}, (stock, qty, status, level)


# (accepted, stock, warning), the column "Rules expect" of design 7.4
RULES_EXPECT = {"C1": (True, 8, False), "C2": (True, 8, False), "C3": (False, 2, True), "C4": (False, 2, True), "C5": (None, 3, True),
                "C6": (None, 3, True), "C7": (False, 4, False), "C8": (True, 0, True), "C9": (False, 12, False), "C10": (True, 2, True)}


def test_the_ten_cases_expect_what_the_design_says():
    cases = load_cases()
    assert list(cases) == list(RULES_EXPECT) and DEFAULT_CASE in cases
    assert {k: tuple(expected(c["setup"]).values()) for k, c in cases.items()} == RULES_EXPECT


def test_the_case_file_stores_no_expected_outcome():
    def keys(value):
        if isinstance(value, dict):
            for key, inner in value.items():
                yield key
                yield from keys(inner)
        elif isinstance(value, list):
            for inner in value:
                yield from keys(inner)

    assert "expected" not in set(keys(yaml.safe_load(CASES_PATH.read_text(encoding="utf-8"))))


def test_a_changed_case_is_called_custom():
    setup = load_cases()["C2"]["setup"]
    assert title_for("C2", setup) == "Double deduction"
    changed = setup | {"test": setup["test"] | {"qty": 3}}
    assert title_for("C2", changed) == "Custom (from Double deduction)" and title_for(None, changed) == "Custom"


def test_the_scenario_has_the_fields_the_existing_checks_need():
    scenario = scenario_for(setup_of(bug="DEF-03"))
    assert scenario.is_issue and scenario.expected == {"issue_accepted": True, "stock_after": 8} and scenario.defect_id == "DEF-03"
    inspect = scenario_for(setup_of(test={"type": "inspect", "part_id": "SEN-015"}))
    assert not inspect.is_issue and inspect.expected == {"low_stock_warning": True}
