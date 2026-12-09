"""Booking flow: book only the asked slot; full/closed -> awaiting_customer; always exactly one ticket."""

from dataclasses import dataclass, field
from typing import Any

from agent.booking import book
from agent.tools.client import ToolResult


@dataclass
class FakeTools:
    slot_result: ToolResult | None = None
    create_results: list[ToolResult] = field(default_factory=list)
    created: list[dict[str, Any]] = field(default_factory=list)
    slot_calls: list[tuple[str, str]] = field(default_factory=list)

    async def slot(self, date: str, window: str) -> ToolResult:
        self.slot_calls.append((date, window))
        assert self.slot_result is not None
        return self.slot_result

    async def create_ticket(self, body: dict[str, Any]) -> ToolResult:
        self.created.append(body)
        return self.create_results.pop(0)


def ok_ticket(tid: str = "T00001", slot: str | None = None) -> ToolResult:
    return ToolResult("ok", {"ticket_id": tid, "slot_id": slot, "status": "booked" if slot else "open"})


ARGS = {
    "thread_id": "D001",
    "customer_id": "C0004",
    "intent": "service_booking",
    "summary": "s",
    "escalate": False,
}


async def test_free_slot_is_booked() -> None:
    t = FakeTools(ToolResult("ok", {"slot_id": "S0116A", "available": True}), [ok_ticket(slot="S0116A")])
    b = await book(t, requested_slot={"date": "2027-01-16", "window": "afternoon"}, **ARGS)
    assert b.status == "booked" and b.slot_id == "S0116A" and b.ticket_id == "T00001"
    assert t.created[0]["slot_id"] == "S0116A"


async def test_full_slot_waits_and_never_books_another() -> None:
    t = FakeTools(ToolResult("ok", {"slot_id": "S0116M", "available": False}), [ok_ticket()])
    b = await book(t, requested_slot={"date": "2027-01-16", "window": "morning"}, **ARGS)
    assert b.status == "awaiting_customer" and b.slot_id is None and b.ticket_id == "T00001"
    assert len(t.created) == 1 and t.created[0]["slot_id"] is None
    assert t.slot_calls == [("2027-01-16", "morning")]


async def test_sunday_404_waits_with_slotless_ticket() -> None:
    t = FakeTools(ToolResult("not_found", {"reason": "closed_sunday"}), [ok_ticket()])
    b = await book(t, requested_slot={"date": "2027-01-17", "window": "morning"}, **ARGS)
    assert b.status == "awaiting_customer" and b.slot_id is None
    assert t.created[0]["slot_id"] is None


async def test_409_on_create_falls_back_to_slotless_ticket() -> None:
    t = FakeTools(
        ToolResult("ok", {"slot_id": "S0123M", "available": True}),
        [ToolResult("conflict", {"error": "slot_full"}), ok_ticket()],
    )
    b = await book(t, requested_slot={"date": "2027-01-23", "window": "morning"}, **ARGS)
    assert b.status == "awaiting_customer" and b.slot_id is None and b.ticket_id == "T00001"
    assert [c["slot_id"] for c in t.created] == ["S0123M", None]


async def test_no_slot_requested_still_creates_one_ticket() -> None:
    t = FakeTools(None, [ok_ticket()])
    b = await book(t, requested_slot=None, wants_slot=False, **ARGS)
    assert b.status == "not_needed" and b.ticket_id == "T00001"
    assert len(t.created) == 1


async def test_unclear_slot_awaits_without_checking_availability() -> None:
    t = FakeTools(None, [ok_ticket()])
    b = await book(t, requested_slot=None, wants_slot=True, **ARGS)
    assert b.status == "awaiting_customer" and t.slot_calls == []


async def test_slot_tool_outage_does_not_book_and_flags() -> None:
    t = FakeTools(ToolResult("unavailable"), [ok_ticket()])
    b = await book(t, requested_slot={"date": "2027-01-16", "window": "afternoon"}, **ARGS)
    assert b.status == "awaiting_customer" and b.tool_failed


async def test_create_outage_reports_no_ticket_and_flags() -> None:
    t = FakeTools(ToolResult("ok", {"slot_id": "S0116A", "available": True}), [ToolResult("unavailable")])
    b = await book(t, requested_slot={"date": "2027-01-16", "window": "afternoon"}, **ARGS)
    assert b.ticket_id is None and b.tool_failed
    assert b.status == "awaiting_customer" and b.slot_id is None


async def test_closed_day_skips_availability_call() -> None:
    t = FakeTools(None, [ok_ticket()])
    b = await book(t, requested_slot={"date": "2027-01-17", "window": "morning"}, **ARGS)
    assert b.status == "awaiting_customer" and t.slot_calls == [] and b.note == "closed_or_out_of_range"
