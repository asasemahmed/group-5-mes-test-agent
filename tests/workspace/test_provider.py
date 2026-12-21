"""Who runs the model of a live session, and what is known about the money. Nothing is sent."""

import json

import httpx
import pytest

from src.config import ConfigError, Settings
from src.llm.client import CHAT_URL
from src.workspace import key_scan
from src.workspace.events import scrub
from src.workspace.model import ask_once, request_body
from src.workspace.provider import GO_CHAT_URL, OPENCODE, OPENROUTER, all_keys, choose

GO_KEY, OR_KEY = "oc_sk_marker_0123456789", "sk-or-marker-0123456789"
SETTINGS = Settings(openrouter_api_key=OR_KEY)


def chosen(settings=SETTINGS, **environ):
    return choose(settings, env_file=None, environ=environ)


def test_without_an_opencode_key_nothing_changes():
    provider = chosen()
    assert (provider.name, provider.url, provider.key, provider.plan) == (OPENROUTER, CHAT_URL, OR_KEY, False)
    assert provider.model == provider.shown == SETTINGS.llm_model and provider.prices == (0.15, 0.50)


def test_an_opencode_key_chooses_the_plan_and_one_line_goes_back():
    provider = chosen(OPENCODE_API_KEY=GO_KEY)
    assert (provider.name, provider.url, provider.key, provider.plan) == (OPENCODE, GO_CHAT_URL, GO_KEY, True)
    assert provider.model == "glm-5.3-flash" and provider.prices == (0.15, 0.50) and "OpenCode Go" in provider.shown
    assert chosen(OPENCODE_API_KEY=GO_KEY, WORKSPACE_PROVIDER="OpenRouter").key == OR_KEY
    assert chosen(OPENCODE_API_KEY="", WORKSPACE_PROVIDER=" ").name == OPENROUTER             # empty means not set
    assert chosen(WORKSPACE_PROVIDER="opencode").key is None                                  # asked for, but no key


def test_the_env_file_is_read_and_the_environment_wins(tmp_path):
    env = tmp_path / ".env"
    env.write_text(f"OPENCODE_API_KEY={GO_KEY}\n", encoding="utf-8")
    assert choose(SETTINGS, env, {}).name == OPENCODE and choose(SETTINGS, env, {"OPENCODE_API_KEY": ""}).name == OPENROUTER
    assert all_keys(SETTINGS, env, {}) == (OR_KEY, GO_KEY)
    assert all_keys(None, env, {"OPENROUTER_API_KEY": "other"}) == ("other", GO_KEY)          # also if the settings are not valid


def test_a_known_model_needs_its_name_only():
    provider = chosen(OPENCODE_API_KEY=GO_KEY, OPENCODE_MODEL="deepseek-v4.1-flash")
    assert (provider.model, provider.prices, provider.plan) == ("deepseek-v4.1-flash", (0.30, 1.20), True)
    assert json.loads(sent(provider)[0].content)["model"] == "deepseek-v4.1-flash"


def test_another_model_needs_its_price():
    assert chosen(OPENCODE_API_KEY=GO_KEY, OPENCODE_MODEL="other").prices == (0, 0)           # no session starts with that
    priced = chosen(OPENCODE_API_KEY=GO_KEY, OPENCODE_MODEL="other", OPENCODE_PRICE_INPUT_PER_MTOK="0.2", OPENCODE_PRICE_OUTPUT_PER_MTOK="1")
    assert priced.prices == (0.2, 1.0)


@pytest.mark.parametrize("environ", [{"WORKSPACE_PROVIDER": "somebody"}, {"OPENCODE_API_KEY": GO_KEY, "OPENCODE_PRICE_INPUT_PER_MTOK": "cheap"},
                                     {"OPENCODE_API_KEY": GO_KEY, "OPENCODE_PRICE_INPUT_PER_MTOK": "-1"}])
def test_settings_that_are_not_valid(environ):
    with pytest.raises(ConfigError) as error:
        chosen(**environ)
    assert GO_KEY not in str(error.value)


def test_no_key_is_shown_or_stored():
    provider = chosen(OPENCODE_API_KEY=GO_KEY)
    assert GO_KEY not in repr(provider) and OR_KEY not in repr(chosen())
    assert scrub({GO_KEY: [f"a {OR_KEY} b {GO_KEY}"]}, (OR_KEY, GO_KEY)) == {"[key removed]": ["a [key removed] b [key removed]"]}
    assert scrub("text", ()) == scrub("text", None) == "text"


# ---- what is sent, and to whom --------------------------------------------------------------------------


def sent(provider, usage=None):
    """(the request, the answer) of one step."""
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}], "usage": usage or {}})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        answer = ask_once(client, request_body(provider, "system", "text", b"jpeg", 0.0), provider)
    return requests[0], answer


def test_each_key_goes_to_its_own_provider_only():
    go, _ = sent(chosen(OPENCODE_API_KEY=GO_KEY))
    router, _ = sent(chosen(OPENCODE_API_KEY=GO_KEY, WORKSPACE_PROVIDER="openrouter"))
    assert str(go.url) == "https://opencode.ai/inference/go/openai/v1/chat/completions" and go.headers["Authorization"] == f"Bearer {GO_KEY}"
    assert str(router.url) == CHAT_URL and router.headers["Authorization"] == f"Bearer {OR_KEY}"
    assert OR_KEY not in str(go.headers) + go.content.decode() and GO_KEY not in str(router.headers) + router.content.decode()


def test_the_request_to_the_plan():
    provider = chosen(OPENCODE_API_KEY=GO_KEY)
    first, _ = sent(provider)
    second, _ = sent(provider)
    body = json.loads(first.content)
    assert first.headers["User-Agent"] == "mes-test-agent/1.0"
    assert first.headers["x-opencode-session"] == second.headers["x-opencode-session"] != chosen(OPENCODE_API_KEY=GO_KEY).session
    assert body["model"] == "glm-5.3-flash" and body["response_format"] == {"type": "json_object"} and body["max_tokens"] == 1500
    assert "provider" not in body and "usage" not in body                                      # OpenRouter's own fields
    assert body["messages"][1]["content"][1]["type"] == "image_url"
    assert provider.fields(reasoning={"effort": "low"}) == {"reasoning_effort": "low"}
    router = json.loads(sent(chosen())[0].content)
    assert router["provider"] == {"max_price": {"prompt": 0.15, "completion": 0.5}} and router["usage"] == {"include": True}


# ---- money -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("usage, cost, off_plan", [
    ({"cost": 0, "opencode": {"billing_source": "go", "list_cost": 0.0005}}, 0.0005, False),
    ({"cost": 0.0005, "opencode": {"billing_source": "balance", "list_cost": 0.0005}}, 0.0005, True),
    ({"cost": 0.0005}, 0.0005, True),
    ({"cost": 0}, None, False),                       # what it counted is not known: the reservation stays
    ({"cost": 0, "opencode": "?"}, None, False), ({}, None, False)])
def test_what_a_request_on_the_plan_counts(usage, cost, off_plan):
    _, answer = sent(chosen(OPENCODE_API_KEY=GO_KEY), usage)
    assert (answer["cost_usd"], answer["off_plan"]) == (cost, off_plan)


def test_openrouter_costs_are_read_as_before():
    assert sent(chosen(), {"cost": 0.0006})[1]["cost_usd"] == 0.0006 and sent(chosen(), {"cost": 0})[1]["cost_usd"] == 0
    assert sent(chosen(), {})[1]["cost_usd"] is None and sent(chosen(), {"cost": True})[1]["cost_usd"] is None


def test_the_search_for_both_keys(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("OPENROUTER_API_KEY", OR_KEY)
    monkeypatch.setenv("OPENCODE_API_KEY", GO_KEY)
    (tmp_path / "clean.txt").write_text("nothing")
    assert key_scan.main([str(tmp_path)]) == 0 and "2 key(s)" in capsys.readouterr().out
    (tmp_path / "leak.json").write_text(f'{{"text": "{GO_KEY}"}}')
    assert key_scan.main([str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert "leak.json" in out and "clean.txt" not in out and GO_KEY not in out
