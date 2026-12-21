"""Fixtures for the live session: a real worker process with the scripted model (no cost)."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import psutil
import pytest

from src.config import ROOT
from src.harness.proctree import alive_descendants, kill_tree, owner_env
from src.workspace.events import read_after
from src.workspace.inbox import append
from src.workspace.session import confirm_registration
from src.workspace.setup import merged, validate

ISSUE = {"type": "issue", "part_id": "BELT-010", "qty": 2, "work_order_id": "WO-2026-0903"}
MARKER = "sk-marker-0123456789"


def setup_of(**changes) -> dict:
    """A complete setup: the data files' values, a normal issue, and `changes`."""
    return merged(validate({"test": ISSUE} | changes))


def kill_page(pid: int) -> None:
    """Kill the browser's page processes below `pid`. Others may end while this looks at them."""
    for process in psutil.Process(pid).children(recursive=True):
        try:
            if "--type=renderer" in " ".join(process.cmdline()):
                process.kill()
        except psutil.Error:
            pass


class Worker:
    """One session process, started the way the dashboard starts it."""

    def __init__(self, folder: Path, replies: list[dict] | None = None, cost: float = 0.0, setup: dict | None = None,
                 hooks: dict | None = None, register: bool = True, env: dict | None = None, limit: float = 0.25,
                 pace: str = "fast", **start):
        self.folder = folder
        folder.mkdir(parents=True)
        self.script = folder.parent / f"{folder.name}-script.json"
        self.script.write_text(json.dumps({"cost_usd": cost, "replies": replies or []}, ensure_ascii=False), encoding="utf-8")
        (folder / "start.json").write_text(json.dumps(
            {"mode": "scripted", "script": str(self.script), "limit_usd": limit, "pace": pace, "hooks": hooks or {},
             "setup": setup or setup_of(), "case_id": None} | start), encoding="utf-8")
        self.log = open(folder / "session.log", "w", encoding="utf-8")
        environment = os.environ | {"PYTHONUNBUFFERED": "1", "OPENROUTER_API_KEY": MARKER} | owner_env() | (env or {})
        self.process = subprocess.Popen([sys.executable, "-m", "src.workspace.session", str(folder)], cwd=ROOT,
                                        stdout=self.log, stderr=subprocess.STDOUT, env=environment)
        self._sent = 0
        if register:
            self.until(lambda: confirm_registration(folder), "the worker did not register")

    # ---- looking -----------------------------------------------------------------------------

    def events(self, *types: str) -> list[dict]:
        found, _ = read_after(self.folder, 0)
        return [e for e in found if e["type"] in types] if types else found

    def until(self, condition, message: str = "it did not happen", timeout: float = 20.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if (found := condition()):
                return found
            time.sleep(0.02)
        log = (self.folder / "session.log").read_text(encoding="utf-8")[-2000:]
        raise AssertionError(f"{message}; last events: {[(e['type'], e) for e in self.events()[-4:]]}; log: {log}")

    def wait_for(self, type_: str, count: int = 1, timeout: float = 20.0, **fields) -> dict:
        """The `count`-th event of this type with these fields."""
        def found():
            hits = [e for e in self.events(type_) if all(e.get(k) == v for k, v in fields.items())]
            return hits[count - 1] if len(hits) >= count else None
        return self.until(found, f"no event {type_} {fields} (number {count})", timeout)

    def ready(self) -> dict:
        return self.wait_for("state_applied")

    def sent(self) -> list[dict]:
        """What reached the scripted model."""
        path = self.folder / "scripted_sent.jsonl"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

    def session(self) -> dict:
        """session.json. Windows refuses to open it in the moment in which the worker replaces it."""
        def read():
            try:
                return json.loads((self.folder / "session.json").read_text(encoding="utf-8"))
            except PermissionError:
                return None

        return self.until(read, "session.json could not be read", timeout=5.0)

    def turn(self, number: int) -> dict:
        self.wait_for("turn_ended", turn=number)
        path = self.folder / "turns" / f"t{number:02d}" / "turn.json"
        self.until(path.exists, "turn.json is missing")
        return json.loads(path.read_text(encoding="utf-8"))

    # ---- acting ------------------------------------------------------------------------------

    def send(self, type_: str, **fields) -> str:
        self._sent += 1
        command = {"id": fields.pop("id", f"k{self._sent}"), "type": type_, **fields}
        append(self.folder, command)
        return command["id"]

    def say(self, text: str, **fields) -> str:
        return self.send("message", text=text, **fields)

    def end(self) -> None:
        self.send("end")
        assert self.process.wait(timeout=20) == 0, (self.folder / "session.log").read_text(encoding="utf-8")

    def close(self) -> None:
        if self.process.poll() is None:
            for pid in alive_descendants(self.process.pid):
                kill_tree(pid, grace=0.2)
            kill_tree(self.process.pid, grace=0.5)
        self.log.close()


@pytest.fixture
def worker(tmp_path):
    """Start workers with worker(replies, ...); all of them are gone after the test."""
    started = []

    def start(replies: list[dict] | None = None, **options) -> Worker:
        started.append(Worker(tmp_path / f"s{len(started) + 1}", replies, **options))
        return started[-1]

    yield start
    for one in started:
        one.close()


def click(name: str, message: str | None = None, **more) -> dict:
    return {"for_message": message, "thought": f"I open {name}.", "action": "click", "element_name": name, **more}


def reply(text: str, message: str | None = None, **more) -> dict:
    return {"for_message": message, "action": "reply", "text": text, **more}
