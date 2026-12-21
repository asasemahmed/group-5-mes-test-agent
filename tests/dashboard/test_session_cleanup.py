"""Whatever happens to a session's worker, nothing of it is left behind (design 5.8)."""

import json
import socket
import time
from urllib.parse import urlparse

import psutil
import pytest

from src.dashboard.jobs import JobManager
from src.harness.proctree import alive_descendants, is_same_process
from src.workspace.inbox import append
from tests.workspace.conftest import setup_of


@pytest.fixture
def manager(tmp_path):
    script = tmp_path / "script.json"
    script.write_text(json.dumps({"replies": []}), encoding="utf-8")
    made = JobManager(tmp_path / "reports")
    made.begin = lambda **hooks: made.start_session({"mode": "scripted", "script": str(script), "limit_usd": 0.25, "pace": "fast",
                                                     "hooks": hooks, "setup": setup_of(), "case_id": None, "run": False})
    yield made
    made.shutdown()


def until(condition, timeout=15.0, message="it did not happen"):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if (found := condition()):
            return found
        time.sleep(0.02)
    raise AssertionError(message)


def events(job, type_):
    path = job.folder / "events.jsonl"
    return [line for line in path.read_text(encoding="utf-8").splitlines() if f'"type": "{type_}"' in line] if path.exists() else []


def state(job):
    try:
        return json.loads((job.folder / "session.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def port_of(mes):
    """The port the mini MES listens on (on Windows its process can be a child of the recorded one)."""
    process = psutil.Process(mes["pid"])
    found = [c.laddr.port for p in [process, *process.children(recursive=True)] for c in p.net_connections() if c.status == psutil.CONN_LISTEN]
    return found[0]


def assert_nothing_left(manager, job, noted, port=None):
    until(lambda: not manager.status()["running"], timeout=5, message="the job does not count as ended")
    database = str(job.folder / "mes" / "mes.db")
    assert not [p for p in noted if is_same_process(p)]
    assert not [p for p in psutil.process_iter(["cmdline"]) if database in (p.info["cmdline"] or [])]
    if port:
        with socket.socket() as sock:
            assert sock.connect_ex(("127.0.0.1", port)) != 0


def noted(job):
    found = []
    for pid in [job.process.pid, *alive_descendants(job.process.pid)]:
        try:
            found.append({"pid": pid, "create_time": psutil.Process(pid).create_time()})
        except psutil.NoSuchProcess:
            pass
    return found


def test_killed_when_idle(manager):
    job = manager.begin()
    until(lambda: events(job, "state_applied"))
    before, port = noted(job), port_of(state(job)["mes"])
    assert len(before) >= 3
    job.process.kill()
    assert_nothing_left(manager, job, before, port)


def test_killed_while_it_starts(manager):
    job = manager.begin(slow_home_s=5)
    mes = until(lambda: state(job).get("mes"))
    before = noted(job)
    job.process.kill()
    assert_nothing_left(manager, job, [*before, mes])


def test_killed_during_a_fresh_world(manager):
    job = manager.begin(slow_home_s=1.0)
    until(lambda: events(job, "state_applied"))
    old = state(job)["mes"]
    append(job.folder, {"id": "a", "type": "apply", "case_id": None, "setup": {"test": {"type": "inspect", "part_id": "SEN-015"}}})
    until(lambda: state(job)["mes"] != old)
    before = noted(job)
    job.process.kill()
    assert_nothing_left(manager, job, [*before, old])


def test_a_stuck_worker_is_ended(manager):
    job = manager.begin()
    until(lambda: events(job, "state_applied"))
    manager.heartbeat_limit_s = 3.0                  # only now: there is no heartbeat while the browser starts
    before = noted(job)
    psutil.Process(state(job)["worker"]["pid"]).suspend()
    until(lambda: job.process.poll() is not None, message="the stuck worker was not ended")
    assert_nothing_left(manager, job, before)


def test_end_session_does_not_wait_for_a_stuck_worker(manager):
    job = manager.begin()
    until(lambda: events(job, "state_applied"))
    before = noted(job)
    psutil.Process(state(job)["worker"]["pid"]).suspend()
    asked = time.monotonic()
    manager.end_session(job.path)
    until(lambda: job.process.poll() is not None)
    assert 2.5 < time.monotonic() - asked < 6
    assert_nothing_left(manager, job, before)
    assert manager.status()["stopped"] and not manager.status()["failed"]


def test_the_url_of_a_session_is_the_workspace(manager):
    job = manager.begin()
    assert manager.status()["page"] == "/" and manager.status()["name"] == "Live session" and urlparse(job.path).path.startswith("sessions/")


@pytest.mark.parametrize("which", ["launcher", "interpreter"])
def test_a_launcher_or_its_interpreter_is_killed_alone(manager, which):
    """In a Windows virtual environment python.exe only starts the real interpreter as its child."""
    job = manager.begin()
    until(lambda: events(job, "state_applied"))
    interpreter = state(job)["worker"]["pid"]
    if interpreter == job.process.pid:
        pytest.skip("this Python has no launcher")
    before, port = noted(job), port_of(state(job)["mes"])
    psutil.Process(job.process.pid if which == "launcher" else interpreter).kill()
    assert_nothing_left(manager, job, before, port)
