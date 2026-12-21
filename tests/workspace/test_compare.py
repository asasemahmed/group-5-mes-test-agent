"""The comparison of run records before and after a change."""

import copy
import json

from src.workspace.compare import compare, main

RECORD = {"run_id": "a", "scenario_id": "SP-03", "approach": "pure_agent", "defect_state": "defect", "defect_id": "DEF-03", "repeat": 1,
          "status": "FAIL", "claim": {"claim": "wrong_balance"}, "error_kind": None, "notes": [], "steps": 7, "started_at": "x", "facts": None,
          "evidence": {"carried_out": True, "submissions": [{"time": 1.0, "fields": {"qty": "2"}}, {"time": 2.0, "fields": {"qty": "3"}}]}}


def put(folder, *records):
    for record in records:
        path = folder / f"{record['scenario_id']}-{record['run_id']}" / "run.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(record), encoding="utf-8")
    return folder


def changed(**fields):
    return copy.deepcopy(RECORD) | fields


def test_ids_and_times_do_not_matter(tmp_path):
    other = changed(run_id="b", started_at="y")
    other["evidence"]["submissions"][0]["time"] = 9.0
    before, after = put(tmp_path / "1", RECORD), put(tmp_path / "2", other)
    assert compare(before, after) == (1, []) and main([str(before), str(after)]) == 0


def test_what_a_run_found_does(tmp_path):
    turned = changed()
    turned["evidence"]["submissions"].reverse()
    before = put(tmp_path / "1", RECORD)
    for number, (record, word) in enumerate([(changed(claim={"claim": "negative_stock"}), "claim was"), (changed(status="PASS"), "class was"),
                                             (changed(error_kind="timeout"), "error_kind was"), (turned, "evidence was")]):
        after = put(tmp_path / f"after{number}", record)
        assert any(word in line for line in compare(before, after)[1]) and main([str(before), str(after)]) == 1


def test_a_missing_run_is_reported_and_nothing_is_never_equal(tmp_path):
    before, after = put(tmp_path / "1", RECORD, changed(scenario_id="SP-01")), put(tmp_path / "2", RECORD)
    assert compare(before, after)[1] == ["('SP-01', 'pure_agent', 'defect', 1): only in before"]
    (tmp_path / "empty").mkdir()
    assert main([str(tmp_path / "empty"), str(tmp_path / "empty")]) == 1
