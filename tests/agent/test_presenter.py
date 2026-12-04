"""Demo mode (src/agent/presenter.py): it explains a run on screen and never changes what the agent sees."""

from types import SimpleNamespace

from src.agent import presenter as pr
from src.agent.observer import Observer
from src.agent.planner import Step

OVERLAY = f"document.getElementById('{pr.OVERLAY_ID}')"


class Recording(pr.Presenter):
    """Instead of waiting, remember what is on the page at that moment."""

    def __init__(self, page, **kw):
        super().__init__(page, **kw)
        self.seen = []

    def _wait(self, seconds):
        self.seen.append(self.page.evaluate(f"{OVERLAY} ? {OVERLAY}.innerText : null"))


def view(observation):
    return observation.title, observation.page_text, observation.elements


def test_the_agent_sees_the_same_page_with_and_without_the_demo(page, mes, tmp_path):
    page.goto(f"{mes.base_url}/issue")
    observer = Observer(tmp_path / "run")
    before = observer.observe(page, 1, 1)
    presenter = Recording(page, subtitle="SP-03")
    presenter.thinking(1)
    presenter.action(1, Step(action="select", element=7, value="BELT-010 Conveyor Timing Belt Neoprene",
                             thought="next I choose the part"), "Spare part")
    assert page.evaluate(f"{OVERLAY} === null")            # nothing is left on the page after the action's preview
    presenter.thinking(2)                                    # shown while the model is asked ...
    presenter.clear()                                        # ... and removed before the next observation (loop.py)
    assert view(observer.observe(page, 2, 1)) == view(before)


def test_the_action_is_explained_with_the_thought_and_the_target(page, mes, tmp_path):
    page.goto(f"{mes.base_url}/issue")
    Observer(tmp_path / "run").observe(page, 1, 1)           # numbers the elements
    presenter = Recording(page, subtitle="SP-03 · Agent with verification")
    presenter.action(3, Step(action="type", element=8, value="2", thought="I enter the quantity 2."), "Quantity")
    shown = presenter.seen[0]
    assert "STEP 3" in shown and "I enter the quantity 2." in shown and 'type "2" into Quantity' in shown
    assert 'type "2"' in shown.splitlines()[0]               # the label next to the orange box


def test_a_broken_page_never_breaks_the_run(page):
    presenter = pr.Presenter(page, pace=0)
    page.close()
    presenter.thinking(1)
    presenter.action(1, Step(action="click", element=1, thought="x"))
    presenter.clear()                                        # no exception


def record(**changes):
    base = dict(approach="agent_with_verification", verdict="FAIL", claim={"claim": "wrong_balance"}, judge="oracle",
                error_kind=None, model_verdict={"verdict": "PASS", "claim": None, "summary": "10 became 6 as expected."},
                oracle_verdict={"verdict": "FAIL", "checks": [
                    {"id": "INV-2", "passed": False, "detail": "BELT-010 is 6, rules give 8"},
                    {"id": "EXP-stock", "passed": False, "detail": "BELT-010 stock is 6, expected 8"}]})
    return SimpleNamespace(**(base | changes))


def text(lines):
    return " | ".join(f"{line.get('strong', '')} {line['text']}" for line in lines)


def test_the_result_card_says_who_said_what():
    lines, tone = pr.result_lines(record())
    assert tone == "fail"
    assert text(lines) == ("The agent said: PASS — 10 became 6 as expected. | The oracle checked the database: FAIL — "
                           "BELT-010 stock is 6, expected 8 | Verdict of this run (judge: the oracle): FAIL · wrong_balance")

    lines, tone = pr.result_lines(record(approach="pure_agent", judge="model", verdict="PASS", claim=None))
    assert tone == "pass" and "The oracle's check (for scoring): FAIL" in text(lines)
    assert "Verdict of this run (judge: the model): PASS" in text(lines)

    lines, _ = pr.result_lines(record(approach="playwright_baseline", judge="script", model_verdict=None))
    assert text(lines).startswith("The Playwright script says: FAIL (wrong_balance)")

    lines, tone = pr.result_lines(record(verdict="AGENT_ERROR", claim=None, error_kind="model_unreachable",
                                         oracle_verdict=None))
    assert tone == "warn" and "the test was not carried out (model_unreachable)" in text(lines)
