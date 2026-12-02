import json

from src.harness import measure_pages as mp


def test_pages_are_measured_over_real_http_and_saved(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(mp, "WARM_UP", 1)
    monkeypatch.setattr(mp, "REQUESTS", 4)
    output = tmp_path / "speed" / "pages.json"
    code = mp.main(["--output", str(output)])
    saved = json.loads(output.read_text())
    assert [p["page"] for p in saved["pages"]] == ["/inventory", "/issue"]
    assert all(p["requests"] == 4 and 0 < p["median_ms"] <= p["max_ms"] for p in saved["pages"])
    assert saved["concurrency"] == 1 and saved["statistic"] == "median" and saved["operating_system"]
    assert code == (0 if saved["target_met"] else 1)
    assert "median" in capsys.readouterr().out
