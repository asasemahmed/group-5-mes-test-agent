"""The stage of a turn, on a real page of a mini MES."""

import time
from types import SimpleNamespace

import pytest

from src.agent.actuator import Actuator
from src.agent.loop import run_agent
from src.agent.observer import Observer
from src.agent.planner import PlanError, Step
from src.harness.evidence import EvidenceRecorder
from src.workspace.limits import PACE
from src.workspace.stage import Stage
from tests.agent.conftest import browser, mes, page  # noqa: F401 - fixtures


class Set:
    """A Stage with its surroundings: events, waits and an observer."""

    def __init__(self, page, tmp_path, pace="normal"):
        self.page, self.events, self.trace, self.waited = page, [], [], 0.0
        self.recorder = EvidenceRecorder().attach(page)
        self.model = SimpleNamespace(ms=1200, first_ms=900, step=0, on_sent=None)
        self.observer = Observer(tmp_path / "turn")
        self.checked = 0
        self.stage = Stage(page, turn=1, emit=lambda type_, /, **data: self.events.append({"type": type_, **data}), wait=self.wait,
                           checkpoint=self.check, pace=lambda: 0 if pace == 0 else PACE[pace], model=self.model,
                           recorder=self.recorder, trace=self.trace.append)

    def wait(self, seconds):
        self.waited += seconds
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            self.page.wait_for_timeout(min(50, left * 1000))

    def check(self):
        self.checked += 1

    def ref(self, name):
        return next(e["ref"] for e in self.observer.observe(self.page, 1, 1).elements if e["name"] == name)

    def of(self, type_):
        return [e for e in self.events if e["type"] == type_]

    def play(self, *steps):
        """The unchanged agent loop with these steps; a step is a function of this set, or an exception."""
        todo = list(steps)

        class Planner:
            last_request_text = ""

            def next_step(_, message, observation, history, error=None):
                self.model.on_sent()
                step = todo.pop(0)
                if isinstance(step, Exception):
                    raise step
                name = step[1]
                number = next((e["ref"] for e in observation.elements if e["name"] == name), 999) if name else None
                return Step(step[0], number, *step[2:3], thought="t") if step[0] != "done" else Step("done", summary="ok")

        return run_agent("m", "BELT-010", self.page, Planner(), self.observer, Actuator(self.page), self.recorder, max_retries=2,
                         on_attempt=self.stage.on_attempt, presenter=self.stage)


@pytest.fixture
def scene(page, mes, tmp_path):  # noqa: F811
    page.goto(mes.base_url)
    return lambda **options: Set(page, tmp_path, **options)


def test_the_box_is_where_the_target_is_and_the_page_is_not_touched(scene, page):  # noqa: F811
    s = scene(pace=0)
    number = s.ref("Inventory")
    before = page.content()
    s.stage.action(1, Step("click", number, thought="I open it."), "Inventory")
    assert page.content() == before
    box, real = s.of("action")[0]["box"], page.get_by_role("link", name="Inventory", exact=True).first.bounding_box()
    assert all(abs(box[k] - real[k]) < 0.1 for k in real)
    assert s.of("action")[0] | {"box": None} == {"type": "action", "turn": 1, "step": 1, "attempt": 1, "thought": "I open it.",
                                                 "action": "click", "target": "Inventory", "value": None, "box": None}
    assert s.waited == 0


def test_a_target_that_does_not_exist_gives_no_box_quickly(scene):
    s, started = scene(pace=0), time.monotonic()
    s.stage.action(1, Step("click", 999), "")
    assert s.of("action")[0]["box"] is None and time.monotonic() - started < 1


def test_a_target_below_the_visible_part_is_scrolled_into_the_picture(scene, page, mes):  # noqa: F811
    page.set_viewport_size({"width": 1280, "height": 300})
    page.goto(f"{mes.base_url}/inventory")
    s = scene(pace=0)
    page.goto(f"{mes.base_url}/inventory")
    s.stage.action(1, Step("click", s.ref("VLV-030")), "VLV-030")
    box = s.of("action")[0]["box"]
    assert page.evaluate("window.scrollY") > 0 and box["y"] >= 0 and box["y"] + box["height"] <= 300


@pytest.mark.parametrize("scroll", [False, True])
def test_the_pause_is_one_second_with_and_without_a_scroll(scene, page, mes, scroll):  # noqa: F811
    s = scene()
    if scroll:
        page.set_viewport_size({"width": 1280, "height": 300})
        page.goto(f"{mes.base_url}/inventory")
    s.stage.action(1, Step("click", s.ref("VLV-030" if scroll else "Inventory")), "")
    assert s.waited == pytest.approx(1.0)


def test_only_browser_actions_have_a_result_with_the_new_title(scene):
    s = scene(pace=0)
    result = s.play(PlanError("unknown action"), ("click", "Inventory"), ("done", None))
    assert result.status == "done"
    assert [(e["step"], e["attempt"]) for e in s.of("answer_invalid")] == [(1, 1)]
    assert [(e["step"], e["attempt"], e["outcome"], e["title"]) for e in s.of("result")] == [(1, 2, "ok", "Inventory · Mini MES")]
    assert s.stage.acted == 1 and s.stage.last_step == 2
    assert [t["step"] for t in s.stage.steps] == [1, 1, 2] and s.stage.steps[0]["model_ms"] == 1200
    assert [u.rsplit("/", 1)[-1] for u in s.stage.pages_shown] == ["", "", "inventory"]


def test_a_missing_element_is_an_attempt_that_failed(scene):
    s = scene(pace=0)
    s.play(("click", "No such button"), ("done", None), ("done", None))
    assert s.of("result")[0]["outcome"] == "failed" and s.of("result")[0]["text"]


def test_a_blocked_form_is_noted_with_its_fields(scene, page, mes):  # noqa: F811
    page.goto(f"{mes.base_url}/issue")
    s = scene(pace=0)
    page.goto(f"{mes.base_url}/issue")
    s.play(("select", "Work order", "WO-2026-0903 Repair Line 3 Belt Replacement"), ("select", "Spare part", "BELT-010"),
           ("type", "Quantity", "0"), ("click", "Issue part"), ("done", None))
    assert s.stage.blocked_forms == [{"part_id": "BELT-010", "work_order_id": "WO-2026-0903", "qty": "0", "valid": False}]
    assert s.recorder.submissions == []


def test_a_form_that_was_sent_is_not_noted_as_blocked(scene, page, mes):  # noqa: F811
    s = scene(pace=0)
    page.goto(f"{mes.base_url}/issue")
    s.play(("select", "Work order", "WO-2026-0903 Repair Line 3 Belt Replacement"), ("select", "Spare part", "BELT-010"),
           ("type", "Quantity", "2"), ("click", "Issue part"), ("done", None))
    assert s.stage.blocked_forms == [] and len(s.recorder.submissions) == 1
