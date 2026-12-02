"""Chat client for the model through OpenRouter (design section 6.3).

- The key is only ever sent to https://openrouter.ai; the address is a constant.
- Every request sets max_tokens and asks for one JSON object.
- Usage ledger: a "dispatch" line before each request (with an upper cost estimate)
  and a "response" line after it, so a run killed mid-call still counts the call.
- Transport retries: network errors, HTTP 429 and 5xx are retried with backoff. OpenRouter can
  also deliver a provider's error with HTTP 200 (an "error" object, no choices); that and a
  body that is not JSON are retried the same way, not passed on as the model's answer.
  A reply that is not a JSON object is re-asked once. Both are counted separately
  from the agent's own step retries.
- FakeChatClient answers from a script and records every request, for offline tests.
"""

import base64
import json
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from src.harness.records import ledger_dispatch, ledger_response

OPENROUTER_ORIGIN = "https://openrouter.ai"
CHAT_URL = OPENROUTER_ORIGIN + "/api/v1/chat/completions"

IMAGE_TOKEN_ALLOWANCE = 1500    # generous upper bound for one 1280 x 800 screenshot
REASK_TEXT = "Your last answer was not one valid JSON object. Answer again with exactly one JSON object and nothing else."


class LLMError(RuntimeError):
    pass


@dataclass
class ChatReply:
    text: str
    tokens_in: int | None = None
    tokens_out: int | None = None
    cost_usd: float | None = None
    latency_s: float = 0.0


@dataclass
class Counters:
    calls: int = 0
    transport_retries: int = 0
    json_reasks: int = 0

    def to_dict(self) -> dict:
        return {"model_calls": self.calls, "transport_retries": self.transport_retries, "json_reasks": self.json_reasks}


def parse_json_reply(text: str) -> dict:
    """A JSON object from a reply, tolerating a ```json fence or text around it."""
    cleaned = (text or "").strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`").strip()
        if cleaned.lower().startswith("json"):
            cleaned = cleaned[4:].strip()
    try:
        value = json.loads(cleaned)
    except json.JSONDecodeError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start == -1 or end <= start:
            raise ValueError("no JSON object in the reply") from None
        try:
            value = json.loads(cleaned[start:end + 1])
        except json.JSONDecodeError as error:
            raise ValueError(f"invalid JSON: {error}") from None
    if not isinstance(value, dict):
        raise ValueError("the reply is not a JSON object")
    return value


def build_messages(system: str, user_text: str, image_jpeg: bytes | None) -> list[dict]:
    if image_jpeg is None:
        content = user_text
    else:
        content = [{"type": "text", "text": user_text},
                   {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(image_jpeg).decode()}}]
    return [{"role": "system", "content": system}, {"role": "user", "content": content}]


class _JsonChat:
    """chat_json() on top of chat(): parse, and re-ask once if the reply is not a JSON object."""

    counters: Counters

    def chat_json(self, system: str, user_text: str, image_jpeg: bytes | None = None) -> tuple[dict, ChatReply]:
        reply = self.chat(system, user_text, image_jpeg)
        try:
            return parse_json_reply(reply.text), reply
        except ValueError:
            self.counters.json_reasks += 1
            retry = self.chat(system, f"{user_text}\n\n{REASK_TEXT}", image_jpeg)
            try:
                return parse_json_reply(retry.text), retry
            except ValueError as error:
                raise LLMError(f"the model did not answer with a JSON object twice: {error}") from None


class ChatClient(_JsonChat):
    def __init__(self, api_key: str, model: str, *, ledger_path: Path | str | None = None, temperature: float = 0.0,
                 max_tokens: int = 600, price_input_per_mtok: float | None = None, price_output_per_mtok: float | None = None,
                 max_transport_retries: int = 3, backoff_s: float = 1.0, timeout_s: float = 60.0,
                 transport: httpx.BaseTransport | None = None, sleep=time.sleep):
        if not api_key:
            raise LLMError("no API key: set OPENROUTER_API_KEY in .env")
        self._api_key = api_key
        self.model = model
        self.ledger_path = Path(ledger_path) if ledger_path else None
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.price_in = price_input_per_mtok
        self.price_out = price_output_per_mtok
        self.max_transport_retries = max_transport_retries
        self.backoff_s = backoff_s
        self._sleep = sleep
        self.counters = Counters()
        self._http = httpx.Client(transport=transport, timeout=timeout_s)

    def __repr__(self) -> str:
        return f"ChatClient(model={self.model!r}, key=<hidden>)"

    def close(self) -> None:
        self._http.close()

    def _estimate(self, system: str, user_text: str, has_image: bool) -> float:
        """Upper estimate of a call's cost, used when the real cost is unknown."""
        tokens_in = (len(system) + len(user_text)) / 3 + (IMAGE_TOKEN_ALLOWANCE if has_image else 0)
        price_in = self.price_in if self.price_in is not None else 1.0
        price_out = self.price_out if self.price_out is not None else 4.0
        return round((tokens_in * price_in + self.max_tokens * price_out) / 1_000_000, 8)

    def _cost(self, usage: dict) -> float | None:
        if usage.get("cost") is not None:
            return float(usage["cost"])
        tokens_in, tokens_out = usage.get("prompt_tokens"), usage.get("completion_tokens")
        if tokens_in is None or tokens_out is None or self.price_in is None or self.price_out is None:
            return None
        return (tokens_in * self.price_in + tokens_out * self.price_out) / 1_000_000

    def chat(self, system: str, user_text: str, image_jpeg: bytes | None = None) -> ChatReply:
        messages = build_messages(system, user_text, image_jpeg)
        body = {"model": self.model, "messages": messages, "temperature": self.temperature, "max_tokens": self.max_tokens,
                "response_format": {"type": "json_object"}, "usage": {"include": True}}
        estimate = self._estimate(system, user_text, image_jpeg is not None)
        last_problem = ""
        for attempt in range(self.max_transport_retries + 1):
            if attempt:
                self.counters.transport_retries += 1
                self._sleep(self.backoff_s * 2 ** (attempt - 1))
            call_id = uuid.uuid4().hex[:12]
            if self.ledger_path:
                ledger_dispatch(self.ledger_path, call_id, estimate)
            self.counters.calls += 1
            started = time.monotonic()
            try:
                response = self._http.post(CHAT_URL, json=body, headers={"Authorization": f"Bearer {self._api_key}"})
            except httpx.TransportError as error:
                last_problem = f"network error: {type(error).__name__}"
                continue  # no response line: the call's cost stays unknown and counts with its estimate
            latency = time.monotonic() - started
            if response.status_code == 429 or response.status_code >= 500:
                if self.ledger_path:
                    ledger_response(self.ledger_path, call_id, None, None, 0.0)  # refused calls are not billed
                last_problem = f"HTTP {response.status_code}"
                continue
            if response.status_code != 200:
                if self.ledger_path:
                    ledger_response(self.ledger_path, call_id, None, None, 0.0)
                raise LLMError(f"the model request was refused: HTTP {response.status_code}: {response.text[:200]}")
            try:
                data = response.json()
            except ValueError:
                data = None
            if not isinstance(data, dict):
                last_problem = "HTTP 200 with a body that is not JSON"
                continue  # no response line: counts with its estimate, like a lost reply
            choices = data.get("choices") or []
            problem = data.get("error") or (choices[0].get("error") if choices and isinstance(choices[0], dict) else None)
            if problem or not choices:
                code = problem.get("code") if isinstance(problem, dict) else None
                detail = str(problem.get("message", "") if isinstance(problem, dict) else problem or "no choices")[:200]
                if isinstance(code, int) and 400 <= code < 500 and code not in (408, 429):
                    if self.ledger_path:
                        ledger_response(self.ledger_path, call_id, None, None, 0.0)
                    raise LLMError(f"the model request was refused: provider error {code}: {detail}")
                last_problem = f"provider error {code or ''}: {detail}".replace("  ", " ")
                continue
            usage = data.get("usage") or {}
            text = (choices[0].get("message") or {}).get("content") or ""
            reply = ChatReply(text=text, tokens_in=usage.get("prompt_tokens"), tokens_out=usage.get("completion_tokens"),
                              cost_usd=self._cost(usage), latency_s=round(latency, 3))
            if self.ledger_path:
                ledger_response(self.ledger_path, call_id, reply.tokens_in, reply.tokens_out, reply.cost_usd)
            return reply
        raise LLMError(f"the model could not be reached after {self.max_transport_retries + 1} tries ({last_problem})")


@dataclass
class RecordedRequest:
    system: str
    user_text: str
    has_image: bool


class FakeChatClient(_JsonChat):
    """Answers from a script instead of calling a model. Records every request it gets.

    `replies` items are strings (returned as they are), dicts (returned as JSON) or
    callables taking the RecordedRequest and returning a string or dict.
    """

    def __init__(self, replies: list, ledger_path: Path | str | None = None, cost_per_call: float = 0.0):
        self.replies = list(replies)
        self.requests: list[RecordedRequest] = []
        self.counters = Counters()
        self.ledger_path = Path(ledger_path) if ledger_path else None
        self.cost_per_call = cost_per_call
        self.model = "fake"

    def close(self) -> None:
        pass

    def chat(self, system: str, user_text: str, image_jpeg: bytes | None = None) -> ChatReply:
        request = RecordedRequest(system, user_text, image_jpeg is not None)
        self.requests.append(request)
        self.counters.calls += 1
        call_id = uuid.uuid4().hex[:12]
        if self.ledger_path:
            ledger_dispatch(self.ledger_path, call_id, self.cost_per_call)
        if not self.replies:
            raise LLMError("the fake model has no more scripted replies")
        reply = self.replies.pop(0)
        if callable(reply):
            reply = reply(request)
        text = reply if isinstance(reply, str) else json.dumps(reply)
        if self.ledger_path:
            ledger_response(self.ledger_path, call_id, 0, 0, self.cost_per_call)
        return ChatReply(text=text, tokens_in=0, tokens_out=0, cost_usd=self.cost_per_call)
