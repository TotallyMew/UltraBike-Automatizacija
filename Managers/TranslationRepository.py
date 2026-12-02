"""Repository for managing product-name translations in SQLite."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any


class TranslationRepository:
    """Parameterized data-access layer for the ``translations`` table."""

    DEFAULT_UNCATEGORIZED = "Uncategorized"
    ALLOWED_CATEGORIES: tuple[str, ...] = ("component", "material", "color", "property")

    def __init__(
        self,
        db_manager,
        *,
        source_lang: str = "EN",
        target_lang: str = "LT",
    ) -> None:
        self.db = db_manager
        self.source_lang = source_lang
        self.target_lang = target_lang

    def list_translations(
        self,
        *,
        allowed_categories: Sequence[str] | None = None,
        uncategorized_label: str = DEFAULT_UNCATEGORIZED,
    ) -> list[dict[str, Any]]:
        """Return canonical translations ordered by category and source term."""
        categories = (
            list(allowed_categories)
            if allowed_categories is not None
            else [*self.ALLOWED_CATEGORIES, uncategorized_label]
        )
        placeholders = ",".join(["?"] * len(categories))
        params: list[Any] = [uncategorized_label, *categories]
        cursor = self.db.conn.cursor()
        rows = cursor.execute(
            f"""
            SELECT id,
                   COALESCE(category, ?) AS category,
                   source_term,
                   target_term
            FROM translations
            WHERE category IS NULL OR category IN ({placeholders})
            ORDER BY category, source_term
            """,
            params,
        ).fetchall()
        return [dict(row) for row in rows]

    def get_by_id(
        self,
        translation_id: int,
        *,
        uncategorized_label: str = DEFAULT_UNCATEGORIZED,
    ) -> dict[str, Any] | None:
        """Fetch a single translation record by primary key."""
        cursor = self.db.conn.cursor()
        row = cursor.execute(
            """
            SELECT id,
                   COALESCE(category, ?) AS category,
                   source_term,
                   target_term
            FROM translations
            WHERE id = ?
            """,
            (uncategorized_label, int(translation_id)),
        ).fetchone()
        return dict(row) if row is not None else None

    def exists(self, source_term: str, *, exclude_id: int | None = None) -> bool:
        """Check whether a source term already exists for this language pair."""
        cursor = self.db.conn.cursor()
        if exclude_id is None:
            row = cursor.execute(
                """
                SELECT 1
                FROM translations
                WHERE source_lang = ? AND target_lang = ? AND source_term = ?
                """,
                (self.source_lang, self.target_lang, source_term),
            ).fetchone()
        else:
            row = cursor.execute(
                """
                SELECT 1
                FROM translations
                WHERE source_lang = ? AND target_lang = ? AND source_term = ? AND id != ?
                """,
                (self.source_lang, self.target_lang, source_term, int(exclude_id)),
            ).fetchone()
        return row is not None

    def add(self, category: str, source_term: str, target_term: str) -> int:
        """Insert a new translation and return its row id."""
        created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self.db.transaction():
            cursor = self.db.conn.execute(
                """
                INSERT INTO translations
                    (source_lang, target_lang, source_term, target_term, category, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    self.source_lang,
                    self.target_lang,
                    source_term,
                    target_term,
                    category,
                    created_at,
                ),
            )
            return int(cursor.lastrowid or 0)

    def update(
        self,
        translation_id: int,
        category: str,
        source_term: str,
        target_term: str,
    ) -> bool:
        """Update an existing translation by primary key."""
        with self.db.transaction():
            cursor = self.db.conn.execute(
                """
                UPDATE translations
                SET category = ?, source_term = ?, target_term = ?
                WHERE id = ?
                """,
                (category, source_term, target_term, int(translation_id)),
            )
            return bool(cursor.rowcount)

    def delete(self, translation_id: int) -> bool:
        """Delete a translation by primary key."""
        with self.db.transaction():
            cursor = self.db.conn.execute(
                "DELETE FROM translations WHERE id = ?",
                (int(translation_id),),
            )
            return bool(cursor.rowcount)
