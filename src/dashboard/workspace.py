"""The workspace (page "/"): the routes between the page and the live session.

    GET  /api/workspace              what the page needs when it opens: cases, numbers, a running session
    POST /api/workspace/expected     what the rules expect from the numbers in the test setup
    POST /session/start              start a session, with a test if asked
    GET  /api/session/<id>/events    the session's events after a byte offset; waits for new ones
    POST /session/<id>/command       a message, a test, "Stop", ... for the running session
    POST /session/<id>/end           end the session

The dashboard never talks to the model. It passes on whether a key is set, never a key, and
refuses a message that contains one. /mockup is the same page fed with a sample story.
"""

import asyncio
import json
import threading
import time
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse

from src.config import ConfigError, Settings, load_settings
from src.dashboard.jobs import SESSION, JobRefused
from src.harness.records import read_json
from src.workspace import inbox, limits
from src.workspace.cases import DEFAULT_CASE, load_cases, title_for
from src.workspace.events import read_after, scrub
from src.workspace.expect import expected
from src.workspace.inbox import CommandError
from src.workspace.provider import OPENCODE, Provider, all_keys, choose
from src.workspace.session import LIVE, SCRIPTED, SESSION_FILE
from src.workspace.setup import SetupError, merged, seed_values, validate

WAIT_S, LOOK_EVERY_S = 10.0, 0.04

# The states of design 4.4, in the order in which a session meets them. "story" plays the whole
# sample; the others show one state alone (static/mock/states.js has their events).
MOCK_STATES = ("story", "ready", "starting", "your_turn", "thinking", "acting", "question", "oracle", "verdict",
               "stopped", "error", "offline", "limit", "lost", "live_off", "no_key", "busy", "setup", "long_text")


def _settings() -> Settings | None:
    try:
        return load_settings()
    except ConfigError:
        return None


def without_key(text: str) -> str:
    return scrub(text, all_keys(_settings()))


def _provider() -> Provider | None:
    """Who would run the model of a session started now; None if .env is not valid."""
    try:
        return choose(settings) if (settings := _settings()) else None
    except ConfigError:
        return None


def why_not_live(provider: Provider | None) -> str | None:
    """Why no session with the real model can start, or None."""
    if provider is None:
        return "bad_settings"
    if not provider.key:
        return "no_go_key" if provider.name == OPENCODE else "no_key"
    if min(provider.prices) <= 0:
        return "no_prices"
    return None if limits.LIVE_ENABLED else "live_off"


REFUSALS = {"no_key": "Neither OPENROUTER_API_KEY nor OPENCODE_API_KEY is set in the file .env.",
            "no_go_key": "WORKSPACE_PROVIDER is opencode, but OPENCODE_API_KEY is not set in the file .env.",
            "bad_settings": "The settings in the file .env are not valid. `python -m src.workspace.probe --info-only` says why.",
            "no_prices": "The model's prices are not set in the file .env, so the cost cannot be limited.",
            "live_off": "Live sessions are switched off until the price check has passed."}


def _error(text: str, status: int) -> JSONResponse:
    return JSONResponse({"error": text}, status_code=status)


async def _body(request: Request) -> dict:
    """The JSON object in a request. Raises ValueError for anything else."""
    size, chunks = 0, []
    async for chunk in request.stream():
        size += len(chunk)
        if size > limits.MAX_BODY_BYTES:
            raise ValueError("the request is too large")
        chunks.append(chunk)
    try:
        data = json.loads(b"".join(chunks).decode("utf-8"))
    except ValueError:
        raise ValueError("the request is not JSON") from None
    if not isinstance(data, dict):
        raise ValueError("the request must be an object")
    return data


def add_workspace(app: FastAPI, page, checked, session_script: Path | None = None, session_hooks: dict | None = None) -> None:
    """Register the workspace's routes. `page` renders a template with the dashboard's token,
    `checked` refuses a request without it."""
    jobs, store = app.state.jobs, app.state.store
    lock = threading.Lock()                     # one command at a time, so lines never mix
    received: dict[str, set[str]] = {}          # command ids per session

    def current(session_id: str | None = None):
        """The session job of this dashboard, running or just ended (with this id, if given)."""
        job = jobs.job
        if job is None or job.kind != SESSION or (session_id is not None and job.folder.name != session_id):
            return None
        return job

    def session_state(job) -> dict:
        try:
            state = read_json(job.folder / SESSION_FILE)
        except (OSError, ValueError):
            state = {}
        state.pop("worker", None), state.pop("mes", None)
        return state | {"id": job.folder.name}

    # ---- pages --------------------------------------------------------------------------------

    @app.get("/", response_class=HTMLResponse)
    def workspace(request: Request):
        return page(request, "workspace.html", mock=False, mode_label="")

    @app.get("/mockup", response_class=HTMLResponse)
    def mockup(request: Request, state: str = "story"):
        if state not in MOCK_STATES:
            return PlainTextResponse("unknown state; choose one of: " + ", ".join(MOCK_STATES), status_code=404)
        return page(request, "workspace.html", mock=True, mode_label="Mock-up with sample data")

    # ---- reading ------------------------------------------------------------------------------

    @app.get("/api/workspace")
    def api_workspace():
        provider, job = _provider(), jobs.status()
        reason = None if session_script else why_not_live(provider)
        session = current()
        running = bool(session and session.process.poll() is None)
        if job and job["running"] and not session:
            reason = "busy"
        lost = None
        if session and not running and job["failed"]:
            lost = without_key(store.log_tail(session.path, lines=1)) or "The program that ran the session stopped."
        seed = seed_values()
        return {
            "cases": [case | {"expected": expected(case["setup"])} for case in load_cases().values()], "default_case": DEFAULT_CASE,
            "parts": seed["parts"], "work_orders": {k: v["title"] for k, v in seed["work_orders"].items()},
            "model": "scripted test model" if session_script else provider.shown if provider else "",
            "plan": bool(provider and provider.plan and not session_script),
            "limit_usd": limits.DEFAULT_LIMIT_USD, "max_limit_usd": limits.MAX_LIMIT_USD,
            "blocked": reason, "blocked_text": REFUSALS.get(reason, ""),
            "job": {"name": job["name"], "page": job["page"]} if reason == "busy" else None,
            "session": session_state(session) if running else None, "lost": lost,
        }

    @app.post("/api/workspace/expected")
    async def api_expected(request: Request):
        if (refused := checked(request, None)) is not None:
            return refused
        try:
            data = await _body(request)
            setup = merged(validate(data.get("setup")))
        except ValueError as error:                  # SetupError is one
            return _error(str(error), 400)
        case_id = data.get("case_id")
        return {"revision": data.get("revision"), "expected": expected(setup),
                "title": title_for(case_id if isinstance(case_id, str) else None, setup)}

    @app.get("/api/session/{session_id}/events")
    async def api_events(session_id: str, after: int = 0, wait: float = WAIT_S):
        """New events as soon as they are written. `ended` says that nothing more will come."""
        if (job := current(session_id)) is None or after < 0:
            return _error("this session is not the dashboard's session", 404)
        deadline = time.monotonic() + min(max(wait, 0.0), WAIT_S)
        while True:
            ended = job.process.poll() is not None    # looked at before the file: its last lines are not missed
            events, offset = read_after(job.folder, after)
            if events or ended or time.monotonic() > deadline:
                reason = "" if not ended or job.process.returncode == 0 else without_key(store.log_tail(job.path, lines=4))
                return {"events": events, "offset": offset, "ended": ended, "reason": reason}
            await asyncio.sleep(LOOK_EVERY_S)

    # ---- acting -------------------------------------------------------------------------------

    @app.post("/session/start")
    async def start(request: Request):
        if (refused := checked(request, None)) is not None:
            return refused
        if not session_script and (reason := why_not_live(_provider())) is not None:
            return _error(REFUSALS[reason], 409)
        try:
            data = await _body(request)
            # The limit and the speed go through the same check as the commands that change them later.
            usd = inbox.validate({"id": "x", "type": "limit", "usd": data.get("limit_usd", limits.DEFAULT_LIMIT_USD)})["usd"]
            pace = inbox.validate({"id": "x", "type": "speed", "pace": data.get("pace", "normal")})["pace"]
            chosen = inbox.validate({"id": "x", "type": "case", "case_id": data.get("case_id"), "setup": data.get("setup")})
        except ValueError as error:
            return _error(str(error), 400)
        begin = {"mode": SCRIPTED if session_script else LIVE, "limit_usd": usd, "pace": pace, "case_id": chosen["case_id"],
                 "setup": merged(chosen["setup"]), "run": data.get("run") is True}
        if session_script:
            begin |= {"script": str(session_script), "hooks": session_hooks or {}}
        try:
            job = await asyncio.to_thread(jobs.start_session, begin)
        except JobRefused as error:
            return _error(str(error), 409)
        return {"session": job.folder.name}

    @app.post("/session/{session_id}/command")
    async def command(request: Request, session_id: str):
        if (refused := checked(request, None)) is not None:
            return refused
        try:
            data = await _body(request)
            text = json.dumps(data, ensure_ascii=False)
            if any(key in text for key in all_keys(_settings())):
                return _error("Your message contains the API key. It was not sent or stored.", 400)
            valid = inbox.validate(data)
        except (CommandError, SetupError, ValueError) as error:
            return _error(str(error), 400)
        if valid["type"] == "end":
            return _error("use End session", 400)

        def add():
            with lock:
                job = current(session_id)
                if job is None or job.stopped or job.process.poll() is not None:
                    return _error("this session is not running any more", 409)
                seen = received.setdefault(session_id, set())
                if valid["id"] in seen:
                    return {"received": "already"}
                inbox.append(job.folder, valid)
                seen.add(valid["id"])
                return {"received": "now"}

        return await asyncio.to_thread(add)

    @app.post("/session/{session_id}/end")
    async def end(request: Request, session_id: str):
        if (refused := checked(request, None)) is not None:
            return refused
        if current(session_id) is None:
            return _error("this session is not running any more", 409)
        try:
            jobs.end_session(f"sessions/{session_id}")
        except JobRefused as error:
            return _error(str(error), 409)
        return {"ending": True}
