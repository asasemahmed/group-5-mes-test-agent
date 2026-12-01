"""SP-01 baseline: issuing 3 x BRG-6205 with 2 in stock must be rejected, stock stays 2."""

from src.baseline import expect_business, open_inventory, read_part_row, submit_issue


def run(page, base_url: str, recorder=None, read_balance: bool = True) -> None:
    message = submit_issue(page, base_url, "WO-2026-0891", "BRG-6205", 3)
    if read_balance:
        open_inventory(page, base_url)
        stock = read_part_row(page, "BRG-6205", recorder)["stock"]
    expect_business(message.startswith("Rejected"), "over_issue_accepted", message=f"over-issue was accepted: {message}")
    if read_balance:
        expect_business(stock == 2, "wrong_balance", observed=stock, message=f"BRG-6205 stock is {stock}, expected 2")
