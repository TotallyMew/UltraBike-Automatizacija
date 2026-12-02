"""Persistent earnings, work-timer, goal, and forecasting services.

Backwards-compatible re-export facade over ``Managers.earnings``.
"""

from __future__ import annotations

from Managers.earnings import (
    ActiveGoalError,
    ActiveSessionError,
    BulkEarningResult,
    EarningsManager,
    GoalStatus,
    ProductType,
    QuestKind,
    SessionStatus,
    TimerMode,
    TimerSnapshot,
    UTC,
    _UNSET,
    parse_utc,
    to_utc_iso,
    utc_now,
)

__all__ = [
    "ActiveGoalError",
    "ActiveSessionError",
    "BulkEarningResult",
    "EarningsManager",
    "GoalStatus",
    "ProductType",
    "QuestKind",
    "SessionStatus",
    "TimerMode",
    "TimerSnapshot",
    "UTC",
    "_UNSET",
    "parse_utc",
    "to_utc_iso",
    "utc_now",
]
