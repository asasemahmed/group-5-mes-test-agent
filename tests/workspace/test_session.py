"""The session worker as a real process: chat, stop, queue, fresh worlds, failures and secrets."""

import json
import os
import signal
import sqlite3
import subprocess
import sys
import time

import httpx
import psutil
import pytest

from src.config import ROOT
from src.harness.proctree import alive_descendants
from src.harness.secret_scan import scan
from src.workspace.session import PRESS_APPLY
from tests.workspace.conftest import ISSUE, MARKER, click, kill_page, reply, setup_of

GO_KEY = "oc_sk_marker_0123456789"

FORM = [click("Issue spare part"),
        {"action": "select", "element_name": "Work order", "value": "WO-2026-0903 Repair Line 3 Belt Replacement"},
        {"action": "select", "element_name": "Spare part", "value": "BELT-010 Conveyor Timing Belt Neoprene"},
        {"action": "type", "element_name": "Quantity", "value": "2"}, click("Issue part")]


def stock(worker, part_id="BELT-010"):
    conn = sqlite3.connect(worker.folder / "mes" / "mes.db")
    try:
        return conn.execute("SELECT stock_qty FROM parts WHERE part_id = ?", (part_id,)).fetchone()[0]
    finally:
        conn.close()


# ---- chat ---------------------------------------------------------------------------------------------


def test_the_agent_knows_what_it_has_read_when_it_comes_back_to_a_page(worker):
    """More than the stock: refused, so nothing changes. The agent then went back and forth for 25 steps (21.12.2026)."""
    steps = [*FORM[:3], {"action": "type", "element_name": "Quantity", "value": "13"}, click("Issue part"),
             click("Inventory", thought="The issue was rejected."), click("Movements", thought="The stock is still 10."),
             click("Inventory", thought="There is no movement."), reply("Refused, as it should be.", verdict="PASS")]
    w = worker(steps)
    w.ready()
    w.say("Issue 13 belts")
    assert w.turn(1)["reply"]["verdict"] == "PASS" and stock(w) == 10
    texts = [s["text"] for s in w.sent()]
    assert [i + 1 for i, text in enumerate(texts) if "exactly as it did at step" in text] == [9]
    assert "exactly as it did at step 7." in texts[-1]
    assert all(f'You noted: "{note}"' in texts[-1] for note in ("The issue was rejected.", "The stock is still 10.", "There is no movement."))
    assert "1. You noted: " in texts[-1] and "\n8. You noted: " in texts[-1]


def test_a_conversation_goes_on_in_the_same_browser(worker):
    w = worker([click("Inventory", "Open the inventory"), click("BELT-010", "Open the inventory"), reply("10 belts.", "Open the inventory"),
                click("Work orders", "Now the work orders"), reply("Two orders.", "Now the work orders"),
                reply("المخزون ١٠", "كام سير في المخزن؟"), reply("Which part?", "No, the other one", needs_user=True)], cost=0.0006)
    w.ready()
    w.say("Open the inventory")
    first = w.turn(1)
    mes = w.session()["mes"]
    assert [e["title"] for e in w.events("result")] == ["Inventory · Mini MES", "BELT-010 · Mini MES"]
    assert first["status"] == "done" and first["reply"]["text"] == "10 belts." and len(first["steps"]) == 3

    w.say("Now the work orders")
    w.turn(2)
    assert w.events("call_start")[3]["title"] == "BELT-010 · Mini MES" and w.session()["mes"] == mes     # the same page and process
    w.say("كام سير في المخزن؟")
    w.turn(3)
    assert not [e for e in w.events("action") if e["turn"] == 3] and not w.events("oracle")[2:]          # a plain question
    w.say("No, the other one")
    w.turn(4)
    assert w.events("reply")[-1]["needs_user"] is True
    assert [s["message"] for s in w.sent()] == ["Open the inventory"] * 3 + ["Now the work orders"] * 2 + ["كام سير في المخزن؟", "No, the other one"]
    last = w.sent()[-1]["text"]
    assert "You: المخزون ١٠" in last and "User: Now the work orders" in last

    ended = w.events("turn_ended")[0]
    assert ended["ms"]["total"] > 0 and ended["cost_usd"] == pytest.approx(0.0018) and ended["submitted"] is False
    w.end()
    assert {"start.json", "session.json", "commands.jsonl", "events.jsonl", "usage.jsonl", "session.log", "beat", "registered"} <= {
        p.name for p in w.folder.iterdir()}
    assert {"requests.jsonl", "trace.jsonl", "turn.json"} <= {p.name for p in (w.folder / "turns" / "t01").iterdir()}
    assert w.events()[-1]["type"] == "session_ended" and w.events()[-1]["reason"] == "user" and w.session()["status"] == "ended"
    assert [e["n"] for e in w.events()] == list(range(1, len(w.events()) + 1))


def test_the_first_events_describe_the_whole_setup(worker):
    w = worker(setup=setup_of())
    applied = w.ready()
    assert applied["setup"]["parts"]["BELT-010"] == {"stock": 10, "reorder_level": 3} and applied["setup"]["work_orders"]["WO-2026-0903"] == "OPEN"
    assert applied["expected"] == {"accepted": True, "stock": 8, "warning": False} and applied["title"] == "Custom"
    assert [e["type"] for e in w.events()] == ["reset_started", "session_started", "state_applied"]


def test_queued_messages_run_in_order_under_their_own_id(worker):
    w = worker([reply("one", "first", delay_s=1.2)] + [reply("same", "same")] * 2 + [reply("last", "last")])
    w.ready()
    w.say("first")
    w.wait_for("call_start")
    ids = [w.say("same"), w.say("same"), w.say("last")]
    refused = w.say("too many")
    w.say("last", id=ids[2])                                                    # the same id twice
    assert w.wait_for("notice")["command"] == refused
    w.turn(4)
    assert [e["id"] for e in w.events("queued")] == ids
    assert [e["command"] for e in w.events("turn_started")] == ["k1", *ids]
    w.end()
    assert len(w.events("turn_started")) == 4


# ---- stop ------------------------------------------------------------------------------------------------


def test_stop_during_the_model_wait_and_during_the_pause(worker):
    w = worker([reply("late", "slow", delay_s=8), click("Inventory", "act"), reply("fine", "next")], pace="slow")
    w.ready()
    w.say("slow")
    w.wait_for("call_start")
    asked = time.time()
    w.send("stop", turn=1)
    ended = w.wait_for("turn_ended")
    assert ended["status"] == "stopped" and ended["at"] - asked < 1 and w.events("call_end")[-1]["outcome"] == "cancelled"
    assert ended["can_retry"] is True

    w.send("stop", turn=1)                                                      # an old one does nothing
    w.say("act")
    w.wait_for("action")
    asked = time.time()
    w.send("stop", turn=2)
    ended = w.wait_for("turn_ended", 2)
    assert ended["status"] == "stopped" and ended["at"] - asked < 1 and not w.events("result")
    w.say("next")
    assert w.turn(3)["status"] == "done"
    assert "The user stopped you" in w.sent()[-1]["text"]


@pytest.mark.parametrize("queue", [0, 3])
def test_stop_during_a_browser_action_sends_nothing_more_for_that_turn(worker, queue):
    w = worker([click("Inventory", "act")] + [reply("ok", f"q{i}") for i in range(queue)], hooks={"slow_action_s": 1.0})
    w.ready()
    w.say("act")
    w.wait_for("action")
    time.sleep(0.6)                                                             # the pause is over, the action runs
    for i in range(queue):
        w.say(f"q{i}")
    w.send("stop", turn=1)
    ended = w.wait_for("turn_ended")
    assert ended["status"] == "stopped" and w.events("result")[0]["outcome"] == "ok"      # a started action is finished
    if queue:
        w.wait_for("turn_ended", 1 + queue)
    w.end()
    assert [s["message"] for s in w.sent()] == ["act"] + [f"q{i}" for i in range(queue)]


def test_end_behind_queued_messages_sends_nothing_more(worker):
    w = worker([click("Inventory", "act")], hooks={"slow_action_s": 1.0})
    w.ready()
    w.say("act")
    w.wait_for("action")
    time.sleep(0.6)
    for i in range(3):
        w.say(f"q{i}")
    children = alive_descendants(w.process.pid)
    w.end()
    assert len(w.sent()) == 1 and not [pid for pid in children if psutil.pid_exists(pid)]


# ---- limits and failures of the model ----------------------------------------------------------------------


def test_the_deadline_ends_a_turn_and_a_late_answer_does_not_count(worker):
    w = worker([reply("too late", delay_s=3)], hooks={"turn_seconds": 1.0})
    w.ready()
    w.say("hello")
    ended = w.wait_for("turn_ended")
    assert (ended["status"], ended["error_kind"]) == ("error", "timeout") and not w.events("reply")


def test_a_missing_element_is_tried_again_with_the_error(worker):
    w = worker([click("No such link"), click("Inventory"), reply("ok")])
    w.ready()
    w.say("go")
    assert w.turn(1)["status"] == "done"
    assert w.events("result")[0]["outcome"] == "failed"
    assert "Your last action could not be carried out" in w.sent()[1]["text"] and "could not be carried out" not in w.sent()[2]["text"]


def test_the_stop_amount_ends_a_turn_and_can_be_raised(worker):
    w = worker([click("Inventory"), reply("done", "again")], cost=0.0018, limit=0.003)
    w.ready()
    w.say("go")
    ended = w.wait_for("turn_ended")
    assert ended["status"] == "limit" and len(w.sent()) == 1 and "$0.00" in ended["detail"]
    w.send("limit", usd=0.5)
    assert w.wait_for("budget", limit_usd=0.5)["spent_usd"] == pytest.approx(0.0018)
    w.say("again")
    assert w.turn(2)["status"] == "done"


def test_a_failed_turn_without_a_form_can_be_tried_again(worker):
    w = worker([{"fail": 400}, reply("ok", "go"), {"fail": 400}])
    w.ready()
    w.say("go")
    ended = w.wait_for("turn_ended")
    assert (ended["status"], ended["error_kind"], ended["can_retry"]) == ("error", "model_failed", True)
    w.send("retry", turn=1)
    assert w.turn(2)["status"] == "done" and w.sent()[1]["message"] == "go"
    w.say("again")
    w.turn(3)
    w.send("apply", setup=setup_of(), case_id=None)
    w.wait_for("state_applied", 2)
    refused = w.send("retry", turn=3)                                           # the world is another one now
    assert w.wait_for("notice")["command"] == refused


def test_a_failure_after_a_sent_form_offers_no_second_try(worker):
    w = worker([*FORM, {"fail": "network"}, {"fail": "network"}, reply("ok")])
    w.ready()
    w.say("Issue 2 belts")
    ended = w.wait_for("turn_ended")
    assert (ended["error_kind"], ended["submitted"], ended["can_retry"]) == ("model_unreachable", True, False) and stock(w) == 8
    w.send("retry", turn=1)
    w.wait_for("notice")
    w.say("check it")
    w.turn(2)
    assert stock(w) == 8 and "You already submitted the issue form (BELT-010, quantity 2, WO-2026-0903)" in w.sent()[-1]["text"]


# ---- tests ("Run test") ---------------------------------------------------------------------------------------


def test_a_first_case_and_a_second_one_on_fresh_data(worker):
    say = reply("The stock is 6, it should be 8.", verdict="FAIL", claim="wrong_balance", observed_stock=6)
    warning = {"type": "inspect", "part_id": "SEN-015"}
    w = worker([*FORM, say, *FORM, reply("All fine.", verdict="PASS"), click("Inventory"), reply("It warns.", verdict="PASS")],
               setup=setup_of(bug="DEF-03"), case_id="C2", run=True)
    first = w.wait_for("oracle", turn=1)
    assert first["case"]["verdict"] == "FAIL" and first["case"]["claim_true"] is True and first["agent_verdict"] == "FAIL"
    assert first["data"]["lines"] == [{"text": "BELT-010 stock is 6, rules give 8", "since": "new"}]
    started = w.wait_for("turn_started")
    assert (started["source"], started["title"], started["expected"]["stock"]) == ("case", "Double deduction", 8)
    assert w.sent()[0]["message"].startswith("Test case\nPrecondition: BELT-010") and "DEF" not in w.sent()[0]["text"]
    w.turn(1)

    again = w.send("case", setup=setup_of(bug="DEF-03"), case_id="C2")
    second = w.wait_for("oracle", turn=2)
    assert second["case"]["verdict"] == "FAIL" and second["case"]["stock"] == 6                # fresh data: 6 and not 2
    assert second["agent_verdict"] == "PASS" and second["case"]["claim_true"] is None          # the agent missed it
    assert w.events("turn_started")[1]["command"] == again
    w.turn(2)
    w.send("case", setup=setup_of(test=warning), case_id=None)
    third = w.wait_for("oracle", turn=3)
    assert third["case"]["verdict"] == "PASS" and third["data"]["lines"] == []


# ---- fresh worlds --------------------------------------------------------------------------------------------------


def test_a_fresh_world_knows_nothing_of_the_old_one(worker):
    w = worker([*FORM, reply("sent"), {"action": "back"}, reply("home")])
    w.ready()
    w.say("Issue 2 belts")
    w.turn(1)
    old = w.session()["mes"]
    picture = (w.folder / "live" / "frame.jpg").stat().st_mtime_ns
    w.send("apply", case_id=None, setup=setup_of(parts={"BELT-010": {"stock": 41}}))
    w.wait_for("state_applied", 2)
    assert w.session()["mes"] != old and not psutil.pid_exists(old["pid"]) and stock(w) == 41
    assert (w.folder / "live" / "frame.jpg").stat().st_mtime_ns != picture
    w.say("go back")
    turn = w.turn(2)
    assert turn["submissions"] == [] and all("127.0.0.1" in u or u == "about:blank" for u in turn["pages_shown"])
    assert w.events("oracle")[-1]["data"]["lines"] == [] and "the data was reset by the user" in w.sent()[-1]["text"]


def test_the_picture_shows_the_loaded_page_and_keeps_moving(worker):
    w = worker([reply("ok", delay_s=2)], hooks={"slow_home_s": 1.0})
    assert w.ready()["ms"] >= 1000
    frame = w.folder / "live" / "frame.jpg"
    assert len(frame.read_bytes()) > 8000                                       # not a blank page


def test_without_any_picture_the_world_is_not_usable(worker):
    w = worker(hooks={"no_pictures": True})
    assert "no picture" in w.wait_for("reset_needed")["reason"] and not w.events("state_applied")


def test_unreadable_data_at_the_start_does_not_stop_the_session(worker):
    w = worker([click("Inventory"), reply("ok")], hooks={"unreadable": [True, False]})
    w.ready()
    assert "could not be read at the start" in w.wait_for("notice")["text"]
    w.say("go")
    assert w.turn(1)["status"] == "done" and w.events("oracle")[0]["data"]["status"] == "ok"


def test_a_page_that_dies_while_idle_is_repaired_by_apply(worker):
    w = worker([reply("ok")])
    w.ready()
    kill_page(w.process.pid)
    needed = w.wait_for("reset_needed")
    assert needed["reason"] and w.session()["status"] == "needs_reset"
    w.say("hello?")
    assert w.wait_for("notice")["text"] == PRESS_APPLY
    w.send("apply", case_id=None, setup=setup_of())
    w.wait_for("state_applied", 2)
    w.say("hello")
    assert w.turn(1)["status"] == "done"


def test_a_fresh_world_that_fails_can_be_asked_for_again(worker):
    w = worker(hooks={"fail_mes_start": 1})
    w.wait_for("reset_needed")
    w.send("apply", case_id="C1", setup=setup_of())
    assert w.wait_for("state_applied")["title"] == "Normal issue"
    assert [e["type"] for e in w.events()] == ["reset_started", "reset_needed", "reset_started", "session_started", "state_applied"]


def test_numbers_and_tests_wait_for_the_agent(worker):
    w = worker([reply("ok", delay_s=1.0)])
    w.ready()
    w.say("hello")
    w.wait_for("call_start")
    refused = w.send("apply", case_id=None, setup=setup_of())
    assert w.wait_for("notice")["command"] == refused
    w.turn(1)
    assert len(w.events("state_applied")) == 1


# ---- the end of a session --------------------------------------------------------------------------------------------


def test_an_idle_session_ends_by_itself(worker):
    w = worker(hooks={"max_idle_s": 0.5})
    w.ready()
    assert w.process.wait(timeout=15) == 0 and w.events()[-1]["reason"] == "idle"


def test_the_heartbeat_goes_on_during_a_long_answer(worker):
    w = worker([reply("ok", delay_s=2)])
    w.ready()
    w.say("hello")
    w.wait_for("call_start")
    beats = set()
    for _ in range(12):
        beats.add((w.folder / "beat").stat().st_mtime_ns)
        time.sleep(0.1)
    assert len(beats) >= 3


def test_nothing_is_left_when_the_owner_dies(worker, tmp_path):
    owner = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    process = psutil.Process(owner.pid)
    w = worker(env={"MES_JOB_OWNER": json.dumps({"pid": owner.pid, "create_time": process.create_time()})})
    w.ready()
    children = alive_descendants(w.process.pid)
    assert children
    owner.kill()
    owner.wait()
    w.process.wait(timeout=10)
    w.until(lambda: not [pid for pid in children if psutil.pid_exists(pid)], "a process was left", timeout=5)


def test_a_worker_nobody_registers_starts_nothing(tmp_path, monkeypatch, worker):
    w = worker(register=False)
    seen = set()
    deadline = time.monotonic() + 14
    while w.process.poll() is None and time.monotonic() < deadline:
        for pid in alive_descendants(w.process.pid):
            try:
                seen.add(" ".join(psutil.Process(pid).cmdline()))
            except psutil.Error:
                pass
        time.sleep(0.1)
    # in a Windows virtual environment the worker itself is the child of python.exe
    assert w.process.returncode == 3 and not [c for c in seen if "src.workspace.session" not in c] and not w.events()


# ---- secrets ------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("key", [MARKER, GO_KEY], ids=["openrouter", "opencode"])
def test_no_key_is_in_a_file_of_the_session(worker, key):
    w = worker([{"action": "type", "element_name": "Quantity", "value": f"x{key}", "thought": f"I use {key}"},
                reply(f"The key is {key}", "go"), reply("fine", "go"), {"fail": 401, "reason": f"bad key {key}"}],
               env={"OPENCODE_API_KEY": GO_KEY})
    w.ready()
    w.say("go")
    turn = w.turn(1)
    assert turn["status"] == "done" and [e["reason"] for e in w.events("answer_invalid")] == ["the answer was not usable"] * 2
    assert not w.events("action")
    w.say("more")
    assert "[key removed]" in w.turn(2)["detail"]
    w.end()
    assert scan([w.folder], key) == [] and key not in "".join(
        p.read_text(encoding="utf-8", errors="ignore") for p in w.folder.rglob("*") if p.is_file())


def test_a_crash_does_not_print_the_keys(worker):
    w = worker(hooks={"crash": True}, env={"OPENCODE_API_KEY": GO_KEY})
    assert w.process.wait(timeout=15) == 1
    log = (w.folder / "session.log").read_text(encoding="utf-8")
    assert "RuntimeError" in log and MARKER not in log and GO_KEY not in log and w.events()[-1] == w.events("session_ended")[0]
    assert w.events()[-1]["reason"] == "error"
