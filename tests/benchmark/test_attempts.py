from src.benchmark.attempts import end_attempt, start_attempt, summarise_attempts
from src.harness.records import append_jsonl


def test_a_stopped_attempt_then_an_eligible_one(tmp_path):
    first, second = tmp_path / "20261205-100000", tmp_path / "20261205-120000"
    first.mkdir(), second.mkdir()
    start_attempt(tmp_path, first, planned=90)
    end_attempt(tmp_path, first, "stopped", started_runs=40, interventions=1)
    start_attempt(tmp_path, second, planned=90)
    end_attempt(tmp_path, second, "eligible", started_runs=90, interventions=0)

    summary = summarise_attempts(tmp_path)
    assert (summary["attempts"], summary["eligible"]) == (2, 1)
    assert [(a["outcome"], a["started_runs"], a["planned"], a["interventions"]) for a in summary["list"]] == \
        [("stopped", 40, 90, 1), ("eligible", 90, 90, 0)]


def test_an_attempt_whose_runner_died_is_read_from_its_folder(tmp_path):
    folder = tmp_path / "20261205-100000"
    for i in range(3):
        (folder / f"run-{i}").mkdir(parents=True)
        (folder / f"run-{i}" / "worker.json").write_text("{}")
    append_jsonl(folder / "interventions.jsonl", {"text": "restarted"})
    start_attempt(tmp_path, folder, planned=90)  # no end line

    [attempt] = summarise_attempts(tmp_path)["list"]
    assert (attempt["outcome"], attempt["started_runs"], attempt["interventions"]) == ("interrupted", 3, 1)


def test_no_attempts_yet(tmp_path):
    assert summarise_attempts(tmp_path) == {"attempts": 0, "eligible": 0, "list": []}


def test_a_run_that_was_started_twice_counts_once(tmp_path):
    from src.benchmark.attempts import started_runs_in
    for name in ("SP-01-pure_agent-clean-r1", "SP-01-pure_agent-clean-r1.cancelled-1", "SP-03-pure_agent-clean-r1"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "worker.json").write_text("{}")
    (tmp_path / "snapshot").mkdir()
    assert started_runs_in(tmp_path) == 2
