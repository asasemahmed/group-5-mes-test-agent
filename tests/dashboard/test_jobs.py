"""Starting and stopping jobs from the dashboard (plan step 7.2). Offline, real processes."""

import json
import os
import time
from pathlib import Path

import psutil
import pytest
from fastapi.testclient import TestClient

from src.dashboard.app import create_app
from src.harness.records import RUN_FILE, read_json
from src.harness.supervisor import recover
from tests.benchmark.test_stop import assert_nothing_left, processes_of, wait_for_acting_workers

BASE = "http://127.0.0.1:8000"


@pytest.fixture
def dashboard(tmp_path):
    app = create_app(reports_dir=tmp_path / "reports", stop_grace_s=2)
    with TestClient(app, base_url=BASE, follow_redirects=False) as client:
        client.token = app.state.token
        client.jobs = app.state.jobs
        yield client


def wait_until(check, timeout=90, every=0.5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(every)
    raise AssertionError("timed out")


def start_run(client, **extra):
    form = {"token": client.token, "scenario": "SP-03", "approach": "agent_with_verification", "defect": "on",
            "fake": "on"} | extra
    return client.post("/jobs/run", data=form)


def job_processes(client) -> list[psutil.Process]:
    root = psutil.Process(client.jobs.job.process.pid)
    return [root] + root.children(recursive=True)


def test_a_fake_run_started_from_the_dashboard_finishes(dashboard):
    response = start_run(dashboard)
    assert response.status_code == 303 and response.headers["location"].startswith("/runs/adhoc/SP-03-")
    path = response.headers["location"].removeprefix("/runs/")
    run = wait_until(lambda: (r := dashboard.get(f"/api/runs/{path}").json())["finished"] and not r["job_running"] and r)
    assert (run["status"], run["verdict"], run["claim"]["claim"]) == ("FAIL", "FAIL", "wrong_balance")
    assert run["attempts"] == 7 and run["latest_screenshot"] == "s07_a1.jpg"
    assert dashboard.get(f"/runs/{path}").status_code == 200


def test_an_offline_benchmark_shows_progress_and_its_own_results(dashboard):
    form = {"token": dashboard.token, "mode": "fake", "approaches": ["playwright_baseline", "agent_with_verification"],
            "scenarios": ["SP-01", "SP-03"], "repeats": "1", "concurrency": "2"}
    response = dashboard.post("/jobs/benchmark", data=form)
    assert response.status_code == 303
    path = response.headers["location"].removeprefix("/experiments/")
    seen = set()

    def finished():
        state = dashboard.get(f"/api/experiments/{path}").json()
        seen.add(state["terminal"])
        return state["status"] == "complete" and not dashboard.get("/api/job").json()["job"]["running"] and state

    state = wait_until(finished, timeout=120, every=0.3)
    assert state["terminal"] == state["planned"] == 8
    assert len(seen) > 2  # the count moved while the benchmark ran
    started_id = read_json(dashboard.jobs.job.folder / "experiment.json")["experiment_id"]
    page = dashboard.get(f"/experiments/{path}").text
    assert state["experiment_id"] == started_id and started_id in page
    assert "Not eligible for publication" in page


def test_one_job_at_a_time_and_stop_leaves_nothing(dashboard):
    first = start_run(dashboard)
    assert first.status_code == 303
    wait_until(lambda: (dashboard.jobs.job.folder / "worker.json").exists(), every=0.05)
    second = start_run(dashboard)
    assert second.status_code == 409 and "already running" in second.text
    processes = job_processes(dashboard)

    wrong = dashboard.post("/jobs/stop", data={"token": dashboard.token, "path": "adhoc/another-run"})
    assert wrong.status_code == 409 and dashboard.jobs.status()["running"]  # a button of another page stops nothing
    stopped = dashboard.post("/jobs/stop", data={"token": dashboard.token})
    assert stopped.status_code == 303
    assert dashboard.get(stopped.headers["location"]).status_code == 200  # the page a stop leads to renders
    assert not dashboard.get("/api/job").json()["job"]["running"]
    gone, alive = psutil.wait_procs(processes, timeout=10)
    assert not alive
    run = dashboard.get(f"/api/runs/{first.headers['location'].removeprefix('/runs/')}").json()
    assert run["status"] == "cancelled"  # stopped from outside, not crashed
    assert dashboard.post("/jobs/stop", data={"token": dashboard.token}).status_code == 409  # nothing to stop


def test_a_runner_that_ignores_stop_is_killed_with_its_workers(dashboard):
    hooks = {"spec": {"test_hooks": {"hang_in": "act"}, "tester_timeout_s": 60}, "ignore_stop": True}
    job = dashboard.jobs.start_benchmark(approaches=["playwright_baseline"], scenarios=["SP-03"], repeats=3,
                                        concurrency=3, fake=True, test_hooks=hooks)
    acting = wait_for_acting_workers(job.folder, 3)
    processes, ports = processes_of(job.folder, acting)
    processes += job_processes(dashboard)

    started = time.monotonic()
    assert dashboard.post("/jobs/stop", data={"token": dashboard.token, "path": job.path}).status_code == 303
    assert time.monotonic() - started < 1.5              # the request does not wait for the runner (grace is 2 s)
    state = dashboard.get("/api/job").json()["job"]      # and the dashboard keeps answering meanwhile
    assert state["stopped"] and (state["stopping"] or not state["running"])
    wait_until(lambda: not dashboard.get("/api/job").json()["job"]["running"], timeout=30)
    assert_nothing_left(processes, ports)
    for record in acting:
        assert read_json(job.folder / record.run_id / RUN_FILE)["status"] == "cancelled"
    assert dashboard.get(f"/api/experiments/{job.path}").json()["status"] == "interrupted"
    assert "Continue this experiment" in dashboard.get(f"/experiments/{job.path}").text


@pytest.mark.parametrize("headers, data, code", [
    ({}, {}, 403),                                                   # no token
    ({}, {"token": "wrong"}, 403),                                   # wrong token
    ({"Origin": "http://attacker.example"}, None, 403),              # foreign page, right token
    ({"Host": "attacker.example:8000"}, None, 400),                  # another host name
])
def test_start_and_stop_without_proper_protection_are_refused(dashboard, headers, data, code):
    form = {"scenario": "SP-03", "approach": "playwright_baseline"}
    form |= {"token": dashboard.token} if data is None else data
    assert dashboard.post("/jobs/run", data=form, headers=headers).status_code == code
    assert dashboard.post("/jobs/stop", data=form, headers=headers).status_code == code
    assert dashboard.jobs.status() is None  # nothing was started


def test_the_dashboards_own_origin_is_accepted(dashboard):
    response = start_run(dashboard, approach="playwright_baseline")
    assert response.status_code == 303
    dashboard.post("/jobs/stop", data={"token": dashboard.token}, headers={"Origin": BASE})
    assert not dashboard.jobs.status()["running"]
    json.dumps(dashboard.jobs.status())  # the job state is plain data


# ---- findings of the review of 2026-12-02 -------------------------------------------------------

HANG = {"spec": {"test_hooks": {"hang_in": "act"}, "tester_timeout_s": 60}}


def test_a_refused_benchmark_shows_its_reason(dashboard):
    form = {"token": dashboard.token, "mode": "fake", "scenarios": ["SP-99"], "repeats": "1"}
    response = dashboard.post("/jobs/benchmark", data=form)
    path = response.headers["location"].removeprefix("/experiments/")
    state = wait_until(lambda: (s := dashboard.get(f"/api/experiments/{path}").json())["status"] == "failed" and s, timeout=30)
    assert "unknown approach or scenario: SP-99" in state["message"] and state["active"] is False
    page = dashboard.get(f"/experiments/{path}").text
    assert "This benchmark did not start" in page and "SP-99" in page and "Starting…" not in page
    job = dashboard.get("/api/job").json()["job"]
    assert job["failed"] and job["exit_code"] == 2 and "SP-99" in job["log_tail"]
    assert "ended with an error" in dashboard.get("/bench").text


def test_limits_of_the_form_are_enforced_on_the_server(dashboard):
    for field, value in (("repeats", "99"), ("concurrency", "50"), ("repeats", "0")):
        response = dashboard.post("/jobs/benchmark", data={"token": dashboard.token, "mode": "fake", field: value})
        assert response.status_code == 409 and "must be between" in response.text
    assert dashboard.jobs.status() is None


def test_a_benchmark_is_stopped_cleanly_and_can_be_continued_from_the_dashboard(dashboard):
    job = dashboard.jobs.start_benchmark(approaches=["playwright_baseline"], scenarios=["SP-03"], repeats=1,
                                        concurrency=2, fake=True, test_hooks=HANG)
    acting = wait_for_acting_workers(job.folder, 2)
    processes, ports = processes_of(job.folder, acting)
    page = dashboard.get(f"/experiments/{job.path}").text
    assert "Stop benchmark" in page and acting[0].run_id in page       # in-flight runs are linked
    live = dashboard.get(f"/api/runs/{job.path}/{acting[0].run_id}").json()
    assert live["finished"] is False                                    # ... and can be watched
    assert dashboard.get(f"/runs/{job.path}/{acting[0].run_id}").status_code == 200

    assert dashboard.post("/jobs/stop", data={"token": dashboard.token, "path": job.path}).status_code == 303
    wait_until(lambda: not dashboard.get("/api/job").json()["job"]["running"], timeout=30)
    assert_nothing_left(processes, ports)
    state = dashboard.get(f"/api/experiments/{job.path}").json()
    assert (state["status"], state["resumable"]) == ("stopped", True)   # the runner ended by itself, with a summary
    assert (job.folder / "summary.json").exists()

    resumed = dashboard.post("/jobs/resume", data={"token": dashboard.token, "path": job.path})
    assert resumed.status_code == 303 and resumed.headers["location"] == f"/experiments/{job.path}"
    done = wait_until(lambda: (s := dashboard.get(f"/api/experiments/{job.path}").json())["status"] == "complete" and s, timeout=60)
    assert done["terminal"] == done["planned"] == 2
    wait_until(lambda: not dashboard.get("/api/job").json()["job"]["running"], timeout=30)
    assert "the experiment was resumed" in dashboard.get(f"/experiments/{job.path}").text


def test_a_benchmark_started_outside_the_dashboard_can_be_asked_to_stop(dashboard, tmp_path):
    import subprocess
    import sys

    from src.config import ROOT
    from src.dashboard.jobs import FAKE_DIR

    folder = tmp_path / "reports" / "experiments" / "from-the-command-line"
    runner = subprocess.Popen([sys.executable, "-m", "src.benchmark.runner", "--output-dir", str(folder), "--fake-llm", str(FAKE_DIR),
                               "--approaches", "playwright_baseline", "--scenarios", "SP-03", "--repeats", "1",
                               "--test-hooks", json.dumps(HANG)], cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        acting = wait_for_acting_workers(folder, 2)
        processes, ports = processes_of(folder, acting)
        path = "experiments/from-the-command-line"
        state = dashboard.get(f"/api/experiments/{path}").json()
        assert (state["status"], state["active"], state["job_running"]) == ("running", True, False)
        assert dashboard.post("/jobs/stop", data={"token": dashboard.token, "path": path}).status_code == 303
        assert runner.wait(timeout=60) == 1
        assert_nothing_left(processes, ports)
        assert dashboard.get(f"/api/experiments/{path}").json()["status"] == "stopped"
    finally:
        if runner.poll() is None:
            runner.kill()


def test_shutdown_cleans_up_after_a_job_whose_process_is_already_gone(dashboard):
    """E.g. the job was killed from outside: its worker must not keep running unsupervised."""
    assert start_run(dashboard).status_code == 303
    job = dashboard.jobs.job
    wait_until(lambda: (job.folder / "worker.json").exists(), every=0.05)
    worker = psutil.Process(json.loads((job.folder / "worker.json").read_text())["pid"])
    job.process.kill()
    job.process.wait(timeout=10)
    assert worker.is_running()

    dashboard.jobs.shutdown()
    gone, alive = psutil.wait_procs([worker], timeout=10)
    assert not alive
    assert read_json(job.folder / RUN_FILE)["status"] == "cancelled"


def test_a_continued_experiment_is_shown_as_starting_until_its_runner_reports(dashboard, monkeypatch):
    """Right after "Continue" progress.json still holds the state of the start before."""
    folder = dashboard.jobs.reports / "experiments" / "old"
    folder.mkdir(parents=True)
    (folder / "experiment.json").write_text(json.dumps({"experiment_id": "old", "mode": "fake", "planned_runs": []}))
    (folder / "progress.json").write_text(json.dumps({"status": "stopped"}))
    assert dashboard.get("/api/experiments/experiments/old").json()["status"] == "stopped"
    monkeypatch.setattr(dashboard.jobs, "status", lambda: {"kind": "benchmark", "path": "experiments/old", "running": True,
                                                           "stopping": False, "stopped": False, "failed": False, "page": "/"})
    state = dashboard.get("/api/experiments/experiments/old").json()
    assert (state["status"], state["resumable"], state["job_running"]) == ("starting", False, True)
    assert 'data-status="starting"' in dashboard.get("/experiments/experiments/old").text  # so the page keeps polling


# ---- a dashboard that is killed and cannot stop its job itself ------------------------------------

KILLED_DASHBOARD = """
import json, os, sys, time
from pathlib import Path
from src.dashboard.jobs import JobManager
jobs = JobManager(Path(sys.argv[1]))
job = jobs.start_benchmark(approaches=["playwright_baseline"], scenarios=["SP-03"], repeats=1, concurrency=2,
                           fake=True, test_hooks=json.loads(sys.argv[2]))
print(os.getpid(), job.process.pid, job.folder, flush=True)
time.sleep(300)
"""


def test_a_benchmark_stops_itself_when_its_dashboard_is_killed(tmp_path):
    import subprocess
    import sys

    from src.benchmark.runner import PROGRESS_FILE
    from src.config import ROOT

    owner = subprocess.Popen([sys.executable, "-c", KILLED_DASHBOARD, str(tmp_path / "reports"), json.dumps(HANG)],
                             cwd=ROOT, stdout=subprocess.PIPE, text=True)
    runner = None
    try:
        owner_pid, runner_pid, folder = owner.stdout.readline().strip().split(" ", 2)
        runner = psutil.Process(int(runner_pid))
        acting = wait_for_acting_workers(Path(folder), 2)
        processes, ports = processes_of(Path(folder), acting)
        psutil.Process(int(owner_pid)).kill()  # the interpreter itself (in a Windows venv `owner` is its launcher)
        owner.kill()
        owner.wait(timeout=10)
        assert runner.is_running()             # nobody told the runner anything

        gone, alive = psutil.wait_procs([runner], timeout=60)
        assert not alive
        assert_nothing_left(processes, ports)
        for record in acting:
            assert read_json(Path(folder) / record.run_id / RUN_FILE)["status"] == "cancelled"
        assert read_json(Path(folder) / PROGRESS_FILE)["status"] == "stopped"
    finally:
        owner.stdout.close()
        if owner.poll() is None:
            owner.kill()
        if runner is not None and runner.is_running():  # the test failed: leave nothing behind
            runner.kill()
            recover(folder)


def test_a_single_run_whose_dashboard_is_gone_is_cancelled(tmp_path):
    import subprocess
    import sys

    from src.config import ROOT
    from src.harness.proctree import OWNER_ENV, identity

    gone = subprocess.Popen([sys.executable, "-c", "pass"])
    owner = identity(gone.pid)
    gone.wait(timeout=30)
    folder = tmp_path / "run"
    command = [sys.executable, "-m", "src.agent.runner", "--scenario", "SP-03", "--approach", "playwright_baseline",
               "--run-dir", str(folder)]
    done = subprocess.run(command, cwd=ROOT, env=os.environ | {OWNER_ENV: json.dumps(owner)}, capture_output=True,
                          text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert read_json(folder / RUN_FILE)["status"] == "cancelled"
    worker = json.loads((folder / "worker.json").read_text())
    assert not psutil.pid_exists(worker["pid"]) or psutil.Process(worker["pid"]).create_time() != worker["create_time"]


def test_a_run_started_from_a_terminal_has_no_owner_to_watch():
    from src.harness.proctree import OWNER_ENV, watch_owner

    called = []
    assert watch_owner(called.append, environ={}) is False
    assert watch_owner(called.append, environ={OWNER_ENV: "not json"}) is False
    assert called == []
