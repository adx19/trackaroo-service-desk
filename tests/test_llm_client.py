"""LLM client: JSON repair, 429 with Retry-After inside or outside the deadline, daily-limit circuit."""

import json
from pathlib import Path
from typing import Any

import httpx
import respx

from agent.llm.client import LLMClient, RateLimiter, parse_duration
from agent.models import Thread
from agent.tools.client import Deadline

ROOT = Path(__file__).resolve().parent.parent
URL = "https://api.groq.com/openai/v1/chat/completions"
GOOD = {"i": "service_booking", "ic": "periodic_service", "m": "neutral", "conf": 0.9}


def thread() -> Thread:
    return Thread.model_validate_json((ROOT / "dev/labelled/threads/D001.json").read_text("utf-8"))


def completion(content: str, pt: int = 1000, ct: int = 100, cached: int = 0) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": content}}],
            "usage": {
                "prompt_tokens": pt,
                "completion_tokens": ct,
                "prompt_tokens_details": {"cached_tokens": cached},
            },
        },
    )


class Sleeps:
    def __init__(self) -> None:
        self.calls: list[float] = []

    async def __call__(self, s: float) -> None:
        self.calls.append(s)


def client(http: httpx.AsyncClient, **kw: Any) -> tuple[LLMClient, Sleeps]:
    sleeps = Sleeps()
    return LLMClient("groq", "openai/gpt-oss-120b", "k", http, sleep=sleeps, **kw), sleeps


@respx.mock
async def test_good_json_one_call_with_usage() -> None:
    respx.post(URL).mock(return_value=completion(json.dumps(GOOD), cached=512))
    async with httpx.AsyncClient() as http:
        llm, _ = client(http)
        res = await llm.extract(thread(), Deadline(100))
    assert res.out is not None and res.out.i == "service_booking"
    assert (res.calls, res.prompt_tokens, res.completion_tokens, res.cached_tokens) == (1, 1000, 100, 512)


@respx.mock
async def test_bad_json_is_repaired_with_a_second_call() -> None:
    route = respx.post(URL).mock(
        side_effect=[completion('{"i": "booking_please"}'), completion(json.dumps(GOOD))]
    )
    async with httpx.AsyncClient() as http:
        llm, _ = client(http)
        res = await llm.extract(thread(), Deadline(100))
    assert res.out is not None and res.repaired and res.calls == 2
    assert "booking_please" in json.loads(route.calls[1].request.content)["messages"][1]["content"]


@respx.mock
async def test_429_short_retry_after_is_honoured() -> None:
    respx.post(URL).mock(
        side_effect=[
            httpx.Response(429, headers={"retry-after": "3"}, text="rate limit"),
            completion(json.dumps(GOOD)),
        ]
    )
    async with httpx.AsyncClient() as http:
        llm, sleeps = client(http)
        res = await llm.extract(thread(), Deadline(100))
    assert res.out is not None and 3.0 in sleeps.calls


@respx.mock
async def test_429_longer_than_deadline_degrades_without_waiting() -> None:
    respx.post(URL).mock(return_value=httpx.Response(429, headers={"retry-after": "90"}, text="rate limit"))
    async with httpx.AsyncClient() as http:
        llm, sleeps = client(http)
        res = await llm.extract(thread(), Deadline(60))
    assert res.out is None and "exceeds deadline" in (res.error or "")
    assert 90 not in sleeps.calls


@respx.mock
async def test_daily_limit_opens_circuit_for_later_threads() -> None:
    body = "Rate limit reached on tokens per day (TPD): Limit 200000. Please try again in 7m12.5s."
    route = respx.post(URL).mock(return_value=httpx.Response(429, text=body))
    async with httpx.AsyncClient() as http:
        llm, _ = client(http)
        first = await llm.extract(thread(), Deadline(100))
        second = await llm.extract(thread(), Deadline(100))
    assert first.error == "daily limit reached"
    assert second.error and "circuit open" in second.error and second.calls == 0
    assert route.call_count == 1


@respx.mock
async def test_cache_hit_reports_zero_calls(tmp_path: Path) -> None:
    respx.post(URL).mock(return_value=completion(json.dumps(GOOD)))
    async with httpx.AsyncClient() as http:
        llm, _ = client(http, cache_dir=tmp_path)
        await llm.extract(thread(), Deadline(100))
        res = await llm.extract(thread(), Deadline(100))
    assert res.from_cache and res.calls == 0 and res.out is not None


def test_limiter_waits_when_tokens_per_minute_are_used_up() -> None:
    t = [0.0]
    lim = RateLimiter(rpm=30, tpm=8000, clock=lambda: t[0])
    lim.record(5000)
    t[0] = 10.0
    assert lim.wait_needed(2000) == 0.0
    lim.record(2000)
    wait = lim.wait_needed(2000)
    assert 49 < wait <= 51  # the first 5000 tokens leave the window at t=60


def test_parse_duration() -> None:
    assert parse_duration("7m12.5s") == 432.5
    assert parse_duration("34s") == 34
    assert parse_duration("2") == 2
    assert parse_duration("120ms") == 0.12
    assert parse_duration("soon") is None


@respx.mock
async def test_connection_errors_are_retried_with_growing_pauses() -> None:
    connect = httpx.ConnectError("blip")
    respx.post(URL).mock(
        side_effect=[
            connect,
            connect,
            connect,
            connect,
            httpx.ReadTimeout("slow"),
            completion(json.dumps(GOOD)),
        ]
    )
    async with httpx.AsyncClient() as http:
        llm, sleeps = client(http, rpm=1000, tpm=10**7)  # no rate-limit pauses here
        res = await llm.extract(thread(), Deadline(110))
    assert res.out is not None and res.calls == 1
    assert len(sleeps.calls) == 5 and sleeps.calls == sorted(sleeps.calls) and sleeps.calls[0] > 0


@respx.mock
async def test_server_errors_back_off_like_connection_errors() -> None:
    respx.post(URL).mock(side_effect=[httpx.Response(503), httpx.Response(503), completion(json.dumps(GOOD))])
    async with httpx.AsyncClient() as http:
        llm, sleeps = client(http, rpm=1000, tpm=10**7)  # no rate-limit pauses here
        res = await llm.extract(thread(), Deadline(110))
    assert res.out is not None and sleeps.calls[1] > sleeps.calls[0]


@respx.mock
async def test_endless_connection_errors_stop_inside_the_deadline() -> None:
    respx.post(URL).mock(side_effect=httpx.ConnectError("down"))
    async with httpx.AsyncClient() as http:
        llm, sleeps = client(http, rpm=1000, tpm=10**7)  # no rate-limit pauses here
        res = await llm.extract(thread(), Deadline(110))
    assert res.out is None and "ConnectError" in (res.error or "")
    assert sum(sleeps.calls) < 110 - 15


@respx.mock
async def test_no_retry_pause_when_the_deadline_is_nearly_gone() -> None:
    respx.post(URL).mock(side_effect=httpx.ConnectError("down"))
    async with httpx.AsyncClient() as http:
        llm, sleeps = client(http, rpm=1000, tpm=10**7)  # no rate-limit pauses here
        res = await llm.extract(thread(), Deadline(18))
    assert res.out is None and sleeps.calls == []
