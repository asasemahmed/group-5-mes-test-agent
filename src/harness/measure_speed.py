"""Measure the speed targets that need no model, on this computer (design section 7).

Usage:  python -m src.harness.measure_speed [--output reports/speed/speed.json]

1. Mini MES pages: `/inventory` and `/issue` over real HTTP (see measure_pages).
2. Run start-up and a whole baseline run: an offline benchmark of the 30 scripted baseline
   runs, one at a time, in a new folder under reports/speed/.
Takes about a minute and is free. The result is printed and saved with operating system,
concurrency and the statistic used. The two targets that need the real model (agent run, full
benchmark) are measured by the scored experiment itself.
"""

import argparse
import json
import statistics
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from src.config import ROOT
from src.harness.measure_pages import TARGET_MS, measure_pages
from src.harness.records import RUN_FILE, read_json

FAKE_DIR = ROOT / "tests" / "fixtures" / "fake_llm"
TARGET_STARTUP_S, TARGET_BASELINE_S = 3.0, 5.0


def measure_runs(folder: Path, scenarios: str | None = None, repeats: int | None = None) -> dict:
    """Run the scripted baseline offline, one run at a time, and read the times from the run records."""
    command = [sys.executable, "-m", "src.benchmark.runner", "--output-dir", str(folder), "--fake-llm", str(FAKE_DIR),
               "--approaches", "playwright_baseline", "--concurrency", "1"]
    command += ["--scenarios", scenarios] if scenarios else []
    command += ["--repeats", str(repeats)] if repeats else []
    done = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    if done.returncode != 0:
        raise RuntimeError(f"the offline benchmark did not complete:\n{done.stdout}\n{done.stderr}")
    timings = [read_json(path)["timing"] for path in sorted(folder.glob(f"*/{RUN_FILE}"))]
    startup = [t["phases"]["startup"] for t in timings]
    whole = [t["end_to_end"] for t in timings]
    return {"runs": len(timings), "concurrency": 1, "statistic": "median",
            "startup_s": round(statistics.median(startup), 3), "startup_max_s": round(max(startup), 3),
            "startup_target_s": TARGET_STARTUP_S,
            "baseline_end_to_end_s": round(statistics.median(whole), 3), "baseline_max_s": round(max(whole), 3),
            "baseline_target_s": TARGET_BASELINE_S}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Measure the speed targets that need no model.")
    parser.add_argument("--output", type=Path, default=ROOT / "reports" / "speed" / "speed.json")
    parser.add_argument("--scenarios", help=argparse.SUPPRESS)       # tests only: a smaller plan
    parser.add_argument("--repeats", type=int, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    result = measure_pages()
    for page in result["pages"]:
        print(f"page {page['page']:<11} median {page['median_ms']:.1f} ms (target under {TARGET_MS:.0f} ms)")
    folder = args.output.resolve().parent / f"runs-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    runs = measure_runs(folder, args.scenarios, args.repeats)
    print(f"run start-up     median {runs['startup_s']:.2f} s over {runs['runs']} runs (target under {TARGET_STARTUP_S:.0f} s)")
    print(f"baseline run     median {runs['baseline_end_to_end_s']:.2f} s end to end (target under {TARGET_BASELINE_S:.0f} s)")
    met = (result["target_met"] and runs["startup_s"] < TARGET_STARTUP_S
           and runs["baseline_end_to_end_s"] < TARGET_BASELINE_S)
    result = result | {"runs": runs, "target_met": met}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"all three targets {'met' if met else 'NOT met'}; saved to {args.output}")
    return 0 if met else 1


if __name__ == "__main__":
    sys.exit(main())
