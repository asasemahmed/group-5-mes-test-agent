from src.harness.secret_scan import scan
from src.harness.spec import RunSpec
from src.harness.supervisor import supervise
from src.config import ROOT

CANARY = "sk-or-v1-canary-5f1e2d3c4b5a69788796a5b4c3d2e1f0"


def test_the_scan_reports_a_log_and_skips_only_the_env_file(tmp_path):
    (tmp_path / ".env").write_text(f"OPENROUTER_API_KEY={CANARY}\n")
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "worker.log").write_text(f"request failed with key {CANARY}\n")
    (tmp_path / "clean.txt").write_text("nothing here")
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "cache").write_text(CANARY)

    assert scan([tmp_path], CANARY, allowed_file=tmp_path / ".env") == [tmp_path / "logs" / "worker.log"]


def test_an_offline_run_leaves_the_key_nowhere(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", CANARY)  # inherited by the worker process
    run_dir = tmp_path / "run"
    record = supervise(RunSpec(run_id="canary", scenario_id="SP-03", approach="agent_with_verification",
                               defect_state="clean", run_dir=str(run_dir),
                               fake_llm=str(ROOT / "tests" / "fixtures" / "fake_llm" / "SP-03.json")))
    assert record.status == "PASS"
    assert scan([run_dir], CANARY, allowed_file=None) == []
