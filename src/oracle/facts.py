"""Final-state facts: one snapshot of everything the oracle reads (design section 6.5).

The facts are stored in every run record. The oracle judges on them, and scoring
uses them later to check whether a reported claim is true.
"""

from dataclasses import asdict, dataclass, field

from src.oracle.api_inspector import ApiInspector
from src.oracle.db_inspector import DbInspector
from src.oracle.page_inspector import PageInspector


@dataclass
class Facts:
    part_id: str                                       # the scenario's part
    parts: list[dict] = field(default_factory=list)    # every part: part_id, initial_stock, stock_qty, reorder_level
    issue_requests: list[dict] = field(default_factory=list)
    movements: list[dict] = field(default_factory=list)
    api_part: dict | None = None                       # the scenario part as the API reports it
    badge: dict | None = None                          # {"row_found", "badge_visible"} on the inventory page
    submissions: list[dict] = field(default_factory=list)  # issue forms the tester's browser sent
    errors: dict = field(default_factory=dict)         # source -> what went wrong reading it

    @property
    def complete(self) -> bool:
        return not self.errors

    def part(self, part_id: str | None = None) -> dict | None:
        wanted = part_id or self.part_id
        return next((p for p in self.parts if p["part_id"] == wanted), None)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Facts":
        return cls(**data)


def collect(part_id: str, db_path, base_url: str, browser, submissions: list[dict]) -> Facts:
    """Read database, API and page. A source that cannot be read is noted in `errors`."""
    facts = Facts(part_id=part_id, submissions=[dict(s) for s in submissions])

    db = DbInspector(db_path)
    try:
        facts.parts = db.parts()
        facts.issue_requests = db.issue_requests()
        facts.movements = db.movements()
    except Exception as error:  # noqa: BLE001 - any failure makes the database unreadable for this run
        facts.errors["database"] = f"{type(error).__name__}: {error}"

    try:
        facts.api_part = ApiInspector(base_url).part(part_id)
    except Exception as error:  # noqa: BLE001
        facts.errors["api"] = f"{type(error).__name__}: {error}"

    try:
        facts.badge = PageInspector(browser, base_url).badge(part_id)
    except Exception as error:  # noqa: BLE001
        facts.errors["page"] = f"{type(error).__name__}: {error}"

    return facts
