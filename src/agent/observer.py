"""Observer: what the agent sees of the page (design section 6.4).

image mode  a JPEG screenshot (1280 x 800) plus the element list and page text
text mode   the element list and page text only; the screenshot is still saved for the record

Elements are described by role, accessible name and value, for example
    [7] spinbutton "Quantity" value=""
    [3] combobox "Spare part" value="Choose a part" options: "Choose a part" | "BELT-010 Conveyor Timing Belt Neoprene"
No element ids, test ids or option values are ever included.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path

PAGE_SCRIPT = (Path(__file__).resolve().parent / "page_script.js").read_text(encoding="utf-8")
MAX_TEXT_CHARS = 4000


@dataclass
class Observation:
    title: str
    page_text: str
    elements: list[dict]
    screenshot_path: str
    image_jpeg: bytes | None = field(default=None, repr=False)   # only in image mode
    text_truncated: bool = False

    def elements_text(self) -> str:
        return "\n".join(format_element(e) for e in self.elements)

    def sent_text(self) -> str:
        """The page part of what goes to the model (used to decide what the agent saw in text mode)."""
        return f"{self.elements_text()}\n{self.page_text}"


def format_element(element: dict) -> str:
    line = f'[{element["ref"]}] {element["role"]} {json.dumps(element["name"], ensure_ascii=False)}'
    if "value" in element:
        line += f" value={json.dumps(element['value'], ensure_ascii=False)}"
    if element.get("options"):
        line += " options: " + " | ".join(json.dumps(o, ensure_ascii=False) for o in element["options"])
    return line


class Observer:
    def __init__(self, run_dir: Path | str, mode: str = "image", max_text_chars: int = MAX_TEXT_CHARS):
        if mode not in ("image", "text"):
            raise ValueError(f"unknown observation mode {mode!r}")
        self.screenshots = Path(run_dir) / "screenshots"
        self.screenshots.mkdir(parents=True, exist_ok=True)
        self.mode = mode
        self.max_text_chars = max_text_chars

    def observe(self, page, step: int, attempt: int) -> Observation:
        data = page.evaluate(PAGE_SCRIPT, self.max_text_chars)
        path = self.screenshots / f"s{step:02d}_a{attempt}.jpg"
        image = page.screenshot(type="jpeg", quality=70, path=str(path))
        return Observation(title=data["title"], page_text=data["text"], elements=data["elements"],
                           screenshot_path=str(path), image_jpeg=image if self.mode == "image" else None,
                           text_truncated=data["truncated"])
