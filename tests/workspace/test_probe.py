"""The provider checks, with a provider made up for the test. Nothing is sent."""

import json

import httpx
import pytest

from src.config import Settings
from src.workspace import probe

MODEL, KEY = "z-ai/glm-5.3-flash", "sk-or-test-marker"
ENTRY = {"id": MODEL, "pricing": {"prompt": "0.00000015", "completion": "0.0000005"}, "supported_parameters": ["max_tokens", "reasoning"]}
ANSWER = '{"thought": "t", "action": "reply", "text": "two parts"}'


class Provider(httpx.MockTransport):
    """Refuses a max_price below its own price, unless told otherwise."""

    def __init__(self, honours=True, cost=0.0007, streams=True, usage=True, down=False):
        self.bodies, self.honours, self.cost, self.streams, self.usage, self.down = [], honours, cost, streams, usage, down
        super().__init__(self.handle)

    def handle(self, request):
        if request.method == "GET":
            assert "Authorization" not in request.headers                       # the public list needs no key
            return httpx.Response(200, json={"data": [ENTRY]})
        body = json.loads(request.content)
        self.bodies.append(body)
        if self.down or (self.honours and body["provider"]["max_price"]["prompt"] < 0.15):
            return httpx.Response(404, json={"error": {"message": "No endpoints found"}})
        usage = {"prompt_tokens": 900, "completion_tokens": 40, "cost": self.cost} if self.usage else {}
        if not body.get("stream"):
            return httpx.Response(200, json={"choices": [{"message": {"content": ANSWER}}], "usage": usage})
        if not self.streams:
            return httpx.Response(400, text="stream is not supported")
        pieces = [{"choices": [{"delta": {"content": part}}]} for part in (ANSWER[:20], ANSWER[20:])] + [{"choices": [], "usage": usage}]
        return httpx.Response(200, text=": waiting\n\n" + "".join(f"data: {json.dumps(p)}\n\n" for p in pieces) + "data: [DONE]\n\n")


@pytest.fixture
def run(monkeypatch, tmp_path):
    monkeypatch.setattr(probe, "FOLDER", tmp_path)
    monkeypatch.setattr(probe, "load_settings", lambda: Settings(openrouter_api_key=KEY, llm_model=MODEL,
                                                                 llm_price_input_per_mtok=0.15, llm_price_output_per_mtok=0.5))

    def go(provider, *args, answer="y"):
        monkeypatch.setattr("builtins.input", lambda text: answer)
        code = probe.main(list(args), transport=provider)
        saved = [p.read_text() for p in tmp_path.glob("*.json")]
        assert KEY not in "".join(saved)
        return code, json.loads(saved[0]) if saved else None

    return go


def test_the_free_part_sends_no_request_to_the_model(run, capsys):
    provider = Provider()
    assert run(provider, "--info-only") == (0, None) and provider.bodies == []
    assert "$0.150 in, $0.500 out" in capsys.readouterr().out


@pytest.mark.parametrize("args", [(), ("--ceiling",)])
def test_nothing_is_spent_without_a_yes(run, args):
    provider = Provider()
    assert run(provider, *args, answer="n") == (1, None) and provider.bodies == []


def test_a_provider_that_honours_the_highest_price(run):
    provider = Provider()
    code, result = run(provider, "--ceiling")
    assert code == 0 and result["passed"] and result["low_price"]["refused"] and result["own_price"]["cost_usd"] == 0.0007
    assert result["own_price"]["cost_usd"] <= result["reserved_usd"]
    assert [b["provider"]["max_price"]["prompt"] for b in provider.bodies] == pytest.approx([0.015, 0.15])


@pytest.mark.parametrize("provider, why, requests", [
    (Provider(honours=False), "was not refused", 1), (Provider(cost=0.5), "above the reserved amount", 2),
    (Provider(usage=False), "reported no cost", 2), (Provider(down=True), "refused as well", 2)])
def test_a_provider_that_must_not_be_trusted(run, provider, why, requests):
    code, result = run(provider, "--ceiling")
    assert code == 1 and not result["passed"] and why in result["why"] and len(provider.bodies) == requests


def test_a_network_error_is_not_a_refusal(run):
    class Dead(Provider):
        def handle(self, request):
            if request.method == "POST":
                raise httpx.ConnectError("no internet")
            return super().handle(request)

    code, result = run(Dead(), "--ceiling")
    assert code == 1 and not result["low_price"]["refused"]


def test_the_table_of_features(run):
    provider = Provider()
    code, rows = run(provider)
    assert code == 0 and [r["request"] for r in rows] == ["plain", "streamed", "low reasoning"]
    assert all(r["accepted"] and r["json"] and r["within_reservation"] for r in rows)
    assert rows[1]["first_s"] is not None and rows[0]["first_s"] is None
    assert provider.bodies[2]["reasoning"] == {"effort": "low"} and "stream" not in provider.bodies[0]


def test_refused_streaming_and_a_stream_without_usage(run, tmp_path):
    _, rows = run(Provider(streams=False))
    assert not rows[1]["accepted"] and "HTTP 400" in rows[1]["reason"] and rows[0]["accepted"]
    for old in tmp_path.glob("*.json"):
        old.unlink()
    _, rows = run(Provider(usage=False))
    assert rows[1]["accepted"] and rows[1]["cost_usd"] is None and rows[1]["within_reservation"] is None
