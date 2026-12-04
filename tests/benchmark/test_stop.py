"""Stop, cancel and clean-up of a benchmark (plan step 6.3). Offline, on both systems."""

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil
import pytest

from src.benchmark.runner import PROGRESS_FILE, STOP_FILE, Options, run_benchmark
from src.config import ROOT, load_settings
from src.harness.records import RUN_FILE, RunRecord, read_json
from tests.benchmark.test_runner import CLEAN_GIT, FAKE_FIXTURES, started

OFFLINE = load_settings(env_file=None, environ={})
PLAN = dict(fake_llm=FAKE_FIXTURES, approaches=["playwright_baseline"], scenarios=["SP-03"], repeats=3, concurrency=3)
HANG = {"test_hooks": {"hang_in": "act"}, "tester_timeout_s": 60}  # a failed test leaves nothing for long


def bench(folder: Path, **options):
    return run_benchmark(Options(output_dir=folder, **(PLAN | options)), settings=OFFLINE, git=CLEAN_GIT)


def wait_for_acting_workers(folder: Path, count: int, timeout: float = 60) -> list[RunRecord]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        records = [RunRecord.load(folder / name) for name in started(folder)]
        acting = [r for r in records if r and r.progress.get("phase") == "act" and r.progress.get("mes")]
        if len(acting) >= count:
            return acting
        time.sleep(0.2)
    raise AssertionError(f"{count} workers never reached the act phase")


def processes_of(folder: Path, records: list[RunRecord]) -> tuple[list[psutil.Process], list[int]]:
    """Every worker with its mini MES and browser, and the ports the mini MES instances listen on."""
    processes, ports = [], []
    for record in records:
        worker = psutil.Process(json.loads((folder / record.run_id / "worker.json").read_text())["pid"])
        processes += [worker] + worker.children(recursive=True)
        mes = psutil.Process(record.progress["mes"]["pid"])
        # In a Windows virtual environment this is the launcher; the interpreter that listens is its child.
        for process in [mes] + mes.children(recursive=True):
            connections = getattr(process, "net_connections", None) or process.connections
            ports += [c.laddr.port for c in connections(kind="tcp") if c.status == psutil.CONN_LISTEN]
    assert len(ports) == len(records)
    return processes, ports


def assert_nothing_left(processes: list[psutil.Process], ports: list[int]) -> None:
    gone, alive = psutil.wait_procs(processes, timeout=10)
    assert not alive, [p.pid for p in alive]
    for port in ports:
        # nothing listens on the port any more (binding is no test: the system may have
        # handed the same number to an outgoing connection of a later run in the meantime)
        with socket.socket() as probe:
            probe.settimeout(2)
            assert probe.connect_ex(("127.0.0.1", port)) != 0, f"something still listens on {port}"


def test_stop_cancels_in_flight_runs_and_leaves_nothing(tmp_path):
    folder = tmp_path / "exp"
    result = {}
    thread = threading.Thread(target=lambda: result.update(bench(folder, spec_overrides=HANG)))
    thread.start()
    acting = wait_for_acting_workers(folder, 3)
    processes, ports = processes_of(folder, acting)

    (folder / STOP_FILE).write_text("now")
    thread.join(timeout=60)
    assert not thread.is_alive()

    assert result["status"] == "stopped"
    assert sorted(r.run_id for r in acting) == started(folder)  # the other three never started
    for record in acting:
        after = read_json(folder / record.run_id / RUN_FILE)
        assert (after["status"], after["verdict"]) == ("cancelled", None)
    assert (result["cancelled"], result["terminal"], result["pending"]) == (3, 0, 6)  # cancelled runs are still to run
    assert_nothing_left(processes, ports)

    # resume: the cancelled runs run again, their old folders are kept, everything ends terminal
    summary = bench(folder)
    assert (summary["status"], summary["terminal"], summary["planned"]) == ("complete", 6, 6)
    for record in acting:
        assert (folder / f"{record.run_id}.cancelled-1" / RUN_FILE).exists()
    reasons = summary["eligibility"]["reasons"]
    assert {"the experiment was resumed", "the experiment was stopped",
            "part of the experiment was cancelled or run again"} <= set(reasons)
    assert not (folder / STOP_FILE).exists()

    shutil.rmtree(folder)  # nothing holds a file in it any more


def test_the_stop_event_of_a_signal_handler_stops_the_benchmark(tmp_path):
    folder = tmp_path / "exp"
    stop = threading.Event()
    result = {}
    thread = threading.Thread(target=lambda: result.update(bench(folder, repeats=1, concurrency=2,
                                                                 spec_overrides=HANG, stop_event=stop)))
    thread.start()
    processes, ports = processes_of(folder, wait_for_acting_workers(folder, 2))
    stop.set()
    thread.join(timeout=60)
    assert result["status"] == "stopped" and result["cancelled"] == 2
    assert_nothing_left(processes, ports)


def test_a_stop_that_cancels_the_last_runs_before_the_loop_looks_again_is_a_stop(tmp_path, monkeypatch):
    """The stop event reaches the supervisors directly. If every run in flight is cancelled while
    the loop still waits, the loop ends without having seen the request: still "stopped"."""
    import src.benchmark.runner as runner
    real_wait = runner.wait

    def slow_wait(futures, timeout, return_when):
        time.sleep(3)  # long enough for both cancellations to finish inside one wait
        return real_wait(futures, timeout=timeout, return_when=return_when)

    folder = tmp_path / "exp"
    stop = threading.Event()
    result = {}
    thread = threading.Thread(target=lambda: result.update(bench(folder, repeats=1, concurrency=2,
                                                                 spec_overrides=HANG, stop_event=stop)))
    thread.start()
    processes, ports = processes_of(folder, wait_for_acting_workers(folder, 2))
    monkeypatch.setattr(runner, "wait", slow_wait)
    time.sleep(0.6)  # the loop's current short wait ends; the next one is the slow one
    stop.set()
    thread.join(timeout=60)
    assert result["status"] == "stopped" and result["cancelled"] == 2
    assert read_json(folder / PROGRESS_FILE)["stops"][-1]["reason"] == "stopped"
    assert_nothing_left(processes, ports)


def test_a_worker_over_its_hard_limit_is_killed_and_recorded(tmp_path):
    folder = tmp_path / "exp"
    stuck = "SP-03-playwright_baseline-clean-r1"
    limits = dict(startup_allowance_s=1, tester_timeout_s=1, judge_timeout_s=1, facts_timeout_s=1,
                  teardown_allowance_s=1, margin_s=1, test_hooks={"hang_in": "startup"})
    summary = bench(folder, repeats=1, run_overrides={stuck: limits})
    record = read_json(folder / stuck / RUN_FILE)
    assert (record["status"], record["error_kind"]) == ("AGENT_ERROR", "killed")
    assert summary["status"] == "complete" and summary["terminal"] == 2
    reasons = summary["eligibility"]["reasons"]
    assert not [r for r in reasons if "stopped" in r or "cancelled" in r or "resumed" in r]


RUNNER_SCRIPT = """
import sys
from pathlib import Path
from src.benchmark.runner import Options, run_benchmark
from src.config import load_settings
from tests.benchmark.test_stop import HANG, PLAN
from tests.benchmark.test_runner import CLEAN_GIT
run_benchmark(Options(output_dir=Path(sys.argv[1]), spec_overrides=HANG, **PLAN),
              settings=load_settings(env_file=None, environ={}), git=CLEAN_GIT)
"""


def test_a_runner_killed_from_outside_is_cleaned_up_by_the_next_start(tmp_path):
    folder = tmp_path / "exp"
    runner = subprocess.Popen([sys.executable, "-c", RUNNER_SCRIPT, str(folder)], cwd=ROOT)
    acting = wait_for_acting_workers(folder, 3)
    processes, ports = processes_of(folder, acting)
    runner.kill()  # only the runner: its workers keep running
    runner.wait(timeout=10)
    assert all(p.is_running() for p in processes[:1])

    summary = bench(folder)  # recover finds the workers through worker.json and stops them
    assert_nothing_left(processes, ports)
    for record in acting:
        old = read_json(folder / f"{record.run_id}.cancelled-1" / RUN_FILE)
        assert old["status"] == "cancelled"
    assert (summary["status"], summary["terminal"]) == ("complete", 6)
    assert "the experiment was resumed" in summary["eligibility"]["reasons"]
    assert read_json(folder / PROGRESS_FILE)["status"] == "complete"


@pytest.mark.skipif(sys.platform == "win32", reason="process groups and SIGINT work differently on Windows")
def test_ctrl_c_in_a_terminal_cancels_the_runs_instead_of_crashing_them(tmp_path):
    folder = tmp_path / "exp"
    hooks = json.dumps({"spec": HANG})
    command = [sys.executable, "-m", "src.benchmark.runner", "--output-dir", str(folder), "--fake-llm", str(FAKE_FIXTURES),
               "--approaches", "playwright_baseline", "--scenarios", "SP-03", "--repeats", "1", "--test-hooks", hooks]
    runner = subprocess.Popen(command, cwd=ROOT, start_new_session=True,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    acting = wait_for_acting_workers(folder, 2)
    processes, ports = processes_of(folder, acting)
    os.killpg(runner.pid, signal.SIGINT)  # what Ctrl+C does: the whole foreground group gets it
    assert runner.wait(timeout=60) == 1
    assert_nothing_left(processes, ports)
    for record in acting:
        assert read_json(folder / record.run_id / RUN_FILE)["status"] == "cancelled"
    assert read_json(folder / PROGRESS_FILE)["status"] == "stopped"


@pytest.mark.skipif(sys.platform != "win32", reason="Ctrl+Break is a Windows console event")
def test_ctrl_break_on_windows_cancels_the_runs_instead_of_crashing_them(tmp_path):
    folder = tmp_path / "exp"
    hooks = json.dumps({"spec": HANG})
    command = [sys.executable, "-m", "src.benchmark.runner", "--output-dir", str(folder), "--fake-llm", str(FAKE_FIXTURES),
               "--approaches", "playwright_baseline", "--scenarios", "SP-03", "--repeats", "1", "--test-hooks", hooks]
    runner = subprocess.Popen(command, cwd=ROOT, creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        acting = wait_for_acting_workers(folder, 2)
        processes, ports = processes_of(folder, acting)
        runner.send_signal(signal.CTRL_BREAK_EVENT)  # reaches the runner's group; each worker has its own
        assert runner.wait(timeout=60) == 1
        assert_nothing_left(processes, ports)
        for record in acting:
            assert read_json(folder / record.run_id / RUN_FILE)["status"] == "cancelled"
        assert read_json(folder / PROGRESS_FILE)["status"] == "stopped"
    finally:
        if runner.poll() is None:
            runner.kill()
