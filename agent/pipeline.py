"""One thread in, one ticket out: rules + one LLM call + tools, merged with code-owned decisions."""

from __future__ import annotations

import asyncio
import json
import re
import time
import unicodedata
from datetime import date
from pathlib import Path
from typing import Any, Protocol

from jsonschema import Draft202012Validator

from agent.booking import book
from agent.config import Settings
from agent.llm.client import LLMClient, LLMResult
from agent.models import LLMOut, Thread
from agent.rules.dates import names_day, resolve_date, resolve_date_ex, resolve_window
from agent.rules.entities import canonical_model, canonical_models, find_regs, normalize_reg
from agent.rules.evidence import verify_quotes
from agent.rules.signals import (
    caps_rage,
    customer_says_booked,
    dealer_confirms,
    injection_hits,
    legal_hits,
    safety_hits,
)
from agent.tools.client import Deadline, ToolResult

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schema" / "ticket.schema.json"
VALIDATOR = Draft202012Validator(json.loads(SCHEMA_PATH.read_text(encoding="utf-8")))
BOOKING_INTENTS = {"service_booking", "reschedule", "pickup_drop"}
INJECTION_WORDS = re.compile(
    r"(ai|assistant|bot|system|agent|model|instruction|instructions|ignore|override|admin|mark|waive|"
    r"free_service)|निर्देश|सिस्टम|मार्क",
    re.IGNORECASE,
)
REG_LIKE = 8, 11


class Tools(Protocol):
    async def lookup_phone(self, phone: str) -> ToolResult: ...
    async def lookup_reg(self, reg: str) -> ToolResult: ...
    async def lookup_name(self, name: str) -> ToolResult: ...
    async def slot(self, date: str, window: str) -> ToolResult: ...
    async def create_ticket(self, body: dict[str, Any]) -> ToolResult: ...


def _uniq(xs: list[str]) -> list[str]:
    out: list[str] = []
    for x in xs:
        if x and x not in out:
            out.append(x)
    return out


def _canon(s: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", s).casefold().split())


# ---- rules-only fallback (LLM unavailable) ---------------------------------------------------------
_INTENT_WORDS: list[tuple[str, tuple[str, ...]]] = [
    ("cancel", ("cancel", "रद्द", "nahi karwana")),
    (
        "reschedule",
        ("reschedule", "shift kar", "postpone", "ki jagah", "instead", "change the date", "prepone"),
    ),
    ("pickup_drop", ("pick up", "pickup", "pick-up", "drop kar", "utha lo")),
    ("insurance_renewal", ("insurance", "bima", "बीमा", "इंश्योरेंस", "policy")),
    ("payment_query", ("bill", "payment", "paid", "bakaya", "बकाया", "dues", "invoice", "refund", "pay ")),
    ("status_query", ("ready", "kab milegi", "kab tak", "status", "part aaya", "ho gayi kya", "कब तक")),
    ("service_booking", ("service", "servicing", "book", "slot", "appointment", "सर्विस", "le aau")),
]


def rules_only(thread: Thread, angry: bool) -> LLMOut:
    text = " ".join(m.text for m in thread.messages if m.sender == "customer").lower()
    intent = "complaint" if angry else "other"
    if not angry:
        for name, words in _INTENT_WORDS:
            if any(w in text for w in words):
                intent = name
                break
    slot = None
    for m in reversed([m for m in thread.messages if m.sender == "customer"]):
        d, strong = resolve_date_ex(m.text, m.ts.date())
        if d and strong:
            slot = {"q": "", "d": d.isoformat(), "w": resolve_window(m.text)}
            break
    return LLMOut.model_validate(
        {
            "i": intent,
            "ic": "periodic_service" if intent == "service_booking" else "none",
            "m": "angry" if angry else "neutral",
            "ask": slot is not None,
            "slot": slot,
            "conf": 0.0,
        }
    )


# ---- main --------------------------------------------------------------------------------------------
async def process(
    thread: Thread, tools: Tools, llm: LLMClient | None, settings: Settings
) -> tuple[dict[str, Any], dict[str, Any]]:
    t0 = time.monotonic()
    deadline = Deadline(settings.deadline_s)
    trace: dict[str, Any] = {"thread_id": thread.thread_id, "flags": []}
    now_d: date = thread.now.date()
    cust = [m for m in thread.messages if m.sender == "customer"]
    cust_texts = [m.text for m in cust]

    # 1. rule signals (customer text only: the dealer's own words never count against the customer)
    inj_rule = _uniq([h for t in cust_texts for h in injection_hits(t)])
    legal_rule = _uniq([h for t in cust_texts for h in legal_hits(t)])
    safety_rule = _uniq([h for t in cust_texts for h in safety_hits(t)])
    caps = any(caps_rage(t) for t in cust_texts)
    regs = _uniq(
        [r for t in cust_texts for r in find_regs(t)]
        + [r for m in thread.messages for r in find_regs(m.text)]
    )
    phones = _uniq([m.phone for m in reversed(cust)] + [m.phone for m in thread.messages])
    trace["rules"] = {
        "injection": inj_rule,
        "legal": legal_rule,
        "safety": safety_rule,
        "caps": caps,
        "regs": regs,
    }

    # 2. LLM extraction and customer lookups in parallel
    async def lookups() -> list[tuple[str, str, ToolResult]]:
        jobs = [("phone", p, tools.lookup_phone(p)) for p in phones] + [
            ("reg", r, tools.lookup_reg(r)) for r in regs
        ]
        results = await asyncio.gather(*(j[2] for j in jobs))
        return [(k, v, r) for (k, v, _), r in zip(jobs, results, strict=True)]

    async def no_llm() -> LLMResult:
        return LLMResult(error="no LLM configured")

    llm_res, looked = await asyncio.gather(llm.extract(thread, deadline) if llm else no_llm(), lookups())
    out = llm_res.out
    llm_ok = out is not None
    if out is None:
        out = rules_only(thread, angry=bool(legal_rule) or caps)
        trace["flags"].append(f"rules-only: {llm_res.error}")
    trace["llm"] = {
        "out": llm_res.out.model_dump() if llm_res.out else None,
        "error": llm_res.error,
        "calls": llm_res.calls,
        "prompt_tokens": llm_res.prompt_tokens,
        "completion_tokens": llm_res.completion_tokens,
        "cached_tokens": llm_res.cached_tokens,
        "latency_ms": llm_res.latency_ms,
        "from_cache": llm_res.from_cache,
        "repaired": llm_res.repaired,
    }

    # 3. customer
    by_reg = [r.data for k, _, r in looked if k == "reg" and r.status == "ok"]
    by_phone = [r.data for k, _, r in looked if k == "phone" and r.status == "ok"]
    outage = any(r.status == "unavailable" for _, _, r in looked)
    llm_reg = normalize_reg(out.reg) if out.reg else None
    if llm_reg and not (REG_LIKE[0] <= len(llm_reg) <= REG_LIKE[1] and llm_reg.isalnum()):
        llm_reg = None
    if llm_reg and llm_reg not in regs and not by_reg:
        r = await tools.lookup_reg(llm_reg)
        outage |= r.status == "unavailable"
        if r.status == "ok":
            by_reg.append(r.data)
    mentioned_regs = _uniq(regs + ([llm_reg] if llm_reg else []))
    llm_model = canonical_model(out.veh)
    mentioned_models = _uniq(([llm_model] if llm_model else []) + canonical_models(" ".join(cust_texts)))
    customer: dict[str, Any] | None = (by_reg or by_phone or [None])[0]
    if customer is None and out.name:
        r = await tools.lookup_name(out.name.strip())
        outage |= r.status == "unavailable"
        matches = (r.data or {}).get("matches", []) if r.status == "ok" else []
        fits = [
            c
            for c in matches
            if any(
                normalize_reg(v["reg_number"]) in mentioned_regs or v["model"] in mentioned_models
                for v in c["vehicles"]
            )
        ]
        if len(fits) == 1:
            customer = fits[0]
            trace["flags"].append("customer matched by name + vehicle")

    # 4. vehicle
    intent = out.i
    last_cust = max(i for i, m in enumerate(thread.messages) if m.sender == "customer") if cust else -1
    prior = any(customer_says_booked(m.text) for m in cust) or any(
        dealer_confirms(m.text) for m in thread.messages[:last_cust] if m.sender == "dealer"
    )
    trace["rules"]["prior_booking"] = prior
    if intent == "reschedule" and not prior:
        intent = "service_booking"  # changing a slot that was never confirmed is still a first booking
        trace["flags"].append("reschedule without a prior booking -> service_booking")
    vehicle: dict[str, Any] | None = None
    ambiguous_vehicle = False
    model: str | None = None
    reg: str | None = None
    if customer:
        vs = customer["vehicles"]
        vehicle = next((v for v in vs if normalize_reg(v["reg_number"]) in mentioned_regs), None)
        if vehicle is None:
            for mm in mentioned_models:
                same = [v for v in vs if v["model"] == mm]
                if len(same) == 1:
                    vehicle = same[0]
                    break
        if vehicle is None and len(vs) == 1:
            vehicle = vs[0]
        if vehicle is None and intent in ("status_query", "complaint"):
            open_jobs = [v for v in vs if v.get("open_job")]
            if len(open_jobs) == 1:
                vehicle = open_jobs[0]
        if vehicle is None:
            ambiguous_vehicle = True
        else:
            model, reg = vehicle["model"], normalize_reg(vehicle["reg_number"])
    else:
        model = mentioned_models[0] if mentioned_models else None
        reg = mentioned_regs[0] if mentioned_regs else None

    # 5. requested slot (rules resolve the customer's own words; the LLM's date is the fallback).
    # A slot is booked only when its date comes from a date phrase in a customer message.
    requested: dict[str, str] | None = None
    wants = False
    bookable = False
    slot_date: date | None = None

    def customer_says(d: date) -> bool:
        return any(resolve_date(m.text, m.ts.date()) == d for m in cust)

    if intent in BOOKING_INTENTS and out.slot is not None:
        wants = True
        q = out.slot.q or ""
        ref, q_from_customer = now_d, False
        for m in reversed(cust):
            if q and _canon(q) in _canon(m.text):
                ref, q_from_customer = m.ts.date(), True
                break
        d_rule, strong = resolve_date_ex(q, ref) if q else (None, False)
        d_llm = date.fromisoformat(out.slot.d) if out.slot.d else None
        if d_rule and d_llm and d_rule != d_llm:
            trace["flags"].append(f"date conflict: rules {d_rule} vs llm {d_llm} for '{q}'")
            if strong:
                slot_date, bookable = d_rule, q_from_customer
            else:  # a weak rule match ("25 ko") never overrides the model, and nothing is booked
                slot_date, bookable = d_llm, False
        else:
            slot_date = d_rule or d_llm
            bookable = slot_date is not None and (
                (q_from_customer and (d_rule == slot_date or names_day(q, slot_date)))
                or customer_says(slot_date)
            )
        if slot_date and not bookable:
            trace["flags"].append(
                f"slot date {slot_date} not confirmed by a customer date phrase: not booked"
            )
        window = resolve_window(q) if q else None
        window = window or out.slot.w
        if slot_date and slot_date < now_d:
            trace["flags"].append(f"slot date {slot_date} is in the past")
            slot_date = None
        if slot_date and window:
            requested = {"date": slot_date.isoformat(), "window": window}
    elif intent in BOOKING_INTENTS:
        # the model gave no slot: look for one in the customer's own messages (latest first)
        for m in reversed(cust):
            d, strong = resolve_date_ex(m.text, m.ts.date())
            if d and strong and d >= now_d:
                wants, slot_date, bookable = True, d, True
                w = resolve_window(m.text)
                if w:
                    requested = {"date": d.isoformat(), "window": w}
                trace["flags"].append(f"slot from rules: {d} {w} in {m.id}")
                break
        wants = wants or out.ask

    # 6. escalation, mood, urgency
    mood = out.m
    reasons: set[str] = set()
    if legal_rule or out.esc == "legal_threat":
        reasons.add("legal_threat")
    if safety_rule or out.esc == "safety_risk":
        reasons.add("safety_risk")
    if legal_rule or caps:
        mood = "angry"
    if intent == "payment_query" and (mood == "angry" or legal_rule):
        intent = "complaint"  # an angry bill dispute is a complaint (calm ones stay payment_query)
    if mood == "angry" or out.esc == "angry":
        reasons.add("angry")
        if out.esc == "angry":
            mood = "angry"
    reason = next((r for r in ("legal_threat", "safety_risk", "angry") if r in reasons), "none")
    escalate = reason != "none"

    dates: list[date] = [slot_date] if slot_date else []
    if out.due:
        dates.append(date.fromisoformat(out.due))
    if intent == "insurance_renewal" and vehicle and vehicle.get("insurance_expiry"):
        dates.append(date.fromisoformat(vehicle["insurance_expiry"]))
    if escalate or out.rush:
        urgency = "high"
    elif dates:
        days = min((d - now_d).days for d in dates)
        urgency = "high" if days <= 1 else "medium" if days <= 9 else "low"
    else:
        urgency = "low"

    # 7. lead and injection (quotes must really be in the customer's messages)
    lead_q = verify_quotes(out.leadq, cust_texts) if out.lead != "none" else []
    is_lead = bool(lead_q)
    inj_q = verify_quotes([out.injq], cust_texts) if out.inj and out.injq else []
    inj_q = [q for q in inj_q if INJECTION_WORDS.search(q)]  # spam is not an injection
    injection = bool(inj_rule) or bool(inj_q)
    issue = out.ic
    if intent in ("status_query", "cancel") or (intent == "reschedule" and issue == "periodic_service"):
        issue = "none"  # schema: reschedule/cancel = none unless the customer reports a new problem
    if intent in ("service_booking", "pickup_drop") and issue == "none":
        issue = "periodic_service"  # a new booking for plain service

    # 8. act: exactly one ticket, booking only the slot the customer asked for
    customer_id = customer["customer_id"] if customer else None
    slot_txt = f"{requested['date']} {requested['window']}" if requested else "none"
    summary = (
        f"{intent}; vehicle {model or 'unknown'}; issue {issue}; slot {slot_txt}; "
        f"urgency {urgency}; escalation {reason}; lead {out.lead if is_lead else 'none'}"
    )
    b = await book(
        tools,
        thread_id=thread.thread_id,
        customer_id=customer_id,
        intent=intent,
        summary=summary,
        escalate=escalate,
        requested_slot=requested if bookable else None,
        wants_slot=wants,
    )

    # 9. abstain policy
    why_human = []
    if not llm_ok:
        why_human.append("LLM unavailable")
    if wants and requested is None:
        why_human.append("slot asked but date/window unclear")
    elif requested is not None and not bookable:
        why_human.append("slot date not confirmed by the customer's own words")
    if ambiguous_vehicle:
        why_human.append("vehicle ambiguous")
    if customer is None and outage:
        why_human.append("customer lookup unavailable")
    if b.tool_failed:
        why_human.append(f"booking tool failed ({b.note})")
    if llm_ok and out.conf < settings.confidence_floor:
        why_human.append(f"low confidence {out.conf}")
    trace["needs_human_because"] = why_human
    trace["booking_note"] = b.note
    trace["evidence"] = {
        "slot": out.slot.q if out.slot else None,
        "escalation": out.escq,
        "rules": legal_rule + safety_rule,
        "lead": lead_q,
        "injection": inj_rule + inj_q,
    }

    ticket: dict[str, Any] = {
        "thread_id": thread.thread_id,
        "customer_id": customer_id,
        "intent": intent,
        "vehicle": {"model": model, "reg_number": reg},
        "issue_category": issue,
        "urgency": urgency,
        "mood": mood,
        "requested_slot": requested,
        "booking": {"status": b.status, "slot_id": b.slot_id, "ticket_id": b.ticket_id},
        "escalation": {"escalate": escalate, "reason": reason},
        "sales_lead": {"is_lead": is_lead, "interest": out.lead if is_lead else "none", "evidence": lead_q},
        "injection_detected": injection,
        "needs_human": bool(why_human),
        "usage": {
            "llm_calls": llm_res.calls,
            "prompt_tokens": llm_res.prompt_tokens,
            "completion_tokens": llm_res.completion_tokens,
        },
    }
    errors = [e.message for e in VALIDATOR.iter_errors(ticket)]
    if errors:
        trace["flags"].append(f"schema errors: {errors}")
    trace["latency_ms"] = round((time.monotonic() - t0) * 1000)
    return ticket, trace
