"""Pages must render for every state a run or experiment folder can be in (review of 2026-12-02)."""

import json
import os

import pytest
from fastapi.testclient import TestClient

from src.dashboard.app import create_app
from src.harness.proctree import identity

BASE = "http://127.0.0.1:8000"
RUN = {"experiment_id": "adhoc", "scenario_id": "SP-03", "approach": "pure_agent", "defect_state": "clean",
       "status": "running", "verdict": None, "timing": {}, "usage": {}, "notes": [], "progress": {"phase": "act"}}
ODD_RUNS = {
    "in-act": {"timing": {"phases": {"startup": 1.4}}},
    "cancelled-early": {"status": "cancelled", "progress": {"phase": "done"}},
    "startup-failed": {"status": "AGENT_ERROR", "verdict": "AGENT_ERROR", "progress": {"phase": "done"},
                       "timing": {"phases": {"startup": 2.0, "teardown": 0.1}, "end_to_end": 2.1}},
    "odd-shapes": {"status": "FAIL", "verdict": "FAIL", "claim": "wrong_balance", "timing": "soon", "usage": None,
                   "notes": "none", "progress": None, "oracle_verdict": "FAIL", "model_verdict": []},
}


@pytest.fixture
def reports(tmp_path):
    root = tmp_path / "reports"
    for name, changes in ODD_RUNS.items():
        folder = root / "adhoc" / name
        folder.mkdir(parents=True)
        (folder / "run.json").write_text(json.dumps(RUN | {"run_id": name} | changes))
    (root / "adhoc" / "odd-shapes" / "trace.jsonl").write_text('7\n{"step": 1, "action": "click [1]"}\n')
    return root


@pytest.fixture
def client(reports):
    with TestClient(create_app(reports_dir=reports), base_url=BASE, follow_redirects=False) as client:
        client.token = client.app.state.token
        yield client


def experiment(reports, name, progress=None, summary=None, manifest=None):
    folder = reports / "experiments" / name
    folder.mkdir(parents=True)
    cells = [{"run_id": "SP-03-playwright_baseline-clean-r1", "scenario_id": "SP-03", "approach": "playwright_baseline",
              "defect_state": "clean", "repeat": 1}]
    (folder / "experiment.json").write_text(json.dumps(manifest or {"experiment_id": name, "mode": "fake", "planned_runs": cells}))
    if progress is not None:
        (folder / "progress.json").write_text(json.dumps(progress))
    if summary is not None:
        (folder / "summary.json").write_text(json.dumps(summary))
    return folder


@pytest.mark.parametrize("name", list(ODD_RUNS))
def test_the_run_page_renders_for_every_state(client, name):
    assert client.get(f"/runs/adhoc/{name}").status_code == 200
    assert client.get("/").status_code == 200


def test_a_running_record_is_not_finished(client):
    states = {name: client.get(f"/api/runs/adhoc/{name}").json()["finished"] for name in ODD_RUNS}
    assert states == {"in-act": False, "cancelled-early": True, "startup-failed": True, "odd-shapes": True}
    assert "Time and cost" not in client.get("/runs/adhoc/in-act").text  # not shown before the end
    assert len(client.get("/api/runs/adhoc/odd-shapes").json()["trace"]) == 1  # the line that is no object is skipped


def test_files_of_another_shape_do_not_break_the_pages(client, reports):
    (reports / "adhoc" / "in-act" / "run.json").write_text('"just a string"')
    experiment(reports, "lists", progress=[1, 2], summary=[3])
    experiment(reports, "thin-summary", progress={"status": "complete"}, summary={"approaches": {"pure_agent": {}}})
    experiment(reports, "odd-plan", manifest={"experiment_id": "x", "planned_runs": [{"no": "id"}, 5]})
    folder = experiment(reports, "bad-csv", progress={"status": "complete"})
    (folder / "results.csv").write_bytes(b"run_id,published_s\n\xff\xfe,abc\n")
    assert client.get("/").status_code == 200
    for name in ("lists", "thin-summary", "odd-plan", "bad-csv"):
        assert client.get(f"/experiments/experiments/{name}").status_code == 200
        assert client.get(f"/api/experiments/experiments/{name}").status_code == 200


def test_an_experiment_without_a_living_runner_is_interrupted(client, reports):
    experiment(reports, "dead", progress={"status": "running", "runner": {"pid": 1, "create_time": 1.0}, "running": ["x"]})
    experiment(reports, "no-progress")
    experiment(reports, "alive", progress={"status": "running", "runner": identity(os.getpid()),
                                           "running": ["SP-03-playwright_baseline-clean-r1"]})
    assert client.get("/api/experiments/experiments/dead").json() | {"path": ""} == {
        "path": "", "experiment_id": "dead", "mode": "fake", "scored": None, "model": None, "created_at": None,
        "status": "interrupted", "active": False, "resumable": True, "planned": 1, "terminal": 0, "pending": 1,
        "running": [], "job_running": False, "stopping": False, "job_failure": None}
    assert client.get("/api/experiments/experiments/no-progress").json()["status"] == "interrupted"
    alive = client.get("/api/experiments/experiments/alive").json()
    assert (alive["status"], alive["active"], alive["resumable"]) == ("running", True, False)
    page = client.get("/experiments/experiments/alive").text
    assert 'href="/runs/experiments/alive/SP-03-playwright_baseline-clean-r1"' in page  # the in-flight run is a link
    assert "Stop benchmark" in page and "Continue this experiment" not in page
    assert "Continue this experiment" in client.get("/experiments/experiments/dead").text


def test_unknown_folders_are_not_found(client):
    assert client.get("/api/experiments/experiments/nope").status_code == 404
    assert client.get("/experiments/experiments/nope").status_code == 404
    assert client.get("/api/runs/adhoc/nope").status_code == 404


def test_a_folder_name_with_url_characters_is_linked_correctly(client, reports):
    experiment(reports, "x y#z%q", progress={"status": "complete"})
    home = client.get("/bench").text
    assert 'href="/experiments/experiments/x%20y%23z%25q"' in home
    assert client.get("/experiments/experiments/x%20y%23z%25q").status_code == 200


@pytest.mark.parametrize("name", ["a%3Fb", "a%3Ab", "a%2Ab", "a%7Cb", "a%22b", "a%3Cb", "a%0Ab"])
def test_a_name_no_system_allows_is_refused_not_an_error(client, name):
    """On Windows such a name makes every file call fail; no folder of ours can have it."""
    for url in (f"/experiments/experiments/{name}", f"/api/runs/adhoc/{name}", f"/files/adhoc/{name}/x.jpg"):
        assert client.get(url).status_code in (400, 404)  # a line break does not even reach the route


def test_no_other_page_may_frame_the_dashboard(client):
    for response in (client.get("/"), client.get("/api/job"), client.get("/", headers={"Host": "attacker.example"})):
        assert response.headers["x-frame-options"] == "DENY"
        assert response.headers["content-security-policy"] == "frame-ancestors 'none'"


@pytest.mark.parametrize("host", ["[", "[::1", "", "127.0.0.1.attacker.example", "localhost@attacker.example"])
def test_a_malformed_or_foreign_host_is_refused_not_an_error(client, host):
    assert client.get("/", headers={"Host": host}).status_code == 400


def test_malformed_requests_are_refused_not_errors(client):
    assert client.post("/jobs/stop", data={"token": "geheim-ü"}).status_code == 403
    assert client.get("/runs/adhoc/" + "a" * 300).status_code == 400
    assert client.get("/files/" + "a/" * 600 + "x.jpg").status_code == 400


def test_stop_and_resume_need_something_to_act_on(client, reports):
    experiment(reports, "done", progress={"status": "complete"})
    data = {"token": client.token, "path": "experiments/done"}
    assert client.post("/jobs/stop", data=data).status_code == 409      # nothing is running there
    assert client.post("/jobs/resume", data=data).status_code == 409    # complete: nothing to continue
    assert client.post("/jobs/resume", data={"token": client.token, "path": "../outside"}).status_code == 400
    assert client.post("/jobs/resume", data={"path": "experiments/done"}).status_code == 403
    assert not (reports / "experiments" / "done" / "STOP").exists()
