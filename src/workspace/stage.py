"""What the audience sees of one turn, and what the oracle needs to know about it (design 5.7).

`Stage` takes the place of the demo presenter in the unchanged agent loop: the loop calls
`clear`, `thinking`, `action` and `done`, and reports every attempt to `on_attempt`. Nothing is
drawn into the agent's page: the workspace draws the cursor over the video, from the target's
box in the `action` event.
"""

import time

from playwright.sync_api import Error as PlaywrightError

from src.agent.planner import NEEDS_ELEMENT
from src.workspace.limits import CLICK_S, GLIDE_S, HOLD_S

LOOK_TIMEOUT_MS = 500
PICTURE_WAIT_S = 0.1      # after a scroll: time for a new picture; taken out of the hold

_FORM_JS = """() => {
  const form = document.querySelector('#issue-form');
  if (!form) return null;
  const value = (name) => form.elements[name] ? form.elements[name].value : '';
  return {part_id: value('part_id'), work_order_id: value('work_order_id'), qty: value('qty'), valid: form.matches(':valid')};
}"""
_IS_SUBMIT_JS = "el => Boolean(el.form && el.form.id === 'issue-form' && (el.type === 'submit' || el.closest('button[type=submit]')))"


class Stage:
    """`emit` writes an event, `wait(seconds)` waits with checkpoints, `pace()` is the current
    speed factor, `trace` stores one line per attempt."""

    def __init__(self, page, *, turn: int, emit, wait, checkpoint, pace, model, recorder, trace, clock=time.monotonic):
        self.page, self.turn, self.recorder = page, turn, recorder
        self._emit, self._wait, self._checkpoint, self._pace = emit, wait, checkpoint, pace
        self._model, self._trace, self._clock = model, trace, clock
        self.steps: list[dict] = []            # times per step, in milliseconds
        self.pages_shown: list[str] = []       # the page's address at every model request
        self.blocked_forms: list[dict] = []    # "Issue part" was clicked and nothing was sent
        self.acted = 0                         # browser actions that were carried out
        self.last_step = 0
        self._running: dict | None = None      # the browser action under way
        model.on_sent = lambda: self.pages_shown.append(page.url)

    # ---- called by the agent loop ------------------------------------------------------------

    def clear(self) -> None:
        self._checkpoint()

    def thinking(self, step_number: int, attempt: int = 1) -> None:
        self._model.step = self.last_step = step_number

    def action(self, step_number: int, step, element_name: str = "", attempt: int = 1) -> None:
        box, scrolled = self._box(step.element) if step.action in NEEDS_ELEMENT else (None, False)
        self._emit("action", turn=self.turn, step=step_number, attempt=attempt, thought=step.thought, action=step.action,
                   target=element_name, value=step.value, box=box)
        shown = self._pause(box is not None, scrolled)
        self._running = {"started": self._clock(), "shown_ms": shown, "sent": len(self.recorder.submissions),
                         "submit": step.action == "click" and self._is_submit(step.element)}

    def done(self, step_number: int, step) -> None:
        self._times(step_number)               # the worker emits the reply: a late one does not count

    # ---- one attempt is over -------------------------------------------------------------------

    def on_attempt(self, entry: dict) -> None:
        self._trace(entry)
        running, self._running = self._running, None
        if running is not None:
            self.acted += 1
            ms = round((self._clock() - running["started"]) * 1000)
            self._times(entry["step"], browser_ms=ms, shown_ms=running["shown_ms"])
            if running["submit"] and len(self.recorder.submissions) == running["sent"]:
                self._note_form()
            ok = entry["outcome"] == "ok"
            self._emit("result", turn=self.turn, step=entry["step"], attempt=entry["attempt"], outcome="ok" if ok else "failed",
                       text=entry.get("result") if ok else entry.get("error"), title=self._title(), ms=ms)
        elif entry["outcome"] == "error":
            self._times(entry["step"])
            if "saw_part" in entry:            # the model did answer, but not with an action
                self._emit("answer_invalid", turn=self.turn, step=entry["step"], attempt=entry["attempt"], reason=entry["error"])
        self._checkpoint()                     # a "Stop" during the action ends the turn before another request

    # ---- helpers ---------------------------------------------------------------------------------

    def _times(self, step_number: int, browser_ms: int = 0, shown_ms: int = 0) -> None:
        self.steps.append({"step": step_number, "model_ms": self._model.ms, "first_ms": self._model.first_ms,
                           "browser_ms": browser_ms, "shown_ms": shown_ms})

    def _pause(self, has_target: bool, scrolled: bool) -> int:
        """Glide, hold and click, in the time of the chosen speed. Returns how long it took."""
        started, pace = self._clock(), self._pace()
        picture = PICTURE_WAIT_S if scrolled else 0.0
        seconds = ((GLIDE_S if has_target else 0.0) + HOLD_S + CLICK_S) * pace
        self._wait(max(0.0, seconds - picture))
        return round((self._clock() - started + picture) * 1000)

    def _locator(self, number):
        locator = self.page.locator(f'[data-agent-ref="{number}"]')
        return locator if locator.count() == 1 else None

    def _box(self, number) -> tuple[dict | None, bool]:
        """The target's place in the 1280 x 800 picture, and whether the page was scrolled for it.
        Anything unusual gives no box: the loop's own check then says what is wrong."""
        scroll = "() => [window.scrollX, window.scrollY]"
        try:
            locator = self._locator(number)
            if locator is None:
                return None, False
            before = self.page.evaluate(scroll)
            locator.scroll_into_view_if_needed(timeout=LOOK_TIMEOUT_MS)
            scrolled = self.page.evaluate(scroll) != before
            box = locator.bounding_box(timeout=LOOK_TIMEOUT_MS)
        except PlaywrightError:
            return None, False
        if scrolled:
            self._wait(PICTURE_WAIT_S)
        return ({k: round(v, 1) for k, v in box.items()} if box else None), scrolled

    def _is_submit(self, number) -> bool:
        try:
            locator = self._locator(number)
            return bool(locator and locator.evaluate(_IS_SUBMIT_JS, timeout=LOOK_TIMEOUT_MS))
        except PlaywrightError:
            return False

    def _note_form(self) -> None:
        try:
            form = self.page.evaluate(_FORM_JS)
        except PlaywrightError:
            return
        if form:
            self.blocked_forms.append(form)

    def _title(self) -> str:
        try:
            return self.page.title()
        except PlaywrightError:
            return ""
