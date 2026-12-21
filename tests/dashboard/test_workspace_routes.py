"""The routes between the workspace page and a live session, with the scripted model."""

import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor

import psutil
import pytest
from fastapi.testclient import TestClient

from src.config import Settings
from src.dashboard import jobs as jobs_module
from src.dashboard import workspace as workspace_module
from src.dashboard.app import create_app
from src.workspace import limits
from tests.workspace.conftest import ISSUE, MARKER, click, reply

HOST = {"Host": "127.0.0.1"}
SETUP = {"test": ISSUE}
GO_KEY = "oc_sk_marker_0123456789"


class Client:
    def __init__(self, reports, replies=None, hooks=None, live=False):
        self.reports = reports
        script = None
        if not live:
            script = reports.parent / "script.json"
            script.write_text(json.dumps({"cost_usd": 0.0006, "replies": replies or []}), encoding="utf-8")
        self.app = create_app(reports_dir=reports, session_script=script, session_hooks=hooks)
        self.http = TestClient(self.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))
        self.headers = {"X-Dashboard-Token": self.app.state.token}
        self.events, self.offset = [], 0

    def post(self, url, data=None, **options):
        return self.http.post(url, json=data or {}, headers=self.headers, **options)

    def start(self, **data):
        answer = self.post("/session/start", {"setup": SETUP, "case_id": None, "pace": "fast"} | data)
        assert answer.status_code == 200, answer.text
        self.id, self.events, self.offset = answer.json()["session"], [], 0
        return self.id

    def poll(self, wait=10):
        answer = self.http.get(f"/api/session/{self.id}/events?after={self.offset}&wait={wait}").json()
        self.events += answer["events"]
        self.offset = answer["offset"]
        return answer

    def until(self, type_, count=1, timeout=25):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            hits = [e for e in self.events if e["type"] == type_]
            if len(hits) >= count:
                return hits[count - 1]
            self.poll(wait=0.5)
        raise AssertionError(f"no {type_}: {[e['type'] for e in self.events]}")

    def command(self, id_, type_, session=None, **fields):
        return self.post(f"/session/{session or self.id}/command", {"id": id_, "type": type_, **fields})

    def end(self):
        assert self.post(f"/session/{self.id}/end").status_code == 200
        deadline = time.monotonic() + 15
        while self.app.state.jobs.status()["running"]:
            assert time.monotonic() < deadline, "the session did not end"
            time.sleep(0.05)

    @property
    def folder(self):
        return self.reports / "sessions" / self.id


@pytest.fixture
def dashboard(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", MARKER)
    made = []

    def make(replies=None, **options):
        made.append(Client(tmp_path / f"reports{len(made)}", replies, **options))
        return made[-1]

    yield make
    for one in made:
        one.app.state.jobs.shutdown()


# ---- protection ----------------------------------------------------------------------------------------


def test_every_post_route_needs_the_token_the_host_and_the_origin(dashboard):
    d = dashboard()
    routes = [r.path for r in d.app.routes if "POST" in (getattr(r, "methods", None) or ())]
    assert {"/session/start", "/session/{session_id}/command", "/session/{session_id}/end", "/api/workspace/expected",
            "/jobs/run", "/jobs/benchmark", "/jobs/resume", "/jobs/stop"} == set(routes)
    form = {"scenario": "SP-01", "approach": "pure_agent", "path": "x"}
    for route in routes:
        url = route.replace("{session_id}", "x")
        body = {"data": form} if url.startswith("/jobs") else {"json": {}}
        good = d.headers
        assert d.http.post(url, **body).status_code == 403, url
        assert d.http.post(url, headers={"X-Dashboard-Token": "wrong"}, **body).status_code == 403, url
        assert d.http.post(url, headers=good | {"Origin": "http://attacker.example"}, **body).status_code == 403, url
        assert d.http.post(url, headers=good | {"Host": "attacker.example"}, **body).status_code == 400, url
    assert d.app.state.jobs.status() is None


# ---- a session from the outside ----------------------------------------------------------------------------


def test_a_session_from_start_to_end(dashboard):
    d = dashboard([click("Inventory", "go"), reply("ok", "go")])
    assert d.http.get("/api/workspace").json()["session"] is None
    first = d.start(limit_usd=0.5)
    assert re.fullmatch(r"\d{8}-\d{6}-[0-9a-f]{6}", first)
    assert d.until("session_started")["limit_usd"] == 0.5
    d.until("state_applied")
    seen = d.http.get("/api/workspace").json()
    assert seen["session"]["id"] == first and seen["blocked"] is None and "worker" not in seen["session"]

    assert d.command("m1", "message", text="go").json() == {"received": "now"}
    assert d.command("m1", "message", text="go").json() == {"received": "already"}
    late = []
    while not any(e["type"] == "turn_ended" for e in d.events):
        for event in d.poll()["events"]:
            late.append(time.time() - event["at"])
    assert max(late) < (2.0 if os.environ.get("CI") else 0.5) and len([e for e in d.events if e["type"] == "turn_started"]) == 1
    assert [e["n"] for e in d.events] == list(range(1, len(d.events) + 1))
    assert len((d.folder / "commands.jsonl").read_text().splitlines()) == 1

    started = time.monotonic()
    assert d.poll(wait=0.5)["events"] == [] and 0.4 < time.monotonic() - started < 2
    d.end()
    assert d.poll()["ended"] is True and d.events[-1]["reason"] == "user"
    assert d.command("m2", "message", text="go").status_code == 409
    after = d.http.get("/api/workspace").json()
    assert after["session"] is None and after["lost"] is None

    second = d.start()                                                      # another folder, another transcript
    assert second != first and d.http.get(f"/api/session/{first}/events").status_code == 404
    for old in (d.command("x", "stop", session=first, turn=1), d.post(f"/session/{first}/end")):
        assert old.status_code == 409
    d.until("state_applied")
    assert d.app.state.jobs.status()["running"]


def test_two_starts_in_the_same_second_get_two_folders(dashboard, monkeypatch):
    monkeypatch.setattr(jobs_module, "_stamp", lambda: "20261221-120000")
    d = dashboard(hooks={"crash": True})
    first = d.start()
    while not d.poll()["ended"]:
        pass
    second = d.start()
    assert first != second and first[:15] == second[:15]
    assert d.events == [] and not (d.folder / "commands.jsonl").exists()


def test_commands_at_the_same_time_are_whole_lines(dashboard):
    d = dashboard([reply("ok", delay_s=5)])
    d.start()
    d.until("state_applied")
    with ThreadPoolExecutor(4) as pool:
        answers = list(pool.map(lambda i: d.command(f"c{i}", "speed", pace="fast").json(), range(20)))
    assert all(a == {"received": "now"} for a in answers)
    lines = [json.loads(line) for line in (d.folder / "commands.jsonl").read_text().splitlines()]
    assert sorted(line["id"] for line in lines) == sorted(f"c{i}" for i in range(20))


def test_a_dead_worker_is_noticed_at_once(dashboard):
    d = dashboard()
    d.start()
    d.until("state_applied")
    worker = d.app.state.jobs.job.process
    with ThreadPoolExecutor(1) as pool:
        waiting = pool.submit(d.poll)
        time.sleep(0.5)
        killed = time.monotonic()
        worker.kill()
        assert waiting.result()["ended"] is True and time.monotonic() - killed < 1
    state = d.http.get("/api/workspace").json()
    assert state["session"] is None and state["lost"]


# ---- what is refused ---------------------------------------------------------------------------------------------


def test_one_job_at_a_time_in_both_directions(dashboard):
    d = dashboard()
    d.start()
    form = {"token": d.app.state.token, "scenario": "SP-01", "approach": "agent_with_verification", "fake": "1"}
    refused = d.http.post("/jobs/run", data=form, follow_redirects=False)
    assert refused.status_code == 409 and "a live session is already running" in refused.text
    d.until("state_applied")
    d.end()
    assert d.http.post("/jobs/run", data=form, follow_redirects=False).status_code == 303
    refused = d.post("/session/start", {"setup": SETUP})
    assert refused.status_code == 409 and "a single run is already running" in refused.json()["error"]
    state = d.http.get("/api/workspace").json()
    assert state["blocked"] == "busy" and state["job"]["name"] == "Single run"
    assert d.http.post("/jobs/stop", data={"token": d.app.state.token}, follow_redirects=False).status_code == 303
    assert not d.app.state.jobs.status()["running"]


def test_the_old_stop_route_ends_only_the_session_it_names(dashboard):
    d = dashboard()
    d.start()
    d.until("state_applied")

    def stop(**data):
        return d.http.post("/jobs/stop", data={"token": d.app.state.token, **data}, follow_redirects=False)

    assert stop().status_code == 409 and stop(path="sessions/20260101-000000-abcdef").status_code == 409
    assert d.app.state.jobs.status()["running"]
    assert stop(path=f"sessions/{d.id}").status_code == 303 and not d.app.state.jobs.status()["running"]


@pytest.mark.parametrize("settings, reason", [
    (Settings(openrouter_api_key=None), "no_key"), (None, "bad_settings"),
    (Settings(openrouter_api_key="k", llm_price_input_per_mtok=0.0, llm_price_output_per_mtok=0.5), "no_prices"),
    (Settings(openrouter_api_key="k", llm_price_input_per_mtok=0.1, llm_price_output_per_mtok=0.5), "live_off")])
def test_a_live_session_that_may_not_start(dashboard, monkeypatch, settings, reason):
    monkeypatch.setattr(workspace_module, "_settings", lambda: settings)
    monkeypatch.setattr(limits, "LIVE_ENABLED", False)
    for d in (dashboard(live=True), dashboard(live=True)):                   # the second one is a restarted dashboard
        assert d.http.get("/api/workspace").json()["blocked"] == reason
        refused = d.post("/session/start", {"setup": SETUP})
        assert refused.status_code == 409 and refused.json()["error"] and d.app.state.jobs.status() is None
        assert not (d.reports / "sessions").exists()


def test_a_live_session_on_an_opencode_plan(dashboard, monkeypatch):
    monkeypatch.setattr(workspace_module, "_settings", lambda: Settings(openrouter_api_key="k"))
    monkeypatch.setattr(limits, "LIVE_ENABLED", True)
    api = dashboard(live=True).http
    info = api.get("/api/workspace").json()
    assert (info["model"], info["plan"], info["blocked"]) == ("z-ai/glm-5.3-flash", False, None)
    monkeypatch.setenv("OPENCODE_API_KEY", GO_KEY)                            # looked at anew for every session
    info = api.get("/api/workspace").json()
    assert (info["model"], info["plan"], info["blocked"]) == ("glm-5.3-flash (OpenCode Go)", True, None)
    monkeypatch.setenv("OPENCODE_MODEL", "another-model")
    assert api.get("/api/workspace").json()["blocked"] == "no_prices"
    monkeypatch.setenv("WORKSPACE_PROVIDER", "somebody")
    assert api.get("/api/workspace").json()["blocked"] == "bad_settings"
    monkeypatch.setenv("WORKSPACE_PROVIDER", "opencode")
    monkeypatch.setenv("OPENCODE_API_KEY", "")
    assert api.get("/api/workspace").json()["blocked"] == "no_go_key"


def test_bad_requests_change_nothing(dashboard):
    d = dashboard()
    for data in ({}, {"setup": {"test": {}}}, {"setup": SETUP, "limit_usd": 50}, {"setup": SETUP, "pace": "warp"}):
        assert d.post("/session/start", data).status_code == 400
    assert d.app.state.jobs.status() is None
    d.start()
    assert d.command("big", "message", text="x" * 9000).status_code == 400
    assert d.command("long", "message", text="x" * 1001).status_code == 400
    assert d.command("end", "end").status_code == 400
    assert d.http.post(f"/session/{d.id}/command", content=b"[1]", headers=d.headers).status_code == 400
    assert not (d.folder / "commands.jsonl").exists()


@pytest.mark.parametrize("key", [MARKER, GO_KEY], ids=["openrouter", "opencode"])
def test_a_message_with_a_key_is_neither_sent_nor_stored(dashboard, monkeypatch, key):
    monkeypatch.setenv("OPENCODE_API_KEY", GO_KEY)
    d = dashboard()
    d.start()
    d.until("state_applied")
    refused = d.command("m", "message", text=f"my key is {key}")
    assert refused.status_code == 400 and "It was not sent or stored" in refused.text and key not in refused.text
    d.end()
    assert all(key.encode() not in p.read_bytes() for p in d.reports.rglob("*") if p.is_file())
    assert key not in d.http.get("/api/workspace").text + d.http.get("/").text


# ---- numbers and pages ----------------------------------------------------------------------------------------------


def test_the_server_says_what_the_rules_expect(dashboard):
    d = dashboard()
    answer = d.post("/api/workspace/expected", {"setup": SETUP | {"parts": {"BELT-010": {"stock": 1}}}, "revision": 7, "case_id": "C2"}).json()
    assert answer == {"revision": 7, "expected": {"accepted": False, "stock": 1, "warning": True}, "title": "Custom (from Double deduction)"}
    assert d.post("/api/workspace/expected", {"setup": {"test": {}}}).status_code == 400
    cases = d.http.get("/api/workspace").json()["cases"]
    assert len(cases) == 10 and cases[1]["expected"] == {"accepted": True, "stock": 8, "warning": False}


def test_the_workspace_is_the_start_page_and_the_bench_has_its_own(dashboard):
    d = dashboard()
    assert 'id="composer"' in d.http.get("/").text and "workspace-live.js" in d.http.get("/").text
    bench = d.http.get("/bench").text
    assert "Benchmark and past runs" in bench and 'href="/">Workspace' in bench
    assert "workspace-live.js" not in d.http.get("/mockup").text


def test_the_shutdown_leaves_no_process(dashboard):
    d = dashboard()
    d.start()
    d.until("state_applied")
    children = psutil.Process(d.app.state.jobs.job.process.pid).children(recursive=True)
    assert children
    d.app.state.jobs.shutdown()
    assert not [c for c in children if c.is_running()] and not d.app.state.jobs.status()["running"]
