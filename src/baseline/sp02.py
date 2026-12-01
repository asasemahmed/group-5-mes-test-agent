"""SP-02 baseline: SEN-015 (3 in stock, reorder level 4) must show the low-stock warning."""

from src.baseline import expect_business, open_inventory, read_part_row


def run(page, base_url: str, recorder=None, read_balance: bool = True) -> None:
    open_inventory(page, base_url)
    row = read_part_row(page, "SEN-015", recorder)
    expect_business(row["low_stock_badge"], "low_stock_warning_missing", message="SEN-015 shows no low-stock warning")
