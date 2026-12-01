"""LLM planner: decides the agent's next single action (design section 6.4).

Filled in by plan step 5.4. The Step type is shared with the actuator and the loop.
"""

from dataclasses import dataclass


@dataclass
class Step:
    action: str                    # click, type, select, press, scroll, back or done
    element: int | None = None     # element number from the observer
    value: str | None = None       # text to type, option label, key or scroll direction
    thought: str = ""
    verdict: str | None = None     # done only: PASS or FAIL
    claim: dict | None = None      # done with FAIL: one claim from src/claims.py
    summary: str = ""
