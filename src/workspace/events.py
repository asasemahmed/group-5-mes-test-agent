"""The events of a session: written by the worker, read by the page (design 5.5).

One JSON line per event with a running number `n` that has no gap. The API key is removed from
every string before it is written. A line that cannot be written is an error for the worker: a
session whose transcript is incomplete must not look healthy.
"""

import json
import time
from pathlib import Path

EVENTS_FILE = "events.jsonl"
HIDDEN = "[key removed]"


def scrub(value, key: str | None):
    """`value` with the API key removed from every string in it."""
    if not key:
        return value
    if isinstance(value, str):
        return value.replace(key, HIDDEN)
    if isinstance(value, dict):
        return {scrub(k, key): scrub(v, key) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [scrub(v, key) for v in value]
    return value


class EventWriter:
    def __init__(self, folder: Path | str, key: str | None = None, clock=time.time):
        self.path = Path(folder) / EVENTS_FILE
        self.key = key
        self.n = 0
        self._clock = clock

    def emit(self, type_: str, /, **data) -> dict:
        event = {"n": self.n + 1, "at": round(self._clock(), 3), "type": type_, **scrub(data, self.key)}
        line = json.dumps(event, ensure_ascii=False) + "\n"
        with open(self.path, "ab") as f:
            f.write(line.encode("utf-8"))
        self.n += 1
        return event


def read_after(folder: Path | str, offset: int) -> tuple[list[dict], int]:
    """The events in complete lines after byte `offset`, and the offset to go on from."""
    try:
        with open(Path(folder) / EVENTS_FILE, "rb") as f:
            f.seek(offset)
            data = f.read()
    except OSError:
        return [], offset
    end = data.rfind(b"\n") + 1
    return [json.loads(line) for line in data[:end].splitlines()], offset + end
