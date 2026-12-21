"""The provider checks, with a provider made up for the test. Nothing is sent."""

import json

import httpx
import pytest

from src.config import Settings
from src.workspace import probe

MODEL, KEY, GO_KEY = "z-ai/glm-5.3-flash", "sk-or-test-marker", "oc_sk_test_marker"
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


class Plan(httpx.MockTransport):
    """OpenCode Go: nothing is charged as long as the plan covers a request."""

    def __init__(self, charged=0, worth=0.0005, text=ANSWER, status=200):
        self.requests, self.charged, self.worth, self.text, self.status = [], charged, worth, text, status
        super().__init__(self.handle)

    def handle(self, request):
        assert request.url.host == "opencode.ai"
        if request.url.path.endswith("/models"):
            assert "Authorization" not in request.headers                       # the public list needs no key
            return httpx.Response(200, json={"data": [{"id": "glm-5.3-flash", "cost": {"text": {"input": {"price": 0.15}, "output": {"price": 0.5}}},
                                                       "modalities": {"input": ["text", "image/jpeg"]}, "capabilities": {"temperature": True}}]})
        assert request.headers["Authorization"] == f"Bearer {GO_KEY}"
        if request.url.path.endswith("/usage"):
            return httpx.Response(200, json={"usage": {"rolling": {"percent": 1}, "weekly": {"percent": 2}, "monthly": {"percent": 3}}})
        self.requests.append(json.loads(request.content))
        if self.status != 200:
            return httpx.Response(self.status, json={"error": {"message": "OpenCode Go subscription required."}})
        usage = {"prompt_tokens": 900, "completion_tokens": 40, "cost": self.charged, "opencode": {"list_cost": self.worth}}
        if not self.requests[-1].get("stream"):
            return httpx.Response(200, json={"choices": [{"message": {"content": self.text}}], "usage": usage})
        assert self.requests[-1]["stream_options"] == {"include_usage": True}
        pieces = [{"choices": [{"delta": {"content": self.text}}]}, {"choices": [], "usage": usage}]
        return httpx.Response(200, text="".join(f"data: {json.dumps(p)}\n\n" for p in pieces) + "data: [DONE]\n\n")


@pytest.fixture
def run_plan(run, monkeypatch, tmp_path):
    monkeypatch.setenv("OPENCODE_API_KEY", GO_KEY)

    def go(provider, *args, **options):
        code, saved = run(provider, *args, **options)
        assert GO_KEY not in json.dumps(saved)
        return code, saved

    return go


def test_a_plan_that_covers_the_request(run_plan, capsys):
    provider = Plan()
    assert run_plan(provider, "--info-only") == (0, None) and provider.requests == []
    assert "provider: opencode" in capsys.readouterr().out
    assert run_plan(provider, "--ceiling", answer="n") == (1, None) and provider.requests == []
    code, result = run_plan(provider, "--ceiling")
    assert code == 0 and result["passed"] and result["request"]["charged"] is False and result["request"]["cost_usd"] == 0.0005
    assert result["plan_used_percent"] == {"rolling": 1, "weekly": 2, "monthly": 3} and len(provider.requests) == 1


@pytest.mark.parametrize("provider, why", [
    (Plan(charged=0.0005), "balance was charged"), (Plan(worth=0.5), "above the reserved amount"), (Plan(worth=None), "reported no cost"),
    (Plan(text="hello"), "not a JSON object"), (Plan(status=403), "refused")])
def test_a_plan_that_does_not_fit(run_plan, provider, why, capsys):
    code, result = run_plan(provider, "--ceiling")
    assert code == 1 and not result["passed"] and why in result["why"] and len(provider.requests) == 1
    assert "WORKSPACE_PROVIDER=openrouter" in capsys.readouterr().out


def test_the_features_of_the_plan(run_plan):
    provider = Plan()
    code, rows = run_plan(provider)
    assert code == 0 and all(r["accepted"] and r["json"] and r["within_reservation"] for r in rows) and rows[1]["first_s"] is not None
    assert provider.requests[2]["reasoning_effort"] == "low"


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
