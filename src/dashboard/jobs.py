"""Jobs started from the dashboard (design 6.9): one single run, benchmark or live session at a time.

A job is a child process. For the first two it is the same command a person would type:
    single run  python -m src.agent.runner --run-dir reports/adhoc/<run id> ...
    benchmark   python -m src.benchmark.runner --output-dir reports/experiments/<stamp> ...
    session     python -m src.workspace.session reports/sessions/<stamp>-<random>

The job runs in its own process group, so Ctrl+C in the dashboard's terminal reaches the
dashboard only, which then stops its job itself (shutdown). If the dashboard is killed and
cannot do that, the job notices that its owner is gone and stops itself (watch_owner).

Stop: a benchmark gets a STOP file and has `stop_grace_s` to cancel its in-flight runs and
write its summary itself; the request returns at once and a background thread escalates.
A single run, or a runner that does not react, is killed first, so that nothing can record
its in-flight runs as crashed; then `recover` stops the registered workers with their mini
MES and browser and marks those runs cancelled.

A session is watched by a thread from its start until nothing of it is left (`_watch`): it
registers the worker, notes every child process, treats a worker without a heartbeat as stuck,
and cleans up however the worker ended (docs/plans/live-agent-workspace-design.md, 5.8).
"""

import json
import os
import secrets
import signal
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
from src.harness.proctree import alive_descendants, identity, is_same_process, kill_tree, owner_env
from src.harness.records import STATUS_CANCELLED, RunRecord, read_json, utc_now, write_json_atomic
from src.harness.spec import APPROACHES, SPEC_FILE, RunSpec
from src.harness.supervisor import record_from_spec, recover
from src.workspace import inbox
from src.workspace.limits import END_GRACE_S, HEARTBEAT_LIMIT_S
from src.workspace.session import BEAT_FILE, SESSION_FILE, START_FILE, confirm_registration

STOP_FILE = "STOP"
JOB_LOG_FILE = "dashboard_job.log"
FAKE_DIR = ROOT / "tests" / "fixtures" / "fake_llm"
DEMO_REPLAY_DIR = ROOT / "data" / "demo"   # real model answers to replay in an offline demo
MAX_REPEATS, MAX_CONCURRENCY = 20, 6
RUN, BENCHMARK, SESSION = "run", "benchmark", "session"
KIND_NAMES = {RUN: "Single run", BENCHMARK: "Benchmark", SESSION: "Live session"}
WATCH_EVERY_S = 0.5


class JobRefused(Exception):
    pass


@dataclass
class Job:
    kind: str                      # RUN, BENCHMARK or SESSION
    path: str                      # folder relative to reports/
    folder: Path
    command: list[str]
    process: subprocess.Popen
    started_at: str = field(default_factory=utc_now)
    ended_at: str | None = None
    exit_code: int | None = None
    stopped: bool = False          # a stop was asked for
    stopping: bool = False         # ... and is still under way
    watched: bool = False          # a session whose processes are not all gone yet

    @property
    def busy(self) -> bool:
        """Running, or its process is gone but the clean-up afterwards is still under way."""
        return self.exit_code is None or self.stopping or self.watched

    @property
    def page(self) -> str:
        return "/" if self.kind == SESSION else f"/{'runs' if self.kind == RUN else 'experiments'}/{self.path}"

    def to_dict(self) -> dict:
        return {"kind": self.kind, "name": KIND_NAMES[self.kind], "path": self.path, "running": self.busy, "started_at": self.started_at,
                "ended_at": self.ended_at, "exit_code": self.exit_code, "stopped": self.stopped,
                "stopping": self.stopping,
                "failed": self.exit_code not in (None, 0) and not self.stopped,
                "page": self.page}


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


class JobManager:
    def __init__(self, reports_dir: Path, source_root: Path = ROOT, stop_grace_s: float = 20.0,
                 fake_dir: Path = FAKE_DIR, heartbeat_limit_s: float = HEARTBEAT_LIMIT_S):
        self.reports = Path(reports_dir).resolve()
        self.source_root = Path(source_root)
        self.stop_grace_s = stop_grace_s
        self.fake_dir = Path(fake_dir)
        self.heartbeat_limit_s = heartbeat_limit_s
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
            what = f"a {KIND_NAMES[self.job.kind].lower()}"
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
            return self._spawn(RUN, folder, command)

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
            return self._spawn(BENCHMARK, folder, command)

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
            return self._spawn(BENCHMARK, folder, command)

    def start_session(self, start: dict) -> Job:
        """Start a live session; `start` is what its worker reads from start.json. A session that
        has just ended is still being cleaned up for a moment: that is waited for."""
        last, deadline = self.job, time.monotonic() + 10
        while last and last.watched and last.process.poll() is not None and time.monotonic() < deadline:
            time.sleep(0.05)
        with self._lock:
            self._busy()
            folder = self.reports / "sessions" / f"{_stamp()}-{secrets.token_hex(3)}"
            folder.mkdir(parents=True, exist_ok=False)     # never the folder of another session
            write_json_atomic(folder / START_FILE, start)
            job = self._spawn(SESSION, folder, [sys.executable, "-m", "src.workspace.session", str(folder)])
            job.watched = True
            threading.Thread(target=self._watch, args=(job,), name="session-watch", daemon=True).start()
            return job

    # ---- a session's processes ----------------------------------------------------------------

    def _watch(self, job: Job) -> None:
        """Until the job's process is gone: register the worker, note its children, look at its
        heartbeat. Then remove whatever is left; only after that the job counts as ended."""
        known: dict[int, dict] = {}
        registered, beat = False, job.folder / BEAT_FILE
        try:
            while job.process.poll() is None:
                if not registered and (worker := confirm_registration(job.folder)):
                    known[worker["pid"]], registered = worker, True
                for pid in alive_descendants(job.process.pid):
                    if pid not in known:
                        try:
                            known[pid] = identity(pid)
                        except psutil.NoSuchProcess:
                            pass
                try:
                    stuck = registered and time.time() - beat.stat().st_mtime > self.heartbeat_limit_s
                except OSError:
                    stuck = False
                if stuck:
                    break
                time.sleep(WATCH_EVERY_S if registered else 0.05)
        finally:
            try:
                self._clear_session(job, known)
            finally:
                job.watched = False

    @staticmethod
    def _clear_session(job: Job, known: dict[int, dict]) -> None:
        try:
            job.process.kill()
        except OSError:
            pass
        job.process.wait(timeout=30)
        left = list(known.values())
        try:
            left.append(read_json(job.folder / SESSION_FILE).get("mes") or {})
        except (OSError, ValueError, AttributeError):
            pass
        for process in left:
            if is_same_process(process):
                kill_tree(process["pid"], grace=1.0)
        # A mini MES that was started in the moment before the end is not known by its id: it is
        # found by its database file, which no other process has in its command line.
        database = str(job.folder / "mes" / "mes.db")
        for process in psutil.process_iter(["cmdline"]):
            if database in (process.info["cmdline"] or []):
                kill_tree(process.pid, grace=1.0)
        if sys.platform != "win32":
            try:
                os.killpg(job.process.pid, signal.SIGKILL)     # the job has a process group of its own
            except (ProcessLookupError, PermissionError):
                pass

    def end_session(self, path: str) -> None:
        """Ask the session to end; it has END_GRACE_S to close everything itself."""
        with self._lock:
            self._refresh()
            job = self.job
            if job is None or not job.busy or job.kind != SESSION or job.path != path:
                raise JobRefused("this session is not running")
            if job.stopped:
                return
            job.stopped = True
            inbox.append(job.folder, {"id": f"end-{secrets.token_hex(4)}", "type": "end"})

        def escalate():
            try:
                job.process.wait(timeout=END_GRACE_S)
            except subprocess.TimeoutExpired:
                try:
                    job.process.kill()                         # the watch thread removes the rest
                except OSError:
                    pass

        threading.Thread(target=escalate, daemon=True).start()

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
            if path is None and job.kind == SESSION:
                raise JobRefused("a live session is running; use End session in the workspace")
            already = job.stopping
            job.stopped = job.stopping = True
        if already:
            return self.status()
        if job.kind == BENCHMARK:
            (job.folder / STOP_FILE).write_text(utc_now(), encoding="utf-8")
            threading.Thread(target=self._escalate, args=(job,), daemon=True).start()
        elif job.kind == SESSION:
            self._kill_session(job)
            job.stopping = False
        else:
            self._kill(job)
            job.stopping = False
        return self.status()

    @staticmethod
    def _kill_session(job: Job) -> None:
        """Kill the worker and wait until the watch thread has removed everything else."""
        try:
            job.process.kill()
        except OSError:
            pass
        deadline = time.monotonic() + 15
        while job.watched and time.monotonic() < deadline:
            time.sleep(0.05)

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
        if job.kind == RUN and spec_file.exists() and RunRecord.load(job.folder) is None:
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
        if job.kind == SESSION:
            job.stopped = job.stopped or job.busy
            self._kill_session(job)
        elif job.process.poll() is None:
            job.stopped = True
            self._kill(job)
        else:
            recover(job.folder)
