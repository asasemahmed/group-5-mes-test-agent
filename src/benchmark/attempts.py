"""The log of scored attempts: reports/scored/attempts.jsonl (design section 6.8).

Every --scored start writes a "start" line before any run begins and an "end" line when
it finishes. An attempt whose runner was killed has only a start line; its numbers are
then read from its folder (settles review point "attempts log", design section 16).
Only scored attempts are logged here; development and offline runs never are.
"""

from pathlib import Path

from src.harness.records import RunRecord, append_jsonl, read_jsonl, utc_now


def log_path(scored_root: Path) -> Path:
    return Path(scored_root) / "attempts.jsonl"


def start_attempt(scored_root: Path, folder: Path, planned: int) -> None:
    append_jsonl(log_path(scored_root), {"event": "start", "folder": Path(folder).name, "started_at": utc_now(), "planned": planned})


def end_attempt(scored_root: Path, folder: Path, outcome: str, started_runs: int, interventions: int) -> None:
    append_jsonl(log_path(scored_root), {"event": "end", "folder": Path(folder).name, "ended_at": utc_now(),
                                         "outcome": outcome, "started_runs": started_runs, "interventions": interventions})


def started_runs_in(folder: Path) -> int:
    """Planned runs that were started at least once (a run set aside as .cancelled-N counts with its run id)."""
    if not Path(folder).is_dir():
        return 0
    return len({p.name.split(".")[0] for p in Path(folder).iterdir() if p.is_dir() and (p / "worker.json").exists()})


def summarise_attempts(scored_root: Path) -> dict:
    """Number of scored attempts and, for each, its outcome, interventions and started/planned runs."""
    scored_root = Path(scored_root)
    attempts: dict[str, dict] = {}
    for line in read_jsonl(log_path(scored_root)):
        entry = attempts.setdefault(line["folder"], {"folder": line["folder"]})
        entry.update({k: v for k, v in line.items() if k not in ("event", "folder")})
    for entry in attempts.values():
        if "outcome" not in entry:  # the runner died before it could write its end line
            folder = scored_root / entry["folder"]
            entry["outcome"] = "interrupted"
            entry["started_runs"] = started_runs_in(folder)
            entry["interventions"] = len(read_jsonl(folder / "interventions.jsonl"))
    rows = sorted(attempts.values(), key=lambda e: e.get("started_at", ""))
    return {"attempts": len(rows), "eligible": sum(1 for r in rows if r["outcome"] == "eligible"), "list": rows}


def load_records(folder: Path) -> list[dict]:
    """All run records directly under an experiment folder."""
    records = []
    for run_dir in sorted(p for p in Path(folder).iterdir() if p.is_dir()):
        record = RunRecord.load(run_dir)
        if record is not None:
            records.append(record.to_dict())
    return records
