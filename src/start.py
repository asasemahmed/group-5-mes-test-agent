"""Start everything with one command: the dashboard, a mini MES to look at, and a demo if asked.

The short way is ./run.sh (Windows: .\\run.bat): it needs no active virtual environment.

Usage (with the virtual environment active, in the repository folder):
    python -m src.start                    live workspace (port 8000) and a mini MES (port 8080), opened in the browser
    python -m src.start --demo             the same, then the free offline demo (replay of DEMO-01)
    python -m src.start --live             the same, then the demo with the real model (about $0.006)
    python -m src.start --defects DEF-03   the mini MES on port 8080 with a defect switched on

Ctrl+C stops everything this command started. Every command one by one: docs/run.md.
"""

import argparse
import socket
import subprocess
import sys
import time
import webbrowser
from datetime import datetime
from pathlib import Path

from src.config import ROOT, ConfigError, load_settings
from src.dashboard import workspace
from src.harness.proctree import kill_tree
from src.workspace.provider import choose

DASHBOARD_PORT = 8000
MES_PORT = 8080
DEMO_SCENARIO = "DEMO-01"
DEMO_APPROACH = "agent_with_verification"
DEMO_REPLAY = ROOT / "data" / "demo" / "DEMO-01.json"
LIVE_COST = "about $0.006"
RUN_FOLDER_WAIT_S = 60.0


def port_in_use(port: int) -> bool:
    """True if something on this computer already listens on `port`."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def wait_for_port(port: int, process: subprocess.Popen, timeout: float = 30.0) -> bool:
    """Wait until `process` listens on `port`; False if it ended or the time ran out."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if port_in_use(port):
            return True
        if process.poll() is not None:
            return False
        time.sleep(0.2)
    return False


def demo_run_id(now: datetime | None = None) -> str:
    """The same kind of run id the runner gives a run started from a terminal."""
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    return f"{DEMO_SCENARIO}-{DEMO_APPROACH}-defect-{stamp}"


def demo_command(run_dir: Path, live: bool) -> list[str]:
    """The runner command of the demo: offline replay unless `live`."""
    command = [sys.executable, "-m", "src.agent.runner", "--scenario", DEMO_SCENARIO, "--approach", DEMO_APPROACH,
               "--defect", "on", "--demo", "--run-dir", str(run_dir)]
    return command if live else command + ["--fake-llm", str(DEMO_REPLAY)]


def confirm_live() -> bool:
    """Ask before the live demo spends money; anything but yes means no."""
    try:
        settings = load_settings()
    except ConfigError as error:
        print(f"the settings in .env are not valid: {error}", file=sys.stderr)
        return False
    if not settings.openrouter_api_key:
        print("the live demo needs OPENROUTER_API_KEY in .env (see .env.example; an OpenCode key is for the live workspace only); "
              "the offline demo needs none: python -m src.start --demo", file=sys.stderr)
        return False
    try:
        answer = input(f"The live demo calls the real model ({LIVE_COST}, needs internet). Start it? [y/N] ")
    except EOFError:
        return False
    return answer.strip().lower() in ("y", "yes")


def live_model() -> str:
    """Which model the live workspace will use, or why it cannot use one. Never shows a key."""
    try:
        provider = choose(load_settings())
    except ConfigError:
        provider = None
    why = workspace.why_not_live(provider)
    if why:
        return f"live model: none. {workspace.REFUSALS[why]} The offline demo needs none: --demo"
    return f"live model: {provider.shown}"


def start(command: list[str]) -> subprocess.Popen:
    """Start a child in the repository folder with this Python; its output goes to this terminal."""
    return subprocess.Popen(command, cwd=ROOT)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.start",
                                     description="Start the dashboard and a mini MES, and optionally a demo.")
    demo = parser.add_mutually_exclusive_group()
    demo.add_argument("--demo", action="store_true", help="then run the free offline demo (replay of DEMO-01)")
    demo.add_argument("--live", action="store_true",
                      help=f"then run the demo with the real model (needs the key and internet; {LIVE_COST})")
    parser.add_argument("--defects", default="", help="defects of the mini MES on port 8080, e.g. DEF-03")
    parser.add_argument("--no-browser", action="store_true", help="do not open browser tabs")
    args = parser.parse_args(argv)

    if args.live and not confirm_live():
        print("nothing was started")
        return 1

    def show(url: str) -> None:
        print(f"open: {url}", flush=True)
        if not args.no_browser:
            webbrowser.open(url)

    dashboard_url = f"http://127.0.0.1:{DASHBOARD_PORT}"
    mes_url = f"http://127.0.0.1:{MES_PORT}"
    servers: dict[str, subprocess.Popen] = {}
    children: list[subprocess.Popen] = []
    try:
        if port_in_use(DASHBOARD_PORT):
            print(f"dashboard: something already listens on port {DASHBOARD_PORT}; using it as the dashboard")
        else:
            process = start([sys.executable, "-m", "src.dashboard", "--port", str(DASHBOARD_PORT)])
            children.append(process)
            if not wait_for_port(DASHBOARD_PORT, process):
                print("the dashboard did not start; see the lines above", file=sys.stderr)
                return 1
            servers["dashboard"] = process

        if port_in_use(MES_PORT):
            print(f"mini MES: port {MES_PORT} is already in use; not started (the dashboard starts its own for runs)")
            mes_url = None
        else:
            command = [sys.executable, "-m", "src.mes", "--port", str(MES_PORT)]
            process = start(command + (["--defects", args.defects] if args.defects else []))
            children.append(process)
            if wait_for_port(MES_PORT, process):
                servers["mini MES"] = process
            else:
                print("the mini MES did not start; see the lines above (the dashboard works without it)",
                      file=sys.stderr)
                mes_url = None

        if mes_url:
            show(mes_url)
        show(dashboard_url)                      # last, so the live workspace is the tab in front

        print(live_model(), flush=True)

        if args.demo or args.live:
            run_id = demo_run_id()
            run_dir = ROOT / "reports" / "adhoc" / run_id
            print(f"demo: {DEMO_SCENARIO}, {'live with the real model' if args.live else 'offline replay, free'}",
                  flush=True)
            process = start(demo_command(run_dir, live=args.live))
            children.append(process)
            deadline = time.monotonic() + RUN_FOLDER_WAIT_S
            while not run_dir.is_dir() and process.poll() is None and time.monotonic() < deadline:
                time.sleep(0.2)
            if run_dir.is_dir():
                show(f"{dashboard_url}/live/adhoc/{run_id}")
            process.wait()

        if not servers:
            print("nothing left to stop: everything was already running")
            return 0
        print(f"running: {', '.join(servers)}. Press Ctrl+C to stop everything.", flush=True)
        while True:
            for name, process in servers.items():
                if process.poll() is not None:
                    print(f"{name} stopped (exit code {process.returncode}); stopping the rest", file=sys.stderr)
                    return 1
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nstopping ...", flush=True)
        return 0
    finally:
        for process in reversed(children):
            kill_tree(process.pid)


if __name__ == "__main__":
    sys.exit(main())
