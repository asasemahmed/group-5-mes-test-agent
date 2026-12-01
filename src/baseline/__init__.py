"""Scripted Playwright baseline (design section 6.6).

Written the way such tests are written today: fixed selectors (`#id`,
`data-testid`), fixed steps, assertions on what the page shows.

Two kinds of failure are kept apart:
  - a business assertion (`expect_business`) that fails raises BusinessAssertion:
    the MES misbehaved, the verdict is FAIL with that claim;
  - anything else (a page that does not open, a row that is not found, a timeout)
    is an execution failure of the script: AGENT_ERROR, kind "script".
"""

from src.harness.evidence import part_view


class BusinessAssertion(Exception):
    """A business rule did not hold. Not an AssertionError on purpose: script errors stay separate."""

    def __init__(self, claim: dict, message: str):
        super().__init__(message)
        self.claim = claim


def expect_business(condition: bool, claim: str, observed: int | None = None, message: str = "") -> None:
    if not condition:
        found = {"claim": claim}
        if claim == "wrong_balance":
            found["observed_stock"] = observed
        if claim == "other":
            found["text"] = message or "unexpected behaviour"
        raise BusinessAssertion(found, message or claim)


def read_part_row(page, part_id: str, recorder=None) -> dict:
    """Read a part's inventory row. The row must be visible; reading it counts as seeing the part."""
    row = page.locator(f'[data-testid="part-row-{part_id}"]')
    row.scroll_into_view_if_needed()
    row.wait_for(state="visible")
    stock = int(row.locator(f'[data-testid="stock-{part_id}"]').inner_text().strip())
    badge = row.locator(f'[data-testid="low-stock-badge-{part_id}"]')
    low_stock_badge = badge.count() > 0 and badge.is_visible()
    if recorder is not None:
        recorder.mark_seen(part_view(page, part_id), "script")
    return {"stock": stock, "low_stock_badge": low_stock_badge}


def open_inventory(page, base_url: str) -> None:
    page.goto(f"{base_url}/")
    page.click('nav a[href="/inventory"]')
    page.wait_for_selector("#parts-table")


def submit_issue(page, base_url: str, work_order_id: str, part_id: str, qty: int) -> str:
    """Fill and send the issue form; returns the result message."""
    page.goto(f"{base_url}/")
    page.click('nav a[href="/issue"]')
    page.select_option("#work_order_id", work_order_id)
    page.select_option("#part_id", part_id)
    page.fill("#qty", str(qty))
    page.click("#issue-submit")
    return page.locator('[data-testid="issue-result-message"]').inner_text().strip()


def scripts() -> dict:
    """Scenario id -> baseline script function(page, base_url, recorder, read_balance=True)."""
    from src.baseline import sp01, sp02, sp03

    return {"SP-01": sp01.run, "SP-02": sp02.run, "SP-03": sp03.run}
