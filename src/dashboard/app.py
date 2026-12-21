"""The local dashboard (design 6.9): start, watch and stop runs and benchmarks, read results.

It reads the files under reports/ and has no database of its own. Pages are rendered on the
server; a small script polls once a second while something is running.
"""

import asyncio
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, Form, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from jinja2 import Undefined

from src.config import ROOT
from src.dashboard.jobs import MAX_CONCURRENCY, MAX_REPEATS, STOP_FILE, JobManager, JobRefused
from src.dashboard.security import RESPONSE_HEADERS, TOKEN_HEADER, host_allowed, new_token, refusal
from src.dashboard.store import OutsideReports, Store
from src.dashboard.workspace import add_workspace, without_key
from src.harness.records import utc_now
from src.harness.spec import APPROACHES
from src.scenarios import load_demo, load_dev, load_scored, load_set, set_of

HERE = Path(__file__).resolve().parent
FRAME_WAIT_S = 2.0   # a request for the next live picture waits this long for one
APPROACH_NAMES = {"playwright_baseline": "Playwright baseline", "pure_agent": "Pure agent",
                  "agent_with_verification": "Agent with verification"}
CLASS_NAMES = {"detected": "Detected", "unconfirmed": "Unconfirmed", "missed": "Missed", "false_alarm": "False alarm",
               "correct_pass": "Correct pass", "not_completed": "Not completed"}


def _number(value) -> float | None:
    """A number from a record or a CSV cell; None for anything that is not one."""
    if isinstance(value, (Undefined, bool)) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _pct(value) -> str:
    number = _number(value)
    return "n/a" if number is None else f"{number:.1f} %"


def _secs(value) -> str:
    number = _number(value)
    return "n/a" if number is None else f"{number:.1f} s"


def _usd(value) -> str:
    number = _number(value)
    return "n/a" if number is None else f"${number:.4f}"


def create_app(reports_dir: Path = ROOT / "reports", source_root: Path = ROOT, stop_grace_s: float = 20.0,
               session_script: Path | None = None, session_hooks: dict | None = None) -> FastAPI:
    """`session_script` and `session_hooks` are for tests only (no command line sets them): with a
    script, sessions of the workspace run with the scripted model instead of the real one."""
    store = Store(reports_dir)
    jobs = JobManager(reports_dir, source_root=source_root, stop_grace_s=stop_grace_s)
    token = new_token()

    @asynccontextmanager
    async def lifespan(_app):
        yield
        jobs.shutdown()

    app = FastAPI(title="MES test dashboard", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.token, app.state.jobs, app.state.store = token, jobs, store
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    templates = Jinja2Templates(directory=HERE / "templates")
    templates.env.filters.update(pct=_pct, secs=_secs, usd=_usd)
    templates.env.globals.update(approach_names=APPROACH_NAMES, class_names=CLASS_NAMES,
                                 max_repeats=MAX_REPEATS, max_concurrency=MAX_CONCURRENCY)

    @app.middleware("http")
    async def only_local_host(request: Request, call_next):
        if not host_allowed(request.headers.get("host")):
            response = PlainTextResponse("refused: the request was not addressed to the dashboard", status_code=400)
        else:
            response = await call_next(request)
        response.headers.update(RESPONSE_HEADERS)
        return response

    def job_state() -> dict | None:
        job = jobs.status()
        if job and job["failed"]:
            job["log_tail"] = without_key(store.log_tail(job["path"]))
        return job

    def page(request: Request, name: str, status_code: int = 200, **context) -> HTMLResponse:
        context.setdefault("job", job_state())
        return templates.TemplateResponse(request, name, {"token": token, **context}, status_code=status_code)

    def checked(request: Request, form_token: str | None) -> PlainTextResponse | None:
        reason = refusal(request.headers.get("host"), request.headers.get("origin"),
                         form_token or request.headers.get(TOKEN_HEADER), token)
        return PlainTextResponse(f"refused: {reason}", status_code=403) if reason else None

    def outside() -> PlainTextResponse:
        return PlainTextResponse("refused: the path is outside the reports folder", status_code=400)

    def home_page(request: Request, error: str | None = None, status_code: int = 200) -> HTMLResponse:
        return page(request, "home.html", status_code=status_code, error=error, approaches=APPROACHES,
                    scored_ids=sorted(load_scored()), dev_ids=sorted(load_dev()), demo_ids=sorted(load_demo()),
                    runs=store.single_runs(), experiments=store.experiments())

    def is_job(path: str, job: dict | None = None) -> bool:
        job = job if job is not None else jobs.status()
        return bool(job and job["running"] and job["path"] == path)

    def experiment_state(path: str) -> tuple[dict | None, dict | None]:
        """(experiment, None) once its manifest exists; before that (None, state), where state
        is "starting" while the dashboard's job for it runs and "failed" when that job ended
        without a manifest (the runner refused, e.g. no API key or a dirty worktree).
        Raises OutsideReports; returns (None, None) for a folder that does not exist."""
        experiment = store.experiment(path)
        if experiment is not None:
            job = jobs.status()
            experiment["job_running"] = is_job(path, job)
            experiment["stopping"] = bool(experiment["job_running"] and job["stopping"])
            if experiment["job_running"] and not experiment["active"]:
                # The dashboard's runner for this folder has not announced itself yet (a continue
                # was just pressed): what progress.json says is from the start before.
                experiment.update(status="starting", resumable=False)
            mine = job and job["path"] == path
            experiment["job_failure"] = store.log_tail(path, lines=4) if mine and job["failed"] else None
            return experiment, None
        if is_job(path):
            return None, {"status": "starting", "planned": 0, "terminal": 0, "pending": 0, "active": True}
        if store.resolve(path).is_dir():
            message = store.log_tail(path) or "the benchmark ended before it wrote its manifest"
            return None, {"status": "failed", "message": message, "planned": 0, "terminal": 0, "pending": 0, "active": False}
        return None, None

    # ---- pages ------------------------------------------------------------------------------

    @app.get("/bench", response_class=HTMLResponse)
    def bench(request: Request):
        return home_page(request)

    @app.get("/runs/{path:path}", response_class=HTMLResponse)
    def run_page(request: Request, path: str):
        try:
            run = store.run(path)
            folder = store.resolve(path)
        except OutsideReports:
            return outside()
        if run is None and not folder.is_dir():
            return PlainTextResponse("run not found", status_code=404)
        return page(request, "run.html", run=run, path=path, is_job=is_job(path),
                    failure=None if run or is_job(path) else store.log_tail(path))

    @app.get("/live/{path:path}", response_class=HTMLResponse)
    def live_page(request: Request, path: str):
        """The stage: the agent's browser as live video, and its steps as a log."""
        try:
            run = store.run(path)
            folder = store.resolve(path)
        except OutsideReports:
            return outside()
        if run is None and not folder.is_dir():
            return PlainTextResponse("run not found", status_code=404)
        return page(request, "live.html", run=run, path=path, is_job=is_job(path))

    @app.get("/live-frame/{path:path}")
    async def live_frame(path: str, after: str = "0"):
        """The run's latest picture once it is newer than `after`; 204 if none came within FRAME_WAIT_S."""
        try:
            frame = store.frame_path(path)
            seen = int(after) if after.isdigit() else 0
        except OutsideReports:
            return outside()
        deadline = time.monotonic() + FRAME_WAIT_S
        while True:
            try:
                version = frame.stat().st_mtime_ns
                if version > seen:
                    return Response(frame.read_bytes(), media_type="image/jpeg",
                                    headers={"Cache-Control": "no-store", "X-Frame-Version": str(version)})
            except OSError:
                pass  # not there yet, or being replaced this very moment
            if time.monotonic() > deadline:
                return Response(status_code=204, headers={"Cache-Control": "no-store"})
            await asyncio.sleep(0.04)

    @app.get("/experiments/{path:path}", response_class=HTMLResponse)
    def results_page(request: Request, path: str):
        try:
            experiment, state = experiment_state(path)
        except OutsideReports:
            return outside()
        if experiment is None and state is None:
            return PlainTextResponse("experiment not found", status_code=404)
        return page(request, "results.html", experiment=experiment, state=state, path=path)

    @app.get("/files/{path:path}")
    def file(path: str):
        try:
            found = store.file(path)
        except OutsideReports:
            return outside()
        if found is None:
            return PlainTextResponse("file not found", status_code=404)
        return FileResponse(found[0], media_type=found[1], headers={"Cache-Control": "no-store"})

    # ---- read API (polled by dashboard.js) --------------------------------------------------

    @app.get("/api/job")
    def api_job():
        return {"job": job_state()}

    @app.get("/api/runs/{path:path}")
    def api_run(path: str):
        try:
            run = store.run(path)
            folder = store.resolve(path)
        except OutsideReports:
            return outside()
        if run is None:
            if not folder.is_dir():
                return JSONResponse({"error": "run not found"}, status_code=404)
            run = {"path": path, "status": None, "phase": "starting", "attempts": 0, "latest_screenshot": None,
                   "screenshot_url": None, "trace": [], "finished": False}
        run["job_running"] = is_job(path)
        if run["phase"] == "starting" and not run["job_running"]:
            run.update(phase="not started", finished=True)  # its job ended before the run began
        return run

    @app.get("/api/live/{path:path}")
    def api_live(path: str):
        response = api_run(path)
        if not isinstance(response, dict):
            return response  # refused or not found
        return response | store.live(path)

    @app.get("/api/experiments/{path:path}")
    def api_experiment(path: str):
        try:
            experiment, state = experiment_state(path)
        except OutsideReports:
            return outside()
        if experiment is None:
            return state if state is not None else JSONResponse({"error": "experiment not found"}, status_code=404)
        experiment.pop("rows")
        experiment.pop("summary")
        return experiment

    # ---- jobs -------------------------------------------------------------------------------

    @app.post("/jobs/run")
    def start_run(request: Request, token_field: str | None = Form(None, alias="token"),
                  scenario: str = Form(...), approach: str = Form(...), defect: str | None = Form(None),
                  fake: str | None = Form(None), demo: str | None = Form(None)):
        if (refused := checked(request, token_field)) is not None:
            return refused
        scenario_set = set_of(scenario)
        if scenario not in load_set(scenario_set):
            return home_page(request, error=f"unknown scenario {scenario!r}", status_code=400)
        try:
            job = jobs.start_run(scenario, approach, defect=bool(defect), fake=bool(fake), scenario_set=scenario_set,
                                 demo=bool(demo))
        except JobRefused as error:
            return home_page(request, error=str(error), status_code=409)
        return RedirectResponse(f"/{'live' if demo else 'runs'}/{quote(job.path)}", status_code=303)

    @app.post("/jobs/benchmark")
    def start_benchmark(request: Request, token_field: str | None = Form(None, alias="token"),
                        mode: str = Form("fake"), approaches: list[str] = Form([]), scenarios: list[str] = Form([]),
                        repeats: int = Form(1), concurrency: int = Form(3)):
        if (refused := checked(request, token_field)) is not None:
            return refused
        if mode not in ("fake", "live", "scored"):
            return home_page(request, error="invalid benchmark mode", status_code=400)
        try:
            job = jobs.start_benchmark(approaches=approaches or None, scenarios=scenarios or None, repeats=repeats,
                                       concurrency=concurrency, fake=mode == "fake", scored=mode == "scored")
        except JobRefused as error:
            return home_page(request, error=str(error), status_code=409)
        return RedirectResponse(f"/experiments/{quote(job.path)}", status_code=303)

    @app.post("/jobs/resume")
    def resume(request: Request, token_field: str | None = Form(None, alias="token"), path: str = Form(...)):
        if (refused := checked(request, token_field)) is not None:
            return refused
        try:
            experiment = store.experiment(path)
            if experiment is None or not experiment["resumable"]:
                raise JobRefused("this experiment cannot be continued (it is running, complete or not an experiment)")
            job = jobs.resume_benchmark(store.resolve(path))
        except OutsideReports:
            return outside()
        except JobRefused as error:
            return home_page(request, error=str(error), status_code=409)
        return RedirectResponse(f"/experiments/{quote(job.path)}", status_code=303)

    @app.post("/jobs/stop")
    def stop(request: Request, token_field: str | None = Form(None, alias="token"), path: str | None = Form(None)):
        """Stop the dashboard's job. With `path` (the page the button is on) only that job is
        stopped; a benchmark started outside the dashboard is asked to stop through its STOP file."""
        if (refused := checked(request, token_field)) is not None:
            return refused
        try:
            if path and not is_job(path):
                experiment = store.experiment(path)
                if experiment is None or not experiment["active"]:
                    raise JobRefused("nothing is running here")
                (store.resolve(path) / STOP_FILE).write_text(utc_now(), encoding="utf-8")
                return RedirectResponse(f"/experiments/{quote(path)}", status_code=303)
            job = jobs.stop(path or None)
        except OutsideReports:
            return outside()
        except JobRefused as error:
            return home_page(request, error=str(error), status_code=409)
        return RedirectResponse(quote(job["page"]), status_code=303)

    add_workspace(app, page, checked, session_script=session_script, session_hooks=session_hooks)
    return app
