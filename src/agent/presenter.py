"""Demo mode: lets people watch one run. Never used in the benchmark.

LiveFeed   writes what the dashboard's stage page shows (/live/<run folder>):
           live/frame.jpg      a picture of the browser, renewed whenever the page is painted
                               (Chromium's screencast), so the stage can play it as live video;
           live/events.jsonl   what the agent does, step by step: start, thinking, action, done,
                               judging. The thoughts appear in the stage's log as they happen.
Presenter  draws the agent's cursor on the page: it glides to the element the agent is about to
           use, marks it, and clicks with a ripple. It also slows the run down so people can
           follow it.

Everything drawn on the page is removed before the agent's next observation and before the
action itself, so the model sees exactly the same page as in any other run, and the page reacts
exactly as without a demo. Nothing here can fail a run: errors are ignored.
"""

import base64
import json
import os
import time
from pathlib import Path

LIVE_DIR = "live"
FRAME_FILE = "frame.jpg"
EVENTS_FILE = "events.jsonl"
OVERLAY_ID = "agent-demo-overlay"

THINK_MIN_S = 1.2          # a replayed answer comes at once: the stage still shows "deciding"
MOVE_S = 0.75              # the cursor's glide to the target
READ_BASE_S, READ_PER_CHAR_S, READ_MAX_S = 1.0, 0.02, 3.0   # time to read the thought in the log
CLICK_S = 0.45
DONE_HOLD_S = 2.5
BASELINE_SLOW_MO_MS = 450  # the script is too fast to watch: Playwright waits this long per operation


class LiveFeed:
    """Events and frames for the stage page; written by the worker, read by the dashboard."""

    def __init__(self, run_dir: Path | str):
        self.folder = Path(run_dir) / LIVE_DIR
        self.folder.mkdir(parents=True, exist_ok=True)
        self.cdp = None

    def event(self, kind: str, **data) -> None:
        try:
            line = json.dumps({"type": kind, "at": round(time.time(), 3), **data}, ensure_ascii=False)
            with open(self.folder / EVENTS_FILE, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except (OSError, TypeError, ValueError):
            pass

    def start_screencast(self, page) -> None:
        try:
            self.cdp = page.context.new_cdp_session(page)
            self.cdp.on("Page.screencastFrame", self._frame)
            self.cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 80, "maxWidth": 1280, "maxHeight": 800})
        except Exception:  # noqa: BLE001 - no live picture, the run goes on
            self.cdp = None

    def _frame(self, params: dict) -> None:
        try:
            temporary = self.folder / "frame.tmp"
            temporary.write_bytes(base64.b64decode(params["data"]))
            os.replace(temporary, self.folder / FRAME_FILE)  # the dashboard never reads half a picture
        except (OSError, KeyError, ValueError):
            pass  # e.g. on Windows while the dashboard holds the old picture open: skip this one
        try:
            self.cdp.send("Page.screencastFrameAck", {"sessionId": params["sessionId"]})
        except Exception:  # noqa: BLE001
            pass

    def stop(self) -> None:
        if self.cdp is not None:
            try:
                self.cdp.send("Page.stopScreencast")
                self.cdp.detach()
            except Exception:  # noqa: BLE001
                pass
            self.cdp = None


# One script for all drawing: {op: "place" | "target" | "click" | "clear", ...}
_DRAW_JS = r"""
(c) => {
  const ID = c.id;
  if (c.op === 'clear') { document.getElementById(ID)?.remove(); return null; }
  let root = document.getElementById(ID);
  if (!root) {
    root = document.createElement('div');
    root.id = ID;
    root.setAttribute('aria-hidden', 'true');
    root.style.cssText = 'position:fixed;inset:0;pointer-events:none;z-index:2147483647;';
    root.innerHTML = `
      <style>
        #${ID} .ring { position:fixed; border:3px solid #F5B400; border-radius:7px;
          box-shadow:0 0 0 1px rgba(29,35,42,.55), 0 0 0 7px rgba(245,180,0,.22);
          animation: demo-ring .22s ease-out; }
        #${ID} .cursor { position:fixed; width:26px; height:30px;
          transition: left .75s cubic-bezier(.4,0,.2,1), top .75s cubic-bezier(.4,0,.2,1);
          filter: drop-shadow(0 2px 3px rgba(0,0,0,.35)); }
        #${ID} .tag { position:absolute; left:22px; top:24px; white-space:nowrap; background:#1D232A; color:#F5B400;
          font:700 14px/1 "DIN Alternate", Bahnschrift, "Segoe UI", sans-serif; letter-spacing:.02em;
          padding:5px 8px 4px; border-radius:4px; }
        #${ID} .ripple { position:fixed; width:14px; height:14px; margin:-7px 0 0 -7px; border-radius:50%;
          border:3px solid #F5B400; animation: demo-ripple .45s ease-out forwards; }
        @keyframes demo-ring { from { opacity:0; transform:scale(1.06); } to { opacity:1; transform:scale(1); } }
        @keyframes demo-ripple { from { opacity:.9; transform:scale(1); } to { opacity:0; transform:scale(3.4); } }
      </style>
      <div class="cursor"><svg width="26" height="30" viewBox="0 0 26 30">
        <path d="M3 2 L3 24 L8.8 18.4 L12.6 27 L16.4 25.3 L12.7 16.9 L20.6 16.9 Z"
              fill="#F5B400" stroke="#1D232A" stroke-width="1.7" stroke-linejoin="round"/></svg>
        <div class="tag">Agent</div></div>`;
    document.documentElement.appendChild(root);
  }
  const cursor = root.querySelector('.cursor');
  const tag = root.querySelector('.tag');
  const put = (x, y, glide) => {
    if (!glide) cursor.style.transition = 'none';
    cursor.style.left = `${x - 3}px`;
    cursor.style.top = `${y - 2}px`;
    if (!glide) { cursor.getBoundingClientRect(); cursor.style.transition = ''; }
  };
  if (c.op === 'place') {
    put(c.x, c.y, false);
    tag.textContent = 'Agent';
    root.querySelectorAll('.ring').forEach((e) => e.remove());
    return {x: c.x, y: c.y};
  }
  if (c.op === 'target') {
    const el = document.querySelector(`[data-agent-ref="${c.ref}"]`);
    if (!el) return null;
    const r = el.getBoundingClientRect();
    root.querySelectorAll('.ring').forEach((e) => e.remove());
    const ring = document.createElement('div');
    ring.className = 'ring';
    Object.assign(ring.style, {left: `${r.left - 5}px`, top: `${r.top - 5}px`,
                               width: `${r.width + 10}px`, height: `${r.height + 10}px`});
    root.insertBefore(ring, cursor);
    const field = ['INPUT', 'SELECT', 'TEXTAREA'].includes(el.tagName);
    const x = Math.round(field ? r.left + Math.min(36, r.width / 3) : r.left + r.width / 2);
    const y = Math.round(r.top + r.height / 2);
    put(x, y, true);
    tag.textContent = c.label;
    return {x, y};
  }
  if (c.op === 'click') {
    const ripple = document.createElement('div');
    ripple.className = 'ripple';
    Object.assign(ripple.style, {left: `${c.x}px`, top: `${c.y}px`});
    root.appendChild(ripple);
  }
  return null;
}
"""


def describe(step, element_name: str = "") -> dict:
    """What the agent does, for the cursor's tag and the stage's log."""
    verb = {"click": "Click", "type": "Type", "select": "Choose", "press": "Press", "scroll": "Scroll",
            "back": "Go back"}.get(step.action, step.action)
    label = f'type "{step.value}"' if step.action == "type" else step.action
    return {"action": step.action, "verb": verb, "label": label, "target": element_name.strip(),
            "value": None if step.value in (None, "") else str(step.value)}


class Presenter:
    def __init__(self, page, feed: LiveFeed | None = None, pace: float = 1.0, clock=time.monotonic):
        self.page = page
        self.feed = feed
        self.pace = pace
        self.clock = clock
        self.cursor = (640, 300)
        self._thinking_since = None

    # ---- helpers ----------------------------------------------------------------------------

    def _draw(self, op: str, **data):
        try:
            return self.page.evaluate(_DRAW_JS, {"id": OVERLAY_ID, "op": op, **data})
        except Exception:  # noqa: BLE001 - e.g. the page is navigating; a demo never breaks a run
            return None

    def _wait(self, seconds: float) -> None:
        """Wait inside the browser, so the live picture keeps coming meanwhile."""
        if seconds <= 0 or self.pace <= 0:
            return
        try:
            self.page.wait_for_timeout(seconds * self.pace * 1000)
        except Exception:  # noqa: BLE001
            pass

    def _event(self, kind: str, **data) -> None:
        if self.feed is not None:
            self.feed.event(kind, **data)

    def _page(self) -> dict:
        try:
            return {"title": self.page.title(), "url": self.page.url}
        except Exception:  # noqa: BLE001
            return {}

    # ---- what the agent loop calls ----------------------------------------------------------

    def clear(self) -> None:
        self._draw("clear")

    def thinking(self, step_number: int, attempt: int = 1) -> None:
        self._draw("place", x=self.cursor[0], y=self.cursor[1])
        self._event("thinking", step=step_number, attempt=attempt, page=self._page())
        self._thinking_since = self.clock()

    def _after_thinking(self) -> None:
        if self._thinking_since is not None and self.pace > 0:
            self._wait(THINK_MIN_S - (self.clock() - self._thinking_since) / self.pace)
        self._thinking_since = None

    def action(self, step_number: int, step, element_name: str = "", attempt: int = 1) -> None:
        """Announce the action, glide to the target, click, and clear the page for the real action."""
        self._after_thinking()
        what = describe(step, element_name)
        self._event("action", step=step_number, attempt=attempt, thought=step.thought, **what)
        point = self._draw("target", ref=step.element, label=what["label"]) if step.element is not None else None
        if point:
            self.cursor = (point["x"], point["y"])
            self._wait(MOVE_S)
        self._wait(min(READ_MAX_S, READ_BASE_S + READ_PER_CHAR_S * len(step.thought or "")))
        if point and step.action in ("click", "type", "select"):
            self._draw("click", x=point["x"], y=point["y"])
            self._wait(CLICK_S)
        self.clear()

    def done(self, step_number: int, step) -> None:
        self._after_thinking()
        self._event("done", step=step_number, thought=step.thought, verdict=step.verdict,
                    claim=step.claim if isinstance(step.claim, dict) else None, summary=step.summary)
        self._wait(DONE_HOLD_S)
