"""Book only the slot the customer asked for, and always leave exactly one ticket per thread."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Literal, Protocol

from agent.rules.dates import in_service_range
from agent.tools.client import ToolResult


class BookingTools(Protocol):
    async def slot(self, date: str, window: str) -> ToolResult: ...
    async def create_ticket(self, body: dict[str, Any]) -> ToolResult: ...


@dataclass
class Booking:
    status: Literal["booked", "awaiting_customer", "not_needed"]
    slot_id: str | None = None
    ticket_id: str | None = None
    tool_failed: bool = False
    note: str = ""


async def book(
    tools: BookingTools,
    *,
    thread_id: str,
    customer_id: str | None,
    intent: str,
    summary: str,
    escalate: bool,
    requested_slot: dict[str, str] | None,
    wants_slot: bool | None = None,
) -> Booking:
    """requested_slot = complete date+window the customer finally asked for (or None).
    wants_slot = the customer asked for a slot even if it is incomplete (defaults to requested_slot given)."""
    wants = requested_slot is not None if wants_slot is None else wants_slot
    body: dict[str, Any] = {
        "thread_id": thread_id,
        "customer_id": customer_id,
        "intent": intent,
        "slot_id": None,
        "summary": summary,
        "escalate": escalate,
    }
    status: Literal["booked", "awaiting_customer", "not_needed"] = (
        "awaiting_customer" if wants else "not_needed"
    )
    failed, note = False, ""

    if requested_slot is not None and not in_service_range(date.fromisoformat(requested_slot["date"])):
        note = "closed_or_out_of_range"  # Sunday or outside the slot calendar: nothing to check
    elif requested_slot is not None:
        avail = await tools.slot(requested_slot["date"], requested_slot["window"])
        if avail.status == "ok" and avail.data and avail.data.get("available"):
            res = await tools.create_ticket({**body, "slot_id": avail.data["slot_id"]})
            if res.status == "ok":
                return Booking("booked", res.data.get("slot_id"), res.data.get("ticket_id"))
            if res.status == "unavailable":
                # Unknown whether it was saved; the same key on a later retry would replay it.
                return Booking("awaiting_customer", None, None, True, "create_ticket unavailable")
            note = "slot_full" if res.status == "conflict" else f"create_ticket {res.status}"
        elif avail.status == "unavailable":
            failed, note = True, "slot_availability unavailable"
        elif avail.status == "not_found":
            note = str((avail.data or {}).get("reason", "no_slots"))
        else:
            note = "slot_full"

    res = await tools.create_ticket(body)
    if res.status == "ok":
        return Booking(status, None, res.data.get("ticket_id"), failed, note)
    return Booking(status, None, None, True, note or f"create_ticket {res.status}")
