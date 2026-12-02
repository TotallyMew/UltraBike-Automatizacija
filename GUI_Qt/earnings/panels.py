"""Panel construction helpers for EarningsScreen."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDateTimeEdit,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLayout,
    QProgressBar,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    BodyLabel,
    CaptionLabel,
    ComboBox,
    FluentIcon,
    LineEdit,
    PrimaryPushButton,
    PushButton,
    StrongBodyLabel,
)

from GUI_Qt.earnings.presentation import PRODUCT_TYPES
from GUI_Qt.earnings.widgets import (
    ActivityHeatmap,
    ActivityLegend,
    ActivityMetricTile,
    AnimatedSubmitButton,
    BatchProgressTicks,
    EarningsBurstBadge,
    EarningsChart,
    GoalMilestoneBar,
    MetricCard,
    PerformanceTargetWidget,
    ProjectionMetric,
    QuestCelebrationOverlay,
    QuestProgressWidget,
    configure_earnings_datetime_edit,
)
from GUI_Qt.styles.screen_theme import CARD_MARGINS
from GUI_Qt.styles.theme_config import FONTS, SPACING
from GUI_Qt.widgets.EmptyStateWidget import TableEmptyStack, bind_debounced_search
from GUI_Qt.widgets.workspace import (
    Disclosure,
    WorkspaceColumns,
    bind_text,
    card as workspace_card,
    heading,
)


def make_surface() -> QWidget:
    """Create a styled EarningsScreen card surface container."""
    surface = QWidget()
    surface.setObjectName("earningsSurface")
    surface.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    return surface


def build_metrics_strip(screen) -> QGridLayout:
    """Build the top headline metrics strip shared across all tabs."""
    screen.metrics_layout = QGridLayout()
    screen.metrics_layout.setSpacing(8)
    screen.metric_today = MetricCard("Today")
    screen.metric_week = MetricCard("This week")
    screen.metric_all = MetricCard("All time")
    screen.metric_rate = MetricCard("Effective hourly rate")
    screen.metric_cards = (
        screen.metric_today,
        screen.metric_week,
        screen.metric_all,
        screen.metric_rate,
    )
    screen._arrange_metrics(compact=False)
    return screen.metrics_layout


def build_recent_card(screen) -> QWidget:
    """Build the Recent entries card shown on the Logging tab."""
    recent, box = workspace_card()
    box.addWidget(heading(screen.main, "layout.recent"))
    screen.recent_table = QTableWidget(0, 4)
    screen.recent_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    screen.recent_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    screen.recent_table.verticalHeader().hide()
    screen.recent_table.horizontalHeader().setSectionResizeMode(
        QHeaderView.ResizeMode.Stretch
    )
    screen.recent_table.setShowGrid(False)
    screen.recent_table.setFixedHeight(248)
    screen.recent_stack = TableEmptyStack(
        screen.recent_table,
        title="No recent earnings yet — add your first SKU above",
        description="Your latest logged entries will appear here.",
        icon=FluentIcon.HISTORY,
    )
    screen.recent_stack.setFixedHeight(248)
    box.addWidget(screen.recent_stack)
    link = bind_text(PushButton(), screen.main, "layout.see_records")
    link.clicked.connect(lambda: screen._switch_section("history"))
    box.addWidget(link)
    return recent


def build_entry_panel(screen) -> QWidget:
    """Build the Add earning entry form panel."""
    card = make_surface()
    grid = QGridLayout(card)
    grid.setContentsMargins(*CARD_MARGINS)
    grid.setSpacing(12)
    screen.entry_heading = StrongBodyLabel("Add earning")
    grid.addWidget(screen.entry_heading, 0, 0)
    screen.bulk_add_button = PushButton("Add in bulk")
    screen.bulk_add_button.setObjectName("earningsSecondaryAction")
    screen.bulk_add_button.setFixedHeight(32)
    screen.bulk_add_button.setMinimumWidth(112)
    screen.bulk_add_button.clicked.connect(screen._add_entries_in_bulk)
    grid.addWidget(screen.bulk_add_button, 0, 1, Qt.AlignmentFlag.AlignRight)

    screen.sku_input = LineEdit()
    screen.sku_input.setPlaceholderText("SKU (required)")
    screen.name_input = LineEdit()
    screen.name_input.setPlaceholderText("Optional product name")
    screen.brand_input = ComboBox()
    screen.type_input = ComboBox()
    for key, label in PRODUCT_TYPES:
        screen.type_input.addItem(label, userData=key)
    screen.date_input = QDateTimeEdit(datetime.now())
    configure_earnings_datetime_edit(screen.date_input)

    screen.add_button = AnimatedSubmitButton("Add earning")
    screen.add_button.setObjectName("earningsPrimaryAction")
    screen.add_button.setMinimumWidth(0)
    screen.add_button.setMaximumWidth(16777215)
    screen.add_button.setSizePolicy(
        QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
    )
    screen.add_button.setMinimumHeight(40)
    screen.add_button.clicked.connect(screen._add_entry)
    screen.sku_input.returnPressed.connect(screen._add_entry)
    screen.name_input.returnPressed.connect(screen._add_entry)
    screen.sku_input.textEdited.connect(screen._on_sku_text_edited)
    screen.date_input.dateTimeChanged.connect(screen._on_date_input_edited)

    screen.sku_label = CaptionLabel("SKU *")
    screen.name_label = CaptionLabel("Product name")
    screen.brand_label = CaptionLabel("Brand")
    screen.type_label = CaptionLabel("Product type")
    screen.date_label = CaptionLabel("Date and time")

    def field(label: QLabel, control: QWidget) -> QWidget:
        wrapper = QWidget()
        wrapper.setObjectName("earningsField")
        wrapper.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        wrapper.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        box = QVBoxLayout(wrapper)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(5)
        box.addWidget(label)
        box.addWidget(control)
        return wrapper

    grid.addWidget(field(screen.sku_label, screen.sku_input), 1, 0)
    grid.addWidget(field(screen.name_label, screen.name_input), 1, 1)
    grid.addWidget(field(screen.brand_label, screen.brand_input), 2, 0)
    grid.addWidget(field(screen.type_label, screen.type_input), 2, 1)
    grid.addWidget(field(screen.date_label, screen.date_input), 3, 0, 1, 2)
    grid.addWidget(screen.add_button, 4, 0, 1, 2)

    screen.batch_counter = BatchProgressTicks()
    screen.batch_counter.setMaximumWidth(200)
    grid.addWidget(screen.batch_counter, 5, 0, 1, 2, Qt.AlignmentFlag.AlignRight)
    screen.earning_burst = EarningsBurstBadge(card)
    grid.setColumnStretch(0, 1)
    grid.setColumnStretch(1, 1)
    return card


def build_timer_panel(screen) -> QWidget:
    """Build the Work timer & session quest panel."""
    card = make_surface()
    layout = QVBoxLayout(card)
    layout.setContentsMargins(*CARD_MARGINS)
    layout.setSpacing(12)

    row = QHBoxLayout()
    screen.timer_heading = StrongBodyLabel("Work timer")
    row.addWidget(screen.timer_heading)
    row.addStretch()
    screen.timer_mode = ComboBox()
    screen.timer_mode.addItem("Stopwatch", userData="stopwatch")
    screen.timer_mode.addItem("Countdown", userData="countdown")
    screen.timer_mode.currentIndexChanged.connect(screen._timer_mode_changed)
    row.addWidget(screen.timer_mode)
    layout.addLayout(row)

    screen.timer_display = QLabel("00:00:00")
    screen.timer_display.setAlignment(Qt.AlignmentFlag.AlignCenter)
    screen.timer_display.setFont(QFont(FONTS["family"], 30, QFont.Weight.Bold))
    layout.addWidget(screen.timer_display)

    screen.session_earnings = StrongBodyLabel("Session earnings: €0.00")
    screen.session_earnings.setAlignment(Qt.AlignmentFlag.AlignCenter)
    screen.session_earnings.setObjectName("sessionEarnings")
    layout.addWidget(screen.session_earnings)

    screen.session_products = CaptionLabel("SKUs logged this session: 0")
    screen.session_products.setAlignment(Qt.AlignmentFlag.AlignCenter)
    layout.addWidget(screen.session_products)

    screen.timer_status = CaptionLabel("Ready")
    screen.timer_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
    layout.addWidget(screen.timer_status)

    screen.quest_progress = QuestProgressWidget(card)
    layout.addWidget(screen.quest_progress)

    countdown = QHBoxLayout()
    screen.countdown_minutes = QSpinBox()
    screen.countdown_minutes.setRange(1, 24 * 60)
    screen.countdown_minutes.setValue(25)
    screen.countdown_minutes.setSuffix(" min")
    countdown.addWidget(screen.countdown_minutes)
    for value in (25, 45, 60):
        button = PushButton(str(value))
        button.setToolTip(f"{value} minutes")
        button.clicked.connect(
            lambda _=False, minutes=value: screen.countdown_minutes.setValue(minutes)
        )
        countdown.addWidget(button)
    screen.countdown_row = QWidget()
    screen.countdown_row.setLayout(countdown)
    screen.countdown_row.setVisible(False)
    layout.addWidget(screen.countdown_row)

    # The timer actions form a compact two-by-two group in the action column.
    timer_actions = QGridLayout()
    timer_actions.setSpacing(8)
    screen.timer_start = PrimaryPushButton("Start", screen)
    screen.timer_pause = PrimaryPushButton("Pause", screen)
    screen.timer_finish = PushButton("Finish session", screen)
    screen.timer_reset = PushButton("Discard", screen)
    screen.timer_start.setObjectName("timerStart")
    screen.timer_pause.setObjectName("timerStart")
    screen.timer_finish.setObjectName("timerSecondary")
    screen.timer_reset.setObjectName("earningsDangerAction")
    for button in (
        screen.timer_start,
        screen.timer_pause,
        screen.timer_finish,
        screen.timer_reset,
    ):
        button.setFixedHeight(36)
    screen.timer_start.setMinimumWidth(96)
    screen.timer_pause.setMinimumWidth(96)
    screen.timer_finish.setMinimumWidth(132)
    screen.timer_reset.setMinimumWidth(84)
    screen.timer_start.clicked.connect(screen._start_or_resume)
    screen.timer_pause.clicked.connect(screen._pause_timer)
    screen.timer_finish.clicked.connect(screen._finish_timer)
    screen.timer_reset.clicked.connect(screen._reset_timer)
    for index, button in enumerate(
        (screen.timer_start, screen.timer_pause, screen.timer_finish, screen.timer_reset)
    ):
        timer_actions.addWidget(button, index // 2, index % 2)
    layout.addLayout(timer_actions)

    screen.quest_celebration = QuestCelebrationOverlay(card)
    screen._set_timer_action_labels("ready")
    return card


def build_goal_quest_panel(screen) -> QWidget:
    """Build the sidebar Current money goal quest panel."""
    card = make_surface()
    card.setObjectName("earningsGoalQuest")
    card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

    layout = QVBoxLayout(card)
    layout.setContentsMargins(*CARD_MARGINS)
    layout.setSpacing(12)
    layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)

    screen.goal_quest_header_layout = QGridLayout()
    screen.goal_quest_header_layout.setHorizontalSpacing(SPACING["sm"])
    screen.goal_quest_header_layout.setVerticalSpacing(SPACING["sm"])
    screen.goal_quest_title = StrongBodyLabel("Current money goal")
    screen.goal_quest_title.setWordWrap(True)
    screen.goal_quest_level = CaptionLabel("")
    screen.goal_quest_level.setAlignment(
        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
    )

    screen.goal_quest_create = PrimaryPushButton("Create goal")
    screen.goal_quest_adjust = PushButton("Adjust progress")
    screen.goal_quest_view = PushButton("View forecast")
    screen.goal_quest_create.setObjectName("earningsPrimaryAction")
    screen.goal_quest_adjust.setObjectName("earningsSecondaryAction")
    screen.goal_quest_view.setObjectName("earningsSecondaryAction")
    for button in (
        screen.goal_quest_create,
        screen.goal_quest_adjust,
        screen.goal_quest_view,
    ):
        button.setFixedHeight(34)
        button.setMinimumWidth(104)
    screen.goal_quest_create.clicked.connect(screen._create_goal)
    screen.goal_quest_adjust.clicked.connect(screen._add_goal_adjustment)
    screen.goal_quest_view.clicked.connect(lambda: screen._switch_section("analytics"))
    screen._arrange_goal_quest_header(compact=False)
    layout.addLayout(screen.goal_quest_header_layout)

    screen.goal_quest_empty = BodyLabel("")
    screen.goal_quest_empty.setWordWrap(True)
    layout.addWidget(screen.goal_quest_empty)

    screen.goal_quest_details = QWidget()
    screen.goal_quest_details.setObjectName("earningsGoalQuestDetails")
    details = QHBoxLayout(screen.goal_quest_details)
    details.setContentsMargins(0, 0, 0, 0)
    details.setSpacing(SPACING["sm"])
    details.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)

    screen.goal_quest_image = QLabel()
    screen.goal_quest_image.setObjectName("earningsGoalImage")
    screen.goal_quest_image.setProperty("ubAllowBg", True)
    screen.goal_quest_image.setFixedSize(76, 76)
    screen.goal_quest_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
    details.addWidget(screen.goal_quest_image, 0, Qt.AlignmentFlag.AlignTop)

    metrics = QWidget()
    metrics.setObjectName("earningsGoalQuestMetrics")
    metrics_layout = QVBoxLayout(metrics)
    metrics_layout.setContentsMargins(0, 0, 0, 0)
    metrics_layout.setSpacing(SPACING["sm"])

    value_row = QHBoxLayout()
    value_row.setSpacing(SPACING["sm"])
    screen.goal_quest_value = StrongBodyLabel("")
    screen.goal_quest_value.setWordWrap(True)
    screen.goal_quest_percentage = StrongBodyLabel("")
    screen.goal_quest_percentage.setAlignment(
        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
    )
    screen.goal_quest_percentage.setMinimumWidth(64)
    value_row.addWidget(screen.goal_quest_value, 1)
    value_row.addWidget(screen.goal_quest_percentage)
    metrics_layout.addLayout(value_row)

    screen.goal_quest_progress = GoalMilestoneBar()
    screen.goal_quest_progress.setFixedHeight(14)
    metrics_layout.addWidget(screen.goal_quest_progress)

    footer = QHBoxLayout()
    footer.setSpacing(SPACING["sm"])
    screen.goal_quest_next = CaptionLabel("")
    screen.goal_quest_next.setWordWrap(True)
    screen.goal_quest_remaining = CaptionLabel("")
    screen.goal_quest_remaining.setWordWrap(True)
    screen.goal_quest_remaining.setAlignment(
        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
    )
    footer.addWidget(screen.goal_quest_next, 1)
    footer.addWidget(screen.goal_quest_remaining, 1)
    metrics_layout.addLayout(footer)
    details.addWidget(metrics, 1)
    layout.addWidget(screen.goal_quest_details)
    return card


def build_projection_panel(screen) -> QWidget:
    """Build the Income at your current pace projection card."""
    card = make_surface()
    card.setToolTip(
        "Estimates use your measured effective hourly rate and configured work schedule. "
        "They do not account for holidays, breaks, or changes in pace."
    )
    layout = QVBoxLayout(card)
    layout.setContentsMargins(*CARD_MARGINS)
    layout.setSpacing(12)
    screen.projection_heading = StrongBodyLabel("Income at your current pace")
    screen.projection_basis = CaptionLabel("")
    screen.projection_basis.setWordWrap(True)
    layout.addWidget(screen.projection_heading)
    layout.addWidget(screen.projection_basis)
    screen.projection_metrics_layout = QGridLayout()
    screen.projection_metrics_layout.setHorizontalSpacing(12)
    screen.projection_metrics_layout.setVerticalSpacing(6)
    screen.projection_day = ProjectionMetric("Work day")
    screen.projection_week = ProjectionMetric("Work week")
    screen.projection_month = ProjectionMetric("Average month")
    screen.projection_year = ProjectionMetric("Work year")
    screen.projection_metrics = (
        screen.projection_day,
        screen.projection_week,
        screen.projection_month,
        screen.projection_year,
    )
    screen._arrange_projection_metrics(compact=True)
    layout.addLayout(screen.projection_metrics_layout)
    return card


def build_goal_panel(screen) -> QWidget:
    """Build the Money goal and forecast analytics card."""
    card = make_surface()
    card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
    layout = QVBoxLayout(card)
    layout.setContentsMargins(14, 10, 14, 10)
    layout.setSpacing(0)
    layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)

    header = QHBoxLayout()
    screen.goal_heading = StrongBodyLabel("Money goal and forecast")
    header.addWidget(screen.goal_heading)
    header.addStretch()
    screen.goal_create = PrimaryPushButton("Create goal")
    screen.goal_create.setObjectName("earningsPrimaryAction")
    screen.goal_create.setFixedSize(128, 34)
    screen.goal_edit = PushButton("Edit")
    screen.goal_adjust = PushButton("Add progress")
    screen.goal_archive = PushButton("Archive")
    screen.goal_adjust.setObjectName("earningsSecondaryAction")
    screen.goal_edit.setObjectName("earningsSecondaryAction")
    screen.goal_archive.setObjectName("earningsSecondaryAction")
    screen.goal_edit.setFixedHeight(34)
    screen.goal_edit.setMinimumWidth(70)
    screen.goal_adjust.setFixedHeight(34)
    screen.goal_adjust.setMinimumWidth(108)
    screen.goal_archive.setFixedHeight(34)
    screen.goal_archive.setMinimumWidth(82)
    screen.goal_create.clicked.connect(screen._create_goal)
    screen.goal_adjust.clicked.connect(screen._add_goal_adjustment)
    screen.goal_edit.clicked.connect(screen._edit_goal)
    screen.goal_archive.clicked.connect(screen._archive_goal)
    header.addWidget(screen.goal_create)
    header.addWidget(screen.goal_adjust)
    header.addWidget(screen.goal_edit)
    header.addWidget(screen.goal_archive)
    layout.addLayout(header)

    screen.goal_empty = BodyLabel("Create a money goal to see your forecast.")
    screen.goal_empty.setWordWrap(True)
    screen.goal_empty.setContentsMargins(0, SPACING["sm"], 0, 0)
    layout.addWidget(screen.goal_empty)

    screen.goal_details = QWidget()
    screen.goal_details.setObjectName("earningsGoalDetails")
    screen.goal_details.setSizePolicy(
        QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum
    )
    details = QVBoxLayout(screen.goal_details)
    details.setContentsMargins(0, SPACING["md"], 0, 0)
    details.setSpacing(0)
    details.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)

    hero = QHBoxLayout()
    hero.setSpacing(SPACING["md"])
    screen.goal_image = QLabel()
    screen.goal_image.setObjectName("earningsGoalImage")
    screen.goal_image.setProperty("ubAllowBg", True)
    screen.goal_image.setFixedSize(112, 84)
    screen.goal_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
    hero.addWidget(screen.goal_image, 0, Qt.AlignmentFlag.AlignTop)

    primary = QWidget()
    primary.setObjectName("earningsGoalPrimary")
    primary_layout = QVBoxLayout(primary)
    primary_layout.setContentsMargins(0, 0, 0, 0)
    primary_layout.setSpacing(SPACING["xs"])
    screen.goal_custom_title = StrongBodyLabel("")
    screen.goal_custom_title.setWordWrap(True)
    primary_layout.addWidget(screen.goal_custom_title)

    summary = QHBoxLayout()
    summary.setSpacing(SPACING["sm"])
    screen.goal_title = BodyLabel("")
    screen.goal_title.setWordWrap(True)
    screen.goal_percentage = BodyLabel("")
    screen.goal_percentage.setAlignment(
        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
    )
    screen.goal_percentage.setMinimumWidth(64)
    summary.addWidget(screen.goal_title, 1)
    summary.addWidget(screen.goal_percentage)
    primary_layout.addLayout(summary)

    screen.goal_remaining = CaptionLabel("")
    screen.goal_remaining.setWordWrap(True)
    primary_layout.addWidget(screen.goal_remaining)

    screen.goal_progress = QProgressBar()
    screen.goal_progress.setRange(0, 1000)
    screen.goal_progress.setTextVisible(False)
    screen.goal_progress.setFixedHeight(12)
    primary_layout.addWidget(screen.goal_progress)
    hero.addWidget(primary, 1)
    details.addLayout(hero)

    screen.goal_adjustment_block = QWidget()
    screen.goal_adjustment_block.setObjectName("earningsGoalAdjustment")
    screen.goal_adjustment_block.setSizePolicy(
        QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum
    )
    adjustment_layout = QVBoxLayout(screen.goal_adjustment_block)
    adjustment_layout.setContentsMargins(0, SPACING["sm"], 0, 0)
    adjustment_layout.setSpacing(SPACING["xs"])
    adjustment_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
    screen.goal_adjustment_summary = CaptionLabel("")
    screen.goal_adjustment_summary.setWordWrap(True)
    screen.goal_adjustment_note = CaptionLabel("")
    screen.goal_adjustment_note.setWordWrap(True)
    adjustment_layout.addWidget(screen.goal_adjustment_summary)
    adjustment_layout.addWidget(screen.goal_adjustment_note)
    details.addWidget(screen.goal_adjustment_block)

    screen.goal_forecast_block = QWidget()
    screen.goal_forecast_block.setObjectName("earningsGoalForecast")
    screen.goal_forecast_block.setSizePolicy(
        QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum
    )
    forecast_layout = QVBoxLayout(screen.goal_forecast_block)
    forecast_layout.setContentsMargins(0, SPACING["md"], 0, 0)
    forecast_layout.setSpacing(SPACING["xs"])
    forecast_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
    screen.goal_forecast = BodyLabel("")
    screen.goal_forecast.setWordWrap(True)
    screen.goal_forecast_detail = CaptionLabel("")
    screen.goal_forecast_detail.setWordWrap(True)
    forecast_layout.addWidget(screen.goal_forecast)
    forecast_layout.addWidget(screen.goal_forecast_detail)

    screen.goal_deadline = CaptionLabel("")
    screen.goal_deadline.setWordWrap(True)
    screen.goal_deadline.setContentsMargins(0, SPACING["xs"], 0, 0)
    forecast_layout.addWidget(screen.goal_deadline)
    details.addWidget(screen.goal_forecast_block)
    layout.addWidget(screen.goal_details)
    screen._goal_is_complete = False
    return card


def build_trend_panel(screen) -> QWidget:
    """Build the Earnings trend chart panel."""
    card = make_surface()
    layout = QVBoxLayout(card)
    layout.setContentsMargins(*CARD_MARGINS)
    layout.setSpacing(12)

    header = QHBoxLayout()
    screen.analytics_heading = StrongBodyLabel("Earnings trend")
    header.addWidget(screen.analytics_heading)
    header.addStretch()
    screen.period = ComboBox()
    for label, key in (
        ("Hourly", "hourly"),
        ("Daily", "daily"),
        ("Weekly", "weekly"),
        ("Monthly", "monthly"),
        ("Quarterly", "quarterly"),
        ("Yearly", "yearly"),
        ("All time", "all_time"),
    ):
        screen.period.addItem(label, userData=key)
    screen.period.setCurrentIndex(1)
    screen.period.currentIndexChanged.connect(screen._refresh_analytics)
    header.addWidget(screen.period)
    layout.addLayout(header)

    screen.chart = EarningsChart()
    screen.analytics_empty = QWidget()
    screen.analytics_empty.setObjectName("earningsEmptyState")
    screen.analytics_empty.setMinimumHeight(118)
    screen.analytics_empty.setMaximumHeight(132)
    empty_layout = QVBoxLayout(screen.analytics_empty)
    empty_layout.setContentsMargins(12, 10, 12, 10)
    empty_layout.setSpacing(5)
    empty_layout.addStretch()
    screen.analytics_empty_title = StrongBodyLabel("No earnings recorded yet")
    screen.analytics_empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
    screen.analytics_empty_body = CaptionLabel(
        "Add your first earning to start seeing trends, hourly rate, brands, and product-type breakdowns."
    )
    screen.analytics_empty_body.setSizePolicy(
        QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
    )
    screen.analytics_empty_body.setWordWrap(True)
    screen.analytics_empty_body.setAlignment(Qt.AlignmentFlag.AlignCenter)
    screen.analytics_empty_add = PrimaryPushButton("Add earning")
    screen.analytics_empty_add.setObjectName("earningsPrimaryAction")
    screen.analytics_empty_add.setFixedSize(140, 34)
    screen.analytics_empty_add.clicked.connect(screen._go_to_logging)
    empty_layout.addWidget(screen.analytics_empty_title)
    empty_layout.addWidget(screen.analytics_empty_body)
    empty_layout.addWidget(screen.analytics_empty_add, 0, Qt.AlignmentFlag.AlignCenter)
    empty_layout.addStretch()
    layout.addWidget(screen.analytics_empty)
    layout.addWidget(screen.chart)

    breakdown = QHBoxLayout()
    screen.type_breakdown = CaptionLabel("")
    screen.type_breakdown.setWordWrap(True)
    screen.brand_breakdown = CaptionLabel("")
    screen.brand_breakdown.setWordWrap(True)
    breakdown.addWidget(screen.type_breakdown, 1)
    breakdown.addWidget(screen.brand_breakdown, 1)
    layout.addLayout(breakdown)
    return card


def build_performance_panel(screen) -> QWidget:
    """Build the Daily and weekly targets performance card."""
    card = make_surface()
    layout = QVBoxLayout(card)
    layout.setContentsMargins(*CARD_MARGINS)
    layout.setSpacing(12)

    header = QHBoxLayout()
    screen.performance_heading = StrongBodyLabel("Daily and weekly targets")
    header.addWidget(screen.performance_heading)
    header.addStretch()
    screen.streak_label = CaptionLabel("")
    screen.streak_label.setObjectName("earningsStreakBadge")
    screen.streak_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    screen.streak_label.setMinimumHeight(26)
    header.addWidget(screen.streak_label)
    layout.addLayout(header)

    grid = QGridLayout()
    grid.setHorizontalSpacing(8)
    grid.setVerticalSpacing(8)
    grid.setColumnStretch(0, 1)
    grid.setColumnStretch(1, 1)
    screen.performance_widgets = {}
    definitions = (
        ("daily_money", "Daily earnings", "earnings.performance.daily_money"),
        ("weekly_money", "Weekly earnings", "earnings.performance.weekly_money"),
        ("daily_time", "Daily work time", "earnings.performance.daily_time"),
        ("weekly_time", "Weekly work time", "earnings.performance.weekly_time"),
    )
    screen.performance_label_keys = {}
    for index, (key, label, label_key) in enumerate(definitions):
        target = PerformanceTargetWidget(label)
        grid.addWidget(target, index // 2, index % 2)
        screen.performance_widgets[key] = target
        screen.performance_label_keys[key] = label_key
    layout.addLayout(grid)

    screen.no_performance_targets = CaptionLabel(
        "Set targets in Earnings settings to see progress and streaks."
    )
    screen.no_performance_targets.setWordWrap(True)
    layout.addWidget(screen.no_performance_targets)
    return card


def build_activity_block(screen) -> QWidget:
    """Build the 30-day product activity heatmap and summary metrics block."""
    block = QWidget()
    block.setObjectName("earningsActivityBlock")
    block.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    activity_layout = QVBoxLayout(block)
    activity_layout.setContentsMargins(12, 11, 12, 12)
    activity_layout.setSpacing(7)

    heatmap_header = QHBoxLayout()
    screen.activity_heatmap_heading = CaptionLabel("Product activity · last 30 days")
    screen.activity_heatmap_heading.setObjectName("activityHeatmapHeading")
    heatmap_header.addWidget(screen.activity_heatmap_heading)
    heatmap_header.addStretch()
    screen.activity_heatmap_legend = ActivityLegend(screen.main.i18n.tr)
    heatmap_header.addWidget(screen.activity_heatmap_legend)
    activity_layout.addLayout(heatmap_header)

    screen.activity_heatmap_explanation = CaptionLabel(
        "Each square is one day. Darker means more SKUs logged."
    )
    screen.activity_heatmap_explanation.setWordWrap(True)
    activity_layout.addWidget(screen.activity_heatmap_explanation)

    screen.activity_heatmap = ActivityHeatmap(screen.main.i18n.tr)
    activity_layout.addWidget(screen.activity_heatmap)

    screen.activity_summary = QWidget()
    screen.activity_summary.setObjectName("earningsActivitySummary")
    summary_layout = QGridLayout(screen.activity_summary)
    summary_layout.setContentsMargins(0, 2, 0, 0)
    summary_layout.setHorizontalSpacing(8)
    summary_layout.setVerticalSpacing(2)
    screen.activity_summary_widgets = []
    screen.activity_summary_cards = []
    for column in range(3):
        metric = ActivityMetricTile()
        metric.setObjectName("earningsActivityMetric")
        metric_layout = QVBoxLayout(metric)
        metric_layout.setContentsMargins(10, 8, 10, 8)
        metric_layout.setSpacing(1)
        value = QLabel("0")
        value.setObjectName("earningsActivityValue")
        caption = CaptionLabel("")
        caption.setObjectName("earningsActivityCaption")
        metric_layout.addWidget(value)
        metric_layout.addWidget(caption)
        summary_layout.addWidget(metric, 0, column)
        summary_layout.setColumnStretch(column, 1)
        screen.activity_summary_widgets.append((value, caption))
        screen.activity_summary_cards.append(metric)
    activity_layout.addWidget(screen.activity_summary)
    return block


def build_analytics_panels(screen) -> QWidget:
    """Assemble the complete Analytics tab page and all its sub-panels."""
    screen.analytics_page = QWidget()
    screen.analytics_page.setObjectName("earningsAnalyticsPage")
    analytics_layout = QVBoxLayout(screen.analytics_page)
    analytics_layout.setContentsMargins(0, 0, 0, 0)
    analytics_layout.setSpacing(10)

    screen._analytics_workspace = WorkspaceColumns(sidebar_width=360)
    analytics_layout.addWidget(screen._analytics_workspace)
    analytics_main = screen._analytics_workspace.main_layout
    analytics_side = screen._analytics_workspace.side_layout

    screen.trend_panel = build_trend_panel(screen)
    analytics_main.addWidget(screen.trend_panel)

    screen.analytics_metrics_layout = QGridLayout()
    screen.analytics_metrics_layout.setSpacing(8)
    screen.analytics_products = MetricCard("Products")
    screen.analytics_hours = MetricCard("Tracked hours")
    screen.analytics_metric_cards = (
        screen.analytics_products,
        screen.analytics_hours,
    )
    screen._arrange_analytics_metrics(compact=False)
    screen.goal_panel = build_goal_panel(screen)
    details = Disclosure(screen.main, "layout.analytics_details")
    details.body_layout.addLayout(screen.analytics_metrics_layout)
    details.body_layout.addWidget(screen.goal_panel)
    analytics_main.addWidget(details)

    screen.activity_block = build_activity_block(screen)
    analytics_main.addWidget(screen.activity_block)
    analytics_main.addStretch()

    screen.projection_panel = build_projection_panel(screen)
    screen.performance_panel = build_performance_panel(screen)
    analytics_side.addWidget(screen.projection_panel)
    analytics_side.addWidget(screen.performance_panel)
    analytics_side.addStretch()

    screen.analytics_page.hide()
    return screen.analytics_page


def build_history_panel(screen) -> QWidget:
    """Build the History tab panel with filters, entries table, and sessions table."""
    card = QWidget()
    card.setObjectName("earningsFlatSection")
    card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    layout = QVBoxLayout(card)
    layout.setContentsMargins(24, 16, 24, 16)
    layout.setSpacing(8)
    layout.setAlignment(Qt.AlignmentFlag.AlignTop)

    heading_row = QHBoxLayout()
    screen.history_heading = StrongBodyLabel("History")
    screen.filtered_total = StrongBodyLabel("")
    heading_row.addWidget(screen.history_heading)
    heading_row.addStretch()
    heading_row.addWidget(screen.filtered_total)
    screen.history_heading_row = heading_row
    layout.addLayout(heading_row)

    screen.search = LineEdit()
    screen.search.setPlaceholderText("Search SKU, name, or brand")
    screen._search_debounce_timer = bind_debounced_search(
        screen.search,
        screen._refresh_entries,
        delay_ms=200,
        enable_clear_button=True,
    )
    screen.filter_brand = ComboBox()
    screen.filter_brand.currentIndexChanged.connect(screen._refresh_entries)
    screen.filter_type = ComboBox()
    screen.filter_type.addItem("All types", userData=None)
    for key, label in PRODUCT_TYPES:
        screen.filter_type.addItem(label, userData=key)
    screen.filter_type.currentIndexChanged.connect(screen._refresh_entries)
    screen.filter_source = ComboBox()
    screen.filter_source.addItem(
        screen.main.i18n.tr("earnings.history.source.all"), userData=None
    )
    screen.filter_source.addItem(
        screen.main.i18n.tr("earnings.history.source.manual"), userData="manual"
    )
    screen.filter_source.currentIndexChanged.connect(screen._refresh_entries)
    screen.filter_date = ComboBox()
    screen.filter_date.addItem("All dates", userData=None)
    screen.filter_date.addItem("Today", userData=1)
    screen.filter_date.addItem("Last 7 days", userData=7)
    screen.filter_date.addItem("Last 30 days", userData=30)
    screen.filter_date.currentIndexChanged.connect(screen._refresh_entries)

    screen.clear_filters_button = PushButton("Clear filters")
    screen.clear_filters_button.setObjectName("earningsSecondaryAction")
    screen.clear_filters_button.clicked.connect(screen._clear_history_filters)
    screen.clear_filters_button.setVisible(False)
    screen.edit_entry_button = PushButton("Edit")
    screen.edit_entry_button.setObjectName("earningsSecondaryAction")
    screen.edit_entry_button.setToolTip("Edit selected earning")
    screen.edit_entry_button.clicked.connect(screen._edit_selected_entry)
    screen.edit_entry_button.setVisible(False)
    screen.bulk_edit_button = PushButton("Edit selected")
    screen.bulk_edit_button.setObjectName("earningsSecondaryAction")
    screen.bulk_edit_button.setToolTip(
        "Apply the same brand, product type, or date to selected earnings"
    )
    screen.bulk_edit_button.clicked.connect(screen._bulk_edit_selected_entries)
    screen.bulk_edit_button.setVisible(False)
    screen.history_heading_row.insertWidget(2, screen.bulk_edit_button)
    screen.delete_entry_button = PushButton("Delete")
    screen.delete_entry_button.setObjectName("earningsDangerAction")
    screen.delete_entry_button.setToolTip("Delete selected earning")
    screen.delete_entry_button.clicked.connect(screen._delete_selected_entry)
    screen.delete_entry_button.setVisible(False)

    for combo in (
        screen.filter_brand,
        screen.filter_type,
        screen.filter_source,
        screen.filter_date,
    ):
        combo.setMinimumWidth(90)
        combo.setMaximumWidth(150)
        combo.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
    screen.edit_entry_button.setMinimumWidth(72)
    screen.edit_entry_button.setMaximumWidth(110)
    screen.edit_entry_button.setFixedHeight(34)
    screen.bulk_edit_button.setMinimumWidth(112)
    screen.bulk_edit_button.setMaximumWidth(170)
    screen.bulk_edit_button.setFixedHeight(34)
    screen.delete_entry_button.setMinimumWidth(78)
    screen.delete_entry_button.setMaximumWidth(110)
    screen.delete_entry_button.setFixedHeight(34)
    screen.clear_filters_button.setFixedHeight(34)

    screen.history_toolbar = QWidget()
    screen.history_toolbar.setObjectName("earningsToolbar")
    screen.history_toolbar_layout = QGridLayout(screen.history_toolbar)
    screen.history_toolbar_layout.setContentsMargins(0, 0, 0, 0)
    screen.history_toolbar_layout.setHorizontalSpacing(8)
    screen.history_toolbar_layout.setVerticalSpacing(8)
    screen._record_filter_fields = []
    for key, control in (
        ("layout.filter.search", screen.search),
        ("layout.filter.brand", screen.filter_brand),
        ("layout.filter.type", screen.filter_type),
        ("layout.filter.source", screen.filter_source),
        ("layout.filter.date", screen.filter_date),
    ):
        field = QWidget()
        field.setObjectName("earningsField")
        field.setStyleSheet("#earningsField { background: transparent; }")
        field_box = QVBoxLayout(field)
        field_box.setContentsMargins(0, 0, 0, 0)
        field_box.setSpacing(4)
        field_box.addWidget(bind_text(CaptionLabel(), screen.main, key))
        control.setMinimumWidth(0)
        control.setMaximumWidth(16777215)
        field_box.addWidget(control)
        screen._record_filter_fields.append(field)
    screen._arrange_history_toolbar(compact=False)
    layout.addWidget(screen.history_toolbar)

    screen.selection_hint = CaptionLabel("")
    screen.selection_hint.setWordWrap(True)
    layout.addWidget(screen.selection_hint)

    screen.history_tabs = QTabWidget()
    screen.history_tabs.setObjectName("earningsHistoryTabs")
    screen.entries_table = QTableWidget(0, 10)
    screen.entries_table.setObjectName("earningsEntriesTable")
    screen.entries_table.setHorizontalHeaderLabels(
        ["#", "Date", "SKU", "Name", "Brand", "Type", "Source", "Earning", "Session", "ID"]
    )
    screen.entries_table.setColumnHidden(9, True)
    screen.entries_table.setSelectionBehavior(
        QAbstractItemView.SelectionBehavior.SelectRows
    )
    screen.entries_table.setSelectionMode(
        QAbstractItemView.SelectionMode.ExtendedSelection
    )
    screen.entries_table.setAccessibleName("Earnings history")
    screen.entries_table.setAccessibleDescription(
        "Use Control-click or Shift-click to select multiple earnings; Control+A selects all"
    )
    screen.entries_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    screen.entries_table.setAlternatingRowColors(True)
    screen.entries_table.setShowGrid(False)
    screen.entries_table.setWordWrap(False)
    screen.entries_table.verticalHeader().setVisible(False)
    screen.entries_table.verticalHeader().setDefaultSectionSize(36)
    screen.entries_table.horizontalHeader().setMinimumHeight(42)
    screen.entries_table.horizontalHeader().setHighlightSections(False)
    screen.entries_table.setHorizontalScrollMode(
        QAbstractItemView.ScrollMode.ScrollPerPixel
    )
    screen.entries_table.setVerticalScrollMode(
        QAbstractItemView.ScrollMode.ScrollPerPixel
    )
    screen.entries_table.setSortingEnabled(True)
    screen.entries_table.doubleClicked.connect(screen._edit_selected_entry)
    screen.entries_table.itemSelectionChanged.connect(screen._update_history_actions)
    entries_header = screen.entries_table.horizontalHeader()
    entries_header.setDefaultAlignment(
        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
    )
    screen.entries_table.horizontalHeaderItem(0).setTextAlignment(
        Qt.AlignmentFlag.AlignCenter
    )
    for column in range(9):
        entries_header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
    entries_header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
    for column, width in {
        0: 54,
        1: 150,
        2: 120,
        4: 120,
        5: 100,
        6: 125,
        7: 100,
        8: 110,
    }.items():
        screen.entries_table.setColumnWidth(column, width)

    screen.entries_empty_state = QWidget()
    screen.entries_empty_state.setObjectName("earningsEmptyState")
    empty_layout = QVBoxLayout(screen.entries_empty_state)
    empty_layout.setContentsMargins(16, 18, 16, 18)
    empty_layout.setSpacing(5)
    empty_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
    screen.entries_empty_title = StrongBodyLabel("No earnings yet")
    screen.entries_empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
    screen.entries_empty_body = CaptionLabel("Your logged products will appear here.")
    screen.entries_empty_body.setAlignment(Qt.AlignmentFlag.AlignCenter)
    screen.entries_empty_add = PrimaryPushButton("Add earning")
    screen.entries_empty_add.setObjectName("earningsPrimaryAction")
    screen.entries_empty_add.setFixedSize(140, 34)
    screen.entries_empty_add.clicked.connect(screen._go_to_logging)
    empty_layout.addWidget(screen.entries_empty_title)
    empty_layout.addWidget(screen.entries_empty_body)
    empty_layout.addWidget(screen.entries_empty_add, 0, Qt.AlignmentFlag.AlignCenter)

    screen.entries_stack = QStackedWidget()
    screen.entries_stack.addWidget(screen.entries_table)
    screen.entries_stack.addWidget(screen.entries_empty_state)
    entry_page = QWidget()
    entry_layout = QVBoxLayout(entry_page)
    entry_layout.setContentsMargins(0, 8, 0, 0)
    entry_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
    entry_layout.addWidget(screen.entries_stack)
    screen.history_tabs.addTab(entry_page, "Earnings")

    screen.sessions_table = QTableWidget(0, 8)
    screen.sessions_table.setObjectName("earningsSessionsTable")
    screen.sessions_table.setHorizontalHeaderLabels(
        ["Started", "Mode", "Status", "Target", "Worked", "Products", "Earned", "€/hour"]
    )
    screen.sessions_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    screen.sessions_table.setSelectionBehavior(
        QAbstractItemView.SelectionBehavior.SelectRows
    )
    screen.sessions_table.setSelectionMode(
        QAbstractItemView.SelectionMode.SingleSelection
    )
    screen.sessions_table.setAlternatingRowColors(True)
    screen.sessions_table.setShowGrid(False)
    screen.sessions_table.setWordWrap(False)
    screen.sessions_table.verticalHeader().setVisible(False)
    screen.sessions_table.verticalHeader().setDefaultSectionSize(36)
    screen.sessions_table.horizontalHeader().setMinimumHeight(42)
    screen.sessions_table.horizontalHeader().setHighlightSections(False)
    screen.sessions_table.setHorizontalScrollMode(
        QAbstractItemView.ScrollMode.ScrollPerPixel
    )
    screen.sessions_table.setVerticalScrollMode(
        QAbstractItemView.ScrollMode.ScrollPerPixel
    )
    screen.sessions_table.setSortingEnabled(True)
    sessions_header = screen.sessions_table.horizontalHeader()
    sessions_header.setDefaultAlignment(
        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
    )
    sessions_header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
    for column in range(1, 8):
        sessions_header.setSectionResizeMode(
            column, QHeaderView.ResizeMode.ResizeToContents
        )

    screen.sessions_empty_state = QWidget()
    screen.sessions_empty_state.setObjectName("earningsEmptyState")
    sessions_empty_layout = QVBoxLayout(screen.sessions_empty_state)
    sessions_empty_layout.setContentsMargins(16, 18, 16, 18)
    sessions_empty_layout.setSpacing(5)
    sessions_empty_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
    screen.sessions_empty_title = StrongBodyLabel("No work sessions yet")
    screen.sessions_empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
    screen.sessions_empty_body = CaptionLabel(
        "Start the timer to track your effective hourly rate."
    )
    screen.sessions_empty_body.setAlignment(Qt.AlignmentFlag.AlignCenter)
    screen.sessions_empty_add = PrimaryPushButton("Open timer")
    screen.sessions_empty_add.setObjectName("earningsPrimaryAction")
    screen.sessions_empty_add.setFixedSize(140, 34)
    screen.sessions_empty_add.clicked.connect(screen._go_to_logging)
    sessions_empty_layout.addWidget(screen.sessions_empty_title)
    sessions_empty_layout.addWidget(screen.sessions_empty_body)
    sessions_empty_layout.addWidget(
        screen.sessions_empty_add, 0, Qt.AlignmentFlag.AlignCenter
    )

    screen.sessions_stack = QStackedWidget()
    screen.sessions_stack.addWidget(screen.sessions_table)
    screen.sessions_stack.addWidget(screen.sessions_empty_state)
    sessions_page = QWidget()
    sessions_layout = QVBoxLayout(sessions_page)
    sessions_layout.setContentsMargins(0, 8, 0, 0)
    sessions_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
    sessions_layout.addWidget(screen.sessions_stack)
    screen.history_tabs.addTab(sessions_page, "Work sessions")
    screen.history_tabs.setMinimumHeight(420)
    screen.history_tabs.setSizePolicy(
        QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
    )
    layout.addWidget(screen.history_tabs, 1)
    return card
