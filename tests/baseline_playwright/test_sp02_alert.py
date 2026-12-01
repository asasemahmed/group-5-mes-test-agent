"""SP-02 baseline: SEN-015 shows a low-stock warning."""

import pytest
from playwright.sync_api import Error as PlaywrightError

from src.baseline import BusinessAssertion, sp02
from src.claims import counts_for
from src.harness.evidence import check
from src.scenarios import load_scored


def test_clean_mes_passes_and_the_test_was_carried_out(run_script):
    recorder = run_script(sp02.run)
    assert check(load_scored()["SP-02"], "playwright_baseline", recorder).carried_out


def test_def02_fails_with_a_counting_claim(run_script):
    with pytest.raises(BusinessAssertion) as failure:
        run_script(sp02.run, defects={"DEF-02"})
    assert failure.value.claim == {"claim": "low_stock_warning_missing"}
    assert counts_for("DEF-02", failure.value.claim)


def test_broken_inventory_is_a_script_error_not_a_business_failure(run_script):
    with pytest.raises(PlaywrightError):
        run_script(sp02.run, break_inventory=True)
