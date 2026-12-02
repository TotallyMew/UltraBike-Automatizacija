"""Earnings tracker UI: entries, timer, goals, forecasts, and exports."""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from PySide6.QtCore import QDate, QEvent, QPoint, QRectF, QSize, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen, QPixmap, QTextCharFormat
from PySide6.QtMultimedia import QSoundEffect
from PySide6.QtWidgets import (
    QAbstractItemView,
    QAbstractSpinBox,
    QCalendarWidget,
    QCheckBox,
    QDateEdit,
    QDateTimeEdit,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLayout,
    QProgressBar,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QTabBar,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QTableView,
    QToolButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    Action,
    BodyLabel,
    CaptionLabel,
    CheckBox,
    ComboBox,
    DateEdit as FluentDateEdit,
    DoubleSpinBox as FluentDoubleSpinBox,
    FluentIcon,
    InfoBar,
    InfoBarPosition,
    LineEdit,
    MessageBox,
    PrimaryPushButton,
    PushButton,
    RoundMenu,
    ScrollArea,
    SpinBox as FluentSpinBox,
    StrongBodyLabel,
    TitleLabel,
    isDarkTheme,
    qconfig,
)

from GUI_Qt.components.dialogs import DestructiveActionDialog
from GUI_Qt.styles.fluent_compat import show_fluent_warning
from GUI_Qt.styles.screen_theme import CARD_MARGINS, apply_screen_theme, enforce_transparent_labels
from GUI_Qt.styles.theme_config import (
    COLORS,
    COMPONENT_COLORS,
    FONTS,
    PADDINGS,
    RADII,
    SIZES,
    SPACING,
    get_danger_tint,
    get_quest_palette,
    get_dialog_button_style,
    get_dialog_danger_button_style,
    get_dialog_section_style,
    get_dialog_table_style,
    get_calendar_popup_style,
    get_form_dialog_style,
    get_form_input_style,
    get_accent_colors,
    get_activity_heatmap_colors,
    get_selection_bg,
    get_status_text_color,
    get_subtle_border,
    get_subtle_item_hover_bg,
    get_surface_color,
    get_text_color,
    rgba_from_hex,
)
from GUI_Qt.widgets.ResponsiveWidget import ResponsiveWidget
from Managers.EarningsManager import (
    ActiveGoalError,
    ActiveSessionError,
    EarningsManager,
    GoalStatus,
    ProductType,
    QuestKind,
)


from GUI_Qt.earnings.presentation import (
    PRODUCT_TYPES, duration, goal_level_state, goal_progress_state, local_datetime, money,
)
from GUI_Qt.earnings.widgets import (
    ActivityHeatmap, ActivityLegend, ActivityMetricTile, AnimatedSubmitButton,
    BatchProgressTicks, EarningsBurstBadge,
    EarningsChart, FluentCalendarWidget, GoalMilestoneBar, MetricCard, ProjectionMetric,
    PerformanceTargetWidget, QuestCelebrationOverlay, QuestProgressWidget,
    apply_earnings_datetime_theme, configure_earnings_datetime_edit,
)
from GUI_Qt.earnings.dialogs import (
    BrandManagerDialog, BrandNameDialog, BulkEarningEditDialog,
    EarningEntryDialog, EarningsSettingsDialog, GoalAdjustmentDialog, GoalDialog,
    QuestPickerDialog, SessionRecapDialog, UploadEarningsDialog,
)
from GUI_Qt.earnings.bulk_add import BulkEarningAddDialog
from GUI_Qt.earnings.panels import (
    build_activity_block,
    build_analytics_panels,
    build_entry_panel,
    build_goal_panel,
    build_goal_quest_panel,
    build_history_panel,
    build_metrics_strip,
    build_performance_panel,
    build_projection_panel,
    build_recent_card,
    build_timer_panel,
    build_trend_panel,
    make_surface,
)
from GUI_Qt.earnings.theme import apply_earnings_goal_theme, apply_earnings_theme
from GUI_Qt.widgets.workspace import (
    Disclosure,
    WorkspaceColumns,
    bind_text,
    card as workspace_card,
    connect_signal,
    heading,
)
from Utilities.EarningsExporter import export_earnings_workbook
from Utilities.ResourcePaths import resource_path


class _EarningsExportWorker(QThread):
    """Build and write the earnings Excel workbook off the GUI thread."""

    succeeded = Signal(str)
    failed = Signal(str)

    def __init__(
        self,
        service: EarningsManager,
        path: str,
        entries: list[dict[str, Any]] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._service = service
        self._path = path
        self._entries = list(entries) if entries is not None else None

    def run(self) -> None:
        try:
            entries = (
                self._entries
                if self._entries is not None
                else self._service.list_entries()
            )
            sessions = self._service.list_sessions()
            goals = self._service.list_goals()
            summary = self._service.summary()
            projections = self._service.income_projections(
                effective_hourly_cents=summary["effective_hourly_cents"]
            )
            export_earnings_workbook(
                self._path, entries, sessions, goals, summary, projections
            )
            self.succeeded.emit(self._path)
        except Exception as error:
            self.failed.emit(str(error))


class EarningsScreen(ResponsiveWidget):
    def __init__(self, main_window, parent=None):
        super().__init__(parent)
        self.main = main_window
        self.service: EarningsManager = getattr(
            main_window, "earnings_manager", EarningsManager(main_window.db, main_window.settings)
        )
        self._entries: list[dict[str, Any]] = []
        self._sessions_count = 0
        self._last_expired_session = None
        self._engagement_settings = self.service.engagement_settings()
        self._quest_observed_session_id: int | None = None
        self._quest_observed_checkpoints = 0
        self._quest_observed_complete = False
        self._quest_observed_bonus_complete = False
        self._date_manually_edited = False
        self._export_worker: _EarningsExportWorker | None = None
        self._init_ui()
        self._success_sound = QSoundEffect(self)
        self._success_sound.setSource(
            QUrl.fromLocalFile(str(resource_path("Assets/Sounds/earnings_success.wav")))
        )
        self._success_sound.setVolume(self.service.celebration_sound_volume() / 100.0)
        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(500)
        self._tick_timer.timeout.connect(self._timer_tick)
        connect_signal(qconfig.themeChangedFinished, self, self._apply_theme)
        if hasattr(self.main.i18n, "languageChanged"):
            connect_signal(self.main.i18n.languageChanged, self, self._refresh_recent)
        self.refresh_all()
        self.retranslate_ui()

    def _sync_tick_timer(self, active: bool | None = None) -> None:
        if active is None:
            try:
                snapshot = self.service.timer_snapshot()
                active = snapshot is not None and snapshot.status == "running"
            except Exception:
                active = False
        if active and self.isVisible():
            if not self._tick_timer.isActive():
                self._tick_timer.start()
        elif self._tick_timer.isActive():
            self._tick_timer.stop()

    def showEvent(self, event):
        super().showEvent(event)
        self._timer_tick()

    def hideEvent(self, event):
        if self._tick_timer.isActive():
            self._tick_timer.stop()
        super().hideEvent(event)

    def _init_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        self.scroll = ScrollArea(self)
        self.scroll.setWidgetResizable(True)
        root.addWidget(self.scroll)
        self.content = QWidget()
        self.scroll.setWidget(self.content)
        layout = QVBoxLayout(self.content)
        layout.setContentsMargins(32, 24, 32, 24)
        layout.setSpacing(16)

        self.header_layout = QGridLayout()
        self.header_layout.setHorizontalSpacing(8)
        self.header_layout.setVerticalSpacing(8)
        self.title = TitleLabel("Earnings")
        self.brands_button = PushButton("Brands")
        self.brands_button.setObjectName("earningsHeaderAction")
        self.brands_button.clicked.connect(self._manage_brands)
        self.settings_button = PushButton("Settings")
        self.settings_button.setObjectName("earningsHeaderAction")
        self.settings_button.clicked.connect(self._settings)
        self.export_button = PushButton("Export")
        self.export_button.setObjectName("earningsHeaderAction")
        self.export_menu = RoundMenu(parent=self.export_button)
        self.export_menu.setObjectName("earningsExportMenu")
        self.export_menu.setAccessibleName("Export options")
        self.export_menu.setMinimumWidth(248)
        self.export_filtered_action = Action(
            FluentIcon.FILTER, "Export filtered records", self.export_menu
        )
        self.export_all_action = Action(
            FluentIcon.SAVE_AS, "Export all records", self.export_menu
        )
        self.export_filtered_action.setStatusTip("Export only the records shown by the current filters")
        self.export_all_action.setStatusTip("Export the complete earnings history")
        self.export_filtered_action.triggered.connect(lambda: self._export(True))
        self.export_all_action.triggered.connect(lambda: self._export(False))
        self.export_menu.addAction(self.export_filtered_action)
        self.export_menu.addAction(self.export_all_action)
        self.export_button.setMenu(self.export_menu)
        self.header_action_buttons = (self.brands_button, self.settings_button, self.export_button)
        for button in self.header_action_buttons:
            button.setMinimumHeight(36)
            button.setMaximumHeight(36)
        self._arrange_header(compact=False)
        layout.addLayout(self.header_layout)

        self.section_tabs = QTabBar(self)
        self.section_tabs.setObjectName("earningsTabs")
        self.section_tabs.setDrawBase(False)
        self.section_tabs.setExpanding(False)
        self.section_tabs.setMovable(False)
        self.section_keys = ("logging", "analytics", "history")
        self.section_tabs.addTab("Logging")
        self.section_tabs.addTab("Analytics")
        self.section_tabs.addTab("History")
        layout.addWidget(self.section_tabs)

        # A single set of live headline metrics stays visible across all three tabs.
        layout.addLayout(build_metrics_strip(self))

        self.logging_page = QWidget()
        self.logging_page.setObjectName("earningsLoggingPage")
        logging_layout = QVBoxLayout(self.logging_page)
        logging_layout.setContentsMargins(0, 0, 0, 0)
        logging_layout.setSpacing(10)

        self._log_workspace = WorkspaceColumns(sidebar_width=360)
        logging_layout.addWidget(self._log_workspace)
        self.entry_panel = self._entry_card()
        self._log_workspace.main_layout.addWidget(self.entry_panel)
        self._log_workspace.main_layout.addWidget(self._recent_card())
        self._log_workspace.main_layout.addStretch()

        self.timer_panel = self._timer_card()
        self.goal_quest_panel = self._goal_quest_card()
        self._log_workspace.side_layout.addWidget(self.timer_panel)
        self._log_workspace.side_layout.addWidget(self.goal_quest_panel)
        self._log_workspace.side_layout.addStretch()
        layout.addWidget(self.logging_page)

        layout.addWidget(build_analytics_panels(self))

        self.history_page = QWidget()
        self.history_page.setObjectName("earningsHistoryPage")
        history_layout = QVBoxLayout(self.history_page)
        history_layout.setContentsMargins(0, 0, 0, 0)
        history_layout.setSpacing(8)
        history_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.history_panel = self._history_card()
        history_layout.addWidget(self.history_panel, 1)
        self.history_page.hide()
        layout.addWidget(self.history_page)

        self.section_tabs.currentChanged.connect(
            lambda index: self._switch_section(self.section_keys[index])
        )
        self.section_tabs.setCurrentIndex(0)
        QTimer.singleShot(0, self.sku_input.setFocus)
        self._apply_theme()
        self._refresh_recent()

    def _recent_card(self) -> QWidget:
        return build_recent_card(self)

    def _refresh_recent(self, *_args) -> None:
        if not hasattr(self, "recent_table"):
            return
        rows = self.service.list_entries()[:5]
        table = self.recent_table
        table.setRowCount(len(rows))
        for row, entry in enumerate(rows):
            values = (
                local_datetime(entry["earned_at"]),
                entry["sku"],
                entry.get("brand_name") or "",
                money(entry["payout_cents"]),
            )
            for column, value in enumerate(values):
                table.setItem(row, column, QTableWidgetItem(str(value)))
        table.setHorizontalHeaderLabels(
            [
                self.main.i18n.tr(key)
                for key in (
                    "layout.recent.time",
                    "layout.recent.sku",
                    "layout.recent.brand",
                    "layout.recent.earning",
                )
            ]
        )
        if hasattr(self, "recent_stack"):
            self.recent_stack.set_empty(not rows)

    @staticmethod
    def _surface() -> QWidget:
        return make_surface()

    def _switch_section(self, route_key: str) -> None:
        if route_key not in self.section_keys:
            route_key = "logging"
        self.logging_page.setVisible(route_key == "logging")
        self.analytics_page.setVisible(route_key == "analytics")
        self.history_page.setVisible(route_key == "history")
        target_index = self.section_keys.index(route_key)
        if self.section_tabs.currentIndex() != target_index:
            self.section_tabs.setCurrentIndex(target_index)
        self.scroll.verticalScrollBar().setValue(0)
        if route_key == "analytics":
            self._refresh_analytics()
        elif route_key == "history":
            self._refresh_entries()
            self._refresh_sessions()
        else:
            QTimer.singleShot(0, self.sku_input.setFocus)

    @staticmethod
    def _clear_grid(layout: QGridLayout) -> None:
        while layout.count():
            layout.takeAt(0)

    def _arrange_metrics(self, *, compact: bool) -> None:
        self._clear_grid(self.metrics_layout)
        columns = 2 if compact else 4
        for index, card in enumerate(self.metric_cards):
            self.metrics_layout.addWidget(card, index // columns, index % columns)
        for column in range(4):
            self.metrics_layout.setColumnStretch(column, 1 if column < columns else 0)

    def _arrange_analytics_metrics(self, *, compact: bool) -> None:
        self._clear_grid(self.analytics_metrics_layout)
        columns = max(1, min(len(self.analytics_metric_cards), 2 if compact else 4))
        for index, card in enumerate(self.analytics_metric_cards):
            self.analytics_metrics_layout.addWidget(card, index // columns, index % columns)
        for column in range(4):
            self.analytics_metrics_layout.setColumnStretch(column, 1 if column < columns else 0)

    def _arrange_projection_metrics(self, *, compact: bool = True) -> None:
        self._clear_grid(self.projection_metrics_layout)
        columns = 2
        for index, metric in enumerate(self.projection_metrics):
            self.projection_metrics_layout.addWidget(metric, index // columns, index % columns)
        for column in range(4):
            self.projection_metrics_layout.setColumnStretch(column, 1 if column < columns else 0)

    def _arrange_header(self, *, compact: bool) -> None:
        self._clear_grid(self.header_layout)
        for column in range(4):
            self.header_layout.setColumnStretch(column, 0)
        if compact:
            self.header_layout.addWidget(self.title, 0, 0, 1, 3)
            for column, button in enumerate(self.header_action_buttons):
                self.header_layout.addWidget(button, 1, column)
                self.header_layout.setColumnStretch(column, 1)
        else:
            self.header_layout.addWidget(self.title, 0, 0)
            self.header_layout.setColumnStretch(0, 1)
            for offset, button in enumerate(self.header_action_buttons, start=1):
                self.header_layout.addWidget(button, 0, offset)

    def _arrange_goal_quest_header(self, *, compact: bool = True) -> None:
        self._clear_grid(self.goal_quest_header_layout)
        grid = self.goal_quest_header_layout
        grid.addWidget(self.goal_quest_title, 0, 0)
        grid.addWidget(self.goal_quest_level, 0, 1)
        grid.addWidget(self.goal_quest_create, 1, 0)
        grid.addWidget(self.goal_quest_adjust, 1, 1)
        grid.addWidget(self.goal_quest_view, 2, 0, 1, 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        for column in range(2, 6):
            grid.setColumnStretch(column, 0)

    def _on_breakpoint_changed(self, breakpoint: str):
        compact = breakpoint in ("xs", "sm")
        self._update_header_labels(compact=compact)
        self._arrange_header(compact=compact)
        self._arrange_metrics(compact=compact)
        self._arrange_analytics_metrics(compact=compact)
        self._arrange_projection_metrics(compact=True)
        self._arrange_goal_quest_header(compact=True)
        self._arrange_history_toolbar(compact=compact)
        margins = (16, 16, 16, 20) if compact else (32, 24, 32, 24)
        self.content.layout().setContentsMargins(*margins)

    def _update_header_labels(self, *, compact: bool | None = None) -> None:
        if compact is None:
            compact = self.get_current_breakpoint() in ("xs", "sm")
        tr = self.main.i18n.tr
        labels = (
            (self.brands_button, tr("earnings.brands")),
            (self.settings_button, tr("earnings.settings")),
            (self.export_button, tr("earnings.export")),
        )
        for button, label in labels:
            button.setAccessibleName(label)
            button.setToolTip("")
            button.setText(label)
            button.setMinimumWidth(0)
            button.setMaximumWidth(16777215)

    def _entry_card(self):
        return build_entry_panel(self)

    def _timer_card(self):
        return build_timer_panel(self)

    def _goal_quest_card(self) -> QWidget:
        return build_goal_quest_panel(self)

    def _projection_card(self):
        return build_projection_panel(self)

    def _goal_card(self):
        return build_goal_panel(self)

    def _analytics_card(self):
        return build_trend_panel(self)

    def _performance_card(self):
        return build_performance_panel(self)

    def _activity_block(self) -> QWidget:
        return build_activity_block(self)

    def _history_card(self):
        return build_history_panel(self)

    def _arrange_history_toolbar(self, *, compact: bool) -> None:
        grid = getattr(self, "history_toolbar_layout", None)
        if grid is None or not hasattr(self, "_record_filter_fields"):
            return
        self._clear_grid(grid)
        columns = 2 if compact else 5
        for index, field in enumerate(self._record_filter_fields):
            grid.addWidget(field, index // columns, index % columns)
        for column in range(5):
            grid.setColumnStretch(column, 2 if column == 0 else 1 if column < columns else 0)
        row = (len(self._record_filter_fields) - 1) // columns + 1
        for column, button in enumerate(
            (self.clear_filters_button, self.edit_entry_button, self.delete_entry_button)
        ):
            grid.addWidget(button, row, column)

    def _go_to_logging(self) -> None:
        self._switch_section("logging")
        QTimer.singleShot(0, self.sku_input.setFocus)

    def _clear_history_filters(self) -> None:
        controls = (self.search, self.filter_brand, self.filter_type, self.filter_source, self.filter_date)
        for control in controls:
            control.blockSignals(True)
        self.search.clear()
        for combo in (self.filter_brand, self.filter_type, self.filter_source, self.filter_date):
            combo.setCurrentIndex(0)
        for control in controls:
            control.blockSignals(False)
        debounce = getattr(self.search, "_debounce_timer", None)
        if debounce is not None and debounce.isActive():
            debounce.stop()
        self._refresh_entries()

    def _history_filters_active(self) -> bool:
        return bool(
            self.search.text().strip()
            or self.filter_brand.currentData() is not None
            or self.filter_type.currentData() is not None
            or self.filter_source.currentData() is not None
            or self.filter_date.currentData() is not None
        )

    def _update_history_actions(self) -> None:
        selected_count = len(self._selected_entries())
        single = selected_count == 1
        multiple = selected_count > 1
        self.edit_entry_button.setVisible(single)
        self.delete_entry_button.setVisible(single)
        self.bulk_edit_button.setVisible(multiple)
        tr = self.main.i18n.tr
        self.selection_hint.setText(
            tr("earnings.history.selection.count", count=selected_count)
            if selected_count
            else tr("earnings.history.selection.hint")
        )

    # ------------------------------------------------------------- refresh/UI
    def refresh_all(self):
        if hasattr(self, "_refresh_recent"):
            self._refresh_recent()
        self._reload_brands()
        self._refresh_metrics()
        self._refresh_goal()
        self._refresh_performance()
        self._refresh_analytics()
        self._refresh_entries()
        self._refresh_sessions()
        self._timer_tick()

    def _reload_brands(self):
        current = self.brand_input.currentData() if self.brand_input.count() else None
        self.brand_input.clear()
        self.brand_input.addItem("No brand", userData=None)
        self.filter_brand.blockSignals(True)
        self.filter_brand.clear()
        self.filter_brand.addItem("All brands", userData=None)
        for brand in self.service.list_brands():
            self.brand_input.addItem(brand["name"], userData=brand["id"])
            self.filter_brand.addItem(brand["name"], userData=brand["id"])
        index = self.brand_input.findData(current)
        self.brand_input.setCurrentIndex(max(0, index))
        self.filter_brand.blockSignals(False)

    def _refresh_metrics(self):
        values = self.service.summary()

        def activity_line(count: int, seconds: int, comparison: str = "") -> str:
            if not count and not seconds:
                return "No activity yet"
            parts = []
            if count:
                parts.append(f"{count} product{'s' if count != 1 else ''}")
            if seconds:
                parts.append(duration(seconds))
            if comparison:
                parts.append(comparison)
            return " • ".join(parts)

        today_delta = self._comparison(values["today_cents"], values["yesterday_cents"], "yesterday")
        week_delta = self._comparison(values["week_cents"], values["previous_week_cents"], "last week")
        self.metric_today.set_values(
            money(values["today_cents"]),
            activity_line(values["today_count"], values["today_seconds"], today_delta),
        )
        self.metric_week.set_values(
            money(values["week_cents"]),
            activity_line(values["week_count"], values["week_seconds"], week_delta),
        )
        self.metric_all.set_values(
            money(values["all_cents"]),
            activity_line(values["all_count"], values["all_seconds"]),
        )
        if values["effective_hourly_cents"] is None:
            rate_subtitle = "Start the timer before logging earnings"
        elif values["untimed_count"]:
            rate_subtitle = (
                f"Timed earnings only | {values['untimed_count']:,} untimed excluded"
            )
        else:
            rate_subtitle = "Timed earnings per tracked hour"
        self.metric_rate.set_values(money(values["effective_hourly_cents"]), rate_subtitle)
        self.analytics_products.set_values(f"{values['all_count']:,}", "Paid products recorded")
        self.analytics_hours.set_values(f"{values['all_seconds'] / 3600:.1f} h", "Tracked work time")
        self._refresh_projections(values)

    def _refresh_projections(self, summary: dict[str, Any] | None = None) -> None:
        summary = summary or self.service.summary()
        values = self.service.income_projections(
            effective_hourly_cents=summary["effective_hourly_cents"]
        )
        tr = self.main.i18n.tr

        def hours(value: float) -> str:
            return f"{value:,.0f}" if float(value).is_integer() else f"{value:,.1f}"

        day_hours = hours(values["day_hours"])
        week_hours = hours(values["week_hours"])
        month_hours = hours(values["month_hours"])
        year_hours = hours(values["year_hours"])
        if values["effective_hourly_cents"] is None:
            self.projection_basis.setText(
                tr(
                    "earnings.projection.no_data",
                    day_hours=day_hours,
                    days=values["workdays_per_week"],
                )
            )
        else:
            self.projection_basis.setText(
                tr(
                    "earnings.projection.basis",
                    rate=money(values["effective_hourly_cents"]),
                    tracked_hours=f"{values['tracked_seconds'] / 3600:,.1f}",
                    day_hours=day_hours,
                    days=values["workdays_per_week"],
                )
            )
        self.projection_day.set_values(
            money(values["day_cents"]),
            tr("earnings.projection.day.subtitle", hours=day_hours),
        )
        self.projection_week.set_values(
            money(values["week_cents"]),
            tr(
                "earnings.projection.week.subtitle",
                days=values["workdays_per_week"],
                hours=week_hours,
            ),
        )
        self.projection_month.set_values(
            money(values["month_cents"]),
            tr("earnings.projection.month.subtitle", hours=month_hours),
        )
        self.projection_year.set_values(
            money(values["year_cents"]),
            tr("earnings.projection.year.subtitle", hours=year_hours),
        )

    @staticmethod
    def _comparison(current: int, previous: int, label: str) -> str:
        if previous <= 0:
            return ""
        delta = (current - previous) * 100.0 / previous
        arrow = "↑" if delta > 0 else ("↓" if delta < 0 else "→")
        return f"{arrow} {abs(delta):.0f}% vs {label}"

    @staticmethod
    def _set_goal_picture(label: QLabel, data) -> None:
        pixmap = QPixmap()
        if data:
            pixmap.loadFromData(bytes(data))
        if pixmap.isNull():
            label.clear()
            label.setVisible(False)
            return

        target = label.size()
        scaled = pixmap.scaled(
            target,
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        left = max(0, (scaled.width() - target.width()) // 2)
        top = max(0, (scaled.height() - target.height()) // 2)
        label.setPixmap(scaled.copy(left, top, target.width(), target.height()))
        label.setVisible(True)

    def _refresh_goal(self):
        tr = self.main.i18n.tr
        forecast = self.service.goal_forecast()
        editable = forecast is not None
        if forecast is None:
            goals = self.service.list_goals()
            latest = goals[0] if goals else None
            if latest and latest.get("status") == GoalStatus.COMPLETED.value:
                forecast = self.service.goal_forecast(int(latest["id"]))

        has_goal = forecast is not None
        self.goal_create.setVisible(not editable)
        self.goal_adjust.setVisible(editable)
        self.goal_edit.setVisible(editable)
        self.goal_archive.setVisible(editable)
        self.goal_empty.setVisible(not has_goal)
        self.goal_details.setVisible(has_goal)
        if not has_goal:
            self.goal_panel.setMinimumHeight(92)
            self.goal_panel.setMaximumHeight(96)
            self.goal_empty.setText(tr("earnings.goal.empty"))
            self.goal_title.setText("")
            self.goal_custom_title.setText("")
            self.goal_custom_title.setVisible(False)
            self._set_goal_picture(self.goal_image, None)
            self._set_goal_picture(self.goal_quest_image, None)
            self.goal_percentage.setText("")
            self.goal_remaining.setText("")
            self.goal_adjustment_summary.setText("")
            self.goal_adjustment_note.setText("")
            self.goal_adjustment_block.setVisible(False)
            self.goal_forecast.setText("")
            self.goal_forecast_detail.setText("")
            self.goal_deadline.setText("")
            self._goal_is_complete = False

            self.goal_quest_title.setText(tr("earnings.goal.quest.create.title"))
            self.goal_quest_level.setVisible(False)
            self.goal_quest_create.setVisible(True)
            self.goal_quest_create.setText(tr("earnings.goal.quest.create.action"))
            self.goal_quest_adjust.setVisible(False)
            self.goal_quest_view.setVisible(False)
            self.goal_quest_empty.setText(tr("earnings.goal.quest.create.body"))
            self.goal_quest_empty.setVisible(True)
            self.goal_quest_details.setVisible(False)
            self.goal_quest_progress.set_progress(0, 0)
            self._apply_goal_progress_theme()
            return

        self.goal_panel.setMinimumHeight(0)
        self.goal_panel.setMaximumHeight(16777215)
        goal = forecast["goal"]
        custom_title = " ".join(str(goal.get("title") or "").split())
        self.goal_custom_title.setText(custom_title)
        self.goal_custom_title.setVisible(bool(custom_title))
        self._set_goal_picture(self.goal_image, goal.get("image_data"))
        self._set_goal_picture(self.goal_quest_image, goal.get("image_data"))
        earned = int(forecast.get("earned_cents") or 0)
        target = int(goal.get("target_cents") or 0)
        state = goal_progress_state(earned, target)
        level_state = goal_level_state(earned, target)
        percent = float(state["percent"])
        percent_text = f"{percent:.0f}%" if abs(percent - round(percent)) < 0.05 else f"{percent:.1f}%"

        self.goal_title.setText(
            tr("earnings.goal.progress", current=money(earned), target=money(target))
        )
        self.goal_percentage.setText(percent_text)
        if state["above_cents"]:
            self.goal_remaining.setText(
                tr("earnings.goal.above", amount=money(state["above_cents"]))
            )
        elif state["reached"]:
            self.goal_remaining.setText(tr("earnings.goal.reached"))
        else:
            self.goal_remaining.setText(
                tr("earnings.goal.remaining", amount=money(state["remaining_cents"]))
            )
        self.goal_progress.setValue(int(round(float(state["visual_percent"]) * 10)))

        self.goal_quest_title.setText(custom_title or tr("earnings.goal.quest.title"))
        self.goal_quest_level.setText(
            tr(
                "earnings.goal.quest.level",
                level=level_state["level"],
                levels=level_state["levels"],
            )
        )
        self.goal_quest_level.setVisible(True)
        self.goal_quest_create.setVisible(not editable)
        self.goal_quest_create.setText(tr("earnings.goal.quest.new.action"))
        self.goal_quest_adjust.setVisible(editable)
        self.goal_quest_view.setVisible(True)
        self.goal_quest_empty.setVisible(False)
        self.goal_quest_details.setVisible(True)
        self.goal_quest_value.setText(
            tr("earnings.goal.progress", current=money(earned), target=money(target))
        )
        self.goal_quest_percentage.setText(percent_text)
        self.goal_quest_progress.set_progress(earned, target)
        if level_state["complete"]:
            self.goal_quest_next.setText(tr("earnings.goal.quest.complete"))
            self.goal_quest_remaining.setText(
                tr("earnings.goal.above", amount=money(state["above_cents"]))
                if state["above_cents"]
                else ""
            )
        else:
            self.goal_quest_next.setText(
                tr(
                    "earnings.goal.quest.next",
                    amount=money(level_state["next_level_cents"]),
                    level=level_state["next_level"],
                )
            )
            self.goal_quest_remaining.setText(
                tr(
                    "earnings.goal.quest.remaining",
                    amount=money(state["remaining_cents"]),
                )
            )

        adjustment_cents = int(forecast.get("adjustment_cents") or 0)
        adjustments = (
            self.service.list_goal_adjustments(int(goal["id"]))
            if adjustment_cents > 0
            else []
        )
        latest_note = next(
            (str(item.get("note") or "").strip() for item in adjustments if item.get("note")),
            "",
        )
        self.goal_adjustment_block.setVisible(adjustment_cents > 0)
        self.goal_adjustment_summary.setText(
            self.main.i18n.tr(
                "earnings.goal.adjust.summary",
                amount=money(adjustment_cents),
            )
            if adjustment_cents > 0
            else ""
        )
        self.goal_adjustment_note.setVisible(bool(latest_note))
        self.goal_adjustment_note.setText(
            self.main.i18n.tr("earnings.goal.adjust.note.latest", note=latest_note)
            if latest_note
            else ""
        )

        self._goal_is_complete = bool(state["reached"])
        self.goal_forecast_block.setVisible(not self._goal_is_complete)
        likely = (
            tr("earnings.goal.forecast.products", count=forecast["likely_products"])
            if forecast["likely_products"] is not None
            else tr("earnings.goal.forecast.products.unknown")
        )
        hours = (
            tr(
                "earnings.goal.forecast.hours",
                hours=f"{forecast['estimated_hours']:.1f}",
            )
            if forecast["estimated_hours"] is not None
            else tr("earnings.goal.forecast.hours.unknown")
        )
        self.goal_forecast.setText(
            tr("earnings.goal.forecast.likely", products=likely, hours=hours)
        )
        basis = tr(
            "earnings.goal.forecast.basis.last_30_days"
            if forecast["product_basis"] == "last_30_days"
            else "earnings.goal.forecast.basis.all"
        )
        payout_basis = tr(
            "earnings.goal.forecast.payout.recent"
            if forecast["product_basis"] == "last_30_days"
            else "earnings.goal.forecast.payout.recorded"
        )
        self.goal_forecast_detail.setText(
            tr(
                "earnings.goal.forecast.range",
                optimistic=forecast["optimistic_products"],
                conservative=forecast["conservative_products"],
                payout_basis=payout_basis,
                sample=forecast["product_sample"],
                basis=basis,
            )
        )
        deadline = forecast.get("deadline")
        if not deadline:
            self.goal_deadline.setText("")
            self.goal_deadline.setVisible(False)
        elif deadline["overdue"]:
            self.goal_deadline.setText(
                tr("earnings.goal.forecast.deadline.overdue", date=deadline["date"])
            )
            self.goal_deadline.setVisible(True)
        else:
            pace_parts = [
                tr(
                    "earnings.goal.forecast.pace.money",
                    daily=money(deadline["cents_per_day"]),
                    weekly=money(deadline["cents_per_week"]),
                )
            ]
            if deadline["products_per_day"] is not None:
                pace_parts.append(
                    tr(
                        "earnings.goal.forecast.pace.products",
                        products=f"{deadline['products_per_day']:.1f}",
                    )
                )
            if deadline["hours_per_week"] is not None:
                pace_parts.append(
                    tr(
                        "earnings.goal.forecast.pace.hours",
                        hours=f"{deadline['hours_per_week']:.1f}",
                    )
                )
            self.goal_deadline.setText(
                tr(
                    "earnings.goal.forecast.deadline",
                    date=deadline["date"],
                    pace=" • ".join(pace_parts),
                )
            )
            self.goal_deadline.setVisible(True)
        self._apply_goal_progress_theme()
        self.goal_adjustment_block.updateGeometry()
        self.goal_forecast_block.updateGeometry()
        self.goal_details.updateGeometry()
        self.goal_panel.updateGeometry()
        self.goal_quest_details.updateGeometry()
        self.goal_quest_panel.updateGeometry()

    def _refresh_analytics(self):
        chart_data = self.service.trend_data(self.period.currentData() or "daily")
        has_data = any(
            int(item.get("cents", 0)) > 0 or int(item.get("count", 0)) > 0
            for item in chart_data
        )
        self.chart.set_data(chart_data if has_data else [])
        self.chart.setVisible(has_data)
        self.analytics_empty.setVisible(not has_data)
        self.type_breakdown.setVisible(has_data)
        self.brand_breakdown.setVisible(has_data)
        type_rows = self.service.type_breakdown()
        type_text = "Product types\n" + ("\n".join(
            f"{row['product_type'].title()}: {money(row['cents'])} ({row['count']})" for row in type_rows
        ) or "No data")
        brand_rows = self.service.brand_breakdown()
        brand_text = "Top brands\n" + ("\n".join(
            f"{row['brand']}: {money(row['cents'])} ({row['count']})" for row in brand_rows
        ) or "No data")
        self.type_breakdown.setText(type_text)
        self.brand_breakdown.setText(brand_text)

    def _refresh_performance(self):
        values = self.service.performance_progress()
        activity = self.service.trend_data("daily")
        self.activity_heatmap.set_data(activity)
        rows = {
            "daily_money": (values["daily_earned_cents"], values["daily_earning_goal_cents"], money),
            "weekly_money": (values["weekly_earned_cents"], values["weekly_earning_goal_cents"], money),
            "daily_time": (values["daily_work_minutes"], values["daily_work_goal_minutes"], lambda value: f"{float(value):.0f} min"),
            "weekly_time": (values["weekly_work_minutes"], values["weekly_work_goal_minutes"], lambda value: f"{float(value):.0f} min"),
        }
        any_enabled = False
        for key, (current, target, formatter) in rows.items():
            widget = self.performance_widgets[key]
            enabled = target > 0
            widget.setVisible(enabled)
            if enabled:
                any_enabled = True
                ratio = float(current) / float(target)
                widget.set_progress(
                    formatter(current),
                    formatter(target),
                    ratio,
                )
        self.no_performance_targets.setVisible(not any_enabled)
        self.performance_panel.setMinimumHeight(210)
        self.performance_panel.setMaximumHeight(16777215)
        streak = int(values["streak"])
        if any_enabled:
            self.streak_label.setText(
                self.main.i18n.tr(
                    "earnings.performance.streak",
                    count=streak,
                )
                if streak > 0
                else self.main.i18n.tr("earnings.performance.streak_start")
            )
        else:
            self.streak_label.setText("")

        counts = [max(0, int(item.get("count", 0))) for item in activity[-30:]]
        active_days = sum(1 for count in counts if count > 0)
        total_skus = sum(counts)
        best_day = max(counts, default=0)
        for (value_label, _caption), value in zip(
            self.activity_summary_widgets,
            (active_days, total_skus, best_day),
        ):
            value_label.setText(str(value))

    def _refresh_entries(self):
        if not hasattr(self, "entries_table"):
            return
        days = self.filter_date.currentData()
        start = datetime.now().astimezone() - timedelta(days=int(days)) if days else None
        if days == 1:
            local_now = datetime.now().astimezone()
            start = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
        self._entries = self.service.list_entries(
            search=self.search.text(), brand_id=self.filter_brand.currentData(),
            product_type=self.filter_type.currentData(), source=self.filter_source.currentData(),
            start=start,
        )
        self.entries_table.setSortingEnabled(False)
        self.entries_table.clearSelection()
        self.entries_table.setRowCount(len(self._entries))
        for row, entry in enumerate(self._entries):
            values = (
                row + 1, local_datetime(entry["earned_at"]), entry["sku"], entry.get("product_name") or "",
                entry.get("brand_name") or "", entry["product_type"].title(),
                entry["source"].replace("_", " ").title(), money(entry["payout_cents"]),
                str(entry.get("session_id") or ""), str(entry["id"]),
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem()
                item.setData(
                    Qt.ItemDataRole.DisplayRole,
                    int(value) if column == 0 else str(value),
                )
                item.setData(Qt.ItemDataRole.UserRole, entry)
                if value:
                    item.setToolTip(str(value))
                if column == 0:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                elif column in (7, 8):
                    item.setTextAlignment(
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                    )
                self.entries_table.setItem(row, column, item)
        self.entries_table.setSortingEnabled(True)
        has_rows = bool(self._entries)
        self.entries_stack.setCurrentIndex(0 if has_rows else 1)
        self.entries_stack.setMaximumHeight(16777215 if has_rows else 210)
        filters_active = self._history_filters_active()
        tr = self.main.i18n.tr
        self.clear_filters_button.setVisible(filters_active)
        self.entries_empty_title.setText(
            tr("earnings.history.empty.filtered.title")
            if filters_active
            else tr("earnings.history.empty.title")
        )
        self.entries_empty_body.setText(
            tr("earnings.history.empty.filtered.body")
            if filters_active
            else tr("earnings.history.empty.body")
        )
        self.entries_empty_add.setVisible(not filters_active)
        self._update_history_actions()
        total = sum(int(row["payout_cents"]) for row in self._entries)
        self.filtered_total.setText(f"{len(self._entries)} records • {money(total)}")
        self._update_history_height()

    def _refresh_sessions(self):
        sessions = self.service.list_sessions()
        self._sessions_count = len(sessions)
        self.sessions_table.setSortingEnabled(False)
        self.sessions_table.setRowCount(len(sessions))
        for row, session in enumerate(sessions):
            target = duration(session["target_seconds"]) if session["target_seconds"] else "—"
            values = (
                local_datetime(session["started_at"]), session["mode"].title(), session["status"].title(),
                target, duration(session["elapsed_seconds"]), session["product_count"],
                money(session["earned_cents"]), money(session["hourly_cents"]),
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem()
                item.setData(
                    Qt.ItemDataRole.DisplayRole,
                    int(value) if column == 5 else str(value),
                )
                if value != "":
                    item.setToolTip(str(value))
                if column >= 3:
                    item.setTextAlignment(
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                    )
                self.sessions_table.setItem(row, column, item)
        self.sessions_table.setSortingEnabled(True)
        has_sessions = bool(sessions)
        self.sessions_stack.setCurrentIndex(0 if has_sessions else 1)
        self.sessions_stack.setMaximumHeight(16777215 if has_sessions else 210)
        self._update_history_height()

    def _update_history_height(self) -> None:
        if not hasattr(self, "history_tabs"):
            return
        empty = not self._entries and self._sessions_count == 0
        self.history_tabs.setMinimumHeight(280 if empty else 420)
        self.history_tabs.setMaximumHeight(280 if empty else 16777215)
        self.history_panel.setMaximumHeight(self.history_panel.sizeHint().height() if empty else 16777215)

    # --------------------------------------------------------------- entries
    def _set_date_input_now(self) -> None:
        if not hasattr(self, "date_input"):
            return
        self.date_input.blockSignals(True)
        self.date_input.setDateTime(datetime.now())
        self.date_input.blockSignals(False)

    def _on_date_input_edited(self, *_args) -> None:
        self._date_manually_edited = True

    def _on_sku_text_edited(self, *_args) -> None:
        if not self._date_manually_edited:
            self._set_date_input_now()

    def _add_entry(self):
        sku = self.sku_input.text().strip()
        if not sku:
            InfoBar.warning(title="SKU required", content="Enter an SKU before adding the earning.", parent=self, position=InfoBarPosition.TOP)
            return
        if self.service.duplicate_sku_count(sku):
            dialog = MessageBox("Duplicate SKU", f"{sku} already exists. Add another paid record anyway?", self)
            dialog.yesButton.setText("Add anyway")
            dialog.cancelButton.setText("Cancel")
            if not dialog.exec():
                return
        try:
            if not self._date_manually_edited:
                self._set_date_input_now()
            payout_cents = self.service.get_rate_cents(self.type_input.currentData())
            entry_id = self.service.create_entry(
                sku, self.type_input.currentData(), product_name=self.name_input.text(),
                brand_id=self.brand_input.currentData(), earned_at=self.date_input.dateTime().toPython(),
            )
            self.sku_input.clear()
            self.name_input.clear()
            self._date_manually_edited = False
            self._set_date_input_now()
            self.refresh_all()
            self.batch_counter.advance()
            self.add_button.animate_success()
            self.earning_burst.show_amount(payout_cents, self.add_button)
            if self._engagement_settings["sound_enabled"]:
                self._success_sound.play()
            bar = InfoBar.success(
                title="Earning added",
                content=f"{sku} was added to your earnings.",
                parent=self,
                position=InfoBarPosition.TOP,
                duration=5000,
            )
            undo_button = PushButton("Undo", bar)
            undo_button.setObjectName("earningsUndoAction")

            def _undo_entry(
                _checked=False,
                target_id=entry_id,
                toast=bar,
                button=undo_button,
            ):
                button.setEnabled(False)
                try:
                    self.service.delete_entry(target_id)
                    self.refresh_all()
                finally:
                    toast.close()

            undo_button.clicked.connect(_undo_entry)
            bar.addWidget(undo_button)
            self.sku_input.setFocus()
        except Exception as error:
            InfoBar.error(title="Could not add earning", content=str(error), parent=self, position=InfoBarPosition.TOP)

    def _add_entries_in_bulk(self):
        dialog = BulkEarningAddDialog(
            self.service, self, translate=self.main.i18n.tr,
            brand_id=self.brand_input.currentData(),
            product_type=self.type_input.currentData(),
            earned_at=self.date_input.dateTime().toPython(),
        )
        if not dialog.exec() or dialog.result_data is None:
            return
        result = dialog.result_data
        self.refresh_all()
        if result.count:
            self.earning_burst.show_amount(result.payout_cents, self.bulk_add_button)
            if self._engagement_settings["sound_enabled"]:
                self._success_sound.play()
        InfoBar.success(
            title=self.main.i18n.tr("earnings.bulk_add.complete.title"),
            content=self.main.i18n.tr(
                "earnings.bulk_add.complete", count=result.count,
                amount=money(result.payout_cents), skipped=len(result.skipped_skus),
            ),
            parent=self, position=InfoBarPosition.TOP, duration=4000,
        )

    def _selected_entry(self):
        entries = self._selected_entries()
        return entries[0] if len(entries) == 1 else None

    def _selected_entries(self) -> list[dict[str, Any]]:
        selection = self.entries_table.selectionModel()
        if selection is None:
            return []
        entries: list[dict[str, Any]] = []
        for index in sorted(selection.selectedRows(0), key=lambda value: value.row()):
            item = self.entries_table.item(index.row(), 0)
            entry = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
            if isinstance(entry, dict):
                entries.append(entry)
        return entries

    def _edit_selected_entry(self):
        entry = self._selected_entry()
        if not entry:
            return
        dialog = EarningEntryDialog(self.service, entry, self)
        if dialog.exec():
            try:
                self.service.update_entry(entry["id"], **dialog.values())
                self.refresh_all()
            except Exception as error:
                show_fluent_warning(self, "Could not update earning", str(error))

    def _bulk_edit_selected_entries(self):
        entries = self._selected_entries()
        if len(entries) < 2:
            return
        dialog = BulkEarningEditDialog(
            self.service,
            len(entries),
            self,
            translate=self.main.i18n.tr,
        )
        if not dialog.exec():
            return
        try:
            updated = self.service.bulk_update_entries(
                (entry["id"] for entry in entries), **dialog.values()
            )
            self.refresh_all()
            InfoBar.success(
                title=self.main.i18n.tr("earnings.bulk.complete.title"),
                content=self.main.i18n.tr(
                    "earnings.bulk.complete", count=updated
                ),
                parent=self,
                position=InfoBarPosition.TOP,
                duration=3000,
            )
        except Exception as error:
            InfoBar.error(
                title=self.main.i18n.tr("earnings.bulk.failed"),
                content=str(error),
                parent=self,
                position=InfoBarPosition.TOP,
                duration=5000,
            )

    def _delete_selected_entry(self):
        entry = self._selected_entry()
        if not entry:
            return
        dialog = DestructiveActionDialog(
            title="Delete earning?",
            message=f"Delete {entry['sku']} and {money(entry['payout_cents'])} from your history?",
            action_text="Delete",
            parent=self,
            tr_func=self.main.i18n.tr,
        )
        if dialog.exec():
            self.service.delete_entry(entry["id"])
            self.refresh_all()

    # ---------------------------------------------------------------- timer
    def _sync_topbar_timer(self) -> None:
        if hasattr(self.main, "sync_topbar_timer"):
            self.main.sync_topbar_timer()
    def _timer_mode_changed(self):
        self.countdown_row.setVisible(self.timer_mode.currentData() == "countdown")

    def _set_timer_action_labels(self, state: str) -> None:
        tr = self.main.i18n.tr
        start_label = {
            "ready": tr("earnings.timer.start"),
            "paused": tr("earnings.timer.resume"),
            "running": tr("earnings.timer.running"),
            "overtime": tr("earnings.timer.overtime"),
        }.get(state, tr("earnings.timer.start"))
        controls = (
            (self.timer_start, start_label),
            (self.timer_pause, tr("earnings.timer.pause")),
            (self.timer_finish, tr("earnings.timer.finish")),
            (self.timer_reset, tr("earnings.timer.discard")),
        )
        for button, label in controls:
            button.setText(label)
            button.setToolTip(label)
            button.setAccessibleName(label)

    def _quest_value_text(self, kind: str, value: int) -> str:
        tr = self.main.i18n.tr
        if kind == QuestKind.SKU.value:
            return tr("earnings.quest.value.sku", value=int(value))
        if kind == QuestKind.EARNINGS.value:
            return money(int(value))
        minutes = int(value) / 60.0
        rendered = f"{minutes:.0f}" if minutes.is_integer() else f"{minutes:.1f}"
        return tr("earnings.quest.value.minutes", value=rendered)

    def _render_quest_progress(self, progress: dict[str, Any] | None) -> None:
        if progress is None:
            self.quest_progress.clear()
            return
        tr = self.main.i18n.tr
        kind = progress["kind"]
        current = self._quest_value_text(kind, progress["current_value"])
        target = self._quest_value_text(kind, progress["target_value"])
        if progress["complete"]:
            badge = tr("earnings.quest.complete.badge")
            if progress.get("bonus_complete"):
                detail = tr("earnings.quest.bonus.complete")
            else:
                detail = tr(
                    "earnings.quest.bonus.next",
                    current=current,
                    value=self._quest_value_text(kind, progress["bonus_target_value"]),
                )
        else:
            badge = tr(
                "earnings.quest.percent", percent=int(round(progress["percent"]))
            )
            next_value = self._quest_value_text(
                kind, progress["next_checkpoint_value"]
            )
            detail = tr(
                "earnings.quest.progress.detail",
                current=current,
                target=target,
                next=next_value,
            )
        title = tr(f"earnings.quest.{kind}.title")
        animations = self._engagement_settings["animations_enabled"]
        self.quest_progress.set_state(
            title=title,
            badge=badge,
            detail=detail,
            percent=progress["percent"],
            animated=animations,
            complete=progress["complete"],
        )

    def _observe_quest_progress(
        self, session_id: int, progress: dict[str, Any] | None
    ) -> None:
        if progress is None:
            self._quest_observed_session_id = session_id
            self._quest_observed_checkpoints = 0
            self._quest_observed_complete = False
            self._quest_observed_bonus_complete = False
            return
        reached = int(progress["reached_checkpoints"])
        complete = bool(progress["complete"])
        bonus_complete = bool(progress.get("bonus_complete"))
        if self._quest_observed_session_id != session_id:
            # A refresh or app restart silently adopts persisted state so a
            # celebration can never replay for work already observed.
            self._quest_observed_session_id = session_id
            self._quest_observed_checkpoints = reached
            self._quest_observed_complete = complete
            self._quest_observed_bonus_complete = bonus_complete
            return

        settings = self._engagement_settings
        completed_now = complete and not self._quest_observed_complete
        checkpoint_now = reached > self._quest_observed_checkpoints
        bonus_now = bonus_complete and not self._quest_observed_bonus_complete
        if completed_now:
            if settings["animations_enabled"]:
                self.quest_celebration.celebrate(
                    completion=True,
                    badge_text=self.main.i18n.tr("earnings.quest.complete.badge"),
                )
            if settings["sound_enabled"]:
                self._success_sound.play()
        elif (checkpoint_now or bonus_now) and settings["animations_enabled"]:
            self.quest_celebration.celebrate(completion=False)
        self._quest_observed_checkpoints = reached
        self._quest_observed_complete = complete
        self._quest_observed_bonus_complete = bonus_complete

    def _timer_tick(self):
        snapshot = self.service.timer_snapshot()
        active = snapshot is not None
        self.timer_mode.setEnabled(not active)
        self.countdown_minutes.setEnabled(not active)
        if not snapshot:
            self.timer_display.setText("00:00:00")
            self.session_earnings.setText(
                self.main.i18n.tr("earnings.timer.session_earnings", amount=money(0))
            )
            self.session_products.setText(
                self.main.i18n.tr("earnings.timer.session_products", count=0)
            )
            self.timer_status.setText(self.main.i18n.tr("earnings.timer.status.ready"))
            self.quest_progress.clear()
            self._quest_observed_session_id = None
            self._quest_observed_checkpoints = 0
            self._quest_observed_complete = False
            self._quest_observed_bonus_complete = False
            self._set_timer_action_labels("ready")
            self.timer_start.setVisible(True)
            self.timer_pause.setVisible(False)
            self.timer_finish.setVisible(False)
            self.timer_reset.setVisible(False)
            self.timer_start.setEnabled(True)
            self._sync_tick_timer(False)
            return
        session = self.service.get_session(snapshot.id)
        self._render_quest_progress(session["quest_progress"])
        self._observe_quest_progress(snapshot.id, session["quest_progress"])
        self.session_earnings.setText(
            self.main.i18n.tr(
                "earnings.timer.session_earnings", amount=money(session["earned_cents"])
            )
        )
        self.session_products.setText(
            self.main.i18n.tr(
                "earnings.timer.session_products", count=session["product_count"]
            )
        )
        shown = snapshot.remaining_seconds if snapshot.mode == "countdown" and not snapshot.allow_overtime else snapshot.elapsed_seconds
        self.timer_display.setText(duration(shown))
        self.timer_status.setText(
            self.main.i18n.tr("earnings.timer.status.overtime")
            if snapshot.allow_overtime and snapshot.status == "running"
            else snapshot.status.title()
        )
        finished_countdown = snapshot.mode == "countdown" and snapshot.remaining_seconds == 0 and not snapshot.allow_overtime
        action_state = "overtime" if finished_countdown else ("paused" if snapshot.status == "paused" else "running")
        self._set_timer_action_labels(action_state)
        self.timer_start.setVisible(snapshot.status == "paused")
        self.timer_pause.setVisible(snapshot.status == "running")
        self.timer_finish.setVisible(True)
        self.timer_reset.setVisible(True)
        if snapshot.expired and self._last_expired_session != snapshot.id:
            self._last_expired_session = snapshot.id
            InfoBar.info(
                title=self.main.i18n.tr("earnings.timer.countdown_done.title"),
                content=self.main.i18n.tr("earnings.timer.countdown_done.body"),
                parent=self,
                position=InfoBarPosition.TOP,
                duration=7000,
            )
            self._refresh_sessions()
            self._sync_topbar_timer()
        self._sync_tick_timer(snapshot.status == "running")

    def _start_or_resume(self):
        snapshot = self.service.timer_snapshot()
        try:
            if snapshot is None:
                dialog = QuestPickerDialog(
                    self.service,
                    self,
                    translate=self.main.i18n.tr,
                )
                if not dialog.exec():
                    return
                quest_kind, quest_target = dialog.values()
                target = self.countdown_minutes.value() * 60 if self.timer_mode.currentData() == "countdown" else None
                session_id = self.service.start_session(
                    self.timer_mode.currentData(),
                    target,
                    quest_kind=quest_kind,
                    quest_target_value=quest_target,
                )
                if quest_kind == QuestKind.FOCUS.value:
                    focus_index = self.timer_mode.findData("countdown")
                    if focus_index >= 0:
                        self.timer_mode.setCurrentIndex(focus_index)
                # New sessions begin at zero and may celebrate future progress.
                self._quest_observed_session_id = session_id
                self._quest_observed_checkpoints = 0
                self._quest_observed_complete = False
                self._quest_observed_bonus_complete = False
            else:
                overtime = snapshot.mode == "countdown" and snapshot.remaining_seconds == 0
                self.service.resume_session(overtime=overtime)
            self._timer_tick()
            self._sync_topbar_timer()
        except (ActiveSessionError, ValueError) as error:
            show_fluent_warning(self, "Timer", str(error))

    def _pause_timer(self):
        self.service.pause_session()
        self._timer_tick()
        self._refresh_sessions()
        self._sync_topbar_timer()

    def _finish_timer(self):
        finished = self.service.finish_session()
        recap = self.service.session_recap(finished["id"])
        self.refresh_all()
        self._sync_topbar_timer()
        dialog = SessionRecapDialog(
            recap,
            self,
            translate=self.main.i18n.tr,
        )
        dialog.exec()
        if dialog.start_another:
            self._start_or_resume()

    def _reset_timer(self):
        dialog = DestructiveActionDialog(
            title="Discard session?",
            message="The work session will be removed. Linked earnings will remain and be detached.",
            action_text="Discard",
            parent=self,
            tr_func=self.main.i18n.tr,
        )
        if dialog.exec():
            self.service.reset_session()
            self.refresh_all()
            self._sync_topbar_timer()

    # ---------------------------------------------------------------- goals
    def _create_goal(self):
        dialog = GoalDialog(parent=self)
        if not dialog.exec():
            return
        target, deadline, title, image_data = dialog.values()
        try:
            self.service.create_goal(
                target, deadline, title=title, image_data=image_data
            )
            self.refresh_all()
        except ActiveGoalError:
            replace = MessageBox("Replace active goal?", "Archive the current goal and start this new one?", self)
            replace.yesButton.setText("Archive and replace")
            if replace.exec():
                self.service.create_goal(
                    target,
                    deadline,
                    title=title,
                    image_data=image_data,
                    replace_status=GoalStatus.ARCHIVED,
                )
                self.refresh_all()
        except Exception as error:
            show_fluent_warning(self, "Could not create goal", str(error))

    def _edit_goal(self):
        goal = self.service.active_goal()
        if not goal:
            return
        dialog = GoalDialog(goal, self)
        if dialog.exec():
            target, deadline, title, image_data = dialog.values()
            self.service.update_goal(
                goal["id"],
                target,
                deadline,
                title=title,
                image_data=image_data,
            )
            self.refresh_all()

    def _add_goal_adjustment(self):
        goal = self.service.active_goal()
        if not goal:
            return
        current_progress_cents = int(
            self.service.goal_progress(int(goal["id"]))["earned_cents"]
        )
        dialog = GoalAdjustmentDialog(
            self,
            translate=self.main.i18n.tr,
            current_progress_cents=current_progress_cents,
        )
        if not dialog.exec():
            return
        mode, entered_cents, note = dialog.values()
        try:
            if mode == GoalAdjustmentDialog.SET_TOTAL:
                _adjustment_id, amount_cents = self.service.add_goal_adjustment_to_total(
                    int(goal["id"]), entered_cents, note
                )
            else:
                amount_cents = entered_cents
                self.service.add_goal_adjustment(int(goal["id"]), amount_cents, note)
            self.refresh_all()
            InfoBar.success(
                title=self.main.i18n.tr("earnings.goal.adjust.done.title"),
                content=self.main.i18n.tr(
                    "earnings.goal.adjust.done.content",
                    amount=money(amount_cents),
                ),
                parent=self,
                position=InfoBarPosition.TOP,
                duration=2500,
            )
        except Exception as error:
            show_fluent_warning(
                self,
                self.main.i18n.tr("earnings.goal.adjust.failed"),
                str(error),
            )

    def _archive_goal(self):
        goal = self.service.active_goal()
        if not goal:
            return
        dialog = DestructiveActionDialog(
            title="Archive goal?",
            message="Its current result will be preserved in goal history.",
            action_text="Archive",
            parent=self,
            tr_func=self.main.i18n.tr,
        )
        if dialog.exec():
            self.service.close_goal(goal["id"], status=GoalStatus.ARCHIVED)
            self.refresh_all()

    # --------------------------------------------------------------- dialogs
    def _manage_brands(self):
        BrandManagerDialog(self.service, self).exec()
        self._reload_brands()

    def _settings(self):
        dialog = EarningsSettingsDialog(
            self.service,
            self,
            translate=self.main.i18n.tr,
        )
        if dialog.exec():
            dialog.save()
            self._engagement_settings = self.service.engagement_settings()
            self._success_sound.setVolume(
                self.service.celebration_sound_volume() / 100.0
            )
            self.refresh_all()

    def prompt_upload_entries(self, items: list[dict[str, Any]]) -> int:
        dialog = UploadEarningsDialog(self.service, items, self)
        if not dialog.items or not dialog.exec():
            return 0
        try:
            count = dialog.save_entries()
            self.refresh_all()
            InfoBar.success(title="Earnings added", content=f"Added {count} saved product(s).", parent=self, position=InfoBarPosition.TOP, duration=3500)
            return count
        except Exception as error:
            show_fluent_warning(self, "Could not add saved products", str(error))
            return 0

    # ---------------------------------------------------------------- export
    def _export(self, filtered: bool):
        if self._export_worker is not None and self._export_worker.isRunning():
            return
        default = str(Path.home() / "Desktop" / f"earnings_{datetime.now():%Y%m%d_%H%M%S}.xlsx")
        path, _ = QFileDialog.getSaveFileName(self, "Export earnings", default, "Excel workbook (*.xlsx)")
        if not path:
            return
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        entries = list(self._entries) if filtered else None
        self.export_button.setEnabled(False)
        worker = _EarningsExportWorker(self.service, path, entries, parent=self)
        self._export_worker = worker
        worker.succeeded.connect(self._on_export_succeeded)
        worker.failed.connect(self._on_export_failed)
        worker.finished.connect(self._on_export_finished)
        worker.start()

    def _on_export_succeeded(self, path: str) -> None:
        InfoBar.success(
            title="Export complete",
            content=path,
            parent=self,
            position=InfoBarPosition.TOP,
            duration=5000,
        )

    def _on_export_failed(self, message: str) -> None:
        InfoBar.error(
            title="Export failed",
            content=message,
            parent=self,
            position=InfoBarPosition.TOP,
        )

    def _on_export_finished(self) -> None:
        worker = self._export_worker
        self._export_worker = None
        self.export_button.setEnabled(True)
        if worker is not None:
            worker.deleteLater()

    def shutdown(self, wait_ms: int = 5000) -> bool:
        if self._tick_timer.isActive():
            self._tick_timer.stop()
        worker = self._export_worker
        if worker is not None and worker.isRunning():
            return bool(worker.wait(max(0, int(wait_ms))))
        return True

    def _apply_goal_progress_theme(self) -> None:
        apply_earnings_goal_theme(self)

    def _apply_theme(self):
        apply_earnings_theme(self)

    def retranslate_ui(self):
        tr = self.main.i18n.tr
        self.title.setText(tr("earnings.title"))
        self._update_header_labels()
        self.export_filtered_action.setText(tr("earnings.export.filtered"))
        self.export_all_action.setText(tr("earnings.export.all"))
        self.section_tabs.setTabText(0, tr("earnings.tab.logging"))
        self.section_tabs.setTabText(1, tr("earnings.tab.analytics"))
        self.section_tabs.setTabText(2, tr("earnings.tab.history"))
        self.metric_today.title.setText(tr("earnings.metric.today"))
        self.metric_week.title.setText(tr("earnings.metric.week"))
        self.metric_all.title.setText(tr("earnings.metric.all"))
        self.metric_rate.title.setText(tr("earnings.metric.rate"))
        self.analytics_products.title.setText(tr("earnings.metric.products"))
        self.analytics_hours.title.setText(tr("earnings.metric.hours"))
        self.entry_heading.setText(tr("earnings.add.title"))
        self.add_button.setText(tr("earnings.add.action"))
        self.bulk_add_button.setText(tr("earnings.bulk_add.action"))
        self.bulk_add_button.setAccessibleName(tr("earnings.bulk_add.action"))
        self.bulk_add_button.setToolTip(tr("earnings.bulk_add.tooltip"))
        self.timer_heading.setText(tr("earnings.timer.title"))
        self.goal_heading.setText(tr("earnings.goal.title"))
        self.goal_create.setText(tr("earnings.goal.quest.create.action"))
        self.goal_edit.setText(tr("earnings.goal.edit.action"))
        self.goal_adjust.setText(tr("earnings.goal.adjust.action"))
        self.goal_archive.setText(tr("earnings.goal.archive.action"))
        self.goal_quest_adjust.setText(tr("earnings.goal.adjust.action"))
        self.goal_quest_view.setText(tr("earnings.goal.quest.view"))
        self.performance_heading.setText(tr("earnings.performance.title"))
        for key, target in self.performance_widgets.items():
            target.set_title(tr(self.performance_label_keys[key]))
        self.no_performance_targets.setText(tr("earnings.performance.empty"))
        self.activity_heatmap_heading.setText(tr("earnings.activity_30_days"))
        self.activity_heatmap_explanation.setText(tr("earnings.activity_legend"))
        self.activity_heatmap_legend.retranslate_ui()
        self.activity_heatmap.retranslate_ui()
        for (_value, caption), key in zip(
            self.activity_summary_widgets,
            (
                "earnings.activity.active_days",
                "earnings.activity.total_skus",
                "earnings.activity.best_day",
            ),
        ):
            caption.setText(tr(key))
        self.analytics_heading.setText(tr("earnings.analytics.title"))
        self.projection_heading.setText(tr("earnings.projection.title"))
        self.projection_day.title.setText(tr("earnings.projection.day"))
        self.projection_week.title.setText(tr("earnings.projection.week"))
        self.projection_month.title.setText(tr("earnings.projection.month"))
        self.projection_year.title.setText(tr("earnings.projection.year"))
        self.history_heading.setText(tr("earnings.history.title"))
        self.filter_source.setItemText(0, tr("earnings.history.source.all"))
        self.filter_source.setItemText(1, tr("earnings.history.source.manual"))
        self.sku_label.setText(tr("earnings.field.sku"))
        self.name_label.setText(tr("earnings.field.name"))
        self.brand_label.setText(tr("earnings.field.brand"))
        self.type_label.setText(tr("earnings.field.type"))
        self.date_label.setText(tr("earnings.field.date"))
        self.edit_entry_button.setText(tr("earnings.history.edit"))
        self.bulk_edit_button.setText(tr("earnings.history.bulk_edit"))
        self.bulk_edit_button.setToolTip(tr("earnings.history.bulk_edit.tooltip"))
        self.delete_entry_button.setText(tr("earnings.history.delete"))
        self.clear_filters_button.setText(tr("earnings.history.clear_filters"))
        self.analytics_empty_title.setText(tr("earnings.analytics.empty.title"))
        self.analytics_empty_body.setText(tr("earnings.analytics.empty.body"))
        self.analytics_empty_add.setText(tr("earnings.add.action"))
        self.entries_empty_title.setText(tr("earnings.history.empty.title"))
        self.entries_empty_body.setText(tr("earnings.history.empty.body"))
        self.entries_empty_add.setText(tr("earnings.add.action"))
        self.sessions_empty_title.setText(tr("earnings.sessions.empty.title"))
        self.sessions_empty_body.setText(tr("earnings.sessions.empty.body"))
        self.sessions_empty_add.setText(tr("earnings.sessions.empty.action"))
        self.history_tabs.setTabText(0, tr("earnings.history.earnings"))
        self.history_tabs.setTabText(1, tr("earnings.history.sessions"))
        self.sku_input.setPlaceholderText(tr("earnings.sku.placeholder"))
        self.name_input.setPlaceholderText(tr("earnings.name.placeholder"))
        self.search.setPlaceholderText(tr("earnings.search.placeholder"))
        self._update_history_actions()
        self._refresh_projections()
        self._refresh_goal()
        self._refresh_recent()
        self._timer_tick()
