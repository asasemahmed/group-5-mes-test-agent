import pytest
from playwright.sync_api import sync_playwright

from src.harness.evidence import EvidenceRecorder
from src.harness.mes_instance import MesInstance


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        yield browser
        browser.close()


@pytest.fixture
def run_script(browser, tmp_path):
    """Run a baseline script against a fresh mini MES; returns the recorder."""

    def run(script, defects=(), break_inventory=False, **kwargs):
        with MesInstance(tmp_path / f"mes-{len(list(tmp_path.iterdir()))}", run_id="baseline-test", defects=defects) as mes:
            context = browser.new_context(viewport={"width": 1280, "height": 800})
            page = context.new_page()
            page.set_default_timeout(3000)
            if break_inventory:
                page.route("**/inventory", lambda route: route.fulfill(status=500, body="Internal Server Error"))
            recorder = EvidenceRecorder().attach(page)
            try:
                script(page, mes.base_url, recorder, **kwargs)
            finally:
                context.close()
            return recorder

    return run
