"""Reusable theme-aware empty states, table empty stacks, and debounced search helpers."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QStackedWidget, QVBoxLayout, QWidget
from qfluentwidgets import (
    BodyLabel,
    CaptionLabel,
    FluentIcon,
    IconWidget,
    PushButton,
    StrongBodyLabel,
    isDarkTheme,
    qconfig,
)

from GUI_Qt.styles.theme_config import (
    RADII,
    SPACING,
    get_subtle_border,
    get_surface_color,
    get_text_color,
)
from GUI_Qt.widgets.workspace import connect_signal


class EmptyStateWidget(QWidget):
    """Intentional empty-state panel with icon, heading, guidance, and optional action."""

    def __init__(
        self,
        title: str = "",
        description: str = "",
        *,
        icon=FluentIcon.SEARCH,
        action_text: str = "",
        on_action: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.setObjectName("emptyStateWidget")
        self._action_cb = on_action

        outer = QVBoxLayout(self)
        outer.setContentsMargins(SPACING["xl"], SPACING["xl"], SPACING["xl"], SPACING["xl"])
        outer.setSpacing(SPACING["sm"])
        outer.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.icon_widget = IconWidget(icon, self)
        self.icon_widget.setFixedSize(32, 32)
        outer.addWidget(self.icon_widget, 0, Qt.AlignmentFlag.AlignHCenter)

        self.title_label = StrongBodyLabel(title, self)
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title_label.setWordWrap(True)
        outer.addWidget(self.title_label)

        self.description_label = CaptionLabel(description, self)
        self.description_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.description_label.setWordWrap(True)
        self.description_label.setMaximumWidth(420)
        self.description_label.setProperty("tone", "secondary")
        outer.addWidget(self.description_label, 0, Qt.AlignmentFlag.AlignHCenter)

        self.action_button = PushButton(action_text, self)
        self.action_button.setVisible(bool(action_text and callable(on_action)))
        if callable(on_action):
            self.action_button.clicked.connect(on_action)
        outer.addWidget(self.action_button, 0, Qt.AlignmentFlag.AlignHCenter)

        self._apply_theme()
        connect_signal(qconfig.themeChangedFinished, self, self._apply_theme)

    def _apply_theme(self, *_args) -> None:
        dark = isDarkTheme()
        bg = get_surface_color(dark, "alternate")
        border = get_subtle_border(dark)
        text = get_text_color(dark, "primary")
        secondary = get_text_color(dark, "secondary")
        self.setStyleSheet(
            f"""
            QWidget#emptyStateWidget {{
                background-color: {bg};
                border: 1px dashed {border};
                border-radius: {RADII['md']}px;
            }}
            QWidget#emptyStateWidget StrongBodyLabel {{
                color: {text};
                background: transparent;
                border: none;
            }}
            QWidget#emptyStateWidget CaptionLabel {{
                color: {secondary};
                background: transparent;
                border: none;
            }}
            """
        )

    def set_content(
        self,
        title: str,
        description: str = "",
        *,
        action_text: str = "",
        on_action: Callable[[], None] | None = None,
    ) -> None:
        self.title_label.setText(str(title))
        self.description_label.setText(str(description))
        self.description_label.setVisible(bool(description))
        if on_action is not None:
            try:
                self.action_button.clicked.disconnect()
            except (RuntimeError, TypeError):
                pass
            self._action_cb = on_action
            self.action_button.clicked.connect(on_action)
        self.action_button.setText(str(action_text))
        self.action_button.setVisible(bool(action_text and callable(self._action_cb)))


class TableEmptyStack(QStackedWidget):
    """Swaps cleanly between a data table and a contextual EmptyStateWidget."""

    def __init__(
        self,
        table: QWidget,
        title: str = "",
        description: str = "",
        *,
        icon=FluentIcon.SEARCH,
        action_text: str = "",
        on_action: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.table = table
        self.empty_state = EmptyStateWidget(
            title,
            description,
            icon=icon,
            action_text=action_text,
            on_action=on_action,
            parent=self,
        )
        self.addWidget(self.empty_state)
        self.addWidget(self.table)
        self.setCurrentWidget(self.empty_state)

    def set_empty(
        self,
        is_empty: bool,
        *,
        title: str | None = None,
        description: str | None = None,
        action_text: str | None = None,
        on_action: Callable[[], None] | None = None,
    ) -> None:
        if title is not None:
            self.empty_state.set_content(
                title,
                description if description is not None else "",
                action_text=action_text if action_text is not None else "",
                on_action=on_action,
            )
        self.setCurrentWidget(self.empty_state if is_empty else self.table)


def bind_debounced_search(
    line_edit,
    callback: Callable[[], None],
    *,
    delay_ms: int = 200,
    enable_clear_button: bool = True,
) -> QTimer:
    """Connect a search LineEdit with debounce + optional clear button."""
    if enable_clear_button and hasattr(line_edit, "setClearButtonEnabled"):
        try:
            line_edit.setClearButtonEnabled(True)
        except Exception:
            pass
    timer = QTimer(line_edit)
    timer.setSingleShot(True)
    timer.setInterval(max(50, int(delay_ms)))
    timer.timeout.connect(callback)
    line_edit.textChanged.connect(lambda *_args: timer.start())
    line_edit._debounce_timer = timer
    return timer
