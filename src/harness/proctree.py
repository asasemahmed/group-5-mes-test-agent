"""Find and stop whole process trees, the same way on macOS and Windows (psutil)."""

import json
import os
import threading
import time

import psutil

OWNER_ENV = "MES_JOB_OWNER"  # set by the dashboard for the jobs it starts


def alive_descendants(pid: int) -> list[int]:
    """Process ids of all living children, grandchildren, ... of `pid`."""
    try:
        return [child.pid for child in psutil.Process(pid).children(recursive=True) if child.is_running()]
    except psutil.NoSuchProcess:
        return []


def kill_tree(pid: int, grace: float = 3.0) -> list[int]:
    """Stop `pid` and all its descendants: ask first, then force after `grace` seconds.

    Returns the ids of processes that are still alive afterwards (normally none).
    """
    try:
        root = psutil.Process(pid)
        processes = root.children(recursive=True) + [root]
    except psutil.NoSuchProcess:
        return []

    for process in processes:
        try:
            process.terminate()
        except psutil.NoSuchProcess:
            pass
    _, alive = psutil.wait_procs(processes, timeout=grace)
    for process in alive:
        try:
            process.kill()
        except psutil.NoSuchProcess:
            pass
    _, still_alive = psutil.wait_procs(alive, timeout=grace)
    return [process.pid for process in still_alive]


def identity(pid: int) -> dict:
    """What identifies a process beyond its id, which the system may reuse later."""
    return {"pid": pid, "create_time": psutil.Process(pid).create_time()}


def is_same_process(saved: dict) -> bool:
    """True if the process saved with identity() is still running (and not a reused id)."""
    try:
        process = psutil.Process(saved["pid"])
        return process.is_running() and abs(process.create_time() - saved["create_time"]) < 0.01
    except (psutil.NoSuchProcess, KeyError):
        return False


def owner_env() -> dict:
    """Environment entry that names this process as the owner of a job it starts."""
    return {OWNER_ENV: json.dumps(identity(os.getpid()))}


def watch_owner(on_gone, environ=None, poll_s: float = 1.0) -> bool:
    """If this process was started as a job of a dashboard, call `on_gone` once when that
    dashboard is gone, however it ended (killed, crashed, window closed). A job started from
    a terminal has no owner: nothing is watched and False is returned."""
    try:
        owner = json.loads((os.environ if environ is None else environ)[OWNER_ENV])
    except (KeyError, ValueError):
        return False
    if not isinstance(owner, dict):
        return False

    def watch():
        while is_same_process(owner):
            time.sleep(poll_s)
        on_gone()

    threading.Thread(target=watch, name="owner-watch", daemon=True).start()
    return True
