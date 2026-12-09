"""Public demo mode (the live site only): preloaded chats, a repeat sample costs no AI call, and new chats
are limited per day and per visitor. Off by default, so docker compose and the graders are unaffected."""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import agent.app as app_mod
from agent.app import RECENT, app, load_preload
from agent.demo import DemoLimiter

ROOT = Path(__file__).resolve().parent.parent


def sample(tid: str = "D001") -> dict[str, Any]:
    data: dict[str, Any] = json.loads((ROOT / f"dev/labelled/threads/{tid}.json").read_text("utf-8"))
    return data


class Calls:
    def __init__(self) -> None:
        self.n = 0

    async def __call__(
        self, thread: Any, tools: Any, llm: Any, settings: Any
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        self.n += 1
        return {"thread_id": thread.thread_id, "intent": "other"}, {"latency_ms": 5, "llm": {}}


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> Iterator[Calls]:
    c = Calls()
    monkeypatch.setattr(app_mod, "process", c)
    RECENT.clear()
    yield c
    RECENT.clear()


def demo_on(monkeypatch: pytest.MonkeyPatch, day: int = 20, hour: int = 3) -> None:
    monkeypatch.setattr(app_mod.settings, "public_demo", True)
    monkeypatch.setattr(app_mod, "LIMITER", DemoLimiter(day, hour))


def other(tid: str) -> dict[str, Any]:
    return {**sample(), "thread_id": tid}


def post(c: TestClient, body: dict[str, Any], ip: str = "203.0.113.5") -> Any:
    return c.post("/process", json=body, headers={"X-Forwarded-For": f"{ip}, 10.0.0.1"})


def test_limits_are_off_by_default(calls: Calls) -> None:
    with TestClient(app) as c:
        for i in range(5):
            assert post(c, other(f"X{i:03d}")).status_code == 200
        assert c.get("/api/demo").json()["public_demo"] is False
    assert calls.n == 5


def test_three_new_chats_per_visitor_per_hour(calls: Calls, monkeypatch: pytest.MonkeyPatch) -> None:
    demo_on(monkeypatch)
    with TestClient(app) as c:
        for i in range(3):
            assert post(c, other(f"X{i:03d}")).status_code == 200
        r = post(c, other("X100"))
        assert r.status_code == 429 and "hour" in r.json()["detail"]
        assert post(c, other("X101"), ip="198.51.100.7").status_code == 200  # another visitor
    assert calls.n == 4


def test_twenty_new_chats_per_day_in_total(calls: Calls, monkeypatch: pytest.MonkeyPatch) -> None:
    demo_on(monkeypatch, day=4, hour=100)
    with TestClient(app) as c:
        for i in range(4):
            assert post(c, other(f"X{i:03d}"), ip=f"198.51.100.{i}").status_code == 200
        r = post(c, other("X200"), ip="198.51.100.99")
        assert r.status_code == 429 and "today" in r.json()["detail"]
        assert c.get("/api/demo").json() == {
            "public_demo": True,
            "left_today": 0,
            "day_limit": 4,
            "hour_limit": 100,
        }


def test_a_chat_already_in_the_list_opens_its_ticket_without_ai(
    calls: Calls, monkeypatch: pytest.MonkeyPatch
) -> None:
    demo_on(monkeypatch, day=1)
    with TestClient(app) as c:
        first = post(c, sample()).json()
        for _ in range(5):
            assert post(c, sample()).json() == first
        changed = sample()
        changed["messages"][0]["text"] += " plus a change"
        assert post(c, changed).status_code == 429  # same id, different chat: a new chat
    assert calls.n == 1


def test_oversized_chats_are_refused(calls: Calls, monkeypatch: pytest.MonkeyPatch) -> None:
    demo_on(monkeypatch)
    big = sample()
    big["messages"] = big["messages"] * 40
    with TestClient(app) as c:
        assert post(c, big).status_code == 413
    assert calls.n == 0


def test_the_day_resets_at_the_gemini_quota_reset() -> None:
    now = [1_765_267_200.0]  # 2025-12-09 08:00 UTC, a reset moment (midnight Pacific standard time)
    lim = DemoLimiter(1, 10, clock=lambda: now[0])
    now[0] -= 60
    assert lim.check("a") is None
    assert lim.check("b") is not None
    now[0] += 120  # past 08:00 UTC: a new quota day
    assert lim.check("b") is None


def test_preload_fills_the_queue(tmp_path: Path) -> None:
    RECENT.clear()
    rec = {
        "thread": sample(),
        "ticket": {"thread_id": "D001"},
        "trace": {},
        "received_at": "2026-12-09T11:00:00+00:00",
    }
    p = tmp_path / "preload.json"
    p.write_text(json.dumps([rec]), encoding="utf-8")
    assert load_preload(p) == 1
    assert RECENT["D001"]["ticket"] == {"thread_id": "D001"}
    RECENT.clear()
