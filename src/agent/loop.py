"""The agent loop: observe, think, act, check (design section 6.4).

One action per model decision. A step whose attempt fails (invalid answer, missing
element, browser error) is retried with a fresh observation and the error shown to the
model, within the self-correction limit. A form that already left the browser is never
retried (submission guard). Every request that was sent while the scenario's part was
in view counts as the agent having seen it (evidence, design section 6.2).

A presenter (demo mode only) draws on the page between observations; it clears its drawing
before every observation and before every action, so the agent's view is unchanged.
"""

import time
from dataclasses import dataclass, field

from src.agent.actuator import ActionError
from src.agent.planner import PlanError, Step
from src.agent.self_correction import may_retry
from src.harness.evidence import image_mode_saw, part_view, text_mode_saw
from src.llm.client import LLMError


@dataclass
class AgentResult:
    status: str                      # "done" or "error"
    verdict: str | None = None       # the model's verdict, when done
    claim: dict | None = None
    summary: str = ""
    error_kind: str | None = None    # step_retries_exhausted, step_limit, timeout, model_unreachable
    error: str = ""
    steps: int = 0
    counters: dict = field(default_factory=dict)


def _element_name(observation, number) -> str:
    element = next((e for e in observation.elements if e["ref"] == number), None)
    return f' "{element["name"]}"' if element else ""


def run_agent(test_case: str, part_id: str, page, planner, observer, actuator, recorder, *,
              mode: str = "image", max_retries: int = 3, max_steps: int = 20, deadline: float | None = None,
              on_attempt=None, clock=time.monotonic, presenter=None) -> AgentResult:
    history: list[str] = []
    counters = {"attempts": 0, "step_retries": 0, "submission_guard": 0}
    step_number = 0

    def finish(status, **kwargs) -> AgentResult:
        return AgentResult(status=status, steps=step_number, counters=dict(counters), **kwargs)

    while True:
        if step_number >= max_steps:
            return finish("error", error_kind="step_limit", error=f"no result after {max_steps} steps")
        step_number += 1
        attempt, error = 0, None
        while True:
            if deadline is not None and clock() > deadline:
                return finish("error", error_kind="timeout", error="the tester's time ran out")
            attempt += 1
            counters["attempts"] += 1
            if presenter:
                presenter.clear()
            observation = observer.observe(page, step_number, attempt)
            view = part_view(page, part_id)
            if presenter:
                presenter.thinking(step_number, attempt)
            entry = {"step": step_number, "attempt": attempt, "screenshot": observation.screenshot_path, "title": observation.title}

            try:
                step: Step | None = planner.next_step(test_case, observation, history, error)
                plan_error = None
            except PlanError as problem:
                step, plan_error = None, str(problem)
            except LLMError as problem:
                entry.update(outcome="error", error=str(problem))
                if on_attempt:
                    on_attempt(entry)
                return finish("error", error_kind="model_unreachable", error=str(problem))

            # The request was sent: if the part was in view, the agent has seen it.
            saw = image_mode_saw(view) if mode == "image" else text_mode_saw(view, planner.last_request_text)
            if saw:
                recorder.mark_seen(view, f"agent-{mode}")
            entry["saw_part"] = saw

            if step is not None:
                entry.update(thought=step.thought, action=step.describe())
            if step is not None and step.action == "done":
                entry.update(outcome="done", verdict=step.verdict, claim=step.claim, summary=step.summary)
                if on_attempt:
                    on_attempt(entry)
                if presenter:
                    presenter.done(step_number, step)
                return finish("done", verdict=step.verdict, claim=step.claim, summary=step.summary)

            raw = ""
            if step is not None:
                submissions_before = len(recorder.submissions)
                if presenter:
                    presenter.action(step_number, step, _element_name(observation, step.element).strip().strip('"'),
                                     attempt=attempt)
                try:
                    result = actuator.execute(step)
                    history.append(f"{step.describe()}{_element_name(observation, step.element)} -> {result.description}")
                    entry.update(outcome="ok", result=result.description)
                    if on_attempt:
                        on_attempt(entry)
                    break
                except ActionError as problem:
                    if len(recorder.submissions) > submissions_before:
                        counters["submission_guard"] += 1
                        history.append(f"{step.describe()}{_element_name(observation, step.element)} -> the form was "
                                       f"already submitted, but the page did not respond afterwards")
                        entry.update(outcome="ok", result="form submitted; the page did not respond", raw=problem.raw)
                        if on_attempt:
                            on_attempt(entry)
                        break
                    error, raw = problem.message, problem.raw
            else:
                error = plan_error

            entry.update(outcome="error", error=error, raw=raw)
            if on_attempt:
                on_attempt(entry)
            if not may_retry(attempt, max_retries):
                return finish("error", error_kind="step_retries_exhausted", error=error)
            counters["step_retries"] += 1
