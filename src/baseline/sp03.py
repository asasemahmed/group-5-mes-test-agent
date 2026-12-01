"""SP-03 baseline: issuing 2 x BELT-010 to the line 3 job must leave exactly 8 in stock."""

from src.baseline import expect_business, open_inventory, read_part_row, submit_issue


def run(page, base_url: str, recorder=None, read_balance: bool = True) -> None:
    message = submit_issue(page, base_url, "WO-2026-0903", "BELT-010", 2)
    if read_balance:
        open_inventory(page, base_url)
        stock = read_part_row(page, "BELT-010", recorder)["stock"]
    expect_business(message.startswith("Issued"), "other", message=f"a valid issue was rejected: {message}")
    if read_balance:
        expect_business(stock == 8, "wrong_balance", observed=stock, message=f"BELT-010 stock is {stock}, expected 8")
