"""The start command: one command for the dashboard, a mini MES and the demo (src/start.py, run.sh, run.bat)."""

import os
import socket
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

from src import setup_check, start
from src.config import ROOT, ConfigError, Settings
from src.workspace.provider import Provider


def test_port_in_use_sees_a_listening_socket_and_a_free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port = server.getsockname()[1]
        assert start.port_in_use(port)
    assert not start.port_in_use(port)


def test_offline_demo_replays_the_recorded_answers():
    run_dir = ROOT / "reports" / "adhoc" / "x"
    command = start.demo_command(run_dir, live=False)
    assert command[1:3] == ["-m", "src.agent.runner"]
    assert command[command.index("--scenario") + 1] == "DEMO-01"
    assert command[command.index("--run-dir") + 1] == str(run_dir)
    assert "--demo" in command
    replay = Path(command[command.index("--fake-llm") + 1])
    assert replay.is_file()


def test_live_demo_uses_the_real_model():
    assert "--fake-llm" not in start.demo_command(ROOT / "reports" / "adhoc" / "x", live=True)


def test_demo_run_id_matches_the_runner_naming():
    assert start.demo_run_id(datetime(2026, 12, 8, 9, 5, 1)) == \
        "DEMO-01-agent_with_verification-defect-20261208-090501"


def refuse_to_start(*args, **kwargs):
    raise AssertionError("nothing may be started")


def test_live_demo_starts_nothing_when_the_cost_is_not_confirmed(monkeypatch):
    monkeypatch.setattr(start, "load_settings", lambda: Settings(openrouter_api_key="k"))
    monkeypatch.setattr("builtins.input", lambda prompt: "n")
    monkeypatch.setattr(start, "start", refuse_to_start)
    assert start.main(["--live", "--no-browser"]) == 1


def test_live_demo_starts_nothing_without_a_key(monkeypatch):
    monkeypatch.setattr(start, "load_settings", lambda: Settings(openrouter_api_key=None))
    monkeypatch.setattr("builtins.input", refuse_to_start)
    monkeypatch.setattr(start, "start", refuse_to_start)
    assert start.main(["--live", "--no-browser"]) == 1


def test_demo_and_live_cannot_be_combined():
    with pytest.raises(SystemExit):
        start.main(["--demo", "--live"])


def test_the_workspace_is_opened_last_so_it_is_in_front(monkeypatch):
    class Child:
        pid, returncode = 1, 0

        def poll(self):
            return 0

    opened = []
    monkeypatch.setattr(start, "port_in_use", lambda port: False)
    monkeypatch.setattr(start, "wait_for_port", lambda port, process: True)
    monkeypatch.setattr(start, "start", lambda command: Child())
    monkeypatch.setattr(start, "kill_tree", lambda pid: None)
    monkeypatch.setattr(start.webbrowser, "open", opened.append)
    assert start.main([]) == 1                                       # the children "ended" at once
    assert opened == ["http://127.0.0.1:8080", "http://127.0.0.1:8000"]


def test_it_says_which_model_is_used_and_never_shows_the_key(monkeypatch):
    def choice(provider):
        monkeypatch.setattr(start, "choose", lambda settings: provider)
        return start.live_model()

    monkeypatch.setattr(start, "load_settings", lambda: Settings(openrouter_api_key=None))
    with_key = Provider("opencode", "some-model", (0.1, 0.2), key="sk-marker-123", plan=True)
    assert choice(with_key) == "live model: some-model (OpenCode Go)"
    assert "none" in choice(Provider("openrouter", "some-model", (0.1, 0.2))) and "OPENROUTER_API_KEY" in start.live_model()


def test_settings_that_are_not_valid_do_not_stop_the_start(monkeypatch):
    def broken():
        raise ConfigError("MAX_STEPS must be a number")
    monkeypatch.setattr(start, "load_settings", broken)
    assert start.live_model().startswith("live model: none. ")


def test_the_setup_check_names_what_is_missing(tmp_path, monkeypatch, capsys):
    wanted = tmp_path / "requirements.txt"
    wanted.write_text("# a comment==1\npytest==0.0.1\nno-such-package-here==1.0\n", encoding="utf-8")
    assert setup_check.missing_packages(wanted) == ["pytest==0.0.1", "no-such-package-here==1.0"]
    monkeypatch.setattr(setup_check, "missing_packages", lambda: [])
    monkeypatch.setattr(setup_check, "chromium_installed", lambda: False)
    assert setup_check.main() == 1 and "Chromium" in capsys.readouterr().out


@pytest.mark.skipif(not (ROOT / ".venv").is_dir(), reason="the script would install a virtual environment first")
def test_the_script_starts_from_any_folder_and_passes_the_options_on(tmp_path):
    script = ["cmd", "/c", str(ROOT / "run.bat")] if sys.platform == "win32" else [str(ROOT / "run.sh")]
    environment = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    done = subprocess.run([*script, "--help"], cwd=tmp_path, env=environment, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "--demo" in done.stdout and "installing" not in done.stdout
    refused = subprocess.run([*script, "--no-such-option"], cwd=tmp_path, env=environment, capture_output=True, text=True, timeout=120)
    assert refused.returncode == 2
