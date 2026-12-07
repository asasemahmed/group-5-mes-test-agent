"""A demo run (`--demo`) must give exactly the result of a normal run (headless here; the demo
shows the window). Run through the supervisor, offline."""

import json
from pathlib import Path

import pytest

from src.agent.presenter import EVENTS_FILE, FRAME_FILE, LIVE_DIR
from src.config import ROOT
from src.dashboard.jobs import DEMO_REPLAY_DIR, FAKE_DIR, JobManager
from src.harness.records import read_jsonl
from src.harness.spec import RunSpec
from src.harness.supervisor import supervise

REPLAY = str(ROOT / "data" / "demo" / "SP-03.json")


def run(tmp_path, name, approach, demo, fake_llm=None):
    return supervise(RunSpec(run_id=name, scenario_id="SP-03", approach=approach, defect_state="defect",
                             run_dir=str(tmp_path / name), fake_llm=fake_llm, demo=demo,
                             test_hooks={"demo_pace": 0} if demo else {}))


def actions(tmp_path, name):
    return [(t["action"], t.get("saw_part")) for t in read_jsonl(tmp_path / name / "trace.jsonl")]


def test_a_demo_of_the_agent_gives_the_same_run(tmp_path):
    normal = run(tmp_path, "normal", "agent_with_verification", False, REPLAY)
    demo = run(tmp_path, "demo", "agent_with_verification", True, REPLAY)
    assert (demo.status, demo.claim, demo.model_verdict) == (normal.status, normal.claim, normal.model_verdict)
    assert (demo.status, demo.claim["claim"], demo.model_verdict["verdict"]) == ("FAIL", "wrong_balance", "PASS")
    assert actions(tmp_path, "demo") == actions(tmp_path, "normal")
    same = ("carried_out", "saw_part", "looked_after_submit")
    assert {k: demo.evidence[k] for k in same} == {k: normal.evidence[k] for k in same}
    assert [s["fields"] for s in demo.evidence["submissions"]] == [s["fields"] for s in normal.evidence["submissions"]]
    assert any(note.startswith("demo:") for note in demo.notes) and not any(n.startswith("demo:") for n in normal.notes)

    live = tmp_path / "demo" / LIVE_DIR
    kinds = [e["type"] for e in read_jsonl(live / EVENTS_FILE)]
    assert kinds[0] == "start" and kinds[-2:] == ["judging", "finished"]
    assert kinds.count("action") == 6 and kinds.count("done") == 1 and kinds.count("thinking") == 7
    start = read_jsonl(live / EVENTS_FILE)[0]
    assert (start["scenario"], start["replay"], start["instruction"].startswith("Issue 2 conveyor belts")) == ("SP-03", True, True)
    assert (live / FRAME_FILE).read_bytes()[:2] == b"\xff\xd8"   # the last live picture, a JPEG
    assert not (tmp_path / "normal" / LIVE_DIR).exists()


def test_a_demo_of_the_baseline_gives_the_same_verdict(tmp_path):
    normal = run(tmp_path, "normal", "playwright_baseline", False)
    demo = run(tmp_path, "demo", "playwright_baseline", True)
    assert (demo.status, demo.claim) == (normal.status, normal.claim) == ("FAIL", {"claim": "wrong_balance", "observed_stock": 6})


def test_the_replay_holds_the_recorded_model_answers():
    replay = json.loads((DEMO_REPLAY_DIR / "SP-03.json").read_text())
    assert [r["action"] for r in replay["replies"]] == ["click", "select", "select", "type", "click", "click", "done"]
    assert replay["replies"][-1]["verdict"] == "PASS" and "10 to 6" in replay["replies"][-1]["summary"]


@pytest.mark.parametrize("fake, expected", [(True, "replay"), (False, None)])
def test_the_dashboard_starts_a_demo_with_the_replay_when_offline(tmp_path, monkeypatch, fake, expected):
    jobs = JobManager(tmp_path / "reports")
    started = []
    monkeypatch.setattr(jobs, "_spawn", lambda kind, folder, command: started.append(command))
    jobs.start_run("SP-03", "agent_with_verification", defect=True, fake=fake, demo=True)
    command = started[0]
    assert "--demo" in command and "--headed" not in command   # watched on the stage page, no extra window
    script = command[command.index("--fake-llm") + 1] if "--fake-llm" in command else None
    assert (script == str(DEMO_REPLAY_DIR / "SP-03.json")) if expected == "replay" else script is None
    jobs.start_run("SP-01", "agent_with_verification", defect=True, fake=True, demo=True)  # no replay: the test script
    assert Path(started[1][started[1].index("--fake-llm") + 1]) == FAKE_DIR / "SP-01.json"


# ---- the longer demo scenario (DEMO-01) ------------------------------------------------------

def test_the_demo_scenario_is_its_own_set_and_judged_like_sp03():
    from src.scenarios import DemoScenario, load_dev, load_scored, load_set, set_of

    demo = load_set("demo")["DEMO-01"]
    assert isinstance(demo, DemoScenario) and demo.defect_id == "DEF-03"
    assert demo.action == load_scored()["SP-03"].action and demo.expected == load_scored()["SP-03"].expected
    assert "DEMO-01" not in load_scored() and "DEMO-01" not in load_dev()
    assert (set_of("DEMO-01"), set_of("DEV-02"), set_of("SP-03")) == ("demo", "dev", "scored")


@pytest.mark.parametrize("script, steps, model_says", [
    (str(ROOT / "tests" / "fixtures" / "demo" / "DEMO-01.json"), 13, "FAIL"),   # a careful agent
    (str(ROOT / "data" / "demo" / "DEMO-01.json"), 12, "PASS"),                 # the recorded live run
])
def test_the_long_workflow_is_carried_out_and_judged_by_the_oracle(tmp_path, script, steps, model_says):
    from src.agent.runner import DEMO_LIMITS

    record = supervise(RunSpec(run_id="long", scenario_id="DEMO-01", approach="agent_with_verification",
                               defect_state="defect", scenario_set="demo", run_dir=str(tmp_path / "long"),
                               fake_llm=script, demo=True, test_hooks={"demo_pace": 0}, **DEMO_LIMITS))
    assert (record.status, record.claim["claim"], record.judge) == ("FAIL", "wrong_balance", "oracle")
    assert record.steps == steps and record.model_verdict["verdict"] == model_says
    assert record.evidence["carried_out"] and record.evidence["looked_after_submit"]


def test_the_command_gives_a_demo_scenario_more_room_and_refuses_the_baseline(tmp_path, capsys):
    from src.agent.runner import DEMO_LIMITS, main

    assert main(["--scenario", "DEMO-01", "--approach", "playwright_baseline", "--run-dir", str(tmp_path / "b")]) == 2
    assert "no Playwright script" in capsys.readouterr().err
    assert main(["--scenario", "DEMO-01", "--defect", "on", "--fake-llm", str(DEMO_REPLAY_DIR / "DEMO-01.json"),
                 "--run-dir", str(tmp_path / "a")]) == 0
    spec = json.loads((tmp_path / "a" / "spec.json").read_text(encoding="utf-8"))
    assert spec["scenario_set"] == "demo" and {k: spec[k] for k in DEMO_LIMITS} == DEMO_LIMITS
    assert "verdict: FAIL" in capsys.readouterr().out
    assert main(["--scenario", "SP-03", "--approach", "playwright_baseline", "--run-dir", str(tmp_path / "c")]) == 0
    spec = json.loads((tmp_path / "c" / "spec.json").read_text(encoding="utf-8"))
    assert spec["llm_max_tokens"] is None and spec["agent_max_steps"] is None   # scored tests keep the experiment's limits


def test_the_dashboard_offers_the_demo_scenario_with_its_replay(tmp_path, monkeypatch):
    jobs = JobManager(tmp_path / "reports")
    started = []
    monkeypatch.setattr(jobs, "_spawn", lambda kind, folder, command: started.append(command))
    jobs.start_run("DEMO-01", "agent_with_verification", defect=True, fake=True, scenario_set="demo")
    command = started[0]
    assert command[command.index("--set") + 1] == "demo"
    assert Path(command[command.index("--fake-llm") + 1]) == DEMO_REPLAY_DIR / "DEMO-01.json"
    with pytest.raises(Exception, match="no Playwright script"):
        jobs.start_run("DEMO-01", "playwright_baseline", defect=True, fake=True, scenario_set="demo")
