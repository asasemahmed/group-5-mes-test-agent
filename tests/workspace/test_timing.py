"""The timing report, and the time a live session takes for its audience (design 9.1)."""

import pytest

from src.workspace import timing
from tests.workspace.conftest import click, reply


@pytest.mark.parametrize("pace, at_most_ms", [("normal", 1000), ("fast", 400)])
def test_the_pause_of_a_step_and_the_report(worker, capsys, pace, at_most_ms):
    w = worker([click("Inventory"), click("Work orders"), reply("ok")], pace=pace)
    w.wait_for("state_applied")
    w.send("message", text="look around")
    w.turn(1)                                                             # turn.json follows the event a moment later
    turns = timing.load(w.folder)
    shown = [step["shown_ms"] for step in turns[0]["steps"]]
    assert len(shown) == 3 and shown[2] == 0                              # an answer needs no pause
    assert all(at_most_ms * 0.9 <= ms <= at_most_ms + 150 for ms in shown[:2])   # 150: the last slice of a wait
    assert timing.main([str(w.folder)]) == 0
    text = capsys.readouterr().out
    assert f"turn 1 (chat, {pace}, done): look around" in text and "  step 3" in text and "median model time per step" in text


def test_a_folder_without_turns(tmp_path, capsys):
    assert timing.main([str(tmp_path)]) == 1 and "no finished turn" in capsys.readouterr().err
