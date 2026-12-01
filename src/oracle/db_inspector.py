"""Database oracle: reads the true state straight from the run's SQLite file, read-only."""

import sqlite3
from pathlib import Path


class DbInspector:
    def __init__(self, db_path: Path | str):
        self.db_path = Path(db_path)

    def _connect(self) -> sqlite3.Connection:
        if not self.db_path.is_file():
            raise FileNotFoundError(f"no database at {self.db_path}")
        # mode=ro: any write through this connection fails.
        conn = sqlite3.connect(f"{self.db_path.resolve().as_uri()}?mode=ro", uri=True, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def _rows(self, sql: str, args=()) -> list[dict]:
        conn = self._connect()
        try:
            return [dict(row) for row in conn.execute(sql, args)]
        finally:
            conn.close()

    def parts(self) -> list[dict]:
        return self._rows("SELECT part_id, initial_stock, stock_qty, reorder_level FROM parts ORDER BY part_id")

    def issue_requests(self) -> list[dict]:
        return self._rows("SELECT id, part_id, work_order_id, qty, accepted FROM issue_requests ORDER BY id")

    def movements(self) -> list[dict]:
        return self._rows("SELECT id, request_id, part_id, work_order_id, qty, movement_type FROM stock_movements ORDER BY id")

    def stock_of(self, part_id: str) -> int | None:
        rows = self._rows("SELECT stock_qty FROM parts WHERE part_id = ?", (part_id,))
        return rows[0]["stock_qty"] if rows else None
