import json

import pytest

from src.workspace.inbox import COMMANDS_FILE, CommandError, Inbox, append, validate

TEST = {"type": "inspect", "part_id": "SEN-015"}


def message(name, text="hello"):
    return {"id": name, "type": "message", "text": text}


def test_commands_come_out_one_at_a_time_and_in_order(tmp_path):
    inbox = Inbox(tmp_path)
    assert inbox.next() is None
    append(tmp_path, message("a"))
    append(tmp_path, message("b"))
    assert inbox.next()["id"] == "a"
    append(tmp_path, message("c"))        # arrives while the first one is handled
    assert [inbox.next()["id"], inbox.next()["id"], inbox.next()] == ["b", "c", None]


def test_a_half_written_line_waits_even_inside_an_arabic_character(tmp_path):
    inbox, path = Inbox(tmp_path), tmp_path / COMMANDS_FILE
    line = (json.dumps(message("a", "اصرف سيرين"), ensure_ascii=False) + "\n").encode()
    cut = line.index("ص".encode()) + 1    # in the middle of a two-byte character
    path.write_bytes(line[:cut])
    assert inbox.next() is None
    with open(path, "ab") as f:
        f.write(line[cut:])
    assert inbox.next()["text"] == "اصرف سيرين"


def test_a_repeated_id_comes_out_once(tmp_path):
    inbox = Inbox(tmp_path)
    for text in ("first", "again"):
        append(tmp_path, message("same", text))
    append(tmp_path, message("other"))
    assert [inbox.next()["text"], inbox.next()["id"], inbox.next()] == ["first", "other", None]


@pytest.mark.parametrize("command, reason", [
    ({"type": "dance"}, "unknown command"),
    ({"type": "message", "text": "x" * 1001}, "longer than 1000"),
    ({"type": "message", "text": "  "}, "empty"),
    ({"type": "message", "text": "hi", "html": 1}, "unknown field"),
    ({"type": "speed", "pace": "warp"}, "speed must be"),
    ({"type": "limit", "usd": 0}, "stop amount"),
    ({"type": "limit", "usd": 2.01}, "stop amount"),
    ({"type": "limit", "usd": True}, "stop amount"),
    ({"type": "stop"}, "must name a turn"),
    ({"type": "retry", "turn": 0}, "must name a turn"),
    ({"type": "case", "setup": {"test": {"type": "issue", "part_id": "NOPE"}}}, "unknown part"),
    ({"type": "apply", "case_id": "../x", "setup": {"test": TEST}}, "case_id"),
])
def test_invalid_commands_are_refused_with_a_reason_and_their_id(tmp_path, command, reason):
    with pytest.raises(CommandError, match=reason):
        validate({"id": "k1", **command})
    append(tmp_path, {"id": "k1", **command})
    refused = Inbox(tmp_path).next()
    assert refused["type"] == "refused" and refused["id"] == "k1" and reason in refused["reason"]


@pytest.mark.parametrize("bad_id", [None, "", "a b", "x" * 65, 5])
def test_a_command_needs_an_id(bad_id):
    with pytest.raises(CommandError, match="id"):
        validate({"id": bad_id, "type": "end"})


def test_a_line_that_is_no_command_does_not_block_the_next(tmp_path):
    (tmp_path / COMMANDS_FILE).write_bytes(b"not json\n[1]\n\xff\xfe\n")
    append(tmp_path, message("a"))
    inbox = Inbox(tmp_path)
    assert [inbox.next()["type"] for _ in range(4)] == ["refused", "refused", "refused", "message"]


def test_a_valid_command_is_kept_in_normal_form():
    assert validate({"id": "a", "type": "limit", "usd": 1}) == {"id": "a", "type": "limit", "usd": 1.0}
    case = validate({"id": "a", "type": "case", "case_id": "C5", "setup": {"test": TEST}})
    assert case["setup"] == {"parts": {}, "work_orders": {}, "bug": None, "test": TEST}
