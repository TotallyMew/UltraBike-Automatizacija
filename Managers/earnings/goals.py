"""Earnings goals CRUD, adjustments, customization, and completion/forecasting."""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from typing import Any

from Managers.earnings.models import (
    ActiveGoalError,
    GoalStatus,
    _UNSET,
    parse_utc,
    to_utc_iso,
    utc_now,
)


class EarningsGoalsMixin:
    """Manage earnings goals, audited adjustments, progress, and forecasts."""

    GOAL_TITLE_MAX_LENGTH = 120
    GOAL_IMAGE_MAX_BYTES = 4 * 1024 * 1024

    def active_goal(self) -> dict[str, Any] | None:
        row = self.db.conn.execute(
            "SELECT * FROM earning_goals WHERE status='active' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return dict(row) if row else None

    def create_goal(
        self,
        target_cents: int,
        deadline_date: str | date | None = None,
        *,
        title: str | None = None,
        image_data: bytes | bytearray | memoryview | None = None,
        replace_status: str | GoalStatus | None = None,
        now: datetime | None = None,
    ) -> int:
        target_cents = int(target_cents)
        if target_cents <= 0:
            raise ValueError("Goal amount must be greater than zero")
        active = self.active_goal()
        if active:
            if replace_status is None:
                raise ActiveGoalError("An earnings goal is already active")
            status = GoalStatus(replace_status).value
            if status not in (GoalStatus.ARCHIVED.value, GoalStatus.CANCELLED.value):
                raise ValueError("Active goals can only be archived or cancelled")
            self.close_goal(int(active["id"]), status=status, now=now)
        deadline = self._deadline(deadline_date)
        title = self._goal_title(title)
        image_data = self._goal_image_data(image_data)
        stamp = to_utc_iso(now or utc_now())
        cursor = self.db.conn.execute(
            """
            INSERT INTO earning_goals
                (title, image_data, target_cents, started_at, deadline_date,
                 status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 'active', ?, ?)
            """,
            (title, image_data, target_cents, stamp, deadline, stamp, stamp),
        )
        self.db.conn.commit()
        return int(cursor.lastrowid)

    def update_goal(
        self,
        goal_id: int,
        target_cents: int,
        deadline_date: str | date | None,
        *,
        title: str | None | object = _UNSET,
        image_data: bytes | bytearray | memoryview | None | object = _UNSET,
        now: datetime | None = None,
    ) -> None:
        row = self.db.conn.execute(
            "SELECT status, title, image_data FROM earning_goals WHERE id=?", (goal_id,)
        ).fetchone()
        if row is None or row["status"] != GoalStatus.ACTIVE.value:
            raise ValueError("Only the active goal can be edited")
        target_cents = int(target_cents)
        if target_cents <= 0:
            raise ValueError("Goal amount must be greater than zero")
        title = row["title"] if title is _UNSET else self._goal_title(title)
        image_data = (
            row["image_data"]
            if image_data is _UNSET
            else self._goal_image_data(image_data)
        )
        self.db.conn.execute(
            """
            UPDATE earning_goals
            SET title=?, image_data=?, target_cents=?, deadline_date=?, updated_at=?
            WHERE id=?
            """,
            (
                title,
                image_data,
                target_cents,
                self._deadline(deadline_date),
                to_utc_iso(now or utc_now()),
                goal_id,
            ),
        )
        self.db.conn.commit()
        self.complete_goal_if_reached(now=now)

    def add_goal_adjustment(
        self,
        goal_id: int,
        amount_cents: int,
        note: str | None = None,
        *,
        now: datetime | None = None,
    ) -> int:
        """Add audited goal progress without creating an earnings entry."""

        amount_cents = int(amount_cents)
        if amount_cents <= 0:
            raise ValueError("Goal adjustment must be greater than zero")
        note = " ".join(str(note or "").split()) or None
        stamp = to_utc_iso(now or utc_now())
        with self.db.write_lock, self.db.conn:
            goal = self.db.conn.execute(
                "SELECT status FROM earning_goals WHERE id=?", (int(goal_id),)
            ).fetchone()
            if goal is None or goal["status"] != GoalStatus.ACTIVE.value:
                raise ValueError("Only the active goal can receive an adjustment")
            cursor = self.db.conn.execute(
                """
                INSERT INTO earning_goal_adjustments
                    (goal_id, amount_cents, note, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (int(goal_id), amount_cents, note, stamp),
            )
            adjustment_id = int(cursor.lastrowid)
        self.complete_goal_if_reached(now=now)
        return adjustment_id

    def add_goal_adjustment_to_total(
        self,
        goal_id: int,
        total_cents: int,
        note: str | None = None,
        *,
        now: datetime | None = None,
    ) -> tuple[int, int]:
        """Set a higher displayed goal total by recording only its difference.

        The adjustment remains auditable and does not create or alter an earnings
        entry. Returns ``(adjustment_id, difference_cents)``.
        """

        goal = self._goal(int(goal_id))
        if goal is None or goal["status"] != GoalStatus.ACTIVE.value:
            raise ValueError("Only the active goal can receive an adjustment")
        total_cents = int(total_cents)
        current_cents = int(self.goal_progress(int(goal_id), now=now)["earned_cents"])
        difference_cents = total_cents - current_cents
        if difference_cents <= 0:
            raise ValueError("New goal progress must be greater than current progress")
        adjustment_id = self.add_goal_adjustment(
            int(goal_id),
            difference_cents,
            note,
            now=now,
        )
        return adjustment_id, difference_cents

    def list_goal_adjustments(self, goal_id: int) -> list[dict[str, Any]]:
        return [
            dict(row)
            for row in self.db.conn.execute(
                """
                SELECT id, goal_id, amount_cents, note, created_at
                FROM earning_goal_adjustments
                WHERE goal_id=?
                ORDER BY created_at DESC, id DESC
                """,
                (int(goal_id),),
            ).fetchall()
        ]

    def close_goal(self, goal_id: int, *, status: str | GoalStatus, now: datetime | None = None) -> None:
        status_value = GoalStatus(status).value
        if status_value not in (GoalStatus.ARCHIVED.value, GoalStatus.CANCELLED.value):
            raise ValueError("Invalid goal close status")
        progress = self.goal_progress(goal_id, now=now)
        stamp = to_utc_iso(now or utc_now())
        self.db.conn.execute(
            """
            UPDATE earning_goals
            SET status=?, completed_at=?, final_earned_cents=?, final_product_count=?,
                final_tracked_seconds=?, updated_at=?
            WHERE id=? AND status='active'
            """,
            (
                status_value, stamp, progress["earned_cents"], progress["product_count"],
                progress["tracked_seconds"], stamp, goal_id,
            ),
        )
        self.db.conn.commit()

    def complete_goal_if_reached(self, now: datetime | None = None) -> bool:
        completed = self._complete_goal_if_reached(now=now)
        if completed:
            self.db.conn.commit()
        return completed

    def _complete_goal_if_reached(self, now: datetime | None = None) -> bool:
        """Update goal state without committing an enclosing entry transaction."""
        goal = self.active_goal()
        if not goal:
            return False
        progress = self.goal_progress(int(goal["id"]), now=now)
        if progress["earned_cents"] < int(goal["target_cents"]):
            return False
        stamp = to_utc_iso(now or utc_now())
        self.db.conn.execute(
            """
            UPDATE earning_goals
            SET status='completed', completed_at=?, final_earned_cents=?,
                final_product_count=?, final_tracked_seconds=?, updated_at=?
            WHERE id=? AND status='active'
            """,
            (
                stamp, progress["earned_cents"], progress["product_count"],
                progress["tracked_seconds"], stamp, goal["id"],
            ),
        )
        return True

    def goal_progress(self, goal_id: int, now: datetime | None = None) -> dict[str, Any]:
        row = self.db.conn.execute("SELECT * FROM earning_goals WHERE id=?", (goal_id,)).fetchone()
        if row is None:
            raise ValueError("Unknown earnings goal")
        adjustment_row = self.db.conn.execute(
            "SELECT COALESCE(SUM(amount_cents), 0) FROM earning_goal_adjustments WHERE goal_id=?",
            (int(goal_id),),
        ).fetchone()
        adjustment_cents = int(adjustment_row[0] or 0)
        if row["status"] != GoalStatus.ACTIVE.value and row["final_earned_cents"] is not None:
            earned = int(row["final_earned_cents"])
            earnings_cents = max(0, earned - adjustment_cents)
            count = int(row["final_product_count"] or 0)
            tracked = float(row["final_tracked_seconds"] or 0)
        else:
            end = now or utc_now()
            totals = self.db.conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(payout_cents), 0) FROM earning_entries WHERE earned_at>=? AND earned_at<=?",
                (row["started_at"], to_utc_iso(end)),
            ).fetchone()
            count, earnings_cents = int(totals[0]), int(totals[1])
            earned = earnings_cents + adjustment_cents
            tracked = self.tracked_seconds_between(parse_utc(row["started_at"]), end)
        target = int(row["target_cents"])
        return {
            "goal": dict(row), "earned_cents": earned,
            "earnings_cents": earnings_cents,
            "adjustment_cents": adjustment_cents,
            "product_count": count,
            "tracked_seconds": tracked, "remaining_cents": max(0, target - earned),
            "percent": min(100.0, earned * 100.0 / target),
        }

    def goal_forecast(self, goal_id: int | None = None, now: datetime | None = None) -> dict[str, Any] | None:
        now = now or utc_now()
        goal = self.active_goal() if goal_id is None else self._goal(goal_id)
        if not goal:
            return None
        progress = self.goal_progress(int(goal["id"]), now=now)
        remaining = int(progress["remaining_cents"])
        recent_start = now - timedelta(days=30)
        recent_entries = self._entry_stats(recent_start, now)
        all_entries = self._entry_stats(None, now)
        recent_timed_entries = self._entry_stats(recent_start, now, timed_only=True)
        all_timed_entries = self._entry_stats(None, now, timed_only=True)
        product_stats = recent_entries if recent_entries["count"] >= 5 else all_entries
        product_basis = "last_30_days" if product_stats is recent_entries else "all_time"
        likely_products = None
        if product_stats["count"] > 0 and product_stats["earned_cents"] > 0:
            average = product_stats["earned_cents"] / product_stats["count"]
            likely_products = math.ceil(remaining / average) if remaining else 0
        rates = [value for value in (self.get_rate_cents(t) for t in self.RATE_KEYS) if value > 0]
        optimistic = math.ceil(remaining / max(rates)) if remaining and rates else 0
        conservative = math.ceil(remaining / min(rates)) if remaining and rates else 0

        recent_seconds = self.tracked_seconds_between(recent_start, now)
        recent_rate = recent_timed_entries["earned_cents"] * 3600.0 / recent_seconds if recent_seconds > 0 else 0.0
        all_seconds = self.tracked_seconds_between(None, now)
        all_rate = all_timed_entries["earned_cents"] * 3600.0 / all_seconds if all_seconds > 0 else 0.0
        if recent_seconds >= 3600 and recent_timed_entries["earned_cents"] > 0:
            rate, seconds_sample, time_basis = recent_rate, recent_seconds, "last_30_days"
        elif all_seconds >= 3600 and all_timed_entries["earned_cents"] > 0:
            rate, seconds_sample, time_basis = all_rate, all_seconds, "all_time"
        else:
            rate, seconds_sample, time_basis = 0.0, all_seconds, "insufficient"
        hours_remaining = remaining / rate if remaining and rate > 0 else (0.0 if not remaining else None)

        deadline = self._deadline_metrics(goal.get("deadline_date"), remaining, likely_products, hours_remaining, now)
        return {
            **progress,
            "likely_products": likely_products,
            "optimistic_products": optimistic,
            "conservative_products": conservative,
            "estimated_hours": hours_remaining,
            "average_payout_cents": (
                product_stats["earned_cents"] / product_stats["count"] if product_stats["count"] else None
            ),
            "product_basis": product_basis,
            "product_sample": product_stats["count"],
            "time_basis": time_basis,
            "time_sample_seconds": seconds_sample,
            "effective_hourly_cents": rate or None,
            "deadline": deadline,
        }

    def list_goals(self) -> list[dict[str, Any]]:
        return [dict(row) for row in self.db.conn.execute(
            """
            SELECT g.*,
                   COALESCE((
                       SELECT SUM(a.amount_cents)
                       FROM earning_goal_adjustments a
                       WHERE a.goal_id=g.id
                   ), 0) AS adjustment_cents
            FROM earning_goals g
            ORDER BY g.created_at DESC
            """
        ).fetchall()]

    def _goal(self, goal_id: int) -> dict[str, Any] | None:
        row = self.db.conn.execute("SELECT * FROM earning_goals WHERE id=?", (goal_id,)).fetchone()
        return dict(row) if row else None

    @classmethod
    def _goal_title(cls, value: str | None) -> str | None:
        title = " ".join(str(value or "").split())
        if len(title) > cls.GOAL_TITLE_MAX_LENGTH:
            raise ValueError(
                f"Goal title cannot exceed {cls.GOAL_TITLE_MAX_LENGTH} characters"
            )
        return title or None

    @classmethod
    def _goal_image_data(
        cls, value: bytes | bytearray | memoryview | None
    ) -> bytes | None:
        if value is None:
            return None
        data = bytes(value)
        if not data:
            return None
        if len(data) > cls.GOAL_IMAGE_MAX_BYTES:
            raise ValueError("Goal picture is too large")
        return data

    def _deadline_metrics(self, raw, remaining, products, hours, now) -> dict[str, Any] | None:
        if not raw:
            return None
        deadline = date.fromisoformat(str(raw))
        today = now.astimezone(self.local_tz).date()
        days_delta = (deadline - today).days
        overdue = days_delta < 0
        days = max(1, days_delta + 1)
        return {
            "date": deadline.isoformat(), "overdue": overdue, "days_remaining": max(0, days_delta),
            "cents_per_day": remaining / days, "cents_per_week": remaining * 7 / days,
            "products_per_day": products / days if products is not None else None,
            "products_per_week": products * 7 / days if products is not None else None,
            "hours_per_day": hours / days if hours is not None else None,
            "hours_per_week": hours * 7 / days if hours is not None else None,
        }

    @staticmethod
    def _deadline(value: str | date | None) -> str | None:
        if value is None or value == "":
            return None
        if isinstance(value, date):
            return value.isoformat()
        return date.fromisoformat(str(value)).isoformat()
