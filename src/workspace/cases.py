"""The ready cases of the workspace (data/workspace/cases.yaml)."""

from functools import lru_cache

import yaml

from src.config import ROOT
from src.workspace.setup import merged, validate

CASES_PATH = ROOT / "data" / "workspace" / "cases.yaml"
DEFAULT_CASE = "C2"


@lru_cache(maxsize=1)
def load_cases() -> dict[str, dict]:
    """Case id -> {"id", "title", "brief", "about", "setup"}; the setup is checked and complete."""
    cases = {}
    for entry in yaml.safe_load(CASES_PATH.read_text(encoding="utf-8")):
        if set(entry) != {"id", "title", "brief", "about", "setup"}:
            raise ValueError(f"{entry.get('id')}: a case has the fields id, title, brief, about and setup")
        cases[entry["id"]] = entry | {"setup": merged(validate(entry["setup"]))}
    return cases


def title_for(case_id: str | None, setup: dict) -> str:
    """The case's title only if the merged setup is exactly that case; else it is a custom test."""
    case = load_cases().get(case_id or "")
    if case is None:
        return "Custom"
    return case["title"] if case["setup"] == setup else f"Custom (from {case['title']})"
