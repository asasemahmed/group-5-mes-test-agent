"""Where the time of a live session went, per step and per turn (design 9.3).

    python -m src.workspace.timing reports/sessions/<session>

`first` is the time until the first piece of the model's answer, `model` until the full answer,
`browser` the click or the typing itself, `shown` the pauses made so that people can follow.
"""

import argparse
import json
import statistics
import sys
from pathlib import Path


def load(folder: Path) -> list[dict]:
    """The records of all turns that ended, in order."""
    turns = []
    for path in folder.glob("turns/*/turn.json"):
        try:
            turns.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            print(f"not readable: {path}", file=sys.stderr)
    return sorted(turns, key=lambda turn: turn["turn"])


def _line(name: str, *times_ms) -> str:
    return f"{name:<30}" + "".join(f"{(ms or 0) / 1000:>9.2f}" for ms in times_ms)


def report(turns: list[dict]) -> str:
    lines = [f"{'seconds':<30}" + "".join(f"{name:>9}" for name in ("first", "model", "browser", "shown", "all"))]
    steps = [step for turn in turns for step in turn["steps"]]
    for turn in turns:
        lines += ["", f"turn {turn['turn']} ({turn['source']}, {turn['pace']}, {turn['status']}): {turn['text'].splitlines()[0][:60]}"]
        lines += [_line(f"  step {s['step']}", s["first_ms"], s["model_ms"], s["browser_ms"], s["shown_ms"]) for s in turn["steps"]]
        ms = turn["ms"]
        lines.append(_line("  together", sum(s["first_ms"] for s in turn["steps"]), ms["model"], ms["browser"], ms["shown"], ms["total"]))
    if steps:
        lines += ["", f"median model time per step: {statistics.median(s['model_ms'] for s in steps) / 1000:.2f} s",
                  f"longest pause for the audience in one step: {max(s['shown_ms'] for s in steps) / 1000:.2f} s"]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.workspace.timing", description="Where the time of a live session went.")
    parser.add_argument("folder", type=Path, help="reports/sessions/<session>")
    turns = load(parser.parse_args(argv).folder)
    if not turns:
        print("no finished turn in this folder", file=sys.stderr)
        return 1
    print(report(turns))
    return 0


if __name__ == "__main__":
    sys.exit(main())
