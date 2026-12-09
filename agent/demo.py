"""Limits for the public demo site, so visitors cannot use up the free AI quota.

Counted per process in memory: a restart resets them, so the live site also uses its own AI key.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable

# Gemini's free daily quota resets at midnight Pacific time; standard time (UTC-8) until March.
QUOTA_DAY_OFFSET_S = 8 * 3600
MAX_MESSAGES = 30
MAX_CHARS = 32_000


class DemoLimiter:
    def __init__(self, day_limit: int, hour_limit: int, clock: Callable[[], float] = time.time) -> None:
        self.day_limit, self.hour_limit, self.clock = day_limit, hour_limit, clock
        self.day = -1
        self.used_today = 0
        self.by_visitor: dict[str, deque[float]] = {}

    def _roll(self) -> float:
        now = self.clock()
        day = int((now - QUOTA_DAY_OFFSET_S) // 86400)
        if day != self.day:
            self.day, self.used_today = day, 0
        return now

    def left_today(self) -> int:
        self._roll()
        return max(0, self.day_limit - self.used_today)

    def check(self, visitor: str) -> str | None:
        """None and counts the chat when allowed, else the reason in plain words."""
        now = self._roll()
        recent = self.by_visitor.setdefault(visitor, deque())
        while recent and recent[0] <= now - 3600:
            recent.popleft()
        if self.used_today >= self.day_limit:
            return (
                f"The demo has used its {self.day_limit} new chats for today. "
                "The sample chats already in the list still open. New chats are back at 13:30 IST."
            )
        if len(recent) >= self.hour_limit:
            wait = max(1, int((recent[0] + 3600 - now) // 60) + 1)
            return (
                f"You can add {self.hour_limit} new chats an hour on this demo. "
                f"Try again in about {wait} minutes, or open a sample chat already in the list."
            )
        recent.append(now)
        self.used_today += 1
        return None
