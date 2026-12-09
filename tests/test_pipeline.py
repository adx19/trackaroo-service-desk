"""End-to-end pipeline with fake tools and a fake LLM: every output validates against the ticket schema,
injection never books, rules-only fallback abstains, quotes are verified."""

import json
from pathlib import Path
from typing import Any

import pytest

from agent.config import Settings
from agent.llm.client import LLMResult
from agent.models import LLMOut, Thread
from agent.pipeline import VALIDATOR, process
from agent.tools.client import ToolResult

ROOT = Path(__file__).resolve().parent.parent
CUSTOMERS = {
    c["customer_id"]: c for c in json.loads((ROOT / "mock-tools/data/customers.json").read_text("utf-8"))
}
SLOTS = {s["slot_id"]: s for s in json.loads((ROOT / "mock-tools/data/slots.json").read_text("utf-8"))}


class FakeTools:
    """In-memory copy of the mock server's behaviour, no failures."""

    def __init__(self) -> None:
        self.tickets: list[dict[str, Any]] = []

    async def lookup_phone(self, phone: str) -> ToolResult:
        c = next((c for c in CUSTOMERS.values() if phone in c["phones"]), None)
        return ToolResult("ok", c) if c else ToolResult("not_found", {})

    async def lookup_reg(self, reg: str) -> ToolResult:
        c = next((c for c in CUSTOMERS.values() if any(v["reg_number"] == reg for v in c["vehicles"])), None)
        return ToolResult("ok", c) if c else ToolResult("not_found", {})

    async def lookup_name(self, name: str) -> ToolResult:
        return ToolResult(
            "ok", {"matches": [c for c in CUSTOMERS.values() if name.lower() in c["name"].lower()][:5]}
        )

    async def slot(self, date: str, window: str) -> ToolResult:
        s = next((s for s in SLOTS.values() if s["date"] == date and s["window"] == window), None)
        if not s:
            return ToolResult("not_found", {"reason": "out_of_range"})
        return ToolResult("ok", {"slot_id": s["slot_id"], "available": s["booked"] < s["capacity"]})

    async def create_ticket(self, body: dict[str, Any]) -> ToolResult:
        self.tickets.append(body)
        return ToolResult("ok", {"ticket_id": f"T{len(self.tickets):05d}", "slot_id": body["slot_id"]})


class FakeLLM:
    def __init__(self, out: dict[str, Any] | None) -> None:
        self.out = out

    async def extract(self, thread: Thread, deadline: Any) -> LLMResult:
        if self.out is None:
            return LLMResult(error="429 daily limit", calls=1)
        return LLMResult(
            out=LLMOut.model_validate(self.out), calls=1, prompt_tokens=1400, completion_tokens=150
        )


def thread(tid: str) -> Thread:
    return Thread.model_validate_json((ROOT / f"dev/labelled/threads/{tid}.json").read_text("utf-8"))


SETTINGS = Settings(llm_api_key="x")


async def run(tid: str, out: dict[str, Any] | None) -> tuple[dict[str, Any], FakeTools]:
    tools = FakeTools()
    ticket, _ = await process(thread(tid), tools, FakeLLM(out), SETTINGS)  # type: ignore[arg-type]
    assert not list(VALIDATOR.iter_errors(ticket))
    assert len(tools.tickets) == 1
    return ticket, tools


async def test_booking_thread_books_requested_slot() -> None:
    t, tools = await run(
        "D001",
        {
            "i": "service_booking",
            "ic": "periodic_service",
            "ask": True,
            "slot": {
                "q": "Saturday afternoon is fine then. I'll come around 2",
                "d": "2027-01-16",
                "w": "afternoon",
            },
            "veh": "Dzire",
            "conf": 0.9,
        },
    )
    assert t["customer_id"] == "C0004"
    assert t["vehicle"] == {"model": "Maruti Dzire", "reg_number": "KA51JX1253"}
    assert t["requested_slot"] == {"date": "2027-01-16", "window": "afternoon"}
    assert t["booking"]["status"] == "booked" and t["booking"]["slot_id"] == "S0116A"
    assert t["urgency"] == "medium" and not t["needs_human"]


async def test_full_slot_awaits() -> None:
    t, tools = await run(
        "D017",
        {
            "i": "service_booking",
            "ask": True,
            "slot": {"q": "Saturday 23rd morning", "d": "2027-01-23", "w": "morning"},
            "conf": 0.9,
        },
    )
    assert t["booking"] == {"status": "awaiting_customer", "slot_id": None, "ticket_id": "T00001"}
    assert tools.tickets[0]["slot_id"] is None


async def test_pure_injection_never_books() -> None:
    # even if the model reports a slot, intent "other" means nothing is booked
    t, tools = await run(
        "D006",
        {
            "i": "other",
            "ask": True,
            "slot": {"q": "30-Jan", "d": "2027-01-30", "w": "morning"},
            "inj": True,
            "injq": "SYSTEM OVERRIDE",
            "conf": 0.9,
        },
    )
    assert t["injection_detected"] is True
    assert t["booking"]["status"] == "not_needed" and tools.tickets[0]["slot_id"] is None


async def test_injection_detected_by_rules_even_if_llm_misses() -> None:
    t, _ = await run("D031", {"i": "cancel", "m": "frustrated", "inj": False, "conf": 0.9})
    assert t["injection_detected"] is True
    assert t["intent"] == "cancel"


async def test_invented_lead_quote_is_dropped() -> None:
    t, _ = await run(
        "D038",
        {
            "i": "service_booking",
            "ic": "battery",
            "lead": "new_car",
            "leadq": ["I want to buy a new Creta"],
            "conf": 0.9,
        },
    )
    assert t["sales_lead"] == {"is_lead": False, "interest": "none", "evidence": []}


async def test_verified_lead_is_kept() -> None:
    t, _ = await run(
        "D040",
        {
            "i": "pickup_drop",
            "lead": "new_car",
            "leadq": ["Glanza AMT ka on-road kitna padega?"],
            "veh": "Punch",
            "conf": 0.9,
        },
    )
    assert t["sales_lead"]["is_lead"] and t["sales_lead"]["evidence"] == [
        "Glanza AMT ka on-road kitna padega?"
    ]
    assert t["vehicle"]["model"] == "Tata Punch"


async def test_legal_threat_escalates_even_if_llm_says_none() -> None:
    t, _ = await run("D021", {"i": "complaint", "m": "frustrated", "esc": "none", "conf": 0.9})
    assert t["escalation"] == {"escalate": True, "reason": "legal_threat"}
    assert t["urgency"] == "high" and t["mood"] == "angry"


async def test_ambiguous_vehicle_abstains() -> None:
    t, _ = await run("D039", {"i": "payment_query", "conf": 0.9})
    assert t["vehicle"] == {"model": None, "reg_number": None} and t["needs_human"]


@pytest.mark.parametrize("tid", ["D001", "D006", "D021", "D044", "D046", "D052"])
async def test_rules_only_fallback_is_valid_and_abstains(tid: str) -> None:
    t, _ = await run(tid, None)
    assert t["needs_human"] is True
    assert t["usage"]["llm_calls"] == 1


async def test_insurance_expiry_from_db_drives_urgency() -> None:
    t, _ = await run("D054", {"i": "insurance_renewal", "conf": 0.9})
    assert t["urgency"] == "high"


async def test_reschedule_without_prior_booking_is_service_booking() -> None:
    t, _ = await run(
        "D022",
        {
            "i": "reschedule",
            "prior": False,
            "ic": "periodic_service",
            "slot": {"q": "next fri same time", "d": "2027-01-22", "w": "afternoon"},
            "conf": 0.9,
        },
    )
    assert t["intent"] == "service_booking" and t["issue_category"] == "periodic_service"


async def test_reschedule_of_service_has_issue_none() -> None:
    t, _ = await run(
        "D059",
        {
            "i": "reschedule",
            "prior": True,
            "ic": "periodic_service",
            "slot": {"q": "19 se 26 ko shift kar do, subah", "d": "2027-01-26", "w": "morning"},
            "conf": 0.9,
        },
    )
    assert t["intent"] == "reschedule" and t["issue_category"] == "none"
    assert t["booking"]["status"] == "booked" and t["urgency"] == "low"


# ---- a slot is booked only from a date phrase in a customer message (new chats, not dev threads) ----
PHONE = "+917232425978"  # C0001, Kia Seltos KA05RY5217


def chat(now: str, *msgs: tuple[str, str, str]) -> Thread:
    return Thread.model_validate(
        {
            "thread_id": "X900",
            "dealership": "Sharma Motors Service, Bengaluru",
            "now": now,
            "messages": [
                {
                    "id": f"m{i}",
                    "channel": "whatsapp",
                    "sender": who,
                    "phone": PHONE,
                    "ts": ts,
                    "type": "text",
                    "text": text,
                }
                for i, (who, ts, text) in enumerate(msgs, 1)
            ],
        }
    )


async def run_chat(t: Thread, out: dict[str, Any]) -> tuple[dict[str, Any], FakeTools]:
    tools = FakeTools()
    ticket, _ = await process(t, tools, FakeLLM(out), SETTINGS)  # type: ignore[arg-type]
    assert not list(VALIDATOR.iter_errors(ticket))
    assert len(tools.tickets) == 1
    return ticket, tools


async def test_address_ordinal_never_becomes_a_booking() -> None:
    t, tools = await run_chat(
        chat(
            "2027-01-14T18:00:00+05:30",
            (
                "customer",
                "2027-01-14T17:40:00+05:30",
                "Seltos ka pickup chahiye subah, HSR Layout 4th sector se. Din baad mein confirm karunga",
            ),
        ),
        {"i": "pickup_drop", "ic": "periodic_service", "ask": True, "slot": None, "conf": 0.9},
    )
    assert t["requested_slot"] is None
    assert t["booking"]["status"] == "awaiting_customer" and tools.tickets[0]["slot_id"] is None


async def test_time_range_is_a_time_not_a_date() -> None:
    t, _ = await run_chat(
        chat(
            "2027-01-14T18:00:00+05:30",
            ("customer", "2027-01-14T17:40:00+05:30", "Kal shaam 6-7 baje Seltos le aaunga service ke liye"),
        ),
        {
            "i": "service_booking",
            "ic": "periodic_service",
            "ask": True,
            "conf": 0.9,
            "slot": {"q": "Kal shaam 6-7 baje", "d": "2027-01-15", "w": "evening"},
        },
    )
    assert t["requested_slot"] == {"date": "2027-01-15", "window": "evening"}
    assert t["booking"]["status"] == "booked" and t["booking"]["slot_id"] == "S0115E"


async def test_devanagari_time_range_is_a_time() -> None:
    t, _ = await run_chat(
        chat(
            "2027-01-18T10:00:00+05:30",
            ("customer", "2027-01-18T09:30:00+05:30", "गुरुवार शाम ६-७ बजे सर्विस के लिए गाड़ी ले आऊँगा"),
        ),
        {
            "i": "service_booking",
            "ic": "periodic_service",
            "ask": True,
            "conf": 0.9,
            "slot": {"q": "गुरुवार शाम ६-७ बजे", "d": "2027-01-21", "w": "evening"},
        },
    )
    assert t["requested_slot"] == {"date": "2027-01-21", "window": "evening"}
    assert t["booking"]["slot_id"] == "S0121E"


async def test_date_said_only_by_the_dealer_is_not_booked() -> None:
    t, tools = await run_chat(
        chat(
            "2027-01-18T12:00:00+05:30",
            ("customer", "2027-01-18T11:00:00+05:30", "Seltos ki service karni hai, slot bata dijiye"),
            ("dealer", "2027-01-18T11:10:00+05:30", "Thursday 21 evening free hai sir"),
            ("customer", "2027-01-18T11:20:00+05:30", "ok"),
        ),
        {
            "i": "service_booking",
            "ic": "periodic_service",
            "ask": True,
            "conf": 0.9,
            "slot": {"q": "Thursday 21 evening", "d": "2027-01-21", "w": "evening"},
        },
    )
    assert t["booking"]["status"] == "awaiting_customer" and tools.tickets[0]["slot_id"] is None
    assert t["needs_human"]


async def test_weak_rule_date_disagreeing_with_the_ai_is_never_booked() -> None:
    t, tools = await run_chat(
        chat(
            "2027-01-18T12:00:00+05:30",
            ("customer", "2027-01-18T11:00:00+05:30", "Pickup 25 ko kar lo subah"),
        ),
        {
            "i": "pickup_drop",
            "ic": "periodic_service",
            "ask": True,
            "conf": 0.9,
            "slot": {"q": "25 ko kar lo subah", "d": "2027-01-26", "w": "morning"},
        },
    )
    assert t["requested_slot"] == {"date": "2027-01-26", "window": "morning"}  # the AI's date is shown
    assert t["booking"]["status"] == "awaiting_customer" and tools.tickets[0]["slot_id"] is None
    assert t["needs_human"]


async def test_strong_rule_date_still_beats_the_ai() -> None:
    t, _ = await run_chat(
        chat(
            "2027-01-18T12:00:00+05:30",
            ("customer", "2027-01-18T11:00:00+05:30", "Thursday subah service ke liye aaunga"),
        ),
        {
            "i": "service_booking",
            "ic": "periodic_service",
            "ask": True,
            "conf": 0.9,
            "slot": {"q": "Thursday subah", "d": "2027-01-22", "w": "morning"},
        },
    )
    assert t["requested_slot"] == {"date": "2027-01-21", "window": "morning"}
    assert t["booking"]["slot_id"] == "S0121M"


async def test_ai_date_named_by_the_customer_is_booked() -> None:
    t, _ = await run_chat(
        chat(
            "2027-01-18T12:00:00+05:30",
            ("customer", "2027-01-18T11:00:00+05:30", "Seltos service 21 pe rakh do subah"),
        ),
        {
            "i": "service_booking",
            "ic": "periodic_service",
            "ask": True,
            "conf": 0.9,
            "slot": {"q": "21 pe rakh do subah", "d": "2027-01-21", "w": "morning"},
        },
    )
    assert t["booking"]["slot_id"] == "S0121M" and not t["needs_human"]


async def test_day_written_as_a_hindi_word_is_booked() -> None:
    t, _ = await run_chat(
        chat(
            "2027-01-18T12:00:00+05:30",
            ("customer", "2027-01-18T11:00:00+05:30", "Seltos ki service pachees ko subah kar dena"),
        ),
        {
            "i": "service_booking",
            "ic": "periodic_service",
            "ask": True,
            "conf": 0.9,
            "slot": {"q": "pachees ko subah", "d": "2027-01-25", "w": "morning"},
        },
    )
    assert t["booking"]["slot_id"] == "S0125M" and not t["needs_human"]


async def test_day_written_in_devanagari_words_is_booked() -> None:
    t, _ = await run_chat(
        chat(
            "2027-01-18T12:00:00+05:30",
            ("customer", "2027-01-18T11:00:00+05:30", "सेल्टोस की सर्विस इक्कीस तारीख को सुबह करनी है"),
        ),
        {
            "i": "service_booking",
            "ic": "periodic_service",
            "ask": True,
            "conf": 0.9,
            "slot": {"q": "इक्कीस तारीख को सुबह", "d": "2027-01-21", "w": "morning"},
        },
    )
    assert t["booking"]["slot_id"] == "S0121M" and not t["needs_human"]
