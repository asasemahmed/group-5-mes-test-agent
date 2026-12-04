"""The live stage of a demo run (/live/...): page, log data and live pictures."""

import json

import pytest
from fastapi.testclient import TestClient

from src.agent.presenter import EVENTS_FILE, FRAME_FILE, LIVE_DIR
from src.dashboard import app as dashboard_app
from src.dashboard.app import create_app

BASE = "http://127.0.0.1:8000"
JPEG = b"\xff\xd8\xff\xe0 a picture"


@pytest.fixture
def reports(tmp_path):
    run = tmp_path / "reports" / "adhoc" / "demo-run"
    (run / LIVE_DIR).mkdir(parents=True)
    (run / "run.json").write_text(json.dumps({
        "run_id": "demo-run", "scenario_id": "SP-03", "approach": "agent_with_verification", "defect_state": "defect",
        "status": "FAIL", "verdict": "FAIL", "judge": "oracle", "claim": {"claim": "wrong_balance", "observed_stock": 6},
        "progress": {"phase": "done"}, "timing": {}, "usage": {}, "notes": []}))
    events = [{"type": "start", "at": 1.0, "scenario": "SP-03", "instruction": "Issue 2 conveyor belts"},
              {"type": "thinking", "at": 2.0, "step": 1, "attempt": 1, "page": {"title": "Home · Mini MES"}},
              {"type": "action", "at": 3.0, "step": 1, "attempt": 1, "thought": "open the form", "action": "click"}]
    (run / LIVE_DIR / EVENTS_FILE).write_text("".join(json.dumps(e) + "\n" for e in events) + '{"cut off', encoding="utf-8")
    (run / LIVE_DIR / FRAME_FILE).write_bytes(JPEG)
    (tmp_path / "reports" / "adhoc" / "old-run").mkdir()
    (tmp_path / "reports" / "adhoc" / "old-run" / "run.json").write_text(json.dumps({"run_id": "old-run", "progress": {"phase": "done"}}))
    return tmp_path / "reports"


@pytest.fixture
def client(reports, monkeypatch):
    monkeypatch.setattr(dashboard_app, "FRAME_WAIT_S", 0.2)
    with TestClient(create_app(reports_dir=reports), base_url=BASE) as client:
        yield client


def test_the_stage_page_and_its_log_data(client):
    page = client.get("/live/adhoc/demo-run")
    assert page.status_code == 200 and 'data-path="adhoc/demo-run"' in page.text and "/static/live.js" in page.text
    data = client.get("/api/live/adhoc/demo-run").json()
    assert [e["type"] for e in data["events"]] == ["start", "thinking", "action"]   # the cut-off line is skipped
    assert data["verdict"] == "FAIL" and data["finished"] and data["frame_version"].isdigit()
    assert client.get("/runs/adhoc/demo-run").text.count("/live/adhoc/demo-run") == 1   # the run page links to it


def test_the_latest_picture_is_sent_once_it_is_newer(client):
    first = client.get("/live-frame/adhoc/demo-run")
    assert first.status_code == 200 and first.content == JPEG and first.headers["content-type"] == "image/jpeg"
    version = first.headers["x-frame-version"]
    assert client.get(f"/live-frame/adhoc/demo-run?after={version}").status_code == 204   # nothing newer came
    assert client.get("/live-frame/adhoc/demo-run?after=nonsense").status_code == 200


def test_a_run_without_live_data(client):
    assert client.get("/live/adhoc/old-run").status_code == 200
    data = client.get("/api/live/adhoc/old-run").json()
    assert data["events"] == [] and data["frame_version"] is None
    assert client.get("/live-frame/adhoc/old-run").status_code == 204
    assert client.get("/live/adhoc/nothing-here").status_code == 404


@pytest.mark.parametrize("url", ["/live/..%2F..%2Fetc", "/api/live/..%2Fsecret", "/live-frame/..%2F..%2Fetc"])
def test_paths_outside_the_reports_are_refused(client, url):
    assert client.get(url).status_code in (400, 404)
