"""The stage says what it shows: only a run of the real model is called live."""

import json
import time

import pytest

from src.agent.presenter import EVENTS_FILE, LIVE_DIR
from src.config import ROOT
from src.dashboard.store import Store
from src.harness.spec import RunSpec
from tests.dashboard.test_workspace_live import open_page, site  # noqa: F401 - fixtures

RECORDED = str(ROOT / "data" / "demo" / "DEMO-01.json")
SCRIPTED = str(ROOT / "tests" / "fixtures" / "fake_llm" / "SP-01.json")
KINDS = {
    "live": ({"fake_llm": None}, "Live", "Live run, ended", ""),
    "recorded": ({"fake_llm": RECORDED}, "Replay", "Replay, ended", "Replay of a recorded run. Not a live model."),
    "scripted": ({"fake_llm": SCRIPTED}, "Scripted", "Scripted, ended", "Scripted test answers. Not a model."),
    "script": ({"approach": "playwright_baseline"}, "Script", "Script, ended", "A Playwright script, slowed down."),
    "unknown": (None, "Run", "Run, ended", ""),
}


def make_run(reports, name, spec, finished=False):
    folder = reports / "adhoc" / name
    (folder / LIVE_DIR).mkdir(parents=True, exist_ok=True)
    if spec is not None:
        base = {"run_id": name, "scenario_id": "SP-01", "approach": "agent_with_verification", "defect_state": "defect", "run_dir": str(folder)}
        RunSpec(**(base | spec)).save()
    start = {"type": "start", "at": time.time(), "scenario": "SP-01", "instruction": "Issue.", "precondition": "Stock 10.",
             "approach": "agent_with_verification", "defect_state": "defect", "model": "z-ai/glm-5.3-flash", "replay": name != "live"}
    (folder / LIVE_DIR / EVENTS_FILE).write_text(json.dumps(start) + "\n", encoding="utf-8")
    note = "demo: the run was slowed down and shown live; its times are not comparable with the benchmark"
    record = {"run_id": name, "scenario_id": "SP-01", "approach": "agent_with_verification", "notes": [note],
              "status": "FAIL" if finished else "running", "verdict": "FAIL" if finished else None,
              "progress": {"phase": "done" if finished else "act"}}
    (folder / "run.json").write_text(json.dumps(record), encoding="utf-8")
    return f"adhoc/{name}"


@pytest.mark.parametrize("kind", KINDS)
def test_the_kind_comes_from_the_spec_of_the_run(tmp_path, kind):
    store = Store(tmp_path)
    path = make_run(tmp_path, kind, KINDS[kind][0])
    assert store.live(path)["kind"] == kind and store.run(path)["kind"] == kind


@pytest.mark.parametrize("text", ["", "{", "[]", "{}", '{"approach": 3}'])
def test_a_broken_spec_is_an_unknown_run(tmp_path, text):
    path = make_run(tmp_path, "x", None)
    (tmp_path / path / "spec.json").write_text(text, encoding="utf-8")
    run = Store(tmp_path).run(path)
    assert run["kind"] == "unknown" and "live" not in run["notes"][0]


def test_the_path_of_another_computer_is_understood(tmp_path):
    path = make_run(tmp_path, "x", {"fake_llm": r"C:\Users\a\repo\data\demo\DEMO-01.json"})
    assert Store(tmp_path).run(path)["kind"] == "recorded"


def test_the_note_of_a_demo_run_tells_what_was_shown(tmp_path):
    notes = {kind: Store(tmp_path).run(make_run(tmp_path, kind, KINDS[kind][0]))["notes"][0] for kind in KINDS}
    rest = "; its times are not comparable with the benchmark"
    assert notes == {
        "live": "demo: the run was slowed down and shown live" + rest,
        "recorded": "demo: the run was slowed down and shown on the stage (replay of a recorded run)" + rest,
        "scripted": "demo: the run was slowed down and shown on the stage (scripted answers)" + rest,
        "script": "demo: the run was slowed down and shown on the stage (a script)" + rest,
        "unknown": "demo: the run was slowed down and shown on the stage" + rest}


def test_nothing_says_live_before_the_kind_is_known(site, tmp_path):  # noqa: F811
    from fastapi.testclient import TestClient

    s = site()
    path = make_run(tmp_path / "reports", "recorded", KINDS["recorded"][0])
    client = TestClient(s.app, base_url="http://127.0.0.1")
    stage = client.get(f"/live/{path}").text
    for address in ("/static/live.css", "/static/live.js"):
        stage = stage.replace(address, "")
    assert "live" not in stage.lower().replace('aria-live="polite"', "")
    assert "Open the stage" in client.get(f"/runs/{path}").text and "live stage" not in client.get(f"/runs/{path}").text
    assert "watch it live" not in client.get("/bench").text


def test_every_kind_shows_its_flag_and_band(site, tmp_path, browser):  # noqa: F811
    s = site()
    page = browser.new_page()
    for kind, (spec, flag, ended, band) in KINDS.items():
        path = make_run(tmp_path / "reports", kind, spec)
        page.goto(f"{s.url}live/{path}")
        page.wait_for_function("(text) => document.querySelector('#flag').textContent === text", arg=flag)
        assert page.inner_text("#kind") == band if band else page.locator("#kind").is_hidden()
        assert ("live" in page.inner_text("body").lower()) == (kind == "live" or "Not a live model" in band)
        make_run(tmp_path / "reports", kind, spec, finished=True)
        page.wait_for_function("(text) => document.querySelector('#flag').textContent === text", arg=ended)
    page.close()


def test_the_replay_button_plays_the_recorded_run_to_its_end(site, open_page, monkeypatch):  # noqa: F811
    monkeypatch.setenv("OPENROUTER_API_KEY", "")
    s = site(live=True)
    page = open_page(s.url)
    page.locator("#cover").get_by_role("button", name="Play the recorded run (replay)").click()
    page.wait_for_url("**/live/adhoc/DEMO-01-*")
    page.wait_for_function("document.querySelector('#flag').textContent === 'Replay, ended'", timeout=110_000)
    assert page.inner_text("#kind") == "Replay of a recorded run. Not a live model."
    log = page.inner_text("#messages")
    assert "Says PASS" in log and "Verdict by the oracle" in log and "FAIL" in log
    page.goto(page.url.replace("/live/", "/runs/"))
    text = page.inner_text("body")
    assert "replay of a recorded run" in text and "shown live" not in text and "live stage" not in text
