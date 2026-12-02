"""Presentation data for an Orbea upload run, independent of Qt and Selenium."""
from __future__ import annotations

from tools.pimbo_automation.checkpoint import (
    ErrorSummary,
    LogEntry,
    SupplierRunReport,
    product_name,
    stage_key as _shared_stage_key,
    summarize_error as _shared_summarize_error,
)


STAGE_LABELS = {
    "product_photos": "Upload product photos",
    "photo_order": "Arrange photos: side → front → back",
    "size_tables": "Upload size table",
    "geometry": "Upload geometry",
    "description_source": "Paste Orbea description",
    "description_magic_ai": "MagicAI description",
    "product_family": "Set family: Dviračiai",
    "brand": "Set brand: Orbea",
    "category_magic_ai": "MagicAI category",
    "translations": "Translate LT → EN / LV / EE",
    "save": "Save Draft product",
    "specifications_prefill": "Fill model, colour and frame sizes",
    "specifications_magic_ai": "MagicAI specifications",
    "publish_products": "Publish products: Draft → Published",
}


def stage_key(value):
    return _shared_stage_key(value, STAGE_LABELS)


def summarize_error(raw, stage=""):
    return _shared_summarize_error(raw, stage, stage_labels=STAGE_LABELS)


class OrbeaRunReport(SupplierRunReport):
    stage_labels = STAGE_LABELS
    report_prefix = "orbea"


__all__ = [
    "ErrorSummary",
    "LogEntry",
    "OrbeaRunReport",
    "STAGE_LABELS",
    "product_name",
    "stage_key",
    "summarize_error",
]
