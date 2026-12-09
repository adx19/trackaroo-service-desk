"""Against the real mock tools (docker compose up mock-tools): a ticket saved before a 503 is replayed,
never duplicated. Skipped when the mock tools are not running. Never calls /admin/* except to read."""

import uuid

import httpx
import pytest

from agent.tools.client import Deadline, ToolClient

BASE = "http://localhost:8081"


def tools_up() -> bool:
    try:
        return httpx.get(f"{BASE}/health", timeout=2).status_code == 200
    except httpx.HTTPError:
        return False


pytestmark = [pytest.mark.integration, pytest.mark.skipif(not tools_up(), reason="mock tools not running")]


async def test_saved_then_503_is_replayed_not_duplicated() -> None:
    thread_id = f"IT-{uuid.uuid4().hex[:8]}"
    first = {"n": 0}

    async def force_fail_once(request: httpx.Request) -> None:
        if request.url.path == "/create_ticket" and first["n"] == 0:
            request.headers["X-Test-Force-Fail"] = "after"
            first["n"] += 1

    async with httpx.AsyncClient(event_hooks={"request": [force_fail_once]}) as http:
        client = ToolClient(BASE, http, Deadline(60))
        body = {"thread_id": thread_id, "customer_id": None, "intent": "other", "slot_id": None,
                "summary": "integration test", "escalate": False}  # fmt: skip
        res = await client.create_ticket(body)
    assert res.status == "ok"
    assert [c["status"] for c in client.log if c["path"] == "/create_ticket"][0] == 503
    tickets = httpx.get(f"{BASE}/admin/tickets", timeout=10).json()["tickets"]
    assert len([t for t in tickets if t["thread_id"] == thread_id]) == 1
