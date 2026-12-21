"""The live session must not change the experiment: its prompt and observer stay as published."""

import json

from src.benchmark.manifest import observer_hash, prompt_hash
from src.config import ROOT


def test_the_experiments_prompt_and_observer_are_unchanged():
    published = json.loads((ROOT / "docs" / "results" / "experiment_01" / "experiment.json").read_text(encoding="utf-8"))
    assert (prompt_hash(ROOT), observer_hash(ROOT)) == (published["prompt_hash"], published["observer_hash"])
