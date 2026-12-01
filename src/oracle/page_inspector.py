"""Page oracle: is the low-stock warning actually visible to a person?

It opens its own page in a separate browser context, so it never uses or disturbs
the tester's page, and asks the browser whether the badge is rendered and visible,
not just present in the HTML.
"""

_BADGE_JS = """
(partId) => {
  const row = document.querySelector(`[data-testid="part-row-${partId}"]`);
  if (!row) return {row_found: false, badge_visible: false};
  const badge = row.querySelector(`[data-testid="low-stock-badge-${partId}"]`);
  let visible = false;
  if (badge) {
    const r = badge.getBoundingClientRect();
    const rendered = typeof badge.checkVisibility === 'function'
      ? badge.checkVisibility({checkOpacity: true, checkVisibilityCSS: true}) : true;
    visible = rendered && r.width > 0 && r.height > 0;
  }
  return {row_found: true, badge_visible: visible};
}
"""


def badge_state(page, part_id: str) -> dict:
    """{"row_found": bool, "badge_visible": bool} for the part on the current page."""
    return page.evaluate(_BADGE_JS, part_id)


class PageInspector:
    def __init__(self, browser, base_url: str, timeout_ms: int = 10_000):
        self.browser = browser
        self.base_url = base_url.rstrip("/")
        self.timeout_ms = timeout_ms

    def badge(self, part_id: str) -> dict:
        context = self.browser.new_context(viewport={"width": 1280, "height": 800})
        try:
            page = context.new_page()
            page.set_default_timeout(self.timeout_ms)
            page.goto(f"{self.base_url}/inventory")
            return badge_state(page, part_id)
        finally:
            context.close()
