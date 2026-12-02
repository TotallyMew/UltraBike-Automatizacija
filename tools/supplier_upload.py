"""Backwards-compatible facade for the shared supplier-to-PIMBO upload workflow."""

from __future__ import annotations

import time

from tools.pimbo_automation.constants import (
    IMAGE_SUFFIXES,
    PIMBO_PRODUCTS_URL,
    PRODUCT_PHOTO_UPLOAD_BATCH_PAUSE_SECONDS,
    PRODUCT_PHOTO_UPLOAD_BATCH_SIZE,
)
from tools.pimbo_automation.workflow import (
    SupplierPimboClient,
    SupplierUploadWorkflow,
    SupplierWorkflowOptions,
    _clean,
    normalize_sku,
    sku_folder_name,
    unique_skus,
)

__all__ = [
    "IMAGE_SUFFIXES",
    "PIMBO_PRODUCTS_URL",
    "PRODUCT_PHOTO_UPLOAD_BATCH_PAUSE_SECONDS",
    "PRODUCT_PHOTO_UPLOAD_BATCH_SIZE",
    "SupplierPimboClient",
    "SupplierUploadWorkflow",
    "SupplierWorkflowOptions",
    "_clean",
    "normalize_sku",
    "sku_folder_name",
    "unique_skus",
]
