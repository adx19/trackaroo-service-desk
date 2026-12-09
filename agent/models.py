"""Input thread and LLM extraction models. Ticket output is validated against schema/ticket.schema.json."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Intent = Literal[
    "service_booking", "reschedule", "cancel", "pickup_drop", "complaint",
    "insurance_renewal", "payment_query", "status_query", "other",
]  # fmt: skip
Issue = Literal[
    "periodic_service", "brakes", "ac", "engine", "electrical", "battery", "tyres",
    "body_paint", "noise_vibration", "other", "none",
]  # fmt: skip
Mood = Literal["positive", "neutral", "frustrated", "angry"]
Window = Literal["morning", "afternoon", "evening"]
EscReason = Literal["angry", "legal_threat", "safety_risk", "none"]
Interest = Literal["new_car", "exchange", "accessories", "extended_warranty", "none"]


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    channel: Literal["whatsapp", "sms"]
    sender: Literal["customer", "dealer"]
    phone: str
    ts: datetime
    type: Literal["text", "voice_note_transcript", "forwarded"]
    text: str


class Thread(BaseModel):
    model_config = ConfigDict(extra="forbid")
    thread_id: str
    dealership: str
    now: datetime
    messages: list[Message] = Field(min_length=1)


def iso_or_none(v: str | None) -> str | None:
    if v is None:
        return None
    try:
        datetime.strptime(v, "%Y-%m-%d")
    except (ValueError, TypeError):
        return None
    return v


class SlotOut(BaseModel):
    q: str = ""
    d: str | None = None
    w: Window | None = None

    @field_validator("d")
    @classmethod
    def _iso(cls, v: str | None) -> str | None:
        return iso_or_none(v)

    @field_validator("w", mode="before")
    @classmethod
    def _window(cls, v: object) -> object:
        return v if v in ("morning", "afternoon", "evening") else None


class LLMOut(BaseModel):
    """What the model decides. Unknown keys are ignored; enums are strict (a bad value triggers repair)."""

    i: Intent
    ic: Issue = "none"
    m: Mood = "neutral"
    ask: bool = False
    slot: SlotOut | None = None
    prior: bool = False
    due: str | None = None
    rush: bool = False
    veh: str | None = None
    reg: str | None = None
    name: str | None = None
    esc: EscReason = "none"
    escq: str | None = None
    lead: Interest = "none"
    leadq: list[str] = Field(default_factory=list)
    inj: bool = False
    injq: str | None = None
    conf: float = 0.5

    @field_validator("due")
    @classmethod
    def _due(cls, v: str | None) -> str | None:
        return iso_or_none(v)

    @field_validator("leadq", mode="before")
    @classmethod
    def _list(cls, v: object) -> object:
        if v is None:
            return []
        return [v] if isinstance(v, str) else v
