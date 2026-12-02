"""Work-session timer lifecycle, segments, countdown sync, and quests."""

from __future__ import annotations

import math
import statistics
from datetime import datetime, timedelta
from typing import Any

from Managers.earnings.models import (
    ActiveSessionError,
    QuestKind,
    SessionStatus,
    TimerMode,
    TimerSnapshot,
    parse_utc,
    to_utc_iso,
    utc_now,
)


class EarningsTimerMixin:
    """Manage work sessions, timing segments, and session quests."""

    def quest_presets(self, now: datetime | None = None) -> dict[str, dict[str, Any]]:
        """Return adaptive, editable quest targets based on recent productive sessions."""

        rows = self.db.conn.execute(
            """
            SELECT id FROM work_sessions
            WHERE status='completed'
            ORDER BY completed_at DESC, id DESC
            LIMIT 50
            """
        ).fetchall()
        recent: list[dict[str, Any]] = []
        for row in rows:
            session = self.get_session(int(row["id"]), now=now)
            if int(session["product_count"]) <= 0:
                continue
            recent.append(session)
            if len(recent) == 10:
                break

        if recent:
            sku_raw = float(statistics.median(row["product_count"] for row in recent))
            earnings_raw = float(statistics.median(row["earned_cents"] for row in recent))
            focus_raw = float(statistics.median(row["elapsed_seconds"] for row in recent))
        else:
            sku_raw = 10.0
            average_payout = statistics.mean(
                self.get_rate_cents(kind) for kind in self.RATE_KEYS
            )
            earnings_raw = average_payout * 10.0
            focus_raw = 45.0 * 60.0

        sku_target = min(100, max(10, self._round_up(sku_raw, 5)))
        earnings_target = max(1_000, self._round_up(earnings_raw, 500))
        focus_target = min(
            90 * 60,
            max(25 * 60, self._round_nearest(focus_raw, 5 * 60)),
        )
        return {
            QuestKind.SKU.value: {
                "kind": QuestKind.SKU.value,
                "target_value": sku_target,
                "sample_size": len(recent),
            },
            QuestKind.EARNINGS.value: {
                "kind": QuestKind.EARNINGS.value,
                "target_value": earnings_target,
                "sample_size": len(recent),
            },
            QuestKind.FOCUS.value: {
                "kind": QuestKind.FOCUS.value,
                "target_value": focus_target,
                "sample_size": len(recent),
            },
        }

    def start_session(
        self,
        mode: str | TimerMode,
        target_seconds: int | None = None,
        *,
        quest_kind: str | QuestKind | None = None,
        quest_target_value: int | None = None,
        now: datetime | None = None,
    ) -> int:
        if self._unfinished_session() is not None:
            raise ActiveSessionError("Finish or reset the current session first")
        quest_value = self._quest_kind(quest_kind)
        if quest_value is None:
            if quest_target_value is not None:
                raise ValueError("A quest target requires a quest kind")
        else:
            quest_target_value = int(quest_target_value or 0)
            if quest_target_value <= 0:
                raise ValueError("Quest target must be greater than zero")
        mode_value = TimerMode(mode).value
        if quest_value == QuestKind.FOCUS.value:
            mode_value = TimerMode.COUNTDOWN.value
            target_seconds = quest_target_value
        if mode_value == TimerMode.COUNTDOWN.value:
            target_seconds = int(target_seconds or 0)
            if target_seconds <= 0:
                raise ValueError("Countdown duration must be greater than zero")
        else:
            target_seconds = None
        stamp = to_utc_iso(now or utc_now())
        cursor = self.db.conn.execute(
            """
            INSERT INTO work_sessions
                (mode, target_seconds, status, allow_overtime, started_at,
                 quest_kind, quest_target_value, created_at, updated_at)
            VALUES (?, ?, 'running', 0, ?, ?, ?, ?, ?)
            """,
            (
                mode_value,
                target_seconds,
                stamp,
                quest_value,
                quest_target_value,
                stamp,
                stamp,
            ),
        )
        session_id = int(cursor.lastrowid)
        self.db.conn.execute(
            "INSERT INTO work_segments(session_id, started_at) VALUES (?, ?)",
            (session_id, stamp),
        )
        self.db.conn.commit()
        return session_id

    def timer_snapshot(self, now: datetime | None = None) -> TimerSnapshot | None:
        now = now or utc_now()
        expired = self.sync_timer(now=now)
        row = self._unfinished_session()
        if row is None:
            return None
        elapsed = self.session_elapsed_seconds(int(row["id"]), now=now)
        target = int(row["target_seconds"]) if row["target_seconds"] is not None else None
        remaining = max(0.0, target - elapsed) if target is not None else None
        return TimerSnapshot(
            id=int(row["id"]), mode=row["mode"], status=row["status"],
            target_seconds=target, elapsed_seconds=elapsed,
            remaining_seconds=remaining, allow_overtime=bool(row["allow_overtime"]),
            expired=expired,
        )

    def sync_timer(self, now: datetime | None = None) -> bool:
        """Pause a non-overtime countdown exactly at zero. Returns True once."""
        row = self._unfinished_session()
        if row is None or row["status"] != SessionStatus.RUNNING.value:
            return False
        if row["mode"] != TimerMode.COUNTDOWN.value or row["allow_overtime"]:
            return False
        now = now or utc_now()
        target = float(row["target_seconds"] or 0)
        closed = self._closed_segment_seconds(int(row["id"]))
        remaining = max(0.0, target - closed)
        segment = self._open_segment(int(row["id"]))
        if segment is None:
            return False
        start = parse_utc(segment["started_at"])
        expiry = start + timedelta(seconds=remaining)
        if now < expiry:
            return False
        stamp = to_utc_iso(expiry)
        self.db.conn.execute("UPDATE work_segments SET ended_at=? WHERE id=?", (stamp, segment["id"]))
        self.db.conn.execute(
            "UPDATE work_sessions SET status='paused', updated_at=? WHERE id=?",
            (stamp, row["id"]),
        )
        self.db.conn.commit()
        return True

    def pause_session(self, now: datetime | None = None) -> TimerSnapshot:
        now = now or utc_now()
        self.sync_timer(now=now)
        row = self._unfinished_session()
        if row is None:
            raise ValueError("No active work session")
        if row["status"] == SessionStatus.RUNNING.value:
            segment = self._open_segment(int(row["id"]))
            if segment:
                self.db.conn.execute(
                    "UPDATE work_segments SET ended_at=? WHERE id=?",
                    (to_utc_iso(now), segment["id"]),
                )
            self.db.conn.execute(
                "UPDATE work_sessions SET status='paused', updated_at=? WHERE id=?",
                (to_utc_iso(now), row["id"]),
            )
            self.db.conn.commit()
        return self.timer_snapshot(now=now)  # type: ignore[return-value]

    def resume_session(self, *, overtime: bool = False, now: datetime | None = None) -> TimerSnapshot:
        now = now or utc_now()
        row = self._unfinished_session()
        if row is None:
            raise ValueError("No paused work session")
        if row["status"] == SessionStatus.RUNNING.value:
            return self.timer_snapshot(now=now)  # type: ignore[return-value]
        elapsed = self.session_elapsed_seconds(int(row["id"]), now=now)
        target = row["target_seconds"]
        if row["mode"] == TimerMode.COUNTDOWN.value and target is not None and elapsed >= float(target):
            if not overtime:
                raise ValueError("Countdown finished; resume as overtime")
            self.db.conn.execute(
                "UPDATE work_sessions SET allow_overtime=1 WHERE id=?", (row["id"],)
            )
        stamp = to_utc_iso(now)
        self.db.conn.execute(
            "INSERT INTO work_segments(session_id, started_at) VALUES (?, ?)",
            (row["id"], stamp),
        )
        self.db.conn.execute(
            "UPDATE work_sessions SET status='running', updated_at=? WHERE id=?",
            (stamp, row["id"]),
        )
        self.db.conn.commit()
        return self.timer_snapshot(now=now)  # type: ignore[return-value]

    def finish_session(self, now: datetime | None = None) -> dict[str, Any]:
        now = now or utc_now()
        self.sync_timer(now=now)
        row = self._unfinished_session()
        if row is None:
            raise ValueError("No active work session")
        if row["status"] == SessionStatus.RUNNING.value:
            segment = self._open_segment(int(row["id"]))
            if segment:
                self.db.conn.execute(
                    "UPDATE work_segments SET ended_at=? WHERE id=?",
                    (to_utc_iso(now), segment["id"]),
                )
        stamp = to_utc_iso(now)
        self.db.conn.execute(
            "UPDATE work_sessions SET status='completed', completed_at=?, updated_at=? WHERE id=?",
            (stamp, stamp, row["id"]),
        )
        self.db.conn.commit()
        return self.get_session(int(row["id"]), now=now)

    def reset_session(self) -> None:
        row = self._unfinished_session()
        if row is None:
            return
        self.db.conn.execute("DELETE FROM work_sessions WHERE id=?", (row["id"],))
        self.db.conn.commit()

    def session_elapsed_seconds(self, session_id: int, now: datetime | None = None) -> float:
        now = now or utc_now()
        session = self._session(session_id)
        seconds = self._closed_segment_seconds(session_id)
        segment = self._open_segment(session_id)
        if segment:
            seconds += max(0.0, (now - parse_utc(segment["started_at"])).total_seconds())
        if session["mode"] == TimerMode.COUNTDOWN.value and not session["allow_overtime"]:
            seconds = min(seconds, float(session["target_seconds"] or 0))
        return seconds

    def get_session(self, session_id: int, now: datetime | None = None) -> dict[str, Any]:
        row = dict(self._session(session_id))
        row["elapsed_seconds"] = self.session_elapsed_seconds(session_id, now=now)
        totals = self._entry_stats(
            None,
            now,
            timed_only=True,
            session_id=session_id,
        )
        row["product_count"] = totals["count"]
        row["earned_cents"] = totals["earned_cents"]
        row["hourly_cents"] = (
            row["earned_cents"] * 3600.0 / row["elapsed_seconds"]
            if row["elapsed_seconds"] > 0 else None
        )
        row["quest_progress"] = self._quest_progress_from_values(
            row,
            product_count=row["product_count"],
            earned_cents=row["earned_cents"],
            elapsed_seconds=row["elapsed_seconds"],
            now=now,
        )
        return row

    def session_quest_progress(
        self, session_id: int, now: datetime | None = None
    ) -> dict[str, Any] | None:
        session = self.get_session(session_id, now=now)
        return session["quest_progress"]

    def _quest_progress_from_values(
        self,
        session: dict[str, Any],
        *,
        product_count: int,
        earned_cents: int,
        elapsed_seconds: float,
        now: datetime | None,
    ) -> dict[str, Any] | None:
        kind = session.get("quest_kind")
        target = session.get("quest_target_value")
        if not kind or target is None:
            return None
        kind = QuestKind(kind).value
        target = int(target)
        current = {
            QuestKind.SKU.value: int(product_count),
            QuestKind.EARNINGS.value: int(earned_cents),
            QuestKind.FOCUS.value: int(elapsed_seconds),
        }[kind]
        checkpoints = sorted(
            {
                max(1, int(math.ceil(target * fraction)))
                for fraction in (0.25, 0.50, 0.75, 1.0)
            }
        )
        reached = sum(1 for value in checkpoints if current >= value)
        complete = current >= target
        completed_at = session.get("quest_completed_at")
        newly_completed = False
        if complete and not completed_at:
            stamp = to_utc_iso(now or utc_now())
            self.db.conn.execute(
                """
                UPDATE work_sessions
                SET quest_completed_at=?, updated_at=?
                WHERE id=? AND quest_completed_at IS NULL
                """,
                (stamp, stamp, int(session["id"])),
            )
            self.db.conn.commit()
            completed_at = stamp
            session["quest_completed_at"] = stamp
            newly_completed = True

        next_checkpoint = next(
            (value for value in checkpoints if current < value), None
        )
        bonus_target = None
        bonus_complete = False
        bonus_percent = None
        if complete:
            step = {
                QuestKind.SKU.value: 10,
                QuestKind.EARNINGS.value: 1_000,
                QuestKind.FOCUS.value: 15 * 60,
            }[kind]
            bonus_target = target + step
            bonus_complete = current >= bonus_target
            bonus_percent = min(100.0, max(0, current - target) * 100.0 / step)
        return {
            "kind": kind,
            "target_value": target,
            "current_value": current,
            "percent": min(100.0, current * 100.0 / target),
            "checkpoints": checkpoints,
            "reached_checkpoints": reached,
            "next_checkpoint_value": next_checkpoint,
            "complete": complete,
            "completed_at": completed_at,
            "newly_completed": newly_completed,
            "bonus_target_value": bonus_target,
            "bonus_complete": bonus_complete,
            "bonus_percent": bonus_percent,
        }

    def list_sessions(self, now: datetime | None = None) -> list[dict[str, Any]]:
        rows = self.db.conn.execute("SELECT id FROM work_sessions ORDER BY started_at DESC").fetchall()
        return [self.get_session(int(row["id"]), now=now) for row in rows]

    def _unfinished_session(self):
        return self.db.conn.execute(
            "SELECT * FROM work_sessions WHERE status IN ('running', 'paused') ORDER BY id DESC LIMIT 1"
        ).fetchone()

    def _session(self, session_id: int):
        row = self.db.conn.execute("SELECT * FROM work_sessions WHERE id=?", (int(session_id),)).fetchone()
        if row is None:
            raise ValueError("Unknown work session")
        return row

    def _open_segment(self, session_id: int):
        return self.db.conn.execute(
            "SELECT * FROM work_segments WHERE session_id=? AND ended_at IS NULL ORDER BY id DESC LIMIT 1",
            (int(session_id),),
        ).fetchone()

    def _closed_segment_seconds(self, session_id: int) -> float:
        rows = self.db.conn.execute(
            "SELECT started_at, ended_at FROM work_segments WHERE session_id=? AND ended_at IS NOT NULL",
            (int(session_id),),
        ).fetchall()
        return sum(max(0.0, (parse_utc(r["ended_at"]) - parse_utc(r["started_at"])).total_seconds()) for r in rows)

    @staticmethod
    def _quest_kind(value: str | QuestKind | None) -> str | None:
        if value is None or value == "":
            return None
        return QuestKind(value).value

    @staticmethod
    def _round_up(value: float | int, step: int) -> int:
        return int(math.ceil(float(value) / step) * step)

    @staticmethod
    def _round_nearest(value: float | int, step: int) -> int:
        return int(math.floor(float(value) / step + 0.5) * step)
