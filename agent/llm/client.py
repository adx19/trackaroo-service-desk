"""One OpenAI-compatible chat client for Groq, Gemini, OpenRouter and Ollama, with rate limiting,
429 handling (Retry-After within the deadline, daily-limit circuit breaker), JSON repair and a cache."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from pydantic import ValidationError

from agent.llm.prompt import PROMPT_VERSION, REPAIR_SYSTEM, SYSTEM, messages_for
from agent.models import LLMOut, Thread
from agent.tools.client import Deadline

BASE_URLS = {
    "groq": "https://api.groq.com/openai/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "openrouter": "https://openrouter.ai/api/v1",
    "ollama": "http://localhost:11434/v1",
}

# Free-tier limits checked on Wed 9 Dec 2026 (Groq console, AI Studio) and request extras per model.
PROFILES: dict[str, dict[str, Any]] = {
    "openai/gpt-oss-120b": {
        "rpm": 30,
        "tpm": 8000,
        "extra": {"reasoning_effort": "low", "include_reasoning": False},
    },
    "openai/gpt-oss-20b": {
        "rpm": 30,
        "tpm": 8000,
        "extra": {"reasoning_effort": "low", "include_reasoning": False},
    },
    "qwen/qwen3.8-27b": {"rpm": 30, "tpm": 8000, "extra": {"reasoning_effort": "none"}},
    "gemini-3.5-flash-lite": {"rpm": 15, "tpm": 250000, "extra": {"reasoning_effort": "minimal"}},
    "gemini-3.1-flash-lite": {"rpm": 15, "tpm": 250000, "extra": {"reasoning_effort": "none"}},
}
DEFAULT_PROFILE: dict[str, Any] = {"rpm": 10, "tpm": 6000, "extra": {}}
MAX_COMPLETION = 900
SHAPE_LINE = next(line for line in SYSTEM.splitlines() if line.startswith('{"i":'))


@dataclass
class LLMResult:
    out: LLMOut | None = None
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_tokens: int = 0
    error: str | None = None
    raw: str | None = None
    latency_ms: int = 0
    from_cache: bool = False
    repaired: bool = False


class RateLimiter:
    """Sliding 60 s window over requests and tokens."""

    def __init__(self, rpm: int, tpm: int, clock: Callable[[], float] = time.monotonic) -> None:
        self.rpm, self.tpm, self.clock = rpm, tpm, clock
        self.events: deque[tuple[float, int]] = deque()
        self.lock = asyncio.Lock()

    def wait_needed(self, tokens: int) -> float:
        now = self.clock()
        while self.events and now - self.events[0][0] >= 60:
            self.events.popleft()
        used = sum(t for _, t in self.events)
        if len(self.events) < self.rpm and used + tokens <= self.tpm:
            return 0.0
        # wait until enough of the window has expired
        freed, need_tokens = 0, used + tokens - self.tpm
        for i, (t, tok) in enumerate(self.events):
            freed += tok
            if freed >= need_tokens and len(self.events) - (i + 1) < self.rpm:
                return float(max(0.0, 60 - (now - t)) + 0.05)
        return 60.0

    def record(self, tokens: int) -> None:
        self.events.append((self.clock(), tokens))


_DUR = re.compile(r"(?:(\d+)h)?(?:(\d+)m(?!s))?(?:([\d.]+)s)?(?:(\d+)ms)?")


def parse_duration(s: str | None) -> float | None:
    if not s:
        return None
    s = s.strip()
    try:
        return float(s)
    except ValueError:
        pass
    m = _DUR.fullmatch(s)
    if not m or not any(m.groups()):
        return None
    h, mi, sec, ms = m.groups()
    return int(h or 0) * 3600 + int(mi or 0) * 60 + float(sec or 0) + int(ms or 0) / 1000


def retry_after(r: httpx.Response) -> float | None:
    for h in ("retry-after", "x-ratelimit-reset-tokens", "x-ratelimit-reset-requests"):
        v = parse_duration(r.headers.get(h))
        if v is not None:
            return v
    text = r.text
    m = re.search(r"try again in ([\dhms.]+)", text) or re.search(r'"retryDelay":\s*"([\d.]+s)"', text)
    return parse_duration(m.group(1)) if m else None


def is_daily_limit(r: httpx.Response) -> bool:
    return bool(re.search(r"per day|PerDay|\(TPD\)|\(RPD\)", r.text, re.IGNORECASE))


@dataclass
class LLMClient:
    provider: str
    model: str
    api_key: str
    http: httpx.AsyncClient
    base_url: str | None = None
    rpm: int | None = None
    tpm: int | None = None
    cache_dir: Path | None = None
    ledger: Path | None = None
    sleep: Any = asyncio.sleep
    margin_s: float = 15.0
    circuit_open_until: float = 0.0
    limiter: RateLimiter = field(init=False)
    extra: dict[str, Any] = field(init=False)

    def __post_init__(self) -> None:
        prof = PROFILES.get(self.model, DEFAULT_PROFILE)
        self.limiter = RateLimiter(self.rpm or prof["rpm"], self.tpm or prof["tpm"])
        self.extra = dict(prof["extra"])
        self.url = (self.base_url or BASE_URLS[self.provider]).rstrip("/") + "/chat/completions"

    # ---- public -------------------------------------------------------------------------------
    async def extract(self, thread: Thread, deadline: Deadline) -> LLMResult:
        key = hashlib.sha256(f"{PROMPT_VERSION}|{self.model}|{thread.model_dump_json()}".encode()).hexdigest()
        cached = self._cache_get(key)
        if cached is not None:
            res = self._parse(cached, LLMResult(from_cache=True))
            if res.out is not None:
                return res
        res = LLMResult()
        started = time.monotonic()
        raw = await self._chat(messages_for(thread), deadline, res)
        if raw is not None:
            self._parse(raw, res)
            if res.out is None and res.error and res.error.startswith("parse"):
                fix = [
                    {"role": "system", "content": REPAIR_SYSTEM},
                    {"role": "user", "content": f"Shape:\n{SHAPE_LINE}\nError: {res.error}\nJSON:\n{raw}"},
                ]
                raw2 = await self._chat(fix, deadline, res)
                if raw2 is not None:
                    res.error = None
                    self._parse(raw2, res)
                    res.repaired = res.out is not None
                    raw = raw2
            if res.out is not None:
                self._cache_put(key, raw)
        res.latency_ms = round((time.monotonic() - started) * 1000)
        return res

    # ---- internals ----------------------------------------------------------------------------
    def _parse(self, raw: str, res: LLMResult) -> LLMResult:
        res.raw = raw
        try:
            text = raw.strip()
            if text.startswith("```"):
                text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.MULTILINE).strip()
            res.out = LLMOut.model_validate(json.loads(text))
            res.error = None
        except (json.JSONDecodeError, ValidationError) as e:
            res.out = None
            res.error = "parse: " + str(e).replace("\n", " ")[:400]
        return res

    async def _chat(self, messages: list[dict[str, str]], deadline: Deadline, res: LLMResult) -> str | None:
        if time.monotonic() < self.circuit_open_until:
            res.error = "daily limit reached (circuit open)"
            return None
        est = sum(len(m["content"]) for m in messages) // 3 + MAX_COMPLETION // 2
        body: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": 0,
            "max_completion_tokens": MAX_COMPLETION,
            "response_format": {"type": "json_object"},
            **self.extra,
        }
        headers = {"Authorization": f"Bearer {self.api_key}"}
        transient = 0  # connection errors, timeouts and 5xx so far

        def backoff() -> float | None:
            """Pause after a transient failure: 1, 2, 4, 8, 8, 8 s, only inside the deadline."""
            nonlocal transient
            transient += 1
            wait = min(8.0, 2.0 ** (transient - 1))
            if transient > 6 or wait > deadline.remaining() - self.margin_s - 5:
                return None
            return wait

        for _attempt in range(10):
            async with self.limiter.lock:
                wait = self.limiter.wait_needed(est)
                if wait > deadline.remaining() - self.margin_s:
                    res.error = f"rate limiter wait {wait:.0f}s exceeds deadline"
                    return None
                if wait:
                    await self.sleep(wait)
                self.limiter.record(est)
            timeout = max(1.0, min(45.0, deadline.remaining() - self.margin_s))
            try:
                r = await self.http.post(self.url, json=body, headers=headers, timeout=timeout)
            except httpx.TransportError as e:
                res.error = f"transport: {type(e).__name__}"
                if (pause := backoff()) is None:
                    return None
                await self.sleep(pause)
                continue
            res.calls += 1
            if r.status_code == 200:
                data = r.json()
                usage = data.get("usage") or {}
                pt, ct = int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)
                cached = int((usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
                res.prompt_tokens += pt
                res.completion_tokens += ct
                res.cached_tokens += cached
                self._ledger(pt, ct, cached, 200)
                content = data["choices"][0]["message"].get("content")
                if not content:
                    res.error = "empty completion"
                    return None
                return str(content)
            self._ledger(0, 0, 0, r.status_code)
            if r.status_code == 429:
                after = retry_after(r)
                if is_daily_limit(r) and (after is None or after > deadline.remaining() - self.margin_s):
                    self.circuit_open_until = time.monotonic() + (after or 600)
                    res.error = "daily limit reached"
                    return None
                wait = after if after is not None else 5.0
                if wait > deadline.remaining() - self.margin_s:
                    res.error = f"429, retry-after {wait:.0f}s exceeds deadline"
                    return None
                await self.sleep(wait)
                continue
            if r.status_code == 400 and self.extra:
                # the model rejects a reasoning knob: drop the extras and retry once
                body = {k: v for k, v in body.items() if k not in self.extra}
                self.extra = {}
                continue
            if r.status_code >= 500:
                res.error = f"http {r.status_code}"
                if (pause := backoff()) is None:
                    return None
                await self.sleep(pause)
                continue
            res.error = f"http {r.status_code}: {r.text[:300]}"
            return None
        res.error = res.error or "llm retries exhausted"
        return None

    def _cache_get(self, key: str) -> str | None:
        if not self.cache_dir:
            return None
        p = self.cache_dir / f"{key}.json"
        if p.exists():
            return str(json.loads(p.read_text(encoding="utf-8"))["raw"])
        return None

    def _cache_put(self, key: str, raw: str) -> None:
        if not self.cache_dir:
            return
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        (self.cache_dir / f"{key}.json").write_text(json.dumps({"raw": raw}), encoding="utf-8")

    def _ledger(self, pt: int, ct: int, cached: int, status: int) -> None:
        if not self.ledger:
            return
        rec = {
            "ts": datetime.now(UTC).isoformat(),
            "model": self.model,
            "prompt": pt,
            "completion": ct,
            "cached": cached,
            "status": status,
        }
        with self.ledger.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")
