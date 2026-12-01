import httpx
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
def make_mes(tmp_path):
    """Start mini MES instances for a test; all are stopped afterwards."""
    started = []

    def make(defects=(), name="run"):
        mes = MesInstance(tmp_path / f"{name}-{len(started)}", run_id=f"{name}-{len(started)}", defects=defects).start()
        started.append(mes)
        return mes

    yield make
    for mes in started:
        mes.stop()


def issue(mes, part_id, qty, work_order_id):
    """Submit the issue form the way a browser would (plain HTTP, no model)."""
    response = httpx.post(f"{mes.base_url}/issue", data={"work_order_id": work_order_id, "part_id": part_id, "qty": str(qty)},
                          follow_redirects=True)
    response.raise_for_status()
    return {"work_order_id": work_order_id, "part_id": part_id, "qty": str(qty)}
