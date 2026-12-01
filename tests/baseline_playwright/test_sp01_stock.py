"""SP-01 baseline: issuing 3 x BRG-6205 with 2 in stock is rejected."""

import pytest
from playwright.sync_api import Error as PlaywrightError

from src.baseline import BusinessAssertion, sp01
from src.claims import counts_for
from src.harness.evidence import check
from src.scenarios import load_scored


def test_clean_mes_passes_and_the_test_was_carried_out(run_script):
    recorder = run_script(sp01.run)
    assert check(load_scored()["SP-01"], "playwright_baseline", recorder).carried_out


def test_def01_fails_with_a_counting_claim(run_script):
    with pytest.raises(BusinessAssertion) as failure:
        run_script(sp01.run, defects={"DEF-01"})
    assert failure.value.claim == {"claim": "over_issue_accepted"}
    assert counts_for("DEF-01", failure.value.claim)


def test_broken_inventory_is_a_script_error_not_a_business_failure(run_script):
    with pytest.raises(PlaywrightError):
        run_script(sp01.run, break_inventory=True)
