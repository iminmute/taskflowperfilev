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

    def hit(self, key: str) -> int | None:
        """Регистрирует попытку. Возвращает None, если попытка разрешена,
        иначе — через сколько секунд можно повторить (для Retry-After)."""
        now = self._clock()
        self._calls += 1
        if self._calls % 1000 == 0:
            self._cleanup(now)

        hits = self._hits.setdefault(key, deque())
        while hits and hits[0] <= now - self.window:
            hits.popleft()
        if len(hits) >= self.limit:
            return max(1, math.ceil(hits[0] + self.window - now))
        hits.append(now)
        return None

    def reset(self) -> None:
        self._hits.clear()

    def _cleanup(self, now: float) -> None:
        stale = [k for k, v in self._hits.items() if not v or v[-1] <= now - self.window]
        for k in stale:
            del self._hits[k]
