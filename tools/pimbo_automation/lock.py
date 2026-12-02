"""Shared reentrant locks protecting Selenium WebDriver instances from concurrent access."""

from __future__ import annotations

import threading
import weakref

# Legacy global lock kept for compatibility with callers without a driver handle.
PIMBO_AUTOMATION_LOCK = threading.RLock()

_REGISTRY_LOCK = threading.Lock()
_DRIVER_LOCKS: dict[int, tuple[object, threading.RLock]] = {}


def _cleanup_driver_lock(driver_id: int) -> None:
    with _REGISTRY_LOCK:
        _DRIVER_LOCKS.pop(driver_id, None)


def pimbo_driver_lock(driver: object | None) -> threading.RLock:
    """Return a reentrant lock scoped to a specific WebDriver instance.

    Two threads sharing the same driver (e.g. MainWindow.driver) serialize
    cleanly on the same RLock, while parallel browser-pool workers driving
    separate WebDriver instances continue to run concurrently.
    """
    if driver is None:
        return PIMBO_AUTOMATION_LOCK
    driver_id = id(driver)
    with _REGISTRY_LOCK:
        entry = _DRIVER_LOCKS.get(driver_id)
        if entry is not None:
            ref, lock = entry
            if ref is None or (callable(ref) and ref() is driver):
                return lock
        lock = threading.RLock()
        try:
            ref = weakref.ref(driver, lambda _r, key=driver_id: _cleanup_driver_lock(key))
        except TypeError:
            ref = None
        _DRIVER_LOCKS[driver_id] = (ref, lock)
        return lock
