"""Actuator: carries out one agent action in the browser with Playwright (design section 6.4).

Actions address elements by the number the observer gave them. Errors shown to the
model come from a short fixed list; Playwright's own message, which can contain
selectors, is kept in `raw` for the trace only.
"""

import hashlib
from dataclasses import dataclass

from playwright.sync_api import Error as PlaywrightError

from src.agent.planner import Step

ACTIONS = ("click", "type", "select", "press", "scroll", "back")
NAVIGATING_ACTIONS = ("click", "press", "back", "scroll")   # the page may change a moment after these
SETTLE_PAUSE_MS = 150
SETTLE_TIMEOUT_MS = 5000


class ActionError(Exception):
    def __init__(self, message: str, raw: str = ""):
        super().__init__(message)
        self.message = message
        self.raw = raw


@dataclass
class ActionResult:
    changed: bool
    description: str


def _fingerprint(page) -> str:
    try:
        text = page.inner_text("body", timeout=2000)
    except PlaywrightError:
        text = ""
    return hashlib.sha1(f"{page.url}\n{page.title()}\n{text}".encode()).hexdigest()


class Actuator:
    def __init__(self, page):
        self.page = page

    def _element(self, number):
        if not isinstance(number, int):
            raise ActionError("an element number is needed for this action")
        locator = self.page.locator(f'[data-agent-ref="{number}"]')
        if locator.count() != 1:
            raise ActionError(f"element {number} does not exist")
        return locator

    def execute(self, step: Step) -> ActionResult:
        if step.action not in ACTIONS:
            raise ActionError(f"unknown action {step.action!r}")
        before = _fingerprint(self.page)
        try:
            self._do(step)
            if step.action in NAVIGATING_ACTIONS:
                # A click or key press may start a page load a moment later: give it the chance.
                self.page.wait_for_timeout(SETTLE_PAUSE_MS)
            try:
                self.page.wait_for_load_state("load", timeout=SETTLE_TIMEOUT_MS)
            except PlaywrightError:
                pass
        except ActionError:
            raise
        except PlaywrightError as error:
            raise ActionError("the page did not respond", raw=str(error)[:500]) from None
        changed = _fingerprint(self.page) != before
        title = self.page.title()
        return ActionResult(changed, f"the page changed; it is now \"{title}\"" if changed else "no visible change")

    def _do(self, step: Step) -> None:
        page = self.page
        if step.action == "click":
            self._element(step.element).click()
        elif step.action == "type":
            locator = self._element(step.element)
            if locator.evaluate("el => !(el.tagName === 'TEXTAREA' || (el.tagName === 'INPUT' && !['submit','button','reset','checkbox','radio'].includes(el.type)))"):
                raise ActionError(f"element {step.element} cannot be typed into")
            locator.fill(str(step.value or ""))
        elif step.action == "select":
            locator = self._element(step.element)
            if locator.evaluate("el => el.tagName !== 'SELECT'"):
                raise ActionError(f"element {step.element} is not a select")
            labels = [o.strip() for o in locator.evaluate("el => Array.from(el.options).map(o => o.text)")]
            wanted = str(step.value or "").strip()
            matches = [label for label in labels if label == wanted] or \
                      [label for label in labels if wanted and wanted.lower() in label.lower()]
            if len(matches) != 1:
                raise ActionError("option not found")
            locator.select_option(label=matches[0])
        elif step.action == "press":
            page.keyboard.press(str(step.value or "Enter"))
        elif step.action == "scroll":
            page.mouse.wheel(0, -600 if str(step.value).lower() == "up" else 600)
        elif step.action == "back":
            page.go_back()
