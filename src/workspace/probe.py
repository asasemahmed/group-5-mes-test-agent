"""Checks what the live session assumes about the provider (design 9.2), before it is relied on.

    python -m src.workspace.probe --info-only   prices and parameters from the public model list (free, no key)
    python -m src.workspace.probe --ceiling     can a request cost more than it may? (paid, below $0.001)
    python -m src.workspace.probe               streaming, reported cost and lowered reasoning (paid, about $0.003)

It looks at the provider that the workspace would use (src/workspace/provider.py). The paid checks
ask before they spend anything. Results are saved in reports/probe/.

--ceiling with OpenRouter sends two requests. The first allows less than the model's price: the
provider must refuse it. The second allows the prices of the settings: its cost must stay within
the amount that a live session reserves for such a request. Only if both hold may LIVE_ENABLED be
set. With an OpenCode Go plan it sends one request: the plan must cover it, so nothing is charged,
and what it counts must stay within the reservation. Then it shows how much of the plan is used.
"""

import argparse
import json
import sys
import time
from datetime import datetime
from types import SimpleNamespace

import httpx

from src.config import ROOT, ConfigError, load_settings
from src.llm.client import parse_json_reply
from src.llm.smoke import MODELS_URL
from src.workspace import limits
from src.workspace.agent import CHAT_PROMPT, build_chat_message
from src.workspace.model import ask_once, micro, request_body, reserve
from src.workspace.provider import GO_MODELS_URL, GO_USAGE_URL, OPENCODE, Provider, choose
from src.workspace.setup import merged, public, validate

PICTURE = ROOT / "tests" / "fixtures" / "reports" / "adhoc" / "SP-03-agent_with_verification-defect-sample" / "screenshots" / "s07_a1.jpg"
FOLDER = ROOT / "reports" / "probe"
MESSAGE = "Which parts are low on stock?"
LOW_REASONING = {"effort": "low"}


def stored_request() -> tuple[str, bytes]:
    """The text and the picture of one step on a stored inventory page."""
    page = "Inventory\nBELT-010 Conveyor Timing Belt Neoprene 6 3 OK\nBRG-6205 Deep Groove Ball Bearing 2 5 Low stock\nSEN-015 PT100 Temperature Sensor 3 4 Low stock"
    setup = public(merged(validate({"test": {"type": "inspect", "part_id": "SEN-015"}})))
    links = '[1] link "Inventory"\n[2] link "Work orders"\n[3] link "Issue spare part"'
    seen = SimpleNamespace(title="Inventory · Mini MES", page_text=page, text_truncated=False, elements_text=lambda: links)
    return build_chat_message([], setup, MESSAGE, seen, []), PICTURE.read_bytes()


def listed(client: httpx.Client, provider: Provider) -> dict | None:
    """The model's entry in the public list, or None. Prices in dollars per million tokens."""
    go = provider.name == OPENCODE
    for entry in client.get(GO_MODELS_URL if go else MODELS_URL).raise_for_status().json().get("data", []):
        if entry.get("id") != provider.model:
            continue
        if go:
            price, can = (entry.get("cost") or {}).get("text") or {}, entry.get("capabilities") or {}
            sees = any(kind.startswith("image") for kind in (entry.get("modalities") or {}).get("input", []))
            return {"id": provider.model, "price_in": float((price.get("input") or {}).get("price", 0)),
                    "price_out": float((price.get("output") or {}).get("price", 0)),
                    "parameters": sorted(name for name, value in can.items() if value) + (["images"] if sees else [])}
        price = entry.get("pricing") or {}
        return {"id": provider.model, "price_in": float(price.get("prompt", 0)) * 1e6, "price_out": float(price.get("completion", 0)) * 1e6,
                "parameters": sorted(entry.get("supported_parameters") or [])}
    return None


def plan_used(client: httpx.Client, provider: Provider) -> dict:
    """How much of the plan's limits is used, in percent, or why that is not known. Free."""
    try:
        answer = client.get(GO_USAGE_URL, headers=provider.headers())
        if answer.status_code != 200:
            return {"unknown": f"HTTP {answer.status_code}"}
        return {name: meter.get("percent") for name, meter in answer.json()["usage"].items()}
    except (httpx.HTTPError, ValueError, KeyError, AttributeError) as error:
        return {"unknown": type(error).__name__}


# ---- paid checks ------------------------------------------------------------------------------------


def check_ceiling(client: httpx.Client, provider: Provider, list_prices: tuple[float, float]) -> dict:
    text, picture = stored_request()
    amount = reserve(CHAT_PROMPT + text, True, provider.prices, limits.MAX_OUTPUT_TOKENS)
    low = tuple(price / 10 for price in list_prices)
    refused = ask_once(client, request_body(provider, CHAT_PROMPT, text, picture, 0.0, low), provider)
    result = {"check": "ceiling", "reserved_usd": amount / 1e6, "low_price": {"max_price": low, "refused": refused.get("error") == "provider",
              "reason": refused.get("reason", ""), "cost_usd": refused.get("cost_usd")}}
    if refused.get("error") != "provider":
        return result | {"passed": False, "why": "a request below the model's price was not refused"}
    answer = ask_once(client, request_body(provider, CHAT_PROMPT, text, picture, 0.0), provider)
    result["own_price"] = {"max_price": provider.prices} | _summary(answer)
    why = _too_dear(answer, amount)
    return result | {"passed": not why, "why": why}


def check_plan(client: httpx.Client, provider: Provider) -> dict:
    """One request: does the plan pay for it, and does it count no more than was reserved?"""
    text, picture = stored_request()
    amount = reserve(CHAT_PROMPT + text, True, provider.prices, limits.MAX_OUTPUT_TOKENS)
    answer = ask_once(client, request_body(provider, CHAT_PROMPT, text, picture, 0.0), provider)
    why = "the balance was charged, not the plan" if answer.get("off_plan") else _too_dear(answer, amount)
    if not why:
        try:
            parse_json_reply(answer["text"])
        except ValueError:
            why = "the answer was not a JSON object"
    return {"check": "plan", "reserved_usd": amount / 1e6, "request": _summary(answer) | {"charged": bool(answer.get("off_plan"))},
            "plan_used_percent": plan_used(client, provider), "passed": not why, "why": why}


def _summary(answer: dict) -> dict:
    return {"answered": "error" not in answer, "reason": answer.get("reason", ""), "tokens_in": answer.get("tokens_in"),
            "tokens_out": answer.get("tokens_out"), "cost_usd": answer.get("cost_usd")}


def _too_dear(answer: dict, amount: int) -> str:
    """What is wrong with the cost of a request that should have been answered, or ""."""
    if "error" in answer:
        return "the request with the prices of the settings was refused as well" if answer["error"] == "provider" else "the provider did not answer"
    if answer["cost_usd"] is None:
        return "the provider reported no cost"
    return "the cost was above the reserved amount" if micro(answer["cost_usd"]) > amount else ""


def ask_streamed(client: httpx.Client, body: dict, provider: Provider, clock=time.monotonic) -> dict:
    """Like ask_once with "stream": true, and when the first piece came."""
    started, first, text, usage = clock(), None, "", {}
    body = body | {"stream": True} | ({"stream_options": {"include_usage": True}} if provider.name == OPENCODE else {})
    try:
        with client.stream("POST", provider.url, json=body, headers=provider.headers()) as response:
            if response.status_code != 200:
                return {"error": "provider", "reason": f"HTTP {response.status_code}: {response.read().decode(errors='replace')[:200]}"}
            for line in response.iter_lines():
                if not line.startswith("data: ") or line == "data: [DONE]":
                    continue
                piece = json.loads(line[6:])
                if piece.get("error"):
                    return {"error": "provider", "reason": str(piece["error"])[:200]}
                usage = piece.get("usage") or usage
                for choice in piece.get("choices") or []:
                    more = (choice.get("delta") or {}).get("content") or ""
                    if more and first is None:
                        first = clock() - started
                    text += more
    except (httpx.HTTPError, ValueError) as error:
        return {"error": "network", "reason": type(error).__name__}
    return {"text": text, "first_s": first, "tokens_in": usage.get("prompt_tokens"), "tokens_out": usage.get("completion_tokens"),
            **provider.money(usage)}


def check_features(client: httpx.Client, provider: Provider, clock=time.monotonic) -> list[dict]:
    text, picture = stored_request()
    amount = reserve(CHAT_PROMPT + text, True, provider.prices, limits.MAX_OUTPUT_TOKENS)
    body = request_body(provider, CHAT_PROMPT, text, picture, 0.0)
    rows = []
    for name, ask in (("plain", lambda: ask_once(client, body, provider)), ("streamed", lambda: ask_streamed(client, body, provider, clock)),
                      ("low reasoning", lambda: ask_once(client, body | provider.fields(reasoning=LOW_REASONING), provider))):
        started = clock()
        answer = ask()
        row = {"request": name, "accepted": "error" not in answer, "reason": answer.get("reason", ""), "first_s": answer.get("first_s"),
               "total_s": round(clock() - started, 2), "tokens_out": answer.get("tokens_out"), "cost_usd": answer.get("cost_usd"), "json": None,
               "within_reservation": None}
        if row["accepted"]:
            try:
                row["json"] = bool(parse_json_reply(answer["text"]))
            except ValueError:
                row["json"] = False
            if row["cost_usd"] is not None:
                row["within_reservation"] = micro(row["cost_usd"]) <= amount
        rows.append(row)
    return rows


# ---- the command ---------------------------------------------------------------------------------------


def _save(name: str, data) -> None:
    FOLDER.mkdir(parents=True, exist_ok=True)
    path = FOLDER / f"{name}-{datetime.now():%Y%m%d-%H%M%S}.json"
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    print(f"saved: {path.relative_to(ROOT) if path.is_relative_to(ROOT) else path}")


def _agreed(what: str) -> bool:
    try:
        return input(f"{what} Go on? [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def main(argv: list[str] | None = None, transport: httpx.BaseTransport | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.workspace.probe", description="Check what a live session assumes about the provider.")
    which = parser.add_mutually_exclusive_group()
    which.add_argument("--info-only", action="store_true", help="only the public model list (free)")
    which.add_argument("--ceiling", action="store_true", help="is the highest price of a request honoured? (paid)")
    args = parser.parse_args(argv)
    try:
        provider = choose(load_settings())
    except ConfigError as error:
        print(f"the settings in .env are not valid: {error}", file=sys.stderr)
        return 2
    prices = provider.prices
    with httpx.Client(transport=transport, timeout=limits.REQUEST_TIMEOUT_S) as client:
        try:
            info = listed(client, provider)
        except (httpx.HTTPError, ValueError) as error:
            print(f"the public model list could not be read: {type(error).__name__}", file=sys.stderr)
            return 1
        if info is None:
            print(f"{provider.model} is not in the public model list", file=sys.stderr)
            return 1
        print(f"provider: {provider.name}")
        print(f"{info['id']}: ${info['price_in']:.3f} in, ${info['price_out']:.3f} out per million tokens; settings: ${prices[0]:.3f}, ${prices[1]:.3f}")
        print("parameters: " + ", ".join(info["parameters"]))
        if prices[0] < info["price_in"] or prices[1] < info["price_out"]:
            print("the settings allow less than the listed price: the provider may refuse every request of a live session")
        if args.info_only:
            return 0
        if not provider.key or min(prices) <= 0:
            name = "OPENCODE_API_KEY" if provider.name == OPENCODE else "OPENROUTER_API_KEY"
            print(f"this check needs {name} and both prices in .env", file=sys.stderr)
            return 2
        if args.ceiling:
            if not _agreed("This sends one request to the real model; your OpenCode Go plan should cover it." if provider.plan
                           else "This sends two requests to the real model (together below $0.001)."):
                return 1
            result = check_plan(client, provider) if provider.plan else check_ceiling(client, provider, (info["price_in"], info["price_out"]))
            print(json.dumps(result, indent=2))
            _save(result["check"], result)
            good = "the plan covers the request" if provider.plan else "the highest price is honoured"
            bad = "Set WORKSPACE_PROVIDER=openrouter in .env until this is solved." if provider.plan else "LIVE_ENABLED must be False."
            print(f"PASSED: {good}" if result["passed"] else f"FAILED: {result['why']}. {bad}")
            return 0 if result["passed"] else 1
        if not _agreed("This sends three requests to the real model (together about $0.003)."):
            return 1
        rows = check_features(client, provider)
        for row in rows:
            print("  ".join(f"{name}={value}" for name, value in row.items()))
        _save("features", rows)
        return 0


if __name__ == "__main__":
    sys.exit(main())
