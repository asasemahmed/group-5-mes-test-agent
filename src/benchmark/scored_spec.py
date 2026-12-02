"""The published experiment's fixed settings: data/scored_experiment.yaml (design section 6.8)."""

from pathlib import Path

import yaml

from src.config import ROOT

SPEC_PATH = ROOT / "data" / "scored_experiment.yaml"


def load(path: Path = SPEC_PATH) -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def plan_cells(spec: dict) -> dict:
    """The parts of a plan a scored experiment must match exactly."""
    return {"model": spec["model"], "observation_mode": spec["observation_mode"],
            "temperature": float(spec["temperature"]),
            "approaches": sorted(spec["approaches"]), "scenarios": sorted(spec["scenarios"]),
            "states": sorted(spec["states"]), "repeats": int(spec["repeats"]),
            "step_retries": {a: int(v["step_retries"]) for a, v in spec["approaches"].items()},
            "limits": dict(spec["limits"])}


def mismatches(plan: dict, spec: dict) -> list[str]:
    """What a plan (same keys as plan_cells) changes compared to the scored specification."""
    expected = plan_cells(spec)
    return [f"{key}: {plan.get(key)!r} instead of {value!r}" for key, value in expected.items() if plan.get(key) != value]
