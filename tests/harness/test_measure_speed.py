import json

from src.harness import measure_pages as mp
from src.harness import measure_speed as ms


def test_pages_and_baseline_runs_are_measured_and_saved(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(mp, "WARM_UP", 1)
    monkeypatch.setattr(mp, "REQUESTS", 4)
    output = tmp_path / "speed" / "speed.json"
    code = ms.main(["--output", str(output), "--scenarios", "SP-02", "--repeats", "1"])
    saved = json.loads(output.read_text())
    runs = saved["runs"]
    assert runs["runs"] == 2 and runs["concurrency"] == 1                   # clean and defect, one at a time
    assert 0 < runs["startup_s"] <= runs["startup_max_s"] < runs["baseline_max_s"]
    assert 0 < runs["baseline_end_to_end_s"] <= runs["baseline_max_s"]
    assert [p["page"] for p in saved["pages"]] == ["/inventory", "/issue"] and saved["operating_system"]
    assert code == (0 if saved["target_met"] else 1)
    assert len(list((tmp_path / "speed").glob("runs-*/*/run.json"))) == 2   # the runs are kept next to the result
    assert "run start-up" in capsys.readouterr().out
