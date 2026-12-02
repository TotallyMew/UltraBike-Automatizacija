"""Factor collection and selectable Pimbo copies from Excel or manual groups."""
from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from PySide6.QtCore import QThread, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QAbstractItemView, QFileDialog, QGridLayout, QHBoxLayout, QHeaderView, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget
from qfluentwidgets import BodyLabel, CaptionLabel, CardWidget, CheckBox, ComboBox, FluentIcon, InfoBar, LineEdit, PlainTextEdit, PrimaryPushButton, ProgressBar, PushButton, ScrollArea, TitleLabel, qconfig

from GUI_Qt.components.dialogs import DestructiveActionDialog
from GUI_Qt.kross.workers import KrossUploadWorker
from GUI_Qt.factor.shared_data import FactorSharedDataPanel
from GUI_Qt.factor.product_photos import FactorPhotoPanel
from GUI_Qt.styles.screen_theme import CARD_MARGINS, PAGE_MARGINS, PAGE_SPACING, apply_screen_theme
from GUI_Qt.styles.theme_config import RADII
from GUI_Qt.widgets import enable_table_copy
from GUI_Qt.widgets.EmptyStateWidget import TableEmptyStack
from GUI_Qt.widgets.ResponsiveWidget import ResponsiveWidget
from GUI_Qt.widgets.workspace import WorkspaceColumns, WorkspaceTabBar, grouped_stages
from tools.factor_automation.workbook import load_workbook, write_template
from tools.factor_automation.examples import one_example_rows
from tools.factor_automation.service import COLLECTION_STAGES, METADATA, FactorCollectionService, FactorUploadService, FactorUploadResult, FactorWorkflowOptions
from tools.factor_automation.model_copy import (FactorCopyOptions, FactorModelCopyService, export_copy_results,
    manual_group_definitions, save_manual_group, delete_manual_group, set_manual_group_options)


class FactorJob(QThread):
    progress_changed = Signal(str)
    succeeded = Signal(object)
    failed = Signal(str)
    item_finished = Signal(object)

    def __init__(self, operation):
        super().__init__()
        self.operation = operation

    def request_stop(self):
        self.requestInterruption()

    def is_cancelled(self):
        return self.isInterruptionRequested()

    def run(self):
        try:
            self.succeeded.emit(self.operation(self))
        except Exception as error:
            self.failed.emit(str(error))


class FactorUploadWorker(KrossUploadWorker):
    options_type = FactorWorkflowOptions
    result_type = FactorUploadResult


class FactorScreen(ResponsiveWidget):
    def __init__(self, main_window, *, collection_factory=FactorCollectionService, upload_factory=FactorUploadService, copy_factory=FactorModelCopyService):
        super().__init__(main_window)
        self.main = main_window
        self._t = self.main.i18n.tr
        self.collection_factory, self.upload_factory, self.copy_factory = collection_factory, upload_factory, copy_factory
        self.rows, self.groups = [], []
        self.workbook = None
        self.manual_copy_path = None
        self._editing_manual_id = None
        self._copy_results_data = []
        self._copy_group_labels = {}
        self._group_table_source = None
        self._worker = None
        self._owns_browser_lease = False
        self._navigation_was_enabled = None
        self._labels = []
        self._actions = []
        self.setObjectName("FactorScreen")
        self._build_ui()
        settings = getattr(self.main, "settings", None)
        if settings:
            self.output.setText(settings.get("factor_output_root", ""))
            saved_groups = settings.get("factor_manual_copy_groups", "")
            self.manual_copy_path = Path(saved_groups) if saved_groups else None
        self.retranslate_ui()
        self._load_groups()
        qconfig.themeChangedFinished.connect(self._theme)

    def _tf(self, key, fallback):
        value = self._t(key)
        return fallback if value == key else value

    def _text(self, widget, key):
        self._labels.append((widget, key))
        widget.setText(self._t(key))
        return widget

    def _button(self, key, callback, layout, primary=False):
        button = self._text(PrimaryPushButton() if primary else PushButton(), key)
        button.clicked.connect(callback)
        layout.addWidget(button)
        self._actions.append(button)
        return button

    def _card(self, key, parent_layout=None):
        card = CardWidget()
        card.setBorderRadius(RADII["md"])
        layout = QVBoxLayout(card)
        layout.setContentsMargins(*CARD_MARGINS)
        layout.setSpacing(10)
        layout.addWidget(self._text(BodyLabel(), key))
        (parent_layout if parent_layout is not None else self._layout).addWidget(card)
        return layout

    def _hint(self, key, layout):
        label = self._text(CaptionLabel(), key)
        label.setWordWrap(True)
        layout.addWidget(label)

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(*PAGE_MARGINS)
        root.setSpacing(PAGE_SPACING)
        self.scroll = ScrollArea()
        self.scroll.setWidgetResizable(True)
        root.addWidget(self.scroll)
        self.container = QWidget()
        self._layout = QVBoxLayout(self.container)
        self._layout.setSpacing(14)
        self.scroll.setWidget(self.container)
        self._layout.addWidget(self._text(TitleLabel(), "nav.factor"))
        self._hint("factor.subtitle", self._layout)
        self.workflow_tabs = WorkspaceTabBar()
        self.workflow_tabs.addTab("")
        self.workflow_tabs.addTab("")
        self.workflow_tabs.addTab("")
        self.workflow_tabs.addTab("")
        self._layout.addWidget(self.workflow_tabs)

        self._workspace = WorkspaceColumns(sidebar_width=360)
        self._layout.addWidget(self._workspace)

        source = self._card("factor.input", self._workspace.main_layout)
        buttons = QHBoxLayout()
        self._button("factor.import", self._choose_workbook, buttons, True)
        self._button("factor.template", self._template, buttons)
        source.addLayout(buttons)
        self.file_label = CaptionLabel()
        self.file_label.setWordWrap(True)
        source.addWidget(self.file_label)
        self._hint("factor.excel_hint", source)
        paths = QHBoxLayout()
        self.output = LineEdit()
        paths.addWidget(self.output, 1)
        self._button("factor.output", self._choose_output, paths)
        self._button("factor.open_output", self._open_output, paths)
        source.addLayout(paths)
        self.output.editingFinished.connect(self._refresh)

        products = self._card("factor.products", self._workspace.main_layout)
        buttons = QHBoxLayout()
        self._button("common.select_all", lambda: self._select(True), buttons)
        self._button("factor.select_none", lambda: self._select(False), buttons)
        self._button("factor.preview", self._preview, buttons)
        products.addLayout(buttons)
        self.table = QTableWidget(0, 7)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setMinimumHeight(340)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        for column, width in ((0, 48), (1, 125), (3, 170), (4, 115), (5, 200), (6, 145)):
            self.table.setColumnWidth(column, width)
        self.table.horizontalHeader().setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        self.table.setSortingEnabled(True)
        enable_table_copy(self.table)
        self.table_stack = TableEmptyStack(
            self.table,
            icon=FluentIcon.DOCUMENT,
            action_text=self._t("factor.import"),
            on_action=self._choose_workbook,
        )
        self.table_stack.setMinimumHeight(340)
        self._actions.append(self.table_stack.empty_state.action_button)
        products.addWidget(self.table_stack)

        collect = self._card("factor.collect_title", self._workspace.side_layout)
        choices = QHBoxLayout()
        self.collection_checks = {}
        for stage in COLLECTION_STAGES:
            check = self._text(CheckBox(), "factor.collect." + stage)
            check.setChecked(True)
            choices.addWidget(check)
            self.collection_checks[stage] = check
        collect.addLayout(choices)
        self.force = self._text(CheckBox(), "factor.refresh")
        collect.addWidget(self.force)
        self._hint("factor.collection_hint", collect)
        self._button("factor.collect", self._collect, collect, True)

        upload = self._card("factor.upload_title", self._workspace.side_layout)
        self._hint("factor.upload_hint", upload)
        self.upload_checks = {}
        for stage in FactorWorkflowOptions.STAGES:
            if stage == "size_tables":
                continue
            check = CheckBox()
            key = "factor.stage." + stage if stage in {"brand", "description_source"} else "kross.stage." + stage
            self._text(check, key)
            check.setChecked(True)
            self.upload_checks[stage] = check
        upload.addWidget(grouped_stages(self.main, self.upload_checks))
        self._button("factor.upload", self._upload, upload, True)

        copy = self._card("factor.copy_title", self._workspace.main_layout)
        self._hint("factor.copy_hint", copy)
        self.copy_mode = ComboBox()
        copy.addWidget(self.copy_mode)
        self.copy_mode.currentIndexChanged.connect(self._copy_mode_changed)
        self._hint("factor.copy.groups_hint", copy)
        buttons = QHBoxLayout()
        self._button("common.select_all", lambda: self._select_copy_groups(True), buttons)
        self._button("factor.select_none", lambda: self._select_copy_groups(False), buttons)
        copy.addLayout(buttons)
        self.group_table = QTableWidget(0, 6)
        self.group_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.group_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.group_table.setMinimumHeight(220)
        self.group_table.setWordWrap(False)
        self.group_table.verticalHeader().hide()
        self.group_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for column, width in ((0, 48), (2, 190), (3, 80), (4, 220), (5, 245)):
            self.group_table.setColumnWidth(column, width)
        self.group_table.itemChanged.connect(self._copy_selection_changed)
        self.group_table.cellClicked.connect(self._edit_copy_group)
        enable_table_copy(self.group_table)
        self.group_table_stack = TableEmptyStack(
            self.group_table,
            icon=FluentIcon.COPY,
        )
        self.group_table_stack.setMinimumHeight(220)
        copy.addWidget(self.group_table_stack)
        self.group_selection = CaptionLabel()
        copy.addWidget(self.group_selection)
        self._hint("factor.copy.edit_group", copy)
        self.group_combo = ComboBox()
        self.source_combo = ComboBox()
        copy.addWidget(self.group_combo)
        copy.addWidget(self.source_combo)
        self.group_combo.currentIndexChanged.connect(self._group_changed)
        self.manual_editor = QWidget()
        manual = QVBoxLayout(self.manual_editor)
        manual.setContentsMargins(0, 0, 0, 0)
        self.group_name = LineEdit()
        self.source_code = LineEdit()
        self.target_codes = PlainTextEdit()
        self.target_codes.setFixedHeight(110)
        for widget, key in ((self.group_name, "factor.copy.group_name"), (self.source_code, "factor.copy.source_code"),
                            (self.target_codes, "factor.copy.target_codes")):
            manual.addWidget(self._text(CaptionLabel(), key))
            manual.addWidget(widget)
        buttons = QHBoxLayout()
        self._button("factor.copy.new_group", self._new_group, buttons)
        self._button("factor.copy.save_group", self._save_group, buttons)
        self._button("factor.copy.delete_group", self._delete_group, buttons)
        manual.addLayout(buttons)
        copy.addWidget(self.manual_editor)
        self.copy_file_label = CaptionLabel()
        self.copy_file_label.setWordWrap(True)
        copy.addWidget(self.copy_file_label)
        self._hint("factor.copy.fields_hint", copy)
        self.copy_checks = {}
        choices = QGridLayout()
        defaults = FactorCopyOptions()
        for i, name in enumerate(FactorCopyOptions.__dataclass_fields__):
            check = self._text(CheckBox(), "factor.copy.field." + name)
            check.setChecked(getattr(defaults, name))
            choices.addWidget(check, i // 2, i % 2)
            self.copy_checks[name] = check
        copy.addLayout(choices)
        self.apply_copy_fields = self._button("factor.copy.apply_fields", self._apply_copy_fields, copy)
        buttons = QHBoxLayout()
        self.choose_source_button = self._button("factor.source", self._choose_source, buttons)
        self._button("factor.read_source", self._read_source, buttons)
        self._button("factor.copy", self._copy, buttons, True)
        copy.addLayout(buttons)
        self.copy_status = CaptionLabel()
        self.copy_status.setWordWrap(True)
        copy.addWidget(self.copy_status)
        self._button("factor.copy_results", self._copy_results, copy)
        self._collection_cards = [layout.parentWidget() for layout in (source, products, collect, upload)]
        self._copy_card = copy.parentWidget()
        self.shared = FactorSharedDataPanel(self.main, self._start, FactorJob, self._shared_targets)
        self.shared.failed.connect(self._error)
        self._workspace.main_layout.addWidget(self.shared)
        self.photos = FactorPhotoPanel(self.main, self._start, FactorJob)
        self.photos.failed.connect(self._error)
        self._workspace.main_layout.addWidget(self.photos)

        activity = self._card("kross.log.title", self._workspace.main_layout)
        self.status = CaptionLabel()
        self.status.setWordWrap(True)
        activity.addWidget(self.status)
        self.progress_bar = ProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        activity.addWidget(self.progress_bar)
        self.log = PlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(1500)
        self.log.setFixedHeight(150)
        activity.addWidget(self.log)
        self.stop_button = self._text(PushButton(), "factor.stop")
        self.stop_button.clicked.connect(self._stop)
        self.stop_button.setEnabled(False)
        activity.addWidget(self.stop_button)
        self._workspace.main_layout.addStretch(1)
        self._workspace.side_layout.addStretch(1)
        self.workflow_tabs.currentChanged.connect(self._workflow_changed)
        self._workflow_changed()
        self._layout.addStretch(1)
        self._theme()

    def _theme(self):
        apply_screen_theme(self, "FactorScreen", scroll=self.scroll, content=self.container)

    def retranslate_ui(self):
        for widget, key in self._labels:
            widget.setText(self._t(key))
        self.table.setHorizontalHeaderLabels([self._t("factor.column." + key) for key in ("use", "sku", "name", "build", "colour", "collection", "upload")])
        self.group_table.setHorizontalHeaderLabels([self._t(key) for key in (
            "factor.column.use", "factor.copy.group_column", "factor.copy.source_column",
            "factor.copy.targets_column", "factor.copy.status_column", "factor.copy.fields_column")])
        self.output.setPlaceholderText(self._t("factor.output"))
        self.workflow_tabs.setTabText(0, self._t("factor.workflow.collect"))
        self.workflow_tabs.setTabText(1, self._t("factor.workflow.copy"))
        self.workflow_tabs.setTabText(2, self._t("factor.shared.title"))
        self.shared.retranslate_ui()
        self.workflow_tabs.setTabText(3, self._t("factor.photos.title"))
        self.photos.retranslate_ui()
        mode = max(0, self.copy_mode.currentIndex())
        self.copy_mode.blockSignals(True)
        self.copy_mode.clear()
        self.copy_mode.addItems([self._t("factor.copy.manual_mode"), self._t("factor.copy.excel_mode")])
        self.copy_mode.setCurrentIndex(mode)
        self.copy_mode.blockSignals(False)
        self.manual_editor.setVisible(mode == 0)
        self.table_stack.empty_state.set_content(
            self._tf("factor.products.empty_title", "No products loaded yet"),
            self._tf("factor.products.empty_desc", self._t("factor.excel_hint")),
            action_text=self._t("factor.import"),
            on_action=self._choose_workbook,
        )
        self.table_stack.set_empty(self.table.rowCount() == 0)
        self.group_table_stack.empty_state.set_content(
            self._tf("factor.copy.empty_title", "No copy groups yet"),
            self._tf("factor.copy.empty_desc", self._t("factor.group_required")),
        )
        self._refresh_copy_groups()
        self._refresh_copy_status()

    def _error(self, text):
        self._log(text)
        InfoBar.error(self._t("nav.factor"), str(text), parent=self, duration=10000)

    def _log(self, message):
        self.status.setText(str(message))
        self.log.appendPlainText(str(message))

    def _choose_workbook(self):
        path, _ = QFileDialog.getOpenFileName(self, self._t("factor.import"), "", "Excel (*.xlsx)")
        if path:
            self.import_workbook(path)

    def import_workbook(self, path):
        try:
            rows = load_workbook(path)
            self.rows, self.workbook = rows, Path(path).resolve()
            self.table.setRowCount(0)
            self.file_label.setText(str(self.workbook))
            if not self.output.text().strip():
                self.output.setText(str(self.workbook.parent / (self.workbook.stem + "_factor")))
            self._refresh()
            self.copy_mode.setCurrentIndex(1)
            self._load_groups()
        except Exception as error:
            self._error(str(error))

    def _template(self):
        path, _ = QFileDialog.getSaveFileName(self, self._t("factor.template"), "Factor-ONE.xlsx", "Excel (*.xlsx)")
        if path:
            try:
                write_template(path, one_example_rows())
                QDesktopServices.openUrl(QUrl.fromLocalFile(path))
            except Exception as error:
                self._error(str(error))

    def _choose_output(self):
        path = QFileDialog.getExistingDirectory(self, self._t("factor.output"), self.output.text())
        if path:
            self.output.setText(path)
            self._refresh()

    def _output_root(self):
        if not self.output.text().strip():
            raise ValueError(self._t("factor.output_required"))
        return Path(self.output.text().strip()).resolve()

    def _open_output(self):
        try:
            path = self._output_root()
            path.mkdir(parents=True, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        except Exception as error:
            self._error(str(error))

    def _refresh(self):
        selected = {self.table.item(i, 1).text() for i in range(self.table.rowCount()) if self.table.item(i, 0).checkState() == Qt.CheckState.Checked}
        first = not self.table.rowCount()
        was_sorting = self.table.isSortingEnabled()
        self.table.setSortingEnabled(False)
        try:
            self.table.setRowCount(len(self.rows))
            root = Path(self.output.text()).resolve() if self.output.text().strip() else None
            for i, row in enumerate(self.rows):
                check = QTableWidgetItem()
                check.setData(Qt.ItemDataRole.UserRole, row)
                check.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
                check.setCheckState(Qt.CheckState.Checked if first or row.sku in selected else Qt.CheckState.Unchecked)
                self.table.setItem(i, 0, check)
                collection, uploaded = "—", "—"
                if root:
                    folder = FactorCollectionService.package_path(row, root)
                    try:
                        data = json.loads((folder / METADATA).read_text(encoding="utf-8"))
                        collection = ", ".join(stage + ": " + info.get("status", "pending") for stage, info in data.get("stages", {}).items())
                    except (OSError, ValueError):
                        pass
                    try:
                        data = json.loads((folder / "factor-upload-result.json").read_text(encoding="utf-8"))
                        uploaded = data["preparation"]["status"]
                    except (OSError, ValueError, KeyError):
                        pass
                parsed = row.parsed
                build_label = " · ".join(value for value in (parsed.package, parsed.groupset, parsed.wheels) if value)
                for column, text in enumerate((row.sku, row.name, build_label, parsed.colour, collection, uploaded), 1):
                    item = QTableWidgetItem(text)
                    item.setToolTip(text)
                    self.table.setItem(i, column, item)
        finally:
            if was_sorting:
                self.table.horizontalHeader().setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
                self.table.setSortingEnabled(True)
        self.table_stack.set_empty(self.table.rowCount() == 0)
        settings = getattr(self.main, "settings", None)
        if settings:
            settings.set("factor_output_root", self.output.text())

    def _select(self, checked):
        for i in range(self.table.rowCount()):
            self.table.item(i, 0).setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)

    def _selected(self):
        rows = []
        for i in range(self.table.rowCount()):
            item = self.table.item(i, 0)
            if item is not None and item.checkState() == Qt.CheckState.Checked:
                row = item.data(Qt.ItemDataRole.UserRole)
                if row is not None:
                    rows.append(row)
        if not rows:
            raise ValueError(self._t("factor.select_required"))
        return rows

    def _preview(self):
        index = self.table.currentRow()
        if index >= 0:
            try:
                item = self.table.item(index, 0)
                row = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
                if row is None:
                    row = self.rows[index]
                folder = FactorCollectionService.package_path(row, self._output_root())
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)) if folder.is_dir() else QUrl(row.url))
            except Exception as error:
                self._error(str(error))

    def _collect(self):
        try:
            rows, root = self._selected(), self._output_root()
            stages = [key for key, check in self.collection_checks.items() if check.isChecked()]
            if not stages:
                raise ValueError(self._t("factor.stages_required"))
            force = self.force.isChecked()
            self._start(FactorJob(lambda job: self.collection_factory().collect(rows, root, stages=stages, force=force,
                stopped=job.isInterruptionRequested, progress=job.progress_changed.emit)))
        except Exception as error:
            self._error(str(error))

    def _upload(self):
        try:
            matches = []
            for row in self._selected():
                match, _ = FactorUploadService._read_package(FactorCollectionService.package_path(row, self._output_root()))
                matches.append(match)
            options = FactorWorkflowOptions.only(*(key for key, check in self.upload_checks.items() if check.isChecked()))
            if not options.any_selected:
                raise ValueError(self._t("factor.stages_required"))
            if len(matches) > 1 and not options.allows_multiple_products:
                raise ValueError(self._t("kross.stages.multi_requires_save"))
            worker = FactorUploadWorker(lambda: self.upload_factory(self.main.driver), matches, self._output_root(), options)
            worker.item_finished.connect(lambda result: self._log(f"{result.match.sku}: {result.preparation.status.value}" + (" · " + result.preparation.error if result.preparation.error else "")))
            self._start(worker, browser=True)
        except Exception as error:
            self._error(str(error))

    def _load_groups(self):
        path = self._copy_path()
        manual = self.copy_mode.currentIndex() == 0
        self.manual_editor.setVisible(manual)
        self.source_combo.setVisible(not manual)
        self.choose_source_button.setVisible(not manual)
        self.apply_copy_fields.setVisible(manual)
        self.copy_file_label.setText(str(path) if path else "")
        if not path or not path.is_file():
            self._editing_manual_id = None
            self.groups = []
            self._copy_results_data = []
            self._copy_group_labels = {}
            self.group_combo.clear()
            self.source_combo.clear()
            self._refresh_copy_groups()
            self.copy_status.setText(self._t("factor.group_required"))
            return
        try:
            checkpoint = FactorModelCopyService.checkpoint_path(path)
            state = FactorModelCopyService.load_checkpoint(path, allow_scope_change=True) if checkpoint.is_file() else None
            self.groups = state.groups if state else FactorModelCopyService.load_workbook(path)
            self._copy_results_data = state.results if state else []
            definitions = {item["id"]: item for item in manual_group_definitions(path)} if path.suffix == ".json" else {}
            copy_rows = {} if definitions or path.suffix == ".json" else {row.sku: row for row in load_workbook(path)}
            previous = self.group_combo.currentData()
            self.group_combo.blockSignals(True)
            self.group_combo.clear()
            self._copy_group_labels = {}
            for group in self.groups:
                if group.has_multiple_bikes:
                    if definitions:
                        parts = [definitions[group.ttcc]["name"], group.source_sku]
                    else:
                        row = copy_rows[group.rows[0].sku]
                        parsed = row.parsed
                        parts = [parsed.model, parsed.package, parsed.groupset, parsed.wheels]
                        parts.extend(f"{key}: {getattr(row, key)}" for key in ("size", "tyres", "crank", "cockpit", "seatpost") if getattr(row, key))
                    label = " · ".join(value for value in parts if value) + f" · {len(group.rows)}"
                    self._copy_group_labels[group.ttcc] = definitions[group.ttcc]["name"] if definitions else " · ".join(value for value in parts if value)
                    self.group_combo.addItem(label, userData=group.ttcc)
            index = self.group_combo.findData(previous)
            self.group_combo.setCurrentIndex(max(0, index))
            self.group_combo.blockSignals(False)
            self._refresh_copy_groups()
            self._group_changed()
        except Exception as error:
            self._error(str(error))

    def _group(self):
        group = next((group for group in self.groups if group.ttcc == self.group_combo.currentData()), None)
        if group is None:
            raise ValueError(self._t("factor.group_required"))
        return group

    def _selected_copy_group_ids(self):
        return [self.group_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
                for row in range(self.group_table.rowCount())
                if self.group_table.item(row, 0).checkState() == Qt.CheckState.Checked]

    def _refresh_copy_groups(self):
        source = self._copy_path()
        same_source = source == self._group_table_source
        known = {self.group_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
                 for row in range(self.group_table.rowCount())} if same_source else set()
        selected = set(self._selected_copy_group_ids()) if same_source else set()
        self._group_table_source = source
        self.group_table.blockSignals(True)
        self.group_table.setRowCount(self.group_combo.count())
        lookup = {group.ttcc: group for group in self.groups}
        definitions = {item["id"]: item for item in manual_group_definitions(source)} if source and source.is_file() and source.suffix == ".json" else {}
        for row in range(self.group_combo.count()):
            key = self.group_combo.itemData(row)
            group = lookup[key]
            eligible = bool(group.source_sku and group.targets and not group.workbook_error)
            check = QTableWidgetItem()
            check.setData(Qt.ItemDataRole.UserRole, key)
            check.setFlags((Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable) if eligible else Qt.ItemFlag.NoItemFlags)
            check.setCheckState(Qt.CheckState.Checked if eligible and (key in selected or key not in known) else Qt.CheckState.Unchecked)
            self.group_table.setItem(row, 0, check)
            status = self._t("orbea.model_copy.status." + group.status) if group.status in {
                "ready", "pending", "unmarked", "no_targets", "error", "source_changed"} else group.status.replace("_", " ")
            results = [item for item in self._copy_results_data if item.ttcc == key]
            if results:
                status += " · " + self._t("factor.copy.summary").format(saved=sum(item.status == "saved" for item in results),
                    total=len(group.targets), failed=sum(item.status == "failed" for item in results))
            label = self._copy_group_labels.get(key, self.group_combo.itemText(row))
            for column, text in enumerate((label, group.source_sku, str(len(group.targets)), status), 1):
                item = QTableWidgetItem(text)
                item.setToolTip(group.error or text)
                self.group_table.setItem(row, column, item)
            options = FactorCopyOptions.from_dict(definitions[key].get("options", {})) if definitions else FactorCopyOptions(
                **{name: check.isChecked() for name, check in self.copy_checks.items()})
            fields = ", ".join(self._t("factor.copy.field." + name) for name, enabled in asdict(options).items()
                if enabled and name != "categories" and (name != "translations" or options.names or options.descriptions))
            text = self._t("factor.copy.fields_summary").format(categories="✓" if options.categories else "—", fields=fields).removesuffix(" · ")
            item = QTableWidgetItem(text)
            item.setToolTip(text)
            self.group_table.setItem(row, 5, item)
        self.group_table.blockSignals(False)
        self.group_table_stack.set_empty(self.group_table.rowCount() == 0)
        self._copy_selection_changed()

    def _select_copy_groups(self, checked):
        self.group_table.blockSignals(True)
        for row in range(self.group_table.rowCount()):
            item = self.group_table.item(row, 0)
            if item.flags() & Qt.ItemFlag.ItemIsEnabled:
                item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        self.group_table.blockSignals(False)
        self._copy_selection_changed()

    def _copy_selection_changed(self, *_):
        selected = set(self._selected_copy_group_ids())
        targets = sum(len(group.targets) for group in self.groups if group.ttcc in selected)
        self.group_selection.setText(self._t("factor.copy.selection").format(groups=len(selected), targets=targets))

    def _edit_copy_group(self, row, column):
        if column:
            key = self.group_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
            self.group_combo.setCurrentIndex(self.group_combo.findData(key))

    def _refresh_copy_status(self):
        try:
            group = self._group()
        except ValueError:
            self.copy_status.setText(self._t("factor.group_required"))
            return
        results = [item for item in self._copy_results_data if item.ttcc == group.ttcc]
        summary = self._t("factor.copy.summary").format(saved=sum(item.status == "saved" for item in results),
            total=len(group.targets), failed=sum(item.status == "failed" for item in results))
        status = self._t("orbea.model_copy.status." + group.status) if group.status in {
            "ready", "pending", "unmarked", "no_targets", "error", "source_changed"} else group.status.replace("_", " ")
        self.copy_status.setText(status + (" · " + group.error if group.error else "") + " · " + summary
            + ("\n" + group.template.title if group.template else ""))

    def _group_changed(self, *_):
        self.source_combo.clear()
        try:
            group = self._group()
        except ValueError:
            self.copy_status.setText(self._t("factor.group_required"))
            return
        for row in group.rows:
            self.source_combo.addItem(row.sku + (" · " + row.title if row.title else ""), userData=row.sku)
        self.source_combo.setCurrentIndex(max(0, self.source_combo.findData(group.source_sku)))
        self._refresh_copy_status()
        options = group.template.options if group.template else None
        if self.copy_mode.currentIndex() == 0:
            self._editing_manual_id = group.ttcc
            definition = next(item for item in manual_group_definitions(self._copy_path()) if item["id"] == group.ttcc)
            self.group_name.setText(definition["name"])
            self.source_code.setText(group.source_sku)
            self.target_codes.setPlainText("\n".join(row.sku for row in group.targets))
            options = definition.get("options", {})
        if options is not None:
            values = FactorCopyOptions.from_dict(options)
            for name, check in self.copy_checks.items():
                check.setChecked(getattr(values, name))

    def _copy_path(self):
        return self.manual_copy_path if self.copy_mode.currentIndex() == 0 else self.workbook

    def _workflow_changed(self, *_):
        mode = self.workflow_tabs.currentIndex()
        for card in self._collection_cards:
            card.setVisible(mode == 0)
        self._workspace.sidebar.setVisible(mode == 0)
        self._copy_card.setVisible(mode == 1)
        self.shared.setVisible(mode == 2)
        self.photos.setVisible(mode == 3)

    def _shared_targets(self):
        selected = set(self._selected_copy_group_ids())
        return [row.sku for group in self.groups if group.ttcc in selected for row in group.targets]

    def _copy_mode_changed(self, *_):
        self._load_groups()

    def _new_group(self):
        self._editing_manual_id = None
        self.group_combo.setCurrentIndex(-1)
        self.source_combo.clear()
        self.group_name.clear()
        self.source_code.clear()
        self.target_codes.clear()
        self.source_code.setFocus()

    def _copy_options(self):
        options = FactorCopyOptions(**{name: check.isChecked() for name, check in self.copy_checks.items()})
        if not options.any_selected:
            raise ValueError(self._t("factor.stages_required"))
        return options

    def _apply_copy_fields(self):
        try:
            keys, options = self._selected_copy_group_ids(), self._copy_options()
            if not keys:
                raise ValueError(self._t("factor.copy.select_required"))
            # Applying fields does not discard unfinished edits to group SKUs.
            draft = (self._editing_manual_id, self.group_name.text(), self.source_code.text(), self.target_codes.toPlainText())
            changed = set_manual_group_options(self._copy_path(), keys, options)
            self._load_groups()
            if self._editing_manual_id != draft[0]:
                self._new_group()
            self.group_name.setText(draft[1])
            self.source_code.setText(draft[2])
            self.target_codes.setPlainText(draft[3])
            for name, enabled in asdict(options).items():
                self.copy_checks[name].setChecked(enabled)
            self._log(self._t("factor.copy.applied_fields").format(count=changed) if changed else self._t("factor.copy.fields_unchanged"))
        except Exception as error:
            self._error(str(error))

    def _save_group(self):
        try:
            if self.manual_copy_path is None:
                if self.output.text().strip():
                    root = Path(self.output.text()).expanduser().resolve()
                else:
                    from Utilities.AppPaths import get_data_dir
                    root = get_data_dir() / "factor-copy"
                self.manual_copy_path = root / "factor-copy-groups.json"
            key = save_manual_group(self.manual_copy_path, self.group_name.text(), self.source_code.text(),
                self.target_codes.toPlainText(), group_id=self._editing_manual_id, options=self._copy_options())
            settings = getattr(self.main, "settings", None)
            if settings:
                settings.set("factor_manual_copy_groups", str(self.manual_copy_path))
            self._load_groups()
            self.group_combo.setCurrentIndex(self.group_combo.findData(key))
            self._group_changed()
            return key
        except Exception as error:
            self._error(str(error))
            return None

    def _delete_group(self, _checked=False, *, confirmed: bool = False):
        try:
            group = self._group()
            if not confirmed:
                label = self._copy_group_labels.get(group.ttcc, group.source_sku or group.ttcc)
                template = self._tf(
                    "factor.copy.delete_confirm_message",
                    "Delete copy group '{name}'? This action cannot be undone.",
                )
                if not DestructiveActionDialog.ask(
                    title=self._tf("factor.copy.delete_confirm_title", self._t("factor.copy.delete_group")),
                    message=template.format(name=label),
                    action_text=self._t("confirm.delete.action"),
                    parent=self,
                    tr_func=self._t,
                ):
                    return
            delete_manual_group(self._copy_path(), group.ttcc)
            self._load_groups()
            if not self.groups:
                self._new_group()
        except Exception as error:
            self._error(str(error))

    def _choose_source(self):
        try:
            group = self._group()
            FactorModelCopyService.select_source(self._copy_path(), group.ttcc, self.source_combo.currentData())
            self._load_groups()
        except Exception as error:
            self._error(str(error))

    def _read_source(self):
        self._copy_job(read=True)

    def _copy(self):
        self._copy_job(read=False)

    def _copy_job(self, *, read):
        try:
            manual = self.copy_mode.currentIndex() == 0
            if manual:
                if (self._editing_manual_id or self.source_code.text().strip() or self.target_codes.toPlainText().strip()
                        or self.group_name.text().strip()) and not self._save_group():
                    return
            else:
                group = self._group()
                if group.ttcc in self._selected_copy_group_ids() and self.source_combo.currentData() != group.source_sku:
                    FactorModelCopyService.select_source(self._copy_path(), group.ttcc, self.source_combo.currentData())
                    self._load_groups()
            keys = set(self._selected_copy_group_ids())
            if not keys:
                raise ValueError(self._t("factor.copy.select_required"))
            groups = [group for group in self.groups if group.ttcc in keys]
            if not read and any(not group.template or group.status != "ready" for group in groups):
                raise ValueError(self._t("factor.read_required"))
            workbook = self._copy_path()
            definitions = {item["id"]: item for item in manual_group_definitions(workbook)} if manual else {}
            excel_options = None if manual else self._copy_options()
            batches = []
            for group in groups:
                options = FactorCopyOptions.from_dict(definitions[group.ttcc].get("options", {})) if manual else excel_options
                if not options.any_selected:
                    raise ValueError(self._t("factor.stages_required"))
                if batches and batches[-1][0] == options:
                    batches[-1][1].append(group.ttcc)
                else:
                    batches.append((options, [group.ttcc]))
            def operation(job):
                result = None
                for options, batch_keys in batches:
                    if job.is_cancelled():
                        break
                    service = self.copy_factory(self.main.driver, options=options)
                    kwargs = dict(selected_ttcc=batch_keys, progress=job.progress_changed.emit, log=job.progress_changed.emit, cancellation=job)
                    result = service.capture_templates(workbook, **kwargs) if read else service.run(workbook, **kwargs)
                    if result.error:
                        raise ValueError(result.error)
                    for item in result.results:
                        if item.ttcc in batch_keys:
                            job.progress_changed.emit(f"{item.sku}: {item.status}" + (" · " + item.error if item.error else ""))
                return result
            self._start(FactorJob(operation), browser=True)
        except Exception as error:
            self._error(str(error))

    def _copy_results(self):
        try:
            source = self._copy_path()
            if not source or not FactorModelCopyService.checkpoint_path(source).is_file():
                raise ValueError(self._t("factor.read_required"))
            state = FactorModelCopyService.load_checkpoint(source)
            path, _ = QFileDialog.getSaveFileName(self, self._t("factor.copy_results"), "Factor-copy-results.xlsx", "Excel (*.xlsx)")
            if path:
                export_copy_results(state, path)
                QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        except Exception as error:
            self._error(str(error))

    def _start(self, worker, *, browser=False):
        if self._worker is not None:
            raise ValueError(self._t("factor.busy"))
        if browser:
            if getattr(self.main, "driver", None) is None:
                raise ValueError(self._t("kross.browser.unavailable"))
            acquire = getattr(self.main, "try_acquire_browser_lease", None)
            if callable(acquire) and not acquire(self):
                raise ValueError(self._t("kross.browser.busy"))
            self._owns_browser_lease = True
        self._worker = worker
        worker.progress_changed.connect(self._log)
        worker.failed.connect(self._error)
        worker.finished.connect(self._finished)
        for action in self._actions:
            action.setEnabled(False)
        for widget in (self.output, self.shared, self.photos, self.group_combo, self.source_combo, self.copy_mode, self.manual_editor, self.workflow_tabs,
                       *self.copy_checks.values(), *self.collection_checks.values(), *self.upload_checks.values()):
            widget.setEnabled(False)
        self.stop_button.setEnabled(True)
        self.progress_bar.setRange(0, 0)
        if hasattr(self.main, "track_worker"):
            self.main.track_worker(worker, "factor_automation", "factor")
        try:
            worker.start()
        except Exception:
            self._finished()
            raise

    def _release_browser(self):
        if self._owns_browser_lease:
            release = getattr(self.main, "release_browser_lease", None)
            if callable(release):
                release(self)
            self._owns_browser_lease = False

    def _finished(self):
        worker, self._worker = self._worker, None
        self._release_browser()
        for action in self._actions:
            action.setEnabled(True)
        for widget in (self.output, self.shared, self.photos, self.group_combo, self.source_combo, self.copy_mode, self.manual_editor, self.workflow_tabs,
                       *self.copy_checks.values(), *self.collection_checks.values(), *self.upload_checks.values()):
            widget.setEnabled(True)
        self.stop_button.setEnabled(False)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self._refresh()
        self._load_groups()
        if worker:
            worker.deleteLater()

    def _stop(self):
        if self._worker:
            self._worker.request_stop()
            self._log(self._t("factor.stopping"))

    def shutdown(self, wait_ms=5000):
        if self._worker:
            self._worker.request_stop()
            if self._worker.isRunning() and not self._worker.wait(max(0, int(wait_ms))):
                return False
        self._release_browser()
        return True
