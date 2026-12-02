"""Shared Selenium browser lifecycle and cooperative lease management."""

from __future__ import annotations

import threading

from PySide6.QtCore import Qt
from qfluentwidgets import InfoBar, InfoBarPosition


class BrowserSessionService:
    """Manages shared Selenium driver liveness, reconnection, and single-owner leasing."""

    def __init__(self, main_window):
        self.main = main_window
        self._lease_lock = threading.Lock()
        self._lease_owner = None

    def sync_topbar_status(self, explicit_state: str | None = None) -> None:
        """Push current browser connection/lease state to TopBar without Selenium RPC."""
        top_bar = getattr(self.main, "top_bar", None)
        if top_bar is None or not hasattr(top_bar, "update_browser_status"):
            return
        if explicit_state is not None:
            state = explicit_state
        else:
            existing = getattr(self.main, "_reconnect_worker", None)
            if existing is not None and existing.isRunning():
                state = "reconnecting"
            elif self.lease_owner() is not None:
                state = "busy"
            elif getattr(self.main, "driver", None) is not None:
                state = "connected"
            else:
                state = "disconnected"
        try:
            top_bar.update_browser_status(state)
        except Exception:
            pass

    def try_acquire_lease(self, owner) -> bool:
        """Return True when *owner* may exclusively use the shared driver."""
        acquired = False
        with self._lease_lock:
            if self._lease_owner in (None, owner):
                self._lease_owner = owner
                acquired = True
        if acquired:
            self.sync_topbar_status("busy")
        return acquired

    def release_lease(self, owner) -> None:
        """Release a lease held by *owner* without disturbing another tool."""
        released = False
        with self._lease_lock:
            if self._lease_owner == owner:
                self._lease_owner = None
                released = True
        if released:
            self.sync_topbar_status()

    def lease_owner(self):
        with self._lease_lock:
            return self._lease_owner

    def is_driver_alive(self) -> bool:
        """Best-effort check whether the current Selenium driver is still usable."""
        if not self.main.driver:
            return False
        try:
            _ = self.main.driver.current_url
            return True
        except Exception:
            try:
                self.main.driver = None
            except Exception:
                pass
            return False

    def close_driver(self, timeout: float = 3.0) -> None:
        """Quit and clear the shared Selenium driver within a bounded timeout."""
        if self.main.driver:
            from GUI_Qt.styles.fluent_compat import quit_driver_bounded

            quit_driver_bounded(self.main.driver, timeout=timeout)
            self.main.driver = None
        self.sync_topbar_status("disconnected")

    def reconnect(self) -> None:
        """Recreate Selenium driver and re-login using the 24h session, if available."""
        from Database.SessionManager import SessionManager
        from GUI_Qt.workers.login_workers import PimboLoginWorker

        existing = getattr(self.main, "_reconnect_worker", None)
        if existing is not None and existing.isRunning():
            return
        if self.lease_owner() is not None:
            InfoBar.warning(
                title=self.main.i18n.tr("common.warning"),
                content=self.main.i18n.tr("browser.busy"),
                orient=Qt.Orientation.Horizontal,
                isClosable=True,
                position=InfoBarPosition.TOP,
                duration=3000,
                parent=self.main,
            )
            return

        if self.is_driver_alive():
            self.sync_topbar_status("connected")
            InfoBar.success(
                title=self.main.i18n.tr("topbar.reconnect.ok.title"),
                content=self.main.i18n.tr("topbar.reconnect.ok.content"),
                orient=Qt.Orientation.Horizontal,
                isClosable=True,
                position=InfoBarPosition.TOP,
                duration=2000,
                parent=self.main,
            )
            return

        try:
            email, password = SessionManager(self.main.db).get_credentials_from_session()
        except Exception as error:
            email, password = "", ""
            session_error = str(error)
        else:
            session_error = ""
        if not (email and password):
            InfoBar.error(
                title=self.main.i18n.tr("topbar.reconnect.title"),
                content=session_error or self.main.i18n.tr("topbar.reconnect.no_session"),
                orient=Qt.Orientation.Horizontal,
                isClosable=True,
                position=InfoBarPosition.TOP,
                duration=4000,
                parent=self.main,
            )
            return

        worker = PimboLoginWorker(
            email,
            password,
            self.main.settings.get_browser_choice() or "Chrome",
            self.main.credential_manager,
            self.main.i18n.tr,
        )

        def _done(success: bool, message: str, driver):
            if success:
                self.main.driver = driver
                self.main.current_user = email
                self.main.refresh_topbar_user()
                self.sync_topbar_status("connected")
                InfoBar.success(
                    title=self.main.i18n.tr("topbar.reconnect.title"),
                    content=message,
                    orient=Qt.Orientation.Horizontal,
                    isClosable=True,
                    position=InfoBarPosition.TOP,
                    duration=2500,
                    parent=self.main,
                )
            else:
                self.sync_topbar_status("disconnected")
                if message == self.main.i18n.tr("login.invalid_credentials"):
                    message = self.main.i18n.tr("topbar.reconnect.login_failed")
                InfoBar.error(
                    title=self.main.i18n.tr("topbar.reconnect.title"),
                    content=message,
                    orient=Qt.Orientation.Horizontal,
                    isClosable=True,
                    position=InfoBarPosition.TOP,
                    duration=4000,
                    parent=self.main,
                )

        worker.result.connect(_done)
        worker.finished.connect(worker.deleteLater)
        worker.start()
        # Keep worker reference on MainWindow so ShutdownService discovers it.
        self.main._reconnect_worker = worker
        self.sync_topbar_status("reconnecting")
