"""
Top Bar Widget
Displays live ambient timer, active jobs, PIMBO browser status, and user menu.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QMenu, QWidget
from qfluentwidgets import FluentIcon, PushButton, isDarkTheme, qconfig

from GUI_Qt.styles.theme_config import (
    COLORS,
    SPACING,
    get_accent_colors,
    get_status_text_color,
    get_subtle_border,
    get_subtle_item_hover_bg,
    get_surface_color,
    get_text_color,
    rgba_from_hex,
)
from GUI_Qt.widgets.workspace import connect_signal


class TopBar(QWidget):
    """Top bar with ambient timer, running jobs, PIMBO browser pill, and user menu."""

    BROWSER_STATES = ("connected", "busy", "reconnecting", "disconnected")

    def __init__(
        self,
        user_text,
        on_reconnect,
        on_logout,
        tr=None,
        parent=None,
        on_account=None,
        on_settings=None,
        on_activity=None,
        on_timer=None,
    ):
        super().__init__(parent)

        self.user_text = user_text
        self.on_reconnect_callback = on_reconnect
        self.on_logout_callback = on_logout
        self.on_account_callback = on_account
        self.on_settings_callback = on_settings
        self.on_activity_callback = on_activity
        self.on_timer_callback = on_timer
        self.running_jobs = 0
        self.browser_state = "disconnected"
        self._timer_state: str | None = None
        self._timer_text: str = ""
        self._t = tr or (lambda k, **kw: k.format(**kw) if kw else k)

        self._init_ui()

    def _init_ui(self):
        """Initialize UI components."""
        self.setObjectName("TopBar")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(SPACING["xl"], SPACING["md"], SPACING["xl"], SPACING["md"])
        layout.setSpacing(SPACING["sm"])

        # Ambient controls stay aligned on the right so page titles breathe on the left.
        layout.addStretch()

        # Ambient running/paused Earnings timer pill
        self.timer_pill = PushButton(FluentIcon.STOP_WATCH, "", self)
        self.timer_pill.setObjectName("timerPill")
        self.timer_pill.setVisible(False)
        if callable(self.on_timer_callback):
            self.timer_pill.clicked.connect(self.on_timer_callback)
        layout.addWidget(self.timer_pill)

        # Running jobs pill (distinct icon from browser reconnect)
        self.activity_button = PushButton(FluentIcon.PLAY, "", self)
        self.activity_button.setObjectName("activityIndicator")
        self.activity_button.setVisible(False)
        if callable(self.on_activity_callback):
            self.activity_button.clicked.connect(self.on_activity_callback)
        layout.addWidget(self.activity_button)

        # Live PIMBO browser connection status pill (click to reconnect)
        self.browser_button = PushButton("", self)
        self.browser_button.setObjectName("browserStatusPill")
        self.browser_button.clicked.connect(self.on_reconnect_callback)
        # Backwards-compatible alias for callers/tests referencing reconnect_button.
        self.reconnect_button = self.browser_button
        layout.addWidget(self.browser_button)

        self.user_button = PushButton("", self)
        self.user_button.setObjectName("accountMenu")
        self.user_menu = QMenu(self.user_button)
        self.account_action = self.user_menu.addAction("")
        if callable(self.on_account_callback):
            self.account_action.triggered.connect(self.on_account_callback)
        self.settings_action = self.user_menu.addAction("")
        if callable(self.on_settings_callback):
            self.settings_action.triggered.connect(self.on_settings_callback)
        self.user_menu.addSeparator()
        self.logout_action = self.user_menu.addAction("")
        self.logout_action.triggered.connect(self.on_logout_callback)
        self.user_button.setMenu(self.user_menu)
        layout.addWidget(self.user_button)

        self.setLayout(layout)

        self._apply_theme()
        connect_signal(qconfig.themeChangedFinished, self, self._apply_theme)
        self.retranslate_ui()

    def _browser_state_colors(self, is_dark: bool) -> tuple[str, str]:
        if self.browser_state == "connected":
            fg = get_status_text_color("success", is_dark)
            bg = rgba_from_hex(COLORS["success"], 0.14 if is_dark else 0.10)
        elif self.browser_state in ("busy", "reconnecting"):
            fg = get_status_text_color("warning", is_dark)
            bg = rgba_from_hex(COLORS["warning"], 0.16 if is_dark else 0.12)
        else:
            fg = get_status_text_color("error", is_dark)
            bg = rgba_from_hex(COLORS["error"], 0.16 if is_dark else 0.10)
        return fg, bg

    def _timer_pill_colors(self, is_dark: bool) -> tuple[str, str]:
        if self._timer_state == "running":
            fg = get_status_text_color("success", is_dark)
            bg = rgba_from_hex(COLORS["success"], 0.14 if is_dark else 0.10)
        else:
            fg = get_status_text_color("warning", is_dark)
            bg = rgba_from_hex(COLORS["warning"], 0.16 if is_dark else 0.12)
        return fg, bg

    def _apply_theme(self, *_args):
        is_dark = isDarkTheme()
        bg_color = get_surface_color(is_dark, "canvas")
        surface = get_surface_color(is_dark, "surface")
        hover_bg = get_subtle_item_hover_bg(is_dark)
        border = get_subtle_border(is_dark)
        text_primary = get_text_color(is_dark, "primary")
        accent = get_accent_colors(is_dark)["base"]
        accent_soft = rgba_from_hex(accent, 0.16 if is_dark else 0.08)
        browser_fg, browser_bg = self._browser_state_colors(is_dark)
        timer_fg, timer_bg = self._timer_pill_colors(is_dark)

        self.setStyleSheet(
            f"""
            #TopBar {{
                background-color: {bg_color};
            }}
            #TopBar PushButton#accountMenu {{
                color: {text_primary};
                background: {surface};
                border: 1px solid {border};
                border-radius: 7px;
                padding: 6px 12px;
                font-weight: 500;
            }}
            #TopBar PushButton#accountMenu:hover {{
                background-color: {hover_bg};
            }}
            #TopBar PushButton#activityIndicator {{
                color: {accent};
                background-color: {accent_soft};
                border: 1px solid {rgba_from_hex(accent, 0.45)};
                border-radius: 7px;
                padding: 6px 10px;
                font-weight: 600;
            }}
            #TopBar PushButton#activityIndicator:hover {{
                background-color: {rgba_from_hex(accent, 0.24 if is_dark else 0.14)};
            }}
            #TopBar PushButton#browserStatusPill {{
                color: {browser_fg};
                background-color: {browser_bg};
                border: 1px solid {rgba_from_hex(browser_fg, 0.40)};
                border-radius: 7px;
                padding: 6px 11px;
                font-weight: 600;
            }}
            #TopBar PushButton#browserStatusPill:hover {{
                border-color: {browser_fg};
            }}
            #TopBar PushButton#timerPill {{
                color: {timer_fg};
                background-color: {timer_bg};
                border: 1px solid {rgba_from_hex(timer_fg, 0.40)};
                border-radius: 7px;
                padding: 6px 11px;
                font-weight: 600;
            }}
            #TopBar PushButton#timerPill:hover {{
                border-color: {timer_fg};
            }}
            """
        )

    def _safe_tr(self, key: str, fallback: str, **kwargs) -> str:
        value = self._t(key, **kwargs)
        if value == key:
            return fallback.format(**kwargs) if kwargs else fallback
        return value

    def _render_browser_pill(self) -> None:
        state_fallbacks = {
            "connected": "PIMBO connected",
            "busy": "PIMBO busy",
            "reconnecting": "Reconnecting…",
            "disconnected": "PIMBO offline",
        }
        label = self._safe_tr(
            f"topbar.browser.{self.browser_state}",
            state_fallbacks.get(self.browser_state, "PIMBO"),
        )
        self.browser_button.setText(f"● {label}")
        reconnect = self._t("topbar.reconnect")
        self.browser_button.setToolTip(f"{label} — {reconnect} (Ctrl+Shift+R)")
        self.browser_button.setAccessibleName(f"{label}. {reconnect}")
        self.browser_button.setAccessibleDescription(self._t("topbar.reconnect.description"))

    def _render_activity_pill(self) -> None:
        self.activity_button.setVisible(self.running_jobs > 0)
        pill_text = self._safe_tr(
            "topbar.activity.running",
            "{count} running",
            count=self.running_jobs,
        )
        activity_tip = self._t("topbar.activity", count=self.running_jobs)
        self.activity_button.setText(pill_text)
        self.activity_button.setToolTip(activity_tip)
        self.activity_button.setAccessibleName(activity_tip)

    def _render_timer_pill(self) -> None:
        active = self._timer_state in ("running", "paused") and bool(self._timer_text)
        self.timer_pill.setVisible(active)
        if not active:
            return
        if self._timer_state == "paused":
            paused_label = self._safe_tr("topbar.timer.paused", "Paused")
            self.timer_pill.setText(f"{self._timer_text} ({paused_label})")
        else:
            self.timer_pill.setText(self._timer_text)
        tip = self._safe_tr("topbar.timer.tooltip", "Active work timer — click to open Earnings")
        self.timer_pill.setToolTip(tip)
        self.timer_pill.setAccessibleName(f"{self.timer_pill.text()} — {tip}")

    def retranslate_ui(self):
        self.user_button.setText(self._t("topbar.logged_in", user=self.user_text))
        self.user_button.setAccessibleName(self._t("topbar.account_menu"))
        self._render_browser_pill()
        self._render_activity_pill()
        self._render_timer_pill()
        self.account_action.setText(self._t("nav.account"))
        self.settings_action.setText(self._t("nav.settings"))
        self.logout_action.setText(self._t("topbar.logout"))

    def update_user(self, user_text):
        """Update displayed user text."""
        self.user_text = user_text
        self.user_button.setText(self._t("topbar.logged_in", user=user_text))

    def update_running_jobs(self, count: int) -> None:
        self.running_jobs = max(0, int(count))
        self._render_activity_pill()

    def update_browser_status(self, state: str) -> None:
        normalized = str(state or "disconnected").strip().lower()
        if normalized not in self.BROWSER_STATES:
            normalized = "disconnected"
        if normalized != self.browser_state:
            self.browser_state = normalized
            self._apply_theme()
        self._render_browser_pill()

    def update_timer_status(self, state: str | None, formatted_time: str = "") -> None:
        normalized = state if state in ("running", "paused") else None
        changed = normalized != self._timer_state
        self._timer_state = normalized
        self._timer_text = str(formatted_time or "")
        if changed:
            self._apply_theme()
        self._render_timer_pill()
