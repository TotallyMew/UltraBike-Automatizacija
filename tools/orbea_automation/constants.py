"""Shared version and host constants for Orbea automation modules."""

from __future__ import annotations

DESCRIPTION_CAPTURE_VERSION = 3
SPECIFICATIONS_CAPTURE_VERSION = 2
PHOTOS_CAPTURE_VERSION = 2
WEBSITE_LOOKUP_VERSION = 3

ORBEA_HOST = "cms.orbea.com"
ORBEA_PAGE_HOSTS = {ORBEA_HOST, "www.orbea.com"}
ORBEA_ASSET_ROOT = f"https://{ORBEA_HOST}/custom"
