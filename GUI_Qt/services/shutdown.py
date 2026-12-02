"""Cooperative worker discovery and shutdown for the main window."""

from PySide6.QtCore import QThread
from qfluentwidgets import MessageBox


class ShutdownService:
    SCREEN_ATTRIBUTES = (
        "product_lookup_screen",
        "brand_url_screen",
        "brand_image_screen",
        "orbea_screen",
        "kross_screen",
        "factor_screen",
    )

    def __init__(self, main_window):
        self.main = main_window

    def iter_workers(self, include_orbea: bool = True):
        seen = set()
        for value in vars(self.main).values():
            if isinstance(value, QThread) and value.isRunning():
                seen.add(id(value))
                yield self.main, value
        for attribute in self.SCREEN_ATTRIBUTES:
            screen = getattr(self.main, attribute, None)
            if screen is None or (
                screen is getattr(self.main, "orbea_screen", None) and not include_orbea
            ):
                continue
            nested = getattr(screen, "iter_workers", None)
            values = list(vars(screen).values())
            if callable(nested):
                values.extend(nested())
            for value in values:
                if isinstance(value, QThread) and id(value) not in seen and value.isRunning():
                    seen.add(id(value))
                    yield screen, value
        login = getattr(self.main, "login_screen", None)
        if login is not None:
            for value in vars(login).values():
                if isinstance(value, QThread) and id(value) not in seen and value.isRunning():
                    seen.add(id(value))
                    yield login, value

    def confirm_stop(self) -> bool:
        if not any(True for _ in self.iter_workers(include_orbea=True)):
            return True
        dialog = MessageBox(
            self.main.i18n.tr("shutdown.confirm.title"),
            self.main.i18n.tr("shutdown.confirm.content"),
            self.main,
        )
        dialog.yesButton.setText(self.main.i18n.tr("shutdown.confirm.stop"))
        dialog.cancelButton.setText(self.main.i18n.tr("common.cancel"))
        try:
            dialog.cancelButton.setFocus()
        except Exception:
            pass
        return bool(dialog.exec())

    def stop_workers(self, wait_ms: int = 5000) -> bool:
        workers = list(self.iter_workers(include_orbea=False))
        for screen, worker in workers:
            if getattr(worker, "is_login_worker", False):
                try:
                    worker.request_stop()
                except Exception:
                    return False
                continue
            shutdown = getattr(screen, "shutdown", None)
            if callable(shutdown):
                try:
                    if not shutdown(wait_ms=wait_ms):
                        return False
                    continue
                except Exception:
                    return False
            stopper = getattr(worker, "request_stop", None) or getattr(worker, "stop", None)
            try:
                stopper() if callable(stopper) else worker.requestInterruption()
            except Exception:
                return False
        for _screen, worker in workers:
            if not worker.isRunning():
                continue
            login_worker = bool(getattr(worker, "is_login_worker", False))
            first_wait = min(max(0, int(wait_ms)), 1500) if login_worker else max(0, int(wait_ms))
            if worker.wait(first_wait):
                continue
            if not login_worker:
                return False

            # WebDriver startup/navigation can be inside an uninterruptible
            # native call. Never call QThread.terminate() (which can wedge C++
            # locks/GIL); instead detach the temporary login worker with a
            # warning so shutdown can proceed cleanly.
            try:
                worker.requestInterruption()
                try:
                    worker.setParent(None)
                except Exception:
                    pass
                detached = getattr(self.main, "_detached_workers", None)
                if detached is None:
                    detached = []
                    self.main._detached_workers = detached
                detached.append(worker)
                logger = getattr(self.main, "logger", None)
                if logger is not None:
                    logger.log(
                        "ShutdownService",
                        "Detached a blocked PIMBO login check during shutdown",
                    )
            except Exception:
                return False
        return True
