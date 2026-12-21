"""Build the sample story of the workspace mock-up (/mockup). Offline, no model, no cost.

    python -m src.dashboard.mock_build

A mini MES with the double-deduction bug is started and a browser works in it with fixed
answers: first the test DEMO-01 with the recorded answers of the run of 2026-12-07
(data/demo/DEMO-01.json), then two chat messages with the answers written below. For every
step the picture of the page, the place of the target and the page's reaction are kept, and at
the end the real oracle judges the real database. The result is a list of events in the format
of the live session (design 5.5), so the mock-up and the live page share their code:

    src/dashboard/static/mock/story.js   the events
    src/dashboard/static/mock/f01.jpg    the pictures

Times and costs in the story are sample values; the page says so.
"""

import argparse
import json
import sys
import tempfile
from pathlib import Path

from src.agent.actuator import Actuator
from src.agent.observer import Observer
from src.agent.planner import parse_step
from src.agent.presenter import describe
from src.benchmark.scoring import claim_is_true
from src.config import ROOT
from src.harness.evidence import EvidenceRecorder
from src.harness.mes_instance import MesInstance
from src.oracle.facts import collect
from src.oracle.verdict import evaluate
from src.scenarios import load_demo

OUT_DIR = Path(__file__).resolve().parent / "static" / "mock"
RECORDED = ROOT / "data" / "demo" / "DEMO-01.json"
VIEWPORT = {"width": 1280, "height": 800}
MODEL_S, MOVE_S, REACT_S, CALL_USD = 1.6, 1.0, 0.4, 0.0005   # sample values

SETUP = {"parts": {"BELT-010": {"stock": 10, "reorder_level": 3}}, "work_orders": {"WO-2026-0903": "OPEN"},
         "bug": "DEF-03", "test": {"type": "issue", "part_id": "BELT-010", "qty": 2, "work_order_id": "WO-2026-0903"}}
EXPECTED = {"accepted": True, "stock": 8, "warning": False}

CHAT = [
    {"text": "Which parts are low on stock? Look in the inventory.",
     "answers": [
         {"thought": "The inventory page lists the stock and the status of every part, so I open it.",
          "action": "click", "name": "Inventory"},
         {"thought": "Three rows show the low-stock warning.",
          "reply": "Three parts are low: BRG-6205 has 2 (level 5), SEN-015 has 3 (level 4) and VLV-030 has 1 (level 3)."}]},
    {"text": "طيب حد إعادة الطلب بتاع SEN-015 كام؟",
     "answers": [
         {"thought": "The reorder level is on the page I am looking at. No action is needed.",
          "reply": "حد إعادة الطلب للحساس SEN-015 هو 4 قطع، والموجود في المخزن 3، عشان كده التحذير ظاهر."}]},
]


class Story:
    """Collects the events; `clock` is the story's own time in seconds."""

    def __init__(self, out: Path):
        self.out, self.events, self.clock, self.pictures, self.calls = out, [], 0.0, 0, 0

    def add(self, event: str, wait: float = 0.0, /, **data) -> None:
        self.clock += wait
        self.events.append({"n": len(self.events) + 1, "at": round(self.clock, 2), "type": event, **data})

    def picture(self, image: bytes, title: str) -> None:
        """Only the mock-up has this event; the live page gets its pictures as video."""
        self.pictures += 1
        name = f"f{self.pictures:02d}.jpg"
        (self.out / name).write_bytes(image)
        self.add("mock_picture", src=f"/static/mock/{name}", title=title)

    @property
    def spent(self) -> float:
        return round(self.calls * CALL_USD, 4)


def _box(page, number) -> dict | None:
    box = page.locator(f'[data-agent-ref="{number}"]').bounding_box(timeout=500) if number is not None else None
    return {k: round(v, 1) for k, v in box.items()} if box else None


def _turn(story: Story, turn: int, answers: list[dict], page, observer: Observer, actuator: Actuator) -> tuple[dict, int]:
    """Play the answers of one turn. Returns the reply and the number of browser actions."""
    acted = 0
    for step, answer in enumerate(answers, start=1):
        seen = observer.observe(page, story.calls + 1, 1)
        if story.pictures == 0 or acted:
            story.picture(Path(seen.screenshot_path).read_bytes(), seen.title)
        story.calls += 1
        story.add("call_start", call=f"m{story.calls}", turn=turn, step=step, kind="first", title=seen.title,
                  reserved_usd=0.003)
        story.add("call_end", MODEL_S, call=f"m{story.calls}", outcome="ok", ms=int(MODEL_S * 1000),
                  cost_usd=CALL_USD, spent_usd=story.spent, reserved_usd=0)
        if "reply" in answer:
            return {"text": answer["reply"], "thought": answer["thought"], "verdict": None, "claim": None,
                    "needs_user": False}, acted
        if "name" in answer:
            answer = answer | {"element": next(e["ref"] for e in seen.elements if e["name"] == answer["name"])}
        choice = parse_step(answer)
        if choice.action == "done":
            return {"text": choice.summary, "thought": choice.thought, "verdict": choice.verdict,
                    "claim": choice.claim, "needs_user": False}, acted
        element = next((e["name"] for e in seen.elements if e["ref"] == choice.element), "")
        what = describe(choice, element)
        story.add("action", turn=turn, step=step, attempt=1, thought=choice.thought, action=choice.action,
                  target=what["target"], value=what["value"], box=_box(page, choice.element))
        result = actuator.execute(choice)
        acted += 1
        story.add("result", MOVE_S, turn=turn, step=step, attempt=1, outcome="ok", text=result.description,
                  title=page.title(), ms=int(REACT_S * 1000))
        story.clock += REACT_S
    raise RuntimeError("the answers ended without a reply")


def build(out: Path = OUT_DIR) -> list[dict]:
    from playwright.sync_api import sync_playwright

    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("f[0-9]*.jpg"):
        old.unlink()
    scenario = load_demo()["DEMO-01"]
    recorded = json.loads(RECORDED.read_text(encoding="utf-8"))["replies"]
    story = Story(out)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work, sync_playwright() as playwright, \
            MesInstance(Path(work) / "mes", run_id="mock-up", defects={"DEF-03"}) as mes:
        browser = playwright.chromium.launch()
        page = browser.new_context(viewport=VIEWPORT).new_page()
        page.set_default_timeout(5000)
        recorder = EvidenceRecorder().attach(page)
        page.goto(f"{mes.base_url}/")
        observer, actuator = Observer(work), Actuator(page)

        story.add("page_state", state="ready", setup=SETUP, expected=EXPECTED, case_id="C2", title="Double deduction",
                  about="The store has 10 conveyor belts and the agent issues 2 of them. The rules say 8 must be left. "
                        "A hidden bug takes 4. Does the agent notice?")
        story.add("page_state", 1.0, state="starting")
        story.add("session_started", 1.6, mode="sample", model="glm-5.3-flash", limit_usd=0.25, pace="normal")
        story.add("state_applied", setup=SETUP, case_id="C2", title="Double deduction", expected=EXPECTED, ms=480)
        story.add("turn_started", turn=1, source="case", case_id="C2", title="Double deduction",
                  text=scenario.instruction, expected=EXPECTED)
        started = story.clock
        reply, acted = _turn(story, 1, recorded, page, observer, actuator)
        story.add("reply", turn=1, **reply)
        story.add("oracle_start", 0.3, turn=1)
        facts = collect(scenario.action.part_id, mes.db_path, mes.base_url, browser, [s.fields for s in recorder.submissions])
        found = evaluate(facts, scenario)
        stock = facts.part()["stock_qty"]
        story.add("oracle", 0.9, turn=1, agent_verdict=reply["verdict"],
                  case={"verdict": found.verdict, "claim": found.claim, "part_id": facts.part_id,
                        "reason": f"{facts.part_id} stock is {stock}, expected {EXPECTED['stock']}",
                        "expected_stock": EXPECTED["stock"], "stock": stock,
                        "claim_true": claim_is_true(reply["claim"], facts) if reply["claim"] else None,
                        "evidence": f"{len(recorder.submissions)} issue form sent, accepted"},
                  data={"status": "ok", "reason": None, "findings": []})
        story.add("turn_ended", turn=1, status="done", steps=acted, submitted=True,
                  ms={"total": int((story.clock - started) * 1000)}, cost_usd=story.spent, spent_usd=story.spent)

        for number, message in enumerate(CHAT, start=2):
            before, started = story.spent, story.clock + 3.0
            story.add("turn_started", 3.0, turn=number, source="chat", text=message["text"])
            reply, acted = _turn(story, number, message["answers"], page, observer, actuator)
            story.add("reply", turn=number, **reply)
            if acted:
                story.add("oracle_start", 0.3, turn=number)
                story.add("oracle", 0.6, turn=number, case=None, agent_verdict=None,
                          data={"status": "ok", "reason": None, "findings": [
                              {"text": f"{facts.part_id} stock is {stock}, the rules give {EXPECTED['stock']}",
                               "since": "before"}]})
            story.add("turn_ended", turn=number, status="done", steps=acted, submitted=False,
                      ms={"total": int((story.clock - started) * 1000)}, cost_usd=round(story.spent - before, 4),
                      spent_usd=story.spent)
        browser.close()

    lines = ",\n".join(json.dumps(event, ensure_ascii=False) for event in story.events)
    (out / "story.js").write_text(
        "// Generated by python -m src.dashboard.mock_build. Sample data: no model was called.\n"
        f"window.MOCK_STORY = [\n{lines}\n];\n", encoding="utf-8", newline="\n")
    return story.events


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.dashboard.mock_build", description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=OUT_DIR)
    events = build(parser.parse_args(argv).out)
    print(f"{len(events)} events, {sum(e['type'] == 'mock_picture' for e in events)} pictures")
    return 0


if __name__ == "__main__":
    sys.exit(main())
