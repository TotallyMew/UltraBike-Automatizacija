"""Shared PIMBO automation constants used across all supplier workflows."""

from __future__ import annotations

PIMBO_PRODUCTS_URL = "https://pim.bo.ultrabike.lt/dashboard/products"
IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp")
PRODUCT_PHOTO_UPLOAD_BATCH_SIZE = 10
PRODUCT_PHOTO_UPLOAD_BATCH_PAUSE_SECONDS = 1.0

STATUS_LABELS = ("Draft", "In Review", "Published", "Disabled")
STOCK_LABELS = ("Any", "In stock", "Out of stock")
COMPLETENESS_LABELS = ("<40%", "40–80%", "≥80%", "100%")
SORT_LABELS = ("Recent", "Least complete", "Most complete")
