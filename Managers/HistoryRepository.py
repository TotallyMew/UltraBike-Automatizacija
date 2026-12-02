"""Repository for querying and maintaining processing_history records."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any


class HistoryRepository:
    """Parameterized data-access layer for the ``processing_history`` table."""

    def __init__(self, db_manager) -> None:
        self.db = db_manager

    @staticmethod
    def _build_where(
        *,
        brand: str | None = None,
        status: str | None = None,
        record_type: str | None = None,
        date_range: str | None = None,
        search: str | None = None,
        now: datetime | None = None,
    ) -> tuple[str, list[Any]]:
        clauses: list[str] = []
        params: list[Any] = []

        if brand:
            clauses.append("UPPER(brand) = UPPER(?)")
            params.append(str(brand))

        if status:
            clauses.append("status = ?")
            params.append(str(status))

        if record_type:
            if record_type == "regular":
                clauses.append("(batch_id IS NULL OR batch_id = '')")
            elif record_type == "batch_desc":
                clauses.append("batch_id LIKE ?")
                params.append("batchdesc_%")
            elif record_type == "batch_titles":
                clauses.append("batch_id LIKE ?")
                params.append("batchtitle_%")
            elif record_type == "batch_upload":
                clauses.append("batch_id LIKE ?")
                params.append("batch_%")
            elif record_type == "batch":
                clauses.append(
                    "(batch_id IS NOT NULL AND batch_id != '' "
                    "AND batch_id NOT LIKE ? AND batch_id NOT LIKE ? AND batch_id NOT LIKE ?)"
                )
                params.extend(("batchdesc_%", "batchtitle_%", "batch_%"))

        if date_range:
            ref = now or datetime.now()
            if date_range == "today":
                clauses.append("processed_at LIKE ?")
                params.append(f"{ref.strftime('%Y-%m-%d')}%")
            elif str(date_range).startswith("last_"):
                try:
                    days = int(str(date_range).split("_", 1)[1])
                except (ValueError, IndexError):
                    days = 0
                if days > 0:
                    threshold = (ref - timedelta(days=days)).strftime("%Y-%m-%d")
                    clauses.append("processed_at >= ?")
                    params.append(threshold)

        search_clean = (search or "").strip().lower()
        if search_clean:
            pattern = f"%{search_clean}%"
            clauses.append(
                "(LOWER(COALESCE(brand, '')) LIKE ? "
                "OR LOWER(COALESCE(product_code, '')) LIKE ? "
                "OR LOWER(COALESCE(error_message, '')) LIKE ?)"
            )
            params.extend((pattern, pattern, pattern))

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        return where_sql, params

    def list_history(
        self,
        *,
        limit: int | None = 500,
        offset: int = 0,
        brand: str | None = None,
        status: str | None = None,
        record_type: str | None = None,
        date_range: str | None = None,
        search: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return matching history records ordered newest-first."""
        where_sql, params = self._build_where(
            brand=brand,
            status=status,
            record_type=record_type,
            date_range=date_range,
            search=search,
        )
        sql = f"""
            SELECT brand, product_code, url_or_code, status, duration_seconds,
                   features_uploaded, images_uploaded, error_message,
                   failed_stage, batch_id, details_json, processed_at
            FROM processing_history
            {where_sql}
            ORDER BY processed_at DESC
        """
        if limit is not None:
            sql += " LIMIT ? OFFSET ?"
            params.extend((max(0, int(limit)), max(0, int(offset))))

        cursor = self.db.conn.cursor()
        rows = cursor.execute(sql, params).fetchall()
        return [dict(row) for row in rows]

    def summary_stats(self, *, now: datetime | None = None) -> dict[str, Any]:
        """Return aggregate KPI counts and average duration across all history."""
        today_prefix = f"{(now or datetime.now()).strftime('%Y-%m-%d')}%"
        cursor = self.db.conn.cursor()
        row = cursor.execute(
            """
            SELECT COUNT(*) AS total,
                   COALESCE(SUM(CASE WHEN status IN ('success', 'saved_manually') THEN 1 ELSE 0 END), 0) AS success_count,
                   COALESCE(SUM(CASE WHEN processed_at LIKE ? THEN 1 ELSE 0 END), 0) AS today_count,
                   AVG(duration_seconds) AS avg_duration_seconds
            FROM processing_history
            """,
            (today_prefix,),
        ).fetchone()
        if row is None:
            return {
                "total": 0,
                "success_count": 0,
                "today_count": 0,
                "avg_duration_seconds": None,
            }
        return {
            "total": int(row["total"] or 0),
            "success_count": int(row["success_count"] or 0),
            "today_count": int(row["today_count"] or 0),
            "avg_duration_seconds": (
                float(row["avg_duration_seconds"])
                if row["avg_duration_seconds"] is not None
                else None
            ),
        }

    def delete_older_than(self, days: int, *, now: datetime | None = None) -> int:
        """Delete history rows older than ``days`` days; return deleted row count."""
        cutoff = ((now or datetime.now()) - timedelta(days=max(0, int(days)))).strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        with self.db.transaction():
            cursor = self.db.conn.execute(
                "DELETE FROM processing_history WHERE processed_at < ?",
                (cutoff,),
            )
            return int(cursor.rowcount or 0)
