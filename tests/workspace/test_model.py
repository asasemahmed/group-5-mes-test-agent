"""The model client of a session, with a mocked provider. Nothing here costs money."""

import json
import threading
import time

import httpx
import pytest

from src.workspace import limits
from src.workspace.model import (BillingProblem, Budget, CostLimit, LiveTransport, ModelFailure, ScriptedTransport, SessionModel,
                                 micro, reserve)
from src.workspace.provider import OFF_PLAN, OPENCODE, OPENROUTER, Provider

KEY = "sk-marker-0123456789"
PRICES = (0.15, 0.50)
GOOD = '{"action": "reply", "text": "ok"}'


def answer(text=GOOD, cost=0.0006):
    usage = {"prompt_tokens": 100, "completion_tokens": 10} | ({} if cost is None else {"cost": cost})
    return httpx.Response(200, json={"choices": [{"message": {"content": text}}], "usage": usage})


class Stopped(Exception):
    pass


class Desk:
    """A SessionModel with its worker replaced by simple functions."""

    def __init__(self, tmp_path, handler=None, limit=0.25, prices=PRICES, transport=None, plan=False):
        self.events, self.requests, self.waited = [], [], 0.0
        self.stop = False

        def handle(request):
            self.requests.append(json.loads(request.content))
            result = handler(len(self.requests))
            if isinstance(result, Exception):
                raise result
            return result

        self.ledger = tmp_path / "usage.jsonl"
        self.budget = Budget(limit, on_change=lambda **amounts: self.emit("budget", **amounts))
        provider = Provider(OPENCODE if plan else OPENROUTER, "test/model", prices, KEY, "https://provider.example/chat", plan=plan)
        self.transport = transport or LiveTransport(provider, httpx.MockTransport(handle))
        self.model = SessionModel(self.transport, self.budget, provider, ledger=self.ledger, emit=self.emit, wait=self.wait,
                                  checkpoint=self.checkpoint, keys=(KEY,))

    def emit(self, type_, /, **data):
        self.events.append({"type": type_, **data})

    def of(self, type_):
        return [e for e in self.events if e["type"] == type_]

    def checkpoint(self):
        self.model.collect()
        if self.stop:
            raise Stopped()

    def wait(self, ms):
        self.waited += ms
        end = time.monotonic() + min(ms, 50) / 1000      # the pause before a retry is not really waited for
        while time.monotonic() < end:
            self.checkpoint()
            time.sleep(0.005)

    def ask(self, picture=b"jpeg"):
        return self.model.chat_json("system", "user text", picture)

    def lines(self):
        return [json.loads(line) for line in self.ledger.read_text(encoding="utf-8").splitlines()]


@pytest.fixture
def desk(tmp_path):
    made = []

    def make(handler=None, **options):
        made.append(Desk(tmp_path, handler, **options))
        return made[-1]

    yield make
    for one in made:
        one.stop = False
        one.model.close()


def test_a_good_answer(desk):
    d = desk(lambda n: answer())
    result, chat = d.ask()
    assert result == {"action": "reply", "text": "ok"} and (chat.tokens_in, chat.cost_usd) == (100, 0.0006)
    assert d.budget.spent == 600 and d.budget.reserved == 0
    assert [e["outcome"] for e in d.of("call_end")] == ["ok"]
    body = d.requests[0]
    assert body["provider"] == {"max_price": {"prompt": 0.15, "completion": 0.5}} and body["max_tokens"] == limits.MAX_OUTPUT_TOKENS


def test_the_worst_case_counts_bytes_the_picture_and_a_full_answer():
    assert reserve("abc", False, (1.0, 2.0), 100) == 203
    assert reserve("سير", False, (1.0, 2.0), 0) == 6                     # bytes, not characters
    assert reserve("", True, (0.15, 0.5), 1500) == 450 + 750
    assert micro(0.0000001) == 1 and micro(0.1 + 0.2) == 300_000        # rounded up, without float noise


def test_a_network_error_is_tried_again_once(desk):
    d = desk(lambda n: httpx.ConnectError("no route") if n == 1 else answer())
    d.ask()
    assert len(d.of("call_start")) == len(d.of("call_end")) == 2 and d.of("call_start")[1]["kind"] == "retry"
    assert d.budget.open == {"c1": d.budget.open["c1"]}                   # nobody says whether the first one was billed
    assert d.waited >= 1000


def test_two_network_errors_end_the_step(desk):
    d = desk(lambda n: httpx.ReadTimeout("slow"))
    with pytest.raises(ModelFailure, match="could not be reached") as failure:
        d.ask()
    assert failure.value.kind == "network" and len(d.requests) == 2 and d.model.failure == "network"


@pytest.mark.parametrize("status, tries", [(500, 2), (429, 2), (401, 1), (402, 1)])
def test_a_refusal_is_not_tried_again(desk, status, tries):
    d = desk(lambda n: httpx.Response(status, text=f"no: {KEY}"))
    with pytest.raises(ModelFailure) as failure:
        d.ask()
    assert failure.value.kind == "provider" and len(d.requests) == tries
    assert KEY not in str(failure.value) and "[key removed]" in str(failure.value)


def test_an_error_inside_an_answer_with_status_200(desk):
    d = desk(lambda n: httpx.Response(200, json={"error": {"message": "overloaded", "code": 503}}) if n == 1 else answer())
    d.ask()
    assert [e["outcome"] for e in d.of("call_end")] == ["failed", "ok"]


def test_an_answer_that_is_not_json_is_asked_for_once_more(desk):
    d = desk(lambda n: answer("I would click the button") if n == 1 else answer())
    d.ask()
    assert [e["kind"] for e in d.of("call_start")] == ["first", "reask"] and d.budget.spent == 1200
    d = desk(lambda n: answer("no"))
    with pytest.raises(ModelFailure, match="JSON object twice") as failure:
        d.ask()
    assert failure.value.kind == "not_json" and len(d.requests) == 2


def test_nothing_is_sent_when_it_could_pass_the_limit_or_the_price_is_missing(desk):
    d = desk(lambda n: answer(), limit=0.001)
    with pytest.raises(CostLimit):
        d.ask()
    assert d.requests == [] and d.events == [] and not d.ledger.exists()
    d = desk(lambda n: answer(), prices=(0, 0.5))
    with pytest.raises(CostLimit, match="prices"):
        d.ask()
    assert d.requests == []


def test_a_cost_above_its_reservation_ends_the_paid_requests(desk):
    d = desk(lambda n: answer(cost=0.02))
    d.ask()
    with pytest.raises(BillingProblem, match="more than its worst case"):
        d.ask()
    assert len(d.requests) == 1


def test_a_request_that_the_plan_did_not_cover_ends_the_requests(desk):
    def counted(cost, worth):
        usage = {"prompt_tokens": 100, "completion_tokens": 10, "cost": cost, "opencode": {"list_cost": worth}}
        return httpx.Response(200, json={"choices": [{"message": {"content": GOOD}}], "usage": usage})

    d = desk(lambda n: counted(0 if n < 3 else 0.0005, 0.0005), plan=True)
    d.ask(), d.ask()
    assert d.budget.spent == micro(0.001) and d.lines()[-1]["cost_usd"] == 0.0005     # the plan's limits count, not the bill
    assert d.ask()[0]["text"] == "ok"                                                 # paid by the balance: its answer is still used
    with pytest.raises(BillingProblem, match=OFF_PLAN):
        d.ask()
    assert len(d.requests) == 3


def test_two_open_reservations_and_their_late_costs_stay_within_the_limit():
    changes = []
    budget = Budget(0.25, on_change=lambda **amounts: changes.append(amounts))
    budget.spent = micro(0.242)
    budget.admit("a", micro(0.004))
    budget.admit("b", micro(0.004))
    with pytest.raises(CostLimit):
        budget.admit("c", 1)
    budget.settle("a", 0.0035)
    budget.settle("b", None)                                             # no cost reported: the reservation stays
    assert budget.spent + budget.reserved <= budget.limit and budget.reserved == 4000
    assert len(changes) == 3 and changes[-1] == {"spent_usd": 0.2455, "reserved_usd": 0.004, "limit_usd": 0.25}

    budget = Budget(0.25)
    budget.spent = micro(0.243)
    budget.admit("a", micro(0.004))
    with pytest.raises(CostLimit):
        budget.admit("b", micro(0.004))
    budget.set_limit(0.30)
    budget.admit("b", micro(0.004))


def test_answers_without_a_cost_keep_their_reservations_until_the_limit(desk):
    one = reserve("systemuser text", True, PRICES, limits.MAX_OUTPUT_TOKENS) / 1e6
    d = desk(lambda n: answer(cost=None), limit=one * 3.5)
    for _ in range(3):
        d.ask()
    with pytest.raises(CostLimit):
        d.ask()
    assert len(d.requests) == 3 and d.budget.spent == 0


def test_a_waiting_stop_sends_nothing(desk):
    d = desk(lambda n: answer())
    d.stop = True
    with pytest.raises(Stopped):
        d.ask()
    assert d.requests == [] and d.events == []


def script(tmp_path, *replies, cost=0.0006):
    path = tmp_path / "script.json"
    path.write_text(json.dumps({"cost_usd": cost, "replies": list(replies)}), encoding="utf-8")
    return ScriptedTransport(path, tmp_path, KEY)


def test_a_cancelled_call_keeps_its_reservation_until_its_late_answer(desk, tmp_path):
    d = desk(transport=script(tmp_path, {"action": "reply", "text": "late", "delay_s": 0.4}, {"action": "reply", "text": "b"}))
    threading.Timer(0.1, lambda: setattr(d, "stop", True)).start()
    with pytest.raises(Stopped):
        d.ask()
    assert [e["outcome"] for e in d.of("call_end")] == ["cancelled"] and d.budget.reserved > 0 and d.budget.spent == 0
    d.stop = False
    d.ask()                                                               # another call works meanwhile
    assert d.budget.spent == 600 and len(d.budget.open) == 1
    before = len(d.events)
    time.sleep(0.5)
    d.model.collect()                                                     # the worker is idle
    assert d.budget.spent == 1200 and d.budget.reserved == 0
    assert [e["type"] for e in d.events[before:]] == ["budget"]          # no model event, no retry
    assert sum(line["type"] == "response" for line in d.lines()) == 2 and len(d.transport.replies) == 0


def test_after_close_no_thread_of_the_client_is_alive(desk, tmp_path):
    d = desk(transport=script(tmp_path, {"action": "reply", "text": "x", "delay_s": 30}))
    d.stop = False
    threading.Timer(0.05, lambda: setattr(d, "stop", True)).start()
    with pytest.raises(Stopped):
        d.ask()
    d.model.close()
    assert not [t for t in threading.enumerate() if t.name.startswith("model-")]


def test_a_request_that_never_ends_is_given_up(desk, tmp_path, monkeypatch):
    monkeypatch.setattr(limits, "REQUEST_TIMEOUT_S", 0.1)
    d = desk(transport=script(tmp_path, *[{"action": "reply", "text": "x", "delay_s": 5}] * 2))
    with pytest.raises(ModelFailure, match="no answer in time"):
        d.ask()


def test_the_scripted_model_checks_the_message_it_answers(desk, tmp_path):
    d = desk(transport=script(tmp_path, {"for_message": "other", "action": "reply", "text": "x"}))
    with pytest.raises(ModelFailure, match="SCRIPT MISMATCH"):
        d.ask()
