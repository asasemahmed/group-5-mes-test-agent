"""The supervisor: starts a worker, watches it from outside and guarantees a record (design 6.2).

    record = supervise(RunSpec(...))

The supervisor is a different process from the worker, so a completely stuck worker
can still be stopped and recorded:
  - tester still running after its act deadline (+ grace): kill -> AGENT_ERROR (timeout);
  - worker still alive after the hard limit: kill -> AGENT_ERROR (killed), unless the
    worker had already written its verdict, which is then kept (facts marked cut short);
  - worker gone without a verdict: AGENT_ERROR (crashed).
A run killed during the act phase gets the act time measured up to the kill, marked as
censored (design 16, point "time of a killed run").

recover(dir) cleans up after the supervisor itself was interrupted (design 16, point 3):
it kills every registered worker that is still alive, verdict or not, plus its mini MES,
keeps verdicts that were written, and marks runs without one as cancelled.
"""

import json
import subprocess
import sys
import threading
import time
from pathlib import Path

from src.config import ROOT
from src.harness.proctree import identity, is_same_process, kill_tree
from src.harness.records import STATUS_CANCELLED, RunRecord, utc_now, write_json_atomic
from src.harness.run_one import WORKER_FILE
from src.harness.spec import SPEC_FILE, RunSpec

ACT_GRACE_S = 5.0
POLL_S = 0.2


def spawn_worker(spec: RunSpec, cwd: Path | None = None, env: dict | None = None) -> subprocess.Popen:
    """Start the worker and register it (worker.json) before it may start any child.

    cwd is the source tree the worker runs from (the benchmark passes its frozen copy);
    env is the worker's environment (default: this process's own).
    """
    run_dir = Path(spec.run_dir)
    spec.save()
    log = open(run_dir / "worker.log", "w", encoding="utf-8")
    # Own process group: Ctrl+C in a terminal reaches the runner only; the runner then stops
    # its workers itself, so their runs are recorded as cancelled, not as crashed.
    group = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if sys.platform == "win32"
             else {"start_new_session": True})
    process = subprocess.Popen([sys.executable, "-m", "src.harness.run_one", str(run_dir)],
                               cwd=cwd or ROOT, env=env, stdout=log, stderr=subprocess.STDOUT, **group)
    log.close()  # the child keeps its own handle
    write_json_atomic(run_dir / WORKER_FILE, identity(process.pid) | {"registered_at": utc_now()})
    return process


def _load(run_dir: Path) -> RunRecord | None:
    try:
        return RunRecord.load(run_dir)
    except (OSError, json.JSONDecodeError, TypeError):
        return None


def _kill_children_of_record(record: RunRecord | None) -> None:
    """A mini MES whose worker died abruptly is no longer in the worker's tree: stop it by identity."""
    mes = (record.progress or {}).get("mes") if record else None
    if mes and is_same_process(mes):
        kill_tree(mes["pid"])


def record_from_spec(spec: RunSpec) -> RunRecord:
    return RunRecord(run_id=spec.run_id, experiment_id=spec.experiment_id, scenario_id=spec.scenario_id,
                     approach=spec.approach, defect_state=spec.defect_state, repeat=spec.repeat)


def _finalise(spec: RunSpec, reason: str | None, killed_at: float | None) -> RunRecord:
    run_dir = Path(spec.run_dir)
    record = _load(run_dir) or record_from_spec(spec)
    if record.terminal:
        if reason:
            record.notes.append(f"the worker was stopped after writing its verdict ({reason}); "
                                f"{record.progress.get('phase', 'a later phase')} was cut short")
            if record.facts is None:
                record.facts_status = "cut_short"
    elif reason == "cancelled":
        record.status = STATUS_CANCELLED
        record.verdict = None
        record.notes.append("cancelled: the benchmark was stopped while this run was in flight")
    else:
        record.status = record.verdict = "AGENT_ERROR"
        record.error_kind = reason or "crashed"
        if reason == "timeout":
            record.notes.append("the tester did not finish before its deadline and was stopped from outside")
        progress = record.progress or {}
        if killed_at and progress.get("phase") == "act" and progress.get("act_started_at"):
            phases = dict(record.timing.get("phases", {}))
            phases["act"] = round(killed_at - progress["act_started_at"], 4)
            record.timing = {**record.timing, "phases": phases, "censored": True}
    record.progress["phase"] = "done"
    record.finished_at = record.finished_at or utc_now()
    record.save(run_dir)
    return record


def supervise(spec: RunSpec, cwd: Path | None = None, env: dict | None = None,
              cancel: threading.Event | None = None) -> RunRecord:
    """Run one worker to its end. Setting `cancel` stops it from outside: the run becomes
    `cancelled`, unless the worker had already written its verdict, which is kept."""
    run_dir = Path(spec.run_dir)
    process = spawn_worker(spec, cwd=cwd, env=env)
    started = time.time()
    reason = None
    while process.poll() is None:
        now = time.time()
        record = _load(run_dir)
        progress = record.progress if record else {}
        if cancel is not None and cancel.is_set():
            reason = "cancelled"
        elif progress.get("phase") == "act" and now > progress.get("act_deadline", float("inf")) + ACT_GRACE_S:
            reason = "timeout"
        elif now - started > spec.hard_limit_s():
            reason = "killed"
        if reason:
            break
        time.sleep(POLL_S)

    if reason is None and cancel is not None and cancel.is_set():
        reason = "cancelled"  # the worker ended on its own while the stop was under way
    killed_at = None
    if reason:
        killed_at = time.time()
        kill_tree(process.pid)
        process.wait(timeout=30)
    _kill_children_of_record(_load(run_dir))
    return _finalise(spec, reason, killed_at)


def _run_dirs(folder: Path) -> list[Path]:
    folder = Path(folder)
    candidates = [folder] + [p for p in folder.iterdir() if p.is_dir()] if folder.is_dir() else []
    return [p for p in candidates if (p / WORKER_FILE).exists()]


def recover(folder: Path | str) -> dict[str, str]:
    """Clean up runs whose supervisor is gone. Returns run folder name -> status afterwards."""
    results = {}
    for run_dir in _run_dirs(Path(folder)):
        worker = json.loads((run_dir / WORKER_FILE).read_text(encoding="utf-8"))
        if is_same_process(worker):
            kill_tree(worker["pid"])
        record = _load(run_dir)
        _kill_children_of_record(record)

        if record is None and (run_dir / SPEC_FILE).exists():
            record = record_from_spec(RunSpec.load(run_dir))
        if record is None:
            continue
        if not record.terminal:
            record.status = STATUS_CANCELLED
            record.verdict = None
            record.notes.append("cancelled: the run was interrupted from outside")
            record.finished_at = utc_now()
        elif record.progress.get("phase") not in (None, "done"):
            record.notes.append(f"{record.progress['phase']} was cut short when the run was recovered")
            if record.facts is None:
                record.facts_status = "cut_short"
        record.progress["phase"] = "done"
        record.save(run_dir)
        results[run_dir.name] = record.status
    return results
