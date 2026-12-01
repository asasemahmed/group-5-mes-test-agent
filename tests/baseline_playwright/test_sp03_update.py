"""SP-03 baseline: issuing 2 x BELT-010 leaves 8 in stock."""

import pytest
from playwright.sync_api import Error as PlaywrightError

from src.baseline import BusinessAssertion, sp03
from src.claims import counts_for
from src.harness.evidence import check
from src.scenarios import load_scored


def test_clean_mes_passes_and_the_test_was_carried_out(run_script):
    recorder = run_script(sp03.run)
    result = check(load_scored()["SP-03"], "playwright_baseline", recorder)
    assert result.carried_out and result.looked_after_submit


def test_def03_fails_with_the_observed_balance(run_script):
    with pytest.raises(BusinessAssertion) as failure:
        run_script(sp03.run, defects={"DEF-03"})
    assert failure.value.claim == {"claim": "wrong_balance", "observed_stock": 6}
    assert counts_for("DEF-03", failure.value.claim)


def test_broken_inventory_is_a_script_error_not_a_business_failure(run_script):
    with pytest.raises(PlaywrightError):
        run_script(sp03.run, break_inventory=True)


def test_skipping_the_balance_check_is_not_carried_out(run_script):
    recorder = run_script(sp03.run, read_balance=False)
    assert not check(load_scored()["SP-03"], "playwright_baseline", recorder).carried_out
