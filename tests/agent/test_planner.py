import csv
import json
import re

import pytest

from src.agent.observer import Observation
from src.agent.planner import PlanError, Planner, parse_step
from src.agent.prompts import SYSTEM_PROMPT, build_message
from src.config import ROOT
from src.llm.client import FakeChatClient


def observation(image=None, truncated=False):
    return Observation(title="Issue spare part · Mini MES", page_text="Issue spare part\nWork order\nQuantity",
                       elements=[{"ref": 1, "role": "link", "name": "Inventory"},
                                 {"ref": 2, "role": "spinbutton", "name": "Quantity", "value": ""}],
                       screenshot_path="s01_a1.jpg", image_jpeg=image, text_truncated=truncated)


@pytest.mark.parametrize("answer, expected", [
    ({"action": "click", "element": 3, "thought": "open it"}, ("click", 3, None)),
    ({"action": "CLICK", "element": "4"}, ("click", 4, None)),
    ({"action": "type", "element": 2, "value": 2}, ("type", 2, "2")),
    ({"action": "select", "element": 5, "value": "WO-1 Line 3"}, ("select", 5, "WO-1 Line 3")),
    ({"action": "press", "value": "Enter"}, ("press", None, "Enter")),
    ({"action": "scroll", "value": "down"}, ("scroll", None, "down")),
    ({"action": "back"}, ("back", None, None)),
])
def test_valid_actions(answer, expected):
    step = parse_step(answer)
    assert (step.action, step.element, step.value) == expected


def test_done_with_pass_and_with_each_kind_of_claim():
    assert parse_step({"action": "done", "verdict": "pass", "summary": "ok"}).verdict == "PASS"
    step = parse_step({"action": "done", "verdict": "FAIL", "claim": "wrong_balance", "observed_stock": "6"})
    assert step.claim == {"claim": "wrong_balance", "observed_stock": 6}
    step = parse_step({"action": "done", "verdict": "FAIL", "claim": {"claim": "low_stock_warning_missing"}})
    assert step.claim == {"claim": "low_stock_warning_missing"}
    step = parse_step({"action": "done", "verdict": "FAIL", "claim": "other", "text": "badge shows the wrong colour"})
    assert step.claim == {"claim": "other", "text": "badge shows the wrong colour"}


@pytest.mark.parametrize("answer, message", [
    ({"action": "fly"}, "unknown action"),
    ({"thought": "hmm"}, "unknown action"),
    ({"action": "click"}, "needs an element number"),
    ({"action": "click", "element": True}, "needs an element number"),
    ({"action": "type", "element": 2}, "needs a value"),
    ({"action": "select", "element": 2, "value": " "}, "needs a value"),
    ({"action": "done"}, "needs a verdict"),
    ({"action": "done", "verdict": "FAIL"}, "unknown claim"),
    ({"action": "done", "verdict": "FAIL", "claim": "broken"}, "unknown claim"),
    ({"action": "done", "verdict": "FAIL", "claim": "wrong_balance"}, "observed_stock"),
    ({"action": "done", "verdict": "FAIL", "claim": "other"}, "needs a text"),
])
def test_invalid_answers_raise(answer, message):
    with pytest.raises(PlanError, match=message):
        parse_step(answer)


def test_planner_sends_prompt_message_and_image():
    fake = FakeChatClient([{"action": "click", "element": 1}])
    step = Planner(fake).next_step("Precondition: X\nTask: Y", observation(image=b"\xff\xd8jpg"), ["click [3]"], error="element 9 does not exist")
    assert step.action == "click"
    [request] = fake.requests
    assert request.system == SYSTEM_PROMPT and request.has_image
    assert "Precondition: X\nTask: Y" in request.user_text
    assert "1. click [3]" in request.user_text and "element 9 does not exist" in request.user_text
    assert '[2] spinbutton "Quantity" value=""' in request.user_text


def test_text_mode_sends_no_image():
    fake = FakeChatClient([{"action": "back"}])
    Planner(fake).next_step("T", observation(image=None), [])
    assert fake.requests[0].has_image is False


def test_message_keeps_only_recent_history_and_flags_cut_text():
    message = build_message("T", observation(truncated=True), [f"step {i}" for i in range(1, 13)])
    assert "5. step 5" in message and "12. step 12" in message and "4. step 4" not in message
    assert "cut off" in message


def test_system_prompt_names_no_part_work_order_or_page():
    with open(ROOT / "data" / "spare_parts_catalog.csv", newline="", encoding="utf-8") as f:
        part_ids = [row["part_id"] for row in csv.DictReader(f)]
    work_orders = [wo["work_order_id"] for wo in json.loads((ROOT / "data" / "work_orders.json").read_text())]
    routes = set()
    for template in (ROOT / "src" / "mes" / "templates").glob("*.html"):
        routes |= set(re.findall(r'href="(/[a-z-]+)', template.read_text(encoding="utf-8")))
    assert routes and part_ids and work_orders
    for forbidden in part_ids + work_orders + sorted(routes) + ["Inventory", "inventory", "Movements", "Work orders"]:
        assert forbidden not in SYSTEM_PROMPT, forbidden
