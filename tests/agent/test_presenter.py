"""Demo mode (src/agent/presenter.py): the agent's cursor and the live feed, which never change
what the agent sees."""

import json

from src.agent import presenter as pr
from src.agent.observer import Observer
from src.agent.planner import Step

OVERLAY = f"document.getElementById('{pr.OVERLAY_ID}')"


class Recording(pr.Presenter):
    """Instead of waiting, remember what is drawn on the page at that moment."""

    def __init__(self, page, **kw):
        super().__init__(page, **kw)
        self.seen = []

    def _wait(self, seconds):
        self.seen.append(self.page.evaluate(
            f"{OVERLAY} ? {{tag: {OVERLAY}.querySelector('.tag').textContent, rings: {OVERLAY}.querySelectorAll('.ring').length,"
            f" ripples: {OVERLAY}.querySelectorAll('.ripple').length}} : null"))


def view(observation):
    return observation.title, observation.page_text, observation.elements


def events(folder):
    return [json.loads(line) for line in (folder / pr.LIVE_DIR / pr.EVENTS_FILE).read_text(encoding="utf-8").splitlines()]


def test_the_agent_sees_the_same_page_with_and_without_the_demo(page, mes, tmp_path):
    page.goto(f"{mes.base_url}/issue")
    observer = Observer(tmp_path / "run")
    before = observer.observe(page, 1, 1)
    presenter = Recording(page, feed=pr.LiveFeed(tmp_path / "run"))
    presenter.thinking(1)
    presenter.action(1, Step(action="select", element=7, value="BELT-010 Conveyor Timing Belt Neoprene",
                             thought="next I choose the part"), "Spare part")
    assert page.evaluate(f"{OVERLAY} === null")            # nothing is left when the real action runs
    presenter.thinking(2)                                    # the cursor waits on the page while the model is asked ...
    assert page.evaluate(f"{OVERLAY} !== null")
    presenter.clear()                                        # ... and is removed before the next observation (loop.py)
    assert view(observer.observe(page, 2, 1)) == view(before)


def test_the_cursor_glides_to_the_target_marks_it_and_clicks(page, mes, tmp_path):
    page.goto(f"{mes.base_url}/issue")
    Observer(tmp_path / "run").observe(page, 1, 1)           # numbers the elements
    presenter = Recording(page)
    presenter.action(3, Step(action="type", element=8, value="2", thought="I enter the quantity 2."), "Quantity")
    glide, read, click = presenter.seen
    assert glide == read == {"tag": 'type "2"', "rings": 1, "ripples": 0}
    assert click["ripples"] == 1
    box = page.locator('[data-agent-ref="8"]').bounding_box()
    assert box["x"] <= presenter.cursor[0] <= box["x"] + box["width"]
    assert box["y"] <= presenter.cursor[1] <= box["y"] + box["height"]


def test_the_steps_are_written_for_the_stage(page, mes, tmp_path):
    page.goto(f"{mes.base_url}/issue")
    Observer(tmp_path / "run").observe(page, 1, 1)
    presenter = pr.Presenter(page, feed=pr.LiveFeed(tmp_path / "run"), pace=0)
    presenter.thinking(4, attempt=2)
    presenter.action(4, Step(action="select", element=6, value="WO-2026-0903", thought="the work order"), "Work order",
                     attempt=2)
    presenter.done(5, Step(action="done", verdict="FAIL", claim={"claim": "wrong_balance"}, thought="6, not 8",
                           summary="the stock is wrong"))
    kinds = [(e["type"], e.get("step"), e.get("attempt")) for e in events(tmp_path / "run")]
    assert kinds == [("thinking", 4, 2), ("action", 4, 2), ("done", 5, None)]
    thinking, action, done = events(tmp_path / "run")
    assert thinking["page"]["title"] == "Issue spare part · Mini MES"
    assert (action["verb"], action["target"], action["value"], action["thought"]) == ("Choose", "Work order", "WO-2026-0903", "the work order")
    assert (done["verdict"], done["claim"], done["summary"]) == ("FAIL", {"claim": "wrong_balance"}, "the stock is wrong")


def test_the_screencast_keeps_the_latest_picture(page, mes, tmp_path):
    feed = pr.LiveFeed(tmp_path / "run")
    feed.start_screencast(page)
    page.goto(f"{mes.base_url}/inventory")
    page.wait_for_timeout(500)                               # frames are taken in while Playwright waits
    frame = tmp_path / "run" / pr.LIVE_DIR / pr.FRAME_FILE
    assert frame.read_bytes()[:2] == b"\xff\xd8"             # a JPEG
    feed.stop()


def test_a_broken_page_never_breaks_the_run(page, tmp_path):
    presenter = pr.Presenter(page, feed=pr.LiveFeed(tmp_path / "run"), pace=1)
    page.close()
    presenter.thinking(1)
    presenter.action(1, Step(action="click", element=1, thought="x"))
    presenter.done(1, Step(action="done", verdict="PASS"))
    presenter.clear()                                        # no exception, no wait on a closed page
    assert [e["type"] for e in events(tmp_path / "run")] == ["thinking", "action", "done"]
