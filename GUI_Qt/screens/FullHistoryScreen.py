"""
Full History Screen - Comprehensive detailed view
Searchable, sortable records with upload-result export
"""

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QTableWidget, QTableWidgetItem,
    QHeaderView, QFileDialog, QAbstractItemView
)
from PySide6.QtCore import Qt, QUrl, Signal, QEvent, QObject
from PySide6.QtGui import QColor, QCursor, QDesktopServices
from qfluentwidgets import (
    LineEdit, ComboBox, PushButton, TransparentToolButton, FluentIcon,
    BodyLabel, TitleLabel, CardWidget, InfoBar, InfoBarPosition,
    isDarkTheme, qconfig, ScrollArea
)
from datetime import datetime, timedelta
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from Managers.HistoryRepository import HistoryRepository
from Utilities.UploadResultsReport import add_upload_results, history_upload_row
from GUI_Qt.earnings.widgets import MetricCard
from GUI_Qt.widgets.ResponsiveWidget import ResponsiveWidget
from GUI_Qt.widgets import enable_table_copy
from GUI_Qt.widgets.EmptyStateWidget import TableEmptyStack, bind_debounced_search
from GUI_Qt.widgets.workspace import WorkspaceColumns, bind_text, card as workspace_card, heading
from GUI_Qt.styles.theme_config import (
    COLORS, FONTS, RADII, SPACING, SIZES, rgba_from_hex,
    get_status_text_color, get_subtle_border, get_surface_color, get_text_color,
)
from GUI_Qt.styles.theme_config import COMPONENT_COLORS, PADDINGS, get_selection_bg
from GUI_Qt.styles.screen_theme import (
    apply_screen_theme,
    enforce_transparent_labels,
    PAGE_MARGINS,
    PAGE_SPACING,
    CARD_MARGINS,
    CARD_SPACING,
    get_responsive_margins,
    get_responsive_spacing,
)


class _ScrollBarStyleFilter(QObject):
    def __init__(self, qss: str, parent: QObject | None = None):
        super().__init__(parent)
        self._qss = qss
        self._applying = False

    def eventFilter(self, watched, event):  # noqa: N802 (Qt naming)
        try:
            if self._applying:
                return super().eventFilter(watched, event)

            # Avoid StyleChange: calling setStyleSheet() emits StyleChange again and
            # can recurse/crash when the widget is being polished.
            if event.type() in (
                QEvent.Type.Polish,
                QEvent.Type.PaletteChange,
                QEvent.Type.Show,
            ):
                current = watched.styleSheet() or ""
                if current != self._qss:
                    self._applying = True
                    try:
                        watched.setStyleSheet(self._qss)
                    finally:
                        self._applying = False
        except Exception:
            pass
        return super().eventFilter(watched, event)


class FullHistoryScreen(ResponsiveWidget):
    """Comprehensive full history view with search, sort, and advanced filtering"""

    def __init__(self, main_window, parent=None):
        super().__init__(parent)
        self.main = main_window
        self.repo = HistoryRepository(main_window.db) if getattr(main_window, "db", None) is not None else None
        self._FILTER_ALL = "__all__"
        self.all_history = []
        self.filtered_history = []
        self._summary_stats = None
        self._sort_column = 0  # processed_at column (descending by default)
        self._sort_order = Qt.SortOrder.DescendingOrder

        self._init_ui()
        self.refresh_history()
        self.update_translations()

        # Connect to theme change
        qconfig.themeChangedFinished.connect(self._on_theme_changed)

    def _init_ui(self):
        """Initialize comprehensive history UI"""
        # Root layout (for ScrollArea container)
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(0, 0, 0, 0)

        # Create ScrollArea
        self.scroll = ScrollArea(self)
        self.scroll.setWidgetResizable(True)
        root_layout.addWidget(self.scroll)

        # Content widget (inside ScrollArea)
        self.content_widget = QWidget()
        self.scroll.setWidget(self.content_widget)

        # Main layout (on content widget)
        layout = QVBoxLayout(self.content_widget)
        layout.setContentsMargins(*PAGE_MARGINS)
        layout.setSpacing(PAGE_SPACING)

        # === HEADER ===
        header_layout = QHBoxLayout()

        self.title_label = TitleLabel("")
        self.title_label.setStyleSheet(f"color: {get_text_color(isDarkTheme())}; font-weight: 600;")

        header_layout.addWidget(self.title_label)
        header_layout.addStretch()

        layout.addLayout(header_layout)

        # === KPI METRICS ===
        metrics = QGridLayout()
        metrics.setSpacing(16)
        self._upload_metrics = [MetricCard("") for _ in range(4)]
        for index, widget in enumerate(self._upload_metrics):
            metrics.addWidget(widget, 0, index)
            metrics.setColumnStretch(index, 1)
        layout.addLayout(metrics)

        # === SEARCH & FILTERS CARD ===
        self.filter_card = CardWidget()
        self.filter_card.setBorderRadius(RADII['md'])
        filter_layout = QVBoxLayout(self.filter_card)
        filter_layout.setContentsMargins(*CARD_MARGINS)
        filter_layout.setSpacing(CARD_SPACING)

        self.search_label = BodyLabel("")
        self.search_label.setProperty("tone", "secondary")

        self.search_input = LineEdit()
        bind_debounced_search(
            self.search_input,
            self._apply_filters,
            delay_ms=200,
            enable_clear_button=True,
        )

        # Brand filter
        self.brand_label = BodyLabel("")
        self.brand_label.setProperty("tone", "secondary")
        self.brand_filter = ComboBox()
        self.brand_filter.setMinimumWidth(0)
        self.brand_filter.currentTextChanged.connect(self._apply_filters)

        # Status filter
        self.status_label = BodyLabel("")
        self.status_label.setProperty("tone", "secondary")
        self.status_filter = ComboBox()
        self.status_filter.setMinimumWidth(0)
        self.status_filter.currentTextChanged.connect(self._apply_filters)

        # Type filter
        self.type_label = BodyLabel("")
        self.type_label.setProperty("tone", "secondary")
        self.type_filter = ComboBox()
        self.type_filter.setMinimumWidth(0)
        self.type_filter.currentTextChanged.connect(self._apply_filters)

        # Date range filter
        self.date_label = BodyLabel("")
        self.date_label.setProperty("tone", "secondary")
        self.date_filter = ComboBox()
        self.date_filter.setMinimumWidth(0)
        self.date_filter.currentTextChanged.connect(self._apply_filters)

        fields = QGridLayout()
        fields.setHorizontalSpacing(16)
        fields.setVerticalSpacing(8)
        fields.addWidget(self.search_label, 0, 0)
        fields.addWidget(self.search_input, 1, 0, 1, 4)
        for column, (label, control) in enumerate((
            (self.brand_label, self.brand_filter),
            (self.status_label, self.status_filter),
            (self.type_label, self.type_filter),
            (self.date_label, self.date_filter),
        )):
            fields.addWidget(label, 2, column)
            fields.addWidget(control, 3, column)
            fields.setColumnStretch(column, 1)
        filter_layout.addLayout(fields)

        # Results count & action buttons
        self.results_label = BodyLabel("")
        self.results_label.setStyleSheet(f"color: {get_text_color(isDarkTheme(), 'tertiary')}; font-size: {FONTS['size_caption']};")

        self.refresh_btn = TransparentToolButton(FluentIcon.SYNC, self)
        self.refresh_btn.clicked.connect(self.refresh_history)

        self.clear_filters_btn = PushButton("")
        self.clear_filters_btn.setIcon(FluentIcon.CANCEL.icon())
        self.clear_filters_btn.clicked.connect(self._clear_filters)

        self.export_btn = PushButton("")
        self.export_btn.setIcon(FluentIcon.DOCUMENT.icon())
        self.export_btn.clicked.connect(self._export_to_excel)

        actions_row = QHBoxLayout()
        actions_row.setSpacing(SPACING['md'])
        actions_row.addWidget(self.results_label)
        actions_row.addStretch()
        actions_row.addWidget(self.refresh_btn)
        actions_row.addWidget(self.clear_filters_btn)
        actions_row.addWidget(self.export_btn)
        filter_layout.addLayout(actions_row)

        layout.addWidget(self.filter_card)

        # === WORKSPACE (TABLE + DETAILS) ===
        self._workspace = WorkspaceColumns()
        layout.addWidget(self._workspace, 1)

        table_card, table_box = workspace_card()
        self.table = QTableWidget()
        self.table.setColumnCount(5)
        self.table.setHorizontalHeaderLabels([
            "Processed At", "Brand", "Product Code", "Status", "Duration"
        ])

        # Table appearance
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setSortingEnabled(True)
        self.table.setMinimumHeight(400)
        enable_table_copy(self.table)
        # Smooth scrolling (avoid snapping to grid/rows)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        try:
            self.table.verticalScrollBar().setSingleStep(12)
            self.table.horizontalScrollBar().setSingleStep(12)
        except Exception:
            pass
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(False)
        header.setMinimumSectionSize(60)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)

        self._apply_column_sizing()

        # Connect interactions
        self.table.cellDoubleClicked.connect(self._on_cell_double_clicked)
        self.table.itemSelectionChanged.connect(self._update_upload_details)

        self._table_stack = TableEmptyStack(
            self.table,
            "No upload history yet",
            "Completed uploads and batch runs will appear here.",
            icon=FluentIcon.HISTORY,
            parent=table_card,
        )
        table_box.addWidget(self._table_stack)
        self._workspace.main_layout.addWidget(table_card)

        details, detail_box = workspace_card()
        detail_box.addWidget(heading(self.main, "layout.selected_upload"))
        self._upload_details = BodyLabel()
        self._upload_details.setWordWrap(True)
        self._open_upload = bind_text(PushButton(), self.main, "layout.open_pimbo")
        self._open_upload.setEnabled(False)
        self._open_upload.clicked.connect(self._open_selected_record)
        detail_box.addWidget(self._upload_details)
        detail_box.addWidget(self._open_upload)
        self._workspace.side_layout.addWidget(details)
        self._workspace.side_layout.addStretch()

        # Apply theme-aware styling
        self._apply_table_theme()
        self._apply_theme()
        apply_screen_theme(
            self,
            "FullHistoryScreen",
            scroll=self.scroll,
            content=self.content_widget
        )

        # Populate filters and initial empty selection details
        self._populate_filters()
        self._update_upload_details()

    def on_activated(self):
        """Refresh history when navigating to this screen."""
        self.refresh_history()

    def showEvent(self, event):  # noqa: N802 (Qt naming)
        # Re-apply after Qt/QFluent polishes widgets (can reset scrollbars)
        try:
            self._apply_table_theme()
            self._apply_column_sizing()
        except Exception:
            pass
        super().showEvent(event)

    def _apply_column_sizing(self) -> None:
        """Size visible columns cleanly without horizontal scrolling."""
        try:
            header = self.table.horizontalHeader()
            header.setStretchLastSection(False)
            header.setMinimumSectionSize(60)
            for col in (0, 1, 3, 4):
                header.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
            header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
            self.table.setColumnWidth(0, 155)  # Processed At
            self.table.setColumnWidth(1, 115)  # Brand
            self.table.setColumnWidth(3, 140)  # Status
            self.table.setColumnWidth(4, 85)   # Duration
        except Exception:
            return

    def _apply_table_theme(self):
        """Apply theme-aware styling to table"""
        is_dark = isDarkTheme()

        table_colors = COMPONENT_COLORS['table']
        # Standard: base row + alternate row tint
        bg = table_colors['row_bg_dark'] if is_dark else table_colors['row_bg_light']
        alt_bg = table_colors['row_alt_bg_dark'] if is_dark else table_colors['row_alt_bg_light']
        border = table_colors['border_dark'] if is_dark else table_colors['border_light']
        text = COLORS['text_primary_dark'] if is_dark else COLORS['text_primary_light']

        header_bg = table_colors['header_bg_dark' if is_dark else 'header_bg_light']
        header_text = table_colors['header_text_dark' if is_dark else 'header_text_light']

        selection_bg = get_selection_bg(is_dark)

        scrollbar_handle = rgba_from_hex(COLORS['lavender_grey'], 0.35) if is_dark else rgba_from_hex(COLORS['space_indigo'], 0.22)
        scrollbar_handle_hover = rgba_from_hex(COLORS['lavender_grey'], 0.55) if is_dark else rgba_from_hex(COLORS['space_indigo'], 0.32)

        self.table.setStyleSheet(f"""
            QTableWidget {{
                background-color: {bg};
                alternate-background-color: {alt_bg};
                gridline-color: {border};
                border: 1px solid {border};
                border-radius: {RADII['md']}px;
                color: {text};
                font-size: {FONTS['size_body']};
                selection-background-color: {selection_bg};
            }}
            QTableWidget::viewport {{
                background-color: {bg};
                border-bottom-left-radius: {RADII['md']}px;
                border-bottom-right-radius: {RADII['md']}px;
            }}
            QAbstractScrollArea::corner {{
                background: transparent;
            }}
            QTableWidget::item {{
                padding: {PADDINGS['table_cell']};
                border: none;
            }}
            QTableWidget::item:selected {{
                background-color: {selection_bg};
                color: {text};
            }}
            QHeaderView::section {{
                background-color: {header_bg};
                color: {header_text};
                padding: {PADDINGS['table_header']};
                border: none;
                border-right: 1px solid {border};
                border-bottom: 1px solid {border};
                font-weight: 600;
                font-size: {FONTS['size_body_sm']};
            }}
            QHeaderView::section:first {{
                border-top-left-radius: {RADII['md']}px;
            }}
            QHeaderView::section:last {{
                border-top-right-radius: {RADII['md']}px;
            }}
            QHeaderView {{
                background: transparent;
                border: none;
            }}

            /* Rounded scrollbars (scoped to this table) */
            QTableWidget QScrollBar:vertical {{
                background: transparent;
                width: {SIZES['scrollbar_thickness']}px;
                margin: 0px;
            }}
            QTableWidget QScrollBar::handle:vertical {{
                background: {scrollbar_handle};
                border: none;
                border-radius: {RADII['md']}px;
                min-height: {SIZES['scrollbar_handle_min']}px;
                margin: 2px;
            }}
            QTableWidget QScrollBar::handle:vertical:hover {{
                background: {scrollbar_handle_hover};
            }}
            QTableWidget QScrollBar::add-line:vertical, QTableWidget QScrollBar::sub-line:vertical {{
                height: 0px;
            }}
            QTableWidget QScrollBar::add-page:vertical, QTableWidget QScrollBar::sub-page:vertical {{
                background: none;
            }}

            QTableWidget QScrollBar:horizontal {{
                background: transparent;
                height: {SIZES['scrollbar_thickness']}px;
                margin: 0px;
            }}
            QTableWidget QScrollBar::handle:horizontal {{
                background: {scrollbar_handle};
                border: none;
                border-radius: {RADII['md']}px;
                min-width: {SIZES['scrollbar_handle_min']}px;
                margin: 2px;
            }}
            QTableWidget QScrollBar::handle:horizontal:hover {{
                background: {scrollbar_handle_hover};
            }}
            QTableWidget QScrollBar::add-line:horizontal, QTableWidget QScrollBar::sub-line:horizontal {{
                width: 0px;
            }}
            QTableWidget QScrollBar::add-page:horizontal, QTableWidget QScrollBar::sub-page:horizontal {{
                background: none;
            }}
        """)

        # Apply directly to the scrollbar widgets as well (more reliable on Windows styles)
        sb_qss = f"""
            QScrollBar:vertical {{
                background: transparent;
                width: {SIZES['scrollbar_thickness']}px;
                margin: 0px;
            }}
            QScrollBar::handle:vertical {{
                background: {scrollbar_handle};
                background-color: {scrollbar_handle};
                border: none;
                border-radius: {RADII['md']}px;
                min-height: {SIZES['scrollbar_handle_min']}px;
                margin: 2px;
            }}
            QScrollBar::handle:vertical:hover {{
                background: {scrollbar_handle_hover};
                background-color: {scrollbar_handle_hover};
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                height: 0px;
            }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
                background: none;
            }}

            QScrollBar:horizontal {{
                background: transparent;
                height: {SIZES['scrollbar_thickness']}px;
                margin: 0px;
            }}
            QScrollBar::handle:horizontal {{
                background: {scrollbar_handle};
                background-color: {scrollbar_handle};
                border: none;
                border-radius: {RADII['md']}px;
                min-width: {SIZES['scrollbar_handle_min']}px;
                margin: 2px;
            }}
            QScrollBar::handle:horizontal:hover {{
                background: {scrollbar_handle_hover};
                background-color: {scrollbar_handle_hover};
            }}
            QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
                width: 0px;
            }}
            QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
                background: none;
            }}
        """
        try:
            self.table.verticalScrollBar().setStyleSheet(sb_qss)
            self.table.horizontalScrollBar().setStyleSheet(sb_qss)

            flt = getattr(self, "_ub_table_scrollbar_filter", None)
            if flt is None:
                flt = _ScrollBarStyleFilter(sb_qss, self)
                setattr(self, "_ub_table_scrollbar_filter", flt)
            try:
                self.table.verticalScrollBar().installEventFilter(flt)
                self.table.horizontalScrollBar().installEventFilter(flt)
            except Exception:
                pass
        except Exception:
            pass

    def _record_type(self, batch_id: str | None) -> str:
        """Return a stable type key based on batch_id prefix."""
        if not batch_id:
            return "regular"
        s = str(batch_id)
        if s.startswith("batchdesc_"):
            return "batch_desc"
        if s.startswith("batchtitle_"):
            return "batch_titles"
        if s.startswith("batch_"):
            return "batch_upload"
        return "batch"

    def _record_type_label(self, batch_id: str | None) -> str:
        t = self._record_type(batch_id)
        if t == "regular":
            return "Regular Upload"
        if t == "batch_upload":
            return "Batch Upload"
        if t == "batch_desc":
            return "Batch Descriptions"
        if t == "batch_titles":
            return "Batch Titles"
        return "Batch"

    def _apply_theme(self):
        apply_screen_theme(self, "FullHistoryScreen", transparent_labels=True)
        enforce_transparent_labels(self)

        # Consistent card surface styling
        is_dark = isDarkTheme()
        card_bg = get_surface_color(is_dark, 'surface')
        card_border = get_subtle_border(is_dark)
        try:
            if getattr(self, 'filter_card', None) is not None:
                self.filter_card.setStyleSheet(f"""
                    background-color: {card_bg};
                    border: 1px solid {card_border};
                    border-radius: {RADII['md']}px;
                """)
            metric_style = (
                f"#earningsMetric {{ background: {get_surface_color(is_dark, 'surface')}; "
                f"border: 1px solid {get_subtle_border(is_dark)}; border-radius: 8px; }}"
            )
            for widget in getattr(self, "_upload_metrics", ()):
                widget.setStyleSheet(metric_style)
        except Exception:
            pass

    def _populate_filters(self):
        """Populate filter dropdowns while preserving current selections."""
        tr = self.main.i18n.tr
        combos = (self.brand_filter, self.status_filter, self.type_filter, self.date_filter)
        selected = [combo.currentData() for combo in combos]
        for combo in combos:
            combo.blockSignals(True)

        # Brand filter
        self.brand_filter.clear()
        self.brand_filter.addItem(tr("history.filter.all_brands"), userData=self._FILTER_ALL)
        for brand in ["KROSS", "Orbea", "Pinarello", "Basso", "Factor", "TREK", "Rondo", "Octane", "Rascal", "Lee Cougan"]:
            self.brand_filter.addItem(brand, userData=brand)

        # Status filter
        self.status_filter.clear()
        self.status_filter.addItem(tr("history.filter.all_statuses"), userData=self._FILTER_ALL)
        self.status_filter.addItem(tr("history.filter.status.success"), userData="success")
        self.status_filter.addItem(tr("history.filter.status.saved_manually"), userData="saved_manually")
        self.status_filter.addItem(tr("history.filter.status.ready_for_review"), userData="ready_for_review")
        self.status_filter.addItem(tr("history.filter.status.blocked_non_draft"), userData="blocked_non_draft")
        self.status_filter.addItem(tr("history.filter.status.discarded"), userData="discarded")
        self.status_filter.addItem(tr("history.filter.status.failed"), userData="failed")

        # Type filter
        self.type_filter.clear()
        self.type_filter.addItem(tr("history.filter.all_types"), userData=self._FILTER_ALL)
        self.type_filter.addItem(tr("history.filter.type.regular"), userData="regular")
        self.type_filter.addItem(tr("history.filter.type.batch_upload"), userData="batch_upload")
        self.type_filter.addItem(tr("history.filter.type.batch_desc"), userData="batch_desc")
        self.type_filter.addItem(tr("history.filter.type.batch_titles"), userData="batch_titles")

        # Date filter
        self.date_filter.clear()
        self.date_filter.addItem(tr("history.filter.all_time"), userData=self._FILTER_ALL)
        self.date_filter.addItem(tr("history.filter.today"), userData="today")
        self.date_filter.addItem(tr("history.filter.last_7"), userData="last_7")
        self.date_filter.addItem(tr("history.filter.last_30"), userData="last_30")
        self.date_filter.addItem(tr("history.filter.last_90"), userData="last_90")

        for combo, prev in zip(combos, selected):
            if prev is not None:
                idx = combo.findData(prev)
                if idx >= 0:
                    combo.setCurrentIndex(idx)
            combo.blockSignals(False)

    def _selected_record(self):
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 2) or self.table.item(row, 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _update_upload_details(self):
        record = self._selected_record()
        url = str(record.get("url_or_code") or "") if record else ""
        self._open_upload.setEnabled(bool(record and url.startswith(("http://", "https://"))))
        if not record:
            self._upload_details.setText(self.main.i18n.tr("layout.select_upload"))
            return
        parts = [f"{record.get('brand') or ''} · {record.get('product_code') or ''}"]
        tr = self.main.i18n.tr
        detail_fields = (
            (tr("history.detail.status"), "status"),
            (tr("history.detail.failed_stage"), "failed_stage"),
            (tr("history.detail.error"), "error_message"),
            (tr("history.detail.images"), "images_uploaded"),
            (tr("history.detail.features"), "features_uploaded"),
            (tr("history.detail.url"), "url_or_code"),
        )
        for label, field in detail_fields:
            value = record.get(field)
            if value not in (None, ""):
                parts.append(f"{label}: {value}")
        self._upload_details.setText("\n\n".join(parts))

    def _open_selected_record(self):
        record = self._selected_record()
        url = str(record.get("url_or_code") or "") if record else ""
        if record and url.startswith(("http://", "https://")):
            QDesktopServices.openUrl(QUrl(url))

    def _refresh_upload_metrics(self):
        if self._summary_stats is not None:
            count = self._summary_stats["total"]
            success = self._summary_stats["success_count"]
            today = self._summary_stats["today_count"]
            avg_duration = self._summary_stats["avg_duration_seconds"]
        else:
            rows = self.all_history
            count = len(rows)
            success = sum(r["status"] in ("success", "saved_manually") for r in rows)
            today_prefix = datetime.now().strftime("%Y-%m-%d")
            today = sum(str(r["processed_at"] or "").startswith(today_prefix) for r in rows)
            durations = [float(r["duration_seconds"]) for r in rows if r["duration_seconds"] is not None]
            avg_duration = (sum(durations) / len(durations)) if durations else None

        values = (
            str(count),
            f"{success / count * 100:.0f}%" if count else "—",
            str(today),
            f"{avg_duration:.1f}s" if avg_duration is not None else "—",
        )
        for widget, key, value in zip(
            self._upload_metrics,
            ("layout.upload.total", "layout.upload.success_rate", "layout.upload.today", "layout.upload.duration"),
            values,
        ):
            widget.title.setText(self.main.i18n.tr(key))
            widget.value.setText(value)

    def refresh_history(self):
        """Load recent history and summary stats via HistoryRepository."""
        if self.repo is not None:
            self.all_history = self.repo.list_history(limit=500)
            self._summary_stats = self.repo.summary_stats()
        else:
            self.all_history = []
            self._summary_stats = None
        self._refresh_upload_metrics()
        self._apply_filters()

    def _apply_filters(self):
        """Apply all filters and search via HistoryRepository."""
        brand = self.brand_filter.currentData()
        status = self.status_filter.currentData()
        record_type = self.type_filter.currentData()
        date_range = self.date_filter.currentData()
        search_text = self.search_input.text().strip()

        brand_arg = brand if (brand and brand != self._FILTER_ALL) else None
        status_arg = status if (status and status != self._FILTER_ALL) else None
        type_arg = record_type if (record_type and record_type != self._FILTER_ALL) else None
        date_arg = date_range if (date_range and date_range != self._FILTER_ALL) else None

        if self.repo is not None:
            self.filtered_history = self.repo.list_history(
                limit=500,
                brand=brand_arg,
                status=status_arg,
                record_type=type_arg,
                date_range=date_arg,
                search=search_text or None,
            )
        else:
            filtered = list(self.all_history)
            if brand_arg:
                filtered = [r for r in filtered if str(r.get('brand') or '').upper() == brand_arg.upper()]
            if status_arg:
                filtered = [r for r in filtered if r.get('status') == status_arg]
            if type_arg:
                filtered = [r for r in filtered if self._record_type(r.get('batch_id')) == type_arg]
            if date_arg:
                now = datetime.now()
                if date_arg == "today":
                    threshold = now.strftime('%Y-%m-%d')
                    filtered = [r for r in filtered if r.get('processed_at') and str(r['processed_at']).startswith(threshold)]
                elif date_arg.startswith("last_"):
                    days = int(date_arg.split("_")[1])
                    threshold = (now - timedelta(days=days)).strftime('%Y-%m-%d')
                    filtered = [r for r in filtered if r.get('processed_at') and str(r['processed_at']) >= threshold]
            if search_text:
                q = search_text.lower()
                filtered = [
                    r for r in filtered
                    if (
                        q in str(r.get('brand') or '').lower()
                        or q in str(r.get('product_code') or '').lower()
                        or q in str(r.get('error_message') or '').lower()
                    )
                ]
            self.filtered_history = filtered

        self._populate_table()

    def _has_active_filters(self) -> bool:
        """Return True if any search query or dropdown filter is active."""
        return bool(
            self.search_input.text().strip()
            or self.brand_filter.currentData() not in (None, self._FILTER_ALL)
            or self.status_filter.currentData() not in (None, self._FILTER_ALL)
            or self.type_filter.currentData() not in (None, self._FILTER_ALL)
            or self.date_filter.currentData() not in (None, self._FILTER_ALL)
        )

    def _on_search_changed(self, text):
        """Handle search text change"""
        self._apply_filters()

    def _populate_table(self):
        """Populate table with filtered results"""
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(self.filtered_history))

        status_labels = {
            'success': "✓ Success",
            'saved_manually': "✓ Saved manually",
            'ready_for_review': "◷ Ready for review",
            'blocked_non_draft': "— Blocked non-Draft",
            'discarded': "— Discarded",
            'failed': "✗ Failed",
        }
        is_dark = isDarkTheme()

        for row_idx, record in enumerate(self.filtered_history):
            record_dict = dict(record)

            # Column 0: Processed At
            processed_at = record_dict.get('processed_at') or ''
            try:
                dt = datetime.fromisoformat(str(processed_at).replace('Z', '').replace('T', ' '))
                formatted = dt.strftime('%Y-%m-%d %H:%M')
            except (ValueError, TypeError, AttributeError):
                formatted = str(processed_at)
            time_item = QTableWidgetItem(formatted)
            time_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            time_item.setData(Qt.ItemDataRole.UserRole, record_dict)
            self.table.setItem(row_idx, 0, time_item)

            # Column 1: Brand
            brand_item = QTableWidgetItem(str(record_dict.get('brand') or ''))
            self.table.setItem(row_idx, 1, brand_item)

            # Column 2: Product Code
            code_item = QTableWidgetItem(str(record_dict.get('product_code') or ''))
            code_item.setData(Qt.ItemDataRole.UserRole, record_dict)
            self.table.setItem(row_idx, 2, code_item)

            # Column 3: Status
            status = record_dict.get('status')
            status_item = QTableWidgetItem(status_labels.get(status, str(status or '')))
            status_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if status in ('success', 'saved_manually'):
                status_item.setForeground(QColor(get_status_text_color('success', is_dark)))
            elif status == 'ready_for_review':
                status_item.setForeground(QColor(get_status_text_color('warning', is_dark)))
            elif status in ('blocked_non_draft', 'discarded'):
                status_item.setForeground(QColor(get_text_color(is_dark, 'tertiary')))
            else:
                status_item.setForeground(QColor(get_status_text_color('error', is_dark)))
            self.table.setItem(row_idx, 3, status_item)

            # Column 4: Duration
            duration = record_dict.get('duration_seconds')
            duration_item = QTableWidgetItem(f"{duration:.1f}s" if duration else "N/A")
            duration_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(row_idx, 4, duration_item)

        self.table.setSortingEnabled(True)
        self._update_upload_details()

        # Keep column widths consistent after reload
        self._apply_column_sizing()

        # Update results count and empty state
        total = self._summary_stats["total"] if self._summary_stats is not None else len(self.all_history)
        showing = len(self.filtered_history)
        if showing == 0:
            if total > 0 or self._has_active_filters():
                self._table_stack.set_empty(
                    True,
                    title="No matching records",
                    description="Try adjusting your search query or clearing active filters.",
                    action_text="Clear filters",
                    on_action=self._clear_filters,
                )
            else:
                self._table_stack.set_empty(
                    True,
                    title="No upload history yet",
                    description="Completed uploads and batch runs will appear here.",
                    action_text="",
                )
        else:
            self._table_stack.set_empty(False)
        self.results_label.setText(f"Showing {showing:,} of {total:,} records")

    def _on_cell_double_clicked(self, row, col):
        """Handle cell double-click - open record URL when available."""
        item = self.table.item(row, 2) or self.table.item(row, 0)
        record = item.data(Qt.ItemDataRole.UserRole) if item else None
        url = str(record.get("url_or_code") or "") if record else ""
        if url.startswith(("http://", "https://")):
            QDesktopServices.openUrl(QUrl(url))

    def _clear_filters(self):
        """Reset all filters"""
        timer = getattr(self.search_input, "_debounce_timer", None)
        if timer is not None:
            timer.stop()
        controls = (self.brand_filter, self.status_filter, self.type_filter, self.date_filter, self.search_input)
        for control in controls:
            control.blockSignals(True)
        self.brand_filter.setCurrentIndex(0)
        self.status_filter.setCurrentIndex(0)
        self.type_filter.setCurrentIndex(0)
        self.date_filter.setCurrentIndex(0)
        self.search_input.clear()
        for control in controls:
            control.blockSignals(False)
        self._apply_filters()

    def _export_to_excel(self):
        """Export filtered results to Excel"""
        if not self.filtered_history:
            InfoBar.warning(
                title="No Data",
                content="No records to export with current filters.",
                parent=self,
                position=InfoBarPosition.TOP
            )
            return

        try:
            # Get save path
            file_path, _ = QFileDialog.getSaveFileName(
                self,
                "Export History to Excel",
                f"history_export_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx",
                "Excel Files (*.xlsx)"
            )

            if not file_path:
                return

            # Create workbook
            wb = Workbook()
            ws = wb.active
            ws.title = "Upload History"

            # Headers
            headers = [
                "Type", "Brand", "Product Code", "Status", "Duration (s)",
                "Features", "Images", "Error Message", "Failed Stage",
                "URL/Code", "Processed At"
            ]
            ws.append(headers)

            # Style headers
            header_fill = PatternFill(start_color="2B2D42", end_color="2B2D42", fill_type="solid")
            header_font = Font(bold=True, color="8D99AE")
            for cell in ws[1]:
                cell.fill = header_fill
                cell.font = header_font
                cell.alignment = Alignment(horizontal="center", vertical="center")

            # Data rows
            for record in self.filtered_history:
                ws.append([
                    self._record_type_label(record['batch_id']),
                    record['brand'],
                    record['product_code'],
                    record['status'],
                    record['duration_seconds'],
                    record['features_uploaded'] or 0,
                    record['images_uploaded'] or 0,
                    record['error_message'] or '',
                    record['failed_stage'] or '',
                    record['url_or_code'] or '',
                    record['processed_at']
                ])

                # Color-code status
                status_cell = ws.cell(ws.max_row, 4)
                if record['status'] in ('success', 'saved_manually'):
                    status_cell.font = Font(color="10B981", bold=True)
                elif record['status'] == 'ready_for_review':
                    status_cell.font = Font(color="F59E0B", bold=True)
                elif record['status'] in ('blocked_non_draft', 'discarded'):
                    status_cell.font = Font(color="8D99AE", bold=True)
                else:
                    status_cell.font = Font(color="C81D25", bold=True)

            # Auto-adjust columns
            for column in ws.columns:
                max_length = 0
                column_letter = column[0].column_letter
                for cell in column:
                    try:
                        cell_value = str(cell.value) if cell.value is not None else ""
                        if len(cell_value) > max_length:
                            max_length = len(cell_value)
                    except (AttributeError, TypeError):
                        pass
                ws.column_dimensions[column_letter].width = min(max_length + 2, 60)

            add_upload_results(wb, [history_upload_row(record) for record in self.filtered_history],
                               context={"Source": "Filtered upload history"})
            wb.save(file_path)

            InfoBar.success(
                title="Export Successful",
                content=f"Exported {len(self.filtered_history)} records to {file_path}",
                parent=self,
                position=InfoBarPosition.TOP
            )

        except Exception as e:
            InfoBar.error(
                title="Export Failed",
                content=str(e),
                parent=self,
                position=InfoBarPosition.TOP
            )


    def _on_theme_changed(self):
        """Handle theme change"""
        self._apply_theme()
        self._apply_table_theme()

    def retranslate_ui(self):
        self.update_translations()

    def update_translations(self):
        if hasattr(self, "_refresh_upload_metrics"):
            self._refresh_upload_metrics()
            self._update_upload_details()
        """Update UI text for current language"""
        tr = self.main.i18n.tr

        # Header
        self.title_label.setText(tr("history.full.title", default="Full Upload History"))

        # Search and filters
        self.search_label.setText(tr("history.full.search", default="Search:"))
        self.search_input.setPlaceholderText(tr("history.full.search.placeholder", default="Search by brand, product code, or error..."))

        self.brand_label.setText(tr("history.full.brand", default="Brand:"))
        self.status_label.setText(tr("history.full.status", default="Status:"))
        self.type_label.setText(tr("history.full.type", default="Type:"))
        self.date_label.setText(tr("history.full.period", default="Period:"))

        # Buttons
        self.refresh_btn.setToolTip(tr("history.full.refresh", default="Refresh history"))
        self.export_btn.setText(tr("history.full.export", default="Export to Excel"))
        self.clear_filters_btn.setText(tr("history.full.clear", default="Clear Filters"))

        # Table headers
        self.table.setHorizontalHeaderLabels([
            tr("history.col.processed_at"),
            tr("history.col.brand"),
            tr("history.col.product_code"),
            tr("history.col.status"),
            tr("history.col.duration"),
        ])

        # Re-populate filters with translated text
        self._populate_filters()

        # Update results label
        total = self._summary_stats["total"] if self._summary_stats is not None else len(self.all_history)
        showing = len(self.filtered_history)
        self.results_label.setText(tr("history.full.results", default=f"Showing {showing:,} of {total:,} records").format(showing=showing, total=total))

    def _on_breakpoint_changed(self, breakpoint: str):
        """Respond to breakpoint changes - adjust margins and spacing."""
        margins = get_responsive_margins(breakpoint)
        spacing = get_responsive_spacing(breakpoint)
        if hasattr(self, 'content_widget') and self.content_widget.layout():
            self.content_widget.layout().setContentsMargins(*margins)
            self.content_widget.layout().setSpacing(spacing)
