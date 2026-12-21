"""Read side of the dashboard on the checked-in fixture reports (plan step 7.1)."""

import json

import pytest
from fastapi.testclient import TestClient

from src.config import ROOT
from src.dashboard.app import _pct, create_app

FIXTURES = ROOT / "tests" / "fixtures" / "reports"
RUN = "adhoc/SP-03-agent_with_verification-defect-sample"
EXPERIMENT = "experiments/offline-sample"


@pytest.fixture(scope="module")
def client():
    with TestClient(create_app(reports_dir=FIXTURES), base_url="http://127.0.0.1:8000") as client:
        yield client


def test_pages_render(client):
    home = client.get("/bench")
    assert home.status_code == 200
    assert EXPERIMENT in home.text and "SP-03-agent_with_verification-defect-sample" in home.text
    assert client.get(f"/runs/{RUN}").status_code == 200
    assert client.get(f"/experiments/{EXPERIMENT}").status_code == 200
    assert client.get(f"/runs/{EXPERIMENT}/SP-03-playwright_baseline-clean-r1").status_code == 200


def test_run_endpoint_returns_status_attempts_and_latest_screenshot(client):
    run = client.get(f"/api/runs/{RUN}").json()
    record = json.loads((FIXTURES / RUN / "run.json").read_text())
    trace = (FIXTURES / RUN / "trace.jsonl").read_text().splitlines()
    assert (run["status"], run["verdict"], run["claim"]) == (record["status"], record["verdict"], record["claim"])
    assert run["attempts"] == len(trace) and run["finished"]
    assert run["latest_screenshot"] == "s07_a1.jpg"
    image = client.get(run["screenshot_url"])
    assert image.status_code == 200 and image.headers["content-type"] == "image/jpeg"
    assert all("/" not in (step["screenshot"] or "") for step in run["trace"])  # names only, no machine paths


def test_results_page_shows_the_numbers_and_eligibility_of_summary_json(client):
    summary = json.loads((FIXTURES / EXPERIMENT / "summary.json").read_text())
    page = client.get(f"/experiments/{EXPERIMENT}").text
    for name, numbers in summary["approaches"].items():
        row = page.split(f'data-approach="{name}"')[1].split("</tr>")[0]
        for metric in ("TCR", "DDR", "DRP", "FPR"):
            assert f"<td>{_pct(numbers[metric])}</td>" in row
        assert f"{numbers['terminal']} / {numbers['planned']}" in row
    assert ("Eligible for publication" if summary["eligibility"]["eligible"] else "Not eligible for publication") in page
    for reason in summary["eligibility"]["reasons"]:
        assert reason in page
    api = client.get(f"/api/experiments/{EXPERIMENT}").json()
    assert (api["experiment_id"], api["terminal"], api["planned"], api["status"]) == (
        summary["experiment_id"], summary["terminal"], summary["planned"], "complete")


@pytest.mark.parametrize("url", [
    "/runs/%2e%2e/%2e%2e/src", "/api/runs/%2e%2e/%2e%2e/src", "/files/%2e%2e/%2e%2e/src/config.py",
    "/files/%2e%2e%2f%2e%2e%2fREADME.md", "/experiments/%2e%2e", "/files//etc/hosts", "/files/..%5c..%5cREADME.md",
])
def test_a_path_outside_reports_is_refused(client, url):
    response = client.get(url)
    assert response.status_code in (400, 404)
    assert "refused" in response.text or "not found" in response.text


def test_only_screenshots_are_served(client):
    assert client.get(f"/files/{EXPERIMENT}/results.csv").status_code == 404
    assert client.get(f"/files/{RUN}/run.json").status_code == 404


def test_a_request_to_another_host_name_is_refused(client):
    assert client.get("/", headers={"Host": "attacker.example"}).status_code == 400
    assert client.get("/", headers={"Host": "localhost:8000"}).status_code == 200
