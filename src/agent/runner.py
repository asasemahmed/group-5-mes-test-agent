"""Run one test, supervised, and print the result.

Usage:
    python -m src.agent.runner --scenario SP-03 --approach agent_with_verification --defect on
    python -m src.agent.runner --set dev --scenario DEV-02 --approach pure_agent --defect off
    python -m src.agent.runner --scenario SP-03 --approach pure_agent --fake-llm tests/fixtures/fake_llm/SP-03.json
    python -m src.agent.runner --scenario SP-03 --defect on --demo        (watch it live: see docs/demo.md)
    python -m src.agent.runner --scenario DEMO-01 --defect on --demo      (a longer workflow, for a demo)

The run folder is reports/adhoc/<run id>/ (run.json, trace.jsonl, usage.jsonl, screenshots).
"""

import argparse
import sys
import threading
from datetime import datetime
from pathlib import Path

from src.config import ROOT
from src.harness.proctree import watch_owner
from src.harness.spec import APPROACHES, RunSpec
from src.harness.supervisor import supervise
from src.scenarios import SETS, set_of

# A demo scenario is a longer workflow: more steps, more time and room for longer answers than a
# scored test. 600 tokens cut off some answers on longer pages (docs/results/experiment_01).
DEMO_LIMITS = {"tester_timeout_s": 300.0, "agent_max_steps": 30, "llm_max_tokens": 1500}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.agent.runner", description="Run one test of the mini MES.")
    parser.add_argument("--scenario", required=True, help="scenario id, e.g. SP-03, DEV-02 or DEMO-01")
    parser.add_argument("--approach", default="agent_with_verification", choices=APPROACHES)
    parser.add_argument("--defect", default="off", choices=["on", "off"], help="switch the scenario's defect on")
    parser.add_argument("--set", dest="scenario_set", choices=list(SETS),
                        help="scenario set (default: from the id: SP- scored, DEV- dev, DEMO- demo)")
    parser.add_argument("--fake-llm", help="scripted replies instead of the real model (offline)")
    parser.add_argument("--headed", action="store_true", help="show the browser window")
    parser.add_argument("--demo", action="store_true",
                        help="slow the run down and show it live on the dashboard's stage page (with --headed also "
                             "in a browser window)")
    parser.add_argument("--run-dir", help="run folder (default: reports/adhoc/<run id>); its name is the run id")
    args = parser.parse_args(argv)
    scenario_set = args.scenario_set or set_of(args.scenario)
    if scenario_set == "demo" and args.approach == "playwright_baseline":
        print("refused: the demo scenarios have no Playwright script; choose an agent approach", file=sys.stderr)
        return 2

    state = "defect" if args.defect == "on" else "clean"
    if args.run_dir:
        run_dir = Path(args.run_dir).resolve()
        run_id = run_dir.name
    else:
        run_id = f"{args.scenario}-{args.approach}-{state}-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
        run_dir = ROOT / "reports" / "adhoc" / run_id
    spec = RunSpec(run_id=run_id, scenario_id=args.scenario, approach=args.approach, defect_state=state,
                   run_dir=str(run_dir), scenario_set=scenario_set, headless=not args.headed, demo=args.demo,
                   fake_llm=args.fake_llm, **(DEMO_LIMITS if scenario_set == "demo" else {}))
    cancel = threading.Event()  # started from the dashboard: cancel when the dashboard is gone
    if args.demo:
        stage = "/".join(run_dir.resolve().relative_to((ROOT / "reports").resolve()).parts) \
            if run_dir.resolve().is_relative_to((ROOT / "reports").resolve()) else None
        print(f"watch it live: http://127.0.0.1:8000/live/{stage}  (the dashboard must be running: "
              f"python -m src.dashboard)" if stage else "watch it live: put --run-dir under reports/", flush=True)
    record = supervise(spec, cancel=cancel if watch_owner(cancel.set) else None)

    print(f"{args.scenario} · {args.approach} · {state}")
    print(f"verdict: {record.verdict}" + (f" ({record.error_kind})" if record.error_kind else ""))
    if record.claim:
        print(f"claim:   {record.claim}")
    if record.model_verdict and record.judge != "model":
        print(f"model said: {record.model_verdict.get('verdict')} {record.model_verdict.get('claim') or ''}".rstrip())
    phases = record.timing.get("phases", {})
    usage = record.usage or {}
    print(f"steps: {record.steps}   time: act {phases.get('act', 0):.1f} s, end to end {record.timing.get('end_to_end', 0):.1f} s")
    if usage.get("calls"):
        cost = usage.get("cost_usd")
        print(f"model calls: {usage['calls']}   tokens in/out: {usage['tokens_in']}/{usage['tokens_out']}   "
              f"cost: {'unknown' if cost is None else f'${cost:.5f}'}")
    for note in record.notes[:3]:
        print(f"note: {note.splitlines()[0][:200]}")
    print(f"run folder: {run_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
