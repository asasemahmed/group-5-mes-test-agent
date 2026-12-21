"""The commands of a session: written by the dashboard, taken by the worker (design 5.4).

One JSON line per command in commands.jsonl. Both sides check a command with `validate`. The
worker takes them one at a time and remembers its place as a byte offset, so a command that
arrives while another one is handled is never lost.
"""

import json
import re
from pathlib import Path

from src.workspace.limits import MAX_LIMIT_USD, MAX_MESSAGE_CHARS, MIN_LIMIT_USD, PACE
from src.workspace.setup import SetupError, validate as validate_setup

COMMANDS_FILE = "commands.jsonl"
_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
_FIELDS = {"message": ("text",), "case": ("case_id", "setup"), "apply": ("case_id", "setup"), "stop": ("turn",),
           "retry": ("turn",), "speed": ("pace",), "limit": ("usd",), "end": ()}


class CommandError(ValueError):
    pass


def validate(command) -> dict:
    """The command in normal form. Raises CommandError with a sentence a person can read."""
    if not isinstance(command, dict):
        raise CommandError("a command must be an object")
    kind, given_id = command.get("type"), command.get("id")
    if kind not in _FIELDS:
        raise CommandError(f"unknown command {str(kind)[:40]!r}")
    if not isinstance(given_id, str) or not _ID.fullmatch(given_id):
        raise CommandError("a command needs an id of up to 64 letters and digits")
    unknown = sorted(set(map(str, command)) - {"id", "type", *_FIELDS[kind]})
    if unknown:
        raise CommandError(f"{kind}: unknown field {', '.join(unknown)[:80]}")

    normal = {"id": given_id, "type": kind}
    if kind == "message":
        text = command.get("text")
        if not isinstance(text, str) or not text.strip():
            raise CommandError("the message is empty")
        if len(text) > MAX_MESSAGE_CHARS:
            raise CommandError(f"the message is longer than {MAX_MESSAGE_CHARS} characters")
        normal["text"] = text
    elif kind in ("case", "apply"):
        case_id = command.get("case_id")
        if case_id is not None and (not isinstance(case_id, str) or not _ID.fullmatch(case_id)):
            raise CommandError("case_id must be a short id")
        try:
            normal.update(case_id=case_id, setup=validate_setup(command.get("setup")))
        except SetupError as error:
            raise CommandError(str(error)) from None
    elif kind in ("stop", "retry"):
        turn = command.get("turn")
        if isinstance(turn, bool) or not isinstance(turn, int) or turn < 1:
            raise CommandError(f"{kind} must name a turn")
        normal["turn"] = turn
    elif kind == "speed":
        if command.get("pace") not in PACE:
            raise CommandError(f"the speed must be one of {', '.join(PACE)}")
        normal["pace"] = command["pace"]
    elif kind == "limit":
        usd = command.get("usd")
        if isinstance(usd, bool) or not isinstance(usd, (int, float)) or not MIN_LIMIT_USD <= usd <= MAX_LIMIT_USD:
            raise CommandError(f"the stop amount must be between ${MIN_LIMIT_USD:.2f} and ${MAX_LIMIT_USD:.2f}")
        normal["usd"] = float(usd)
    return normal


def append(folder: Path | str, command: dict) -> None:
    """Dashboard side: add one checked command. The caller holds a lock, so lines never mix."""
    line = json.dumps(command, ensure_ascii=False) + "\n"
    with open(Path(folder) / COMMANDS_FILE, "ab") as f:
        f.write(line.encode("utf-8"))


class Inbox:
    """Worker side: hands out the commands one at a time, each id once."""

    def __init__(self, folder: Path | str):
        self.path = Path(folder) / COMMANDS_FILE
        self.offset = 0
        self.seen: set[str] = set()

    def _line(self) -> bytes | None:
        try:
            with open(self.path, "rb") as f:
                f.seek(self.offset)
                line = f.readline()
        except OSError:
            return None
        if not line.endswith(b"\n"):
            return None              # half written: it is complete at one of the next looks
        self.offset += len(line)
        return line

    def next(self) -> dict | None:
        """The next command, or {"type": "refused", "id", "reason"} for one that is not valid."""
        while (line := self._line()) is not None:
            given = None
            try:
                given = json.loads(line.decode("utf-8"))
                command = validate(given)
            except ValueError as error:      # CommandError, or a line that is not JSON
                given_id = given.get("id") if isinstance(given, dict) else None
                return {"type": "refused", "id": given_id if isinstance(given_id, str) else None,
                        "reason": str(error) if isinstance(error, CommandError) else "the command could not be read"}
            if command["id"] in self.seen:
                continue
            self.seen.add(command["id"])
            return command
        return None
