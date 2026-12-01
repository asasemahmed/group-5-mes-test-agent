"""LLM planner: decides the agent's next single action (design section 6.4)."""

from dataclasses import dataclass

from src.agent.prompts import SYSTEM_PROMPT, build_message
from src.claims import ClaimError, validate_claim

ACTIONS = ("click", "type", "select", "press", "scroll", "back", "done")
NEEDS_ELEMENT = ("click", "type", "select")
NEEDS_VALUE = ("type", "select", "press", "scroll")


class PlanError(ValueError):
    """The model's answer is not a valid action. Counts as a failed attempt."""


@dataclass
class Step:
    action: str                    # click, type, select, press, scroll, back or done
    element: int | None = None     # element number from the observer
    value: str | None = None       # text to type, option label, key or scroll direction
    thought: str = ""
    verdict: str | None = None     # done only: PASS or FAIL
    claim: dict | None = None      # done with FAIL: one claim from src/claims.py
    summary: str = ""

    def describe(self) -> str:
        if self.action == "done":
            return f"done: {self.verdict}"
        text = self.action
        if self.element is not None:
            text += f" [{self.element}]"
        if self.value not in (None, ""):
            text += f' "{self.value}"'
        return text


def parse_step(answer: dict) -> Step:
    action = str(answer.get("action", "")).strip().lower()
    if action not in ACTIONS:
        raise PlanError(f"unknown action {answer.get('action')!r}")
    step = Step(action=action, thought=str(answer.get("thought", "")).strip()[:300])

    if action in NEEDS_ELEMENT:
        element = answer.get("element")
        if isinstance(element, str) and element.strip().isdigit():
            element = int(element)
        if isinstance(element, bool) or not isinstance(element, int):
            raise PlanError(f"{action} needs an element number")
        step.element = element
    if action in NEEDS_VALUE:
        value = answer.get("value")
        if value is None or str(value).strip() == "":
            raise PlanError(f"{action} needs a value")
        step.value = str(value)
    if action == "done":
        verdict = str(answer.get("verdict", "")).strip().upper()
        if verdict not in ("PASS", "FAIL"):
            raise PlanError("done needs a verdict, PASS or FAIL")
        step.verdict = verdict
        step.summary = str(answer.get("summary", "")).strip()[:300]
        if verdict == "FAIL":
            raw = answer.get("claim")
            claim = dict(raw) if isinstance(raw, dict) else {"claim": raw}
            for key in ("observed_stock", "text"):
                if key in answer and key not in claim:
                    claim[key] = answer[key]
            if isinstance(claim.get("observed_stock"), str) and claim["observed_stock"].strip().lstrip("-").isdigit():
                claim["observed_stock"] = int(claim["observed_stock"])
            try:
                step.claim = validate_claim(claim)
            except ClaimError as error:
                raise PlanError(str(error)) from None
    return step


class Planner:
    def __init__(self, client):
        self.client = client
        self.last_request_text = ""

    def next_step(self, test_case: str, observation, history: list[str], error: str | None = None) -> Step:
        """Ask the model for one action. Raises PlanError for an invalid answer, LLMError if no answer came."""
        self.last_request_text = build_message(test_case, observation, history, error)
        answer, _ = self.client.chat_json(SYSTEM_PROMPT, self.last_request_text, observation.image_jpeg)
        return parse_step(answer)
