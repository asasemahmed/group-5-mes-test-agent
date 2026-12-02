"""The local dashboard (design 6.9): start, watch and stop runs and benchmarks, read results.

It reads the files under reports/ and has no database of its own. Pages are rendered on the
server; a small script polls once a second while something is running.
"""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Form, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from src.config import ROOT
from src.dashboard.jobs import JobManager, JobRefused
from src.dashboard.security import TOKEN_HEADER, host_allowed, new_token, refusal
from src.dashboard.store import OutsideReports, Store
from src.harness.spec import APPROACHES
from src.scenarios import load_dev, load_scored

HERE = Path(__file__).resolve().parent
APPROACH_NAMES = {"playwright_baseline": "Playwright baseline", "pure_agent": "Pure agent",
                  "agent_with_verification": "Agent with verification"}
CLASS_NAMES = {"detected": "Detected", "unconfirmed": "Unconfirmed", "missed": "Missed", "false_alarm": "False alarm",
               "correct_pass": "Correct pass", "not_completed": "Not completed"}


def _pct(value) -> str:
    return "n/a" if value is None else f"{value:.1f} %"


def _secs(value) -> str:
    return "n/a" if value in (None, "") else f"{float(value):.1f} s"


def _usd(value) -> str:
    return "n/a" if value in (None, "") else f"${float(value):.4f}"


def create_app(reports_dir: Path = ROOT / "reports", source_root: Path = ROOT, stop_grace_s: float = 20.0) -> FastAPI:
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
    templates.env.globals.update(approach_names=APPROACH_NAMES, class_names=CLASS_NAMES)

    @app.middleware("http")
    async def only_local_host(request: Request, call_next):
        if not host_allowed(request.headers.get("host")):
            return PlainTextResponse("refused: the request was not addressed to the dashboard", status_code=400)
        return await call_next(request)

    def page(request: Request, name: str, status_code: int = 200, **context) -> HTMLResponse:
        context.setdefault("job", jobs.status())
        return templates.TemplateResponse(request, name, {"token": token, **context}, status_code=status_code)

    def checked(request: Request, form_token: str | None) -> PlainTextResponse | None:
        reason = refusal(request.headers.get("host"), request.headers.get("origin"),
                         form_token or request.headers.get(TOKEN_HEADER), token)
        return PlainTextResponse(f"refused: {reason}", status_code=403) if reason else None

    def outside() -> PlainTextResponse:
        return PlainTextResponse("refused: the path is outside the reports folder", status_code=400)

    def home_page(request: Request, error: str | None = None, status_code: int = 200) -> HTMLResponse:
        return page(request, "home.html", status_code=status_code, error=error, approaches=APPROACHES,
                    scored_ids=sorted(load_scored()), dev_ids=sorted(load_dev()),
                    runs=store.single_runs(), experiments=store.experiments())

    # ---- pages ------------------------------------------------------------------------------

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request):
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
        return page(request, "run.html", run=run, path=path)

    @app.get("/experiments/{path:path}", response_class=HTMLResponse)
    def results_page(request: Request, path: str):
        try:
            experiment = store.experiment(path)
            folder = store.resolve(path)
        except OutsideReports:
            return outside()
        if experiment is None and not folder.is_dir():
            return PlainTextResponse("experiment not found", status_code=404)
        return page(request, "results.html", experiment=experiment, path=path)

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
        return {"job": jobs.status()}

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
        job = jobs.status()
        run["job_running"] = bool(job and job["running"] and job["path"] == path)
        if run["phase"] == "starting" and not run["job_running"]:
            run.update(phase="not started", finished=True)  # its job ended before the run began
        return run

    @app.get("/api/experiments/{path:path}")
    def api_experiment(path: str):
        try:
            experiment = store.experiment(path)
        except OutsideReports:
            return outside()
        if experiment is None:
            return JSONResponse({"status": "starting", "planned": 0, "terminal": 0, "pending": 0, "active": True})
        experiment.pop("rows")
        return experiment

    # ---- jobs -------------------------------------------------------------------------------

    @app.post("/jobs/run")
    def start_run(request: Request, token_field: str | None = Form(None, alias="token"),
                  scenario: str = Form(...), approach: str = Form(...), defect: str | None = Form(None),
                  fake: str | None = Form(None)):
        if (refused := checked(request, token_field)) is not None:
            return refused
        scenario_set = "dev" if scenario.startswith("DEV-") else "scored"
        known = load_dev() if scenario_set == "dev" else load_scored()
        if scenario not in known:
            return home_page(request, error=f"unknown scenario {scenario!r}", status_code=400)
        try:
            job = jobs.start_run(scenario, approach, defect=bool(defect), fake=bool(fake), scenario_set=scenario_set)
        except JobRefused as error:
            return home_page(request, error=str(error), status_code=409)
        return RedirectResponse(f"/runs/{job.path}", status_code=303)

    @app.post("/jobs/benchmark")
    def start_benchmark(request: Request, token_field: str | None = Form(None, alias="token"),
                        mode: str = Form("fake"), approaches: list[str] = Form([]), scenarios: list[str] = Form([]),
                        repeats: int = Form(1), concurrency: int = Form(3)):
        if (refused := checked(request, token_field)) is not None:
            return refused
        if mode not in ("fake", "live", "scored") or repeats < 1 or concurrency < 1:
            return home_page(request, error="invalid benchmark settings", status_code=400)
        try:
            job = jobs.start_benchmark(approaches=approaches or None, scenarios=scenarios or None, repeats=repeats,
                                       concurrency=concurrency, fake=mode == "fake", scored=mode == "scored")
        except JobRefused as error:
            return home_page(request, error=str(error), status_code=409)
        return RedirectResponse(f"/experiments/{job.path}", status_code=303)

    @app.post("/jobs/stop")
    def stop(request: Request, token_field: str | None = Form(None, alias="token")):
        if (refused := checked(request, token_field)) is not None:
            return refused
        try:
            job = jobs.stop()
        except JobRefused as error:
            return home_page(request, error=str(error), status_code=409)
        return RedirectResponse(job["page"], status_code=303)

    return app
