"""The agent loop with a scripted model on a real mini MES and browser."""

from pathlib import Path

import pytest

from src.agent.actuator import ActionError, Actuator
from src.agent.loop import run_agent
from src.agent.observer import Observer
from src.agent.planner import Planner
from src.harness.evidence import EvidenceRecorder, check
from src.llm.client import FakeChatClient, LLMError
from src.llm.scripted import resolve
from src.scenarios import load_scored

SP02, SP03 = load_scored()["SP-02"], load_scored()["SP-03"]


def click(name):
    return resolve({"thought": f"open {name}", "action": "click", "element_name": name})


def select(name, option):
    return resolve({"action": "select", "element_name": name, "value": option})


def type_(name, value):
    return resolve({"action": "type", "element_name": name, "value": value})


DONE_PASS = {"action": "done", "verdict": "PASS", "summary": "stock is 8"}

SP03_SCRIPT = [click("Issue spare part"), select("Work order", "WO-2026-0903 Repair Line 3 Belt Replacement"),
               select("Spare part", "BELT-010 Conveyor Timing Belt Neoprene"), type_("Quantity", "2"),
               click("Issue part"), click("Go to inventory"), DONE_PASS]


@pytest.fixture
def agent(page, mes, tmp_path):
    """Run the loop on a fresh MES page; returns (result, fake client, recorder, trace)."""

    def run(replies, scenario=SP03, actuator=None, mode="image", max_text_chars=4000, **limits):
        page.goto(f"{mes.base_url}/")
        recorder = EvidenceRecorder().attach(page)
        fake = FakeChatClient(replies)
        trace = []
        result = run_agent(scenario.public_text(), scenario.action.part_id, page, Planner(fake),
                           Observer(tmp_path / "run", mode=mode, max_text_chars=max_text_chars), actuator or Actuator(page),
                           recorder, mode=mode, on_attempt=trace.append, **limits)
        return result, fake, recorder, trace

    return run


def test_scripted_happy_path_ends_done_and_was_carried_out(agent):
    result, fake, recorder, trace = agent(SP03_SCRIPT)
    assert (result.status, result.verdict, result.steps) == ("done", "PASS", 7)
    assert result.counters == {"attempts": 7, "step_retries": 0, "submission_guard": 0}
    assert check(SP03, "pure_agent", recorder).carried_out
    assert "Issue spare part" in fake.requests[1].user_text  # history names the element
    assert [e["outcome"] for e in trace] == ["ok"] * 6 + ["done"]


def test_a_step_succeeds_on_its_fourth_attempt_and_every_screenshot_is_kept(agent, tmp_path):
    bad = resolve({"action": "click", "element": 999})
    result, fake, _, trace = agent([bad, bad, bad, click("Issue spare part"), DONE_PASS], max_retries=3)
    assert result.status == "done" and result.counters["step_retries"] == 3
    first_step = [e for e in trace if e["step"] == 1]
    assert [e["attempt"] for e in first_step] == [1, 2, 3, 4]
    paths = [e["screenshot"] for e in first_step]
    assert len(set(paths)) == 4 and all(Path(p).exists() for p in paths)
    assert "element 999 does not exist" in fake.requests[1].user_text


def test_four_failed_attempts_end_the_run(agent):
    bad = resolve({"action": "click", "element": 999})
    result, _, _, _ = agent([bad] * 4, max_retries=3)
    assert (result.status, result.error_kind) == ("error", "step_retries_exhausted")
    assert result.counters["attempts"] == 4


def test_without_retries_one_failure_ends_the_run(agent):
    result, fake, _, _ = agent(["not json at all", "still not json"], max_retries=0)
    assert result.status == "error" and result.counters["attempts"] == 1
    assert fake.counters.json_reasks == 1  # counted inside the client, not as a step retry


def test_an_invalid_answer_is_a_failed_attempt(agent):
    result, _, _, trace = agent([{"action": "done", "verdict": "FAIL"}, click("Inventory"), DONE_PASS], scenario=SP02)
    assert result.status == "done" and result.counters["step_retries"] == 1
    assert "unknown claim" in trace[0]["error"]


def test_step_limit_and_deadline(agent):
    scroll = {"action": "scroll", "value": "down"}
    result, _, _, _ = agent([scroll] * 5, max_steps=3)
    assert (result.status, result.error_kind, result.steps) == ("error", "step_limit", 3)
    result, fake, _, _ = agent([scroll], deadline=0.0)
    assert result.error_kind == "timeout" and fake.requests == []


def test_an_unreachable_model_ends_the_run(agent):
    def down(request):
        raise LLMError("the model could not be reached after 4 tries (HTTP 503)")

    result, _, _, _ = agent([down])
    assert (result.status, result.error_kind) == ("error", "model_unreachable")


def test_a_submitted_form_is_never_retried(agent, page):
    class SubmitThenFail(Actuator):
        def execute(self, step):
            result = super().execute(step)
            if "Issue result" in page.title():
                raise ActionError("the page did not respond")
            return result

    script = SP03_SCRIPT[:5] + [click("Go to inventory"), DONE_PASS]
    result, fake, recorder, _ = agent(script, actuator=SubmitThenFail(page))
    assert result.status == "done" and result.counters == {"attempts": 7, "step_retries": 0, "submission_guard": 1}
    assert len(recorder.submissions) == 1
    assert "already submitted" in fake.requests[5].user_text


def test_only_sent_observations_count_as_seeing_the_part(agent):
    result, _, recorder, trace = agent([click("Inventory"), {"action": "done", "verdict": "PASS"}], scenario=SP02)
    assert result.status == "done"
    assert [e["saw_part"] for e in trace] == [False, True]  # home page, then the inventory
    assert len(recorder.sightings) == 1 and recorder.sightings[0].source == "agent-image"


def test_text_mode_counts_only_rows_inside_the_sent_text(agent):
    script = [click("Inventory"), {"action": "done", "verdict": "PASS"}]
    _, _, recorder, _ = agent(script, scenario=SP02, mode="text")
    assert len(recorder.sightings) == 1 and recorder.sightings[0].source == "agent-text"

    _, _, recorder, trace = agent(script, scenario=SP02, mode="text", max_text_chars=200)
    assert recorder.sightings == [] and not any(e["saw_part"] for e in trace)
