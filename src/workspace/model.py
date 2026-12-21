"""The model client of a live session: one request at a time, a budget, and a "Stop" that works.

The worker's main thread owns the whole procedure (design 10.3); a helper thread only carries
one HTTP request and puts what it receives into a queue. So the main thread can keep the live
picture moving, take commands and end a turn while an answer is still on its way.

Money (design 10.2). Before every request its worst case is reserved, and the request is sent
only if reported costs plus all open reservations stay within the session's stop amount. A
reservation is replaced by the real cost only when the provider reports it, however late.
OpenRouter is also told the highest price it may charge (`provider.max_price`); on an OpenCode Go
plan the cost is what the request counts, and a request that the plan did not cover ends the
session's requests (src/workspace/provider.py). This is a guard that rests on how the provider
bills; the hard cap is the credit limit on the key, or the plan's own limits.
"""

import json
import math
import queue
import threading
import time
from pathlib import Path

import httpx

from src.harness.records import append_jsonl, ledger_dispatch, ledger_response
from src.llm.client import REASK_TEXT, ChatReply, LLMError, build_messages, parse_json_reply
from src.llm.scripted import element_refs
from src.workspace import limits
from src.workspace.agent import message_in
from src.workspace.events import scrub
from src.workspace.provider import OFF_PLAN, Provider

SENT_FILE = "scripted_sent.jsonl"   # what reached the scripted model, for the tests


class CostLimit(Exception):
    """The next request could pass the stop amount. Nothing was sent."""


class BillingProblem(Exception):
    """A request cost more than its worst case: no further paid request in this session."""


class ModelFailure(LLMError):
    """No usable answer. `kind`: network, provider or not_json."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


# ---- money: whole millionths of a dollar, so sums are exact ------------------------------------


def micro(usd: float) -> int:
    return math.ceil(round(usd * 1_000_000, 6))


def reserve(request_text: str, has_picture: bool, prices: tuple[float, float], max_tokens: int) -> int:
    """The most one request can cost, in millionths of a dollar: one token per byte of text, the
    picture, and an answer of full length. `prices` are dollars per million tokens (in, out)."""
    tokens_in = len(request_text.encode("utf-8")) + (limits.PICTURE_TOKENS if has_picture else 0)
    return math.ceil(tokens_in * prices[0] + max_tokens * prices[1])


class Budget:
    def __init__(self, limit_usd: float, on_change=lambda **amounts: None):
        self.limit = micro(limit_usd)
        self.spent = 0
        self.open: dict[str, int] = {}
        self.problem = ""              # why no further request may be sent, or ""
        self._on_change = on_change

    @property
    def reserved(self) -> int:
        return sum(self.open.values())

    def amounts(self) -> dict:
        return {"spent_usd": self.spent / 1e6, "reserved_usd": self.reserved / 1e6, "limit_usd": self.limit / 1e6}

    def set_limit(self, usd: float) -> None:
        if micro(usd) != self.limit:
            self.limit = micro(usd)
            self._on_change(**self.amounts())

    def admit(self, call: str, amount: int) -> None:
        """Reserve `amount` for a request, or raise: then the request must not be sent."""
        if self.problem:
            raise BillingProblem(self.problem)
        if self.spent + self.reserved + amount > self.limit:
            raise CostLimit(f"the next request could pass the stop amount of ${self.limit / 1e6:.2f}")
        self.open[call] = amount
        self._on_change(**self.amounts())

    def settle(self, call: str, cost_usd: float | None) -> None:
        """The provider reported a cost: it replaces the reservation. No cost: it stays."""
        if cost_usd is None or call not in self.open:
            return
        reserved, cost = self.open.pop(call), micro(cost_usd)
        self.spent += cost
        if cost > reserved:
            self.problem = (f"a request cost ${cost / 1e6:.4f}, more than its worst case of ${reserved / 1e6:.4f}")
        self._on_change(**self.amounts())


# ---- what carries one request --------------------------------------------------------------------


def request_body(provider: Provider, system: str, user_text: str, image_jpeg: bytes | None, temperature: float,
                 prices: tuple[float, float] | None = None) -> dict:
    """`prices`: allow less than the provider's own prices (the ceiling check does)."""
    return {"model": provider.model, "messages": build_messages(system, user_text, image_jpeg), "temperature": temperature,
            "max_tokens": limits.MAX_OUTPUT_TOKENS, "response_format": {"type": "json_object"},
            **provider.fields(prices, limits.REASONING)}


def _problem(data) -> tuple[str, int | None] | None:
    """(what the provider says is wrong, its code) in an answer with HTTP 200, or None."""
    if not isinstance(data, dict):
        return "the answer is not JSON", None
    choices = data.get("choices") or []
    first = choices[0] if choices and isinstance(choices[0], dict) else {}
    error = data.get("error") or first.get("error")
    if not error and first:
        return None
    if isinstance(error, dict):
        return str(error.get("message") or "provider error")[:200], error.get("code") if isinstance(error.get("code"), int) else None
    return str(error or "the answer is empty")[:200], None


def _error(kind: str, reason: str, code: int | None = None) -> dict:
    refused = code is not None and 400 <= code < 500 and code not in (408, 429)
    return {"error": kind, "reason": f"HTTP {code}: {reason}" if code else reason, "again": not refused}


def ask_once(client: httpx.Client, body: dict, provider: Provider) -> dict:
    """Send one request and return its answer, or {"error", "reason", "again"}. Never raises."""
    try:
        response = client.post(provider.url, json=body, headers=provider.headers())
    except httpx.TransportError as error:
        return _error("network", type(error).__name__)
    except Exception as error:  # noqa: BLE001 - e.g. the connection was closed by "Stop"
        return _error("network", type(error).__name__)
    if response.status_code != 200:
        return _error("provider", response.text[:200], response.status_code)
    try:
        data = response.json()
    except ValueError:
        data = None
    if (problem := _problem(data)) is not None:
        return _error("provider", *problem)
    usage = data.get("usage") or {}
    return {"text": (data["choices"][0].get("message") or {}).get("content") or "",
            "tokens_in": usage.get("prompt_tokens"), "tokens_out": usage.get("completion_tokens"), **provider.money(usage)}


class _Threads:
    """One daemon thread per request; its result goes into `results` as (call id, item)."""

    def __init__(self):
        self.results: queue.Queue = queue.Queue()
        self._threads: list[threading.Thread] = []

    def _start(self, call: str, work) -> None:
        self._threads = [t for t in self._threads if t.is_alive()]
        thread = threading.Thread(target=lambda: self.results.put((call, work())), name=f"model-{call}", daemon=True)
        self._threads.append(thread)
        thread.start()

    def cancel(self, call: str) -> None:
        pass

    def close(self) -> None:
        for thread in self._threads:
            thread.join(2.0)


class LiveTransport(_Threads):
    """The real provider. Its key is only ever sent to its constant address."""

    def __init__(self, provider: Provider, transport: httpx.BaseTransport | None = None):
        super().__init__()
        self._provider = provider
        self._transport = transport
        self._clients: dict[str, httpx.Client] = {}

    def send(self, call: str, body: dict) -> None:
        client = httpx.Client(transport=self._transport, timeout=limits.REQUEST_TIMEOUT_S)
        self._clients[call] = client

        def work() -> dict:
            try:
                return ask_once(client, body, self._provider)
            finally:
                client.close()

        self._start(call, work)

    def cancel(self, call: str) -> None:
        client = self._clients.pop(call, None)
        if client is not None:
            client.close()

    def close(self) -> None:
        for call in list(self._clients):
            self.cancel(call)
        super().close()


class ScriptedTransport(_Threads):
    """Answers from a script file, for tests without a model and without cost.

    {"cost_usd": 0.0006, "replies": [{...}, ...]}: each reply is the model's answer as an object
    (`element_name` is resolved to the element's number, as in src/llm/scripted.py) and may hold

        for_message   the user message it belongs to; another one gives a marked failure
        delay_s       how long the answer takes
        raw           the answer as plain text, instead of an object
        fail          "network", or an HTTP code such as 500
        reason        the provider's message for `fail`
        cost_usd      this answer's cost; null means that the provider reports none
    """

    def __init__(self, script: Path | str, folder: Path | str, keys: str | tuple[str, ...] | None = None):
        super().__init__()
        data = json.loads(Path(script).read_text(encoding="utf-8"))
        self.replies = list(data["replies"])
        self.cost = data.get("cost_usd", 0.0)
        self.sent = Path(folder) / SENT_FILE
        self.keys = keys
        self._closing = threading.Event()

    def send(self, call: str, body: dict) -> None:
        content = body["messages"][-1]["content"]
        text = content if isinstance(content, str) else content[0]["text"]
        append_jsonl(self.sent, scrub({"call": call, "at": time.time(), "message": message_in(text), "text": text}, self.keys))
        reply = dict(self.replies.pop(0)) if self.replies else {"fail": 400, "reason": "the script has no more replies"}
        self._start(call, lambda: self._answer(reply, text))

    def _answer(self, reply: dict, text: str) -> dict:
        wanted, delay = reply.pop("for_message", None), reply.pop("delay_s", 0)
        cost, fail = reply.pop("cost_usd", self.cost), reply.pop("fail", None)
        self._closing.wait(delay)
        if wanted is not None and wanted != message_in(text):
            return _error("provider", f"SCRIPT MISMATCH: expected the message {wanted!r}, got {message_in(text)!r}", 400)
        if fail == "network":
            return _error("network", reply.get("reason", "ConnectError"))
        if fail is not None:
            return _error("provider", reply.get("reason", "scripted failure"), int(fail))
        if "raw" in reply:
            answer = reply["raw"]
        else:
            if (name := reply.pop("element_name", None)) is not None:
                reply["element"] = element_refs(text).get(name, 999)
            answer = json.dumps(reply, ensure_ascii=False)
        return {"text": answer, "tokens_in": len(text) // 4, "tokens_out": len(answer) // 4, "cost_usd": cost}

    def close(self) -> None:
        self._closing.set()
        super().close()


# ---- the procedure --------------------------------------------------------------------------------


class SessionModel:
    """chat_json() for the planner. `wait(ms)` and `checkpoint()` belong to the worker: they keep
    the picture moving, take commands, and raise when the turn must end."""

    def __init__(self, transport, budget: Budget, provider: Provider, *, ledger: Path | str, emit, wait, checkpoint,
                 temperature: float = 0.0, keys: str | tuple[str, ...] | None = None, clock=time.monotonic):
        self.transport, self.budget, self.provider = transport, budget, provider
        self.ledger, self.temperature, self.keys = Path(ledger), temperature, keys
        self._emit, self._wait, self._checkpoint, self._clock = emit, wait, checkpoint, clock
        self.turn = self.step = 0        # set by the worker and the stage, for the events
        self.title = ""
        self.on_sent = lambda: None      # called right after a request was sent (evidence, design 5.7)
        self.failure = ""                # the kind of the last ModelFailure
        self.spent_in_turn = 0           # reported cost since the worker set it to 0
        self.ms = self.first_ms = 0      # model time of the current step
        self._calls = 0
        self._current: str | None = None
        self._arrived: dict | None = None

    # ---- results of helper threads --------------------------------------------------------

    def collect(self) -> None:
        """Take what the helper threads delivered. Called at every checkpoint, also while idle: a
        cancelled request that is answered late still brings its real cost."""
        while True:
            try:
                call, item = self.transport.results.get_nowait()
            except queue.Empty:
                return
            if call == self._current:
                self._arrived = item
            else:
                self._book(call, item)

    def _book(self, call: str, item: dict) -> None:
        """Write a complete answer's cost into the ledger and the budget."""
        if "error" in item:
            return                        # billed or not, nobody says: the reservation stays
        ledger_response(self.ledger, call, item["tokens_in"], item["tokens_out"], item["cost_usd"])
        if item["cost_usd"] is not None and call in self.budget.open:
            self.spent_in_turn += micro(item["cost_usd"])
        self.budget.settle(call, item["cost_usd"])
        if item.get("off_plan"):
            self.budget.problem = OFF_PLAN

    # ---- one HTTP request -----------------------------------------------------------------

    def _request(self, system: str, user_text: str, image_jpeg: bytes | None, kind: str) -> dict:
        self._checkpoint()
        if min(self.provider.prices) <= 0:
            raise CostLimit("the prices are not set, so no request can be bounded")
        amount = reserve(system + user_text, image_jpeg is not None, self.provider.prices, limits.MAX_OUTPUT_TOKENS)
        self._calls += 1
        call = f"c{self._calls}"
        self.budget.admit(call, amount)
        ledger_dispatch(self.ledger, call, amount / 1e6)
        started = self._clock()
        self._current, self._arrived = call, None
        self.transport.send(call, request_body(self.provider, system, user_text, image_jpeg, self.temperature))
        self._emit("call_start", call=call, turn=self.turn, step=self.step, kind=kind, title=self.title,
                   reserved_usd=amount / 1e6)
        self.on_sent()

        def finish(outcome: str, item: dict, reason: str = "") -> dict:
            ms = round((self._clock() - started) * 1000)
            self.ms += ms
            self.first_ms = item.get("first_ms") or self.ms
            self._current = self._arrived = None
            if item:
                self._book(call, item)
            self._emit("call_end", call=call, turn=self.turn, outcome=outcome, ms=ms, first_ms=item.get("first_ms"),
                       tokens_in=item.get("tokens_in"), tokens_out=item.get("tokens_out"), cost_usd=item.get("cost_usd"),
                       spent_usd=self.budget.spent / 1e6, reserved_usd=self.budget.reserved / 1e6, reason=reason)
            return item

        try:
            while True:
                self.collect()
                if self._arrived is not None:
                    break
                if self._clock() - started > limits.REQUEST_TIMEOUT_S:
                    self.transport.cancel(call)
                    return finish("failed", _error("network", "no answer in time"), "no answer in time")
                self._wait(limits.SLICE_MS)
        except BaseException:              # "Stop", "End session", the deadline, a dead page
            self.transport.cancel(call)
            finish("cancelled", self._arrived or {})
            raise
        item = self._arrived
        if "error" in item:
            return finish("failed", item, item["reason"])
        return finish("ok", item)

    # ---- one answer -----------------------------------------------------------------------

    def _fail(self, kind: str, message: str):
        self.failure = kind
        raise ModelFailure(kind, scrub(message, self.keys))

    def chat_json(self, system: str, user_text: str, image_jpeg: bytes | None = None) -> tuple[dict, ChatReply]:
        """The model's answer as an object. Network problems are tried again once, an answer that
        is not JSON is asked for once more; every try is a request of its own with its own
        reservation. Raises ModelFailure, CostLimit, BillingProblem, or what a checkpoint raises."""
        text, kind, tries, asked_again = user_text, "first", 0, False
        self.ms = self.first_ms = 0
        while True:
            item = self._request(system, text, image_jpeg, kind)
            if "error" in item:
                tries += 1
                if not item["again"] or tries >= limits.REQUEST_TRIES:
                    self._fail(item["error"], f"the model could not be reached ({item['reason']})")
                self._wait(limits.RETRY_PAUSE_S * 1000)
                kind = "retry"
                continue
            try:
                answer = parse_json_reply(item["text"])
            except ValueError as error:
                if asked_again:
                    self._fail("not_json", f"the model did not answer with a JSON object twice: {error}")
                asked_again, kind, text = True, "reask", f"{user_text}\n\n{REASK_TEXT}"
                continue
            return answer, ChatReply(text=item["text"], tokens_in=item["tokens_in"], tokens_out=item["tokens_out"],
                                     cost_usd=item["cost_usd"], latency_s=self.ms / 1000)

    def close(self) -> None:
        self.transport.close()
        self.collect()
