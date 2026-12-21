import json

import pytest

from src.workspace.events import EVENTS_FILE, EventWriter, read_after, scrub

KEY = "sk-marker-123"


def test_events_are_numbered_without_gaps_and_timed(tmp_path):
    writer = EventWriter(tmp_path, clock=lambda: 12.3456)
    for name in ("a", "b", "c"):
        writer.emit(name, value=1)
    events, _ = read_after(tmp_path, 0)
    assert [e["n"] for e in events] == [1, 2, 3] and events[0] == {"n": 1, "at": 12.346, "type": "a", "value": 1}


def test_the_key_is_removed_from_every_string(tmp_path):
    EventWriter(tmp_path, KEY).emit("x", text=f"a {KEY} b", deep={"list": [f"{KEY}!", {"k": KEY}], KEY: 1}, number=3)
    text = (tmp_path / EVENTS_FILE).read_text(encoding="utf-8")
    assert KEY not in text and "a [key removed] b" in text
    assert scrub(None, KEY) is None and scrub(f"x{KEY}", None) == f"x{KEY}"


def test_a_line_that_cannot_be_written_is_an_error(tmp_path):
    writer = EventWriter(tmp_path / "missing")
    with pytest.raises(OSError):
        writer.emit("x")
    assert writer.n == 0


def test_the_reader_returns_whole_lines_only_and_the_next_place(tmp_path):
    writer = EventWriter(tmp_path)
    writer.emit("one", text="مرحبا")
    path = tmp_path / EVENTS_FILE
    whole = path.stat().st_size
    half = json.dumps({"n": 2, "type": "two", "text": "أهلا"}, ensure_ascii=False).encode()
    with open(path, "ab") as f:
        f.write(half[:-4])
    events, offset = read_after(tmp_path, 0)
    assert [e["text"] for e in events] == ["مرحبا"] and offset == whole
    assert read_after(tmp_path, offset) == ([], offset)
    with open(path, "ab") as f:
        f.write(half[-4:] + b"\n")
    events, offset = read_after(tmp_path, offset)
    assert [e["text"] for e in events] == ["أهلا"] and offset == path.stat().st_size
    assert read_after(tmp_path / "nowhere", 0) == ([], 0)
