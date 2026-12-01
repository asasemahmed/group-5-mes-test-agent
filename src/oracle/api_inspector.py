"""API oracle: reads the mini MES through its read-only REST API."""

import httpx


class ApiInspector:
    def __init__(self, base_url: str, timeout: float = 5.0):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _get(self, path: str):
        response = httpx.get(f"{self.base_url}{path}", timeout=self.timeout)
        response.raise_for_status()
        return response.json()

    def part(self, part_id: str) -> dict:
        """The part record (stock_qty, low_stock, ...)."""
        return self._get(f"/api/parts/{part_id}")
