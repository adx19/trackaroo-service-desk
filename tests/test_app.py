"""Cockpit endpoints: queue, ticket detail, handover, sample threads and the static /app page."""

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from agent.app import RECENT, app


def entry(tid: str, **ticket: Any) -> dict[str, Any]:
    t = {"thread_id": tid, "intent": "service_booking", "needs_human": False, **ticket}
    trace = {"latency_ms": 1200, "llm": {"from_cache": False}}
    return {"thread": {"thread_id": tid, "messages": []}, "ticket": t, "trace": trace, "received_at": "x"}


@pytest.fixture
def client() -> Iterator[TestClient]:
    RECENT.clear()
    with TestClient(app) as c:
        yield c
    RECENT.clear()


def test_queue_lists_newest_first_with_handover_state(client: TestClient) -> None:
    RECENT["D001"] = entry("D001")
    RECENT["D002"] = entry("D002")
    rows = client.get("/api/tickets").json()
    assert [r["ticket"]["thread_id"] for r in rows] == ["D002", "D001"]
    assert rows[0]["latency_ms"] == 1200
    assert rows[0]["handover"] is None
    assert rows[0]["from_cache"] is False


def test_handover_sets_and_clears(client: TestClient) -> None:
    RECENT["D001"] = entry("D001")
    r = client.post("/api/tickets/D001/handover", json={"on": True})
    assert r.status_code == 200
    assert r.json()["handover"]["on"] is True
    assert client.get("/api/tickets").json()[0]["handover"]["on"] is True
    r = client.post("/api/tickets/D001/handover", json={"on": False})
    assert client.get("/api/tickets/D001").json()["handover"] is None


def test_handover_unknown_thread_is_404(client: TestClient) -> None:
    assert client.post("/api/tickets/NOPE/handover", json={"on": True}).status_code == 404


def test_samples_list_and_fetch(client: TestClient) -> None:
    rows = client.get("/api/samples").json()
    ids = [r["thread_id"] for r in rows]
    assert "D044" in ids and "D100" in ids
    assert all(r["preview"] for r in rows)
    t = client.get("/api/samples/D044").json()
    assert t["thread_id"] == "D044" and t["messages"]
    assert client.get("/api/samples/../../etc").status_code == 404
    assert client.get("/api/samples/D999").status_code == 404


def test_cockpit_page_is_served(client: TestClient) -> None:
    r = client.get("/app/")
    assert r.status_code == 200
    assert "<main" in r.text
    assert client.get("/app").status_code in (200, 307)


def test_landing_page_is_served_at_root(client: TestClient) -> None:
    r = client.get("/")
    assert r.status_code == 200
    assert "AutoConnect" in r.text
    assert client.get("/health").json()["status"] == "ok"  # routes still win over the static mount
