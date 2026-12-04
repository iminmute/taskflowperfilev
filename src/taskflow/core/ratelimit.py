"""Ограничение частоты попыток входа: скользящее окно в памяти процесса.

Для одного экземпляра приложения этого достаточно. При горизонтальном
масштабировании хранилище нужно вынести в Redis (интерфейс останется тем же).
"""

from __future__ import annotations

import math
import time
from collections import deque


class SlidingWindowRateLimiter:
    def __init__(self, limit: int, window_seconds: float, clock=time.monotonic) -> None:
        self.limit = limit
        self.window = window_seconds
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._calls = 0

    def check(self, key: str) -> int | None:
        """Возвращает None, если лимит не исчерпан, иначе — через сколько
        секунд можно повторить попытку (значение для Retry-After)."""
        now = self._clock()
        hits = self._hits.get(key)
        if not hits:
            return None
        while hits and hits[0] <= now - self.window:
            hits.popleft()
        if len(hits) >= self.limit:
            return max(1, math.ceil(hits[0] + self.window - now))
        return None

    def hit(self, key: str) -> None:
        """Регистрирует попытку."""
        now = self._clock()
        self._calls += 1
        if self._calls % 1000 == 0:
            self._cleanup(now)
        self._hits.setdefault(key, deque()).append(now)

    def reset(self) -> None:
        self._hits.clear()

    def _cleanup(self, now: float) -> None:
        stale = [k for k, v in self._hits.items() if not v or v[-1] <= now - self.window]
        for k in stale:
            del self._hits[k]
