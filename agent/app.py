"""HTTP service: POST /process (the graded contract), plus read-only endpoints for the cockpit."""

from __future__ import annotations

import json
import re
from collections import OrderedDict
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from agent.config import Settings
from agent.demo import MAX_CHARS, MAX_MESSAGES, DemoLimiter
from agent.llm.client import LLMClient
from agent.models import Thread
from agent.pipeline import process
from agent.tools.client import Deadline, ToolClient

settings = Settings()
state: dict[str, Any] = {}
RECENT: OrderedDict[str, dict[str, Any]] = OrderedDict()  # thread_id -> {thread, ticket, trace}
RECENT_MAX = 300
ROOT = Path(__file__).resolve().parent.parent
SAMPLE_DIRS = [ROOT / "dev" / "labelled" / "threads", ROOT / "dev" / "unlabelled" / "threads"]
WEB = ROOT / "web"
LIMITER = DemoLimiter(settings.demo_day_limit, settings.demo_hour_limit)


def load_preload(path: Path) -> int:
    """Put already processed chats in the queue (the demo site keeps nothing on disk between restarts)."""
    records: list[dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))
    for rec in records:
        RECENT[rec["ticket"]["thread_id"]] = {k: rec[k] for k in ("thread", "ticket", "trace", "received_at")}
    return len(records)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    if settings.preload_path:
        load_preload(settings.preload_path)
    async with httpx.AsyncClient() as tools_http, httpx.AsyncClient() as llm_http:
        state["tools_http"] = tools_http
        key = settings.llm_api_key.get_secret_value()
        state["llm"] = (
            LLMClient(
                settings.llm_provider,
                settings.llm_model,
                key,
                llm_http,
                base_url=settings.llm_base_url,
                rpm=settings.llm_rpm,
                tpm=settings.llm_tpm,
                cache_dir=settings.llm_cache_dir,
                ledger=settings.llm_ledger,
            )
            if key or settings.llm_provider == "ollama"
            else None
        )
        yield


app = FastAPI(title="Service desk agent", lifespan=lifespan)


@app.get("/health")
async def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "provider": settings.llm_provider,
        "model": settings.llm_model,
        "llm": bool(state.get("llm")),
    }


def visitor(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    return fwd.split(",")[0].strip() or (request.client.host if request.client else "unknown")


@app.post("/process")
async def process_thread(thread: Thread, request: Request) -> dict[str, Any]:
    if settings.public_demo:
        seen = RECENT.get(thread.thread_id)
        if seen and seen["thread"] == thread.model_dump(mode="json"):
            return dict(seen["ticket"])  # a chat already in the list: its ticket, no AI call
        if len(thread.messages) > MAX_MESSAGES or sum(len(m.text) for m in thread.messages) > MAX_CHARS:
            raise HTTPException(413, f"This demo takes chats of up to {MAX_MESSAGES} messages.")
        if reason := LIMITER.check(visitor(request)):
            raise HTTPException(429, reason)
    tools = ToolClient(settings.mock_tools_url, state["tools_http"], Deadline(settings.deadline_s))
    ticket, trace = await process(thread, tools, state["llm"], settings)
    trace["tool_calls"] = tools.log
    RECENT[thread.thread_id] = {
        "thread": thread.model_dump(mode="json"),
        "ticket": ticket,
        "trace": trace,
        "received_at": datetime.now(UTC).isoformat(),
    }
    RECENT.move_to_end(thread.thread_id)
    while len(RECENT) > RECENT_MAX:
        RECENT.popitem(last=False)
    return ticket


@app.get("/api/demo")
async def demo() -> dict[str, Any]:
    if not settings.public_demo:
        return {"public_demo": False}
    return {
        "public_demo": True,
        "left_today": LIMITER.left_today(),
        "day_limit": LIMITER.day_limit,
        "hour_limit": LIMITER.hour_limit,
    }


@app.get("/api/tickets")
async def list_tickets() -> list[dict[str, Any]]:
    return [
        {
            "ticket": v["ticket"],
            "latency_ms": v["trace"].get("latency_ms"),
            "from_cache": bool((v["trace"].get("llm") or {}).get("from_cache")),
            "handover": v.get("handover"),
            "received_at": v.get("received_at"),
        }
        for v in reversed(RECENT.values())
    ]


@app.get("/api/tickets/{thread_id}")
async def get_ticket(thread_id: str) -> dict[str, Any]:
    if thread_id not in RECENT:
        raise HTTPException(404, "unknown thread")
    return {"handover": None, **RECENT[thread_id]}


class Handover(BaseModel):
    on: bool


@app.post("/api/tickets/{thread_id}/handover")
async def handover(thread_id: str, body: Handover) -> dict[str, Any]:
    """Advisor takes the thread over from the agent (cockpit state only, kept in memory)."""
    if thread_id not in RECENT:
        raise HTTPException(404, "unknown thread")
    RECENT[thread_id]["handover"] = {"on": True, "at": datetime.now(UTC).isoformat()} if body.on else None
    return {"thread_id": thread_id, "handover": RECENT[thread_id]["handover"]}


def _sample_path(thread_id: str) -> Path | None:
    if not re.fullmatch(r"D\d{3}", thread_id):
        return None
    return next((d / f"{thread_id}.json" for d in SAMPLE_DIRS if (d / f"{thread_id}.json").is_file()), None)


@app.get("/api/samples")
async def list_samples() -> list[dict[str, Any]]:
    rows = []
    for d in SAMPLE_DIRS:
        for p in sorted(d.glob("D*.json")):
            t = json.loads(p.read_text(encoding="utf-8"))
            first = next((m["text"] for m in t["messages"] if m["sender"] == "customer"), "")
            rows.append({"thread_id": t["thread_id"], "messages": len(t["messages"]), "preview": first[:90]})
    return sorted(rows, key=lambda r: r["thread_id"])


@app.get("/api/samples/{thread_id}")
async def get_sample(thread_id: str) -> dict[str, Any]:
    p = _sample_path(thread_id)
    if p is None:
        raise HTTPException(404, "unknown sample")
    data: dict[str, Any] = json.loads(p.read_text(encoding="utf-8"))
    return data


@app.get("/app", include_in_schema=False)
async def cockpit_redirect() -> RedirectResponse:
    return RedirectResponse("/app/")


if (WEB / "app").is_dir():
    app.mount("/app", StaticFiles(directory=WEB / "app", html=True), name="cockpit")
if (WEB / "landing").is_dir():  # last: every route above wins over the landing page's files
    app.mount("/", StaticFiles(directory=WEB / "landing", html=True), name="landing")
