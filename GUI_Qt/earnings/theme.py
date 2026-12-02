"""Theme styling helpers for EarningsScreen."""

from __future__ import annotations

from PySide6.QtWidgets import QWidget
from qfluentwidgets import isDarkTheme

from GUI_Qt.earnings.widgets import apply_earnings_datetime_theme
from GUI_Qt.styles.screen_theme import apply_screen_theme, enforce_transparent_labels
from GUI_Qt.styles.theme_config import (
    COLORS,
    COMPONENT_COLORS,
    RADII,
    get_accent_colors,
    get_activity_heatmap_colors,
    get_danger_tint,
    get_quest_palette,
    get_section_tab_style,
    get_selection_bg,
    get_status_text_color,
    get_subtle_border,
    get_subtle_item_hover_bg,
    get_surface_color,
    get_text_color,
    rgba_from_hex,
)


def apply_earnings_goal_theme(screen) -> None:
    """Apply theme colors to the goal quest card and analytics goal forecast card."""
    dark = isDarkTheme()
    complete = bool(getattr(screen, "_goal_is_complete", False))
    accent = COLORS["lavender_grey" if dark else "space_indigo"]
    track = (
        rgba_from_hex(COLORS["lavender_grey"], 0.18)
        if dark
        else COLORS["platinum"]
    )
    fill = COLORS["success"] if complete else COLORS["lavender_grey"]
    quest_fill = COLORS["success"] if complete else accent
    quest_background = get_quest_palette(dark)["card_bg"]
    quest_track = rgba_from_hex(accent, 0.18 if dark else 0.12)
    quest_border = rgba_from_hex(accent, 0.52 if dark else 0.32)
    primary = get_text_color(dark, "primary")
    secondary = get_text_color(dark, "secondary")
    tertiary = get_text_color(dark, "tertiary")
    status = get_status_text_color("success", dark) if complete else secondary
    image_surface = get_surface_color(dark, "alternate")
    image_border = get_subtle_border(dark)

    screen.goal_quest_panel.setStyleSheet(f"""
        QWidget#earningsGoalQuest {{
            background-color: {quest_background};
            border: 1px solid {quest_border};
            border-radius: 12px;
        }}
    """)
    screen.goal_quest_details.setStyleSheet(
        "QWidget#earningsGoalQuestDetails, QWidget#earningsGoalQuestMetrics { "
        "background: transparent; border: none; }"
    )
    image_style = (
        f"QLabel#earningsGoalImage {{ background-color: {image_surface}; "
        f"border: 1px solid {image_border}; border-radius: {RADII['md']}px; }}"
    )
    screen.goal_quest_image.setStyleSheet(image_style)
    screen.goal_image.setStyleSheet(image_style)
    screen.goal_quest_progress.setStyleSheet(f"""
        QProgressBar {{
            background-color: {quest_track};
            border: none;
            border-radius: {RADII['sm']}px;
            padding: 0;
        }}
        QProgressBar::chunk {{
            background-color: {quest_fill};
            border: none;
            border-radius: {RADII['sm']}px;
            margin: 0;
        }}
    """)
    screen.goal_quest_title.setStyleSheet(
        f"color: {primary}; font-size: 16px; font-weight: 650; "
        "background: transparent; border: none;"
    )
    screen.goal_quest_level.setStyleSheet(
        f"color: {quest_fill}; background-color: {quest_track}; "
        "border: none; border-radius: 8px; padding: 4px 9px; font-weight: 600;"
    )
    screen.goal_quest_value.setStyleSheet(
        f"color: {primary}; font-size: 15px; font-weight: 600; "
        "background: transparent; border: none;"
    )
    screen.goal_quest_percentage.setStyleSheet(
        f"color: {quest_fill}; font-size: 15px; font-weight: 700; "
        "background: transparent; border: none;"
    )
    screen.goal_quest_next.setStyleSheet(
        f"color: {quest_fill}; font-weight: 600; background: transparent; border: none;"
    )
    screen.goal_quest_remaining.setStyleSheet(
        f"color: {secondary}; background: transparent; border: none;"
    )
    screen.goal_quest_empty.setStyleSheet(
        f"color: {secondary}; background: transparent; border: none;"
    )

    screen.goal_details.setStyleSheet(
        "QWidget#earningsGoalDetails, QWidget#earningsGoalPrimary { "
        "background: transparent; border: none; }"
    )
    screen.goal_forecast_block.setStyleSheet(
        "QWidget#earningsGoalForecast { background: transparent; border: none; }"
    )
    screen.goal_adjustment_block.setStyleSheet(
        "QWidget#earningsGoalAdjustment { background: transparent; border: none; }"
    )
    screen.goal_progress.setStyleSheet(f"""
        QProgressBar {{
            background-color: {track};
            border: none;
            border-radius: {RADII['sm']}px;
            padding: 0;
        }}
        QProgressBar::chunk {{
            background-color: {fill};
            border: none;
            border-radius: {RADII['sm']}px;
            margin: 0;
        }}
    """)
    screen.goal_title.setStyleSheet(
        f"color: {primary}; font-weight: 600; background: transparent; border: none;"
    )
    screen.goal_custom_title.setStyleSheet(
        f"color: {primary}; font-size: 17px; font-weight: 700; "
        "background: transparent; border: none;"
    )
    screen.goal_percentage.setStyleSheet(
        f"color: {primary}; font-weight: 600; background: transparent; border: none;"
    )
    screen.goal_remaining.setStyleSheet(
        f"color: {status}; background: transparent; border: none;"
    )
    screen.goal_adjustment_summary.setStyleSheet(
        f"color: {tertiary}; background: transparent; border: none;"
    )
    screen.goal_adjustment_note.setStyleSheet(
        f"color: {secondary}; background: transparent; border: none;"
    )
    screen.goal_forecast.setStyleSheet(
        f"color: {primary}; font-weight: 500; background: transparent; border: none;"
    )
    screen.goal_forecast_detail.setStyleSheet(
        f"color: {tertiary}; background: transparent; border: none;"
    )
    screen.goal_deadline.setStyleSheet(
        f"color: {secondary}; background: transparent; border: none;"
    )


def apply_earnings_theme(screen) -> None:
    """Apply complete light/dark theme styling to an EarningsScreen instance."""
    apply_screen_theme(screen, "EarningsScreen", scroll=screen.scroll, content=screen.content)
    dark = isDarkTheme()
    canvas = get_surface_color(dark, "canvas")
    surface = get_surface_color(dark)
    metric_surface = get_surface_color(dark, "alternate") if dark else surface
    empty_surface = get_surface_color(dark, "alternate")
    text = COLORS["text_primary_dark" if dark else "text_primary_light"]
    muted = COLORS["text_secondary_dark" if dark else "text_secondary_light"]
    disabled_text = COLORS["text_disabled_dark" if dark else "text_disabled_light"]
    outline = get_subtle_border(dark)
    card_border = COMPONENT_COLORS["card"]["border_dark" if dark else "border_light"]
    secondary_hover = get_subtle_item_hover_bg(dark)
    danger = COLORS["error_text_dark" if dark else "error_text_light"]
    accent_colors = get_accent_colors(dark)
    accent = accent_colors["base"]
    accent_text = accent_colors["text"]
    accent_hover = accent_colors["hover"]
    accent_pressed = accent_colors["pressed"]
    accent_soft = rgba_from_hex(
        COLORS["lavender_grey" if dark else "space_indigo"],
        0.16 if dark else 0.07,
    )
    heatmap_levels = get_activity_heatmap_colors(dark)
    activity_bg = canvas if dark else accent_soft
    activity_metric_bg = get_surface_color(dark, "alternate") if dark else surface
    activity_outline = heatmap_levels[1] if dark else outline
    for metric in screen.activity_summary_cards:
        metric.set_theme_colors(activity_metric_bg, activity_outline)
    disabled_bg = COLORS["disabled_surface_dark" if dark else "disabled_surface_light"]
    table_colors = COMPONENT_COLORS["table"]
    table_bg = table_colors["row_bg_dark" if dark else "row_bg_light"]
    table_alt = table_colors["row_alt_bg_dark" if dark else "row_alt_bg_light"]
    table_border = table_colors["border_dark" if dark else "border_light"]
    table_header = table_colors["header_bg_dark" if dark else "header_bg_light"]
    table_header_text = table_colors["header_text_dark" if dark else "header_text_light"]
    screen.setStyleSheet(
        screen.styleSheet()
        + f"""
        EarningsScreen QWidget#earningsSurface,
        EarningsScreen QWidget#earningsMetric {{
            background-color: {surface};
            border: 1px solid {card_border};
            border-radius: 12px;
        }}
        EarningsScreen QWidget#earningsMetric {{
            background-color: {metric_surface};
        }}
        EarningsScreen QWidget#earningsTargetMetric {{
            background-color: {empty_surface};
            border: 1px solid {outline};
            border-radius: 10px;
        }}
        EarningsScreen QWidget#earningsTargetMetric QLabel {{
            background: transparent;
            border: none;
        }}
        EarningsScreen QLabel#earningsTargetTitle {{
            color: {muted};
            font-weight: 600;
        }}
        EarningsScreen QLabel#earningsTargetCurrent {{
            color: {text};
            font-size: 19px;
            font-weight: 700;
        }}
        EarningsScreen QLabel#earningsTargetTotal {{
            color: {muted};
        }}
        EarningsScreen QLabel#earningsTargetPercentage {{
            color: {accent};
            background-color: {accent_soft};
            border: 1px solid {accent};
            border-radius: 8px;
            padding: 2px 7px;
            font-weight: 700;
        }}
        EarningsScreen QProgressBar#earningsTargetProgress {{
            background-color: {disabled_bg};
            border: none;
            border-radius: 4px;
        }}
        EarningsScreen QProgressBar#earningsTargetProgress::chunk {{
            background-color: {accent};
            border: none;
            border-radius: 4px;
        }}
        EarningsScreen QLabel#earningsStreakBadge {{
            color: {accent};
            background-color: {accent_soft};
            border: 1px solid {accent};
            border-radius: 9px;
            padding: 3px 10px;
            font-weight: 600;
        }}
        EarningsScreen QWidget#earningsActivityBlock {{
            background-color: {activity_bg};
            border: 1px solid {activity_outline};
            border-radius: 10px;
        }}
        EarningsScreen QWidget#earningsActivityBlock QLabel {{
            background: transparent;
            border: none;
        }}
        EarningsScreen QLabel#activityHeatmapHeading {{
            color: {text};
            font-weight: 650;
        }}
        EarningsScreen QLabel#earningsActivityValue {{
            color: {text};
            font-size: 20px;
            font-weight: 700;
        }}
        EarningsScreen QLabel#earningsActivityCaption {{
            color: {muted};
        }}
        EarningsScreen PrimaryPushButton#earningsPrimaryAction,
        EarningsScreen PrimaryPushButton#timerStart {{
            background-color: {accent};
            border: 1px solid {accent};
            color: {accent_text};
            font-weight: 600;
            border-radius: 8px;
        }}
        EarningsScreen PrimaryPushButton#earningsPrimaryAction:hover,
        EarningsScreen PrimaryPushButton#timerStart:hover {{
            background-color: {accent_hover};
            border-color: {accent_hover};
        }}
        EarningsScreen PrimaryPushButton#earningsPrimaryAction:pressed,
        EarningsScreen PrimaryPushButton#timerStart:pressed {{
            background-color: {accent_pressed};
            border-color: {accent_pressed};
        }}
        EarningsScreen PrimaryPushButton#earningsPrimaryAction:disabled,
        EarningsScreen PrimaryPushButton#timerStart:disabled {{
            background-color: {disabled_bg};
            border-color: {table_border};
            color: {muted};
        }}
        EarningsScreen PushButton#earningsSecondaryAction {{
            background: transparent;
            border: 1px solid {outline};
            color: {text};
            border-radius: 7px;
        }}
        EarningsScreen PushButton#earningsSecondaryAction:hover {{
            background-color: {secondary_hover};
            border-color: {accent};
        }}
        EarningsScreen PushButton#earningsHeaderAction {{
            background-color: {accent_soft};
            border: 1px solid {accent};
            color: {accent};
            border-radius: 7px;
        }}
        EarningsScreen PushButton#earningsHeaderAction:hover {{
            background-color: {accent};
            border-color: {accent};
            color: {accent_text};
        }}
        EarningsScreen PushButton#earningsDangerAction {{
            background: transparent;
            border: 1px solid {outline};
            color: {danger};
        }}
        EarningsScreen PushButton#earningsDangerAction:hover {{
            background-color: {get_danger_tint(dark)};
            border-color: {danger};
        }}
        EarningsScreen PushButton#timerSecondary {{
            background: transparent;
            border: 1px solid {outline};
            border-radius: 7px;
        }}
        EarningsScreen PushButton#timerSecondary:hover {{
            background-color: {secondary_hover};
            border-color: {accent};
        }}
        EarningsScreen QWidget#earningsEmptyState {{
            background-color: {empty_surface};
            border: 1px solid {card_border};
            border-radius: 10px;
        }}
        EarningsScreen QTabWidget#earningsHistoryTabs::pane {{
            border: 1px solid {table_border};
            border-radius: 8px;
            background-color: {table_bg};
            top: -1px;
        }}
        EarningsScreen QTabWidget#earningsHistoryTabs QTabBar::tab {{
            background-color: transparent;
            color: {muted};
            border: none;
            border-bottom: 2px solid transparent;
            padding: 8px 14px;
            margin-right: 2px;
        }}
        EarningsScreen QTabWidget#earningsHistoryTabs QTabBar::tab:hover {{
            background-color: {accent_soft};
            color: {text};
        }}
        EarningsScreen QTabWidget#earningsHistoryTabs QTabBar::tab:selected {{
            background-color: {table_bg};
            color: {accent};
            border-bottom: 2px solid {accent};
            font-weight: 600;
        }}
        EarningsScreen QTableWidget {{
            background-color: {table_bg};
            alternate-background-color: {table_alt};
            color: {text};
            border: none;
            border-radius: 8px;
            gridline-color: transparent;
            selection-background-color: {get_selection_bg(dark)};
            selection-color: {text};
        }}
        EarningsScreen QTableWidget::viewport {{
            background-color: {table_bg};
            border-radius: 8px;
        }}
        EarningsScreen QTableWidget::item {{
            border: none;
            border-bottom: 1px solid {table_border};
            padding: 7px 10px;
        }}
        EarningsScreen QTableWidget::item:hover {{
            background-color: {secondary_hover};
        }}
        EarningsScreen QTableWidget::item:selected {{
            background-color: {get_selection_bg(dark)};
            color: {text};
        }}
        EarningsScreen QHeaderView::section {{
            background-color: {table_header};
            color: {table_header_text};
            border: none;
            border-right: 1px solid {outline};
            padding: 10px 12px;
            font-weight: 600;
        }}
        EarningsScreen QTableCornerButton::section {{
            background-color: {table_header};
            border: none;
        }}
        """
    )
    screen.content.setStyleSheet(f"background-color: {canvas};")
    screen.scroll.setStyleSheet(
        f"QScrollArea {{ border: none; background-color: {canvas}; }} "
        f"QScrollArea QWidget#qt_scrollarea_viewport {{ background-color: {canvas}; }}"
    )
    screen.section_tabs.setStyleSheet(get_section_tab_style(dark))
    surface_style = f"""
        QWidget#earningsSurface {{
            background-color: {surface};
            border: 1px solid {card_border};
            border-radius: 12px;
        }}
    """
    metric_style = f"""
        QWidget#earningsMetric {{
            background-color: {metric_surface};
            border: 1px solid {card_border};
            border-radius: 12px;
        }}
    """
    for widget in screen.findChildren(QWidget, "earningsSurface"):
        widget.setStyleSheet(surface_style)
    for widget in screen.findChildren(QWidget, "earningsMetric"):
        widget.setStyleSheet(metric_style)
    for widget in screen.findChildren(QWidget, "earningsField"):
        widget.setStyleSheet(
            "QWidget#earningsField { background: transparent; border: none; }"
        )
    for widget in screen.findChildren(QWidget, "earningsEmptyState"):
        widget.setStyleSheet(
            f"QWidget#earningsEmptyState {{ background-color: {empty_surface}; border: 1px solid {card_border}; border-radius: 10px; }}"
        )
    screen.session_earnings.setStyleSheet(
        f"color: {COLORS['success_text_dark' if dark else 'success_text_light']}; "
        "font-size: 15px; font-weight: 700; background: transparent; border: none;"
    )

    primary_push_style = f"""
        PrimaryPushButton {{
            background-color: {accent};
            border: 1px solid {accent};
            border-radius: 8px;
            color: {accent_text};
            font-weight: 600;
            padding-left: 16px;
            padding-right: 16px;
        }}
        PrimaryPushButton:hover {{ background-color: {accent_hover}; border-color: {accent_hover}; }}
        PrimaryPushButton:pressed {{ background-color: {accent_pressed}; border-color: {accent_pressed}; }}
        PrimaryPushButton:disabled {{ background-color: {disabled_bg}; border-color: {table_border}; color: {disabled_text}; }}
    """
    for button in (
        screen.add_button,
        screen.goal_create,
        screen.goal_quest_create,
        screen.analytics_empty_add,
        screen.entries_empty_add,
        screen.sessions_empty_add,
        screen.timer_start,
        screen.timer_pause,
    ):
        button.setStyleSheet(primary_push_style)
    secondary_style = f"""
        PushButton {{ background: transparent; border: 1px solid {outline}; border-radius: 7px; color: {text}; padding-left: 12px; padding-right: 12px; }}
        PushButton:hover {{ background-color: {secondary_hover}; border-color: {accent}; }}
    """
    for button in (
        screen.goal_edit,
        screen.goal_adjust,
        screen.goal_archive,
        screen.goal_quest_adjust,
        screen.goal_quest_view,
        screen.clear_filters_button,
        screen.edit_entry_button,
        screen.bulk_edit_button,
        screen.bulk_add_button,
        screen.timer_finish,
    ):
        button.setStyleSheet(secondary_style)
    danger_style = f"""
        PushButton {{ background: transparent; border: 1px solid {outline}; border-radius: 7px; color: {danger}; padding-left: 12px; padding-right: 12px; }}
        PushButton:hover {{ background-color: {get_danger_tint(dark)}; border-color: {danger}; }}
    """
    screen.delete_entry_button.setStyleSheet(danger_style)
    screen.timer_reset.setStyleSheet(danger_style)
    header_style = f"""
        PushButton {{ background-color: {accent_soft}; border: 1px solid {accent}; border-radius: 7px; color: {accent}; padding-left: 12px; padding-right: 12px; }}
        PushButton:hover {{ background-color: {accent}; border-color: {accent}; color: {accent_text}; }}
    """
    for button in (screen.brands_button, screen.settings_button, screen.export_button):
        button.setStyleSheet(header_style)
    apply_earnings_datetime_theme(screen.date_input)
    qpal = get_quest_palette(dark)
    quest_surface = qpal["surface"]
    quest_border = qpal["border"]
    quest_track = qpal["track"]
    quest_fill = COLORS["success"]
    screen.quest_progress.setStyleSheet(
        f"""
        QWidget#earningsQuestProgress {{
            background-color: {quest_surface};
            border: 1px solid {quest_border};
            border-radius: 9px;
        }}
        QWidget#earningsQuestProgress QLabel {{
            background: transparent;
            border: none;
        }}
        QWidget#earningsQuestProgress QProgressBar {{
            background-color: {quest_track};
            border: none;
            border-radius: 6px;
        }}
        QWidget#earningsQuestProgress QProgressBar::chunk {{
            background-color: {quest_fill};
            border: none;
            border-radius: 6px;
        }}
        """
    )
    screen.history_panel.setStyleSheet(
        f"#earningsFlatSection {{ background: {get_surface_color(dark, 'surface')}; "
        f"border: 1px solid {get_subtle_border(dark)}; border-radius: 8px; }}"
    )
    apply_earnings_goal_theme(screen)
    screen.chart.update()
    enforce_transparent_labels(screen)
