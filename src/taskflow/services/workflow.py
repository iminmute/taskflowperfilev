"""Жизненный цикл статуса задачи (чистая логика без БД)."""

from __future__ import annotations

ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "todo": frozenset({"in_progress", "cancelled"}),
    "in_progress": frozenset({"todo", "done", "cancelled"}),
    "done": frozenset({"in_progress"}),  # повторное открытие
    "cancelled": frozenset({"todo"}),
}

PRIORITY_RANK: dict[str, int] = {"low": 1, "medium": 2, "high": 3, "critical": 4}


def can_transition(current: str, target: str) -> bool:
    """Переход в тот же статус не считается переходом и разрешён (no-op)."""
    return current == target or target in ALLOWED_TRANSITIONS.get(current, frozenset())
