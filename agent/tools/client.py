"""Client for the dealership tool server, which is slow and fails ~15% of calls with 503."""

from __future__ import annotations

import asyncio
import hashlib
import random
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx

Status = Literal["ok", "not_found", "conflict", "bad", "unavailable"]


def idempotency_key(thread_id: str) -> str:
    """One key per thread, so a retry after a saved-then-503 replays the same ticket."""
    return hashlib.sha256(f"trackaroo:{thread_id}".encode()).hexdigest()


class Deadline:
    def __init__(self, seconds: float, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._end = clock() + seconds

    def remaining(self) -> float:
        return max(0.0, self._end - self._clock())


@dataclass
class ToolResult:
    status: Status
    data: Any = None
    http_status: int | None = None
    attempts: int = 0


@dataclass
class ToolClient:
    base_url: str
    http: httpx.AsyncClient
    deadline: Deadline
    call_timeout: float = 8.0
    base_backoff: float = 0.3
    max_backoff: float = 4.0
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
    rng: Callable[[], float] = random.random
    log: list[dict[str, Any]] = field(default_factory=list)

    async def lookup_phone(self, phone: str) -> ToolResult:
        return await self._call("GET", "/customer_lookup", params={"phone": phone})

    async def lookup_reg(self, reg: str) -> ToolResult:
        return await self._call("GET", "/customer_lookup", params={"reg_number": reg})

    async def lookup_name(self, name: str) -> ToolResult:
        return await self._call("GET", "/customer_lookup", params={"name": name})

    async def slot(self, date: str, window: str) -> ToolResult:
        return await self._call("GET", "/slot_availability", params={"date": date, "window": window})

    async def create_ticket(self, body: dict[str, Any]) -> ToolResult:
        headers = {"Idempotency-Key": idempotency_key(str(body["thread_id"]))}
        return await self._call("POST", "/create_ticket", json=body, headers=headers)

    async def _call(self, method: str, path: str, **kwargs: Any) -> ToolResult:
        url = self.base_url.rstrip("/") + path
        attempt = 0
        while True:
            attempt += 1
            remaining = self.deadline.remaining()
            if remaining <= 0.5:
                return ToolResult("unavailable", attempts=attempt - 1)
            started = time.monotonic()
            try:
                r = await self.http.request(method, url, timeout=min(self.call_timeout, remaining), **kwargs)
                status: int | str = r.status_code
            except httpx.TransportError as e:  # timeouts, connection errors
                r, status = None, type(e).__name__
            self.log.append(
                {
                    "method": method,
                    "path": path,
                    "status": status,
                    "attempt": attempt,
                    "ms": round((time.monotonic() - started) * 1000),
                }
            )
            if r is not None and r.status_code < 500:
                return self._result(r, attempt)
            # 5xx or transport error: back off (full jitter) and retry if the deadline allows
            backoff = self.rng() * min(self.max_backoff, self.base_backoff * 2 ** (attempt - 1))
            if self.deadline.remaining() - backoff <= 0.5:
                return ToolResult("unavailable", attempts=attempt)
            await self.sleep(backoff)

    @staticmethod
    def _result(r: httpx.Response, attempt: int) -> ToolResult:
        try:
            data = r.json()
        except ValueError:
            data = None
        kind: Status
        if r.status_code == 200:
            kind = "ok"
        elif r.status_code == 404:
            kind = "not_found"
        elif r.status_code == 409:
            kind = "conflict"
        else:
            kind = "bad"
        return ToolResult(kind, data, r.status_code, attempt)
