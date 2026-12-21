"""The workspace page on a real session with the scripted model, as a person sees it."""

import json
import os
import socket
import threading
import time

import pytest
import uvicorn

from src.dashboard.app import create_app
from src.workspace import limits
from tests.dashboard.test_workspace_page import LAYOUT
from tests.workspace.conftest import click, kill_page, reply

LATE_S = 2.0 if os.environ.get("CI") else 0.5       # the shared machines of the CI are slow at times
FORM = [click("Issue spare part"),
        {"action": "select", "element_name": "Work order", "value": "WO-2026-0903 Repair Line 3 Belt Replacement"},
        {"action": "select", "element_name": "Spare part", "value": "BELT-010 Conveyor Timing Belt Neoprene"},
        {"action": "type", "element_name": "Quantity", "value": "2"}, click("Issue part"), click("Inventory")]
FOUND = reply("The stock is 6, it should be 8.", verdict="FAIL", claim="wrong_balance", observed_stock=6)


class Site:
    def __init__(self, tmp_path, replies, hooks=None, cost=0.0006, live=False):
        script = tmp_path / "script.json"
        script.write_text(json.dumps({"cost_usd": cost, "replies": replies}, ensure_ascii=False), encoding="utf-8")
        self.app = create_app(reports_dir=tmp_path / "reports", session_script=None if live else script, session_hooks=hooks)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        self.server = uvicorn.Server(uvicorn.Config(self.app, host="127.0.0.1", port=port, log_level="warning", timeout_graceful_shutdown=1))
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        while not self.server.started:
            time.sleep(0.02)
        self.url = f"http://127.0.0.1:{port}/"

    @property
    def job(self):
        return self.app.state.jobs.job

    def events(self):
        return [json.loads(line) for line in (self.job.folder / "events.jsonl").read_text(encoding="utf-8").splitlines()]

    def close(self):
        self.app.state.jobs.shutdown()
        self.server.should_exit = True
        self.thread.join(10)


@pytest.fixture
def site(tmp_path):
    made = []

    def make(replies=(), **options):
        made.append(Site(tmp_path, list(replies), **options))
        return made[-1]

    yield make
    for one in made:
        one.close()


@pytest.fixture
def open_page(browser):
    contexts = []

    def make(url, size=(1440, 900)):
        context = browser.new_context(viewport={"width": size[0], "height": size[1]}, reduced_motion="reduce")
        contexts.append(context)
        page = context.new_page()
        page.set_default_timeout(25_000)
        page.errors = []
        page.on("pageerror", lambda error: page.errors.append(str(error)))
        page.goto(url)
        page.wait_for_function("document.querySelector('#case-title').textContent !== ''")
        return page

    yield make
    for context in contexts:
        for page in context.pages:
            assert page.errors == []
        context.close()


def phase(page, *names):
    page.wait_for_function("(names) => names.includes(Workspace.state.phase)", arg=list(names))


def say(page, text):
    page.fill("#text", text)
    page.press("#text", "Enter")


def start(page):
    page.get_by_role("button", name="Start live session").click()
    phase(page, "your_turn")


def assert_every_event_was_drawn(page, site):
    """The rendered events are those in the file, in order, and new ones came quickly."""
    page.wait_for_function("(n) => WorkspaceLive.log.length >= n", arg=len(site.events()))
    drawn = page.evaluate("WorkspaceLive.log")
    assert [(e["n"], e["type"]) for e in drawn] == [(e["n"], e["type"]) for e in site.events()]
    late = [(e["type"], round(e["shown"] - e["at"], 2)) for e in drawn if not e["restored"] and e["shown"] - e["at"] > LATE_S]
    assert late == []


def test_one_click_from_the_first_screen_to_the_verdict(site, open_page):
    s = site([*FORM, FOUND])
    page = open_page(s.url, (1280, 720))
    assert "Double deduction" in page.inner_text("#cover") and page.evaluate(LAYOUT) == []
    assert page.locator("#mode").is_hidden()                            # no label before there is something to label
    page.locator("#cover").get_by_role("button", name="Run test").click()
    phase(page, "acting")
    assert page.locator("#picture").is_visible() and page.evaluate("document.querySelector('#picture').naturalWidth") == 1280
    assert page.locator("#tower .on").all_inner_texts() == ["Browser"]
    phase(page, "verdict")
    band = page.inner_text("#result")
    assert "Wrong balance" in band and "BELT-010 stock is 6, expected 8" in band and "The agent found the bug" in band
    assert page.inner_text("#mode") == "Scripted model, not live" and page.inner_text("#window-flag") == "Scripted"
    assert page.evaluate(LAYOUT) == [] and "$0.0042" in page.inner_text("#money")
    assert_every_event_was_drawn(page, s)


def test_a_chat_that_survives_a_reload(site, open_page):
    s = site([click("No such link"), {"action": "fly"}, click("Inventory"), reply("Three parts are low."), reply("المخزون ١٠", delay_s=2.5),
              reply("done")])
    page = open_page(s.url)
    start(page)
    assert "For example" in page.inner_text("#messages")
    say(page, "Which parts are low?")
    page.wait_for_selector(".messages .agent-says >> text=Three parts are low.")
    say(page, "كام سير في المخزن؟")
    phase(page, "thinking")
    page.wait_for_timeout(1100)
    assert page.locator("#tower .on").all_inner_texts() == ["Model"] and "Waiting for the model" in page.inner_text("#headline")
    assert float(page.inner_text("#timer").removesuffix(" s")) >= 1
    say(page, "and then this")
    page.wait_for_selector(".messages .queued")
    page.reload()                                                      # in the middle of a turn, with a waiting message
    page.wait_for_selector(".messages .queued")
    texts = page.locator(".messages .user .text").all_inner_texts()
    assert texts == ["Which parts are low?", "كام سير في المخزن؟", "and then this"]
    page.wait_for_selector(".messages .agent-says >> text=done")
    assert page.locator(".messages .queued").count() == 0
    assert page.evaluate("getComputedStyle([...document.querySelectorAll('.messages .user .text')][1]).direction") == "rtl"
    assert page.locator(".messages .steps").count() == 1               # three tries, one list
    assert_every_event_was_drawn(page, s)


def test_stop_and_try_again(site, open_page):
    s = site([reply("late", delay_s=6), reply("now it works")])
    page = open_page(s.url)
    start(page)
    say(page, "hello")
    page.wait_for_selector("#stop:visible")
    phase(page, "thinking")
    page.wait_for_timeout(300)
    page.click("#stop")
    phase(page, "stopped")
    page.get_by_role("button", name="Edit").click()
    page.locator("#setup").wait_for()
    page.keyboard.press("Escape")
    say(page, "again")
    page.wait_for_selector(".agent-says >> text=now it works")


def test_after_a_sent_form_there_is_no_second_try(site, open_page):
    s = site([*FORM[:5], {"fail": 400, "reason": "no"}, {"fail": 400}, reply("ok")])
    page = open_page(s.url)
    start(page)
    say(page, "Issue 2 belts")
    phase(page, "error")
    assert "An issue was already sent" in page.inner_text("#detail") and page.locator("#ways button").count() == 0
    say(page, "what now?")
    page.get_by_role("button", name="Try again").click()
    page.wait_for_selector(".agent-says >> text=ok")


def test_every_number_reaches_the_application_and_the_verdict(site, open_page):
    s = site([click("Work orders"), click("WO-2026-0891"), reply("It is closed.", verdict="PASS"), click("Inventory"), reply("No warning.", verdict="FAIL", claim="low_stock_warning_missing")])
    page = open_page(s.url)
    form = page.locator("#numbers")
    page.click("#edit")
    form.locator("[name=part_id]").select_option("MOT-001")
    form.locator("[name=work_order_id]").select_option("WO-2026-0891")
    form.locator("[name=status]").select_option("CLOSED")
    for name, value in (("stock", "41"), ("reorder_level", "50"), ("qty", "5")):
        form.locator(f"[name={name}]").fill(value)
        form.locator(f"[name={name}]").press("Tab")
    form.locator("[name=bug]").select_option("")
    page.wait_for_function("document.querySelector('#expect').textContent.includes('rejected, stock 41, low-stock warning')")
    page.click("#run-setup")
    phase(page, "verdict")
    assert page.inner_text("#case-title") == "Custom (from Double deduction)"
    assert "Not offered by the interface" in page.inner_text(".card") and page.inner_text("#oracle-verdict") == "PASS"
    applied = [e for e in s.events() if e["type"] == "state_applied"][-1]["setup"]
    assert applied["parts"]["MOT-001"] == {"stock": 41, "reorder_level": 50} and applied["work_orders"]["WO-2026-0891"] == "CLOSED"

    page.click("#edit")                                                # another case in the same session
    page.locator("#cases").get_by_role("option", name="Missing low-stock warning").click()
    page.click("#run-setup")
    page.wait_for_function("Workspace.state.chat.filter((item) => item.kind === 'oracle').length === 2")
    phase(page, "verdict")
    assert "Low-stock warning missing" in page.inner_text("#result") and page.inner_text("#case-title") == "Missing low-stock warning"


def test_numbers_can_be_set_before_a_session(site, open_page):
    s = site([])
    page = open_page(s.url)
    page.click("#edit")
    page.locator("#numbers [name=stock]").fill("7")
    page.locator("#numbers [name=stock]").press("Tab")
    page.wait_for_function("document.querySelector('#expect').textContent.includes('stock 5')")
    page.click("#apply")
    assert "7" in page.inner_text("#facts") and "stock 5" in page.inner_text("#facts") and page.locator("#cover").is_visible()
    start(page)
    assert [e for e in s.events() if e["type"] == "state_applied"][0]["setup"]["parts"]["BELT-010"]["stock"] == 7


def test_a_fresh_world_and_a_lost_page_are_seen_on_every_open_page(site, open_page):
    s = site([reply("ok")], hooks={"slow_home_s": 1.0})
    first = open_page(s.url)
    start(first)
    second = open_page(s.url)
    phase(second, "your_turn")
    first.click("#edit")
    first.locator("#apply").click()
    phase(second, "starting")
    assert "Setting up a fresh browser and mini MES" in second.inner_text(".band") and second.locator(".screen.stale").count() == 1
    assert second.locator("#send").is_disabled() and second.locator("#run").is_disabled() and second.locator("#end").is_enabled()
    phase(second, "your_turn")
    assert "Fresh browser and data" in second.inner_text("#messages") and second.locator(".screen.stale").count() == 0

    kill_page(s.job.process.pid)
    phase(second, "error")                                             # nobody clicked anything
    assert "Press Apply for a fresh browser and mini MES" in second.inner_text(".band") and second.locator("#send").is_disabled()
    second.locator("#ways").get_by_role("button", name="Apply").click()
    phase(first, "your_turn")
    say(first, "hello")
    second.wait_for_selector(".agent-says >> text=ok")


def test_the_stop_amount_is_reached_and_raised_on_two_pages(site, open_page):
    s = site([{"action": "scroll", "value": "down"}] * 5 + [reply("ok")], cost=0.0018)
    first = open_page(s.url)
    first.locator("#speed").get_by_text("Fast").click()
    start(first)
    second = open_page(s.url)
    send = """([id, usd]) => fetch(`/session/${WorkspaceLive.session.id}/command`, {method: 'POST', body: JSON.stringify({id, type: 'limit', usd}),
              headers: {'X-Dashboard-Token': document.querySelector('#app').dataset.token}})"""
    first.evaluate(send, ["low", 0.01])
    second.wait_for_function("document.querySelector('#money').textContent.includes('stops at $0.01')")   # an idle page sees it too
    say(first, "scroll")
    phase(first, "limit")
    assert "Stopped at $0.01" in first.inner_text("#headline") and "$0.0090" in first.inner_text("#money")
    second.get_by_role("button", name="Raise the limit to $0.02").click()
    phase(first, "your_turn")
    say(first, "go on")
    second.wait_for_selector(".agent-says >> text=ok")


def test_the_end_of_the_program_is_shown(site, open_page):
    s = site([])
    page = open_page(s.url)
    start(page)
    s.job.process.kill()
    phase(page, "lost")
    assert "The session ended unexpectedly" in page.inner_text("#cover")
    page.reload()
    phase(page, "lost")
    page.get_by_role("button", name="Start live session").click()
    phase(page, "your_turn")
    page.click("#end")
    phase(page, "ready")
    assert "You ended the session." in page.inner_text("#headline") and page.inner_text("#mode") == ""


def test_live_sessions_that_are_switched_off_say_so(site, open_page, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    monkeypatch.setattr(limits, "LIVE_ENABLED", False)
    s = site(live=True)
    page = open_page(s.url)
    page.wait_for_function("Workspace.state.phase !== 'ready'")
    assert "Live sessions are switched off" in page.inner_text("#cover") or "No prices" in page.inner_text("#cover")
    assert page.locator("#run").is_disabled() and page.locator("#send").is_disabled()
    page.locator("#cover").get_by_role("button", name="Play the recorded run (replay)").click()
    page.wait_for_url("**/live/adhoc/DEMO-01-*")


def test_a_session_on_a_plan_does_not_speak_of_spending(site, open_page, monkeypatch):
    monkeypatch.setattr(limits, "LIVE_ENABLED", True)
    monkeypatch.setenv("OPENCODE_API_KEY", "oc_sk_marker_0123456789")
    page = open_page(site(live=True).url, size=(1280, 720))                        # nothing is started here
    page.wait_for_function("document.querySelector('#model').textContent.includes('OpenCode Go')")
    assert "of your OpenCode Go plan" in page.inner_text("#cover") and page.inner_text("#money").startswith("Plan usage $0.0000")
    assert page.locator("#run").is_enabled()
    assert page.evaluate("document.documentElement.scrollWidth") <= 1280

    monkeypatch.setenv("WORKSPACE_PROVIDER", "opencode")
    monkeypatch.setenv("OPENCODE_API_KEY", "")
    page.reload()
    page.wait_for_function("Workspace.state.phase !== 'ready'")
    assert "No OpenCode key" in page.inner_text("#cover") and "OPENCODE_API_KEY" in page.inner_text("#cover")


def test_what_a_session_counts_on_a_plan(site, open_page):
    s = site([reply("Hello.")], hooks={"plan": True})
    page = open_page(s.url)
    start(page)
    say(page, "hello")
    page.wait_for_function("document.querySelector('#money').textContent.startsWith('Plan usage $0.0006')")


def test_the_band_says_who_is_waited_for(site, open_page):
    s = site([click("Inventory"), reply("Three parts are low.")], hooks={"slow_action_s": 2, "slow_oracle_s": 2})
    page = open_page(s.url)
    start(page)
    say(page, "look")
    phase(page, "acting")
    page.wait_for_timeout(1000)
    assert page.locator("#tower .on").all_inner_texts() == ["Browser"] and 'Click "Inventory"' in page.inner_text("#headline")
    phase(page, "oracle")
    page.wait_for_timeout(1000)
    assert page.locator("#tower .on").all_inner_texts() == ["Oracle"]
    assert "Reading the database, the API and the page" in page.inner_text(".band")
    phase(page, "your_turn")
    assert "every rule holds" in page.inner_text("#messages")


def test_data_that_cannot_be_read_and_a_message_queued_during_a_test(site, open_page):
    s = site([click("Inventory"), reply("Looks fine.", verdict="PASS", delay_s=1.5), reply("The chat answer.")], hooks={"unreadable": [False, True]})
    page = open_page(s.url)
    page.locator("#cover").get_by_role("button", name="Run test").click()
    phase(page, "acting")
    say(page, "and now a question")
    page.wait_for_selector(".messages .queued")
    page.wait_for_selector(".agent-says >> text=The chat answer.")
    phase(page, "your_turn", "verdict")
    for _ in range(2):                                                 # the same after a reload
        assert "could not be read" in page.inner_text("#messages") and "every rule holds" not in page.inner_text("#messages")
        page.reload()
        page.wait_for_selector(".agent-says >> text=The chat answer.")


def test_a_late_answer_about_other_numbers_is_not_shown(site, open_page):
    page = open_page(site([]).url)
    held = []
    page.route("**/api/workspace/expected", lambda route: held.append(route) if not held else route.continue_())
    page.click("#edit")
    stock = page.locator("#numbers [name=stock]")
    for value in ("5", "30"):
        stock.fill(value)
        stock.press("Tab")
    page.wait_for_function("document.querySelector('#expect').textContent.includes('stock 28')")
    held[0].continue_()
    page.wait_for_timeout(500)
    assert "stock 28" in page.inner_text("#expect")
