"""Compatibility helpers isolating qfluentwidgets private API patches and bounded browser teardown."""

from __future__ import annotations

import logging
import threading
from typing import Callable

from qfluentwidgets import MessageBox

_logger = logging.getLogger(__name__)


def install_navigation_click_guard(
    item,
    route_key: str,
    handler: Callable[[object, str, bool, bool], None],
) -> bool:
    """Replace QFluentWidgets NavigationTreeWidget's private _onClicked hook safely.

    Returns True if installed, False if QFluentWidgets changed its private API
    (in which case library default behavior is preserved and logged).
    """
    try:
        original_handler = getattr(item, "_onClicked", None)
        item_widget = getattr(item, "itemWidget", None)
        if original_handler is None or item_widget is None:
            return False
        item_widget.itemClicked.disconnect(original_handler)
    except Exception as exc:
        _logger.debug("Navigation click guard skipped for %s: %s", route_key, exc)
        return False

    try:
        def callback(triggered=False, click_arrow=False, nav_item=item, key=route_key):
            handler(nav_item, key, bool(triggered), bool(click_arrow))

        item._ultrabike_click_guard = callback
        item_widget.itemClicked.connect(callback)
        return True
    except Exception as exc:
        _logger.warning("Reconnecting default navigation handler for %s: %s", route_key, exc)
        try:
            item_widget.itemClicked.connect(original_handler)
        except Exception:
            pass
        return False


def show_fluent_warning(parent, title: str, content: str) -> None:
    """Display a modal Fluent warning dialog with a single OK button."""
    dialog = MessageBox(str(title), str(content), parent)
    dialog.cancelButton.hide()
    dialog.exec()


def prompt_fluent_password(
    parent,
    title: str,
    prompt_text: str,
    *,
    ok_text: str | None = None,
    cancel_text: str | None = None,
) -> tuple[str, bool]:
    """Display a themed Fluent password input dialog (replaces raw QInputDialog)."""
    from qfluentwidgets import BodyLabel, MessageBoxBase, PasswordLineEdit, SubtitleLabel

    class _PasswordDialog(MessageBoxBase):
        def __init__(self):
            super().__init__(parent)
            self.viewLayout.addWidget(SubtitleLabel(str(title), self))
            label = BodyLabel(str(prompt_text), self)
            label.setWordWrap(True)
            self.viewLayout.addWidget(label)
            self.password_edit = PasswordLineEdit(self)
            self.password_edit.setMinimumWidth(320)
            self.password_edit.returnPressed.connect(self.accept)
            self.viewLayout.addWidget(self.password_edit)
            if ok_text:
                self.yesButton.setText(str(ok_text))
            if cancel_text:
                self.cancelButton.setText(str(cancel_text))
            self.widget.setMinimumWidth(380)

        def showEvent(self, event):
            super().showEvent(event)
            self.password_edit.setFocus()

    dialog = _PasswordDialog()
    accepted = bool(dialog.exec())
    return dialog.password_edit.text(), accepted


def quit_driver_bounded(driver, timeout: float = 3.0) -> None:
    """Call driver.quit() on a daemon thread with a bounded wait so a hung ChromeDriver never freezes Qt."""
    if driver is None:
        return

    def _quit() -> None:
        try:
            driver.quit()
        except Exception:
            pass

    thread = threading.Thread(target=_quit, name="ultrabike-driver-quit", daemon=True)
    thread.start()
    thread.join(timeout=max(0.1, float(timeout)))
