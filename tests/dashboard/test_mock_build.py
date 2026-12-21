"""The builder of the mock-up's sample story: offline, on a real mini MES, with the real oracle."""

import json

import pytest

from src.dashboard.mock_build import OUT_DIR, build


@pytest.fixture(scope="module")
def story(tmp_path_factory):
    out = tmp_path_factory.mktemp("mock")
    return out, build(out)


def test_every_action_has_a_picture_and_a_target(story):
    out, events = story
    actions = [e for e in events if e["type"] == "action"]
    assert len(actions) == 12 and all(e["box"]["width"] > 0 and e["thought"] for e in actions)
    shown = None
    for event in events:
        if event["type"] == "mock_picture":
            shown = out / event["src"].rsplit("/", 1)[1]
            assert shown.read_bytes()[:3] == b"\xff\xd8\xff"
        elif event["type"] == "action":
            assert shown, "an action needs a picture of the page it happens on"
            box = event["box"]
            assert 0 <= box["x"] and box["x"] + box["width"] <= 1280 and 0 <= box["y"] and box["y"] + box["height"] <= 800


def test_the_story_ends_with_a_bug_the_agent_missed(story):
    _, events = story
    verdict = next(e for e in events if e["type"] == "oracle")
    assert verdict["agent_verdict"] == "PASS"
    assert verdict["case"]["verdict"] == "FAIL" and verdict["case"]["claim"]["claim"] == "wrong_balance"
    assert (verdict["case"]["stock"], verdict["case"]["expected_stock"]) == (6, 8)
    assert [e["source"] for e in events if e["type"] == "turn_started"] == ["case", "chat", "chat"]


def test_the_numbers_and_times_of_the_events_only_grow(story):
    _, events = story
    assert [e["n"] for e in events] == list(range(1, len(events) + 1))
    assert all(a["at"] <= b["at"] for a, b in zip(events, events[1:]))


def test_the_committed_story_is_the_one_the_builder_makes(story):
    _, events = story
    lines = (OUT_DIR / "story.js").read_text(encoding="utf-8").splitlines()[2:-1]
    committed = [json.loads(line.rstrip(",")) for line in lines]
    assert [e["type"] for e in committed] == [e["type"] for e in events]
    assert [e.get("target") for e in committed] == [e.get("target") for e in events]
    assert all((OUT_DIR / e["src"].rsplit("/", 1)[1]).is_file() for e in committed if e["type"] == "mock_picture")
