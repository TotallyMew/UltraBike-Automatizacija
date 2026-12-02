"""Composed ``PimboProductEditor`` controller."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from Managers.PimboChoices import PimboChoiceMixin
from Managers.PimboContentInspection import PimboContentInspectionMixin
from Managers.pimbo_editor.fields import PimboFieldsMixin
from Managers.pimbo_editor.magic_ai import PimboMagicAiMixin
from Managers.pimbo_editor.media import PimboMediaMixin
from Managers.pimbo_editor.richtext import PimboRichTextMixin
from Managers.pimbo_editor.session import PimboSessionMixin
from Managers.pimbo_editor.tables import PimboTablesMixin


class PimboProductEditor(
    PimboSessionMixin,
    PimboFieldsMixin,
    PimboRichTextMixin,
    PimboMediaMixin,
    PimboTablesMixin,
    PimboMagicAiMixin,
    PimboChoiceMixin,
    PimboContentInspectionMixin,
):
    """Semantic Selenium controller for the current PIMBO product page."""

    SECTION_VALUES = {
        "basic": "general",
        "general": "general",
        "variants": "variants",
        "attributes": "attributes",
        "specifications": "specifications",
        "seo": "seo",
        "metadata": "metadata",
    }
    LOCALES = ("lt", "en", "lv", "ee")
    IMAGE_GROUP_ALIASES = {
        "geometry": ("geometry", "geometrija"),
        "size_tables": (
            "size tables",
            "size table",
            "size charts",
            "size chart",
            "dydžių lentelės",
            "dydziu lenteles",
        ),
    }

    def __init__(
        self,
        driver: Any,
        logger: Any = None,
        *,
        timeout: float = 12.0,
        title_template: str = "Prekės pavadinimas",
        description_template: str = "Aprašymas LT",
    ) -> None:
        self.driver = driver
        self.logger = logger
        self.timeout = timeout
        self.title_template = title_template
        self.description_template = description_template
        self._bound_product_id = ""
        self._photo_upload_product_id = ""
        self.photo_upload: dict[str, Any] = {}
        self.description_diff: dict[str, str] = {}
        self.description_diagnostics_dir: Path | None = None
        self._geometry_upload_changed = False
        self._geometry_upload_error = ""
        self._geometry_expected_sources: tuple[str, ...] | None = None
        self._size_table_upload_changed = False
        self._size_table_upload_error = ""
        self._size_table_expected_sources: tuple[str, ...] | None = None
