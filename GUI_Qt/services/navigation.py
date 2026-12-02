"""Stable route navigation for the authenticated application shell."""

from PySide6.QtCore import Qt, QThread
from qfluentwidgets import InfoBar, InfoBarPosition


class NavigationService:
    def __init__(self, main_window):
        self.main = main_window

    def open(self, route_key: str) -> bool:
        main = self.main
        from GUI_Qt.routes import resolve_route_key, ROUTE_MODES
        mode = ROUTE_MODES.get(route_key)
        route_key = resolve_route_key(route_key)
        if route_key not in main.ROUTES:
            return False
        if not self.can_leave_current(route_key):
            self.restore_selection()
            return False
        try:
            screen = main._ensure_screen_created(route_key)
        except Exception as error:
            try:
                main.logger.error(
                    "Navigation", f"Could not open route {route_key}", exception=error
                )
            except Exception:
                pass
            InfoBar.error(
                title=main.i18n.tr("common.error"),
                content=main.i18n.tr("navigation.load_error"),
                orient=Qt.Orientation.Horizontal,
                isClosable=True,
                position=InfoBarPosition.TOP,
                duration=5000,
                parent=main,
            )
            self.restore_selection()
            return False
        if mode is not None and hasattr(screen, "select_mode"):
            if not screen.select_mode(mode):
                self.restore_selection()
                return False
        main._show_screen(screen)
        main._current_route = route_key
        try:
            main.settings.set("last_authenticated_route", route_key)
        except Exception:
            pass
        try:
            main.navigationInterface.setCurrentItem(route_key)
        except Exception:
            pass
        return True

    def confirm_unsaved_edits(self) -> bool:
        """Check only unsaved form edits on the current screen (used before logout/close)."""
        main = self.main
        stack = getattr(main, "content_stack", None)
        screen = stack.currentWidget() if stack is not None else None
        # Only prompt for form-level unsaved-changes guards (e.g. SettingsScreen),
        # not worker-busy guards which ShutdownService.confirm_stop() handles.
        if screen is None:
            return True
        if getattr(screen, "has_unsaved_changes", None):
            guard = getattr(screen, "request_navigation_away", None)
            if callable(guard):
                try:
                    return bool(guard())
                except Exception as error:
                    try:
                        main.logger.error(
                            "Navigation", "Unsaved-change guard failed", exception=error
                        )
                    except Exception:
                        pass
                    return False
        return True

    def can_leave_current(self, target_route: str | None = None) -> bool:
        main = self.main
        stack = getattr(main, "content_stack", None)
        screen = stack.currentWidget() if stack is not None else None
        guard = getattr(screen, "request_navigation_away", None)
        try:
            if callable(guard) and not guard():
                return False
            running = screen is not None and any(
                isinstance(value, QThread) and value.isRunning()
                for value in vars(screen).values()
            )
            owner_getter = getattr(main, "browser_lease_owner", None)
            owner = owner_getter() if callable(owner_getter) else None
            background_navigation = getattr(owner, "can_navigate_during_upload", None)
            can_view_background = bool(callable(background_navigation)
                                       and background_navigation(target_route)
                                       and (not running or screen is owner))
            if (running or owner is not None) and not can_view_background:
                InfoBar.warning(title=main.i18n.tr("common.warning"),
                    content=main.i18n.tr("browser.busy"), parent=main)
                return False
            return True
        except Exception as error:
            try:
                main.logger.error(
                    "Navigation", "Unsaved-change guard failed", exception=error
                )
            except Exception:
                pass
            return False

    def restore_selection(self) -> None:
        route = self.main._current_route
        if not route:
            return
        try:
            self.main.navigationInterface.setCurrentItem(route)
        except Exception:
            pass
