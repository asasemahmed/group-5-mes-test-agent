"""Read side of the dashboard: everything comes from the files under reports/ (design 6.9).

Paths in URLs are relative to the reports folder. Anything that resolves outside it is
refused, so the dashboard can never serve other files of the machine. Files may be half
written, hand-edited or from another tool: whatever cannot be read is shown as missing,
never as a server error.
"""

import csv
import json
from pathlib import Path, PureWindowsPath

from src.agent.presenter import EVENTS_FILE, FRAME_FILE, LIVE_DIR
from src.benchmark.manifest import MANIFEST_FILE
from src.harness.proctree import is_same_process
from src.harness.records import RUN_FILE, STATUS_CANCELLED, TRACE_FILE, VERDICTS, read_jsonl
from src.harness.spec import APPROACHES, SPEC_FILE

PROGRESS_FILE = "progress.json"
SUMMARY_FILE = "summary.json"
RESULTS_FILE = "results.csv"
JOB_LOG_FILE = "dashboard_job.log"
SCREENSHOTS = "screenshots"
FILE_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png"}
MAX_PATH_CHARS, MAX_SEGMENT_CHARS = 1000, 200
FORBIDDEN_CHARS = set('\\<>:"|?*') | {chr(c) for c in range(32)}  # not possible in a Windows file name
DEMO_NOTE = "demo: the run was slowed down and shown live"             # what the worker writes for every demo run
DEMO_KINDS = {"recorded": " (replay of a recorded run)", "scripted": " (scripted answers)", "script": " (a script)"}
RESUMABLE = ("stopped", "stopped_cost", "interrupted", "failed")


class OutsideReports(ValueError):
    pass


def _read_json(path: Path) -> dict | None:
    """A JSON object, or None for anything else (missing, half written, another shape)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _number(value) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _valid_summary(summary: dict | None) -> dict | None:
    """Only a summary the results page can show: the parts it reads must have their shape."""
    if not summary or not isinstance(summary.get("approaches"), dict):
        return None
    if not all(isinstance(summary.get(key), dict) for key in ("eligibility", "cost")):
        return None
    for numbers in summary["approaches"].values():
        if not isinstance(numbers, dict) or not all(isinstance(numbers.get(k), dict) for k in ("classes", "time_s", "cost_usd")):
            return None
    return summary


class Store:
    def __init__(self, reports_dir: Path):
        self.root = Path(reports_dir).resolve()

    # ---- paths ------------------------------------------------------------------------------

    def resolve(self, relative: str) -> Path:
        """A path below the reports folder, or OutsideReports."""
        if (not relative or len(relative) > MAX_PATH_CHARS or FORBIDDEN_CHARS & set(relative)
                or any(len(part) > MAX_SEGMENT_CHARS for part in relative.split("/"))):
            raise OutsideReports(relative)
        try:
            if Path(relative).is_absolute():
                raise OutsideReports(relative)
            path = (self.root / relative).resolve()
        except (OSError, ValueError):
            raise OutsideReports(relative) from None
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

    def log_tail(self, relative: str, lines: int = 12) -> str:
        """The last lines a job printed (its refusal or error), without anything else of the folder."""
        try:
            text = (self.resolve(relative) / JOB_LOG_FILE).read_text(encoding="utf-8", errors="replace")
        except (OSError, OutsideReports):
            return ""
        return "\n".join(text.strip().splitlines()[-lines:])

    # ---- single runs ------------------------------------------------------------------------

    def kind(self, folder: Path) -> str:
        """What drove a run: `live` (the real model), `recorded` (its stored answers), `scripted`
        (answers written for a test), `script` (Playwright), or `unknown`."""
        spec = _read_json(folder / SPEC_FILE)
        if not spec or spec.get("approach") not in APPROACHES:
            return "unknown"
        if spec["approach"] == "playwright_baseline":
            return "script"
        answers = spec.get("fake_llm")
        if not answers:
            return "live"
        return "recorded" if PureWindowsPath(str(answers)).parts[-3:-1] == ("data", "demo") else "scripted"

    @staticmethod
    def note(text: str, kind: str) -> str:
        """One note of a run in one line. The worker says "shown live" for every demo run, also for replays."""
        first = text.splitlines()[0] if text.strip() else ""
        if kind == "live" or not first.startswith(DEMO_NOTE):
            return first
        return "demo: the run was slowed down and shown on the stage" + DEMO_KINDS.get(kind, "") + first[len(DEMO_NOTE):]

    def run(self, relative: str) -> dict | None:
        """Status, verdict, attempts and the latest screenshot of one run folder."""
        folder = self.resolve(relative)
        record = _read_json(folder / RUN_FILE)
        if record is None:
            return None
        trace = [entry | {"screenshot": Path(str(entry["screenshot"])).name if entry.get("screenshot") else None}
                 for entry in read_jsonl(folder / TRACE_FILE) if isinstance(entry, dict)]
        shots = sorted(p.name for p in (folder / SCREENSHOTS).glob("*.jpg")) if (folder / SCREENSHOTS).is_dir() else []
        progress, timing, usage = _dict(record.get("progress")), _dict(record.get("timing")), _dict(record.get("usage"))
        phases = _dict(timing.get("phases"))
        status = record.get("status")
        claim, oracle, model = record.get("claim"), record.get("oracle_verdict"), record.get("model_verdict")
        notes, kind = record.get("notes") if isinstance(record.get("notes"), list) else [], self.kind(folder)
        return {
            "path": relative, "run_id": record.get("run_id"), "experiment_id": record.get("experiment_id"),
            "scenario_id": record.get("scenario_id"), "approach": record.get("approach"),
            "defect_state": record.get("defect_state"), "status": status,
            "phase": progress.get("phase"), "verdict": record.get("verdict"), "judge": record.get("judge"),
            "claim": claim if isinstance(claim, dict) else None,
            "model_verdict": model if isinstance(model, dict) else None,
            "oracle_verdict": oracle if isinstance(oracle, dict) else None, "error_kind": record.get("error_kind"),
            "steps": record.get("steps"), "attempts": len(trace),
            "latest_screenshot": shots[-1] if shots else None,
            "screenshot_url": f"/files/{relative}/{SCREENSHOTS}/{shots[-1]}" if shots else None,
            "trace": trace, "act_s": _number(phases.get("act")), "end_to_end_s": _number(timing.get("end_to_end")),
            "calls": usage.get("calls") or 0, "cost_usd": _number(usage.get("cost_usd")),
            "notes": [self.note(str(n), kind) for n in notes], "kind": kind,
            "started_at": record.get("started_at"), "finished_at": record.get("finished_at"),
            "live": (folder / LIVE_DIR).is_dir(),
            # "running" is a status too: a run is over only with a verdict, a cancellation or its last save
            "finished": progress.get("phase") == "done" or status in VERDICTS or status == STATUS_CANCELLED,
        }

    def live(self, relative: str) -> dict:
        """What a demo run wrote for the stage page: its events and the version of its latest picture."""
        folder = self.resolve(relative)
        events = [e for e in read_jsonl(folder / LIVE_DIR / EVENTS_FILE) if isinstance(e, dict)] if (folder / LIVE_DIR).is_dir() else []
        return {"events": events, "frame_version": self.frame_version(relative), "kind": self.kind(folder)}

    def frame_path(self, relative: str) -> Path:
        return self.resolve(relative) / LIVE_DIR / FRAME_FILE

    def frame_version(self, relative: str) -> str | None:
        try:
            return str(self.frame_path(relative).stat().st_mtime_ns)
        except OSError:
            return None

    def single_runs(self, limit: int = 15) -> list[dict]:
        folder = self.root / "adhoc"
        rows = []
        for path in folder.iterdir() if folder.is_dir() else []:
            record = _read_json(path / RUN_FILE)
            if record:
                rows.append({"path": self.relative(path), "run_id": record.get("run_id") or path.name,
                             "scenario_id": record.get("scenario_id"), "approach": record.get("approach"),
                             "defect_state": record.get("defect_state"),
                             "status": record.get("status") or _dict(record.get("progress")).get("phase"),
                             "started_at": str(record.get("started_at") or "")})
        return sorted(rows, key=lambda r: r["started_at"], reverse=True)[:limit]

    # ---- experiments ------------------------------------------------------------------------

    @staticmethod
    def runner_active(progress: dict) -> bool:
        """True while the runner that wrote progress.json is alive. It names itself there, so
        this never touches the experiment's lock (a probe could get in a starting runner's way)."""
        runner = progress.get("runner")
        try:
            return isinstance(runner, dict) and is_same_process(runner)
        except Exception:  # noqa: BLE001 - a malformed identity is just "not running"
            return False

    def experiment(self, relative: str) -> dict | None:
        folder = self.resolve(relative)
        manifest = _read_json(folder / MANIFEST_FILE)
        if manifest is None:
            return None
        progress = _read_json(folder / PROGRESS_FILE) or {}
        active = self.runner_active(progress)
        status = str(progress.get("status") or "starting")
        if status in ("running", "starting") and not active:
            status = "interrupted"  # the runner is gone; the next start cleans up and resumes
        cells = [c for c in manifest.get("planned_runs") or [] if isinstance(c, dict) and c.get("run_id")]
        terminal = sum(1 for cell in cells if (_read_json(folder / str(cell["run_id"]) / RUN_FILE) or {}).get("status") in VERDICTS)
        rows = []
        try:
            with open(folder / RESULTS_FILE, encoding="utf-8", newline="") as handle:
                rows = list(csv.DictReader(handle))
        except (OSError, ValueError, csv.Error):
            rows = []
        running = progress.get("running") if isinstance(progress.get("running"), list) else []
        return {"path": relative, "experiment_id": manifest.get("experiment_id"), "mode": manifest.get("mode"),
                "scored": manifest.get("scored"), "model": manifest.get("model"), "created_at": manifest.get("created_at"),
                "status": status, "active": active, "resumable": status in RESUMABLE and not active,
                "planned": len(cells), "terminal": terminal, "pending": len(cells) - terminal,
                "running": [str(r) for r in running] if active else [],
                "summary": _valid_summary(_read_json(folder / SUMMARY_FILE)), "rows": rows}

    def experiments(self, limit: int = 15) -> list[dict]:
        found = []
        for manifest in list(self.root.glob(f"*/{MANIFEST_FILE}")) + list(self.root.glob(f"*/*/{MANIFEST_FILE}")):
            data = _read_json(manifest) or {}
            summary = _read_json(manifest.parent / SUMMARY_FILE) or {}
            progress = _read_json(manifest.parent / PROGRESS_FILE) or {}
            planned = data.get("planned_runs")
            found.append({"path": self.relative(manifest.parent), "experiment_id": data.get("experiment_id"),
                          "mode": data.get("mode"), "created_at": str(data.get("created_at") or ""),
                          "planned": len(planned) if isinstance(planned, list) else 0, "terminal": summary.get("terminal"),
                          "status": progress.get("status"),
                          "eligible": _dict(summary.get("eligibility")).get("eligible")})
        return sorted(found, key=lambda e: e["created_at"], reverse=True)[:limit]
