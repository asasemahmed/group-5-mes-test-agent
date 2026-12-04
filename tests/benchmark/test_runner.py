"""The benchmark runner, all offline (fake model). Plan step 6.2."""

import csv
import json
import shutil
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

import pytest

from src.benchmark import manifest as mf
from src.benchmark.runner import (INTERVENTIONS_FILE, PROGRESS_FILE, RESULTS_FILE, SUMMARY_FILE, Options, Refused,
                                  eligibility, run_benchmark, spent)
from src.config import ROOT, load_settings
from src.harness.records import RUN_FILE, append_jsonl, ledger_dispatch, ledger_response, read_json, write_json_atomic

CLEAN_GIT = {"commit": "test", "clean": True, "agent_matches_tag": True, "tag": "agent-v1"}
OFFLINE = load_settings(env_file=None, environ={})
FAKE_FIXTURES = ROOT / "tests" / "fixtures" / "fake_llm"


@pytest.fixture(scope="module")
def source(tmp_path_factory) -> Path:
    """A copy of the execution inputs that tests may change."""
    root = tmp_path_factory.mktemp("source")
    for name in mf.HASHED_DIRS:
        shutil.copytree(ROOT / name, root / name, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy2(ROOT / "requirements.txt", root / "requirements.txt")
    shutil.copytree(FAKE_FIXTURES, root / "fake")
    return root


def bench(folder, source, **options):
    settings = options.pop("settings", OFFLINE)
    git = options.pop("git", CLEAN_GIT)
    options.setdefault("fake_llm", source / "fake")
    return run_benchmark(Options(output_dir=folder, **options), settings=settings, source_root=source, git=git)


def started(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir() if (p / "worker.json").exists()) if folder.is_dir() else []


@pytest.fixture(scope="module")
def one_repeat(tmp_path_factory, source):
    folder = tmp_path_factory.mktemp("bench") / "one_repeat"
    summary = bench(folder, source, repeats=1, concurrency=3)
    return folder, summary


def test_one_repeat_finishes_and_the_three_files_agree(one_repeat):
    folder, summary = one_repeat
    assert (summary["status"], summary["planned"], summary["terminal"], summary["partial"]) == ("complete", 18, 18, False)
    rows = list(csv.DictReader(open(folder / RESULTS_FILE, encoding="utf-8")))
    assert len(rows) == 18
    for row in rows:
        assert read_json(folder / row["run_id"] / RUN_FILE)["status"] == row["status"]
    written = read_json(folder / SUMMARY_FILE)
    for approach, numbers in written["approaches"].items():
        from_csv = Counter(r["class"] for r in rows if r["approach"] == approach)
        assert {k: v for k, v in numbers["classes"].items() if v} == dict(from_csv)
    manifest = read_json(folder / mf.MANIFEST_FILE)
    assert sorted(c["run_id"] for c in manifest["planned_runs"]) == sorted(r["run_id"] for r in rows)
    assert written["eligibility"]["eligible"] is False
    assert "offline run with the fake model" in written["eligibility"]["reasons"]
    # the oracle-judged agent and the baseline find every defect with the scripted replies
    assert written["approaches"]["agent_with_verification"]["DDR"] == 100.0
    assert written["approaches"]["playwright_baseline"]["DDR"] == 100.0


def test_workers_ran_from_the_frozen_copy(one_repeat):
    folder, _ = one_repeat
    snapshot = folder / mf.SNAPSHOT_DIR
    assert mf.tree_hash(snapshot) == read_json(folder / mf.MANIFEST_FILE)["inputs_hash"]
    assert not list(snapshot.rglob("__pycache__"))  # nothing generated inside the copy
    spec = read_json(folder / "SP-03-pure_agent-clean-r1" / "spec.json")
    assert Path(spec["fake_llm"]).is_relative_to(snapshot)


def test_resume_skips_terminal_runs_and_accepts_generated_files(one_repeat, source):
    folder, _ = one_repeat
    def workers():  # a worker that ran again would be registered again
        return {name: (folder / name / "worker.json").read_text() for name in started(folder)}

    before = workers()
    cache = source / "src" / "__pycache__"
    cache.mkdir(exist_ok=True)
    (cache / "cold_start.cpython-311.pyc").write_bytes(b"generated")
    try:
        summary = bench(folder, source)  # no plan options: continues the saved plan
    finally:
        shutil.rmtree(cache)
    assert summary["terminal"] == 18
    assert workers() == before and len(before) == 18
    assert "the experiment was resumed" in summary["eligibility"]["reasons"]


@pytest.mark.parametrize("path", ["src/mes/service.py", "data/work_orders.json", "src/agent/prompts.py", "fake/SP-03.json"])
def test_resume_is_refused_after_a_file_changed(one_repeat, source, path):
    folder, _ = one_repeat
    target = source / path
    original = target.read_bytes()
    edited = original.replace(b"]", b" ]", 1) if path.endswith(".json") else original + b"\n# changed\n"
    target.write_bytes(edited)
    try:
        with pytest.raises(Refused, match="changed since the first start"):
            bench(folder, source)
    finally:
        target.write_bytes(original)


def test_live_start_into_a_fake_folder_is_refused(one_repeat, source):
    folder, _ = one_repeat
    with_key = load_settings(env_file=None, environ={"OPENROUTER_API_KEY": "sk-test-not-a-real-key"})
    with pytest.raises(Refused, match="made in fake mode"):
        bench(folder, source, fake_llm=None, settings=with_key)


def test_a_record_of_another_experiment_is_not_accepted(tmp_path, source):
    folder = tmp_path / "exp"
    bench(folder, source, approaches=["playwright_baseline"], scenarios=["SP-03"], repeats=1)
    foreign = folder / "SP-03-playwright_baseline-clean-r1"
    record = read_json(foreign / RUN_FILE)
    write_json_atomic(foreign / RUN_FILE, record | {"experiment_id": "someone-else"})

    summary = bench(folder, source)
    assert summary["terminal"] == 2
    assert read_json(foreign / RUN_FILE)["experiment_id"] == summary["experiment_id"]
    assert (folder / "SP-03-playwright_baseline-clean-r1.stale-1").is_dir()
    assert "part of the experiment was cancelled or run again" in summary["eligibility"]["reasons"]


# ---- --scored -----------------------------------------------------------------------------

SCORED_KEY = {"OPENROUTER_API_KEY": "sk-test-not-a-real-key"}


@pytest.mark.parametrize("change, message", [
    ({"git": CLEAN_GIT | {"clean": False}}, "worktree is not clean"),
    ({"fake_llm": "fake"}, "cannot use the fake model"),
    ({"git": CLEAN_GIT | {"agent_matches_tag": False}}, "differs from tag agent-v1"),
    ({"approaches": ["pure_agent", "agent_with_verification"]}, "approaches"),
    ({"scenarios": ["SP-03"]}, "scenarios"),
    ({"repeats": 1}, "repeats"),
    ({"environ": {"LLM_MODEL": "some/other-model"}}, "model"),
    ({"environ": {"MAX_AGENT_RETRIES": "2"}}, "step_retries"),
])
def test_scored_refuses_before_any_worker_starts(tmp_path, source, change, message):
    folder = tmp_path / "scored" / "attempt"
    environ = SCORED_KEY | change.pop("environ", {})
    if change.get("fake_llm"):
        change["fake_llm"] = source / "fake"
    options = {"fake_llm": None, "settings": load_settings(env_file=None, environ=environ)} | change
    with pytest.raises(Refused, match=message):
        bench(folder, source, scored=True, **options)
    assert started(folder) == [] and not (folder / mf.MANIFEST_FILE).exists()
    assert not (folder.parent / "attempts.jsonl").exists()


def test_scored_refuses_a_folder_that_already_has_runs(one_repeat, source):
    folder, _ = one_repeat
    with pytest.raises(Refused, match="already has runs"):
        bench(folder, source, scored=True, fake_llm=None, settings=load_settings(env_file=None, environ=SCORED_KEY))


def test_a_full_looking_plan_without_scored_is_not_eligible():
    manifest = {"mode": "live", "scored": False, "git": CLEAN_GIT, "scored_mismatches": ["repeats: 1 instead of 5"]}
    result = eligibility(manifest, {"starts": ["t"], "stops": []}, {"planned": 18, "terminal": 18}, [])
    assert not result["eligible"]
    assert result["reasons"] == ["not started with --scored", "the plan differs from data/scored_experiment.yaml"]
    perfect = {"mode": "live", "scored": True, "git": CLEAN_GIT, "scored_mismatches": []}
    assert eligibility(perfect, {"starts": ["t"], "stops": []}, {"planned": 90, "terminal": 90}, [])["eligible"]
    assert not eligibility(perfect, {"starts": ["t"], "stops": []}, {"planned": 90, "terminal": 90}, [{"text": "x"}])["eligible"]


# ---- cost admission -----------------------------------------------------------------------


def test_cost_limit_stops_new_runs_and_lets_in_flight_runs_finish(tmp_path, source):
    fake = tmp_path / "costly"
    fake.mkdir()
    replies = json.loads((source / "fake" / "SP-03.json").read_text())
    (fake / "SP-03.json").write_text(json.dumps({"cost_per_call": 0.01, "replies": replies}))
    folder = tmp_path / "exp"
    summary = bench(folder, source, fake_llm=fake, approaches=["pure_agent"], scenarios=["SP-03"], repeats=3,
                    concurrency=3, max_cost_usd=0.001)
    assert summary["status"] == "stopped_cost"
    assert len(started(folder)) == 3 and summary["terminal"] == 3 and summary["partial"]
    calls = summary["cost"]["calls"]
    assert summary["cost"]["known_usd"] == pytest.approx(0.01 * calls) and summary["cost"]["estimated_usd"] == 0
    assert not summary["eligibility"]["eligible"]
    assert read_json(folder / PROGRESS_FILE)["stops"][-1]["reason"] == "stopped_cost"


def test_a_call_without_response_counts_with_its_estimate(tmp_path):
    ledger = tmp_path / "run-1" / "usage.jsonl"
    ledger.parent.mkdir()
    ledger_dispatch(ledger, "a", 0.004)
    ledger_response(ledger, "a", 100, 10, 0.003)
    ledger_dispatch(ledger, "b", 0.004)  # the response never came
    total = spent(tmp_path)
    assert (total["known_usd"], total["estimated_usd"], total["budget_usd"]) == (0.003, 0.004, 0.007)
    assert (total["calls"], total["unknown_calls"]) == (2, 1)


def test_an_intervention_is_counted_in_the_summary(tmp_path, source):
    folder = tmp_path / "exp"
    folder.mkdir()
    append_jsonl(folder / INTERVENTIONS_FILE, {"time": "t", "text": "restarted the browser", "approach": "playwright_baseline"})
    summary = bench(folder, source, approaches=["playwright_baseline"], scenarios=["SP-01"], repeats=1)
    assert summary["interventions"]["total"] == 1
    assert summary["approaches"]["playwright_baseline"]["interventions"] == 1
    assert "human interventions were noted" in summary["eligibility"]["reasons"]


# ---- the lock, with real runner processes ------------------------------------------------------

CLI = [sys.executable, "-m", "src.benchmark.runner", "--fake-llm", str(FAKE_FIXTURES),
       "--approaches", "playwright_baseline", "--scenarios", "SP-03", "--repeats", "2", "--concurrency", "1"]


def start_runners(folder: Path, count: int) -> list[subprocess.CompletedProcess]:
    processes = [subprocess.Popen(CLI + ["--output-dir", str(folder)], cwd=ROOT, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True) for _ in range(count)]
    return [subprocess.CompletedProcess(p.args, p.wait(timeout=120), *p.communicate()) for p in processes]


def assert_one_ran_and_one_was_refused(folder: Path, results: list) -> None:
    codes = sorted(r.returncode for r in results)
    assert codes == [0, 2], [r.stderr[-400:] for r in results]
    assert "another runner" in next(r.stderr for r in results if r.returncode == 2)
    assert started(folder) == sorted(f"SP-03-playwright_baseline-{s}-r{n}" for s in ("clean", "defect") for n in (1, 2))
    assert not [p for p in folder.iterdir() if "." in p.name and p.is_dir()]  # nothing was run twice


def test_two_runners_started_together_one_is_refused(tmp_path):
    folder = tmp_path / "exp"
    assert_one_ran_and_one_was_refused(folder, start_runners(folder, 2))


def test_after_the_lock_owner_is_killed_exactly_one_new_runner_gets_the_lock(tmp_path):
    folder = tmp_path / "exp"
    holder = subprocess.Popen([sys.executable, "-c", (
        "import sys, time; from pathlib import Path; from src.benchmark.lock import ExperimentLock\n"
        "lock = ExperimentLock(Path(sys.argv[1])).__enter__(); print('locked', flush=True); time.sleep(600)"),
        str(folder)], cwd=ROOT, stdout=subprocess.PIPE, text=True)
    assert holder.stdout.readline().strip() == "locked"
    blocked = start_runners(folder, 1)[0]
    assert blocked.returncode == 2
    holder.kill()
    holder.wait(timeout=10)
    time.sleep(0.2)
    assert_one_ran_and_one_was_refused(folder, start_runners(folder, 2))


# ---- findings of the review of 2026-12-02 -------------------------------------------------------


def test_a_relative_output_folder_works(tmp_path, source, monkeypatch):
    monkeypatch.chdir(tmp_path)
    summary = bench(Path("exp"), source, approaches=["playwright_baseline"], scenarios=["SP-03"], repeats=1)
    assert summary["status"] == "complete" and Path(summary["folder"]) == (tmp_path / "exp").resolve()
    assert summary["approaches"]["playwright_baseline"]["classes"]["not_completed"] == 0


def test_duplicate_names_plan_each_run_once(tmp_path, source):
    summary = bench(tmp_path / "exp", source, approaches=["playwright_baseline", "playwright_baseline"],
                    scenarios=["SP-03", "SP-03"], repeats=1)
    assert summary["planned"] == 2 and len(started(tmp_path / "exp")) == 2


@pytest.mark.parametrize("option", [{"repeats": 0}, {"concurrency": 0}])
def test_zero_repeats_or_workers_is_refused(tmp_path, source, option):
    with pytest.raises(Refused, match="at least 1"):
        bench(tmp_path / "exp", source, **option)


def test_scored_refuses_test_hooks(tmp_path, source):
    with pytest.raises(Refused, match="cannot use test hooks"):
        bench(tmp_path / "scored" / "attempt", source, scored=True, fake_llm=None,
              settings=load_settings(env_file=None, environ=SCORED_KEY), spec_overrides={"model": "other/model"})


def test_an_intervention_noted_after_the_end_changes_the_summary_and_the_attempt(tmp_path, source):
    from src.benchmark.attempts import end_attempt, start_attempt, summarise_attempts
    from src.benchmark.runner import note_intervention

    folder = tmp_path / "scored" / "attempt"
    bench(folder, source, approaches=["playwright_baseline"], scenarios=["SP-03"], repeats=1)
    # make it look like a scored attempt that ended eligible
    manifest = read_json(folder / mf.MANIFEST_FILE)
    write_json_atomic(folder / mf.MANIFEST_FILE, manifest | {"scored": True})
    start_attempt(folder.parent, folder, planned=2)
    end_attempt(folder.parent, folder, "eligible", started_runs=2, interventions=0)

    with pytest.raises(Refused, match="unknown approach"):
        note_intervention(folder, "typo", approach="pure-agent")
    note_intervention(folder, "restarted the browser by hand", approach="playwright_baseline")

    summary = read_json(folder / SUMMARY_FILE)
    assert summary["interventions"]["total"] == 1
    assert "human interventions were noted" in summary["eligibility"]["reasons"]
    [attempt] = summarise_attempts(folder.parent)["list"]
    assert (attempt["outcome"], attempt["interventions"]) == ("failed", 1)


def test_a_failing_supervisor_still_leaves_a_record_and_the_experiment_is_not_complete(tmp_path, source, monkeypatch):
    from src.benchmark import runner

    real = runner.supervise

    def flaky(spec, **kwargs):
        if spec.defect_state == "defect":
            spec.save()
            raise PermissionError("disk trouble")
        return real(spec, **kwargs)

    monkeypatch.setattr(runner, "supervise", flaky)
    folder = tmp_path / "exp"
    summary = bench(folder, source, approaches=["playwright_baseline"], scenarios=["SP-03"], repeats=1)
    record = read_json(folder / "SP-03-playwright_baseline-defect-r1" / RUN_FILE)
    assert (record["status"], record["error_kind"]) == ("AGENT_ERROR", "harness")
    assert "the supervisor failed: PermissionError" in " ".join(record["notes"])
    assert summary["terminal"] == 2 and read_json(folder / PROGRESS_FILE)["errors"]


def test_a_stop_still_works_after_the_cost_limit_tripped(tmp_path, source, monkeypatch):
    import threading
    import time

    from src.benchmark import runner
    from src.harness.records import RunRecord
    from src.harness.supervisor import record_from_spec

    calls = []
    order = threading.Lock()
    second_started = threading.Event()

    def fake_supervise(spec, cwd=None, env=None, cancel=None):
        with order:
            calls.append(spec.run_id)
            first = len(calls) == 1
        if not first:
            second_started.set()
        run_dir = Path(spec.run_dir)
        run_dir.mkdir(parents=True)
        record = record_from_spec(spec)
        if first:  # the first run is expensive and ends as soon as the second is in flight
            second_started.wait(15)  # on a slow machine it must not end before the second was admitted
            ledger_dispatch(run_dir / "usage.jsonl", "a", 1.0)
            ledger_response(run_dir / "usage.jsonl", "a", 1, 1, 1.0)
            record.status = record.verdict = "PASS"
        else:               # the second is in flight until someone cancels it
            record.status = "cancelled" if cancel.wait(30) else "AGENT_ERROR"
        record.save(run_dir)
        return record

    monkeypatch.setattr(runner, "supervise", fake_supervise)
    folder = tmp_path / "exp"
    result = {}
    thread = threading.Thread(target=lambda: result.update(
        bench(folder, source, approaches=["playwright_baseline"], scenarios=["SP-03"], repeats=2, concurrency=2, max_cost_usd=0.5)))
    thread.start()
    deadline = time.monotonic() + 20
    while len(calls) < 2 or RunRecord.load(folder / calls[0]) is None:
        assert time.monotonic() < deadline, (calls, result, [p.name for p in folder.iterdir()] if folder.exists() else None)
        time.sleep(0.05)
    time.sleep(1.2)  # the loop has seen the cost by now: no third run
    (folder / "STOP").write_text("now")
    thread.join(timeout=10)
    assert not thread.is_alive() and len(calls) == 2
    assert result["status"] == "stopped" and read_json(folder / calls[1] / RUN_FILE)["status"] == "cancelled"


def test_a_stop_written_while_the_runner_starts_is_honoured(tmp_path, source):
    import time

    folder = tmp_path / "exp"
    folder.mkdir()
    began = time.time() - 5            # this start began five seconds ago ...
    (folder / "STOP").write_text("x")  # ... and the stop came after that
    summary = bench(folder, source, approaches=["playwright_baseline"], scenarios=["SP-03"], repeats=1, started_at=began)
    assert summary["status"] == "stopped" and started(folder) == [] and not (folder / "STOP").exists()
    # a STOP left from before the next start is stale and does not stop it
    (folder / "STOP").write_text("x")
    assert bench(folder, source, started_at=time.time() + 1)["status"] == "complete"


def test_the_tag_comparison_ignores_line_endings(tmp_path):
    """A Windows checkout has CRLF line ends; the tag holds LF."""
    import subprocess

    def git(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=tmp_path,
                       check=True, capture_output=True)

    for name in mf.FROZEN_FILES:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_bytes((ROOT / name).read_bytes())
    git("init", "-q")
    git("add", ".")
    git("commit", "-q", "-m", "freeze")
    git("tag", mf.AGENT_TAG)
    assert mf.git_info(tmp_path) | {"commit": None} == {"commit": None, "clean": True, "agent_matches_tag": True, "tag": mf.AGENT_TAG}

    git("config", "core.autocrlf", "true")
    for name in mf.FROZEN_FILES:
        (tmp_path / name).write_bytes((tmp_path / name).read_bytes().replace(b"\n", b"\r\n"))
    assert mf.observer_hash(tmp_path) == mf.observer_hash(ROOT)
    assert mf.git_info(tmp_path)["agent_matches_tag"] is True

    (tmp_path / mf.OBSERVER_FILE).write_text("// changed\n")
    assert mf.git_info(tmp_path)["agent_matches_tag"] is False
