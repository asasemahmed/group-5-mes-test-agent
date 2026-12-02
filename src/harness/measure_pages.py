"""Measure how fast the mini MES answers its two main pages (design section 7).

Usage:  python -m src.harness.measure_pages [--output reports/speed/pages.json]

Starts one mini MES on this computer and asks for `/inventory` and `/issue` over real HTTP:
5 warm-up requests, then 50 timed ones per page, one at a time. The result is printed and
saved with operating system, concurrency and the statistic used. Free: no model is involved.
"""

import argparse
import json
import platform
import statistics
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

from src.config import ROOT
from src.harness.mes_instance import MesInstance

PAGES = ("/inventory", "/issue")
WARM_UP, REQUESTS = 5, 50
TARGET_MS = 50.0


def measure(base_url: str, page: str, warm_up: int, requests: int) -> dict:
    """Median and spread of `requests` timed GETs, in milliseconds."""
    times = []
    with httpx.Client(base_url=base_url, timeout=10) as client:
        for index in range(warm_up + requests):
            started = time.perf_counter()
            response = client.get(page)
            elapsed = (time.perf_counter() - started) * 1000
            response.raise_for_status()
            if index >= warm_up:
                times.append(elapsed)
    ordered = sorted(times)
    return {"page": page, "requests": requests, "warm_up": warm_up,
            "median_ms": round(statistics.median(times), 2), "mean_ms": round(statistics.fmean(times), 2),
            "p95_ms": round(ordered[max(0, round(0.95 * len(ordered)) - 1)], 2),
            "max_ms": round(ordered[-1], 2)}


def measure_pages(pages=PAGES) -> dict:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        with MesInstance(folder, run_id="measure-pages") as mes:
            results = [measure(mes.base_url, page, WARM_UP, REQUESTS) for page in pages]
    return {"measured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "operating_system": f"{platform.system()} {platform.release()} ({platform.machine()})",
            "python": platform.python_version(), "concurrency": 1, "statistic": "median",
            "target_ms": TARGET_MS, "pages": results,
            "target_met": all(r["median_ms"] < TARGET_MS for r in results)}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Measure the response time of the mini MES pages.")
    parser.add_argument("--output", type=Path, default=ROOT / "reports" / "speed" / "pages.json")
    args = parser.parse_args(argv)
    result = measure_pages()
    for page in result["pages"]:
        print(f"{page['page']:<12} median {page['median_ms']:.1f} ms, p95 {page['p95_ms']:.1f} ms, "
              f"max {page['max_ms']:.1f} ms over {page['requests']} requests")
    print(f"target: median under {TARGET_MS:.0f} ms -> {'met' if result['target_met'] else 'NOT met'}")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"saved to {args.output}")
    return 0 if result["target_met"] else 1


if __name__ == "__main__":
    sys.exit(main())
