"""Live check with the real model, development scenarios only (plan step 5.7).

Not part of the normal test run. Needs OPENROUTER_API_KEY in .env and costs about a cent:
    python -m pytest -m live
"""

import pytest

from src.config import load_settings
from src.harness.spec import RunSpec
from src.harness.supervisor import supervise

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(not load_settings().openrouter_api_key, reason="needs OPENROUTER_API_KEY"),
]


@pytest.mark.parametrize("scenario_id", ["DEV-01", "DEV-02", "DEV-03"])
def test_a_clean_development_run_completes(tmp_path, scenario_id):
    record = supervise(RunSpec(run_id=f"live-{scenario_id}", scenario_id=scenario_id, scenario_set="dev",
                               approach="agent_with_verification", defect_state="clean", run_dir=str(tmp_path / scenario_id)))
    assert record.status in ("PASS", "FAIL"), (record.error_kind, record.notes)
    assert record.usage["calls"] > 0
