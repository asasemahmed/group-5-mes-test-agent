"""The mock-up's route and files."""

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.dashboard.app import create_app
from src.dashboard.workspace import MOCK_STATES

STATIC = Path(__file__).resolve().parents[2] / "src" / "dashboard" / "static"
FILES = ["workspace.css", "workspace.js", "mock/player.js", "mock/states.js", "mock/story.js"]


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    with TestClient(create_app(reports_dir=tmp_path_factory.mktemp("reports")), base_url="http://127.0.0.1:8000") as client:
        yield client


@pytest.mark.parametrize("state", MOCK_STATES)
def test_every_state_has_a_page(client, state):
    page = client.get(f"/mockup?state={state}")
    assert page.status_code == 200 and "Mock-up with sample data" in page.text


def test_an_unknown_state_is_not_found(client):
    assert client.get("/mockup?state=nonsense").status_code == 404


def test_the_page_and_the_route_know_the_same_states():
    source = (STATIC / "mock" / "states.js").read_text(encoding="utf-8")
    block = source.split("window.MOCK_STATES = {", 1)[1].split("\n  };", 1)[0]
    assert re.findall(r"^    (\w+): \[", block, re.M) == list(MOCK_STATES)


@pytest.mark.parametrize("name", FILES)
def test_the_files_are_served_and_need_no_internet(client, name):
    assert client.get(f"/static/{name}").status_code == 200
    text = (STATIC / name).read_text(encoding="utf-8")
    addresses = [a for a in re.findall(r"https?://[^\s\"'`)]+", text) if not a.startswith("http://127.0.0.1")]
    assert addresses == [] and "@import" not in text
