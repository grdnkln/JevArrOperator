"""Shared HTTP helpers for Sonarr and Radarr."""

from __future__ import annotations

from typing import Any

import requests


class ArrError(RuntimeError):
    pass


class ArrClient:
    def __init__(self, base: str, api_key: str, name: str):
        self.base = (base or "").rstrip("/")
        self.api_key = api_key or ""
        self.name = name
        self.session = requests.Session()
        if self.api_key:
            self.session.headers["X-Api-Key"] = self.api_key

    @property
    def configured(self) -> bool:
        return bool(self.base and self.api_key)

    def url(self, path: str) -> str:
        return f"{self.base}/api/v3/{path.lstrip('/')}"

    def get(self, path: str, timeout: int = 60, **params: Any) -> Any:
        if not self.configured:
            raise ArrError(f"{self.name} is not configured")
        response = self.session.get(self.url(path), params=params, timeout=timeout)
        if not response.ok:
            raise ArrError(f"{self.name} GET {path}: {response.status_code} {response.text[:400]}")
        return response.json() if response.content else None

    def post(self, path: str, body: Any, timeout: int = 60) -> Any:
        if not self.configured:
            raise ArrError(f"{self.name} is not configured")
        response = self.session.post(self.url(path), json=body, timeout=timeout)
        if not response.ok:
            raise ArrError(f"{self.name} POST {path}: {response.status_code} {response.text[:400]}")
        return response.json() if response.content else None

    def delete(self, path: str, timeout: int = 60, **params: Any) -> Any:
        if not self.configured:
            raise ArrError(f"{self.name} is not configured")
        response = self.session.delete(self.url(path), params=params, timeout=timeout)
        if response.status_code == 404:
            return None
        if not response.ok:
            raise ArrError(f"{self.name} DELETE {path}: {response.status_code} {response.text[:400]}")
        return response.json() if response.content else None

    def ping(self) -> dict:
        data = self.get("system/status", timeout=15)
        return {
            "ok": True,
            "app": data.get("appName") or self.name,
            "version": data.get("version"),
        }

    def queue_page(self, page: int, page_size: int = 200, **extra: Any) -> dict:
        params = {"page": page, "pageSize": page_size, **extra}
        return self.get("queue", timeout=60, **params)

    def queue_all(self, **extra: Any) -> list[dict]:
        records: list[dict] = []
        page = 1
        while True:
            payload = self.queue_page(page, **extra) or {}
            batch = payload.get("records") or []
            records.extend(batch)
            total = int(payload.get("totalRecords") or 0)
            if not batch or len(records) >= total or page > 50:
                break
            page += 1
        return records

    def wait_command(self, command_id: int, timeout_s: int = 900, interval: float = 2.0) -> dict:
        import time

        deadline = time.time() + timeout_s
        last = {}
        while time.time() < deadline:
            last = self.get(f"command/{command_id}", timeout=30) or {}
            status = (last.get("status") or "").lower()
            if status in {"completed", "failed", "aborted", "cancelled"}:
                return last
            time.sleep(interval)
        raise ArrError(f"{self.name} command {command_id} still running")
