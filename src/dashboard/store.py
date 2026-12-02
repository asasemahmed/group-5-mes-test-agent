"""Read side of the dashboard: everything comes from the files under reports/ (design 6.9).

Paths in URLs are relative to the reports folder. Anything that resolves outside it is
refused, so the dashboard can never serve other files of the machine.
"""

import csv
import json
from pathlib import Path

from filelock import FileLock, Timeout

from src.benchmark.lock import LOCK_FILE
from src.benchmark.manifest import MANIFEST_FILE
from src.harness.records import RUN_FILE, TRACE_FILE, VERDICTS, read_jsonl

PROGRESS_FILE = "progress.json"
SUMMARY_FILE = "summary.json"
RESULTS_FILE = "results.csv"
SCREENSHOTS = "screenshots"
FILE_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png"}


class OutsideReports(ValueError):
    pass


def _read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


class Store:
    def __init__(self, reports_dir: Path):
        self.root = Path(reports_dir).resolve()

    # ---- paths ------------------------------------------------------------------------------

    def resolve(self, relative: str) -> Path:
        """A path below the reports folder, or OutsideReports."""
        if not relative or "\x00" in relative or Path(relative).is_absolute() or "\\" in relative:
            raise OutsideReports(relative)
        path = (self.root / relative).resolve()
        if path != self.root and not path.is_relative_to(self.root):
            raise OutsideReports(relative)
        return path

    def relative(self, path: Path) -> str:
        return Path(path).resolve().relative_to(self.root).as_posix()

    def file(self, relative: str) -> tuple[Path, str] | None:
        """A screenshot under reports/, with its media type; nothing else is served."""
        path = self.resolve(relative)
        kind = FILE_TYPES.get(path.suffix.lower())
        return (path, kind) if kind and path.is_file() else None

    # ---- single runs ------------------------------------------------------------------------

    def run(self, relative: str) -> dict | None:
        """Status, verdict, attempts and the latest screenshot of one run folder."""
        folder = self.resolve(relative)
        record = _read_json(folder / RUN_FILE)
        if record is None:
            return None
        trace = [entry | {"screenshot": Path(entry["screenshot"]).name if entry.get("screenshot") else None}
                 for entry in read_jsonl(folder / TRACE_FILE)]
        shots = sorted(p.name for p in (folder / SCREENSHOTS).glob("*.jpg")) if (folder / SCREENSHOTS).is_dir() else []
        progress = record.get("progress") or {}
        return {
            "path": relative, "run_id": record.get("run_id"), "experiment_id": record.get("experiment_id"),
            "scenario_id": record.get("scenario_id"), "approach": record.get("approach"),
            "defect_state": record.get("defect_state"), "status": record.get("status"),
            "phase": progress.get("phase"), "verdict": record.get("verdict"), "judge": record.get("judge"),
            "claim": record.get("claim"), "model_verdict": record.get("model_verdict"),
            "oracle_verdict": record.get("oracle_verdict"), "error_kind": record.get("error_kind"),
            "evidence": record.get("evidence"), "steps": record.get("steps"), "attempts": len(trace),
            "latest_screenshot": shots[-1] if shots else None,
            "screenshot_url": f"/files/{relative}/{SCREENSHOTS}/{shots[-1]}" if shots else None,
            "trace": trace, "timing": record.get("timing") or {}, "usage": record.get("usage") or {},
            "notes": record.get("notes") or [], "started_at": record.get("started_at"),
            "finished_at": record.get("finished_at"),
            "finished": progress.get("phase") == "done" or record.get("status") is not None,
        }

    def single_runs(self, limit: int = 15) -> list[dict]:
        folder = self.root / "adhoc"
        rows = []
        for path in folder.iterdir() if folder.is_dir() else []:
            record = _read_json(path / RUN_FILE)
            if record:
                rows.append({"path": self.relative(path), "run_id": record.get("run_id"),
                             "scenario_id": record.get("scenario_id"), "approach": record.get("approach"),
                             "defect_state": record.get("defect_state"),
                             "status": record.get("status") or (record.get("progress") or {}).get("phase"),
                             "started_at": record.get("started_at") or ""})
        return sorted(rows, key=lambda r: r["started_at"], reverse=True)[:limit]

    # ---- experiments ------------------------------------------------------------------------

    @staticmethod
    def runner_active(folder: Path) -> bool:
        """True while a runner holds the folder's lock."""
        if not (folder / LOCK_FILE).exists():
            return False
        lock = FileLock(str(folder / LOCK_FILE))
        try:
            lock.acquire(timeout=0)
        except Timeout:
            return True
        lock.release()
        return False

    def experiment(self, relative: str) -> dict | None:
        folder = self.resolve(relative)
        manifest = _read_json(folder / MANIFEST_FILE)
        if manifest is None:
            return None
        progress = _read_json(folder / PROGRESS_FILE) or {}
        summary = _read_json(folder / SUMMARY_FILE)
        active = self.runner_active(folder)
        status = progress.get("status") or "starting"
        if status == "running" and not active:
            status = "interrupted"  # the runner died; the next start will clean up and resume
        planned = len(manifest.get("planned_runs", []))
        terminal = sum(1 for cell in manifest.get("planned_runs", [])
                       if (_read_json(folder / cell["run_id"] / RUN_FILE) or {}).get("status") in VERDICTS)
        rows = []
        if (folder / RESULTS_FILE).exists():
            with open(folder / RESULTS_FILE, encoding="utf-8", newline="") as handle:
                rows = list(csv.DictReader(handle))
        return {"path": relative, "experiment_id": manifest.get("experiment_id"), "mode": manifest.get("mode"),
                "scored": manifest.get("scored"), "model": manifest.get("model"), "created_at": manifest.get("created_at"),
                "status": status, "active": active, "planned": planned, "terminal": terminal,
                "pending": planned - terminal, "running": progress.get("running", []),
                "summary": summary, "rows": rows}

    def experiments(self, limit: int = 15) -> list[dict]:
        found = []
        for manifest in list(self.root.glob(f"*/{MANIFEST_FILE}")) + list(self.root.glob(f"*/*/{MANIFEST_FILE}")):
            data = _read_json(manifest) or {}
            summary = _read_json(manifest.parent / SUMMARY_FILE) or {}
            progress = _read_json(manifest.parent / PROGRESS_FILE) or {}
            found.append({"path": self.relative(manifest.parent), "experiment_id": data.get("experiment_id"),
                          "mode": data.get("mode"), "created_at": data.get("created_at") or "",
                          "planned": len(data.get("planned_runs", [])), "terminal": summary.get("terminal"),
                          "status": progress.get("status"),
                          "eligible": (summary.get("eligibility") or {}).get("eligible")})
        return sorted(found, key=lambda e: e["created_at"], reverse=True)[:limit]
