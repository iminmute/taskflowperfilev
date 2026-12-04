"""Модульные тесты чистой логики: статусы, сортировка, rate limit, LIKE-экранирование."""

from __future__ import annotations

import itertools

import pytest

from taskflow.core.errors import ValidationFailed
from taskflow.core.ratelimit import SlidingWindowRateLimiter
from taskflow.services.query import escape_like
from taskflow.services.tasks import parse_sort
from taskflow.services.workflow import ALLOWED_TRANSITIONS, can_transition

STATUSES = ["todo", "in_progress", "done", "cancelled"]
ALLOWED = {
    ("todo", "in_progress"),
    ("todo", "cancelled"),
    ("in_progress", "todo"),
    ("in_progress", "done"),
    ("in_progress", "cancelled"),
    ("done", "in_progress"),
    ("cancelled", "todo"),
}


@pytest.mark.parametrize("current,target", list(itertools.product(STATUSES, STATUSES)))
def test_status_transitions_matrix(current, target):
    expected = current == target or (current, target) in ALLOWED
    assert can_transition(current, target) is expected


def test_transition_table_matches_spec():
    table = {(a, b) for a, targets in ALLOWED_TRANSITIONS.items() for b in targets}
    assert table == ALLOWED


def test_unknown_status_has_no_transitions():
    assert can_transition("archived", "todo") is False


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_rate_limiter_blocks_after_limit_and_recovers():
    clock = FakeClock()
    limiter = SlidingWindowRateLimiter(limit=5, window_seconds=60, clock=clock)
    for _ in range(5):
        assert limiter.check("ip|a") is None
        limiter.hit("ip|a")
    assert limiter.check("ip|a") == 60
    clock.now += 45
    assert limiter.check("ip|a") == 15
    assert limiter.check("ip|b") is None  # другой ключ не затронут
    clock.now += 15
    assert limiter.check("ip|a") is None


def test_rate_limiter_cleanup_and_reset():
    clock = FakeClock()
    limiter = SlidingWindowRateLimiter(limit=1, window_seconds=10, clock=clock)
    for i in range(999):
        limiter.hit(f"k{i}")
    clock.now += 11
    limiter.hit("trigger")  # 1000-й вызов запускает очистку устаревших ключей
    assert set(limiter._hits) == {"trigger"}
    limiter.reset()
    assert limiter.check("trigger") is None


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("100%", "100\\%"),
        ("a_b", "a\\_b"),
        ("c:\\path", "c:\\\\path"),
        ("'; DROP TABLE tasks;--", "'; DROP TABLE tasks;--"),
    ],
)
def test_escape_like(raw, expected):
    assert escape_like(raw) == expected


def test_parse_sort():
    assert parse_sort(None) == [("created_at", True)]
    assert parse_sort("-priority,created_at") == [("priority", True), ("created_at", False)]
    assert parse_sort("+title") == [("title", False)]
    with pytest.raises(ValidationFailed) as exc:
        parse_sort("password")
    assert exc.value.details[0]["field"] == "sort"
