"""Earnings KPIs, trend series, projections, breakdowns, streaks, and recaps."""

from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import Any

from Managers.earnings.models import (
    SessionStatus,
    UTC,
    parse_utc,
    to_utc_iso,
    utc_now,
)


class EarningsAnalyticsMixin:
    """Compute earnings summaries, trends, projections, recaps, and streaks."""

    def income_projections(
        self,
        *,
        effective_hourly_cents: float | int | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Project a standard day, week, month and year at the measured rate.

        A month is the average calendar month (52 weeks divided by 12), while
        a year is 52 configured work weeks. These are pace estimates, not
        guaranteed earnings.
        """
        summary = self.summary(now=now)
        rate = summary["effective_hourly_cents"] if effective_hourly_cents is None else effective_hourly_cents
        schedule = self.work_schedule()
        day_hours = schedule["workday_minutes"] / 60.0
        week_hours = day_hours * schedule["workdays_per_week"]
        month_hours = week_hours * 52.0 / 12.0
        year_hours = week_hours * 52.0

        def projected(hours: float) -> int | None:
            return int(round(float(rate) * hours)) if rate is not None else None

        return {
            "effective_hourly_cents": float(rate) if rate is not None else None,
            "tracked_seconds": summary["all_seconds"],
            **schedule,
            "day_hours": day_hours,
            "week_hours": week_hours,
            "month_hours": month_hours,
            "year_hours": year_hours,
            "day_cents": projected(day_hours),
            "week_cents": projected(week_hours),
            "month_cents": projected(month_hours),
            "year_cents": projected(year_hours),
        }

    def session_recap(
        self, session_id: int, now: datetime | None = None
    ) -> dict[str, Any]:
        session = self.get_session(session_id, now=now)
        if session["status"] != SessionStatus.COMPLETED.value:
            raise ValueError("Only completed work sessions have a recap")

        prior_rows = self.db.conn.execute(
            """
            SELECT id FROM work_sessions
            WHERE status='completed'
              AND (
                    completed_at < ?
                    OR (completed_at = ? AND id < ?)
                  )
            ORDER BY completed_at DESC, id DESC
            """,
            (
                session["completed_at"],
                session["completed_at"],
                int(session_id),
            ),
        ).fetchall()
        prior = [self.get_session(int(row["id"]), now=now) for row in prior_rows]

        def record_state(
            key: str,
            value: float | int | None,
            candidates: list[float | int],
            *,
            eligible: bool = True,
        ) -> dict[str, Any]:
            previous_best = max(candidates) if candidates else None
            status = None
            if eligible and value is not None:
                if previous_best is None:
                    status = "benchmark"
                elif float(value) > float(previous_best):
                    status = "record"
            return {
                "key": key,
                "value": value,
                "eligible": eligible,
                "previous_best": previous_best,
                "status": status,
            }

        qualified = (
            int(session["product_count"]) >= 5
            and float(session["elapsed_seconds"]) >= 10 * 60
            and session["hourly_cents"] is not None
        )
        prior_qualified_rates = [
            float(item["hourly_cents"])
            for item in prior
            if int(item["product_count"]) >= 5
            and float(item["elapsed_seconds"]) >= 10 * 60
            and item["hourly_cents"] is not None
        ]
        records = {
            "earnings": record_state(
                "earnings",
                int(session["earned_cents"]),
                [int(item["earned_cents"]) for item in prior],
            ),
            "products": record_state(
                "products",
                int(session["product_count"]),
                [int(item["product_count"]) for item in prior],
            ),
            "hourly_rate": record_state(
                "hourly_rate",
                session["hourly_cents"],
                prior_qualified_rates,
                eligible=qualified,
            ),
        }
        return {
            "session": session,
            "quest": session["quest_progress"],
            "goal_contribution": self._session_goal_contribution(session),
            "records": records,
            "record_callouts": [
                value for value in records.values() if value["status"] is not None
            ],
        }

    def _session_goal_contribution(self, session: dict[str, Any]) -> dict[str, Any] | None:
        session_end = session.get("completed_at") or session.get("updated_at")
        goal = self.db.conn.execute(
            """
            SELECT id, target_cents, started_at, completed_at
            FROM earning_goals
            WHERE started_at<=?
              AND (completed_at IS NULL OR completed_at>=?)
            ORDER BY id DESC LIMIT 1
            """,
            (session_end, session["started_at"]),
        ).fetchone()
        if goal is None:
            return None
        row = self.db.conn.execute(
            """
            SELECT COALESCE(SUM(payout_cents), 0)
            FROM earning_entries
            WHERE session_id=? AND earned_at>=?
              AND (? IS NULL OR earned_at<=?)
            """,
            (
                int(session["id"]),
                goal["started_at"],
                goal["completed_at"],
                goal["completed_at"],
            ),
        ).fetchone()
        return {
            "goal_id": int(goal["id"]),
            "target_cents": int(goal["target_cents"]),
            "contribution_cents": int(row[0]),
        }

    def summary(self, now: datetime | None = None) -> dict[str, Any]:
        now = now or utc_now()
        local_now = now.astimezone(self.local_tz)
        day_start_local = datetime.combine(local_now.date(), time.min, self.local_tz)
        week_start_local = day_start_local - timedelta(days=day_start_local.weekday())
        day_start = day_start_local.astimezone(UTC)
        week_start = week_start_local.astimezone(UTC)
        today = self._entry_stats(day_start, now)
        week = self._entry_stats(week_start, now)
        yesterday = self._entry_stats(day_start - timedelta(days=1), day_start)
        previous_week = self._entry_stats(week_start - timedelta(days=7), week_start)
        all_time = self._entry_stats(None, now)
        timed_all_time = self._entry_stats(None, now, timed_only=True)
        today_seconds = self.tracked_seconds_between(day_start, now)
        week_seconds = self.tracked_seconds_between(week_start, now)
        all_seconds = self.tracked_seconds_between(None, now)
        return {
            "today_cents": today["earned_cents"], "today_count": today["count"],
            "week_cents": week["earned_cents"], "week_count": week["count"],
            "yesterday_cents": yesterday["earned_cents"],
            "previous_week_cents": previous_week["earned_cents"],
            "all_cents": all_time["earned_cents"], "all_count": all_time["count"],
            "timed_cents": timed_all_time["earned_cents"],
            "timed_count": timed_all_time["count"],
            "untimed_cents": all_time["earned_cents"] - timed_all_time["earned_cents"],
            "untimed_count": all_time["count"] - timed_all_time["count"],
            "today_seconds": today_seconds, "week_seconds": week_seconds,
            "all_seconds": all_seconds,
            "effective_hourly_cents": (
                timed_all_time["earned_cents"] * 3600.0 / all_seconds
                if all_seconds > 0 else None
            ),
        }

    def tracked_seconds_between(self, start: datetime | None, end: datetime | None) -> float:
        end = end or utc_now()
        self.sync_timer(now=end)
        start = start.astimezone(UTC) if start else None
        end = end.astimezone(UTC)
        rows = self.db.conn.execute(
            """
            SELECT s.started_at, s.ended_at, w.mode, w.target_seconds, w.allow_overtime
            FROM work_segments s JOIN work_sessions w ON w.id=s.session_id
            """
        ).fetchall()
        total = 0.0
        for row in rows:
            seg_start = parse_utc(row["started_at"])
            seg_end = parse_utc(row["ended_at"]) if row["ended_at"] else end
            overlap_start = max(seg_start, start) if start else seg_start
            overlap_end = min(seg_end, end)
            if overlap_end > overlap_start:
                total += (overlap_end - overlap_start).total_seconds()
        return total

    def trend_data(self, period: str, now: datetime | None = None) -> list[dict[str, Any]]:
        now = (now or utc_now()).astimezone(self.local_tz)
        period = period.lower()
        starts: list[datetime]
        formatter: Any
        advance: Any
        if period == "hourly":
            current = now.replace(minute=0, second=0, microsecond=0)
            starts = [current - timedelta(hours=i) for i in reversed(range(24))]
            formatter, advance = lambda d: d.strftime("%H:%M"), lambda d: d + timedelta(hours=1)
        elif period == "daily":
            current = datetime.combine(now.date(), time.min, self.local_tz)
            starts = [current - timedelta(days=i) for i in reversed(range(30))]
            formatter, advance = lambda d: d.strftime("%d %b"), lambda d: d + timedelta(days=1)
        elif period == "weekly":
            current = datetime.combine(now.date() - timedelta(days=now.weekday()), time.min, self.local_tz)
            starts = [current - timedelta(weeks=i) for i in reversed(range(12))]
            formatter, advance = lambda d: f"W{d.isocalendar().week}", lambda d: d + timedelta(weeks=1)
        elif period == "monthly":
            current = datetime(now.year, now.month, 1, tzinfo=self.local_tz)
            starts = [self._add_months(current, -i) for i in reversed(range(12))]
            formatter, advance = lambda d: d.strftime("%b %y"), lambda d: self._add_months(d, 1)
        elif period == "quarterly":
            current = datetime(now.year, ((now.month - 1) // 3) * 3 + 1, 1, tzinfo=self.local_tz)
            starts = [self._add_months(current, -3 * i) for i in reversed(range(8))]
            formatter = lambda d: f"Q{((d.month - 1) // 3) + 1} {d.year}"
            advance = lambda d: self._add_months(d, 3)
        elif period == "yearly":
            starts = [datetime(now.year - i, 1, 1, tzinfo=self.local_tz) for i in reversed(range(5))]
            formatter, advance = lambda d: str(d.year), lambda d: datetime(d.year + 1, 1, 1, tzinfo=self.local_tz)
        else:
            entries = self.list_entries()
            if not entries:
                return []
            first = parse_utc(entries[-1]["earned_at"]).astimezone(self.local_tz)
            span = (now - first).days
            if span <= 60:
                current = datetime.combine(first.date(), time.min, self.local_tz)
                starts = [current + timedelta(days=i) for i in range((now.date() - first.date()).days + 1)]
                formatter, advance = lambda d: d.strftime("%d %b"), lambda d: d + timedelta(days=1)
            elif span <= 1095:
                current = datetime(first.year, first.month, 1, tzinfo=self.local_tz)
                starts = []
                while current <= now:
                    starts.append(current)
                    current = self._add_months(current, 1)
                formatter, advance = lambda d: d.strftime("%b %y"), lambda d: self._add_months(d, 1)
            else:
                starts = [datetime(y, 1, 1, tzinfo=self.local_tz) for y in range(first.year, now.year + 1)]
                formatter, advance = lambda d: str(d.year), lambda d: datetime(d.year + 1, 1, 1, tzinfo=self.local_tz)
        result: list[dict[str, Any]] = []
        for bucket_start in starts:
            bucket_end = advance(bucket_start)
            stats = self._entry_stats(bucket_start.astimezone(UTC), bucket_end.astimezone(UTC))
            result.append({"label": formatter(bucket_start), "cents": stats["earned_cents"], "count": stats["count"]})
        return result

    def type_breakdown(self) -> list[dict[str, Any]]:
        return [dict(row) for row in self.db.conn.execute(
            """
            SELECT product_type, COUNT(*) AS count, COALESCE(SUM(payout_cents),0) AS cents
            FROM earning_entries GROUP BY product_type ORDER BY cents DESC
            """
        ).fetchall()]

    def brand_breakdown(self, limit: int = 8) -> list[dict[str, Any]]:
        return [dict(row) for row in self.db.conn.execute(
            """
            SELECT COALESCE(b.name, 'No brand') AS brand, COUNT(*) AS count,
                   COALESCE(SUM(e.payout_cents),0) AS cents
            FROM earning_entries e LEFT JOIN earning_brands b ON b.id=e.brand_id
            GROUP BY e.brand_id ORDER BY cents DESC LIMIT ?
            """,
            (int(limit),),
        ).fetchall()]

    def performance_progress(self, now: datetime | None = None) -> dict[str, Any]:
        now = now or utc_now()
        summary = self.summary(now)
        targets = self.performance_targets()
        return {
            **targets,
            "daily_earned_cents": summary["today_cents"],
            "weekly_earned_cents": summary["week_cents"],
            "daily_work_minutes": summary["today_seconds"] / 60.0,
            "weekly_work_minutes": summary["week_seconds"] / 60.0,
            "streak": self._daily_streak(now, targets),
        }

    def _entry_stats(
        self,
        start: datetime | None,
        end: datetime | None,
        *,
        timed_only: bool = False,
        session_id: int | None = None,
    ) -> dict[str, int]:
        conditions, params = [], []
        timestamp_column = "e.created_at" if timed_only else "e.earned_at"
        if start:
            conditions.append(f"{timestamp_column}>=?")
            params.append(to_utc_iso(start))
        if end:
            conditions.append(f"{timestamp_column}<?")
            params.append(to_utc_iso(end))
        if session_id is not None:
            conditions.append("e.session_id=?")
            params.append(int(session_id))
        if timed_only:
            conditions.append(
                """
                e.session_id IS NOT NULL AND EXISTS (
                    SELECT 1 FROM work_segments s
                    WHERE s.session_id=e.session_id
                      AND e.created_at>=s.started_at
                      AND (s.ended_at IS NULL OR e.created_at<=s.ended_at)
                )
                """
            )
        where = "WHERE " + " AND ".join(conditions) if conditions else ""
        row = self.db.conn.execute(
            f"SELECT COUNT(*), COALESCE(SUM(e.payout_cents),0) FROM earning_entries e {where}",
            params,
        ).fetchone()
        return {"count": int(row[0]), "earned_cents": int(row[1])}

    def _daily_streak(self, now: datetime, targets: dict[str, int]) -> int:
        earning_target = targets["daily_earning_goal_cents"]
        work_target = targets["daily_work_goal_minutes"]
        if earning_target <= 0 and work_target <= 0:
            return 0
        local_day = now.astimezone(self.local_tz).date()
        streak = 0
        for offset in range(3660):
            target_day = local_day - timedelta(days=offset)
            start_local = datetime.combine(target_day, time.min, self.local_tz)
            end_local = start_local + timedelta(days=1)
            earned = self._entry_stats(start_local.astimezone(UTC), end_local.astimezone(UTC))["earned_cents"]
            worked = self.tracked_seconds_between(start_local.astimezone(UTC), end_local.astimezone(UTC)) / 60.0
            met = (earning_target <= 0 or earned >= earning_target) and (work_target <= 0 or worked >= work_target)
            if met:
                streak += 1
                continue
            if offset == 0:  # An in-progress current day does not break yesterday's streak.
                continue
            break
        return streak

    @staticmethod
    def _add_months(value: datetime, months: int) -> datetime:
        index = value.year * 12 + value.month - 1 + months
        return value.replace(year=index // 12, month=index % 12 + 1, day=1)
