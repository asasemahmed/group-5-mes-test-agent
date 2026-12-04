"""Demo mode: makes one run easy to follow on screen. Never used in the benchmark.

With `--demo` the browser window is visible and the presenter draws on top of the mini MES
page what is going on:
  - while the model is asked: which step it is and that the agent is deciding;
  - before each action: the agent's thought, and an orange box around the element it is
    about to use, held long enough to read;
  - at the end: what the agent (or the script) said and what the judge decided.

Everything it draws is removed before the next observation and before the action itself, so
the model gets exactly the same screenshot, page text and element list as in any other run,
and the page reacts exactly as without a demo. Nothing here can fail a run: errors are ignored.
"""

import time

OVERLAY_ID = "agent-demo-overlay"
THINK_MIN_S = 1.2          # a replayed answer comes at once: still show "deciding" for a moment
READ_BASE_S, READ_PER_CHAR_S, READ_MAX_S = 1.6, 0.025, 4.5
DONE_HOLD_S = 3.5
RESULT_HOLD_S = 9.0
BASELINE_SLOW_MO_MS = 450  # the script is too fast to watch: Playwright waits this long per operation

TONES = {"info": "#1f2a37", "pass": "#1e6b45", "fail": "#9b2c2c", "warn": "#8a5a00"}

_SHOW_JS = r"""
(c) => {
  const FONT = '-apple-system, "Segoe UI", Roboto, Arial, sans-serif';
  document.getElementById(c.id)?.remove();
  const root = document.createElement('div');
  root.id = c.id;
  root.setAttribute('aria-hidden', 'true');
  root.style.cssText = `position:fixed;inset:0;pointer-events:none;z-index:2147483647;font-family:${FONT};` +
    (c.center ? 'background:rgba(15,23,42,.45);' : '');
  if (c.ref !== null && c.ref !== undefined) {
    const el = document.querySelector(`[data-agent-ref="${c.ref}"]`);
    if (el) {
      const r = el.getBoundingClientRect();
      const box = document.createElement('div');
      box.style.cssText = `position:fixed;left:${r.left - 6}px;top:${r.top - 6}px;width:${r.width + 12}px;` +
        `height:${r.height + 12}px;border:3px solid #f59e0b;border-radius:8px;box-shadow:0 0 0 6px rgba(245,158,11,.25);`;
      const tag = document.createElement('div');
      tag.textContent = c.label;
      const right = r.right + 16 + 180 < window.innerWidth;
      tag.style.cssText = `position:fixed;background:#f59e0b;color:#111;font:700 15px/1.2 ${FONT};` +
        'padding:6px 12px;border-radius:6px;white-space:nowrap;' +
        (right ? `left:${r.right + 16}px;top:${r.top + r.height / 2 - 15}px;`
               : `left:${r.left - 6}px;top:${Math.max(4, r.top - 40)}px;`);
      root.append(box, tag);
    }
  }
  const card = document.createElement('div');
  card.style.cssText = (c.center
      ? 'position:fixed;left:50%;top:50%;transform:translate(-50%,-50%);width:900px;padding:26px 32px;'
      : 'position:fixed;left:16px;right:16px;bottom:16px;padding:16px 22px;') +
    `background:${c.color};color:#fff;border-radius:12px;box-shadow:0 10px 30px rgba(0,0,0,.35);`;
  const head = document.createElement('div');
  head.textContent = c.title;
  head.style.cssText = `font:600 14px/1.3 ${FONT};letter-spacing:.04em;opacity:.8;margin-bottom:8px;`;
  card.appendChild(head);
  for (const line of c.lines) {
    const row = document.createElement('div');
    row.style.cssText = `font:400 ${line.size || 20}px/1.4 ${FONT};margin-top:${line.gap || 4}px;` +
      (line.color ? `color:${line.color};` : '');
    if (line.strong) {
      const s = document.createElement('strong');
      s.textContent = line.strong + ' ';
      row.appendChild(s);
    }
    row.appendChild(document.createTextNode(line.text || ''));
    card.appendChild(row);
  }
  root.appendChild(card);
  document.documentElement.appendChild(root);
}
"""
_CLEAR_JS = "(id) => { document.getElementById(id)?.remove(); }"


def _label(step) -> str:
    return f'type "{step.value}"' if step.action == "type" else step.action


def _what(step, element_name: str) -> str:
    target = element_name.strip() or (f"element {step.element}" if step.element is not None else "")
    if step.action == "type":
        return f'type "{step.value}" into {target}'
    if step.action == "select":
        return f'choose "{step.value}" in {target}'
    if step.action == "click":
        return f"click {target}"
    if step.action == "press":
        return f"press {step.value or 'Enter'}"
    if step.action == "scroll":
        return f"scroll {step.value or 'down'}"
    return step.action


class Presenter:
    def __init__(self, page, subtitle: str = "", pace: float = 1.0, sleep=time.sleep, clock=time.monotonic):
        self.page = page
        self.subtitle = subtitle
        self.pace = pace
        self.sleep = sleep
        self.clock = clock
        self._thinking_since = None

    def _wait(self, seconds: float) -> None:
        if seconds > 0 and self.pace > 0:
            self.sleep(seconds * self.pace)

    def _title(self, text: str) -> str:
        return f"{text}   ·   {self.subtitle}" if self.subtitle else text

    def _show(self, title: str, lines: list[dict], tone: str = "info", ref=None, label: str = "", center=False) -> None:
        card = {"id": OVERLAY_ID, "title": title, "lines": lines, "color": TONES.get(tone, TONES["info"]),
                "ref": ref, "label": label, "center": center}
        try:
            self.page.evaluate(_SHOW_JS, card)
        except Exception:  # noqa: BLE001 - e.g. the page is navigating; a demo never breaks a run
            pass

    def clear(self) -> None:
        try:
            self.page.evaluate(_CLEAR_JS, OVERLAY_ID)
        except Exception:  # noqa: BLE001
            pass

    def thinking(self, step_number: int, attempt: int = 1) -> None:
        again = f" (attempt {attempt})" if attempt > 1 else ""
        self._show(self._title(f"STEP {step_number}{again}"),
                   [{"text": "The agent looks at the screenshot and the page and decides what to do next …"}])
        self._thinking_since = self.clock()

    def _after_thinking(self) -> None:
        if self._thinking_since is not None:
            self._wait(THINK_MIN_S - (self.clock() - self._thinking_since) / max(self.pace, 1e-9))
            self._thinking_since = None

    def action(self, step_number: int, step, element_name: str = "") -> None:
        """Show the thought and the target, hold it, then clear it so the action runs on the plain page."""
        self._after_thinking()
        thought = step.thought or "(no thought given)"
        self._show(self._title(f"STEP {step_number}"),
                   [{"strong": "Agent thinks:", "text": thought},
                    {"strong": "Agent does:", "text": _what(step, element_name), "color": "#fcd34d", "gap": 8}],
                   ref=step.element, label=_label(step))
        self._wait(min(READ_MAX_S, READ_BASE_S + READ_PER_CHAR_S * len(thought)))
        self.clear()

    def done(self, step_number: int, step) -> None:
        self._after_thinking()
        tone = "pass" if step.verdict == "PASS" else "fail"
        claim = f" ({step.claim.get('claim')})" if isinstance(step.claim, dict) and step.claim.get("claim") else ""
        self._show(self._title(f"STEP {step_number} · THE AGENT IS FINISHED"),
                   [{"strong": "Agent thinks:", "text": step.thought or ""},
                    {"strong": f"Agent says: {step.verdict}{claim}.", "text": step.summary or "", "gap": 8}], tone=tone)
        self._wait(DONE_HOLD_S)

    def result(self, record) -> None:
        """The closing card: who said what, and the verdict of this run."""
        lines, tone = result_lines(record)
        self._show(self._title("RESULT OF THIS RUN"), lines, tone=tone, center=True)
        self._wait(RESULT_HOLD_S)


def _oracle_text(oracle: dict | None) -> str:
    if not oracle:
        return "no check was possible"
    verdict = oracle.get("verdict", "")
    failed = [c for c in oracle.get("checks") or [] if not c.get("passed")]
    failed.sort(key=lambda c: not str(c.get("id", "")).startswith("EXP"))  # the scenario's own expectation first
    if verdict == "FAIL" and failed:
        return f"FAIL — {failed[0].get('detail', '')}"
    if verdict == "PASS":
        return "PASS — every business rule holds in the database, the API and the page"
    return f"{verdict} — {oracle.get('reason', '')}".rstrip(" —")


def result_lines(record) -> tuple[list[dict], str]:
    lines = []
    model = record.model_verdict or {}
    if record.approach == "playwright_baseline":
        if record.verdict in ("PASS", "FAIL"):
            claim = f" ({record.claim.get('claim')})" if isinstance(record.claim, dict) else ""
            lines.append({"strong": "The Playwright script says:", "text": f"{record.verdict}{claim}"})
    elif model.get("verdict"):
        claim = f" ({model['claim'].get('claim')})" if isinstance(model.get("claim"), dict) else ""
        lines.append({"strong": "The agent said:", "text": f"{model['verdict']}{claim} — {model.get('summary') or ''}"})
    if record.oracle_verdict:
        who = "The oracle checked the database:" if record.judge == "oracle" else "The oracle's check (for scoring):"
        lines.append({"strong": who, "text": _oracle_text(record.oracle_verdict), "gap": 12, "size": 24})
    if record.verdict in ("PASS", "FAIL", "INCONCLUSIVE"):
        judge = {"oracle": "the oracle", "model": "the model", "script": "the script"}.get(record.judge or "", "–")
        claim = f" · {record.claim.get('claim')}" if isinstance(record.claim, dict) else ""
        lines.append({"strong": f"Verdict of this run (judge: {judge}):", "text": f"{record.verdict}{claim}",
                      "size": 30, "gap": 18})
    else:
        lines.append({"strong": "No verdict:", "text": f"the test was not carried out ({record.error_kind or 'error'})",
                      "size": 22, "gap": 16})
    tone = {"PASS": "pass", "FAIL": "fail"}.get(record.verdict or "", "warn")
    return lines, tone
