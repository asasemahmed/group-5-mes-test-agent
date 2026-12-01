import pytest
from playwright.sync_api import sync_playwright

from src.harness.mes_instance import MesInstance


# One browser per test file: Playwright cannot run two sync sessions at once,
# and a session-wide browser would block tests that start their own.
@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        yield browser
        browser.close()


@pytest.fixture
def mes(tmp_path):
    with MesInstance(tmp_path / "mes", run_id="agent-test") as instance:
        yield instance


@pytest.fixture
def page(browser, mes):
    context = browser.new_context(viewport={"width": 1280, "height": 800})
    page = context.new_page()
    page.set_default_timeout(5000)
    yield page
    context.close()
