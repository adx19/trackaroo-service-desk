"""Tool client: retries on 503/timeouts inside the deadline, idempotency, 404/409 handling."""

import hashlib

import httpx
import respx

from agent.tools.client import Deadline, ToolClient, idempotency_key

BASE = "http://tools.test"


class FakeClock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t

    async def sleep(self, s: float) -> None:
        self.t += s


def make_client(http: httpx.AsyncClient, budget: float = 100.0) -> tuple[ToolClient, FakeClock]:
    clock = FakeClock()
    client = ToolClient(BASE, http, Deadline(budget, clock=clock), sleep=clock.sleep, rng=lambda: 0.5)
    return client, clock


def test_idempotency_key_is_deterministic_per_thread() -> None:
    assert idempotency_key("D001") == idempotency_key("D001")
    assert idempotency_key("D001") != idempotency_key("D002")
    assert idempotency_key("D001") == hashlib.sha256(b"trackaroo:D001").hexdigest()


@respx.mock
async def test_retries_503_then_succeeds() -> None:
    route = respx.get(f"{BASE}/slot_availability").mock(
        side_effect=[
            httpx.Response(503, json={"error": "service_unavailable"}),
            httpx.Response(503, json={"error": "service_unavailable"}),
            httpx.Response(200, json={"slot_id": "S0114M", "available": True}),
        ]
    )
    async with httpx.AsyncClient() as http:
        client, clock = make_client(http)
        res = await client.slot("2027-01-14", "morning")
    assert res.status == "ok"
    assert res.data["slot_id"] == "S0114M"
    assert res.attempts == 3
    assert route.call_count == 3
    assert clock.t > 0  # backed off between attempts


@respx.mock
async def test_retries_timeout_then_succeeds() -> None:
    respx.get(f"{BASE}/customer_lookup").mock(
        side_effect=[httpx.ReadTimeout("slow"), httpx.Response(200, json={"customer_id": "C0001"})]
    )
    async with httpx.AsyncClient() as http:
        client, _ = make_client(http)
        res = await client.lookup_phone("+917232425978")
    assert res.status == "ok"
    assert res.data["customer_id"] == "C0001"


@respx.mock
async def test_phone_plus_is_url_encoded() -> None:
    route = respx.get(f"{BASE}/customer_lookup").mock(return_value=httpx.Response(200, json={}))
    async with httpx.AsyncClient() as http:
        client, _ = make_client(http)
        await client.lookup_phone("+917232425978")
    assert "%2B917232425978" in str(route.calls[0].request.url)


@respx.mock
async def test_gives_up_when_deadline_runs_out() -> None:
    route = respx.get(f"{BASE}/slot_availability").mock(return_value=httpx.Response(503, json={}))
    async with httpx.AsyncClient() as http:
        client, clock = make_client(http, budget=6.0)
        res = await client.slot("2027-01-14", "morning")
    assert res.status == "unavailable"
    assert route.call_count >= 2
    assert clock.t <= 6.0


@respx.mock
async def test_404_is_not_retried() -> None:
    route = respx.get(f"{BASE}/slot_availability").mock(
        return_value=httpx.Response(404, json={"error": "no_slots", "reason": "closed_sunday"})
    )
    async with httpx.AsyncClient() as http:
        client, _ = make_client(http)
        res = await client.slot("2027-01-17", "morning")
    assert res.status == "not_found"
    assert res.data["reason"] == "closed_sunday"
    assert route.call_count == 1


@respx.mock
async def test_create_ticket_reuses_one_key_across_retries() -> None:
    route = respx.post(f"{BASE}/create_ticket").mock(
        side_effect=[
            httpx.Response(503, json={"reason": "failed_after_commit"}),
            httpx.Response(200, json={"ticket_id": "T00001", "slot_id": None, "idempotent_replay": True}),
        ]
    )
    async with httpx.AsyncClient() as http:
        client, _ = make_client(http)
        res = await client.create_ticket({"thread_id": "D010", "slot_id": None})
    assert res.status == "ok"
    keys = {c.request.headers["Idempotency-Key"] for c in route.calls}
    assert keys == {idempotency_key("D010")}


@respx.mock
async def test_create_ticket_409_is_conflict_not_retried() -> None:
    route = respx.post(f"{BASE}/create_ticket").mock(
        return_value=httpx.Response(409, json={"error": "slot_full"})
    )
    async with httpx.AsyncClient() as http:
        client, _ = make_client(http)
        res = await client.create_ticket({"thread_id": "D017", "slot_id": "S0123M"})
    assert res.status == "conflict"
    assert route.call_count == 1


@respx.mock
async def test_client_logs_every_call_for_the_cockpit() -> None:
    respx.get(f"{BASE}/customer_lookup").mock(
        side_effect=[httpx.Response(503, json={}), httpx.Response(404, json={"error": "not_found"})]
    )
    async with httpx.AsyncClient() as http:
        client, _ = make_client(http)
        await client.lookup_reg("KA01AB1234")
    assert [c["status"] for c in client.log] == [503, 404]
    assert all(not c["path"].startswith("/admin") for c in client.log)
