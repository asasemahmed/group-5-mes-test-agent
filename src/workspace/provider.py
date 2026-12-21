"""Who runs the model of the live workspace: OpenRouter, or an OpenCode Go subscription.

The user chooses in .env:

    OPENCODE_API_KEY=...            set: the workspace uses the OpenCode Go plan
    WORKSPACE_PROVIDER=openrouter   optional: use OpenRouter although that key is set
    OPENCODE_MODEL=...              optional: another model of the plan. One that is not in GO_MODELS
                                    needs OPENCODE_PRICE_INPUT_PER_MTOK and OPENCODE_PRICE_OUTPUT_PER_MTOK

Only the workspace knows OpenCode Go. Single runs and the benchmark stay on OpenRouter, the way
the published results were made (src/llm/client.py).

Money on a plan: a request is not paid one by one, it counts towards the plan's limits. OpenCode
reports `cost` (charged to the balance, 0 within the plan) and `opencode.list_cost` (what the
request is worth at the model's price). The workspace counts the second one, so the stop amount
works as before. If the first one is not 0, the plan did not cover the request: the user's
balance was charged, and the session sends nothing more.
"""

import os
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values

from src.config import ENV_FILE, ConfigError, Settings
from src.llm.client import CHAT_URL

OPENROUTER, OPENCODE, SCRIPTED = "openrouter", "opencode", "scripted"

GO_URL = "https://opencode.ai/inference/go"           # the OpenCode key is only ever sent to this address
GO_CHAT_URL = GO_URL + "/openai/v1/chat/completions"
GO_MODELS_URL = GO_URL + "/v1/models"                 # public
GO_USAGE_URL = GO_URL + "/v1/usage"
GO_MODEL = "glm-5.3-flash"                            # the model of the published results
# The most a model costs, in dollars per million tokens (in, out), as listed on 21.12.2026.
GO_MODELS = {
    GO_MODEL: (0.15, 0.50),
    "deepseek-v4.1-flash": (0.30, 1.20),              # twice its usual price: at peak hours it is doubled
}
USER_AGENT = "mes-test-agent/1.0"                     # OpenCode asks every client to name itself

OFF_PLAN = "OpenCode charged your balance for a request instead of the plan"


def _number(value) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


@dataclass(frozen=True)
class Provider:
    name: str
    model: str
    prices: tuple[float, float]                # dollars per million tokens (in, out)
    key: str | None = field(default=None, repr=False)
    url: str = ""
    plan: bool = False                         # a subscription: requests count towards its limits
    session: str = field(default_factory=lambda: uuid.uuid4().hex)

    @property
    def shown(self) -> str:
        """The model's name for the page and the records."""
        return f"{self.model} (OpenCode Go)" if self.name == OPENCODE else self.model

    def headers(self) -> dict:
        headers = {"Authorization": f"Bearer {self.key}"}
        if self.name == OPENCODE:
            headers |= {"User-Agent": USER_AGENT, "x-opencode-session": self.session}
        return headers

    def fields(self, prices: tuple[float, float] | None = None, reasoning: dict | None = None) -> dict:
        """What a request to this provider holds besides the messages."""
        if self.name == OPENCODE:                       # fixed prices, and the cost is always reported
            return {"reasoning_effort": reasoning["effort"]} if reasoning else {}
        most = prices or self.prices
        extra = {"usage": {"include": True}, "provider": {"max_price": {"prompt": most[0], "completion": most[1]}}}
        return extra | ({"reasoning": dict(reasoning)} if reasoning else {})

    def money(self, usage: dict) -> dict:
        """{"cost_usd"} of an answer, or None in it if the provider reports none; and "off_plan"."""
        cost = _number(usage.get("cost"))
        if not self.plan:
            return {"cost_usd": cost}
        own = usage.get("opencode")
        worth = _number(own.get("list_cost")) if isinstance(own, dict) else None
        return {"cost_usd": worth if worth is not None else cost or None, "off_plan": bool(cost)}


# ---- the user's choice ----------------------------------------------------------------------------


def _values(env_file: Path | None, environ: dict | None) -> dict[str, str]:
    """Like src/config.py: the environment wins over .env."""
    values = {}
    if env_file is not None and Path(env_file).is_file():
        values.update({k: v for k, v in dotenv_values(env_file).items() if v is not None})
    values.update(os.environ if environ is None else environ)
    return {k: v.strip() for k, v in values.items() if v.strip()}


def _price(values: dict, name: str, default: float) -> float:
    try:
        price = float(values.get(name, default))
    except ValueError:
        raise ConfigError(f"{name} must be a number") from None
    if not 0 <= price < float("inf"):
        raise ConfigError(f"{name} must be at least 0")
    return price


def choose(settings: Settings, env_file: Path | None = ENV_FILE, environ: dict | None = None) -> Provider:
    """The provider of the next session. Raises ConfigError if .env asks for something unknown."""
    values = _values(env_file, environ)
    key = values.get("OPENCODE_API_KEY")
    name = values.get("WORKSPACE_PROVIDER", OPENCODE if key else OPENROUTER).lower()
    if name == OPENROUTER:
        prices = (settings.llm_price_input_per_mtok or 0, settings.llm_price_output_per_mtok or 0)
        return Provider(OPENROUTER, settings.llm_model, prices, settings.openrouter_api_key, CHAT_URL)
    if name != OPENCODE:
        raise ConfigError(f"WORKSPACE_PROVIDER must be {OPENROUTER} or {OPENCODE}, got {name!r}")
    model = values.get("OPENCODE_MODEL", GO_MODEL)
    known = GO_MODELS.get(model, (0, 0))                        # 0: no session starts without the price
    prices = (_price(values, "OPENCODE_PRICE_INPUT_PER_MTOK", known[0]), _price(values, "OPENCODE_PRICE_OUTPUT_PER_MTOK", known[1]))
    return Provider(OPENCODE, model, prices, key, GO_CHAT_URL, plan=True)


def all_keys(settings: Settings | None, env_file: Path | None = ENV_FILE, environ: dict | None = None) -> tuple[str, ...]:
    """Every key the user has set, also the one that is not in use: none may be shown or stored."""
    values = _values(env_file, environ)
    found = [settings.openrouter_api_key if settings else None, values.get("OPENROUTER_API_KEY"), values.get("OPENCODE_API_KEY")]
    return tuple(dict.fromkeys(key for key in found if key))
