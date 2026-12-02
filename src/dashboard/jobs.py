"""Jobs started from the dashboard (design 6.9): one single run or one benchmark at a time.

A job is a child process running the same command a person would type:
    single run  python -m src.agent.runner --run-dir reports/adhoc/<run id> ...
    benchmark   python -m src.benchmark.runner --output-dir reports/experiments/<stamp> ...

Stop: a benchmark first gets a STOP file and has `stop_grace_s` to cancel its in-flight runs
and write its summary itself. A single run, or a runner that does not react, is killed with
its whole process tree (supervisor, worker, mini MES, browser), and `recover` marks the runs
that were in flight as cancelled.
"""

import json
import os
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import psutil

from src.config import ROOT
from src.harness.proctree import kill_tree
from src.harness.records import STATUS_CANCELLED, RunRecord, utc_now
from src.harness.spec import APPROACHES, SPEC_FILE, RunSpec
from src.harness.supervisor import record_from_spec, recover

STOP_FILE = "STOP"
FAKE_DIR = ROOT / "tests" / "fixtures" / "fake_llm"


class JobRefused(Exception):
    pass


@dataclass
class Job:
    kind: str                      # "run" or "benchmark"
    path: str                      # folder relative to reports/
    folder: Path
    command: list[str]
    process: subprocess.Popen
    started_at: str = field(default_factory=utc_now)
    ended_at: str | None = None
    exit_code: int | None = None
    stopped: bool = False

    def to_dict(self) -> dict:
        return {"kind": self.kind, "path": self.path, "running": self.exit_code is None, "started_at": self.started_at,
                "ended_at": self.ended_at, "exit_code": self.exit_code, "stopped": self.stopped,
                "page": f"/{'runs' if self.kind == 'run' else 'experiments'}/{self.path}"}


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


class JobManager:
    def __init__(self, reports_dir: Path, source_root: Path = ROOT, stop_grace_s: float = 20.0,
                 fake_dir: Path = FAKE_DIR):
        self.reports = Path(reports_dir).resolve()
        self.source_root = Path(source_root)
        self.stop_grace_s = stop_grace_s
        self.fake_dir = Path(fake_dir)
        self.job: Job | None = None
        self._lock = threading.Lock()

    # ---- state ------------------------------------------------------------------------------

    def _refresh(self) -> None:
        job = self.job
        if job and job.exit_code is None and job.process.poll() is not None:
            job.exit_code = job.process.returncode
            job.ended_at = utc_now()

    def status(self) -> dict | None:
        with self._lock:
            self._refresh()
            return self.job.to_dict() if self.job else None

    def _busy(self) -> None:
        self._refresh()
        if self.job and self.job.exit_code is None:
            what = "a single run" if self.job.kind == "run" else "a benchmark"
            raise JobRefused(f"{what} is already running ({self.job.path}); stop it or wait until it ends")

    def _spawn(self, kind: str, folder: Path, command: list[str]) -> Job:
        folder.mkdir(parents=True, exist_ok=True)
        log = open(folder / "dashboard_job.log", "w", encoding="utf-8")
        process = subprocess.Popen(command, cwd=self.source_root, stdout=log, stderr=subprocess.STDOUT,
                                   env=os.environ | {"PYTHONUNBUFFERED": "1"})
        log.close()
        self.job = Job(kind, folder.relative_to(self.reports).as_posix(), folder, command, process)
        return self.job

    # ---- start ------------------------------------------------------------------------------

    def start_run(self, scenario: str, approach: str, defect: bool, fake: bool, scenario_set: str = "scored") -> Job:
        if approach not in APPROACHES:
            raise JobRefused(f"unknown approach {approach!r}")
        with self._lock:
            self._busy()
            state = "defect" if defect else "clean"
            folder = self.reports / "adhoc" / f"{scenario}-{approach}-{state}-{_stamp()}"
            command = [sys.executable, "-m", "src.agent.runner", "--scenario", scenario, "--approach", approach,
                       "--defect", "on" if defect else "off", "--set", scenario_set, "--run-dir", str(folder)]
            if fake and approach != "playwright_baseline":
                script = self.fake_dir / f"{scenario}.json"
                if not script.is_file():
                    raise JobRefused(f"there are no scripted replies for {scenario}")
                command += ["--fake-llm", str(script)]
            return self._spawn("run", folder, command)

    def start_benchmark(self, approaches: list[str] | None = None, scenarios: list[str] | None = None,
                        repeats: int | None = None, concurrency: int | None = None, fake: bool = True,
                        scored: bool = False, test_hooks: dict | None = None) -> Job:
        with self._lock:
            self._busy()
            folder = self.reports / ("scored" if scored else "experiments") / _stamp()
            command = [sys.executable, "-m", "src.benchmark.runner", "--output-dir", str(folder)]
            if scored:
                command.append("--scored")
            else:
                if approaches:
                    command += ["--approaches", ",".join(approaches)]
                if scenarios:
                    command += ["--scenarios", ",".join(scenarios)]
                if repeats:
                    command += ["--repeats", str(repeats)]
                if fake:
                    command += ["--fake-llm", str(self.fake_dir)]
            if concurrency:
                command += ["--concurrency", str(concurrency)]
            if test_hooks:
                command += ["--test-hooks", json.dumps(test_hooks)]
            return self._spawn("benchmark", folder, command)

    # ---- stop -------------------------------------------------------------------------------

    def stop(self) -> dict:
        with self._lock:
            self._refresh()
            job = self.job
            if job is None or job.exit_code is not None:
                raise JobRefused("no job is running")
            job.stopped = True
            if job.kind == "benchmark":
                (job.folder / STOP_FILE).write_text(utc_now(), encoding="utf-8")
                deadline = time.monotonic() + self.stop_grace_s
                while job.process.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.2)
            if job.process.poll() is None:  # a single run, or a runner that did not react
                self._kill(job)
            self._refresh()
            return job.to_dict()

    @staticmethod
    def _kill(job: Job) -> None:
        """Kill the runner (or the single-run supervisor) first, so that nothing can record its
        in-flight runs as crashed; then `recover` stops the registered workers with their mini
        MES and browser and marks those runs cancelled. Anything else left is killed last."""
        try:
            leftovers = psutil.Process(job.process.pid).children(recursive=True)
        except psutil.NoSuchProcess:
            leftovers = []
        job.process.kill()
        job.process.wait(timeout=30)
        recover(job.folder)
        for process in leftovers:
            if process.is_running():
                kill_tree(process.pid, grace=1.0)
        spec_file = job.folder / SPEC_FILE
        if job.kind == "run" and spec_file.exists() and RunRecord.load(job.folder) is None:
            record = record_from_spec(RunSpec.load(job.folder))  # stopped before its worker started
            record.status, record.finished_at = STATUS_CANCELLED, utc_now()
            record.progress["phase"] = "done"
            record.notes.append("cancelled from the dashboard before the run started")
            record.save(job.folder)

    def shutdown(self) -> None:
        """When the dashboard itself ends, nothing it started may keep running."""
        job = self.job
        if job and job.process.poll() is None:
            self._kill(job)
