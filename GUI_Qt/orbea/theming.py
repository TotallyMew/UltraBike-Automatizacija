"""Theme styling helpers for OrbeaScreen."""

from __future__ import annotations

from qfluentwidgets import isDarkTheme

from GUI_Qt.styles.screen_theme import apply_screen_theme, enforce_transparent_labels
from GUI_Qt.styles.theme_config import (
    COLORS,
    COMPONENT_COLORS,
    FONTS,
    PADDINGS,
    RADII,
    get_accent_colors,
    get_section_tab_style,
    get_selection_bg,
    get_subtle_border,
    get_subtle_item_hover_bg,
    get_text_color,
    rgba_from_hex,
)


def apply_orbea_theme(screen) -> None:
    """Apply full screen theme, subtitle, table, button, and filter styling."""
    apply_screen_theme(
        screen, "OrbeaScreen", scroll=screen._scroll, content=screen._container
    )
    screen._subtitle.setStyleSheet(
        f"color: {get_text_color(isDarkTheme(), 'secondary')}; "
        "background: transparent; border: none;"
    )
    update_orbea_table_theme(screen)
    enforce_transparent_labels(screen)


def update_orbea_table_theme(screen) -> None:
    """Update styles for tabs, action buttons, preview/upload tables, and filter pills."""
    dark = isDarkTheme()
    table = COMPONENT_COLORS["table"]
    bg = table["row_bg_dark"] if dark else table["row_bg_light"]
    alt = table["row_alt_bg_dark"] if dark else table["row_alt_bg_light"]
    border = table["border_dark"] if dark else table["border_light"]
    text = COLORS["text_primary_dark"] if dark else COLORS["text_primary_light"]
    muted = COLORS["text_secondary_dark"] if dark else COLORS["text_secondary_light"]
    header_bg = table["header_bg_dark" if dark else "header_bg_light"]
    header_text = table["header_text_dark" if dark else "header_text_light"]
    accent_colors = get_accent_colors(dark)
    accent = accent_colors["base"]
    accent_text = accent_colors["text"]
    accent_hover = accent_colors["hover"]
    accent_pressed = accent_colors["pressed"]
    accent_soft = rgba_from_hex(accent, 0.16 if dark else 0.07)
    hover = get_subtle_item_hover_bg(dark)
    disabled_bg = COLORS["disabled_surface_dark"] if dark else COLORS["disabled_surface_light"]
    danger = COLORS["error_text_dark"] if dark else COLORS["error_text_light"]

    screen._section_tabs.setStyleSheet(get_section_tab_style(dark))
    primary_style = f"""
        PrimaryPushButton {{
            background-color: {accent};
            border: 1px solid {accent};
            color: {accent_text};
            font-weight: 600;
            border-radius: {RADII['md']}px;
            padding: 8px 14px;
            min-height: 20px;
        }}
        PrimaryPushButton[hasIcon=true] {{ padding-left: 36px; }}
        PrimaryPushButton:hover {{
            background-color: {accent_hover};
            border-color: {accent_hover};
        }}
        PrimaryPushButton:pressed {{
            background-color: {accent_pressed};
            border-color: {accent_pressed};
        }}
        PrimaryPushButton:disabled {{
            background-color: {disabled_bg};
            border-color: {border};
            color: {muted};
        }}
    """
    for button in (
        screen._start_btn,
        screen._description_start_btn,
        screen._photo_start_btn,
        screen._table_image_start_btn,
    ):
        button.setStyleSheet(primary_style)
    screen._progress_stop_btn.setStyleSheet(f"""
        PushButton {{
            background: transparent;
            border: 1px solid {rgba_from_hex(danger, 0.65)};
            color: {danger};
            border-radius: {RADII['sm']}px;
        }}
        PushButton:hover {{ background: {rgba_from_hex(danger, 0.10)}; }}
    """)
    screen._table.setStyleSheet(f"""
        QTableWidget {{ background: {bg}; alternate-background-color: {alt}; color: {text}; border: 1px solid {border}; border-radius: {RADII['md']}px; gridline-color: transparent; }}
        QTableWidget::viewport {{ background: {bg}; border-radius: {RADII['md']}px; }}
        QTableWidget::item {{ padding: {PADDINGS['table_cell']}; border: none; border-bottom: 1px solid {border}; }}
        QTableWidget::item:hover {{ background: {hover}; }}
        QTableWidget::item:selected {{ background: {get_selection_bg(dark)}; color: {text}; }}
        QHeaderView::section {{ background: {header_bg}; color: {header_text}; padding: {PADDINGS['table_header']}; border: none; font-weight: 600; font-size: {FONTS['size_body_sm']}; }}
    """)
    if hasattr(screen, "_upload_panel"):
        screen._upload_panel.table.setStyleSheet(screen._table.styleSheet() + """
            QTableWidget { font-size: 14px; }
            QTableWidget::item { padding: 10px 12px; }
            QHeaderView::section { font-size: 14px; }
        """)
        screen._upload_panel.start.setStyleSheet(primary_style)
    if hasattr(screen, "_model_copy_panel"):
        screen._model_copy_panel.apply_theme(
            primary_style=primary_style, table_style=screen._table.styleSheet()
        )
    screen._log.apply_theme()
    style_orbea_filter_buttons(screen)


def style_orbea_filter_buttons(screen) -> None:
    """Apply theme stylesheet to Pimbo filter pill buttons."""
    if not hasattr(screen, "_status_buttons"):
        return
    dark = isDarkTheme()
    accent = COLORS["lavender_grey"] if dark else COLORS["space_indigo"]
    accent_text = COLORS["space_indigo"] if dark else COLORS["text_white"]
    text = COLORS["text_primary_dark"] if dark else COLORS["text_primary_light"]
    outline = get_subtle_border(dark)
    hover = get_subtle_item_hover_bg(dark)
    style = f"""
        PillPushButton {{
            background: transparent;
            border: 1px solid {outline};
            color: {text};
            border-radius: 14px;
            padding: 6px 12px;
            min-height: 16px;
        }}
        PillPushButton:hover {{ background: {hover}; }}
        PillPushButton:checked {{
            background: {accent};
            border-color: {accent};
            color: {accent_text};
            font-weight: 600;
        }}
    """
    for collection in (
        screen._status_buttons,
        screen._stock_buttons,
        screen._bucket_buttons,
    ):
        for button in collection.values():
            button.setStyleSheet(style)
