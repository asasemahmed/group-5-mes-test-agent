"""Whole runs of the baseline, each through the supervisor and a real worker process."""

import json
import subprocess
import sys
import time
from pathlib import Path

import psutil
import pytest

from src.claims import counts_for
from src.harness.proctree import identity, kill_tree
from src.harness.records import RunRecord
from src.harness.spec import RunSpec
from src.harness.supervisor import recover, spawn_worker, supervise

PHASES = {"startup", "act", "evidence", "judge", "facts", "teardown"}


def spec_for(tmp_path, scenario_id, state="clean", name=None, **changes) -> RunSpec:
    name = name or f"{scenario_id}-{state}"
    return RunSpec(run_id=name, scenario_id=scenario_id, approach="playwright_baseline", defect_state=state,
                   run_dir=str(tmp_path / name), **changes)


def gone(saved: dict | None) -> bool:
    if not saved:
        return True
    try:
        process = psutil.Process(saved["pid"])
        return process.status() == psutil.STATUS_ZOMBIE or abs(process.create_time() - saved["create_time"]) > 0.01
    except psutil.NoSuchProcess:
        return True


def no_process_left(spec: RunSpec, record: RunRecord) -> bool:
    worker = json.loads((Path(spec.run_dir) / "worker.json").read_text())
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if gone(worker) and gone(record.progress.get("mes")):
            return True
        time.sleep(0.1)
    return False


# ---- the six truth cases ----------------------------------------------------

TRUTH = [("SP-01", "clean", "PASS", None), ("SP-01", "defect", "FAIL", {"claim": "over_issue_accepted"}),
         ("SP-02", "clean", "PASS", None), ("SP-02", "defect", "FAIL", {"claim": "low_stock_warning_missing"}),
         ("SP-03", "clean", "PASS", None), ("SP-03", "defect", "FAIL", {"claim": "wrong_balance", "observed_stock": 6})]


@pytest.mark.parametrize("scenario_id, state, verdict, claim", TRUTH)
def test_baseline_run_records_the_true_verdict(tmp_path, scenario_id, state, verdict, claim):
    spec = spec_for(tmp_path, scenario_id, state)
    record = supervise(spec)

    assert record.status == record.verdict == verdict, record.notes
    assert record.claim == claim and record.judge == "script"
    if claim:
        assert counts_for(record.defect_id, claim)
    assert set(record.timing["phases"]) == PHASES
    assert set(record.timing["milestones"]) == {"worker_start", "mes_ready", "browser_ready", "first_page"}
    assert record.evidence["carried_out"] is True
    assert record.facts_status == "collected" and record.facts["part_id"]
    assert record.oracle_verdict["verdict"] == verdict  # the oracle agrees with the script
    assert RunRecord.load(spec.run_dir) == record
    assert no_process_left(spec, record)


# ---- deadlines and kills ----------------------------------------------------


def test_a_hanging_tester_ends_as_timeout_with_a_censored_act_time(tmp_path):
    spec = spec_for(tmp_path, "SP-03", tester_timeout_s=2, test_hooks={"hang_in": "act"})
    record = supervise(spec)
    assert (record.status, record.error_kind) == ("AGENT_ERROR", "timeout")
    assert record.timing["censored"] is True and record.timing["phases"]["act"] >= 2
    assert no_process_left(spec, record)


def test_a_worker_stuck_before_its_verdict_is_killed(tmp_path):
    spec = spec_for(tmp_path, "SP-03", startup_allowance_s=1, tester_timeout_s=1, judge_timeout_s=1,
                    facts_timeout_s=1, teardown_allowance_s=1, margin_s=1, test_hooks={"hang_in": "startup"})
    record = supervise(spec)
    assert (record.status, record.error_kind) == ("AGENT_ERROR", "killed")
    assert no_process_left(spec, record)


def test_a_worker_stuck_after_its_verdict_keeps_the_verdict(tmp_path):
    spec = spec_for(tmp_path, "SP-03", startup_allowance_s=6, tester_timeout_s=8, judge_timeout_s=1,
                    facts_timeout_s=1, teardown_allowance_s=1, margin_s=1, test_hooks={"hang_in": "facts"})
    record = supervise(spec)
    assert record.status == "PASS" and record.error_kind is None
    assert record.facts_status == "cut_short"
    assert any("cut short" in note for note in record.notes)
    assert no_process_left(spec, record)


def test_failing_fact_collection_changes_neither_verdict_nor_duration(tmp_path):
    record = supervise(spec_for(tmp_path, "SP-03", state="defect", test_hooks={"facts_error": True}))
    assert record.status == "FAIL" and record.claim == {"claim": "wrong_balance", "observed_stock": 6}
    assert record.facts_status == "missing" and record.facts is None
    assert record.timing["phases"]["act"] > 0 and "judge" in record.timing["phases"]


# ---- tests that were not carried out --------------------------------------------


@pytest.mark.parametrize("scenario_id, hooks", [("SP-03", {"skip_action": True}), ("SP-02", {"skip_action": True}),
                                                ("SP-03", {"no_balance_read": True}), ("SP-01", {"no_balance_read": True})])
def test_a_test_that_was_not_carried_out_is_an_agent_error(tmp_path, scenario_id, hooks):
    record = supervise(spec_for(tmp_path, scenario_id, test_hooks=hooks))
    assert (record.status, record.error_kind) == ("AGENT_ERROR", "not_carried_out")
    assert record.evidence["carried_out"] is False and record.evidence["reasons"]


# ---- recover ------------------------------------------------------------------


def test_recover_stops_a_worker_whose_supervisor_is_gone(tmp_path):
    spec = spec_for(tmp_path, "SP-03", test_hooks={"hang_in": "act"})
    process = spawn_worker(spec)  # no supervise(): as if the supervisor had been killed
    deadline = time.monotonic() + 30
    record = None
    while time.monotonic() < deadline:
        record = RunRecord.load(spec.run_dir)
        if record and record.progress.get("phase") == "act":
            break
        time.sleep(0.1)
    assert record and record.progress.get("mes"), "the worker never reached the act phase"

    assert recover(tmp_path) == {spec.run_id: "cancelled"}
    process.wait(timeout=10)
    after = RunRecord.load(spec.run_dir)
    assert after.status == "cancelled" and after.verdict is None and not after.terminal
    assert no_process_left(spec, record)


def test_recover_leaves_an_unrelated_process_with_a_reused_id_alone(tmp_path):
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        run_dir = tmp_path / "old-run"
        run_dir.mkdir()
        stale = identity(other.pid) | {"create_time": identity(other.pid)["create_time"] - 1000}
        (run_dir / "worker.json").write_text(json.dumps(stale))
        spec_for(tmp_path, "SP-03", name="old-run").save()

        assert recover(tmp_path) == {"old-run": "cancelled"}
        assert other.poll() is None  # still running
    finally:
        kill_tree(other.pid)
        other.wait(timeout=10)


# ---- records written from outside, deadlines, registration ---------------------------------------


def test_a_run_stopped_from_outside_keeps_its_paid_calls_and_its_real_duration(tmp_path):
    from src.harness.records import ledger_dispatch, ledger_response

    spec = spec_for(tmp_path, "SP-03", state="defect", tester_timeout_s=2, test_hooks={"hang_in": "act"})
    ledger = Path(spec.run_dir) / "usage.jsonl"
    ledger.parent.mkdir(parents=True)
    ledger_dispatch(ledger, "a", 0.004)
    ledger_response(ledger, "a", 900, 30, 0.003)
    ledger_dispatch(ledger, "b", 0.004)  # the call the run was stuck in

    record = supervise(spec)
    assert (record.status, record.error_kind) == ("AGENT_ERROR", "timeout")
    assert record.usage["calls"] == 2 and record.usage["cost_usd"] is None and record.usage["budget_usd"] == pytest.approx(0.007)
    assert record.usage["tokens_in"] == 900
    assert record.timing["end_to_end"] >= record.timing["phases"]["act"] >= 2
    assert record.defect_id == "DEF-03"


def test_the_act_deadline_does_not_apply_to_the_judge(tmp_path):
    spec = spec_for(tmp_path, "SP-03", startup_allowance_s=6, tester_timeout_s=3, judge_timeout_s=1, facts_timeout_s=1,
                    teardown_allowance_s=1, margin_s=1, test_hooks={"hang_in": "judge"})
    record = supervise(spec)  # act takes under a second; the worker then hangs while judging
    assert (record.status, record.error_kind) == ("AGENT_ERROR", "killed")  # the hard limit, not the act deadline
    assert not record.timing.get("censored") and record.timing["phases"]["act"] < 3


def test_recover_leaves_settled_records_alone(tmp_path):
    spec = spec_for(tmp_path, "SP-03", test_hooks={"hang_in": "act"})
    process = spawn_worker(spec)
    assert recover(tmp_path) == {spec.run_id: "cancelled"}
    process.wait(timeout=10)
    first = (Path(spec.run_dir) / "run.json").read_text()
    assert recover(tmp_path) == {spec.run_id: "cancelled"}
    assert (Path(spec.run_dir) / "run.json").read_text() == first  # no second note, no new time


def test_a_worker_started_through_a_launcher_is_accepted(tmp_path):
    """In a Windows virtual environment the supervisor knows the id of python.exe, the launcher,
    and the worker is the launcher's child."""
    import os

    from src.harness.run_one import wait_for_registration

    (tmp_path / "worker.json").write_text(json.dumps({"pid": os.getppid()}))
    wait_for_registration(tmp_path)  # returns instead of raising


def test_a_relative_run_folder_is_made_absolute_for_the_worker(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    spec = RunSpec(run_id="rel", scenario_id="SP-03", approach="playwright_baseline", defect_state="clean", run_dir="runs/rel")
    record = supervise(spec)
    assert record.status == "PASS" and Path(spec.run_dir).is_absolute()
