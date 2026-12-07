"""The worker: carries out one test run from start to end (design sections 5, 6.2 and 6.7).

Started by the supervisor only:  python -m src.harness.run_one <run_dir>

1. startup   wait to be registered, build the database, start the mini MES and the browser
2. act       the tester works: the baseline script or the agent loop
3. evidence  was the test actually carried out?
4. judge     the approach's judge gives the verdict; run.json is written now. For
             agent_with_verification the oracle is the judge: it collects the facts here
             and they are written together with the verdict.
5. facts     for the other approaches, final-state facts for the record and for scoring
             (cannot change the verdict)
6. teardown  stop browser and MES

Deadlines: the tester gets RUN_TIMEOUT_S. Playwright waits are capped to the time left,
and the agent loop checks it between steps. A tester that blocks completely is stopped
from outside by the supervisor, which watches the act deadline written to run.json.
"""

import json
import os
import sys
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path

from src.harness.evidence import EvidenceRecorder, check
from src.harness.mes_instance import MesInstance
from src.agent.presenter import BASELINE_SLOW_MO_MS, LiveFeed
from src.harness.proctree import identity
from src.config import load_settings
from src.harness.records import TRACE_FILE, USAGE_FILE, PhaseTimer, RunRecord, append_jsonl, summarise_ledger, utc_now
from src.harness.spec import RunSpec
from src.oracle.facts import collect
from src.oracle.verdict import evaluate
from src.scenarios import load_set

WORKER_FILE = "worker.json"
REGISTRATION_TIMEOUT_S = 15.0


@dataclass
class TesterOutcome:
    finished: bool                 # the tester ran to its end (with or without a business failure)
    verdict: str | None = None     # for a screen judge: PASS or FAIL
    claim: dict | None = None
    error_kind: str | None = None  # when not finished: script, timeout, ...
    error: str = ""
    model_verdict: dict | None = None  # agents: what the model said in its done action
    steps: int = 0
    counters: dict = field(default_factory=dict)


def wait_for_registration(run_dir: Path) -> None:
    """Start no children before the supervisor has registered this process (design 16, point 3)."""
    deadline = time.monotonic() + REGISTRATION_TIMEOUT_S
    path = run_dir / WORKER_FILE
    while time.monotonic() < deadline:
        try:
            # In a Windows virtual environment python.exe is a launcher: the supervisor knows
            # the launcher's id, and this interpreter is its child.
            if json.loads(path.read_text(encoding="utf-8")).get("pid") in (os.getpid(), os.getppid()):
                return
        except (OSError, json.JSONDecodeError):
            pass
        time.sleep(0.02)
    raise RuntimeError("the supervisor did not register this worker")


def _hook(spec: RunSpec, name: str):
    return spec.test_hooks.get(name)


def _hang_if(spec: RunSpec, phase: str) -> None:
    if _hook(spec, "hang_in") == phase:
        time.sleep(3600)


def run_baseline(spec: RunSpec, scenario, page, base_url: str, recorder, deadline: float, run_dir: Path) -> TesterOutcome:
    from playwright.sync_api import Error as PlaywrightError

    from src.baseline import BusinessAssertion, scripts

    page.set_default_timeout(max(1000, min(15_000, int((deadline - time.monotonic()) * 1000))))
    _hang_if(spec, "act")
    if _hook(spec, "skip_action"):
        return TesterOutcome(finished=True, verdict="PASS")
    try:
        scripts()[scenario.id](page, base_url, recorder, read_balance=not _hook(spec, "no_balance_read"))
    except BusinessAssertion as failure:
        return TesterOutcome(finished=True, verdict="FAIL", claim=failure.claim, error=str(failure))
    except PlaywrightError as error:
        kind = "timeout" if time.monotonic() >= deadline else "script"
        return TesterOutcome(finished=False, error_kind=kind, error=str(error).splitlines()[0][:300])
    except Exception as error:  # noqa: BLE001 - any other script failure is an execution failure
        return TesterOutcome(finished=False, error_kind="script", error=f"{type(error).__name__}: {error}"[:300])
    if time.monotonic() > deadline:
        return TesterOutcome(finished=False, error_kind="timeout", error="the tester exceeded its deadline")
    return TesterOutcome(finished=True, verdict="PASS")


def make_client(spec: RunSpec, run_dir: Path):
    """The real model, or a scripted one for offline runs (--fake-llm)."""
    ledger = run_dir / USAGE_FILE
    if spec.fake_llm:
        from src.llm.client import FakeChatClient
        from src.llm.scripted import load_script, script_cost

        return FakeChatClient(load_script(spec.fake_llm), ledger_path=ledger, cost_per_call=script_cost(spec.fake_llm))
    from src.llm.client import ChatClient

    settings = load_settings()
    limit = {"max_tokens": spec.llm_max_tokens} if spec.llm_max_tokens else {}
    return ChatClient(settings.openrouter_api_key, spec.model or settings.llm_model, ledger_path=ledger, **limit,
                      temperature=settings.llm_temperature, price_input_per_mtok=settings.llm_price_input_per_mtok,
                      price_output_per_mtok=settings.llm_price_output_per_mtok)


def agent_retries(spec: RunSpec) -> int:
    if spec.approach == "pure_agent":
        return 0
    return spec.max_agent_retries if spec.max_agent_retries is not None else load_settings().max_agent_retries


def make_presenter(spec: RunSpec, page, run_dir: Path):
    """Demo mode only: the agent's cursor on the page and its steps for the stage (src/agent/presenter.py)."""
    if not spec.demo:
        return None
    from src.agent.presenter import Presenter

    return Presenter(page, feed=LiveFeed(run_dir), pace=float(spec.test_hooks.get("demo_pace", 1.0)))


def start_feed(spec: RunSpec, scenario, page, run_dir: Path) -> LiveFeed:
    """Demo mode only: the live picture and the first entry of the stage's log."""
    feed = LiveFeed(run_dir)
    feed.start_screencast(page)
    model = None if spec.approach == "playwright_baseline" else (spec.model or load_settings().llm_model)
    feed.event("start", scenario=spec.scenario_id, approach=spec.approach, defect_state=spec.defect_state,
               precondition=scenario.precondition, instruction=scenario.instruction, model=model,
               replay=bool(spec.fake_llm) and model is not None)
    return feed


def run_agent_tester(spec: RunSpec, scenario, page, base_url: str, recorder, deadline: float, run_dir: Path) -> TesterOutcome:
    from src.agent.actuator import Actuator
    from src.agent.loop import run_agent
    from src.agent.observer import Observer
    from src.agent.planner import Planner

    settings = load_settings()
    mode = spec.observation_mode or settings.observation_mode
    page.set_default_timeout(10_000)
    _hang_if(spec, "act")
    client = make_client(spec, run_dir)
    presenter = make_presenter(spec, page, run_dir)
    try:
        result = run_agent(scenario.public_text(), scenario.action.part_id, page, Planner(client),
                           Observer(run_dir, mode=mode), Actuator(page), recorder, mode=mode,
                           max_retries=agent_retries(spec), max_steps=spec.agent_max_steps or settings.agent_max_steps,
                           deadline=deadline, on_attempt=lambda entry: append_jsonl(run_dir / TRACE_FILE, entry),
                           presenter=presenter)
    finally:
        client.close()
    counters = result.counters | client.counters.to_dict()
    if result.status != "done":
        return TesterOutcome(finished=False, error_kind=result.error_kind, error=result.error, steps=result.steps,
                             counters=counters)
    if time.monotonic() > deadline:  # the same rule as for the baseline: a late result does not count
        return TesterOutcome(finished=False, error_kind="timeout", error="the tester exceeded its deadline",
                             steps=result.steps, counters=counters)
    model = {"verdict": result.verdict, "claim": result.claim, "summary": result.summary}
    return TesterOutcome(finished=True, verdict=result.verdict, claim=result.claim, model_verdict=model,
                         steps=result.steps, counters=counters)


TESTERS = {"playwright_baseline": run_baseline, "pure_agent": run_agent_tester, "agent_with_verification": run_agent_tester}
JUDGES = {"playwright_baseline": "script", "pure_agent": "model", "agent_with_verification": "oracle"}


def run(run_dir: Path) -> RunRecord:
    spec = RunSpec.load(run_dir)
    wait_for_registration(run_dir)
    scenario = load_set(spec.scenario_set)[spec.scenario_id]
    defects = {scenario.defect_id} if spec.defect_state == "defect" else set()

    record = RunRecord(run_id=spec.run_id, experiment_id=spec.experiment_id, scenario_id=spec.scenario_id,
                       approach=spec.approach, defect_state=spec.defect_state,
                       defect_id=scenario.defect_id if defects else None, repeat=spec.repeat)
    timer = PhaseTimer()

    def progress(phase: str, **extra) -> None:
        record.progress.update({"phase": phase, f"{phase}_started_at": time.time(), **extra})
        record.timing = timer.to_dict()
        record.save(run_dir)

    if spec.demo:
        record.notes.append("demo: the run was slowed down and shown live; its times are not comparable "
                            "with the benchmark")
    progress("startup")
    mes = playwright = browser = feed = None
    try:
        with timer.phase("startup"):
            timer.milestone("worker_start")
            _hang_if(spec, "startup")
            mes = MesInstance(run_dir / "mes", run_id=spec.run_id, defects=defects).start()
            record.progress["mes"] = identity(mes.pid)
            timer.milestone("mes_ready")
            from playwright.sync_api import sync_playwright

            playwright = sync_playwright().start()
            slow = spec.demo and spec.approach == "playwright_baseline"  # too fast to watch otherwise
            browser = playwright.chromium.launch(headless=spec.headless, slow_mo=BASELINE_SLOW_MO_MS if slow else 0)
            timer.milestone("browser_ready")
            page = browser.new_context(viewport={"width": 1280, "height": 800}).new_page()
            recorder = EvidenceRecorder().attach(page)
            if spec.demo:
                feed = start_feed(spec, scenario, page, run_dir)
            page.goto(f"{mes.base_url}/")
            timer.milestone("first_page")

        progress("act", act_deadline=time.time() + spec.tester_timeout_s)
        with timer.phase("act"):
            outcome = TESTERS[spec.approach](spec, scenario, page, mes.base_url, recorder,
                                             time.monotonic() + spec.tester_timeout_s, run_dir)
        record.steps, record.counters, record.model_verdict = outcome.steps, outcome.counters, outcome.model_verdict
        progress("judge")  # the act deadline no longer applies; the hard limit covers the rest
        if feed:
            feed.event("judging", judge=JUDGES[spec.approach])
        _hang_if(spec, "judge")

        with timer.phase("evidence"):
            evidence = check(scenario, spec.approach, recorder)
            record.evidence = evidence.to_dict() | recorder.to_dict()

        def collect_facts():
            facts = collect(scenario.action.part_id, mes.db_path, mes.base_url, browser,
                            [s.fields for s in recorder.submissions])
            record.facts, record.facts_status = facts.to_dict(), "collected" if facts.complete else "missing"
            oracle = evaluate(facts, scenario)
            record.oracle_verdict = oracle.to_dict()
            return oracle

        facts_done = False
        with timer.phase("judge"):
            if not outcome.finished:
                record.verdict, record.error_kind = "AGENT_ERROR", outcome.error_kind
                record.notes.append(outcome.error)
            elif not evidence.carried_out:
                record.verdict, record.error_kind = "AGENT_ERROR", "not_carried_out"
                record.notes.extend(evidence.reasons)
            elif JUDGES[spec.approach] == "oracle":
                oracle = collect_facts()  # judged once; these facts are stored with the verdict
                facts_done = True
                record.verdict, record.claim, record.judge = oracle.verdict, oracle.claim, "oracle"
            else:
                record.verdict, record.claim, record.judge = outcome.verdict, outcome.claim, JUDGES[spec.approach]
            record.status = record.verdict
        progress("facts")  # the verdict (and for the oracle judge, its facts) is on disk now

        with timer.phase("facts"):
            if not facts_done:  # auxiliary for the screen judges and for runs without a verdict
                try:
                    _hang_if(spec, "facts")
                    if _hook(spec, "facts_error"):
                        raise RuntimeError("fact collection failed (test hook)")
                    collect_facts()
                except Exception as error:  # noqa: BLE001 - facts can never change the verdict
                    record.facts_status = "missing"
                    record.notes.append(f"facts: {type(error).__name__}: {error}")
        if feed:
            feed.event("finished", status=record.status)
            page.wait_for_timeout(300)  # the last pictures of the page reach the stage
        progress("teardown")
    except Exception as error:  # noqa: BLE001 - e.g. the MES or the browser did not start
        if record.verdict is None:
            record.status = record.verdict = "AGENT_ERROR"
            record.error_kind = "startup" if "act" not in timer.phases else "harness"
        record.notes.append(f"{type(error).__name__}: {error}")
        record.notes.append(traceback.format_exc(limit=3)[-600:])
    finally:
        with timer.phase("teardown"):
            for close in (lambda: feed and feed.stop(), lambda: browser and browser.close(), lambda: playwright and playwright.stop(),
                          lambda: mes and mes.stop()):
                try:
                    close()
                except Exception:  # noqa: BLE001
                    pass
        record.progress["phase"] = "done"
        record.usage = summarise_ledger(run_dir / USAGE_FILE).to_dict()
        record.timing = timer.to_dict()
        record.finished_at = utc_now()
        record.save(run_dir)
    return record


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: python -m src.harness.run_one <run_dir>", file=sys.stderr)
        return 2
    run(Path(args[0]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
