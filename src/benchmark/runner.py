"""The benchmark runner (design section 6.8).

    python -m src.benchmark.runner --output-dir reports/experiment_01 --fake-llm tests/fixtures/fake_llm
    python -m src.benchmark.runner --scored                       # the published experiment
    python -m src.benchmark.runner --output-dir <folder> --stop   # stop a running benchmark
    python -m src.benchmark.runner --output-dir <folder> --note-intervention "restarted the laptop"

One experiment = one folder. The runner takes the folder's lock, cleans up whatever an
earlier runner left (recover), writes the manifest once, copies the execution inputs into
the folder and starts up to N supervised workers from that copy. Running it again on the
same folder resumes: terminal runs are kept, cancelled ones run again.

Stop: a STOP file in the folder (written by --stop or the dashboard) or Ctrl+C/SIGTERM.
In-flight workers are killed with their mini MES and browser and their runs are marked
`cancelled`; pending runs stay pending. A cost stop lets in-flight runs finish instead.
"""

import argparse
import csv
import json
import os
import random
import secrets
import signal
import sys
import threading
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from dotenv import dotenv_values

from src.benchmark import manifest as mf
from src.benchmark import scored_spec
from src.benchmark.attempts import end_attempt, start_attempt, started_runs_in
from src.benchmark.lock import ExperimentLock, LockedError
from src.benchmark.metrics_calculator import published_duration, summarise
from src.benchmark.scoring import classify
from src.config import ROOT, ConfigError, load_settings
from src.harness.records import (STATUS_CANCELLED, USAGE_FILE, RunRecord, append_jsonl, read_json, read_jsonl,
                                 summarise_ledger, utc_now, write_json_atomic)
from src.harness.spec import APPROACHES, STATES, RunSpec
from src.harness.supervisor import recover, supervise

SCENARIOS = ("SP-01", "SP-02", "SP-03")
AGENT_APPROACHES = ("pure_agent", "agent_with_verification")
SEED = 20261127

STOP_FILE = "STOP"
PROGRESS_FILE = "progress.json"
RESULTS_FILE = "results.csv"
SUMMARY_FILE = "summary.json"
INTERVENTIONS_FILE = "interventions.jsonl"

# exit codes of the command line
EXIT_DONE, EXIT_NOT_COMPLETE, EXIT_REFUSED = 0, 1, 2


class Refused(Exception):
    """The runner will not start: nothing was run and nothing was spent."""


@dataclass
class Options:
    output_dir: Path | None = None
    approaches: list[str] | None = None
    scenarios: list[str] | None = None
    repeats: int | None = None
    concurrency: int | None = None
    fake_llm: Path | None = None
    scored: bool = False
    max_cost_usd: float | None = None
    seed: int = SEED
    stop_event: threading.Event | None = None            # set by a signal handler or a caller
    spec_overrides: dict = field(default_factory=dict)   # tests only: allowances, timeouts
    run_overrides: dict = field(default_factory=dict)    # tests only: run_id -> RunSpec fields
    ignore_stop: bool = False                             # tests only: a runner that does not react to stop


def run_id_for(scenario: str, approach: str, state: str, repeat: int) -> str:
    return f"{scenario}-{approach}-{state}-r{repeat}"


def default_folder(scored: bool) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return ROOT / "reports" / ("scored" if scored else "experiments") / stamp


# ---- plan and manifest ------------------------------------------------------------------


def build_plan(opts: Options, settings) -> dict:
    approaches = sorted(opts.approaches or APPROACHES)
    scenarios = sorted(opts.scenarios or SCENARIOS)
    unknown = sorted(set(approaches) - set(APPROACHES)) + sorted(set(scenarios) - set(SCENARIOS))
    if unknown:
        raise Refused(f"unknown approach or scenario: {', '.join(unknown)}")
    repeats = opts.repeats or settings.benchmark_repeats
    retries = {"playwright_baseline": 0, "pure_agent": 0, "agent_with_verification": settings.max_agent_retries}
    return {"model": settings.llm_model, "observation_mode": settings.observation_mode,
            "temperature": float(settings.llm_temperature), "approaches": approaches, "scenarios": scenarios,
            "states": sorted(STATES), "repeats": int(repeats), "step_retries": {a: retries[a] for a in approaches},
            "limits": {"agent_max_steps": settings.agent_max_steps, "run_timeout_s": settings.run_timeout_s}}


def planned_runs(plan: dict, seed: int) -> list[dict]:
    cells = [(s, a, st, r) for a in plan["approaches"] for s in plan["scenarios"] for st in plan["states"]
             for r in range(1, plan["repeats"] + 1)]
    random.Random(seed).shuffle(cells)
    return [{"run_id": run_id_for(s, a, st, r), "scenario_id": s, "approach": a, "defect_state": st, "repeat": r}
            for s, a, st, r in cells]


def make_manifest(experiment_id: str, plan: dict, opts: Options, source_root: Path, git: dict) -> dict:
    return {"experiment_id": experiment_id, "created_at": utc_now(), "mode": "fake" if opts.fake_llm else "live",
            "scored": opts.scored, "model": plan["model"], "temperature": plan["temperature"],
            "observation_mode": plan["observation_mode"], "step_retries": plan["step_retries"],
            "prompt_hash": mf.prompt_hash(source_root), "observer_hash": mf.observer_hash(source_root),
            "inputs_hash": mf.tree_hash(source_root), "fake_hash": mf.fake_hash(opts.fake_llm),
            "git": git, "limits": plan["limits"], "seed": opts.seed, "plan": plan,
            "scored_mismatches": scored_spec.mismatches(plan, scored_spec.load()),
            "planned_runs": planned_runs(plan, opts.seed)}


def _fill_from_manifest(opts: Options, saved: dict | None) -> None:
    """A resume without plan options continues the saved plan."""
    if not saved:
        return
    plan = saved.get("plan", {})
    opts.approaches = opts.approaches or plan.get("approaches")
    opts.scenarios = opts.scenarios or plan.get("scenarios")
    opts.repeats = opts.repeats or plan.get("repeats")
    opts.seed = saved.get("seed", opts.seed)


def scored_refusals(opts: Options, folder: Path, plan: dict, git: dict) -> list[str]:
    reasons = []
    if opts.fake_llm:
        reasons.append("a scored experiment cannot use the fake model")
    if (folder / mf.MANIFEST_FILE).exists() or any(p.is_dir() and p.name != mf.SNAPSHOT_DIR for p in folder.iterdir()):
        reasons.append("the folder already has runs; a scored experiment starts in a new folder")
    if not git.get("clean"):
        reasons.append("the worktree is not clean")
    if not git.get("agent_matches_tag"):
        reasons.append(f"the prompt or observer script differs from tag {mf.AGENT_TAG}")
    reasons += [f"differs from data/scored_experiment.yaml: {m}" for m in scored_spec.mismatches(plan, scored_spec.load())]
    return reasons


def worker_env(mode: str, plan: dict, source_root: Path) -> dict:
    """The workers' environment. The key is passed only here, never written into the folder."""
    env = dict(os.environ)
    if mode == "live":
        dotenv = {k: v for k, v in dotenv_values(source_root / ".env").items() if v is not None}
        env = dotenv | env
    else:
        env.pop("OPENROUTER_API_KEY", None)
    env.update({"LLM_MODEL": plan["model"], "LLM_TEMPERATURE": str(plan["temperature"]),
                "OBSERVATION_MODE": plan["observation_mode"], "PYTHONDONTWRITEBYTECODE": "1"})
    return env


# ---- money ------------------------------------------------------------------------------


def spent(folder: Path) -> dict:
    """All ledgers in the folder (cancelled runs too): known cost, estimates for the unknown part."""
    total = {"known_usd": 0.0, "estimated_usd": 0.0, "calls": 0, "unknown_calls": 0, "tokens_in": 0, "tokens_out": 0}
    for ledger in sorted(Path(folder).glob(f"*/{USAGE_FILE}")):
        s = summarise_ledger(ledger)
        total["known_usd"] += s.known_cost_usd
        total["estimated_usd"] += s.unknown_estimate_usd
        total["calls"] += s.calls
        total["unknown_calls"] += s.unknown_calls
        total["tokens_in"] += s.tokens_in
        total["tokens_out"] += s.tokens_out
    total["budget_usd"] = total["known_usd"] + total["estimated_usd"]
    return {k: round(v, 6) if isinstance(v, float) else v for k, v in total.items()}


# ---- outputs ----------------------------------------------------------------------------


def _matches(record: RunRecord | None, cell: dict, experiment_id: str) -> bool:
    return (record is not None and record.terminal and record.experiment_id == experiment_id
            and (record.scenario_id, record.approach, record.defect_state, record.repeat)
            == (cell["scenario_id"], cell["approach"], cell["defect_state"], cell["repeat"]))


def load_planned_records(folder: Path, manifest: dict) -> list[dict]:
    records = []
    for cell in manifest["planned_runs"]:
        try:
            record = RunRecord.load(folder / cell["run_id"])
        except (OSError, ValueError, TypeError):
            record = None
        if record is not None and record.experiment_id == manifest["experiment_id"]:
            records.append(record.to_dict())
    return records


def eligibility(manifest: dict, progress: dict, summary: dict, interventions: list) -> dict:
    reasons = []
    if manifest["mode"] != "live":
        reasons.append("offline run with the fake model")
    if not manifest.get("scored"):
        reasons.append("not started with --scored")
    if not manifest["git"].get("clean"):
        reasons.append("the worktree was not clean")
    if not manifest["git"].get("agent_matches_tag"):
        reasons.append(f"the prompt or observer script differs from tag {mf.AGENT_TAG}")
    if manifest.get("scored_mismatches"):
        reasons.append("the plan differs from data/scored_experiment.yaml")
    if summary["terminal"] < summary["planned"]:
        reasons.append("not all planned runs are terminal")
    if len(progress.get("starts", [])) > 1:
        reasons.append("the experiment was resumed")
    if progress.get("stops"):
        reasons.append("the experiment was stopped")
    if progress.get("set_aside"):
        reasons.append("part of the experiment was cancelled or run again")
    if interventions:
        reasons.append("human interventions were noted")
    return {"eligible": not reasons, "reasons": reasons}


RESULT_COLUMNS = ["run_id", "approach", "scenario_id", "defect_state", "repeat", "status", "class", "claim",
                  "error_kind", "act_s", "judge_s", "published_s", "end_to_end_s", "censored", "cost_usd",
                  "budget_usd", "tokens_in", "tokens_out", "calls"]


def write_results(folder: Path, manifest: dict, records: list[dict]) -> None:
    by_id = {r["run_id"]: r for r in records}
    with open(folder / RESULTS_FILE, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=RESULT_COLUMNS)
        writer.writeheader()
        for cell in sorted(manifest["planned_runs"], key=lambda c: c["run_id"]):
            record = by_id.get(cell["run_id"])
            row = {k: cell[k] for k in ("run_id", "approach", "scenario_id", "defect_state", "repeat")}
            if record is None:
                writer.writerow(row | {"status": "pending"})
                continue
            phases = (record.get("timing") or {}).get("phases", {})
            usage = record.get("usage") or {}
            claim = record.get("claim") or {}
            writer.writerow(row | {
                "status": record["status"], "class": classify(record), "claim": claim.get("claim", ""),
                "error_kind": record.get("error_kind") or "", "act_s": phases.get("act", ""),
                "judge_s": phases.get("judge", ""), "published_s": round(published_duration(record), 4),
                "end_to_end_s": (record.get("timing") or {}).get("end_to_end", ""),
                "censored": bool((record.get("timing") or {}).get("censored")),
                "cost_usd": "" if usage.get("cost_usd") is None else usage["cost_usd"],
                "budget_usd": usage.get("budget_usd", ""), "tokens_in": usage.get("tokens_in", ""),
                "tokens_out": usage.get("tokens_out", ""), "calls": usage.get("calls", "")})


def write_summary(folder: Path, manifest: dict, progress: dict) -> dict:
    records = load_planned_records(folder, manifest)
    interventions = read_jsonl(folder / INTERVENTIONS_FILE)
    summary = summarise(manifest, records, interventions)
    summary.update({"status": progress.get("status"), "mode": manifest["mode"], "scored": manifest.get("scored"),
                    "cost": spent(folder), "written_at": utc_now()})
    summary["eligibility"] = eligibility(manifest, progress, summary, interventions)
    write_results(folder, manifest, records)
    write_json_atomic(folder / SUMMARY_FILE, summary)
    return summary


# ---- the run loop -----------------------------------------------------------------------


def _set_aside(run_dir: Path, kind: str) -> Path:
    n = 1
    while run_dir.with_name(f"{run_dir.name}.{kind}-{n}").exists():
        n += 1
    target = run_dir.with_name(f"{run_dir.name}.{kind}-{n}")
    run_dir.rename(target)
    return target


def _todo(folder: Path, manifest: dict, progress: dict) -> list[dict]:
    """Planned runs still to execute. Anything in a run's folder that is not its own finished
    record (a cancelled run, a record of another experiment) is moved aside first."""
    todo = []
    for cell in manifest["planned_runs"]:
        run_dir = folder / cell["run_id"]
        if not run_dir.exists():
            todo.append(cell)
            continue
        try:
            record = RunRecord.load(run_dir)
        except (OSError, ValueError, TypeError):
            record = None
        if _matches(record, cell, manifest["experiment_id"]):
            continue
        kind = "cancelled" if record is not None and record.status == STATUS_CANCELLED else "stale"
        progress.setdefault("set_aside", []).append(_set_aside(run_dir, kind).name)
        todo.append(cell)
    return todo


class _Run:
    def __init__(self, opts: Options, folder: Path, manifest: dict, snapshot: Path, env: dict, max_cost: float):
        self.opts, self.folder, self.manifest, self.snapshot, self.env = opts, folder, manifest, snapshot, env
        self.max_cost = max_cost
        self.cancel = threading.Event()

    def spec(self, cell: dict) -> RunSpec:
        plan = self.manifest["plan"]
        fields = dict(run_id=cell["run_id"], scenario_id=cell["scenario_id"], approach=cell["approach"],
                      defect_state=cell["defect_state"], repeat=cell["repeat"], run_dir=str(self.folder / cell["run_id"]),
                      experiment_id=self.manifest["experiment_id"], scenario_set="scored",
                      tester_timeout_s=float(plan["limits"]["run_timeout_s"]), headless=True, model=plan["model"],
                      observation_mode=plan["observation_mode"], max_agent_retries=plan["step_retries"][cell["approach"]],
                      agent_max_steps=plan["limits"]["agent_max_steps"])
        if self.manifest["mode"] == "fake":
            fields["fake_llm"] = str(self.snapshot / mf.FAKE_DIR / f"{cell['scenario_id']}.json")
        fields.update(self.opts.spec_overrides)
        fields.update(self.opts.run_overrides.get(cell["run_id"], {}))
        return RunSpec(**fields)

    def execute(self, cell: dict) -> RunRecord:
        return supervise(self.spec(cell), cwd=self.snapshot, env=self.env, cancel=self.cancel)

    def stop_requested(self) -> bool:
        if self.opts.ignore_stop:
            return False
        external = self.opts.stop_event is not None and self.opts.stop_event.is_set()
        return external or (self.folder / STOP_FILE).exists()

    def loop(self, todo: list[dict], progress: dict, concurrency: int) -> str:
        pending = list(todo)
        running: dict = {}
        status = None

        def save():
            progress.update({"running": sorted(running.values()), "pending": len(pending), "updated_at": utc_now()})
            write_json_atomic(self.folder / PROGRESS_FILE, progress)

        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            while pending or running:
                if status is None and self.stop_requested():
                    status = "stopped"
                    self.cancel.set()  # in-flight workers are killed and their runs cancelled
                while status is None and pending and len(running) < concurrency:
                    if spent(self.folder)["budget_usd"] >= self.max_cost:
                        status = "stopped_cost"  # in-flight runs finish; no new run starts
                        break
                    cell = pending.pop(0)
                    running[pool.submit(self.execute, cell)] = cell["run_id"]
                save()
                if not running:
                    break
                done, _ = wait(list(running), timeout=0.5, return_when=FIRST_COMPLETED)
                for future in done:
                    run_id = running.pop(future)
                    try:
                        future.result()
                    except Exception as error:  # noqa: BLE001 - the record is written by the supervisor
                        progress.setdefault("errors", []).append(f"{run_id}: {type(error).__name__}: {error}")
        save()
        return status or "complete"


def run_benchmark(opts: Options, settings=None, source_root: Path = ROOT, git: dict | None = None) -> dict:
    """Run (or resume) one experiment. Returns the summary. Raises Refused before any run starts."""
    source_root = Path(source_root)
    try:
        settings = settings or load_settings(env_file=source_root / ".env")
    except ConfigError as error:
        raise Refused(str(error)) from None
    folder = Path(opts.output_dir) if opts.output_dir else default_folder(opts.scored)
    git = git if git is not None else mf.git_info(source_root)

    try:
        lock = ExperimentLock(folder).__enter__()
    except LockedError as error:
        raise Refused(str(error)) from None
    try:
        recover(folder)
        saved = read_json(folder / mf.MANIFEST_FILE) if (folder / mf.MANIFEST_FILE).exists() else None
        _fill_from_manifest(opts, saved)
        plan = build_plan(opts, settings)
        mode = "fake" if opts.fake_llm else "live"

        reasons = scored_refusals(opts, folder, plan, git) if opts.scored else []
        needs_model = any(a in AGENT_APPROACHES for a in plan["approaches"])
        if mode == "live" and needs_model and not settings.openrouter_api_key:
            reasons.append("OPENROUTER_API_KEY is not set (add it to .env)")
        if mode == "fake" and needs_model:
            missing = [s for s in plan["scenarios"] if not (Path(opts.fake_llm) / f"{s}.json").is_file()]
            if missing:
                reasons.append(f"no scripted replies for {', '.join(missing)} in {opts.fake_llm}")
        if reasons:
            raise Refused("; ".join(reasons))

        experiment_id = saved["experiment_id"] if saved else f"{folder.name}-{secrets.token_hex(3)}"
        manifest = make_manifest(experiment_id, plan, opts, source_root, git)
        snapshot = folder / mf.SNAPSHOT_DIR
        if saved:
            diff = mf.differences(saved, manifest)
            if "mode" in diff:
                raise Refused(f"this folder was made in {saved['mode']} mode; a {mode} start cannot continue it")
            if diff:
                raise Refused(f"cannot resume: changed since the first start: {', '.join(diff)}")
            if not snapshot.is_dir() or mf.tree_hash(snapshot) != saved["inputs_hash"]:
                raise Refused("cannot resume: the frozen copy of the inputs is missing or was changed")
            manifest = saved
        else:
            write_json_atomic(folder / mf.MANIFEST_FILE, manifest)
            mf.make_snapshot(source_root, folder, opts.fake_llm)
            if mf.tree_hash(snapshot) != manifest["inputs_hash"]:
                raise Refused("a file changed while the inputs were being copied; start again in a new folder")

        (folder / STOP_FILE).unlink(missing_ok=True)
        progress = read_json(folder / PROGRESS_FILE) if (folder / PROGRESS_FILE).exists() else {}
        progress.update({"experiment_id": experiment_id, "status": "running", "planned": len(manifest["planned_runs"])})
        progress.setdefault("starts", []).append(utc_now())
        progress.setdefault("stops", [])
        if opts.scored:
            start_attempt(folder.parent, folder, planned=len(manifest["planned_runs"]))

        status = "failed"
        try:
            todo = _todo(folder, manifest, progress)
            run = _Run(opts, folder, manifest, snapshot, worker_env(mode, plan, source_root),
                       opts.max_cost_usd if opts.max_cost_usd is not None else settings.benchmark_max_cost_usd)
            status = run.loop(todo, progress, opts.concurrency or settings.benchmark_concurrency)
        finally:
            if status in ("stopped", "stopped_cost", "failed"):
                progress["stops"].append({"at": utc_now(), "reason": status})
            progress["status"] = status
            write_json_atomic(folder / PROGRESS_FILE, progress)
            summary = write_summary(folder, manifest, progress)
            if opts.scored:
                outcome = "eligible" if summary["eligibility"]["eligible"] else (
                    "stopped" if status.startswith("stopped") else "failed")
                end_attempt(folder.parent, folder, outcome, started_runs=started_runs_in(folder),
                            interventions=len(read_jsonl(folder / INTERVENTIONS_FILE)))
        summary["folder"] = str(folder)
        return summary
    finally:
        lock.__exit__(None, None, None)


# ---- command line -----------------------------------------------------------------------


def _csv_list(text: str | None) -> list[str] | None:
    return [part.strip() for part in text.split(",") if part.strip()] if text else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the MES testing benchmark.")
    parser.add_argument("--output-dir", type=Path, help="experiment folder (default: a new folder under reports/)")
    parser.add_argument("--approaches", help="comma-separated subset of the approaches")
    parser.add_argument("--scenarios", help="comma-separated subset of SP-01,SP-02,SP-03")
    parser.add_argument("--repeats", type=int)
    parser.add_argument("--concurrency", type=int)
    parser.add_argument("--fake-llm", type=Path, help="folder with scripted replies <scenario>.json (offline mode)")
    parser.add_argument("--scored", action="store_true", help="the published experiment: settings only from "
                                                              "data/scored_experiment.yaml")
    parser.add_argument("--stop", action="store_true", help="ask the runner working on --output-dir to stop")
    parser.add_argument("--note-intervention", metavar="TEXT", help="record a human intervention and exit")
    parser.add_argument("--approach", help="with --note-intervention: the approach it concerns, if known")
    parser.add_argument("--test-hooks", help=argparse.SUPPRESS)  # tests only: {"spec": {...}, "ignore_stop": true}
    args = parser.parse_args(argv)

    if args.stop or args.note_intervention:
        if not args.output_dir or not args.output_dir.is_dir():
            print("--stop and --note-intervention need the experiment folder (--output-dir)", file=sys.stderr)
            return EXIT_REFUSED
        if args.stop:
            (args.output_dir / STOP_FILE).write_text(utc_now(), encoding="utf-8")
            print(f"stop requested for {args.output_dir}")
        else:
            entry = {"time": utc_now(), "text": args.note_intervention}
            if args.approach:
                entry["approach"] = args.approach
            append_jsonl(args.output_dir / INTERVENTIONS_FILE, entry)
            print("intervention noted")
        return EXIT_DONE

    stop_event = threading.Event()
    for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda *_: stop_event.set())
    hooks = json.loads(args.test_hooks) if args.test_hooks else {}
    opts = Options(output_dir=args.output_dir, approaches=_csv_list(args.approaches), scenarios=_csv_list(args.scenarios),
                   repeats=args.repeats, concurrency=args.concurrency,
                   fake_llm=args.fake_llm.resolve() if args.fake_llm else None, scored=args.scored, stop_event=stop_event,
                   spec_overrides=hooks.get("spec", {}), ignore_stop=bool(hooks.get("ignore_stop")))
    try:
        summary = run_benchmark(opts)
    except Refused as error:
        print(f"refused: {error}", file=sys.stderr)
        return EXIT_REFUSED
    eligibility = summary["eligibility"]
    print(f"{summary['status']}: {summary['terminal']}/{summary['planned']} runs terminal, "
          f"eligible: {eligibility['eligible']}" + ("" if eligibility["eligible"] else f" ({'; '.join(eligibility['reasons'])})"))
    print(f"folder: {summary['folder']}")
    return EXIT_DONE if summary["status"] == "complete" else EXIT_NOT_COMPLETE


if __name__ == "__main__":
    sys.exit(main())
