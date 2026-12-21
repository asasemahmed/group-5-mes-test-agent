import re
from types import SimpleNamespace

import pytest

from src.agent.planner import PlanError
from src.agent.prompts import SYSTEM_PROMPT
from src.workspace.agent import CHAT_PROMPT, ChatPlanner, build_chat_message, message_in, parse_chat_step
from src.workspace.setup import public
from tests.workspace.conftest import setup_of

KEY = "sk-marker-0123456789"


def observation(text="Stock 10"):
    return SimpleNamespace(title="Inventory", page_text=text, text_truncated=False, image_jpeg=b"x",
                           elements_text=lambda: '[1] link "Inventory"')


def test_the_rules_are_those_of_the_experiment():
    rules = [line for line in SYSTEM_PROMPT.splitlines() if re.match(r"R\d ", line)]
    assert len(rules) == 5 and all(line in CHAT_PROMPT for line in rules)


@pytest.mark.parametrize("answer", [
    {"action": "click", "element": 1}, {"action": "type", "element": 2, "value": "2"}, {"action": "select", "element": 3, "value": "x"},
    {"action": "press", "value": "Enter"}, {"action": "scroll", "value": "down"}, {"action": "back"}])
def test_every_browser_action_parses(answer):
    step, record = parse_chat_step(answer)
    assert step.action == answer["action"] and record is None


def test_a_reply_ends_the_turn():
    step, record = parse_chat_step({"action": "reply", "text": "The belt has 10.", "verdict": None})
    assert (step.action, step.summary, step.verdict) == ("done", "The belt has 10.", None)
    assert record == {"text": "The belt has 10.", "verdict": None, "claim": None, "needs_user": False}
    assert parse_chat_step({"action": "reply", "text": "Which part?", "needs_user": True})[1]["needs_user"] is True
    assert parse_chat_step({"action": "reply", "text": "fine", "verdict": "PASS"})[1]["verdict"] == "PASS"
    failed = parse_chat_step({"action": "reply", "text": "6 left", "verdict": "FAIL", "claim": "wrong_balance", "observed_stock": 6})[1]
    assert failed["verdict"] == "FAIL" and failed["claim"] == {"claim": "wrong_balance", "observed_stock": 6}
    other = parse_chat_step({"action": "reply", "text": "bad", "verdict": "FAIL", "claim": "other", "claim_text": "no page"})[1]
    assert other["claim"]["text"] == "no page"


@pytest.mark.parametrize("answer", [
    {"action": "reply", "text": ""}, {"action": "reply", "text": "x", "verdict": "MAYBE"}, {"action": "fly"},
    {"action": "reply", "text": "x", "verdict": "FAIL"}, {"action": "reply", "text": "x", "verdict": "FAIL", "claim": "nonsense"},
    {"action": "click"}])
def test_answers_that_cannot_be_used(answer):
    with pytest.raises(PlanError):
        parse_chat_step(answer)


@pytest.mark.parametrize("answer", [
    {"action": "type", "element": 1, "value": f"x{KEY}"}, {"action": "back", "thought": KEY}, {"action": "reply", "text": f"it is {KEY}"},
    {"action": "back", "extra": {"deep": [KEY]}}])
def test_an_answer_with_the_key_is_never_carried_out(answer):
    with pytest.raises(PlanError) as error:
        parse_chat_step(answer, ("another key", KEY))
    assert KEY not in str(error.value)


def test_the_message_holds_what_the_agent_needs():
    conversation = [("User", f"message {i}") for i in range(12)] + [("You", "a" * 500)]
    text = build_chat_message(conversation, public(setup_of()), "اصرف ٢ سير لأمر الشغل", observation(), ["opened it"], "no element 9")
    assert "اصرف ٢ سير لأمر الشغل" in text and message_in(text) == "اصرف ٢ سير لأمر الشغل"
    assert "message 4\n" not in text and "message 5\n" in text                        # the last 8 entries
    assert "a" * 300 in text and "a" * 301 not in text
    assert "BELT-010 Conveyor Timing Belt Neoprene: stock 10" in text and "1. opened it" in text
    assert "could not be carried out: no element 9" in text and '[1] link "Inventory"' in text and "Stock 10" in text


def test_the_hidden_bug_cannot_get_into_the_message():
    texts = []
    for bug in (None, "DEF-01", "DEF-02", "DEF-03"):
        known = public(setup_of(bug=bug))
        texts.append(build_chat_message([], known, "test it", observation(), []))
    assert len(set(texts)) == 1 and "DEF" not in texts[0] and "expected" not in texts[0].lower()


class Model:
    title = ""

    def __init__(self, *answers):
        self.answers = list(answers)

    def chat_json(self, system, text, image):
        return self.answers.pop(0), None


def test_the_planner_keeps_the_last_reply_and_stores_every_request():
    stored = []
    planner = ChatPlanner(Model({"action": "back"}, {"action": "reply", "text": "done"}), public(setup_of()), on_request=stored.append)
    assert planner.next_step("hi", observation(), []).action == "back" and planner.last_reply is None
    assert planner.next_step("hi", observation(), ["went back"]).action == "done" and planner.last_reply["text"] == "done"
    assert len(stored) == 2 and planner.last_request_text == stored[1] and planner.model.title == "Inventory"


def page(title, text, value=""):
    return SimpleNamespace(title=title, page_text=text, text_truncated=False, image_jpeg=b"x",
                           elements_text=lambda: f'[1] textbox "Quantity" value="{value}"')


def requests_of(steps, planner=None):
    """What the model is sent at every step of one turn. `steps`: (thought, page the agent is on)."""
    planner = planner or ChatPlanner(Model(), public(setup_of()))
    planner.model.answers += [{"action": "click", "element": 1, "thought": thought} for thought, _ in steps]
    sent = []
    for i, (_, seen) in enumerate(steps):
        planner.next_step("check it", seen, [f"action {k + 1}" for k in range(i)])
        sent.append(planner.last_request_text)
    return sent


INVENTORY, MOVEMENTS = page("Inventory", "BELT-010 10"), page("Movements", "No movements")


def test_the_agent_gets_its_own_notes_and_every_step_of_the_turn():
    """Without them it did not know what it had read, and after 8 steps that it had sent the form (21.12.2026)."""
    last = requests_of([(f"I read number {i + 1}.", page("Page", f"text {i}")) for i in range(12)])[-1]
    assert all(f'{i}. You noted: "I read number {i}." Then: action {i}\n' in last for i in range(1, 12))
    assert "number 12" not in last


def test_the_agent_is_told_when_it_is_back_on_a_page_that_has_not_changed():
    hint = "exactly as it did at step"
    sent = requests_of([("a", INVENTORY), ("b", MOVEMENTS), ("c", INVENTORY), ("d", MOVEMENTS)])
    assert [hint in text for text in sent] == [False, False, True, True]
    assert f"{hint} 1." in sent[2] and f"{hint} 2." in sent[3] and 'finish with "reply"' in sent[2]


def test_a_page_that_changed_or_was_never_left_is_not_pointed_out():
    changed = requests_of([("a", INVENTORY), ("b", MOVEMENTS), ("c", page("Inventory", "BELT-010 8"))])
    form = requests_of([("a", page("Form", "Quantity")), ("b", page("Form", "Quantity", "2")), ("c", page("Form", "Quantity", "2"))])
    assert not any("exactly as it did" in text for text in changed + form)


def test_a_new_turn_starts_without_the_notes_of_the_last_one():
    planner = ChatPlanner(Model(), public(setup_of()))
    requests_of([("old note", INVENTORY), ("older note", MOVEMENTS)], planner)
    sent = requests_of([("new note", MOVEMENTS), ("x", INVENTORY)], planner)
    assert not any("old note" in text or "older note" in text or "exactly as it did" in text for text in sent)
    assert 'You noted: "new note"' in sent[1]


def test_the_prompt_says_when_to_stop():
    assert 'finish with "reply" at once' in CHAT_PROMPT
