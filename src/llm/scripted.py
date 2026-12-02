"""Scripted model replies for offline runs and tests.

A script is a list of reply templates. A template may name an element by its label
instead of its number, which changes from page to page:
    {"action": "click", "element_name": "Issue spare part"}
At answer time the name is looked up in the element list of the request the model got.

    python -m src.agent.runner ... --fake-llm tests/fixtures/fake_llm/SP-03.json
"""

import json
import re
from pathlib import Path

_ELEMENT_LINE = re.compile(r'^\[(\d+)\] \S+ (".*?(?<!\\)")')


def element_refs(user_text: str) -> dict[str, int]:
    """Element name -> number, from the element list in a request."""
    refs = {}
    for line in user_text.splitlines():
        match = _ELEMENT_LINE.match(line)
        if match:
            refs.setdefault(json.loads(match.group(2)), int(match.group(1)))
    return refs


def resolve(template: dict):
    """A reply function for FakeChatClient that fills in element numbers by name."""

    def reply(request) -> dict:
        answer = dict(template)
        name = answer.pop("element_name", None)
        if name is not None:
            refs = element_refs(request.user_text)
            answer["element"] = refs.get(name, 999)  # an unknown name gives a missing element, like a wrong guess
        return answer

    return reply


def _read(path: Path | str):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_script(path: Path | str) -> list:
    """A script is a list of templates, or {"cost_per_call": x, "replies": [...]} to simulate usage."""
    data = _read(path)
    templates = data["replies"] if isinstance(data, dict) else data
    return [resolve(t) if isinstance(t, dict) else t for t in templates]


def script_cost(path: Path | str) -> float:
    data = _read(path)
    return float(data.get("cost_per_call", 0.0)) if isinstance(data, dict) else 0.0
