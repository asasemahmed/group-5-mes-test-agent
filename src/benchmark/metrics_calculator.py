"""Benchmark metrics (design section 6.8).

Denominators always come from the manifest's planned runs, never from fixed numbers.
A metric whose denominator is empty has no value (None, shown as "n/a").

Time: the published duration of a run is act + judge, the work its approach needs to
produce a verdict. It is computed over completed runs (PASS or FAIL). Runs that did not
complete are counted and their durations, censored where they were killed, are reported
separately (settles review point "time of a killed run", design section 16).
"""

import statistics

from src.benchmark.scoring import CLASSES, DETECTED, FALSE_ALARM, NOT_COMPLETED, UNCONFIRMED, classify


def _percent(part: int, total: int) -> float | None:
    return round(100.0 * part / total, 2) if total else None


def test_completion_rate(completed: int, total: int) -> float | None:
    return _percent(completed, total)


def defect_detection_recall(detected: int, injected: int) -> float | None:
    return _percent(detected, injected)


def defect_report_precision(confirmed: int, reported: int) -> float | None:
    return _percent(confirmed, reported)


def false_positive_rate(false_alarms: int, valid_behaviours: int) -> float | None:
    return _percent(false_alarms, valid_behaviours)


def _stats(values: list[float]) -> dict:
    if not values:
        return {"n": 0, "mean": None, "stdev": None, "median": None}
    return {"n": len(values), "mean": round(statistics.fmean(values), 3),
            "stdev": round(statistics.stdev(values), 3) if len(values) > 1 else None,
            "median": round(statistics.median(values), 3)}


def published_duration(record: dict) -> float:
    phases = (record.get("timing") or {}).get("phases", {})
    return round(phases.get("act", 0.0) + phases.get("judge", 0.0), 4)


def _summarise_approach(planned: list[dict], records: dict[str, dict], interventions: list[dict], approach: str) -> dict:
    cells = [p for p in planned if p["approach"] == approach]
    terminal = [records[c["run_id"]] for c in cells if c["run_id"] in records and records[c["run_id"]].get("status") in
                ("PASS", "FAIL", "INCONCLUSIVE", "AGENT_ERROR")]
    cancelled = sum(1 for c in cells if records.get(c["run_id"], {}).get("status") == "cancelled")
    classes = {name: 0 for name in CLASSES}
    for record in terminal:
        classes[classify(record)] += 1

    planned_defect = sum(1 for c in cells if c["defect_state"] == "defect")
    planned_clean = sum(1 for c in cells if c["defect_state"] == "clean")
    completed = [r for r in terminal if r["status"] in ("PASS", "FAIL")]
    failed = classes[DETECTED] + classes[UNCONFIRMED] + classes[FALSE_ALARM]
    not_completed = [r for r in terminal if classify(r) == NOT_COMPLETED]

    known_costs = [r["usage"]["cost_usd"] for r in terminal if (r.get("usage") or {}).get("cost_usd") is not None]
    uses_model = any((r.get("usage") or {}).get("calls") for r in terminal)  # the baseline has no cost at all
    unknown_cost_runs = sum(1 for r in terminal if (r.get("usage") or {}).get("calls") and r["usage"].get("cost_usd") is None)
    tokens = [(r.get("usage") or {}).get("tokens_in", 0) + (r.get("usage") or {}).get("tokens_out", 0) for r in terminal]

    return {
        "planned": len(cells), "planned_clean": planned_clean, "planned_defect": planned_defect,
        "terminal": len(terminal), "cancelled": cancelled, "pending": len(cells) - len(terminal),
        "classes": classes,
        "TCR": test_completion_rate(len(completed), len(cells)),
        "DDR": defect_detection_recall(classes[DETECTED], planned_defect),
        "DRP": defect_report_precision(classes[DETECTED], failed),
        "FPR": false_positive_rate(classes[FALSE_ALARM], planned_clean),
        "time_s": _stats([published_duration(r) for r in completed]),
        "time_not_completed_s": {**_stats([published_duration(r) for r in not_completed]),
                                 "censored": sum(1 for r in not_completed if (r.get("timing") or {}).get("censored"))},
        "end_to_end_s": _stats([(r.get("timing") or {}).get("end_to_end", 0.0) for r in terminal]),
        "cost_usd": {"mean": round(statistics.fmean(known_costs), 6) if known_costs and uses_model else None,
                     "total_known": round(sum(known_costs), 6), "runs_with_unknown_cost": unknown_cost_runs,
                     "budget_total": round(sum((r.get("usage") or {}).get("budget_usd", 0.0) for r in terminal), 6)},
        "tokens_per_run": _stats([float(t) for t in tokens]) if any(tokens) else _stats([]),
        "interventions": sum(1 for i in interventions if i.get("approach") == approach),
    }


def summarise(manifest: dict, records: list[dict], interventions: list[dict]) -> dict:
    planned = manifest["planned_runs"]
    by_run = {r["run_id"]: r for r in records if r.get("experiment_id") == manifest["experiment_id"]}
    approaches = list(dict.fromkeys(p["approach"] for p in planned))
    per_approach = {a: _summarise_approach(planned, by_run, interventions, a) for a in approaches}
    pending = sum(a["pending"] for a in per_approach.values())
    return {
        "experiment_id": manifest["experiment_id"],
        "partial": pending > 0,
        "planned": len(planned), "pending": pending,
        "terminal": sum(a["terminal"] for a in per_approach.values()),
        "cancelled": sum(a["cancelled"] for a in per_approach.values()),
        "approaches": per_approach,
        "interventions": {"total": len(interventions),
                          "unattributed": sum(1 for i in interventions if not i.get("approach"))},
    }
