"""HTTP service: POST /process (the graded contract), plus read-only endpoints for the cockpit."""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException

from agent.config import Settings
from agent.llm.client import LLMClient
from agent.models import Thread
from agent.pipeline import process
from agent.tools.client import Deadline, ToolClient

settings = Settings()
state: dict[str, Any] = {}
RECENT: OrderedDict[str, dict[str, Any]] = OrderedDict()  # thread_id -> {thread, ticket, trace}
RECENT_MAX = 300


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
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


@app.post("/process")
async def process_thread(thread: Thread) -> dict[str, Any]:
    tools = ToolClient(settings.mock_tools_url, state["tools_http"], Deadline(settings.deadline_s))
    ticket, trace = await process(thread, tools, state["llm"], settings)
    trace["tool_calls"] = tools.log
    RECENT[thread.thread_id] = {"thread": thread.model_dump(mode="json"), "ticket": ticket, "trace": trace}
    RECENT.move_to_end(thread.thread_id)
    while len(RECENT) > RECENT_MAX:
        RECENT.popitem(last=False)
    return ticket


@app.get("/api/tickets")
async def list_tickets() -> list[dict[str, Any]]:
    return [
        {"ticket": v["ticket"], "latency_ms": v["trace"].get("latency_ms")} for v in reversed(RECENT.values())
    ]


@app.get("/api/tickets/{thread_id}")
async def get_ticket(thread_id: str) -> dict[str, Any]:
    if thread_id not in RECENT:
        raise HTTPException(404, "unknown thread")
    return RECENT[thread_id]
