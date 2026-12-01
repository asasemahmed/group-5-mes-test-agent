"""Whole runs of the two agent approaches with a scripted model, through the supervisor.

Verdicts and claims are checked here. Whether a run counts as "detected" or "correct
pass" is the scorer's job and is tested with it in step 6.1 (design 16, test order).
"""

import json
from pathlib import Path

import pytest

from src.agent.actuator import Actuator
from src.agent.loop import run_agent
from src.agent.observer import Observer
from src.agent.planner import Planner
from src.config import ROOT
from src.harness.evidence import EvidenceRecorder
from src.harness.mes_instance import MesInstance
from src.harness.records import read_jsonl
from src.harness.spec import RunSpec
from src.harness.supervisor import supervise
from src.llm.client import FakeChatClient
from src.llm.scripted import load_script
from src.scenarios import Action, ScoredScenario, load_scored

FIXTURES = ROOT / "tests" / "fixtures" / "fake_llm"
SCENARIOS = load_scored()


def script_file(tmp_path, steps: list, name="script.json") -> str:
    path = tmp_path / name
    path.write_text(json.dumps(steps))
    return str(path)


def with_done(fixture: str, done: dict) -> list:
    steps = json.loads((FIXTURES / fixture).read_text())
    return steps[:-1] + [done]


def run(tmp_path, scenario_id, approach, state, fake_llm, name=None, **changes):
    name = name or f"{scenario_id}-{approach}-{state}"
    return supervise(RunSpec(run_id=name, scenario_id=scenario_id, approach=approach, defect_state=state,
                             run_dir=str(tmp_path / name), fake_llm=fake_llm, **changes))


# ---- the oracle judges agent_with_verification; the model judges pure_agent -------------

ORACLE_TRUTH = {("SP-01", "clean"): ("PASS", None), ("SP-01", "defect"): ("FAIL", {"claim": "negative_stock"}),
                ("SP-02", "clean"): ("PASS", None), ("SP-02", "defect"): ("FAIL", {"claim": "low_stock_warning_missing"}),
                ("SP-03", "clean"): ("PASS", None), ("SP-03", "defect"): ("FAIL", {"claim": "wrong_balance", "observed_stock": 6})}


@pytest.mark.parametrize("scenario_id, state", list(ORACLE_TRUTH))
def test_agent_with_verification_gets_the_oracles_verdict(tmp_path, scenario_id, state):
    record = run(tmp_path, scenario_id, "agent_with_verification", state, str(FIXTURES / f"{scenario_id}.json"))
    verdict, claim = ORACLE_TRUTH[(scenario_id, state)]
    assert (record.status, record.claim, record.judge) == (verdict, claim, "oracle"), record.notes
    assert record.model_verdict["verdict"] == "PASS"  # the scripted model always says PASS
    assert record.facts_status == "collected" and record.oracle_verdict["verdict"] == verdict
    assert record.steps == len(json.loads((FIXTURES / f"{scenario_id}.json").read_text()))
    trace = read_jsonl(tmp_path / f"{scenario_id}-agent_with_verification-{state}" / "trace.jsonl")
    assert len(trace) == record.steps and all(Path(e["screenshot"]).exists() for e in trace)
    assert record.usage["calls"] == record.steps


@pytest.mark.parametrize("scenario_id, state", [("SP-03", "clean"), ("SP-03", "defect"), ("SP-02", "defect")])
def test_pure_agent_gets_the_models_verdict(tmp_path, scenario_id, state):
    record = run(tmp_path, scenario_id, "pure_agent", state, str(FIXTURES / f"{scenario_id}.json"))
    assert (record.status, record.judge) == ("PASS", "model")
    assert record.oracle_verdict is not None  # auxiliary only


# ---- not carried out: no credit in either approach ---------------------------------------


@pytest.mark.parametrize("approach", ["pure_agent", "agent_with_verification"])
@pytest.mark.parametrize("state", ["clean", "defect"])
@pytest.mark.parametrize("done", [{"action": "done", "verdict": "PASS"},
                                  {"action": "done", "verdict": "FAIL", "claim": "wrong_balance", "observed_stock": 6}])
def test_done_on_the_home_page_is_not_carried_out(tmp_path, approach, state, done):
    record = run(tmp_path, "SP-03", approach, state, script_file(tmp_path, [done]))
    assert (record.status, record.error_kind) == ("AGENT_ERROR", "not_carried_out")


@pytest.mark.parametrize("approach", ["pure_agent", "agent_with_verification"])
def test_sp02_without_seeing_the_part_is_not_carried_out(tmp_path, approach):
    steps = [{"action": "click", "element_name": "Work orders"}, {"action": "done", "verdict": "PASS"}]
    record = run(tmp_path, "SP-02", approach, "defect", script_file(tmp_path, steps))
    assert (record.status, record.error_kind) == ("AGENT_ERROR", "not_carried_out")


@pytest.mark.parametrize("state, oracle_verdict", [("clean", "PASS"), ("defect", "FAIL")])
def test_submitting_without_looking_at_the_balance(tmp_path, state, oracle_verdict):
    steps = json.loads((FIXTURES / "SP-03.json").read_text())
    no_look = steps[:5] + [{"action": "done", "verdict": "PASS"}]  # submit, then done on the result page
    pure = run(tmp_path, "SP-03", "pure_agent", state, script_file(tmp_path, no_look, "pure.json"), name="pure")
    assert (pure.status, pure.error_kind) == ("AGENT_ERROR", "not_carried_out")

    verified = run(tmp_path, "SP-03", "agent_with_verification", state, script_file(tmp_path, no_look, "ver.json"), name="ver")
    assert verified.status == oracle_verdict
    assert verified.evidence["looked_after_submit"] is False


@pytest.mark.parametrize("state, done, verdict, claim", [
    ("clean", {"action": "done", "verdict": "PASS"}, "PASS", None),
    ("defect", {"action": "done", "verdict": "FAIL", "claim": "wrong_balance", "observed_stock": 6}, "FAIL",
     {"claim": "wrong_balance", "observed_stock": 6}),
])
def test_pure_agent_by_the_direct_route_knows_the_starting_balance(tmp_path, state, done, verdict, claim):
    record = run(tmp_path, "SP-03", "pure_agent", state, script_file(tmp_path, with_done("SP-03.json", done)))
    assert (record.status, record.claim) == (verdict, claim)
    trace = read_jsonl(tmp_path / f"SP-03-pure_agent-{state}" / "trace.jsonl")
    assert trace and record.evidence["looked_after_submit"] is True


def test_the_oracles_facts_stay_with_its_verdict(tmp_path):
    record = run(tmp_path, "SP-03", "agent_with_verification", "defect", str(FIXTURES / "SP-03.json"),
                 test_hooks={"facts_error": True})  # the later, auxiliary fact collection would fail
    assert record.status == "FAIL" and record.claim == {"claim": "wrong_balance", "observed_stock": 6}
    assert record.facts_status == "collected" and record.facts["part_id"] == "BELT-010"


def test_agent_step_retries_follow_the_approach(tmp_path):
    bad_then_good = [{"action": "click", "element": 999}] + json.loads((FIXTURES / "SP-02.json").read_text())
    pure = run(tmp_path, "SP-02", "pure_agent", "clean", script_file(tmp_path, bad_then_good, "p.json"), name="pure")
    assert (pure.status, pure.error_kind) == ("AGENT_ERROR", "step_retries_exhausted")
    verified = run(tmp_path, "SP-02", "agent_with_verification", "clean", script_file(tmp_path, bad_then_good, "v.json"), name="ver")
    assert verified.status == "PASS" and verified.counters["step_retries"] == 1


# ---- the agent's requests depend only on public input -------------------------------------


def requests_for(tmp_path, browser, scenario, name):
    with MesInstance(tmp_path / name, run_id="leak-test") as mes:
        context = browser.new_context(viewport={"width": 1280, "height": 800})
        page = context.new_page()
        page.goto(f"{mes.base_url}/")
        fake = FakeChatClient(load_script(FIXTURES / "SP-03.json")[:1] + [{"action": "click", "element": 999}] +
                              load_script(FIXTURES / "SP-03.json")[1:])
        run_agent(scenario.public_text(), scenario.action.part_id, page, Planner(fake), Observer(tmp_path / name),
                  Actuator(page), EvidenceRecorder().attach(page), max_retries=3)
        context.close()
        return fake.requests


def test_requests_are_identical_with_real_and_sentinel_private_data(tmp_path):
    from playwright.sync_api import sync_playwright

    real = SCENARIOS["SP-03"]
    sentinel = ScoredScenario(id=real.id, name="SENTINEL-NAME", precondition=real.precondition, instruction=real.instruction,
                              defect_id="DEF-SENTINEL", action=Action("issue", "SEN-TINEL-77", 77, "WO-SENTINEL"),
                              expected={"issue_accepted": False, "stock_after": 7777})
    with sync_playwright() as p:
        browser = p.chromium.launch()
        first, second = requests_for(tmp_path, browser, real, "a"), requests_for(tmp_path, browser, sentinel, "b")
        browser.close()

    assert len(first) == len(second) == 8  # 7 steps plus one retry
    assert [(r.system, r.user_text, r.has_image) for r in first] == [(r.system, r.user_text, r.has_image) for r in second]
    everything = "\n".join(r.system + r.user_text for r in first)
    for private in ["SENTINEL", "7777", "DEF-03", "data-testid", "data-agent-ref", "part-row-", "issue-submit", "work_order_id"]:
        assert private not in everything
    assert "element 999 does not exist" in first[2].user_text  # the retry path is covered
