"""Two-phase filtered PIMBO → KROSS collection and local upload screen."""

from __future__ import annotations

import json
import re
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QFileDialog, QGridLayout, QHBoxLayout,
    QHeaderView, QSizePolicy, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)
from qfluentwidgets import (
    BodyLabel, CaptionLabel, CardWidget, CheckBox, ComboBox, FlowLayout,
    FluentIcon, InfoBar, InfoBarPosition, LineEdit, PillPushButton, PlainTextEdit,
    PrimaryPushButton, ProgressBar, PushButton, ScrollArea, TitleLabel,
    isDarkTheme, qconfig,
)

from Managers.PimboProductEditor import PimPreparationStatus
from Utilities.UploadResultsReport import result_record, upload_result_row, write_upload_results, read_supplier_result
from GUI_Qt.kross.workers import (
    KrossCollectionWorker, KrossFilterWorker, KrossSkuCollectionWorker,
    KrossUploadWorker,
)
from GUI_Qt.kross.panels import KrossLogPanel, KrossProductToolbar
from GUI_Qt.kross.run_report import KrossReportController
from tools.kross_automation.run_report import KrossRunReport
from tools.pimbo_automation.checkpoint import summarize_error
from GUI_Qt.components.dialogs import DestructiveActionDialog
from GUI_Qt.styles.screen_theme import (
    CARD_MARGINS, CARD_SPACING, CONTENT_SPACING, PAGE_MARGINS, PAGE_SPACING,
    ROW_SPACING, apply_screen_theme, enforce_transparent_labels,
)
from GUI_Qt.styles.theme_config import RADII, get_text_color
from GUI_Qt.widgets import enable_table_copy
from GUI_Qt.widgets.EmptyStateWidget import TableEmptyStack
from GUI_Qt.widgets.ResponsiveWidget import ResponsiveWidget
from GUI_Qt.widgets.workspace import (
    Disclosure, WorkspaceColumns, WorkspaceTabBar, bind_text, card as workspace_card,
    connect_signal, grouped_stages, heading,
)
from tools.kross_automation import (
    KrossAutomationService, KrossCollectionOptions, KrossDiscoveryResult,
    KrossMatch, KrossUploadResult, KrossWorkflowOptions, parse_collection_targets,
)
from tools.pimbo_automation.pimbo_client import PimboFilterSpec


OUTPUT_SETTING = "kross_automation_output_root"
FILTER_SETTING = "kross_filter_preset"
STAGE_FIELDS = KrossWorkflowOptions.STAGES
COLLECTION_FIELDS = KrossCollectionOptions.STAGES


def _plain(value: Any) -> Any:
    return value.value if hasattr(value, "value") else value


def _read(value: Any, *names: str, default: Any = None) -> Any:
    for name in names:
        if isinstance(value, Mapping) and name in value:
            return value[name]
        if hasattr(value, name):
            return getattr(value, name)
    return default


class KrossScreen(ResponsiveWidget):
    """Collect KROSS data first, then upload any selected stages from disk."""

    def __init__(
        self,
        main_window,
        *,
        settings_manager=None,
        service_factory: Callable[[Any], KrossAutomationService] | None = None,
    ) -> None:
        super().__init__(main_window)
        self.main = main_window
        self.settings = settings_manager or getattr(main_window, "settings", None)
        self._tr = main_window.i18n.tr
        self.service_factory = service_factory
        self._filter_worker: KrossFilterWorker | None = None
        self._collection_worker: KrossCollectionWorker | KrossSkuCollectionWorker | None = None
        self._upload_worker: KrossUploadWorker | None = None
        self._discovery_worker = None  # Compatibility alias for the former flow.
        self._owns_browser_lease = False
        self._matches: dict[str, KrossMatch] = {}
        self._upload_results = {}
        self._upload_batch_error = ""
        self._run_report = None
        self._report_controller = KrossReportController(self)
        self._row_records = {}
        self._activity_kind = 'idle'
        self._run_started = None
        self._collection_counts = (0, 0)
        self._collection_failed = False
        self._collection_sku = ''
        self._stop_pending = False
        self._row_by_sku: dict[str, int] = {}
        self._sku_by_row: dict[int, str] = {}
        self._closing = False
        self._upload_finished_count = 0
        self._upload_failed_count = 0
        self._upload_warning_count = 0
        self._active_upload_total = 0
        self._restoring_filters = False
        self._saved_filter_state = self._load_filter_state()
        self._status_buttons: dict[str, PillPushButton] = {}
        self._stock_buttons: dict[str, PillPushButton] = {}
        self._bucket_buttons: dict[str, PillPushButton] = {}
        self._stock_group: QButtonGroup | None = None
        self._filter_widgets: list[QWidget] = []
        self._auto_refreshed_driver_id: int | None = None

        self.setObjectName("KrossScreen")
        self._build_ui()
        self._install_default_filters()
        self._load_settings()
        self.retranslate_ui()
        qconfig.themeChangedFinished.connect(self._on_theme_changed)
        QTimer.singleShot(0, self._auto_refresh_filters)

    # ------------------------------------------------------------------ UI

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(*PAGE_MARGINS)
        root.setSpacing(PAGE_SPACING)
        self._scroll = ScrollArea()
        self._scroll.setWidgetResizable(True)
        root.addWidget(self._scroll)
        self._container = QWidget()
        self._layout = QVBoxLayout(self._container)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(CONTENT_SPACING)
        self._scroll.setWidget(self._container)
        apply_screen_theme(self, "KrossScreen", scroll=self._scroll, content=self._container)

        header = QVBoxLayout()
        header.setSpacing(2)
        self._title = TitleLabel("")
        self._subtitle = CaptionLabel("")
        self._subtitle.setWordWrap(True)
        header.addWidget(self._title)
        header.addWidget(self._subtitle)
        self._layout.addLayout(header)

        self._build_run_status()
        self._layout.addWidget(self._run_status_card)

        self._workspace = WorkspaceColumns(sidebar_width=360)
        self._layout.addWidget(self._workspace)

        self._workspace.main_layout.addWidget(self._build_input_card())
        self._workspace.main_layout.addWidget(self._build_results_card())
        self._workspace.main_layout.addWidget(self._build_log_card())
        self._workspace.main_layout.addStretch()

        self._workspace.side_layout.addWidget(self._build_upload_card())
        self._workspace.side_layout.addStretch()

        self._layout.addStretch(1)
        enforce_transparent_labels(self)

    def _t(self, key, fallback, **kwargs):
        value = self._tr('kross.' + key, **kwargs)
        return fallback.format(**kwargs) if value == 'kross.' + key else value

    def _build_run_status(self):
        self._run_status_card, box = self._card()
        self._run_status = BodyLabel('')
        self._run_status.setWordWrap(True)
        self._run_summary = CaptionLabel('')
        self._run_summary.setWordWrap(True)
        self._run_timing = CaptionLabel('')
        box.addWidget(self._run_status)
        box.addWidget(self._run_summary)
        tools = FlowLayout()
        self._open_report_button = PushButton(FluentIcon.DOCUMENT, '')
        self._open_report_button.clicked.connect(self._report_controller.show)
        self._open_output_button = PushButton(FluentIcon.FOLDER, '')
        self._open_output_button.clicked.connect(self._open_selected_folder)
        tools.addWidget(self._run_timing)
        tools.addWidget(self._open_report_button)
        tools.addWidget(self._open_output_button)
        box.addLayout(tools)
        self._progress = ProgressBar()
        self._progress.setRange(0, 100)
        self._progress.setValue(0)
        self._progress.setVisible(False)
        self._progress_label = CaptionLabel("")
        box.addWidget(self._progress)
        box.addWidget(self._progress_label)
        self._run_timer = QTimer(self)
        self._run_timer.setInterval(1000)
        self._run_timer.timeout.connect(self._update_run_status)

    @staticmethod
    def _card() -> tuple[CardWidget, QVBoxLayout]:
        card = CardWidget()
        card.setBorderRadius(RADII["md"])
        layout = QVBoxLayout(card)
        layout.setContentsMargins(*CARD_MARGINS)
        layout.setSpacing(CARD_SPACING)
        return card, layout

    def _build_input_card(self) -> CardWidget:
        input_card, input_box = workspace_card()
        input_box.addWidget(heading(self.main, "layout.input"))

        modes = WorkspaceTabBar()
        modes.setExpanding(False)
        modes.addTab(self.main.i18n.tr("layout.scan_mode"))
        modes.addTab(self.main.i18n.tr("layout.paste_mode"))
        input_box.addWidget(modes)
        self._source_modes = modes

        filter_details = Disclosure(self.main, "layout.filters")
        filters_card = self._build_filters_card()
        filter_details.body_layout.addWidget(filters_card)
        summary = CaptionLabel()
        summary.setWordWrap(True)
        filter_details.layout().insertWidget(0, summary)
        summary_combos = (
            self._family_combo, self._category_combo, self._source_combo,
            self._locale_combo, self._sort_combo,
        )

        def _update_filter_summary(*_args) -> None:
            summary.setText(" · ".join(combo.currentText() for combo in summary_combos if combo.currentText()))

        for combo in summary_combos:
            combo.currentIndexChanged.connect(_update_filter_summary)
        _update_filter_summary()
        self._filter_summary_label = summary
        input_box.addWidget(filter_details)

        self._build_storage_section(input_box)
        self._build_collection_section(input_box)

        run_box = QVBoxLayout()
        for widget in (
            self._collect_button,
            self._collect_skus_button,
            self._load_pasted_local_button,
            self._stop_button,
        ):
            run_box.addWidget(widget)
        input_box.addLayout(run_box)

        # The existing manual and filtered collectors remain separate execution paths.
        def _change_mode(index: int) -> None:
            manual = index == 1
            filter_details.setVisible(not manual)
            self._manual_skus_label.setVisible(manual)
            self._manual_skus_input.setVisible(manual)
            self._collect_button.setVisible(not manual)
            self._collect_skus_button.setVisible(manual)
            self._load_pasted_local_button.setVisible(manual)

        def _translate_modes(*_args) -> None:
            for index, key in enumerate(("layout.scan_mode", "layout.paste_mode")):
                modes.setTabText(index, self.main.i18n.tr(key))

        modes.currentChanged.connect(_change_mode)
        if hasattr(self.main.i18n, "languageChanged"):
            connect_signal(self.main.i18n.languageChanged, modes, _translate_modes)
        _change_mode(0)
        return input_card

    def _build_storage_section(self, layout: QVBoxLayout) -> None:
        self._storage_title = BodyLabel("")
        self._storage_title.setStyleSheet("font-size: 15px; font-weight: 600;")
        self._storage_hint = CaptionLabel("")
        self._storage_hint.setWordWrap(True)
        layout.addWidget(self._storage_title)
        layout.addWidget(self._storage_hint)
        row = QGridLayout()
        row.setColumnStretch(1, 1)
        row.setHorizontalSpacing(CARD_SPACING)
        self._output_label = BodyLabel("")
        self._output_input = LineEdit()
        self._output_input.textChanged.connect(self._update_action_state)
        self._output_input.editingFinished.connect(self._save_settings)
        self._browse_output_button = PushButton(FluentIcon.FOLDER, "")
        self._browse_output_button.clicked.connect(self._browse_output)
        self._load_local_button = PushButton(FluentIcon.FOLDER, "")
        self._load_local_button.clicked.connect(self._load_local_packages)
        row.addWidget(self._output_label, 0, 0)
        row.addWidget(self._output_input, 0, 1)
        row.addWidget(self._browse_output_button, 0, 2)
        row.addWidget(self._load_local_button, 0, 3)
        layout.addLayout(row)
        browsers = QHBoxLayout()
        self._browser_count_label = BodyLabel('')
        self._browser_count = ComboBox()
        for count in range(1, 5):
            self._browser_count.addItem(str(count), userData=count)
        self._browser_count.setFixedWidth(80)
        self._browser_count.currentIndexChanged.connect(self._save_settings)
        browsers.addWidget(self._browser_count_label)
        browsers.addWidget(self._browser_count)
        browsers.addStretch()
        layout.addLayout(browsers)
        self._browser_hint = CaptionLabel('')
        self._browser_hint.setWordWrap(True)
        layout.addWidget(self._browser_hint)

    def _build_filters_card(self) -> CardWidget:
        card, layout = self._card()
        top = QHBoxLayout()
        self._filters_title = BodyLabel("")
        self._filters_title.setStyleSheet("font-size: 15px; font-weight: 600;")
        self._filter_state_label = CaptionLabel("")
        self._refresh_filters_button = PushButton(FluentIcon.SYNC, "")
        self._refresh_filters_button.clicked.connect(self.refresh_filter_options)
        top.addWidget(self._filters_title)
        top.addWidget(self._filter_state_label, 1)
        top.addWidget(self._refresh_filters_button)
        layout.addLayout(top)

        self._status_label = BodyLabel("")
        self._status_layout = FlowLayout()
        self._status_layout.setHorizontalSpacing(ROW_SPACING)
        self._status_layout.setVerticalSpacing(ROW_SPACING)
        layout.addWidget(self._status_label)
        layout.addLayout(self._status_layout)

        grid = QGridLayout()
        grid.setHorizontalSpacing(CARD_SPACING)
        grid.setVerticalSpacing(ROW_SPACING)
        self._family_combo = ComboBox()
        self._category_combo = ComboBox()
        self._source_combo = ComboBox()
        self._locale_combo = ComboBox()
        self._sort_combo = ComboBox()
        self._family_field, self._family_label = self._combo_field(self._family_combo)
        self._category_field, self._category_label = self._combo_field(self._category_combo)
        self._source_field, self._source_label = self._combo_field(self._source_combo)
        self._locale_field, self._locale_label = self._combo_field(self._locale_combo)
        self._sort_field, self._sort_label = self._combo_field(self._sort_combo)
        grid.addWidget(self._family_field, 0, 0)
        grid.addWidget(self._category_field, 0, 1)
        grid.addWidget(self._source_field, 0, 2)
        grid.addWidget(self._locale_field, 1, 0)
        grid.addWidget(self._sort_field, 1, 1)
        for column in range(3):
            grid.setColumnStretch(column, 1)
        layout.addLayout(grid)

        self._stock_label = BodyLabel("")
        self._stock_layout = FlowLayout()
        self._stock_layout.setHorizontalSpacing(ROW_SPACING)
        self._stock_layout.setVerticalSpacing(ROW_SPACING)
        self._bucket_label = BodyLabel("")
        self._bucket_layout = FlowLayout()
        self._bucket_layout.setHorizontalSpacing(ROW_SPACING)
        self._bucket_layout.setVerticalSpacing(ROW_SPACING)
        layout.addWidget(self._stock_label)
        layout.addLayout(self._stock_layout)
        layout.addWidget(self._bucket_label)
        layout.addLayout(self._bucket_layout)

        combos = (
            self._family_combo, self._category_combo, self._source_combo,
            self._locale_combo, self._sort_combo,
        )
        for combo in combos:
            combo.currentIndexChanged.connect(self._filter_changed)
        self._filter_widgets.extend((self._refresh_filters_button, *combos))
        return card

    @staticmethod
    def _combo_field(combo: ComboBox) -> tuple[QWidget, BodyLabel]:
        field = QWidget()
        layout = QVBoxLayout(field)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        label = BodyLabel("")
        combo.setMinimumWidth(160)
        layout.addWidget(label)
        layout.addWidget(combo)
        return field, label

    def _build_collection_section(self, layout: QVBoxLayout) -> None:
        self._collection_title = BodyLabel("")
        self._collection_title.setStyleSheet("font-size: 15px; font-weight: 600;")
        self._collection_hint = CaptionLabel("")
        self._collection_hint.setWordWrap(True)
        layout.addWidget(self._collection_title)
        layout.addWidget(self._collection_hint)
        options = FlowLayout()
        options.setHorizontalSpacing(CARD_SPACING)
        options.setVerticalSpacing(ROW_SPACING)
        self._collection_checks: dict[str, CheckBox] = {}
        for name in COLLECTION_FIELDS:
            checkbox = CheckBox("")
            checkbox.setChecked(True)
            self._collection_checks[name] = checkbox
            options.addWidget(checkbox)
        layout.addLayout(options)
        self._manual_skus_label = BodyLabel("")
        self._manual_skus_input = PlainTextEdit()
        self._manual_skus_input.setFixedHeight(92)
        self._manual_skus_input.textChanged.connect(self._update_action_state)
        layout.addWidget(self._manual_skus_label)
        layout.addWidget(self._manual_skus_input)
        self._collect_button = PrimaryPushButton(FluentIcon.SEARCH, "")
        self._collect_button.clicked.connect(self._start_collection)
        self._collect_skus_button = PushButton(FluentIcon.DOWNLOAD, "")
        self._collect_skus_button.clicked.connect(self._start_sku_collection)
        self._load_pasted_local_button = PushButton(FluentIcon.FOLDER, "")
        self._load_pasted_local_button.clicked.connect(
            self._load_pasted_local_packages
        )
        self._stop_button = PushButton(FluentIcon.CLOSE, "")
        self._stop_button.clicked.connect(self._request_stop)
        self._stop_button.setVisible(False)

    def _build_results_card(self) -> CardWidget:
        card, layout = self._card()
        card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        top = QHBoxLayout()
        self._results_title = BodyLabel("")
        self._results_title.setStyleSheet("font-size: 15px; font-weight: 600;")
        self._open_kross_button = PushButton(FluentIcon.LINK, "")
        self._open_kross_button.clicked.connect(lambda: self._open_selected_url("kross"))
        self._open_pimbo_button = PushButton(FluentIcon.LINK, "")
        self._open_pimbo_button.clicked.connect(lambda: self._open_selected_url("pimbo"))
        self._description_diff_button = PushButton(FluentIcon.DOCUMENT, "")
        self._description_diff_button.clicked.connect(self._open_description_diff)
        top.addWidget(self._results_title)
        top.addStretch(1)
        layout.addLayout(top)
        row_actions = FlowLayout()
        for button in (self._open_kross_button, self._open_pimbo_button, self._description_diff_button):
            row_actions.addWidget(button)
        layout.addLayout(row_actions)
        self._results_hint = CaptionLabel("")
        self._results_hint.setWordWrap(True)
        layout.addWidget(self._results_hint)
        self._products_toolbar = KrossProductToolbar(self)
        layout.addWidget(self._products_toolbar)

        self._table = QTableWidget(0, 7)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setAlternatingRowColors(True)
        self._table.setShowGrid(False)
        self._table.setWordWrap(False)
        self._table.setMinimumHeight(360)
        self._table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self._table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self._table.verticalHeader().setDefaultSectionSize(40)
        self._table.itemChanged.connect(self._update_action_state)
        self._table.itemSelectionChanged.connect(self._update_action_state)
        header = self._table.horizontalHeader()
        header.setMinimumHeight(40)
        header.setHighlightSections(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        for column in range(1, 6):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        for column, width in {1: 260, 2: 340, 3: 190, 4: 240, 5: 280, 6: 320}.items():
            self._table.setColumnWidth(column, width)
        header.setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        self._table.setSortingEnabled(True)
        self._table.model().layoutChanged.connect(self._on_table_sorted)
        enable_table_copy(self._table)
        self._table_stack = TableEmptyStack(self._table, icon=FluentIcon.SEARCH)
        self._table_stack.setMinimumHeight(360)
        self._table_stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        layout.addWidget(self._table_stack, 1)
        self._product_detail = CaptionLabel('')
        self._product_detail.setWordWrap(True)
        self._product_detail.setTextFormat(Qt.TextFormat.PlainText)
        self._product_detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self._product_detail)
        return card

    def _build_upload_card(self) -> CardWidget:
        card, layout = self._card()
        self._upload_title = BodyLabel("")
        self._upload_title.setStyleSheet("font-size: 15px; font-weight: 600;")
        self._upload_hint = CaptionLabel("")
        self._upload_hint.setWordWrap(True)
        layout.addWidget(self._upload_title)
        layout.addWidget(self._upload_hint)

        self._upload_button = PrimaryPushButton(FluentIcon.UP, "")
        self._upload_button.clicked.connect(self._start_upload)
        self._repair_tables_button = PushButton(FluentIcon.SYNC, "")
        self._repair_tables_button.clicked.connect(self._confirm_table_repair)
        layout.addWidget(self._upload_button)
        layout.addWidget(self._repair_tables_button)

        stage_header = QHBoxLayout()
        self._stages_label = BodyLabel("")
        self._select_all_stages_button = bind_text(PushButton(FluentIcon.ACCEPT, ""), self.main, "layout.all")
        self._select_all_stages_button.clicked.connect(lambda: self._set_all_stages(True))
        self._clear_stages_button = bind_text(PushButton(FluentIcon.CANCEL, ""), self.main, "layout.clear")
        self._clear_stages_button.clicked.connect(lambda: self._set_all_stages(False))
        stage_header.addWidget(self._stages_label)
        stage_header.addStretch(1)
        stage_header.addWidget(self._select_all_stages_button)
        stage_header.addWidget(self._clear_stages_button)
        layout.addLayout(stage_header)

        self._stage_checks: dict[str, CheckBox] = {}
        for stage in STAGE_FIELDS:
            checkbox = CheckBox("")
            checkbox.setChecked(True)
            checkbox.stateChanged.connect(self._update_action_state)
            self._stage_checks[stage] = checkbox
        layout.addWidget(grouped_stages(self.main, self._stage_checks))

        self._stages_hint = CaptionLabel("")
        self._stages_hint.setWordWrap(True)
        layout.addWidget(self._stages_hint)

        export_row = QHBoxLayout()
        self._export_upload_button = PushButton(FluentIcon.DOCUMENT, "")
        self._export_upload_button.clicked.connect(self._export_upload_results)
        export_row.addWidget(self._export_upload_button)
        export_row.addStretch()
        layout.addLayout(export_row)
        return card

    def _build_log_card(self) -> CardWidget:
        card, layout = self._card()
        self._log_title = BodyLabel("")
        self._log_title.setStyleSheet("font-size: 15px; font-weight: 600;")
        self._log_panel = KrossLogPanel(self)
        self._log = self._log_panel.text
        layout.addWidget(self._log_title)
        layout.addWidget(self._log_panel)
        return card

    # ------------------------------------------------------------- Filters

    def _install_default_filters(self) -> None:
        self._apply_filter_options({
            "statuses": (("Draft", "Draft"), ("In Review", "In Review"),
                         ("Published", "Published"), ("Disabled", "Disabled")),
            "families": (), "categories": (), "sources": (),
            "stock": (("Any", "Any"), ("In stock", "In stock"),
                      ("Out of stock", "Out of stock")),
            "locales": (("Overall", "Overall"), ("LT", "LT"), ("EN", "EN"),
                        ("LV", "LV"), ("EE", "EE")),
            "buckets": (("<40%", "<40%"), ("40–80%", "40–80%"),
                        ("≥80%", "≥80%"), ("100%", "100%")),
            "sort": (("Recent", "Recent"), ("Least complete", "Least complete"),
                     ("Most complete", "Most complete")),
        })

    @staticmethod
    def _normalise_options(raw: Any) -> list[tuple[str, Any]]:
        if raw is None:
            return []
        if isinstance(raw, Mapping):
            raw = raw.items()
        result: list[tuple[str, Any]] = []
        for item in raw:
            if isinstance(item, (tuple, list)) and len(item) >= 2:
                label, value = item[0], item[1]
            else:
                label = _read(item, "label", "name", "text", default="")
                value = _read(item, "value", "id", "key", default=label)
            label = str(label or value or "").strip()
            if label:
                result.append((label, _plain(value)))
        return result

    def _options(self, source: Any, *names: str) -> list[tuple[str, Any]]:
        return self._normalise_options(_read(source, *names, default=()))

    def _apply_filter_options(self, options: Any) -> None:
        state = self._collect_filter_state() if self._status_buttons else dict(self._saved_filter_state)
        self._restoring_filters = True
        try:
            self._rebuild_multi(
                self._status_layout, "_status_buttons",
                self._options(options, "statuses", "status_options"),
                state.get("statuses", ("Draft",)),
            )
            self._stock_group = self._rebuild_single(
                self._stock_layout, "_stock_buttons",
                self._options(options, "stock", "stock_options"),
                state.get("stock", "In stock"),
            )
            self._rebuild_multi(
                self._bucket_layout, "_bucket_buttons",
                self._options(options, "buckets", "completeness_buckets", "bucket_options"),
                state.get("completeness_buckets", ()),
            )
            self._populate_combo(self._family_combo, self._options(options, "families", "family_options"), "All families", state.get("family_id"))
            self._populate_combo(self._category_combo, self._options(options, "categories", "category_options"), "All categories", state.get("category_id"))
            self._populate_combo(self._source_combo, self._options(options, "sources", "source_options"), "All sources", state.get("source_id"))
            self._populate_combo(self._locale_combo, self._options(options, "locales", "completeness_locales", "locale_options"), None, state.get("completeness_locale", "Overall"))
            self._populate_combo(self._sort_combo, self._options(options, "sort", "sorts", "sort_options"), None, state.get("sort", "Recent"))
        finally:
            self._restoring_filters = False
        self._save_filter_state()

    def _clear_chips(self, layout: FlowLayout, attribute: str) -> None:
        for button in getattr(self, attribute, {}).values():
            layout.removeWidget(button)
            button.deleteLater()
            if button in self._filter_widgets:
                self._filter_widgets.remove(button)
        setattr(self, attribute, {})

    def _rebuild_multi(self, layout, attribute: str, options, selected) -> None:
        self._clear_chips(layout, attribute)
        selected_values = {str(_plain(item)).casefold() for item in (selected or ())}
        buttons = {}
        for label, value in options:
            button = PillPushButton()
            button.setText(label)
            button.setCheckable(True)
            button.setProperty("filterValue", value)
            button.setChecked(str(_plain(value)).casefold() in selected_values)
            button.toggled.connect(self._filter_changed)
            layout.addWidget(button)
            buttons[str(_plain(value))] = button
            self._filter_widgets.append(button)
        setattr(self, attribute, buttons)

    def _rebuild_single(self, layout, attribute: str, options, selected) -> QButtonGroup:
        self._clear_chips(layout, attribute)
        group = QButtonGroup(self)
        group.setExclusive(True)
        target = str(_plain(selected)).casefold()
        buttons = {}
        first = None
        for label, value in options:
            button = PillPushButton()
            button.setText(label)
            button.setCheckable(True)
            button.setProperty("filterValue", value)
            button.toggled.connect(self._filter_changed)
            group.addButton(button)
            layout.addWidget(button)
            buttons[str(_plain(value))] = button
            self._filter_widgets.append(button)
            first = first or button
            if str(_plain(value)).casefold() == target:
                button.setChecked(True)
        if group.checkedButton() is None and first is not None:
            first.setChecked(True)
        setattr(self, attribute, buttons)
        return group

    @staticmethod
    def _populate_combo(combo: ComboBox, options, all_label: str | None, selected) -> None:
        combo.clear()
        if all_label is not None:
            combo.addItem(all_label, userData=None)
        for label, value in options:
            if all_label is not None and value in (None, ""):
                continue
            combo.addItem(label, userData=value)
        target = str(_plain(selected)) if selected is not None else None
        if target is not None:
            for index in range(combo.count()):
                if (
                    str(_plain(combo.itemData(index))) == target
                    or combo.itemText(index).strip().casefold() == target.strip().casefold()
                ):
                    combo.setCurrentIndex(index)
                    break
        if combo.count() and combo.currentIndex() < 0:
            combo.setCurrentIndex(0)

    def _checked_value(self, group: QButtonGroup | None, default: str) -> Any:
        button = group.checkedButton() if group else None
        return _plain(button.property("filterValue")) if button else default

    def _collect_filter_state(self) -> dict[str, Any]:
        return {
            "statuses": [_plain(button.property("filterValue")) for button in self._status_buttons.values() if button.isChecked()],
            "family_id": _plain(self._family_combo.currentData()),
            "category_id": _plain(self._category_combo.currentData()),
            "source_id": _plain(self._source_combo.currentData()),
            "stock": self._checked_value(self._stock_group, "In stock"),
            "completeness_locale": _plain(self._locale_combo.currentData()) or "Overall",
            "completeness_buckets": [_plain(button.property("filterValue")) for button in self._bucket_buttons.values() if button.isChecked()],
            "sort": _plain(self._sort_combo.currentData()) or "Recent",
        }

    def _filter_spec(self) -> PimboFilterSpec:
        state = self._collect_filter_state()
        return PimboFilterSpec(
            statuses=tuple(state["statuses"]),
            family_id=state["family_id"] or "",
            category_id=state["category_id"] or "",
            source_id=state["source_id"] or "",
            stock=state["stock"] or "Any",
            completeness_locale=state["completeness_locale"] or "Overall",
            completeness_buckets=tuple(state["completeness_buckets"]),
            sort=state["sort"] or "Recent",
        )

    def _filter_changed(self, *_args) -> None:
        if not self._restoring_filters:
            self._save_filter_state()

    def _load_filter_state(self) -> dict[str, Any]:
        if self.settings is None:
            return {}
        try:
            raw = self.settings.get(FILTER_SETTING, "")
            parsed = json.loads(raw) if raw else {}
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}

    def _save_filter_state(self) -> None:
        if self.settings is not None and not self._restoring_filters:
            self.settings.set(FILTER_SETTING, json.dumps(self._collect_filter_state(), ensure_ascii=False))

    # -------------------------------------------------------------- Service

    def _service(self, driver=None) -> KrossAutomationService:
        driver = self.main.driver if driver is None else driver
        if driver is None:
            raise RuntimeError(self._tr("kross.browser.unavailable"))
        return (
            KrossAutomationService(
                driver,
                db_manager=getattr(self.main, "db", None),
            )
            if self.service_factory is None
            else self.service_factory(driver)
        )

    def _make_collection_pool(self, count, log, stopped):
        from GUI_Qt.kross.parallel import KrossBrowserPool
        return KrossBrowserPool(self.main, count, log=log, stopped=stopped, public=True)

    def _make_upload_pool(self, count, log, stopped):
        from GUI_Qt.kross.parallel import KrossBrowserPool
        return KrossBrowserPool(self.main, count, log=log, stopped=stopped)

    def _acquire_browser(self) -> bool:
        acquire = getattr(self.main, "try_acquire_browser_lease", None)
        if callable(acquire) and not acquire(self):
            self._show_error(self._tr("kross.browser.busy"))
            return False
        self._owns_browser_lease = True
        return True

    def _release_browser(self) -> None:
        if not self._owns_browser_lease:
            return
        release = getattr(self.main, "release_browser_lease", None)
        if callable(release):
            try:
                release(self)
            except Exception:
                pass
        self._owns_browser_lease = False

    def _auto_refresh_filters(self) -> None:
        driver = getattr(self.main, "driver", None)
        if driver is not None and id(driver) != self._auto_refreshed_driver_id and not self._is_busy():
            self._auto_refreshed_driver_id = id(driver)
            self.refresh_filter_options(show_errors=False)

    def refresh_filter_options(self, *_args, show_errors: bool = True) -> None:
        if self._is_busy():
            return
        if self.main.driver is None:
            if show_errors:
                self._show_error(self._tr("kross.browser.unavailable"))
            return
        if not self._acquire_browser():
            return
        self._filter_state_label.setText(self._tr("kross.filters.loading"))
        self._filter_worker = KrossFilterWorker(self._service)
        self._filter_worker.loaded.connect(self._on_filters_loaded)
        self._filter_worker.failed.connect(lambda message: self._on_filters_failed(message, show_errors))
        self._filter_worker.finished.connect(self._finish_filters)
        self._filter_worker.start()
        self._update_action_state()

    def _on_filters_loaded(self, options: Any) -> None:
        self._apply_filter_options(options)
        self._filter_state_label.setText(self._tr("kross.filters.loaded"))

    def _on_filters_failed(self, message: str, show_errors: bool) -> None:
        self._filter_state_label.setText(self._tr("kross.filters.defaults"))
        self._log_message(f"Filter discovery: {message}")
        if show_errors:
            self._show_error(message)

    def _finish_filters(self) -> None:
        self._filter_worker = None
        self._release_browser()
        self._update_action_state()

    # ------------------------------------------------------------ Collection

    def _collection_options(self) -> KrossCollectionOptions:
        return KrossCollectionOptions(**{name: self._collection_checks[name].isChecked() for name in COLLECTION_FIELDS})

    def _start_collection(self) -> None:
        output_text = self._output_input.text().strip()
        if not output_text:
            self._show_error(self._tr("kross.output.required"))
            return
        if self.main.driver is None:
            self._show_error(self._tr("kross.browser.unavailable"))
            return
        if not self._acquire_browser():
            return
        self._begin_collection(
            KrossCollectionWorker(
                self._service, self._filter_spec(), Path(output_text),
                self._collection_options(),
                browser_count=self._browser_count.currentData(),
                browser_pool_factory=self._make_collection_pool,
            ),
            self._tr("kross.collection.starting"),
            output_text,
        )

    def _manual_targets(self):
        return parse_collection_targets(self._manual_skus_input.toPlainText().splitlines())

    def _manual_skus(self) -> tuple[str, ...]:
        """Return SKU-bearing entries for compatibility with older callers."""

        return tuple(target.sku for target in self._manual_targets() if target.sku)

    def _start_sku_collection(self) -> None:
        output_text = self._output_input.text().strip()
        if not output_text:
            self._show_error(self._tr("kross.output.required"))
            return
        targets = self._manual_targets()
        if not targets:
            self._show_error(self._tr("kross.skus.required"))
            return
        if self.main.driver is None:
            self._show_error(self._tr("kross.browser.unavailable"))
            return
        if not self._acquire_browser():
            return
        self._begin_collection(
            KrossSkuCollectionWorker(
                self._service, targets, Path(output_text), self._collection_options(),
                browser_count=self._browser_count.currentData(),
                browser_pool_factory=self._make_collection_pool,
            ),
            self._tr("kross.manual.starting", count=len(targets)),
            output_text,
        )

    def _begin_collection(
        self,
        worker: KrossCollectionWorker | KrossSkuCollectionWorker,
        starting_message: str,
        output_text: str,
    ) -> None:
        self._save_settings()
        self._activity_kind = 'collection'
        self._run_started = time.monotonic()
        self._collection_counts = (0, 0)
        self._collection_failed = False
        self._collection_sku = ''
        self._stop_pending = False
        self._log_panel.bind(KrossRunReport((), KrossWorkflowOptions.only(), Path(output_text), kind='collection'))
        self._log_panel.model.browser_count = worker.browser_count
        self._run_timer.start()
        self._table.setRowCount(0)
        self._matches.clear()
        self._row_by_sku.clear()
        self._sku_by_row.clear()
        self._progress.setVisible(True)
        self._progress.setValue(0)
        self._log_message(starting_message)
        self._collection_worker = worker
        self._discovery_worker = self._collection_worker
        self._collection_worker.progress_changed.connect(self._on_collection_progress)
        self._collection_worker.log_message.connect(self._log_message)
        self._collection_worker.succeeded.connect(self._on_collection_succeeded)
        self._collection_worker.failed.connect(self._on_worker_failed)
        self._collection_worker.finished.connect(self._finish_collection)
        if hasattr(self.main, "track_worker"):
            self.main.track_worker(self._collection_worker, "kross_collection", "kross", output_path=output_text)
        self._collection_worker.start()
        self._update_action_state()

    def _on_collection_progress(self, current: int, total: int, message: str) -> None:
        self._collection_counts = (current, total)
        self._log_message(message)
        self._progress.setValue(int(current * 100 / total) if total else 0)
        self._progress_label.setText(f"{current}/{total}" if total else message)
        self._update_run_status()

    def _on_collection_succeeded(self, result: KrossDiscoveryResult) -> None:
        self._collection_counts = (len(result.matches), len(result.matches))
        self._populate_table(result.matches)
        self._log_message(self._tr("kross.collection.complete", found=result.found, total=len(result.matches)))
        self._progress.setValue(100)
        self._progress_label.setText(self._tr("kross.discovery.done"))

    def _finish_collection(self) -> None:
        stopped = bool(self._collection_worker and self._collection_worker._stop_requested)
        self._run_status.setText(self._t('run.collection_stopped', 'Collection stopped') if stopped else (
            self._t('run.collection_failed', 'Collection failed') if self._collection_failed else
            self._t('run.collection_finished', 'Collection finished')))
        self._activity_kind = 'idle'
        self._run_timer.stop()
        self._log_panel.refresh()
        self._collection_worker = None
        self._discovery_worker = None
        self._release_browser()
        self._update_action_state()

    def _load_local_packages(self) -> None:
        output = self._output_input.text().strip()
        if not output:
            self._show_error(self._tr("kross.output.required"))
            return
        result = KrossAutomationService.load_local_packages(Path(output))
        if not result.matches:
            self._show_error(self._tr("kross.local.none"))
            return
        self._populate_table(result.matches)
        self._log_message(self._tr("kross.local.loaded", count=len(result.matches)))

    def _load_pasted_local_packages(self) -> None:
        """Load only pasted SKUs/URLs from already downloaded packages."""

        output = self._output_input.text().strip()
        if not output:
            self._show_error(self._tr("kross.output.required"))
            return
        targets = self._manual_targets()
        if not targets:
            self._show_error(self._tr("kross.skus.required"))
            return

        available = KrossAutomationService.load_local_packages(Path(output)).matches
        sku_matches: dict[str, KrossMatch] = {}
        url_matches: dict[str, KrossMatch] = {}
        for match in available:
            for sku in (match.sku, *match.variant_skus):
                normalized = str(sku or "").strip().upper()
                if normalized:
                    sku_matches.setdefault(normalized, match)
            if match.kross_url:
                url_matches.setdefault(match.kross_url.rstrip("/").casefold(), match)

        selected: list[KrossMatch] = []
        selected_skus: set[str] = set()
        missing: list[str] = []
        for target in targets:
            match = None
            if target.sku:
                match = sku_matches.get(target.sku)
            if match is None and target.url:
                match = url_matches.get(target.url.rstrip("/").casefold())
            if match is None:
                missing.append(target.label)
            elif match.sku not in selected_skus:
                selected_skus.add(match.sku)
                selected.append(match)

        if not selected:
            self._show_error(self._tr("kross.manual.local_none"))
            return
        self._populate_table(tuple(selected))
        self._log_message(
            self._tr(
                "kross.manual.loaded_local",
                count=len(selected),
                missing=len(missing),
            )
        )
        for value in missing:
            self._log_message(
                self._tr("kross.manual.local_missing", value=value)
            )

    # ---------------------------------------------------------------- Upload

    def _selected_ready_matches(self) -> tuple[KrossMatch, ...]:
        selected = []
        for sku, row in self._row_by_sku.items():
            item = self._table.item(row, 0)
            match = self._matches.get(sku)
            if match and match.ready and item and item.checkState() == Qt.CheckState.Checked:
                if not self._table.isRowHidden(row):
                    selected.append(match)
        return tuple(selected)

    def _workflow_options(self) -> KrossWorkflowOptions:
        return KrossWorkflowOptions(**{stage: self._stage_checks[stage].isChecked() for stage in STAGE_FIELDS})

    def _set_all_stages(self, checked: bool) -> None:
        for checkbox in self._stage_checks.values():
            checkbox.setChecked(checked)
        self._update_action_state()

    def _confirm_table_repair(self) -> None:
        if self._is_busy():
            return
        output = self._output_input.text().strip()
        if not output:
            self._show_error(self._tr("kross.output.required"))
            return
        targets = KrossAutomationService.load_local_packages(Path(output)).matches
        if not targets:
            self._show_error(self._tr("kross.local.none"))
            return
        confirmed = DestructiveActionDialog.ask(
            title=self._t("tables.repair_confirm_title", "Repair all downloaded tables?"),
            message=self._t(
                "tables.repair_confirm_message",
                "This will redownload and verify tables for all {count} local KROSS package(s), then replace Size Tables and Geometry in PIMBO. Continue?",
                count=len(targets),
            ),
            action_text=self._t("tables.repair_all", "Repair all downloaded tables"),
            parent=self,
            tr_func=self._tr,
        )
        if confirmed:
            self._start_table_repair()

    def _start_table_repair(self) -> None:
        if self._is_busy():
            return
        output = self._output_input.text().strip()
        if not output:
            self._show_error(self._tr("kross.output.required"))
            return
        targets = KrossAutomationService.load_local_packages(Path(output)).matches
        if not targets:
            self._show_error(self._tr("kross.local.none"))
            return
        # This action explicitly includes every package, even previously saved
        # rows and products hidden by the current list filters.
        self._products_toolbar.search.clear()
        self._products_toolbar.model.setCurrentIndex(0)
        self._products_toolbar.status.setCurrentIndex(0)
        self._populate_table(targets)
        self._start_upload(targets=targets,
            options=KrossWorkflowOptions.only('size_tables', 'geometry', 'save'), refresh_tables=True)

    def _start_upload(self, *, targets=None, options=None, refresh_tables=False) -> None:
        if self._is_busy():
            return
        selected = tuple(targets) if targets is not None else self._selected_ready_matches()
        if not selected:
            self._show_error(self._tr("kross.upload.none_selected"))
            return
        options = options or self._workflow_options()
        if not options.any_selected:
            self._show_error(self._tr("kross.stages.required"))
            return
        if (options.geometry or options.size_tables) and not options.save:
            self._show_error(self._t('tables.requires_save', 'Table replacement requires the Save stage.'))
            return
        if len(selected) > 1 and not options.allows_multiple_products:
            self._show_error(self._tr("kross.stages.multi_requires_save"))
            return
        output_text = self._output_input.text().strip()
        if not output_text:
            self._show_error(self._tr("kross.output.required"))
            return
        if self.main.driver is None:
            self._show_error(self._tr("kross.browser.unavailable"))
            return
        if not self._acquire_browser():
            return
        self._save_settings()
        self._progress.setVisible(True)
        self._progress.setValue(0)
        self._upload_finished_count = 0
        self._upload_failed_count = 0
        self._upload_warning_count = 0
        self._upload_batch_error = ""
        self._active_upload_total = len(selected)
        self._activity_kind = 'upload'
        self._run_started = time.monotonic()
        self._stop_pending = False
        self._run_report = KrossRunReport(selected, options, Path(output_text),
                                        browser_count=self._browser_count.currentData())
        self._log_panel.bind(self._run_report)
        self._run_timer.start()
        self._log_message(self._tr("kross.upload.starting", count=len(selected)))
        self._upload_worker = KrossUploadWorker(self._service, selected, Path(output_text), options,
            refresh_tables=refresh_tables, browser_count=self._browser_count.currentData(),
            browser_pool_factory=self._make_upload_pool)
        self._upload_worker.progress_changed.connect(self._on_upload_progress)
        self._upload_worker.item_finished.connect(self._on_upload_result)
        self._upload_worker.product_started.connect(self._on_product_started)
        self._upload_worker.stage_changed.connect(self._on_stage_changed)
        self._upload_worker.failed.connect(self._on_worker_failed)
        self._upload_worker.completed.connect(self._finish_upload)
        if hasattr(self.main, "track_worker"):
            self.main.track_worker(self._upload_worker, "kross_upload", "kross", output_path=output_text)
        self._upload_worker.start()
        self._update_action_state()

    def _on_product_started(self, match):
        if self._run_report is not None:
            self._run_report.start_product(match)
            self._update_run_status()
            self._report_controller.refresh()

    def _on_stage_changed(self, match, stage, state, detail):
        if self._run_report is not None:
            self._run_report.stage_changed(match, stage, state, detail)
            self._update_run_status()
            self._log_panel.refresh()
            self._report_controller.refresh()

    def _on_upload_progress(self, message: str) -> None:
        self._log_message(message)
        self._progress_label.setText(message)

    def _on_upload_result(self, result: KrossUploadResult) -> None:
        self._upload_results[(result.match.sku, result.match.local_folder)] = result_record(result)
        self._row_records[result.match.sku] = result_record(result)
        if self._run_report is not None:
            self._run_report.add_result(result)
            self._report_controller.refresh()
        row = self._row_by_sku.get(result.match.sku)
        if row is None:
            return
        status = result.preparation.status.value.replace("_", " ")
        if result.preparation.error:
            status = f"{status}: {result.preparation.error}"
            self._upload_failed_count += 1
        elif result.preparation.status == PimPreparationStatus.FAILED:
            self._upload_failed_count += 1
        if result.preparation.warnings:
            self._upload_warning_count += len(result.preparation.warnings)
            status = f"{status} ({len(result.preparation.warnings)} warning(s))"
        readable = summarize_error(result.preparation.error).headline if result.preparation.error else status
        status_item = QTableWidgetItem(readable)
        status_item.setToolTip('\n'.join(filter(None, (result.preparation.error, *result.preparation.warnings))))
        was_sorting = self._table.isSortingEnabled()
        self._table.setSortingEnabled(False)
        try:
            self._table.setItem(row, 6, status_item)
            if result.succeeded:
                selection = self._table.item(row, 0)
                if selection is not None:
                    selection.setCheckState(Qt.CheckState.Unchecked)
        finally:
            self._table.setSortingEnabled(was_sorting)
        self._rebuild_row_index()
        self._log_message(f"{result.match.sku}: {status}")
        if result.completed_stages:
            self._log_message(
                f"{result.match.sku}: completed — {', '.join(result.completed_stages)}"
            )
        for warning in result.preparation.warnings:
            self._log_message(f"{result.match.sku}: warning — {warning}")
        self._upload_finished_count += 1
        if self._active_upload_total:
            self._progress.setValue(int(self._upload_finished_count * 100 / self._active_upload_total))
        self._filter_products()
        self._update_run_status()

    def _finish_upload(self) -> None:
        self._upload_batch_error = getattr(self._upload_worker, "_batch_error", "")
        stopped = bool(self._upload_worker and self._upload_worker._stop_requested)
        if self._run_report is not None:
            self._run_report.finish(stop_requested=stopped, batch_error=self._upload_batch_error)
            self._run_status.setText(self._run_report.outcome()[0])
        self._activity_kind = 'idle'
        self._run_timer.stop()
        self._upload_worker = None
        self._release_browser()
        self._update_action_state()
        self._progress.setValue(int(self._upload_finished_count * 100 / max(1, self._active_upload_total)))
        self._progress_label.setText(self._run_report.outcome()[1] if self._run_report else self._tr("kross.upload.complete"))
        self._log_panel.refresh()
        self._report_controller.refresh()
        if self._upload_finished_count < self._active_upload_total:
            InfoBar.warning(title=self._t('run.stopped', 'Run stopped'),
                content=self._run_report.outcome()[1] if self._run_report else self._upload_batch_error,
                parent=self, position=InfoBarPosition.TOP, duration=7000)
        elif self._upload_failed_count:
            InfoBar.error(
                title=self._tr("kross.error.title"),
                content=(
                    f"{self._upload_failed_count} of {self._active_upload_total} "
                    "KROSS product(s) failed. Check the run log."
                ),
                parent=self, position=InfoBarPosition.TOP, duration=7000,
            )
        elif self._upload_warning_count:
            InfoBar.warning(
                title=self._tr("kross.upload.complete.title"),
                content=(
                    f"KROSS upload completed with {self._upload_warning_count} warning(s). "
                    "Available stages were still processed; check the run log."
                ),
                parent=self, position=InfoBarPosition.TOP, duration=7000,
            )
        else:
            InfoBar.success(
                title=self._tr("kross.upload.complete.title"),
                content=self._tr("kross.upload.complete"),
                parent=self, position=InfoBarPosition.TOP, duration=4000,
            )

    def _export_upload_results(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, self._tr("kross.upload.export_results"),
            str(Path(self._output_input.text()) / "kross-upload-results.xlsx"), "Excel (*.xlsx)")
        if not path:
            return
        try:
            rows = [upload_result_row(match, self._upload_results.get((match.sku, match.local_folder)) or read_supplier_result(match, "kross"), brand="KROSS") for match in self._matches.values()]
            write_upload_results(path, rows, context={"Batch stop reason": self._upload_batch_error})
            self._log_message(self._tr("kross.upload.export_saved", path=path))
        except Exception as error:
            self._show_error(str(error))

    # --------------------------------------------------------- Table / state

    def _populate_table(self, matches: tuple[KrossMatch, ...]) -> None:
        self._upload_batch_error = ""
        was_sorting = self._table.isSortingEnabled()
        self._table.setSortingEnabled(False)
        self._table.blockSignals(True)
        try:
            self._table.setRowCount(len(matches))
            self._matches.clear()
            self._row_by_sku.clear()
            self._sku_by_row.clear()
            self._row_records.clear()
            for row, match in enumerate(matches):
                self._matches[match.sku] = match
                self._row_by_sku[match.sku] = row
                self._sku_by_row[row] = match.sku
                record = self._upload_results.get((match.sku, match.local_folder)) or read_supplier_result(match, 'kross') or {}
                self._row_records[match.sku] = record
                check = QTableWidgetItem()
                check.setData(Qt.ItemDataRole.UserRole, match.sku)
                check.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled if match.ready else Qt.ItemFlag.NoItemFlags)
                check.setCheckState(Qt.CheckState.Checked if match.ready else Qt.CheckState.Unchecked)
                self._table.setItem(row, 0, check)
                self._table.setItem(row, 1, QTableWidgetItem(match.pimbo_product_name or match.pimbo_product_id))
                variants = ", ".join(match.variant_skus)
                variant_item = QTableWidgetItem(variants)
                variant_item.setToolTip("\n".join(match.variant_skus))
                self._table.setItem(row, 2, variant_item)
                self._table.setItem(row, 3, QTableWidgetItem(match.sku))
                self._table.setItem(row, 4, QTableWidgetItem(match.kross_product_name))
                folder = QTableWidgetItem(match.local_folder)
                folder.setToolTip(match.local_folder)
                self._table.setItem(row, 5, folder)
                preparation = record.get('preparation') or {}
                detail = '\n'.join(filter(None, (match.note, preparation.get('error'), *preparation.get('warnings', []))))
                status = QTableWidgetItem(preparation.get('status', '').replace('_', ' ') or match.note or match.status)
                status.setToolTip(detail)
                self._table.setItem(row, 6, status)
        finally:
            self._table.blockSignals(False)
            if was_sorting:
                self._table.horizontalHeader().setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
                self._table.setSortingEnabled(True)
        self._rebuild_row_index()
        self._products_toolbar.populate_models(self._model_name(match) for match in matches)
        self._filter_products()

    def _rebuild_row_index(self) -> None:
        self._row_by_sku.clear()
        self._sku_by_row.clear()
        for row in range(self._table.rowCount()):
            item = self._table.item(row, 0)
            sku = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
            if not sku:
                sku_item = self._table.item(row, 3)
                sku = sku_item.text() if sku_item is not None else ""
            if sku:
                self._row_by_sku[sku] = row
                self._sku_by_row[row] = sku

    def _on_table_sorted(self, *_args) -> None:
        self._rebuild_row_index()

    def _selected_match(self) -> KrossMatch | None:
        rows = self._table.selectionModel().selectedRows() if self._table.selectionModel() else []
        if not rows:
            return None
        row = rows[0].row()
        item = self._table.item(row, 0)
        sku = (item.data(Qt.ItemDataRole.UserRole) if item is not None else None) or self._sku_by_row.get(row, "")
        return self._matches.get(sku)

    @staticmethod
    def _model_name(match):
        return (match.pimbo_product_name or match.kross_product_name).split(' / ')[0].strip()

    def _matches_status(self, match, status):
        preparation = self._row_records.get(match.sku, {}).get('preparation') or {}
        actual = preparation.get('status') or ('unprocessed' if match.ready else 'not_ready')
        return bool(preparation.get('warnings')) if status == 'warnings' else actual == status

    def _filter_products(self, *_):
        if not hasattr(self, '_table'):
            return
        toolbar = self._products_toolbar
        query = toolbar.search.text().strip().casefold()
        model, status = toolbar.model.currentData(), toolbar.status.currentData()
        for sku, row in self._row_by_sku.items():
            match = self._matches[sku]
            preparation = self._row_records.get(sku, {}).get('preparation') or {}
            text = ' '.join((sku, *match.variant_skus, match.pimbo_product_name,
                match.kross_product_name, match.kross_url, match.note, preparation.get('error') or '')).casefold()
            visible = (not query or query in text) and (not model or self._model_name(match) == model)
            visible = visible and (not status or self._matches_status(match, status))
            self._table.setRowHidden(row, not visible)
        self._update_action_state()

    def _select_visible(self, checked):
        if not self._is_busy():
            self._select_matching(lambda match, row: not self._table.isRowHidden(row), checked)

    def _select_status(self, status, checked):
        if not self._is_busy():
            self._select_matching(lambda match, row: not self._table.isRowHidden(row)
                and self._matches_status(match, status), checked)

    def _select_prefixes(self, checked):
        if self._is_busy():
            return
        prefixes = tuple(value.upper() for value in re.split(r'[\s,;]+', self._products_toolbar.prefixes.text()) if value)
        if prefixes:
            self._select_matching(lambda match, row: any(code.upper().startswith(prefixes)
                for code in (match.sku, *match.variant_skus)), checked)

    def _select_matching(self, predicate, checked):
        self._table.blockSignals(True)
        for sku, row in self._row_by_sku.items():
            if self._matches[sku].ready and predicate(self._matches[sku], row):
                self._table.item(row, 0).setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        self._table.blockSignals(False)
        self._update_action_state()

    def _clear_product_filters(self) -> None:
        toolbar = self._products_toolbar
        toolbar.search.clear()
        toolbar.model.setCurrentIndex(0)
        toolbar.status.setCurrentIndex(0)

    def _update_table_empty_state(self, shown: int) -> None:
        if not hasattr(self, "_table_stack"):
            return
        total = len(self._matches)
        if total == 0:
            self._table_stack.set_empty(
                True,
                title=self._t("products.empty_title", "No KROSS products loaded"),
                description=self._t(
                    "products.empty_desc",
                    "Scan PIMBO, collect pasted SKUs, or load downloaded packages from disk to populate this table.",
                ),
                action_text="",
            )
        elif shown == 0:
            self._table_stack.set_empty(
                True,
                title=self._t("products.no_matches_title", "No matching products"),
                description=self._t(
                    "products.no_matches_desc",
                    "All {total} loaded product(s) are hidden by the current search or filter settings.",
                    total=total,
                ),
                action_text=self._t("products.clear_filters", "Clear filters"),
                on_action=self._clear_product_filters,
            )
        else:
            self._table_stack.set_empty(False)

    def _confirm_clear_products(self) -> None:
        if self._is_busy() or not self._matches:
            return
        confirmed = DestructiveActionDialog.ask(
            title=self._tr("confirm.clear.title"),
            message=self._tr("confirm.clear.message", count=len(self._matches)),
            action_text=self._tr("confirm.clear.action"),
            parent=self,
            tr_func=self._tr,
        )
        if confirmed:
            self._clear_products()

    def _clear_products(self):
        if not self._is_busy():
            self._populate_table(())

    def _open_selected_folder(self):
        selected = self._selected_match()
        value = selected.local_folder if selected and selected.local_folder else self._output_input.text().strip()
        if value and Path(value).is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(value).resolve())))

    def is_running(self):
        return self._is_busy()

    def _update_run_status(self):
        self._run_timing.setVisible(self._run_started is not None)
        self._run_summary.setVisible(self._run_started is not None or self._run_report is not None)
        self._progress_label.setVisible(self._run_started is not None)
        if self._run_started is not None:
            seconds = int(time.monotonic() - self._run_started)
            self._run_timing.setText(self._t('run.elapsed', 'Elapsed {time}', time=f'{seconds // 60:02d}:{seconds % 60:02d}'))
        if self._activity_kind == 'collection':
            current, total = self._collection_counts
            self._run_status.setText(self._t('run.collecting', 'Collecting KROSS source data'))
            self._run_summary.setText(self._t('run.collected', '{current} / {total} products read', current=current, total=total or '?'))
        elif self._run_report is not None:
            report = self._run_report
            counts = report.counts
            if self._activity_kind == 'upload':
                match = next((m for m in report.matches if report.key(m) == report.current_key), None)
                label = self._t('run.uploading', 'Uploading selected KROSS stages')
                self._run_status.setText(f'{match.sku} · {report.stage_labels.get(report.current_stage, label)}' if match else label)
            self._run_summary.setText(self._t('run.counts',
                '{done}/{total} finished · {saved} succeeded · {failed} failed · {pending} not started',
                done=len(report.results), total=len(report.matches), saved=counts['succeeded'],
                failed=counts['failed'], pending=counts['not_started']))
        elif self._activity_kind == 'idle' and self._run_started is None:
            self._run_status.setText(self._tr('kross.ready'))
        self._open_report_button.setEnabled(self._run_report is not None)

    def _open_selected_url(self, source: str) -> None:
        match = self._selected_match()
        if match is None:
            return
        value = match.kross_url if source == "kross" else match.pimbo_product_url
        if value:
            QDesktopServices.openUrl(QUrl(value))

    def _selected_description_diff(self) -> Path | None:
        match = self._selected_match()
        if match is None:
            return None
        record = self._upload_results.get((match.sku, match.local_folder)) or read_supplier_result(match, "kross") or {}
        report = (record.get("preparation", {}).get("description_diff") or {}).get("report_path")
        return Path(report) if report and Path(report).is_file() else None

    def _open_description_diff(self) -> None:
        report = self._selected_description_diff()
        if report is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(report.resolve())))

    def _is_busy(self) -> bool:
        return any((self._filter_worker, self._collection_worker, self._upload_worker))

    def _update_action_state(self, *_args) -> None:
        busy = self._is_busy()
        self._browser_count.setEnabled(not busy)
        has_output = bool(self._output_input.text().strip())
        self._collect_button.setEnabled(not busy and has_output)
        self._collect_skus_button.setEnabled(not busy and has_output and bool(self._manual_targets()))
        self._load_pasted_local_button.setEnabled(
            not busy and has_output and bool(self._manual_targets())
        )
        self._load_local_button.setEnabled(not busy and has_output)
        self._output_input.setEnabled(not busy)
        self._browse_output_button.setEnabled(not busy)
        self._manual_skus_input.setEnabled(not busy)
        self._upload_button.setEnabled(not busy and bool(self._selected_ready_matches()) and self._workflow_options().any_selected)
        self._repair_tables_button.setEnabled(not busy and has_output)
        self._export_upload_button.setEnabled(not busy and bool(self._matches))
        for widget in self._filter_widgets:
            widget.setEnabled(not busy)
        for checkbox in (*self._collection_checks.values(), *self._stage_checks.values()):
            checkbox.setEnabled(not busy)
        self._select_all_stages_button.setEnabled(not busy)
        self._clear_stages_button.setEnabled(not busy)
        self._table.setEnabled(not busy)
        self._products_toolbar.set_busy(busy, bool(self._matches))
        shown = sum(not self._table.isRowHidden(row) for row in self._row_by_sku.values())
        self._update_table_empty_state(shown)
        self._products_toolbar.summary.setText(self._t('products.summary',
            '{selected} selected · {shown} shown · {total} loaded. Upload applies to checked products currently shown.',
            selected=len(self._selected_ready_matches()), shown=shown, total=len(self._matches)))
        selected = self._selected_match()
        detail = self._row_records.get(selected.sku, {}).get('preparation', {}) if selected else {}
        self._product_detail.setText('\n'.join(filter(None, (detail.get('error'), *detail.get('warnings', []))))
            if selected else '')
        self._open_kross_button.setEnabled(bool(selected and selected.kross_url))
        self._open_pimbo_button.setEnabled(bool(selected and selected.pimbo_product_url))
        self._description_diff_button.setEnabled(self._selected_description_diff() is not None)
        self._stop_button.setVisible(bool(self._collection_worker or self._upload_worker))
        self._stop_button.setEnabled(not self._stop_pending)
        self._stop_button.setText(self._t('run.stopping', 'Stopping…') if self._stop_pending else (
            self._t('browsers.stop', 'Stop after active products') if self._browser_count.currentData() > 1 else
            self._t('run.stop_upload', 'Stop after current product') if self._activity_kind == 'upload' else
            self._t('run.stop_collection', 'Stop collection')))
        self._source_modes.setEnabled(not busy)
        self._open_report_button.setEnabled(self._run_report is not None)
        self._open_output_button.setEnabled(has_output)

    def _request_stop(self) -> None:
        worker = self._collection_worker or self._upload_worker
        if worker is not None:
            self._stop_pending = True
            if self._activity_kind == 'upload' and self._run_report is not None:
                self._run_report.stop_requested = True
                self._report_controller.refresh()
            worker.request_stop()
            self._progress_label.setText(self._tr("kross.stopping"))
            self._update_action_state()

    def _on_worker_failed(self, error: str) -> None:
        self._collection_failed = self._activity_kind == 'collection'
        self._log_message(error)
        self._show_error(error)

    def _log_message(self, message: str) -> None:
        model = self._log_panel.model
        product = next((match.sku for match in model.matches if model.key(match) == model.current_key), '')
        browser_product = re.match(r'^\[Browser \d+ · ([^\]]+)\]', str(message))
        if browser_product:
            product = browser_product.group(1)
        if self._activity_kind == 'collection' and not browser_product:
            sku = re.search(r'\bKR[A-Z0-9]{10,28}\b', str(message))
            if sku:
                self._collection_sku = sku.group()
            product = self._collection_sku
        self._log_panel.append(str(message), product=product,
                               stage='' if browser_product else model.current_stage)
        if model is self._run_report:
            self._report_controller.refresh()

    def _show_error(self, message: str) -> None:
        InfoBar.error(
            title=self._tr("kross.error.title"), content=summarize_error(message).headline, parent=self,
            position=InfoBarPosition.TOP, duration=7000,
        )

    # ---------------------------------------------------- Settings/lifecycle

    def _load_settings(self) -> None:
        if self.settings is None:
            return
        default = self.settings.get("kross_download_path", "")
        try:
            count = max(1, min(4, int(self.settings.get('kross_browser_count', 1))))
        except (ValueError, TypeError):
            count = 1
        blocked = self._browser_count.blockSignals(True)
        self._browser_count.setCurrentIndex(count - 1)
        self._browser_count.blockSignals(blocked)
        self._output_input.setText(self.settings.get(OUTPUT_SETTING, default))
        try:
            choices = json.loads(self.settings.get('kross_workflow_choices', '{}'))
        except (TypeError, ValueError):
            choices = {}
        if isinstance(choices, dict):
            for group, checks in (('upload', self._stage_checks), ('collection', self._collection_checks)):
                stored = choices.get(group, {})
                if not isinstance(stored, dict):
                    continue
                for name, check in checks.items():
                    if isinstance(stored.get(name), bool):
                        check.setChecked(stored[name])
            self._source_modes.setCurrentIndex(1 if choices.get('source_mode') == 1 else 0)

    def _save_settings(self) -> None:
        if self.settings is not None:
            self.settings.set('kross_browser_count', self._browser_count.currentData())
            self.settings.set(OUTPUT_SETTING, self._output_input.text().strip())
            self.settings.set('kross_workflow_choices', json.dumps({
                'upload': {name: check.isChecked() for name, check in self._stage_checks.items()},
                'collection': {name: check.isChecked() for name, check in self._collection_checks.items()},
                'source_mode': self._source_modes.currentIndex(),
            }))
            self._save_filter_state()

    def _browse_output(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, self._tr("kross.output.pick"), self._output_input.text().strip())
        if folder:
            self._output_input.setText(folder)
            self._save_settings()

    def _on_theme_changed(self) -> None:
        apply_screen_theme(self, "KrossScreen", scroll=self._scroll, content=self._container)
        self._subtitle.setStyleSheet(f"color: {get_text_color(isDarkTheme(), 'secondary')}; background: transparent;")
        enforce_transparent_labels(self)

    def retranslate_ui(self) -> None:
        for index, key in enumerate(("layout.scan_mode", "layout.paste_mode")):
            self._source_modes.setTabText(index, self.main.i18n.tr(key))
        self._browser_count_label.setText(self._t('browsers.label', 'Browsers'))
        self._browser_hint.setText(self._t('browsers.hint',
            'Use 1–4 browsers for KROSS collection and Pimbo uploads. Pimbo scanning uses the connected browser; each bicycle’s variants stay together. Extra upload browsers use your saved sign-in. Stop finishes active products, then closes extra windows.'))
        self._title.setText(self._tr("kross.title"))
        self._subtitle.setText(self._tr("kross.subtitle"))
        self._storage_title.setText(self._tr("kross.storage.title"))
        self._storage_hint.setText(self._tr("kross.storage.hint"))
        self._output_label.setText(self._tr("kross.output.label"))
        self._output_input.setPlaceholderText(self._tr("kross.output.placeholder"))
        self._browse_output_button.setText(self._tr("kross.output.browse"))
        self._load_local_button.setText(self._tr("kross.local.load"))
        self._filters_title.setText(self._tr("kross.filters.title"))
        self._refresh_filters_button.setText(self._tr("kross.filters.refresh"))
        self._status_label.setText(self._tr("orbea.filters.status"))
        self._family_label.setText(self._tr("orbea.filters.family"))
        self._category_label.setText(self._tr("orbea.filters.category"))
        self._source_label.setText(self._tr("orbea.filters.source"))
        self._locale_label.setText(self._tr("orbea.filters.locale"))
        self._sort_label.setText(self._tr("orbea.filters.sort"))
        self._stock_label.setText(self._tr("orbea.filters.stock"))
        self._bucket_label.setText(self._tr("orbea.filters.completeness"))
        self._collection_title.setText(self._tr("kross.collection.title"))
        self._collection_hint.setText(self._tr("kross.collection.hint"))
        self._manual_skus_label.setText(self._tr("kross.manual.label"))
        self._manual_skus_input.setPlaceholderText(self._tr("kross.skus.placeholder"))
        for stage, checkbox in self._collection_checks.items():
            checkbox.setText(self._tr(f"kross.collect.{stage}"))
        self._collect_button.setText(self._tr("kross.collection.start"))
        self._collect_skus_button.setText(self._tr("kross.manual.start"))
        self._load_pasted_local_button.setText(
            self._tr("kross.manual.load_local")
        )
        self._stop_button.setText(self._tr("kross.stop"))
        self._results_title.setText(self._tr("kross.results.title"))
        self._results_hint.setText(self._tr("kross.results.hint"))
        self._open_kross_button.setText(self._tr("kross.results.open_kross"))
        self._open_pimbo_button.setText(self._tr("kross.results.open_pimbo"))
        self._table.setHorizontalHeaderLabels([
            self._tr("kross.col.select"), self._tr("kross.col.pimbo"), self._tr("kross.col.variants"),
            self._tr("kross.col.sku"), self._tr("kross.col.product"), self._tr("kross.col.local_folder"),
            self._tr("kross.col.status"),
        ])
        self._upload_title.setText(self._tr("kross.upload.title"))
        self._upload_hint.setText(self._tr("kross.upload.hint"))
        self._stages_label.setText(self._tr("kross.stages.label"))
        self._description_diff_button.setText(self._tr("kross.description.view_diff"))
        self._select_all_stages_button.setText(self._tr("layout.all"))
        self._clear_stages_button.setText(self._tr("layout.clear"))
        self._stages_hint.setText(self._tr("kross.stages.hint"))
        for stage, checkbox in self._stage_checks.items():
            checkbox.setText(self._tr(f"kross.stage.{stage}"))
        self._stage_checks['specifications_prefill'].setToolTip(self._t('stage.prefill_hint',
            'Updates model, colour, paint finish, wheel size and available frame sizes. Existing component specifications are preserved.'))
        self._stage_checks['size_tables'].setToolTip(self._t('stage.size_hint', 'Uploads the SIZE/HEIGHT crop to PIMBO Size tables.'))
        self._stage_checks['geometry'].setToolTip(self._t('stage.geometry_hint', 'Uploads the complete dimensions table to PIMBO Geometry.'))
        self._upload_button.setText(self._tr("kross.upload.start"))
        self._repair_tables_button.setText(self._t('tables.repair_all', 'Repair all downloaded tables'))
        self._repair_tables_button.setToolTip(self._t('tables.repair_all_hint',
            'Redownload and verify tables for every local KROSS package, then replace Size Tables and Geometry in PIMBO. Other stages are not run.'))
        self._export_upload_button.setText(self._tr("kross.upload.export_results"))
        self._log_title.setText(self._tr("kross.log.title"))
        self._products_toolbar.retranslate_ui()
        self._products_toolbar.populate_models(self._model_name(match) for match in self._matches.values())
        self._log_panel.retranslate_ui()
        self._open_report_button.setText(self._t('run.open_report', 'Open run report'))
        self._open_output_button.setText(self._t('products.open_folder', 'Open folder'))
        self._progress_label.setWordWrap(True)
        self._update_run_status()
        if not self._filter_state_label.text():
            self._filter_state_label.setText(self._tr("kross.filters.defaults"))
        if not self._progress_label.text():
            self._progress_label.setText(self._tr("kross.ready"))
        self._update_action_state()

    def on_activated(self) -> None:
        self._closing = False
        self._auto_refresh_filters()

    def shutdown(self, wait_ms: int = 5000) -> bool:
        self._closing = True
        self._run_timer.stop()
        if self._report_controller.dialog is not None:
            self._report_controller.dialog.hide()
        workers = (self._filter_worker, self._collection_worker, self._upload_worker)
        for worker in workers:
            if worker is not None and hasattr(worker, "request_stop"):
                worker.request_stop()
        for worker in workers:
            if worker is not None and worker.isRunning() and not worker.wait(max(0, int(wait_ms))):
                return False
        self._release_browser()
        return True
