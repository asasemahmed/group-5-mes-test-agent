"""The worker: carries out one test run from start to end (design sections 5, 6.2 and 6.7).

Started by the supervisor only:  python -m src.harness.run_one <run_dir>

1. startup   wait to be registered, build the database, start the mini MES and the browser
2. act       the tester works (baseline script; agents follow in step 5.6)
3. evidence  was the test actually carried out?
4. judge     the approach's judge gives the verdict; run.json is written now
5. facts     final-state facts for the record and for scoring (cannot change the verdict)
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
from dataclasses import dataclass
from pathlib import Path

from src.harness.evidence import EvidenceRecorder, check
from src.harness.mes_instance import MesInstance
from src.harness.proctree import identity
from src.harness.records import PhaseTimer, RunRecord, utc_now
from src.harness.spec import RunSpec
from src.oracle.facts import collect
from src.oracle.verdict import evaluate
from src.scenarios import load_dev, load_scored

WORKER_FILE = "worker.json"
REGISTRATION_TIMEOUT_S = 15.0


@dataclass
class TesterOutcome:
    finished: bool                 # the tester ran to its end (with or without a business failure)
    verdict: str | None = None     # for a screen judge: PASS or FAIL
    claim: dict | None = None
    error_kind: str | None = None  # when not finished: script, timeout, ...
    error: str = ""


def wait_for_registration(run_dir: Path) -> None:
    """Start no children before the supervisor has registered this process (design 16, point 3)."""
    deadline = time.monotonic() + REGISTRATION_TIMEOUT_S
    path = run_dir / WORKER_FILE
    while time.monotonic() < deadline:
        try:
            if json.loads(path.read_text(encoding="utf-8")).get("pid") == os.getpid():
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


def run_baseline(spec: RunSpec, scenario, page, base_url: str, recorder, deadline: float) -> TesterOutcome:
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


TESTERS = {"playwright_baseline": run_baseline}


def run(run_dir: Path) -> RunRecord:
    spec = RunSpec.load(run_dir)
    wait_for_registration(run_dir)
    scenario = (load_scored() if spec.scenario_set == "scored" else load_dev())[spec.scenario_id]
    defects = {scenario.defect_id} if spec.defect_state == "defect" else set()

    record = RunRecord(run_id=spec.run_id, experiment_id=spec.experiment_id, scenario_id=spec.scenario_id,
                       approach=spec.approach, defect_state=spec.defect_state,
                       defect_id=scenario.defect_id if defects else None, repeat=spec.repeat)
    timer = PhaseTimer()

    def progress(phase: str, **extra) -> None:
        record.progress.update({"phase": phase, f"{phase}_started_at": time.time(), **extra})
        record.timing = timer.to_dict()
        record.save(run_dir)

    progress("startup")
    mes = playwright = browser = None
    try:
        with timer.phase("startup"):
            timer.milestone("worker_start")
            _hang_if(spec, "startup")
            mes = MesInstance(run_dir / "mes", run_id=spec.run_id, defects=defects).start()
            record.progress["mes"] = identity(mes.pid)
            timer.milestone("mes_ready")
            from playwright.sync_api import sync_playwright

            playwright = sync_playwright().start()
            browser = playwright.chromium.launch(headless=spec.headless)
            timer.milestone("browser_ready")
            page = browser.new_context(viewport={"width": 1280, "height": 800}).new_page()
            recorder = EvidenceRecorder().attach(page)
            page.goto(f"{mes.base_url}/")
            timer.milestone("first_page")

        progress("act", act_deadline=time.time() + spec.tester_timeout_s)
        with timer.phase("act"):
            outcome = TESTERS[spec.approach](spec, scenario, page, mes.base_url, recorder,
                                             time.monotonic() + spec.tester_timeout_s)

        with timer.phase("evidence"):
            evidence = check(scenario, spec.approach, recorder)
            record.evidence = evidence.to_dict() | recorder.to_dict()

        with timer.phase("judge"):
            if not outcome.finished:
                record.verdict, record.error_kind = "AGENT_ERROR", outcome.error_kind
                record.notes.append(outcome.error)
            elif not evidence.carried_out:
                record.verdict, record.error_kind = "AGENT_ERROR", "not_carried_out"
                record.notes.extend(evidence.reasons)
            else:
                record.verdict, record.claim, record.judge = outcome.verdict, outcome.claim, "script"
            record.status = record.verdict
        progress("facts")  # the verdict is on disk before facts are collected

        with timer.phase("facts"):
            try:
                _hang_if(spec, "facts")
                if _hook(spec, "facts_error"):
                    raise RuntimeError("fact collection failed (test hook)")
                facts = collect(scenario.action.part_id, mes.db_path, mes.base_url, browser,
                                [s.fields for s in recorder.submissions])
                record.facts, record.facts_status = facts.to_dict(), "collected" if facts.complete else "missing"
                record.oracle_verdict = evaluate(facts, scenario).to_dict()  # auxiliary for the baseline
            except Exception as error:  # noqa: BLE001 - facts can never change the verdict
                record.facts_status = "missing"
                record.notes.append(f"facts: {type(error).__name__}: {error}")
        progress("teardown")
    except Exception as error:  # noqa: BLE001 - e.g. the MES or the browser did not start
        if record.verdict is None:
            record.status = record.verdict = "AGENT_ERROR"
            record.error_kind = "startup" if "act" not in timer.phases else "harness"
        record.notes.append(f"{type(error).__name__}: {error}")
        record.notes.append(traceback.format_exc(limit=3)[-600:])
    finally:
        with timer.phase("teardown"):
            for close in (lambda: browser and browser.close(), lambda: playwright and playwright.stop(),
                          lambda: mes and mes.stop()):
                try:
                    close()
                except Exception:  # noqa: BLE001
                    pass
        record.progress["phase"] = "done"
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
