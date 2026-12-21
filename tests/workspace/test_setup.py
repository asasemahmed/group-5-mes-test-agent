import httpx
import pytest

from src.harness.mes_instance import MesInstance
from src.workspace.setup import (SetupError, merged, public, seed_values, starting_state_text, test_text as in_words, validate,
                                 write_numbers)

ISSUE = {"type": "issue", "part_id": "BELT-010", "qty": 2, "work_order_id": "WO-2026-0903"}


@pytest.mark.parametrize("setup, reason", [
    ({}, "the test"), ({"test": {**ISSUE, "type": "destroy"}}, "test type"), ({"test": {**ISSUE, "qty": 1000}}, "quantity"),
    ({"test": {**ISSUE, "qty": -100}}, "quantity"), ({"test": {**ISSUE, "qty": "2"}}, "whole number"),
    ({"test": {**ISSUE, "work_order_id": "WO-1"}}, "work order"), ({"test": ISSUE, "bug": "DEF-09"}, "bug"),
    ({"test": ISSUE, "parts": {"X": {"stock": 1}}}, "part"), ({"test": ISSUE, "parts": {"BELT-010": {"stock": -1}}}, "between 0 and 999"),
    ({"test": ISSUE, "parts": {"BELT-010": {"stock": 1000}}}, "between 0 and 999"),
    ({"test": ISSUE, "parts": {"BELT-010": {"name": "x"}}}, "unknown field"), ({"test": ISSUE, "parts": {"BELT-010": {"stock": True}}}, "whole"),
    ({"test": ISSUE, "work_orders": {"WO-2026-0903": "GONE"}}, "status"), ({"test": ISSUE, "color": 1}, "unknown field"), ([], "object"),
])
def test_unknown_or_out_of_range_values_are_refused(setup, reason):
    with pytest.raises(SetupError, match=reason):
        validate(setup)


def test_a_setup_holds_only_differences_and_is_filled_from_the_data_files():
    setup = merged(validate({"parts": {"BELT-010": {"stock": 5}}, "test": ISSUE}))
    assert setup["parts"]["BELT-010"] == {"stock": 5, "reorder_level": 3} and len(setup["parts"]) == 6
    assert setup["work_orders"] == {"WO-2026-0891": "OPEN", "WO-2026-0903": "OPEN"} and setup["bug"] is None
    assert seed_values()["parts"]["BELT-010"]["stock"] == 10      # the data files' values stay


def test_the_numbers_arrive_in_the_mini_mes(tmp_path):
    setup = merged(validate({"parts": {"BELT-010": {"stock": 41, "reorder_level": 50}}, "work_orders": {"WO-2026-0891": "CLOSED"},
                             "test": ISSUE}))
    with MesInstance(tmp_path, run_id="setup") as mes:
        write_numbers(mes.db_path, setup)
        part = httpx.get(f"{mes.base_url}/api/parts/BELT-010").json()
        assert (part["stock_qty"], part["initial_stock"], part["reorder_level"], part["low_stock"]) == (41, 41, 50, True)
        row = httpx.get(f"{mes.base_url}/inventory").text.split('data-testid="part-row-BELT-010"')[1].split("</tr>")[0]
        assert ">41<" in row.replace(" ", "").replace("\n", "")
        form = httpx.get(f"{mes.base_url}/issue").text
        assert "WO-2026-0891" not in form and "WO-2026-0903" in form
        assert 'id="issue-to-work-order"' not in httpx.get(f"{mes.base_url}/work-orders/WO-2026-0891").text


def test_the_public_part_has_no_bug_and_the_texts_have_the_numbers():
    setup = merged(validate({"parts": {"BELT-010": {"stock": 1}}, "bug": "DEF-03", "test": {**ISSUE, "qty": 1}}))
    known = public(setup)
    assert "bug" not in known and "DEF" not in str(known)
    precondition, task = in_words(known)
    assert precondition == ("BELT-010 (Conveyor Timing Belt Neoprene) has 1 piece in stock; its reorder level is 3. "
                            "Work order WO-2026-0903 (Repair Line 3 Belt Replacement) is OPEN.")
    assert task.startswith("Issue 1 piece of BELT-010 to work order WO-2026-0903.")
    state = starting_state_text(known)
    assert "BELT-010 Conveyor Timing Belt Neoprene: stock 1, reorder level 3" in state and len(state.splitlines()) == 8


def test_an_inspection_has_its_own_text():
    precondition, task = in_words(public(merged(validate({"test": {"type": "inspect", "part_id": "SEN-015"}}))))
    assert "Work order" not in precondition and task.startswith("Check whether SEN-015 shows the correct low-stock status")
