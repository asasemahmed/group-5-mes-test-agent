"""Starting and stopping jobs from the dashboard (plan step 7.2). Offline, real processes."""

import json
import time

import psutil
import pytest
from fastapi.testclient import TestClient

from src.dashboard.app import create_app
from src.harness.records import RUN_FILE, read_json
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

    stopped = dashboard.post("/jobs/stop", data={"token": dashboard.token})
    assert stopped.status_code == 303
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

    assert dashboard.post("/jobs/stop", data={"token": dashboard.token}).status_code == 303
    assert_nothing_left(processes, ports)
    for record in acting:
        assert read_json(job.folder / record.run_id / RUN_FILE)["status"] == "cancelled"
    assert dashboard.get(f"/api/experiments/{job.path}").json()["status"] == "interrupted"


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
