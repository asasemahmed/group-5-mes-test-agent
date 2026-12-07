"""Jobs started from the dashboard (design 6.9): one single run or one benchmark at a time.

A job is a child process running the same command a person would type:
    single run  python -m src.agent.runner --run-dir reports/adhoc/<run id> ...
    benchmark   python -m src.benchmark.runner --output-dir reports/experiments/<stamp> ...

The job runs in its own process group, so Ctrl+C in the dashboard's terminal reaches the
dashboard only, which then stops its job itself (shutdown). If the dashboard is killed and
cannot do that, the job notices that its owner is gone and stops itself (watch_owner).

Stop: a benchmark gets a STOP file and has `stop_grace_s` to cancel its in-flight runs and
write its summary itself; the request returns at once and a background thread escalates.
A single run, or a runner that does not react, is killed first, so that nothing can record
its in-flight runs as crashed; then `recover` stops the registered workers with their mini
MES and browser and marks those runs cancelled.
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

from src.benchmark.manifest import MANIFEST_FILE
from src.config import ROOT
from src.harness.proctree import kill_tree, owner_env
from src.harness.records import STATUS_CANCELLED, RunRecord, utc_now
from src.harness.spec import APPROACHES, SPEC_FILE, RunSpec
from src.harness.supervisor import record_from_spec, recover

STOP_FILE = "STOP"
JOB_LOG_FILE = "dashboard_job.log"
FAKE_DIR = ROOT / "tests" / "fixtures" / "fake_llm"
DEMO_REPLAY_DIR = ROOT / "data" / "demo"   # real model answers to replay in an offline demo
MAX_REPEATS, MAX_CONCURRENCY = 20, 6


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
    stopped: bool = False          # a stop was asked for
    stopping: bool = False         # ... and is still under way

    @property
    def busy(self) -> bool:
        """Running, or its process is gone but the clean-up after a stop is still under way."""
        return self.exit_code is None or self.stopping

    def to_dict(self) -> dict:
        return {"kind": self.kind, "path": self.path, "running": self.busy, "started_at": self.started_at,
                "ended_at": self.ended_at, "exit_code": self.exit_code, "stopped": self.stopped,
                "stopping": self.stopping,
                "failed": self.exit_code not in (None, 0) and not self.stopped,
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
        self._lock = threading.Lock()   # guards `job`; never held while waiting for a process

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
        if self.job and self.job.busy:
            what = "a single run" if self.job.kind == "run" else "a benchmark"
            raise JobRefused(f"{what} is already running ({self.job.path}); stop it or wait until it ends")

    def _spawn(self, kind: str, folder: Path, command: list[str]) -> Job:
        folder.mkdir(parents=True, exist_ok=True)
        log = open(folder / JOB_LOG_FILE, "a", encoding="utf-8")
        group = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if sys.platform == "win32"
                 else {"start_new_session": True})
        process = subprocess.Popen(command, cwd=self.source_root, stdout=log, stderr=subprocess.STDOUT,
                                   env=os.environ | {"PYTHONUNBUFFERED": "1"} | owner_env(), **group)
        log.close()
        self.job = Job(kind, folder.relative_to(self.reports).as_posix(), folder, command, process)
        return self.job

    # ---- start ------------------------------------------------------------------------------

    def start_run(self, scenario: str, approach: str, defect: bool, fake: bool, scenario_set: str = "scored",
                  demo: bool = False) -> Job:
        if approach not in APPROACHES:
            raise JobRefused(f"unknown approach {approach!r}")
        if scenario_set == "demo" and approach == "playwright_baseline":
            raise JobRefused("the demo scenarios have no Playwright script; choose an agent approach")
        with self._lock:
            self._busy()
            state = "defect" if defect else "clean"
            folder = self.reports / "adhoc" / f"{scenario}-{approach}-{state}-{_stamp()}"
            command = [sys.executable, "-m", "src.agent.runner", "--scenario", scenario, "--approach", approach,
                       "--defect", "on" if defect else "off", "--set", scenario_set, "--run-dir", str(folder)]
            if demo:
                command.append("--demo")
            if fake and approach != "playwright_baseline":
                replay = DEMO_REPLAY_DIR / f"{scenario}.json"
                script = replay if (demo or scenario_set == "demo") and replay.is_file() else self.fake_dir / f"{scenario}.json"
                if not script.is_file():
                    raise JobRefused(f"there are no scripted replies for {scenario}")
                command += ["--fake-llm", str(script)]
            return self._spawn("run", folder, command)

    def start_benchmark(self, approaches: list[str] | None = None, scenarios: list[str] | None = None,
                        repeats: int | None = None, concurrency: int | None = None, fake: bool = True,
                        scored: bool = False, test_hooks: dict | None = None) -> Job:
        if repeats is not None and not 1 <= repeats <= MAX_REPEATS:
            raise JobRefused(f"repeats must be between 1 and {MAX_REPEATS}")
        if concurrency is not None and not 1 <= concurrency <= MAX_CONCURRENCY:
            raise JobRefused(f"parallel runs must be between 1 and {MAX_CONCURRENCY}")
        with self._lock:
            self._busy()
            folder = self.reports / ("scored" if scored else "experiments") / _stamp()
            command = [sys.executable, "-m", "src.benchmark.runner", "--output-dir", str(folder)]
            if scored:
                command.append("--scored")  # its settings come from data/scored_experiment.yaml only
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

    def resume_benchmark(self, folder: Path) -> Job:
        """Continue a stopped or interrupted experiment in its own folder, with its own plan."""
        folder = Path(folder).resolve()
        try:
            manifest = json.loads((folder / MANIFEST_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise JobRefused("this folder is not an experiment") from None
        with self._lock:
            self._busy()
            command = [sys.executable, "-m", "src.benchmark.runner", "--output-dir", str(folder)]
            if isinstance(manifest, dict) and manifest.get("mode") == "fake":
                command += ["--fake-llm", str(self.fake_dir)]
            return self._spawn("benchmark", folder, command)

    # ---- stop -------------------------------------------------------------------------------

    def stop(self, path: str | None = None) -> dict:
        """Stop the running job. With `path`, only if the job is the one shown on that page."""
        with self._lock:
            self._refresh()
            job = self.job
            if job is None or not job.busy:
                raise JobRefused("no job is running")
            if path is not None and path != job.path:
                raise JobRefused(f"the running job is {job.path}, not this one")
            already = job.stopping
            job.stopped = job.stopping = True
        if already:
            return self.status()
        if job.kind == "benchmark":
            (job.folder / STOP_FILE).write_text(utc_now(), encoding="utf-8")
            threading.Thread(target=self._escalate, args=(job,), daemon=True).start()
        else:
            self._kill(job)
            job.stopping = False
        return self.status()

    def _escalate(self, job: Job) -> None:
        deadline = time.monotonic() + self.stop_grace_s
        while job.process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.2)
        if job.process.poll() is None:  # the runner did not react
            self._kill(job)
        job.stopping = False

    @staticmethod
    def _kill(job: Job) -> None:
        """Kill the runner (or the single-run supervisor) first, so that nothing can record its
        in-flight runs as crashed; then `recover` stops the registered workers with their mini
        MES and browser and marks those runs cancelled. Anything else left is killed last."""
        try:
            leftovers = psutil.Process(job.process.pid).children(recursive=True)
        except psutil.NoSuchProcess:
            leftovers = []
        try:
            job.process.kill()
        except OSError:
            pass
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
        """When the dashboard itself ends, nothing it started may keep running. A job whose
        process is already gone may still have left workers: recover looks for them."""
        job = self.job
        if job is None:
            return
        if job.process.poll() is None:
            job.stopped = True
            self._kill(job)
        else:
            recover(job.folder)
