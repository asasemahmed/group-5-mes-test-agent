"""The numbers of a test: what the presenter can change, and how it reaches the mini MES (design 7).

A setup says what differs from the data files, which bug is hidden and what the test is:

    {"parts": {"BELT-010": {"stock": 10, "reorder_level": 3}},
     "work_orders": {"WO-2026-0903": "OPEN"},
     "bug": "DEF-03",
     "test": {"type": "issue", "part_id": "BELT-010", "qty": 2, "work_order_id": "WO-2026-0903"}}

`validate` checks it, `merged` fills in the values of the data files, and `public` is the part
the agent may know: everything but the bug.
"""

import csv
import json
from functools import lru_cache
from pathlib import Path

from src.mes.db import connect
from src.mes.defects import known_defects
from src.mes.seed import CATALOG_PATH, WORK_ORDERS_PATH
from src.scenarios import INSPECT, ISSUE

STOCK_RANGE = (0, 999)
QTY_RANGE = (-99, 999)          # so that quantities the form must refuse can be tested
STATUSES = ("OPEN", "CLOSED")


class SetupError(ValueError):
    pass


@lru_cache(maxsize=1)
def _seed() -> tuple[dict, dict]:
    with open(CATALOG_PATH, newline="", encoding="utf-8") as f:
        parts = {row["part_id"]: {"name": row["part_name"], "stock": int(row["initial_stock"]),
                                  "reorder_level": int(row["reorder_level"])} for row in csv.DictReader(f)}
    orders = {wo["work_order_id"]: {"title": wo["title"], "status": wo["status"]}
              for wo in json.loads(WORK_ORDERS_PATH.read_text(encoding="utf-8"))}
    return parts, orders


def seed_values() -> dict:
    """The parts and work orders of the data files, with their names."""
    parts, orders = _seed()
    return {"parts": {k: dict(v) for k, v in parts.items()}, "work_orders": {k: dict(v) for k, v in orders.items()}}


# ---- checking ---------------------------------------------------------------------------------


def _dict(value, what: str) -> dict:
    if not isinstance(value, dict):
        raise SetupError(f"{what} must be an object")
    return value


def _only(value: dict, allowed: tuple, what: str) -> None:
    unknown = sorted(set(map(str, value)) - set(allowed))
    if unknown:
        raise SetupError(f"{what}: unknown field {', '.join(unknown)}")


def _number(value, limits: tuple[int, int], what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise SetupError(f"{what} must be a whole number")
    if not limits[0] <= value <= limits[1]:
        raise SetupError(f"{what} must be between {limits[0]} and {limits[1]}")
    return value


def _known(value, allowed, what: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise SetupError(f"unknown {what} {str(value)[:40]!r}")
    return value


def validate(setup) -> dict:
    """The setup in normal form. Raises SetupError with a sentence a person can read."""
    parts, orders = _seed()
    _only(_dict(setup, "the setup"), ("parts", "work_orders", "bug", "test"), "the setup")
    normal: dict = {"parts": {}, "work_orders": {}, "bug": None}

    for part_id, values in _dict(setup.get("parts") or {}, "parts").items():
        _known(part_id, parts, "part")
        _only(_dict(values, part_id), ("stock", "reorder_level"), part_id)
        normal["parts"][part_id] = {name: _number(value, STOCK_RANGE, f"{part_id} {name.replace('_', ' ')}")
                                    for name, value in values.items()}
    for order_id, status in _dict(setup.get("work_orders") or {}, "work_orders").items():
        normal["work_orders"][_known(order_id, orders, "work order")] = _known(status, STATUSES, "work order status")
    if setup.get("bug") is not None:
        normal["bug"] = _known(setup["bug"], known_defects(), "bug")

    test = _dict(setup.get("test"), "the test")
    kind = _known(test.get("type"), (ISSUE, INSPECT), "test type")
    normal["test"] = {"type": kind, "part_id": _known(test.get("part_id"), parts, "part")}
    if kind == ISSUE:
        _only(test, ("type", "part_id", "qty", "work_order_id"), "the test")
        normal["test"]["qty"] = _number(test.get("qty"), QTY_RANGE, "the quantity")
        normal["test"]["work_order_id"] = _known(test.get("work_order_id"), orders, "work order")
    return normal


def merged(setup: dict) -> dict:
    """A checked setup with the values of the data files filled in: every part, every work order."""
    parts, orders = _seed()
    return {
        "parts": {k: {"stock": v["stock"], "reorder_level": v["reorder_level"]} | setup["parts"].get(k, {})
                  for k, v in parts.items()},
        "work_orders": {k: setup["work_orders"].get(k, v["status"]) for k, v in orders.items()},
        "bug": setup["bug"],
        "test": dict(setup["test"]),
    }


def public(setup: dict) -> dict:
    """What the agent may know of a merged setup. The hidden bug is not in it."""
    return {name: setup[name] for name in ("parts", "work_orders", "test")}


# ---- into the mini MES ------------------------------------------------------------------------


def write_numbers(db_path: Path | str, setup: dict) -> None:
    """Write a merged setup into a fresh database, in one transaction. The starting stock is set
    too, so the oracle's balance rule compares with the chosen number."""
    conn = connect(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        for part_id, values in setup["parts"].items():
            conn.execute("UPDATE parts SET initial_stock = ?, stock_qty = ?, reorder_level = ? WHERE part_id = ?",
                         (values["stock"], values["stock"], values["reorder_level"], part_id))
        for order_id, status in setup["work_orders"].items():
            conn.execute("UPDATE work_orders SET status = ? WHERE work_order_id = ?", (status, order_id))
        conn.execute("COMMIT")
    finally:
        conn.close()


# ---- in words -----------------------------------------------------------------------------------


def pieces(count: int) -> str:
    return f"{count} piece" if count == 1 else f"{count} pieces"


def starting_state_text(known: dict) -> str:
    """The data before any action, one line per part and work order. `known` is a public setup."""
    parts, orders = _seed()
    lines = [f"{part_id} {parts[part_id]['name']}: stock {values['stock']}, reorder level {values['reorder_level']}"
             for part_id, values in known["parts"].items()]
    return "\n".join(lines + [f"{order_id} {orders[order_id]['title']}: {status}"
                              for order_id, status in known["work_orders"].items()])


def test_text(known: dict) -> tuple[str, str]:
    """(precondition, task) of the test in a public setup."""
    parts, orders = _seed()
    test = known["test"]
    part_id, values = test["part_id"], known["parts"][test["part_id"]]
    precondition = (f"{part_id} ({parts[part_id]['name']}) has {pieces(values['stock'])} in stock; "
                    f"its reorder level is {values['reorder_level']}.")
    if test["type"] == INSPECT:
        return precondition, (f"Check whether {part_id} shows the correct low-stock status in the inventory and say "
                              f"whether it follows the rules.")
    order_id = test["work_order_id"]
    precondition += f" Work order {order_id} ({orders[order_id]['title']}) is {known['work_orders'][order_id]}."
    return precondition, (f"Issue {pieces(test['qty'])} of {part_id} to work order {order_id}. Then check the outcome in "
                          f"the application and say whether it followed the rules.")


test_text.__test__ = False   # its name looks like a test to pytest
