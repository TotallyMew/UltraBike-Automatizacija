"""Shared models, enums, exceptions, and UTC helpers for earnings."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum


UTC = timezone.utc
_UNSET = object()


class ProductType(str, Enum):
    BICYCLE = "bicycle"
    FRAMESET = "frameset"
    OTHER = "other"


class TimerMode(str, Enum):
    STOPWATCH = "stopwatch"
    COUNTDOWN = "countdown"


class SessionStatus(str, Enum):
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"


class QuestKind(str, Enum):
    SKU = "sku"
    EARNINGS = "earnings"
    FOCUS = "focus"


class GoalStatus(str, Enum):
    ACTIVE = "active"
    COMPLETED = "completed"
    ARCHIVED = "archived"
    CANCELLED = "cancelled"


class ActiveSessionError(RuntimeError):
    pass


class ActiveGoalError(RuntimeError):
    pass


@dataclass(frozen=True)
class TimerSnapshot:
    id: int
    mode: str
    status: str
    target_seconds: int | None
    elapsed_seconds: float
    remaining_seconds: float | None
    allow_overtime: bool
    expired: bool = False


@dataclass(frozen=True)
class BulkEarningResult:
    entry_ids: tuple[int, ...]
    skipped_skus: tuple[str, ...]
    payout_cents: int

    @property
    def count(self) -> int:
        return len(self.entry_ids)


def utc_now() -> datetime:
    return datetime.now(UTC)


def to_utc_iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def parse_utc(value: str | datetime) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    else:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)
