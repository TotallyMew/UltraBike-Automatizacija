"""Settings/rates, brands CRUD, and earning entry CRUD/bulk operations."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Iterable

from Managers.earnings.models import (
    BulkEarningResult,
    ProductType,
    SessionStatus,
    to_utc_iso,
    utc_now,
)


class EarningsEntriesMixin:
    """Manage payout rates, settings, brands, and earning entries."""

    RATE_KEYS = {
        ProductType.BICYCLE.value: "earning_rate_bicycle_cents",
        ProductType.FRAMESET.value: "earning_rate_frameset_cents",
        ProductType.OTHER.value: "earning_rate_other_cents",
    }
    DEFAULT_RATES = {
        ProductType.BICYCLE.value: 100,
        ProductType.FRAMESET.value: 100,
        ProductType.OTHER.value: 75,
    }

    # ------------------------------------------------------------------ settings
    def get_rate_cents(self, product_type: str | ProductType) -> int:
        key = self._product_type(product_type)
        setting_key = self.RATE_KEYS[key]
        if self.settings is not None:
            return max(0, int(self.settings.get(setting_key, self.DEFAULT_RATES[key])))
        row = self.db.conn.execute(
            "SELECT value FROM settings WHERE key = ?", (setting_key,)
        ).fetchone()
        return max(0, int(row[0])) if row else self.DEFAULT_RATES[key]

    def set_rate_cents(self, product_type: str | ProductType, cents: int) -> None:
        key = self._product_type(product_type)
        cents = int(cents)
        if cents < 0:
            raise ValueError("Payout cannot be negative")
        setting_key = self.RATE_KEYS[key]
        if self.settings is not None:
            self.settings.set(setting_key, cents)
            return
        self._upsert_int_setting(setting_key, cents)

    def performance_targets(self) -> dict[str, int]:
        keys = (
            "daily_earning_goal_cents", "weekly_earning_goal_cents",
            "daily_work_goal_minutes", "weekly_work_goal_minutes",
        )
        return {key: max(0, int(self._setting(key, 0))) for key in keys}

    def set_performance_targets(self, **values: int) -> None:
        allowed = set(self.performance_targets())
        for key, value in values.items():
            if key not in allowed:
                raise KeyError(key)
            value = max(0, int(value))
            if self.settings is not None:
                self.settings.set(key, value)
            else:
                self._upsert_int_setting(key, value)

    def work_schedule(self) -> dict[str, int]:
        """Return the schedule used for effective-rate income projections."""
        workday_minutes = min(24 * 60, max(15, self._setting("standard_workday_minutes", 8 * 60)))
        workdays_per_week = min(7, max(1, self._setting("standard_workdays_per_week", 5)))
        return {
            "workday_minutes": workday_minutes,
            "workdays_per_week": workdays_per_week,
        }

    def set_work_schedule(self, *, workday_minutes: int, workdays_per_week: int) -> None:
        workday_minutes = int(workday_minutes)
        workdays_per_week = int(workdays_per_week)
        if not 15 <= workday_minutes <= 24 * 60:
            raise ValueError("A normal workday must be between 15 minutes and 24 hours")
        if not 1 <= workdays_per_week <= 7:
            raise ValueError("Workdays per week must be between 1 and 7")
        for key, value in (
            ("standard_workday_minutes", workday_minutes),
            ("standard_workdays_per_week", workdays_per_week),
        ):
            if self.settings is not None:
                self.settings.set(key, value)
            else:
                self._upsert_int_setting(key, value)

    def engagement_settings(self) -> dict[str, bool]:
        return {
            "animations_enabled": self._bool_setting(
                "earnings_celebration_animations", True
            ),
            "sound_enabled": self._bool_setting(
                "earnings_celebration_sound", False
            ),
        }

    def set_engagement_settings(
        self, *, animations_enabled: bool, sound_enabled: bool
    ) -> None:
        values = {
            "earnings_celebration_animations": bool(animations_enabled),
            "earnings_celebration_sound": bool(sound_enabled),
        }
        if self.settings is not None:
            self.settings.set_many(values)
            return
        for key, value in values.items():
            self._upsert_bool_setting(key, value)

    def celebration_sound_volume(self) -> int:
        """Return the local success-chime volume as a safe percentage."""

        return min(
            100,
            max(0, int(self._setting("earnings_celebration_sound_volume", 45))),
        )

    def set_celebration_sound_volume(self, percent: int) -> None:
        value = min(100, max(0, int(percent)))
        if self.settings is not None:
            self.settings.set("earnings_celebration_sound_volume", value)
        else:
            self._upsert_int_setting("earnings_celebration_sound_volume", value)

    def _setting(self, key: str, default: int) -> int:
        if self.settings is not None:
            return int(self.settings.get(key, default))
        row = self.db.conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return int(row[0]) if row else default

    def _bool_setting(self, key: str, default: bool) -> bool:
        if self.settings is not None:
            return bool(self.settings.get(key, default))
        row = self.db.conn.execute(
            "SELECT value FROM settings WHERE key = ?", (key,)
        ).fetchone()
        if not row:
            return bool(default)
        return str(row[0]).strip().lower() == "true"

    def _upsert_int_setting(self, key: str, value: int) -> None:
        now = to_utc_iso(utc_now())
        self.db.conn.execute(
            """
            INSERT INTO settings(key, value, value_type, category, description, default_value, updated_at)
            VALUES (?, ?, 'int', 'earnings', '', ?, ?)
            ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at
            """,
            (key, str(value), str(value), now),
        )
        self.db.conn.commit()

    def _upsert_bool_setting(self, key: str, value: bool) -> None:
        now = to_utc_iso(utc_now())
        encoded = "true" if value else "false"
        self.db.conn.execute(
            """
            INSERT INTO settings(key, value, value_type, category, description, default_value, updated_at)
            VALUES (?, ?, 'bool', 'earnings', '', ?, ?)
            ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at
            """,
            (key, encoded, encoded, now),
        )
        self.db.conn.commit()

    # -------------------------------------------------------------------- brands
    def list_brands(self, active_only: bool = True) -> list[dict[str, Any]]:
        where = "WHERE is_active = 1" if active_only else ""
        rows = self.db.conn.execute(
            f"SELECT * FROM earning_brands {where} ORDER BY name COLLATE NOCASE"
        ).fetchall()
        return [dict(row) for row in rows]

    def add_brand(self, name: str, now: datetime | None = None) -> int:
        name = " ".join(str(name or "").split())
        if not name:
            raise ValueError("Brand name is required")
        stamp = to_utc_iso(now or utc_now())
        existing = self.db.conn.execute(
            "SELECT id, is_active FROM earning_brands WHERE name = ? COLLATE NOCASE", (name,)
        ).fetchone()
        if existing:
            if not existing["is_active"]:
                self.db.conn.execute(
                    "UPDATE earning_brands SET is_active=1, updated_at=? WHERE id=?",
                    (stamp, existing["id"]),
                )
                self.db.conn.commit()
            return int(existing["id"])
        cursor = self.db.conn.execute(
            """
            INSERT INTO earning_brands(name, is_builtin, is_active, created_at, updated_at)
            VALUES (?, 0, 1, ?, ?)
            """,
            (name, stamp, stamp),
        )
        self.db.conn.commit()
        return int(cursor.lastrowid)

    def rename_brand(self, brand_id: int, name: str, now: datetime | None = None) -> None:
        row = self._brand(brand_id)
        if row["is_builtin"]:
            raise ValueError("Built-in scraper brands cannot be renamed")
        name = " ".join(str(name or "").split())
        if not name:
            raise ValueError("Brand name is required")
        self.db.conn.execute(
            "UPDATE earning_brands SET name=?, updated_at=? WHERE id=?",
            (name, to_utc_iso(now or utc_now()), brand_id),
        )
        self.db.conn.commit()

    def archive_brand(self, brand_id: int, now: datetime | None = None) -> None:
        row = self._brand(brand_id)
        if row["is_builtin"]:
            raise ValueError("Built-in scraper brands cannot be archived")
        self.db.conn.execute(
            "UPDATE earning_brands SET is_active=0, updated_at=? WHERE id=?",
            (to_utc_iso(now or utc_now()), brand_id),
        )
        self.db.conn.commit()

    def _brand(self, brand_id: int):
        row = self.db.conn.execute(
            "SELECT * FROM earning_brands WHERE id=?", (int(brand_id),)
        ).fetchone()
        if row is None:
            raise ValueError("Unknown brand")
        return row

    # ------------------------------------------------------------------- entries
    def duplicate_sku_count(self, sku: str, exclude_id: int | None = None) -> int:
        params: list[Any] = [str(sku or "").strip()]
        sql = "SELECT COUNT(*) FROM earning_entries WHERE sku = ? COLLATE NOCASE"
        if exclude_id is not None:
            sql += " AND id != ?"
            params.append(int(exclude_id))
        return int(self.db.conn.execute(sql, params).fetchone()[0])

    def create_entry(
        self,
        sku: str,
        product_type: str | ProductType,
        *,
        product_name: str | None = None,
        brand_id: int | None = None,
        earned_at: datetime | str | None = None,
        source: str = "manual",
        session_id: int | None = None,
        processing_history_id: int | None = None,
        now: datetime | None = None,
    ) -> int:
        sku = str(sku or "").strip()
        if not sku:
            raise ValueError("SKU is required")
        ptype = self._product_type(product_type)
        if brand_id is not None:
            brand = self._brand(brand_id)
            if not brand["is_active"]:
                raise ValueError("Archived brands cannot be used for new entries")
        stamp_dt = now or utc_now()
        stamp = to_utc_iso(stamp_dt)
        earned_stamp = self._normalize_user_datetime(earned_at, stamp_dt)
        if session_id is None:
            # A countdown may have expired since the last UI tick.  Sync it
            # before deciding whether this earning belongs to tracked work.
            self.sync_timer(now=stamp_dt)
            active = self._unfinished_session()
            session_id = (
                int(active["id"])
                if active and active["status"] == SessionStatus.RUNNING.value
                else None
            )
        if session_id is not None:
            self._session(int(session_id))
        if processing_history_id is not None and self.is_processing_imported(processing_history_id):
            raise ValueError("This upload has already been added to earnings")
        cursor = self.db.conn.execute(
            """
            INSERT INTO earning_entries
                (sku, product_name, brand_id, product_type, payout_cents, earned_at,
                 source, session_id, processing_history_id, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                sku, self._optional(product_name), brand_id, ptype,
                self.get_rate_cents(ptype), earned_stamp, str(source or "manual"),
                session_id, processing_history_id, stamp, stamp,
            ),
        )
        self.db.conn.commit()
        self.complete_goal_if_reached(now=stamp_dt)
        return int(cursor.lastrowid)

    def preview_bulk_entries(
        self, entries: Iterable[dict[str, Any]], *, allow_duplicates: bool = False
    ) -> list[dict[str, Any]]:
        """Validate pasted products and show which rows would be added.

        Repeated SKUs in the input and existing earnings are skipped by
        default. Explicitly allowing duplicates matches single-entry adding.
        """
        preview = []
        seen: set[str] = set()
        existing: dict[str, bool] = {}
        for index, entry in enumerate(entries, 1):
            sku = str(entry.get("sku") or "").strip()
            if not sku:
                raise ValueError(f"SKU is required on row {index}")
            key = sku.casefold()
            if key not in existing:
                existing[key] = bool(self.duplicate_sku_count(sku))
            duplicate = key in seen or existing[key]
            preview.append({
                "sku": sku,
                "product_name": self._optional(entry.get("product_name")),
                "duplicate": duplicate,
                "include": allow_duplicates or not duplicate,
            })
            seen.add(key)
        if not preview:
            raise ValueError("Enter at least one SKU")
        return preview

    def bulk_create_entries(
        self,
        entries: Iterable[dict[str, Any]],
        product_type: str | ProductType,
        *,
        brand_id: int | None = None,
        earned_at: datetime | str | None = None,
        allow_duplicates: bool = False,
        now: datetime | None = None,
    ) -> BulkEarningResult:
        """Add manual earnings atomically, using one rate and timer snapshot."""
        entries = list(entries)
        stamp_dt = now or utc_now()
        stamp = to_utc_iso(stamp_dt)
        earned_stamp = self._normalize_user_datetime(earned_at, stamp_dt)
        ptype = self._product_type(product_type)
        with self.db.write_lock:
            if brand_id is not None:
                if not self._brand(brand_id)["is_active"]:
                    raise ValueError("Archived brands cannot be used for new entries")
            # Validate before changing timer state or starting any entry writes.
            preview = self.preview_bulk_entries(entries, allow_duplicates=allow_duplicates)
            self.sync_timer(now=stamp_dt)
            active = self._unfinished_session()
            session_id = (
                int(active["id"])
                if active and active["status"] == SessionStatus.RUNNING.value
                else None
            )
            payout = self.get_rate_cents(ptype)
            ids = []
            with self.db.conn:
                for row in preview:
                    if not row["include"]:
                        continue
                    cursor = self.db.conn.execute(
                        """INSERT INTO earning_entries
                        (sku, product_name, brand_id, product_type, payout_cents,
                         earned_at, source, session_id, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, 'manual', ?, ?, ?)""",
                        (row["sku"], row["product_name"], brand_id, ptype, payout,
                         earned_stamp, session_id, stamp, stamp),
                    )
                    ids.append(int(cursor.lastrowid))
                if ids:
                    self._complete_goal_if_reached(now=stamp_dt)
            return BulkEarningResult(
                tuple(ids),
                tuple(row["sku"] for row in preview if not row["include"]),
                len(ids) * payout,
            )

    def update_entry(
        self,
        entry_id: int,
        *,
        sku: str,
        product_type: str | ProductType,
        product_name: str | None = None,
        brand_id: int | None = None,
        earned_at: datetime | str | None = None,
        now: datetime | None = None,
    ) -> None:
        existing = self.db.conn.execute(
            "SELECT * FROM earning_entries WHERE id=?", (int(entry_id),)
        ).fetchone()
        if existing is None:
            raise ValueError("Unknown earning entry")
        sku = str(sku or "").strip()
        if not sku:
            raise ValueError("SKU is required")
        ptype = self._product_type(product_type)
        if brand_id is not None:
            self._brand(brand_id)
        payout = int(existing["payout_cents"])
        if ptype != existing["product_type"]:
            payout = self.get_rate_cents(ptype)
        stamp_dt = now or utc_now()
        earned_stamp = (
            existing["earned_at"]
            if earned_at is None
            else self._normalize_user_datetime(earned_at, stamp_dt)
        )
        self.db.conn.execute(
            """
            UPDATE earning_entries
            SET sku=?, product_name=?, brand_id=?, product_type=?, payout_cents=?,
                earned_at=?, updated_at=?
            WHERE id=?
            """,
            (
                sku, self._optional(product_name), brand_id, ptype, payout,
                earned_stamp, to_utc_iso(stamp_dt), int(entry_id),
            ),
        )
        self.db.conn.commit()
        self.complete_goal_if_reached(now=stamp_dt)

    def bulk_update_entries(
        self,
        entry_ids: Iterable[int],
        *,
        update_brand: bool = False,
        brand_id: int | None = None,
        product_type: str | ProductType | None = None,
        earned_at: datetime | str | None = None,
        now: datetime | None = None,
    ) -> int:
        """Update shared metadata for several earnings in one transaction.

        A product-type correction refreshes each entry's payout from the
        current rate, matching single-entry editing. Other bulk edits preserve
        the existing payout snapshots.
        """

        ids = tuple(dict.fromkeys(int(entry_id) for entry_id in entry_ids))
        if not ids:
            raise ValueError("Select at least one earning entry")
        if not update_brand and product_type is None and earned_at is None:
            raise ValueError("Choose at least one field to update")

        if update_brand and brand_id is not None:
            brand = self._brand(int(brand_id))
            if not brand["is_active"]:
                raise ValueError("Archived brands cannot be applied in bulk")
            brand_id = int(brand_id)
        ptype = self._product_type(product_type) if product_type is not None else None
        stamp_dt = now or utc_now()
        earned_stamp = (
            self._normalize_user_datetime(earned_at, stamp_dt)
            if earned_at is not None
            else None
        )
        updated_stamp = to_utc_iso(stamp_dt)

        # Validate every target before starting any writes. This avoids a
        # partially edited selection if a stale UI row was removed elsewhere.
        for entry_id in ids:
            if self.db.conn.execute(
                "SELECT 1 FROM earning_entries WHERE id=?", (entry_id,)
            ).fetchone() is None:
                raise ValueError(f"Unknown earning entry: {entry_id}")

        assignments: list[str] = []
        values: list[Any] = []
        if update_brand:
            assignments.append("brand_id=?")
            values.append(brand_id)
        if ptype is not None:
            assignments.append("product_type=?")
            values.append(ptype)
            assignments.append("payout_cents=?")
            values.append(self.get_rate_cents(ptype))
        if earned_stamp is not None:
            assignments.append("earned_at=?")
            values.append(earned_stamp)
        assignments.append("updated_at=?")
        values.append(updated_stamp)

        sql = f"UPDATE earning_entries SET {', '.join(assignments)} WHERE id=?"
        with self.db.conn:
            self.db.conn.executemany(sql, [(*values, entry_id) for entry_id in ids])
        self.complete_goal_if_reached(now=stamp_dt)
        return len(ids)

    def delete_entry(self, entry_id: int) -> None:
        self.db.conn.execute("DELETE FROM earning_entries WHERE id=?", (int(entry_id),))
        self.db.conn.commit()

    def is_processing_imported(self, processing_history_id: int) -> bool:
        row = self.db.conn.execute(
            "SELECT 1 FROM earning_entries WHERE processing_history_id=?",
            (int(processing_history_id),),
        ).fetchone()
        return row is not None

    def list_entries(
        self,
        *,
        search: str = "",
        brand_id: int | None = None,
        product_type: str | None = None,
        source: str | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> list[dict[str, Any]]:
        conditions: list[str] = []
        params: list[Any] = []
        if search.strip():
            token = f"%{search.strip()}%"
            conditions.append("(e.sku LIKE ? OR e.product_name LIKE ? OR b.name LIKE ?)")
            params.extend((token, token, token))
        if brand_id is not None:
            conditions.append("e.brand_id=?")
            params.append(int(brand_id))
        if product_type:
            conditions.append("e.product_type=?")
            params.append(self._product_type(product_type))
        if source:
            conditions.append("e.source=?")
            params.append(source)
        if start:
            conditions.append("e.earned_at>=?")
            params.append(to_utc_iso(start))
        if end:
            conditions.append("e.earned_at<?")
            params.append(to_utc_iso(end))
        where = "WHERE " + " AND ".join(conditions) if conditions else ""
        rows = self.db.conn.execute(
            f"""
            SELECT e.*, b.name AS brand_name
            FROM earning_entries e
            LEFT JOIN earning_brands b ON b.id=e.brand_id
            {where}
            ORDER BY e.earned_at DESC, e.id DESC
            """,
            params,
        ).fetchall()
        return [dict(row) for row in rows]

    # ------------------------------------------------------------------ helpers
    def _normalize_user_datetime(self, value, fallback: datetime) -> str:
        if value is None:
            return to_utc_iso(fallback)
        if isinstance(value, str):
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if value.tzinfo is None:
            value = value.replace(tzinfo=self.local_tz)
        return to_utc_iso(value)

    @staticmethod
    def _optional(value: Any) -> str | None:
        text = str(value or "").strip()
        return text or None

    @staticmethod
    def _product_type(value: str | ProductType) -> str:
        return ProductType(value).value
