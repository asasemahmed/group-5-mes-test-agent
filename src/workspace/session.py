"""The session worker: one process that keeps a mini MES and a browser page open for a chat.

Started by the dashboard only:  python -m src.workspace.session <session folder>

    main        start: register, watch the owner, open the browser
    World       one mini MES with the chosen numbers and one browser page; replaced as a whole
    Session     the command loop, the turns, the queue and the shutdown

Everything that touches Playwright, every file and every event belongs to the main thread. It
never sleeps plainly: each wait is a row of short waits inside the page, so the live picture
keeps coming, and between them `checkpoint` takes commands and looks at the clock (design 5.1).
"""

import json
import os
import re
import sys
import time
from collections import deque
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

from src.agent.actuator import Actuator
from src.agent.loop import run_agent
from src.agent.observer import Observer
from src.agent.presenter import FRAME_FILE, LIVE_DIR, LiveFeed
from src.config import load_settings
from src.harness.evidence import EvidenceRecorder
from src.harness.mes_instance import MesInstance
from src.harness.proctree import alive_descendants, identity, is_same_process, kill_tree, watch_owner
from src.harness.records import TRACE_FILE, USAGE_FILE, append_jsonl, read_json, write_json_atomic
from src.workspace import limits
from src.workspace.agent import ChatPlanner
from src.workspace.cases import title_for
from src.workspace.events import EventWriter, scrub
from src.workspace.expect import expected
from src.workspace.inbox import Inbox
from src.workspace.model import BillingProblem, Budget, CostLimit, LiveTransport, ScriptedTransport, SessionModel
from src.workspace.oracle import DataCheck, Snapshot, TurnNotes, case_verdict, snapshot
from src.workspace.provider import SCRIPTED, Provider, all_keys, choose
from src.workspace.setup import merged, public, test_text, write_numbers
from src.workspace.stage import Stage

START_FILE, SESSION_FILE, REGISTERED_FILE, BEAT_FILE = "start.json", "session.json", "registered", "beat"
VIEW = {"width": 1280, "height": 800}
FIRST_PICTURE_S = 2.0
BEAT_EVERY_S = 0.25
PRESS_APPLY = "Press Apply for a fresh browser and mini MES"
NO_MORE_TURNS = "This session has reached its last turn. Start a new session."
LIVE = "live"            # the other mode is SCRIPTED: the test model, without cost


class Interrupted(Exception):
    """The turn was ended by a command: "stop" or "end"."""


class TurnTimeout(Exception):
    pass


class WorldGone(Exception):
    """The browser page or the mini MES is no longer usable."""


# ---- registration (design 5.8): the dashboard knows this process before it has any child ---------------


def confirm_registration(folder: Path | str) -> dict | None:
    """Dashboard side: the worker's identity once it has written it; from then on it may go on."""
    folder = Path(folder)
    try:
        worker = read_json(folder / SESSION_FILE)["worker"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not is_same_process(worker):
        return None
    write_json_atomic(folder / REGISTERED_FILE, {"pid": worker["pid"]})
    return worker


def _wait_for_registration(folder: Path) -> bool:
    deadline = time.monotonic() + limits.REGISTRATION_TIMEOUT_S
    while time.monotonic() < deadline:
        try:
            if read_json(folder / REGISTERED_FILE).get("pid") == os.getpid():
                return True
        except (OSError, ValueError, AttributeError):
            pass
        time.sleep(0.05)
    return False


def _version(path: Path) -> int:
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return 0


# ---- the world of a test ---------------------------------------------------------------------------------


class World:
    """A fresh mini MES with the numbers of a setup, and one browser page on it."""

    def __init__(self, folder: Path, number: int, setup: dict, browser, hooks: dict):
        self.folder, self.setup, self.browser, self.hooks = folder, setup, browser, hooks
        self.mes = MesInstance(folder / "mes", run_id=f"{folder.name}-{number}", defects={setup["bug"]} if setup["bug"] else ())
        self.recorder = EvidenceRecorder()
        self.context = self.page = self.feed = None
        self.gone = ""            # why the page cannot be used any more, or ""
        self._closing = False

    def open(self, on_mes_started) -> None:
        if self.hooks.get("fail_mes_start", 0) > 0:
            self.hooks["fail_mes_start"] -= 1
            raise WorldGone("the mini MES did not start (test hook)")
        self.mes.start()
        on_mes_started(identity(self.mes.pid))
        write_numbers(self.mes.db_path, self.setup)
        self.context = self.browser.new_context(viewport=VIEW)
        # The agent's browser reaches this mini MES and nothing else, not even an older one.
        self.context.route(re.compile(rf"^(?!{re.escape(self.mes.base_url)}/)"), lambda route: route.abort())
        self.page = self.context.new_page()
        self.page.set_default_timeout(limits.PAGE_TIMEOUT_MS)
        self.page.on("crash", lambda *_: self._lost("the browser page crashed"))
        self.page.on("close", lambda *_: self._lost("the browser page was closed"))
        self.recorder.attach(self.page)
        self._first_picture()

    def _lost(self, why: str) -> None:
        if not self._closing:
            self.gone = self.gone or why

    def _first_picture(self) -> None:
        """Load the home page, then start the live picture. The first picture shows the loaded page:
        a screenshot, or failing that a new picture of the screencast (design 5.6, step 6)."""
        time.sleep(self.hooks.get("slow_home_s", 0))
        self.page.goto(f"{self.mes.base_url}/", timeout=10_000)
        self.feed = LiveFeed(self.folder)
        frame = self.folder / LIVE_DIR / FRAME_FILE
        old = _version(frame)
        if not self.hooks.get("no_pictures"):
            self.feed.start_screencast(self.page)
            temporary = frame.with_name("first.tmp")
            try:
                temporary.write_bytes(self.page.screenshot(type="jpeg", quality=80))
            except PlaywrightError:
                temporary = None
        else:
            temporary = None
        deadline = time.monotonic() + FIRST_PICTURE_S
        while time.monotonic() < deadline:
            if temporary is not None:
                try:
                    os.replace(temporary, frame)      # on Windows it can fail while the dashboard reads the old one
                    return
                except OSError:
                    pass
            elif _version(frame) != old:
                return
            self.page.wait_for_timeout(limits.SLICE_MS)
        raise WorldGone("there is no picture of the browser")

    def look(self) -> Snapshot:
        """The oracle's snapshot of this world."""
        if self.hooks.get("unreadable") and self.hooks["unreadable"].pop(0):
            return Snapshot(problem="the API did not answer (test hook)")
        time.sleep(self.hooks.get("slow_oracle_s", 0))
        return snapshot(self.setup, self.mes.db_path, self.mes.base_url, self.browser,
                        [s.fields for s in self.recorder.submissions])

    def close(self) -> None:
        """Close everything. A page that is gone never answers "stop the screencast", so it is not
        asked; closing its context ends the screencast too."""
        self._closing = True
        stop_feed = self.feed.stop if self.feed is not None and not self.gone else (lambda: None)
        for close in (stop_feed, lambda: self.context and self.context.close(), self.mes.stop):
            try:
                close()
            except Exception:  # noqa: BLE001 - e.g. the page is gone already; everything else is still closed
                pass


# ---- the session ---------------------------------------------------------------------------------------------


class Session:
    def __init__(self, folder: Path, start: dict, provider: Provider, keys: tuple[str, ...], settings, playwright):
        self.folder, self.start, self.keys, self.playwright = folder, start, keys, playwright
        self.hooks = dict(start.get("hooks") or {}) if start["mode"] == SCRIPTED else {}   # for the tests only
        self.events, self.inbox = EventWriter(folder, keys), Inbox(folder)
        self.mode, self.pace = start["mode"], start.get("pace") or "normal"
        if self.mode == SCRIPTED:
            provider = Provider(SCRIPTED, "scripted test model", (0.15, 0.50), plan=bool(self.hooks.get("plan")))
        self.model_name, self.plan = provider.shown, provider.plan
        self.headless = settings.headless_mode
        self.worker = identity(os.getpid())
        self.budget = Budget(start["limit_usd"], on_change=lambda **amounts: self.emit("budget", **amounts))
        transport = LiveTransport(provider) if self.mode == LIVE else ScriptedTransport(start["script"], folder, keys)
        self.model = SessionModel(transport, self.budget, provider, emit=self.emit, keys=keys,
                                  ledger=folder / USAGE_FILE, wait=self.wait, checkpoint=self.checkpoint,
                                  temperature=settings.llm_temperature)
        self.planner = ChatPlanner(self.model, {}, keys)
        self.browser = self.world = self.data_check = None
        self.setup, self.case_id, self.title = start["setup"], start.get("case_id"), ""
        self.worlds = self.turn = 0
        self.announced = False                      # session_started was emitted
        self.status = "starting"
        self.waiting: deque[dict] = deque()         # messages that wait for their turn
        self.next_world: dict | None = None         # an "apply" or "case" command
        self.failed: dict | None = None             # the last turn, if its message may be sent again
        self.working = False                        # a turn is under way
        self.stop_asked = False
        self.deadline = 0.0
        self.ending = ""
        self.mes_identity: dict | None = None
        self.born = self.last_command = time.monotonic()
        self._beaten = 0.0

    # ---- files -----------------------------------------------------------------------------

    def emit(self, type_: str, /, **data) -> None:
        self.events.emit(type_, **data)

    def save(self) -> None:
        """session.json: what the dashboard and a newly opened page need to know, as a whole."""
        write_json_atomic(self.folder / SESSION_FILE, scrub(
            {"id": self.folder.name, "status": self.status, "mode": self.mode, "model": self.model_name, "plan": self.plan, "pace": self.pace,
             "turn": self.turn, "title": self.title, "case_id": self.case_id, "setup": self.setup,
             "money": self.budget.amounts(), "worker": self.worker, "mes": self.mes_identity, "ended": self.ending or None},
            self.keys))

    # ---- waiting and commands ----------------------------------------------------------------

    def wait(self, ms: float) -> None:
        """Wait inside the page, so pictures and browser events keep coming; without a usable page
        a plain sleep. A checkpoint in every slice."""
        end = time.monotonic() + ms / 1000
        while True:
            self.checkpoint()
            left = (end - time.monotonic()) * 1000
            if left <= 0:
                return
            pause = min(left, limits.SLICE_MS)
            if self.world is None:
                time.sleep(pause / 1000)
                continue
            try:
                self.world.page.wait_for_timeout(pause)
            except PlaywrightError:
                self.world.gone = self.world.gone or "the browser page does not answer"

    def checkpoint(self) -> None:
        """Heartbeat, late answers, commands, limits. Raises when the running turn must end."""
        now = time.monotonic()
        if now - self._beaten >= BEAT_EVERY_S:
            (self.folder / BEAT_FILE).touch()
            self._beaten = now
        self.model.collect()
        while (command := self.inbox.next()) is not None:      # all of them: a "stop" may stand behind messages
            self.last_command = now
            self._take(command)
        if self.world is not None and self.world.gone:
            why = self.world.gone
            self._lose_world(why)
            if self.working:
                raise WorldGone(why)
        if self.working:
            if self.ending:
                raise Interrupted("end")
            if self.stop_asked:
                raise Interrupted("stop")
            if now > self.deadline:
                raise TurnTimeout()
        elif not self.ending:
            if now - self.born > self.hooks.get("max_age_s", limits.MAX_AGE_S):
                self.ending = "age"
            elif now - self.last_command > self.hooks.get("max_idle_s", limits.MAX_IDLE_S):
                self.ending = "idle"

    def _refuse(self, command: dict, why: str) -> None:
        self.emit("notice", level="warn", text=why, command=command.get("id"))

    def _take(self, command: dict) -> None:
        kind = command["type"]
        busy = self.working or bool(self.waiting) or self.next_world is not None
        if kind == "refused":
            self._refuse(command, command["reason"])
        elif kind == "speed":
            self.pace = command["pace"]
            self.emit("speed", pace=self.pace)
        elif kind == "limit":
            self.budget.set_limit(command["usd"])
        elif kind == "stop":
            self.stop_asked = self.stop_asked or (self.working and command["turn"] == self.turn)   # a late one is ignored
        elif kind == "end":
            self.ending = "user"
        elif kind == "message":
            if self.world is None and self.next_world is None:
                self._refuse(command, PRESS_APPLY)
            elif self.turn + len(self.waiting) >= limits.MAX_TURNS:
                self._refuse(command, NO_MORE_TURNS)
            elif len(self.waiting) >= limits.MAX_QUEUED:
                self._refuse(command, f"Not sent: {limits.MAX_QUEUED} messages are waiting already.")
            else:
                if busy:
                    self.emit("queued", id=command["id"], text=command["text"])
                self.waiting.append({"id": command["id"], "text": command["text"]})
        elif kind in ("apply", "case"):
            if busy:
                self._refuse(command, "The agent is working. Stop it first, or wait until it has finished.")
            elif kind == "case" and self.turn >= limits.MAX_TURNS:
                self._refuse(command, NO_MORE_TURNS)
            else:
                self.next_world = command
        elif kind == "retry":
            if busy or self.failed is None or self.failed["turn"] != command["turn"]:
                self._refuse(command, "This message cannot be tried again. Send it once more.")
            else:
                self.waiting.append({"id": command["id"], "text": self.failed["text"]})

    # ---- a fresh world (design 5.6) --------------------------------------------------------------

    def _lose_world(self, why: str) -> None:
        """There is no usable page any more: only a fresh world repairs that."""
        if self.world is not None:
            self.world.gone = self.world.gone or why
            self.world.close()
        self.world, self.failed, self.status = None, None, "needs_reset"
        self.save()
        self.emit("reset_needed", reason=why)

    def fresh_world(self, reason: str, setup: dict, case_id: str | None) -> bool:
        """Close the old mini MES and page, open new ones with these numbers. False if that failed."""
        started = time.monotonic()
        self.setup, self.case_id, self.title = setup, case_id, title_for(case_id, setup)
        self.failed, self.status = None, "starting"
        self.emit("reset_started", reason=reason)
        if self.world is not None:
            self.world.close()
            self.world = None
        self.worlds += 1

        def mes_started(who: dict) -> None:
            self.mes_identity = who
            self.save()

        world = None
        try:
            if self.browser is None or not self.browser.is_connected():
                self.browser = self.playwright.chromium.launch(headless=self.headless)
            world = World(self.folder, self.worlds, setup, self.browser, self.hooks)
            world.open(mes_started)
            first = world.look()
        except Exception as error:  # noqa: BLE001 - whatever failed, the worker goes on without a world
            if world is not None:
                world.close()
            self._lose_world(scrub(str(error).splitlines()[0][:200] if str(error) else type(error).__name__, self.keys))
            return False
        self.world, self.data_check = world, DataCheck(setup, first)
        self.planner.known = public(setup)
        if self.planner.conversation:
            self.planner.remember("Note", "the data was reset by the user. Earlier issues are gone.")
        self.status = "ready"
        self.save()
        if not self.announced:
            self.announced = True
            self.emit("session_started", mode=self.mode, model=self.model_name, plan=self.plan, pace=self.pace, setup=setup,
                      limit_usd=self.budget.limit / 1e6)
        self.emit("state_applied", setup=setup, bug=setup["bug"], expected=expected(setup), title=self.title,
                  case_id=case_id, ms=round((time.monotonic() - started) * 1000))
        if not first.readable:
            self.emit("notice", level="warn", text=f"The data could not be read at the start: {first.problem}.")
        return True

    # ---- one turn (design 5.7) ---------------------------------------------------------------------

    def run_turn(self, text: str, command: str | None, is_test: bool = False) -> None:
        self.turn += 1
        turn, world, recorder = self.turn, self.world, self.world.recorder
        folder = self.folder / "turns" / f"t{turn:02d}"
        folder.mkdir(parents=True, exist_ok=True)
        shown, message, part_id = text, text, ""
        if is_test:
            precondition, task = test_text(public(self.setup))
            shown = f"{precondition}\n{task}"
            message = f"Test case\nPrecondition: {precondition}\nTask: {task}"
            part_id = self.setup["test"]["part_id"]
        sent_before, seen_before = len(recorder.submissions), len(recorder.sightings)
        started = time.monotonic()
        self.failed, self.stop_asked, self.status = None, False, "working"
        self.deadline = started + self.hooks.get("turn_seconds", limits.TURN_SECONDS)
        self.model.turn, self.model.step, self.model.failure, self.model.spent_in_turn = turn, 0, "", 0
        self.planner.last_reply = None
        self.planner.on_request = lambda request: append_jsonl(folder / "requests.jsonl", scrub({"text": request}, self.keys))
        self.save()
        self.emit("turn_started", turn=turn, command=command, source="case" if is_test else "chat", text=shown,
                  case_id=self.case_id if is_test else None, title=self.title if is_test else None,
                  expected=expected(self.setup) if is_test else None)
        stage = Stage(world.page, turn=turn, emit=self.emit, wait=lambda s: self.wait(s * 1000), checkpoint=self.checkpoint,
                      pace=lambda: limits.PACE[self.pace], model=self.model, recorder=recorder,
                      trace=lambda entry: append_jsonl(folder / TRACE_FILE, scrub(entry, self.keys)))
        self.working = True
        try:
            status, error_kind, detail = self._act(message, part_id, stage, folder)
        finally:
            self.working = False
        reply = self.planner.last_reply if status == "done" else None

        self.planner.remember("User", message)
        if reply:
            self.emit("reply", turn=turn, **reply)
            self.planner.remember("You", reply["text"])
        submissions = recorder.submissions[sent_before:]
        self.planner.remember("Note", self._note(status, stage, submissions))

        oracle_result = None
        if self.ending != "user" and (is_test or stage.acted):
            oracle_result = self._ask_oracle(turn, is_test, reply, detail if status != "done" else "",
                                             TurnNotes(submissions, recorder.sightings[seen_before:], stage.blocked_forms,
                                                       stage.pages_shown), world)
        if status != "done" and not is_test and not submissions and self.world is not None:
            self.failed = {"turn": turn, "text": text}
        self.status = "ready" if self.world is not None else "needs_reset"
        cost = self.model.spent_in_turn / 1e6
        ms = {"total": round((time.monotonic() - started) * 1000)}
        ms |= {name: sum(step[f"{name}_ms"] for step in stage.steps) for name in ("model", "browser", "shown")}
        self.emit("turn_ended", turn=turn, status=status, error_kind=error_kind, detail=detail, steps=stage.last_step,
                  submitted=bool(submissions), can_retry=self.failed is not None, ms=ms, cost_usd=cost,
                  spent_usd=self.budget.spent / 1e6)
        write_json_atomic(folder / "turn.json", scrub(
            {"turn": turn, "source": "case" if is_test else "chat", "text": shown, "title": self.title if is_test else None,
             "setup": self.setup, "pace": self.pace, "status": status, "error_kind": error_kind, "detail": detail, "reply": reply,
             "steps": stage.steps, "ms": ms, "cost_usd": cost, "submissions": [s.fields for s in submissions],
             "blocked_forms": stage.blocked_forms, "pages_shown": stage.pages_shown, "oracle": oracle_result}, self.keys))
        self.save()

    def _act(self, message: str, part_id: str, stage: Stage, folder: Path) -> tuple[str, str | None, str]:
        """Let the agent work. Returns (status, error kind, what happened in words)."""
        actuator = Actuator(stage.page)
        if self.hooks.get("slow_action_s"):
            actuator = _SlowActuator(actuator, self.hooks["slow_action_s"])
        try:
            result = run_agent(message, part_id, stage.page, self.planner, Observer(folder), actuator, stage.recorder,
                               max_retries=limits.MAX_RETRIES, max_steps=limits.MAX_STEPS, deadline=self.deadline,
                               on_attempt=stage.on_attempt, presenter=stage)
            self.checkpoint()                              # an answer after the deadline or a "Stop" does not count
        except Interrupted:
            return "stopped", None, "the user stopped it"
        except TurnTimeout:
            return "error", "timeout", "the time for this turn ran out"
        except CostLimit as error:
            return "limit", None, str(error)
        except BillingProblem as error:
            return "error", "billing", str(error)
        except (WorldGone, PlaywrightError) as error:      # the page died, or the loop could not read it
            if self.world is not None:
                try:
                    stage.page.evaluate("1")
                    return "error", "browser", scrub(str(error).splitlines()[0][:200], self.keys)
                except PlaywrightError:
                    self._lose_world("the browser page does not answer")
            return "error", "page_gone", "the browser page is gone"
        if result.status == "done":
            return "done", None, ""
        kind, words = result.error_kind, {"step_limit": "the agent needed too many steps", "timeout": "the time for this turn ran out",
                                          "step_retries_exhausted": f"a step failed too often ({result.error})"}
        if kind == "model_unreachable" and self.model.failure != "network":
            kind = "model_failed"
        return "error", kind, words.get(kind, scrub(result.error, self.keys))

    def _note(self, status: str, stage: Stage, submissions: list) -> str:
        """What the next turns must know, written by the worker and not by the model (design 6.6)."""
        notes = {"stopped": "The user stopped you.", "done": ""}.get(status, "You did not finish this message.")
        if stage.acted:
            notes += f" You did {stage.acted} browser actions."
        for sent in submissions:
            fields = sent.fields
            notes += (f" You already submitted the issue form ({fields.get('part_id')}, quantity {fields.get('qty')}, "
                      f"{fields.get('work_order_id')}). Do not submit it again unless the user asks for another issue.")
        return notes.strip() or "You answered without using the application."

    def _ask_oracle(self, turn: int, is_test: bool, reply: dict | None, unfinished: str, notes: TurnNotes, world: World) -> dict:
        self.emit("oracle_start", turn=turn)
        shot = world.look() if self.world is world else Snapshot(problem="the browser and the mini MES are gone")
        case = case_verdict(self.setup, notes, shot, (reply or {}).get("claim"), unfinished) if is_test else None
        result = {"case": case, "agent_verdict": (reply or {}).get("verdict"), "data": self.data_check.look(shot)}
        self.emit("oracle", turn=turn, **result)
        return result

    # ---- the loop ------------------------------------------------------------------------------------

    def run(self) -> None:
        self.save()
        if self.fresh_world("start", self.setup, self.case_id) and self.start.get("run"):
            self.run_turn("", None, is_test=True)
        while not self.ending:
            if self.next_world is not None:
                command, self.next_world = self.next_world, None
                if self.fresh_world(command["type"], merged(command["setup"]), command["case_id"]) and command["type"] == "case":
                    self.run_turn("", command["id"], is_test=True)
            elif self.waiting and self.world is not None:
                message = self.waiting.popleft()
                self.run_turn(message["text"], message["id"])
            else:
                while self.waiting:                        # the world was lost while they waited
                    self._refuse(self.waiting.popleft(), PRESS_APPLY)
                self.wait(limits.SLICE_MS)

    def close(self, reason: str) -> None:
        self.ending = reason
        self.model.close()
        if self.world is not None:
            self.world.close()
            self.world = None
        try:
            if self.browser is not None:
                self.browser.close()
        except PlaywrightError:
            pass
        self.status = "ended"
        self.save()
        self.emit("session_ended", reason=reason)


class _SlowActuator:
    """Test hook: every browser action takes this much longer, without a checkpoint in it."""

    def __init__(self, actuator: Actuator, seconds: float):
        self.actuator, self.seconds = actuator, seconds

    def execute(self, step):
        self.actuator.page.wait_for_timeout(self.seconds * 1000)
        return self.actuator.execute(step)


def _die_with_owner() -> None:
    for pid in alive_descendants(os.getpid()):
        kill_tree(pid, grace=1.0)
    os._exit(3)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: python -m src.workspace.session <session folder>", file=sys.stderr)
        return 2
    folder, keys = Path(args[0]).resolve(), ()
    try:
        settings = load_settings()
        keys = all_keys(settings)
        provider = choose(settings)
        start = json.loads((folder / START_FILE).read_text(encoding="utf-8"))
        (folder / BEAT_FILE).touch()
        write_json_atomic(folder / SESSION_FILE, {"id": folder.name, "status": "starting", "worker": identity(os.getpid())})
        watch_owner(_die_with_owner)
        if not _wait_for_registration(folder):
            print("the dashboard did not register this session", file=sys.stderr)
            return 3
        with sync_playwright() as playwright:
            session = Session(folder, start, provider, keys, settings, playwright)
            try:
                if session.hooks.get("crash"):
                    raise RuntimeError(f"test hook: a crash that names {keys}")
                session.run()
                session.close(session.ending)
            except BaseException:
                session.close("error")
                raise
    except KeyboardInterrupt:
        return 3
    except Exception as error:  # noqa: BLE001 - the last line of defence: nothing with the key is printed
        print(f"{type(error).__name__}: {scrub(str(error), keys)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
