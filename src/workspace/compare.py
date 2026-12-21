"""Are two sets of run records the same, apart from ids, folder names and times?

    python -m src.workspace.compare <before> <after>

Used once around the work on the live workspace: the offline benchmark and three single runs
were recorded before it and again after it, and every record must be the same in this normal
form. Both arguments are folders with run folders in them (an experiment, or any folder).
"""

import argparse
import json
import sys
from pathlib import Path

from src.benchmark.scoring import classify
from src.harness.records import RUN_FILE


def _without_time(value):
    if isinstance(value, dict):
        return {key: _without_time(item) for key, item in value.items() if key != "time"}
    return [_without_time(item) for item in value] if isinstance(value, list) else value


def normal(record: dict) -> dict:
    """What a run found, without anything that differs from one run to the next."""
    return {"status": record.get("status"), "class": classify(record), "claim": record.get("claim"), "error_kind": record.get("error_kind"),
            "notes": record.get("notes"), "steps": record.get("steps"), "evidence": _without_time(record.get("evidence"))}


def runs(folder: Path) -> dict[tuple, dict]:
    """The records below `folder`, by (scenario, approach, defect state, repeat)."""
    found = {}
    for path in sorted(folder.glob(f"*/{RUN_FILE}")):
        record = json.loads(path.read_text(encoding="utf-8"))
        name = tuple(record.get(key) for key in ("scenario_id", "approach", "defect_state", "repeat"))
        if name in found:
            raise ValueError(f"two runs of {name} in {folder}")
        found[name] = normal(record)
    return found


def compare(before: Path, after: Path) -> tuple[int, list[str]]:
    """(number of runs compared, every difference as a sentence)."""
    old, new = runs(before), runs(after)
    wrong = [f"{name}: only in {'before' if name in old else 'after'}" for name in sorted(old.keys() ^ new.keys(), key=str)]
    both = sorted(old.keys() & new.keys(), key=str)
    for name in both:
        wrong += [f"{name}: {key} was {old[name][key]!r}, is {new[name][key]!r}" for key in old[name] if old[name][key] != new[name][key]]
    return len(both), wrong


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.workspace.compare", description="Compare two sets of run records.")
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    args = parser.parse_args(argv)
    count, wrong = compare(args.before, args.after)
    print("\n".join([*wrong, f"{count} runs compared, {len(wrong)} differences"]))
    return 0 if count and not wrong else 1


if __name__ == "__main__":
    sys.exit(main())
