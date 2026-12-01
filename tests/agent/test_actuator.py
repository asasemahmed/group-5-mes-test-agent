import pytest

from src.agent.actuator import ActionError, Actuator
from src.agent.observer import Observer
from src.agent.planner import Step


def ref(page, tmp_path, name):
    obs = Observer(tmp_path / "run").observe(page, 1, 1)
    return next(e["ref"] for e in obs.elements if e["name"] == name)


def test_a_whole_issue_through_the_actuator(page, mes, tmp_path):
    page.goto(f"{mes.base_url}/")
    act = Actuator(page)
    assert act.execute(Step("click", ref(page, tmp_path, "Issue spare part"))).changed

    act.execute(Step("select", ref(page, tmp_path, "Work order"), "WO-2026-0903 Repair Line 3 Belt Replacement"))
    act.execute(Step("select", ref(page, tmp_path, "Spare part"), "belt-010"))  # case-insensitive, unique part of a label
    act.execute(Step("type", ref(page, tmp_path, "Quantity"), "2"))
    result = act.execute(Step("click", ref(page, tmp_path, "Issue part")))

    assert result.changed and "Issue result" in result.description
    assert "Issued 2 x BELT-010 to WO-2026-0903." in page.inner_text("main")


def test_press_scroll_and_back(page, mes, tmp_path):
    page.set_viewport_size({"width": 1280, "height": 200})
    page.goto(f"{mes.base_url}/inventory")
    act = Actuator(page)
    act.execute(Step("type", ref(page, tmp_path, "Search parts"), "sensor"))
    assert act.execute(Step("press", value="Enter")).changed
    assert "q=sensor" in page.url
    act.execute(Step("scroll", value="down"))
    assert page.evaluate("window.scrollY") > 0
    act.execute(Step("back"))
    assert "q=sensor" not in page.url


@pytest.mark.parametrize("step, message", [
    (Step("click", 999), "element 999 does not exist"),
    (Step("click", None), "an element number is needed for this action"),
    (Step("fly", 1), "unknown action 'fly'"),
])
def test_bad_actions_give_fixed_messages(page, mes, tmp_path, step, message):
    page.goto(f"{mes.base_url}/issue")
    Observer(tmp_path / "run").observe(page, 1, 1)
    with pytest.raises(ActionError) as error:
        Actuator(page).execute(step)
    assert error.value.message == message


def test_wrong_element_kind_and_missing_option(page, mes, tmp_path):
    page.goto(f"{mes.base_url}/issue")
    act = Actuator(page)
    with pytest.raises(ActionError, match="is not a select"):
        act.execute(Step("select", ref(page, tmp_path, "Quantity"), "2"))
    with pytest.raises(ActionError, match="cannot be typed into"):
        act.execute(Step("type", ref(page, tmp_path, "Issue part"), "x"))
    with pytest.raises(ActionError, match="option not found"):
        act.execute(Step("select", ref(page, tmp_path, "Spare part"), "XYZ-999"))
    with pytest.raises(ActionError, match="option not found"):  # matches several labels
        act.execute(Step("select", ref(page, tmp_path, "Spare part"), "-0"))


def test_messages_shown_to_the_model_contain_no_selector(page, mes, tmp_path):
    page.goto(f"{mes.base_url}/issue")
    element = ref(page, tmp_path, "Quantity")
    page.evaluate("document.querySelector('#qty').disabled = true")
    with pytest.raises(ActionError) as error:
        Actuator(page).execute(Step("type", element, "2"))
    assert "data-agent-ref" not in error.value.message and "#" not in error.value.message
    assert error.value.message == "the page did not respond"
