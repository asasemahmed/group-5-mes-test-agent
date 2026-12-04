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
