"""Offline tests for the chat client: a fake OpenRouter answers, nothing is paid."""

import json
import logging

import httpx
import pytest

from src.harness.records import read_jsonl, summarise_ledger
from src.llm.client import ChatClient, FakeChatClient, LLMError, parse_json_reply

KEY = "sk-or-v1-canary-abcdef0123456789"


def ok(content='{"action": "click", "element": 3}', usage=None):
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}],
                                     "usage": usage if usage is not None else {"prompt_tokens": 100, "completion_tokens": 10, "cost": 0.00002}})


class Server:
    """Plays OpenRouter: hands out the scripted responses in order and keeps the requests."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def client(server, tmp_path, **kwargs):
    return ChatClient(KEY, "z-ai/glm-5.3-flash", ledger_path=tmp_path / "usage.jsonl", transport=httpx.MockTransport(server),
                      price_input_per_mtok=0.15, price_output_per_mtok=0.5, sleep=lambda s: None, **kwargs)


def bodies(server):
    return [json.loads(r.content) for r in server.requests]


def test_normal_reply_goes_to_openrouter_with_max_tokens(tmp_path):
    server = Server(ok())
    reply = client(server, tmp_path).chat("system", "user")
    assert reply.text == '{"action": "click", "element": 3}'
    assert (reply.tokens_in, reply.tokens_out, reply.cost_usd) == (100, 10, 0.00002)
    [request] = server.requests
    assert str(request.url) == "https://openrouter.ai/api/v1/chat/completions"
    assert request.headers["Authorization"] == f"Bearer {KEY}"
    body = bodies(server)[0]
    assert body["max_tokens"] > 0 and body["model"] == "z-ai/glm-5.3-flash" and body["temperature"] == 0
    assert body["response_format"] == {"type": "json_object"}


def test_image_is_attached_as_a_data_url(tmp_path):
    server = Server(ok())
    client(server, tmp_path).chat("system", "look", image_jpeg=b"\xff\xd8jpeg")
    content = bodies(server)[0]["messages"][1]["content"]
    assert content[0] == {"type": "text", "text": "look"}
    assert content[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


@pytest.mark.parametrize("status", [429, 500, 503])
def test_busy_or_failing_server_is_retried_with_backoff(tmp_path, status):
    waits = []
    server = Server(httpx.Response(status), httpx.Response(status), ok())
    chat = ChatClient(KEY, "m", ledger_path=tmp_path / "usage.jsonl", transport=httpx.MockTransport(server), sleep=waits.append)
    assert chat.chat("s", "u").cost_usd == 0.00002
    assert waits == [1.0, 2.0] and chat.counters.transport_retries == 2
    lines = read_jsonl(tmp_path / "usage.jsonl")
    assert [line["type"] for line in lines].count("dispatch") == 3


def test_network_failure_then_success_leaves_two_dispatches_and_one_response(tmp_path):
    server = Server(httpx.ConnectError("down"), ok())
    client(server, tmp_path).chat("s", "u")
    types = [line["type"] for line in read_jsonl(tmp_path / "usage.jsonl")]
    assert types == ["dispatch", "dispatch", "response"]
    summary = summarise_ledger(tmp_path / "usage.jsonl")
    assert summary.unknown_calls == 1 and summary.unknown_estimate_usd > 0


def test_retries_exhausted_raise_a_clear_error(tmp_path):
    server = Server(*[httpx.Response(503)] * 4)
    with pytest.raises(LLMError, match="could not be reached after 4 tries"):
        client(server, tmp_path).chat("s", "u")


def test_a_refused_request_is_not_retried(tmp_path):
    server = Server(httpx.Response(400, text="bad request"))
    with pytest.raises(LLMError, match="HTTP 400"):
        client(server, tmp_path).chat("s", "u")
    assert len(server.requests) == 1


def test_invalid_json_is_reasked_once(tmp_path):
    server = Server(ok("I would click the link."), ok('{"action": "click", "element": 3}'))
    chat = client(server, tmp_path)
    answer, _ = chat.chat_json("s", "u")
    assert answer == {"action": "click", "element": 3} and chat.counters.json_reasks == 1
    assert "not one valid JSON object" in bodies(server)[1]["messages"][1]["content"]


def test_invalid_json_twice_is_an_error(tmp_path):
    server = Server(ok("nope"), ok("still nope"))
    with pytest.raises(LLMError, match="twice"):
        client(server, tmp_path).chat_json("s", "u")


def test_cost_from_usage_from_prices_or_unknown(tmp_path):
    server = Server(ok(usage={"prompt_tokens": 1000, "completion_tokens": 100}), ok(usage={}))
    chat = client(server, tmp_path)
    assert chat.chat("s", "u").cost_usd == pytest.approx((1000 * 0.15 + 100 * 0.5) / 1e6)
    assert chat.chat("s", "u").cost_usd is None
    summary = summarise_ledger(tmp_path / "usage.jsonl")
    assert summary.unknown_calls == 1 and summary.to_dict()["cost_usd"] is None and summary.unknown_estimate_usd > 0


def test_the_key_is_absent_from_repr_logs_and_errors(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    server = Server(httpx.Response(401, text="unauthorized"))
    chat = client(server, tmp_path)
    assert KEY not in repr(chat)
    with pytest.raises(LLMError) as error:
        chat.chat("s", "u")
    assert KEY not in str(error.value)
    assert KEY not in caplog.text
    assert KEY not in (tmp_path / "usage.jsonl").read_text()


def test_a_missing_key_is_refused():
    with pytest.raises(LLMError, match="OPENROUTER_API_KEY"):
        ChatClient("", "m")


def test_parse_json_reply_is_tolerant():
    assert parse_json_reply('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json_reply('Sure: {"a": 1} done') == {"a": 1}
    for bad in ["", "[1, 2]", "no json"]:
        with pytest.raises(ValueError):
            parse_json_reply(bad)


def test_fake_client_records_requests_and_writes_the_ledger(tmp_path):
    fake = FakeChatClient([{"action": "done"}, lambda req: f'{{"saw_image": {str(req.has_image).lower()}}}'],
                          ledger_path=tmp_path / "usage.jsonl", cost_per_call=0.001)
    assert fake.chat_json("s", "first")[0] == {"action": "done"}
    assert fake.chat_json("s", "second", b"img")[0] == {"saw_image": True}
    assert [r.user_text for r in fake.requests] == ["first", "second"]
    assert summarise_ledger(tmp_path / "usage.jsonl").known_cost_usd == pytest.approx(0.002)
    with pytest.raises(LLMError, match="no more scripted replies"):
        fake.chat("s", "third")


# ---- provider errors that arrive with HTTP 200 -------------------------------------------------


def test_a_provider_error_inside_http_200_is_retried_like_a_server_error(tmp_path):
    waits = []
    upstream = httpx.Response(200, json={"error": {"code": 502, "message": "upstream overloaded"}})
    server = Server(upstream, upstream, ok('{"action": "back"}'))
    chat = ChatClient(KEY, "m", ledger_path=tmp_path / "usage.jsonl", transport=httpx.MockTransport(server), sleep=waits.append)
    answer, _ = chat.chat_json("s", "u")
    assert answer == {"action": "back"}
    assert waits == [1.0, 2.0] and chat.counters.to_dict() == {"model_calls": 3, "transport_retries": 2, "json_reasks": 0}
    assert bodies(server)[2]["messages"][1]["content"] == "u"  # the same question, not a re-ask
    assert summarise_ledger(tmp_path / "usage.jsonl").unknown_calls == 2  # counted with their estimates


@pytest.mark.parametrize("broken", [httpx.Response(200, text="<html>bad gateway</html>"), httpx.Response(200, json={"choices": []}),
                                    httpx.Response(200, json={"choices": [{"error": {"code": 429, "message": "busy"}}]})])
def test_an_unusable_http_200_body_is_retried(tmp_path, broken):
    server = Server(broken, ok('{"action": "back"}'))
    chat = ChatClient(KEY, "m", transport=httpx.MockTransport(server), sleep=lambda s: None)
    assert chat.chat_json("s", "u")[0] == {"action": "back"} and chat.counters.transport_retries == 1


def test_a_provider_refusal_inside_http_200_is_not_retried(tmp_path):
    server = Server(httpx.Response(200, json={"error": {"code": 402, "message": "insufficient credits"}}))
    with pytest.raises(LLMError, match="provider error 402: insufficient credits"):
        client(server, tmp_path).chat("s", "u")
    assert len(server.requests) == 1
