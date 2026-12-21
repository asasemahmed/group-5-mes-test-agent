"""What the business rules expect from a test, computed with the reference model of src/main.py.

The rules exist once, in Python: the page asks the server for this (design 7.3).
"""

from src.main import Inventory, SparePart
from src.scenarios import ISSUE, Action, Scenario
from src.workspace.setup import public, seed_values, test_text


def reference(setup: dict) -> Inventory:
    """The reference inventory with the numbers of a merged setup."""
    return Inventory({part_id: SparePart(part_id, part_id, values["stock"], values["reorder_level"], "", "")
                      for part_id, values in setup["parts"].items()})


def rules_accept(inventory: Inventory, work_orders: dict, part_id: str, work_order_id: str, qty: int | None) -> bool:
    """Would the rules accept this issue? An accepted one lowers the reference stock (R1, R2)."""
    return (part_id in inventory.parts and work_orders.get(work_order_id) == "OPEN" and qty is not None
            and inventory.issue(part_id, qty))


def expected(setup: dict) -> dict:
    """{"accepted": bool or None, "stock": int, "warning": bool} for the test of a merged setup."""
    test, inventory = setup["test"], reference(setup)
    accepted = None
    if test["type"] == ISSUE:
        accepted = rules_accept(inventory, setup["work_orders"], test["part_id"], test["work_order_id"], test["qty"])
    part = inventory.parts[test["part_id"]]
    return {"accepted": accepted, "stock": part.stock, "warning": part.low_stock}


def scenario_for(setup: dict) -> Scenario:
    """The test as a scenario, so that the existing evidence check and oracle can judge it."""
    test, outcome = setup["test"], expected(setup)
    precondition, task = test_text(public(setup))
    if test["type"] == ISSUE:
        wanted = {"issue_accepted": outcome["accepted"], "stock_after": outcome["stock"]}
    else:
        wanted = {"low_stock_warning": outcome["warning"]}
    return Scenario(id="LIVE", name=seed_values()["parts"][test["part_id"]]["name"], precondition=precondition,
                    instruction=task, defect_id=setup["bug"] or "", action=Action(**test), expected=wanted)
