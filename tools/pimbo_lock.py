"""Backwards-compatible facade re-exporting PIMBO driver locks."""

from __future__ import annotations

from tools.pimbo_automation.lock import (
    PIMBO_AUTOMATION_LOCK,
    _DRIVER_LOCKS,
    _REGISTRY_LOCK,
    _cleanup_driver_lock,
    pimbo_driver_lock,
)

__all__ = [
    "PIMBO_AUTOMATION_LOCK",
    "pimbo_driver_lock",
]
