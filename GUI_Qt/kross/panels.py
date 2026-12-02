"""Product selection and structured logs for the KROSS workspace."""
from pathlib import Path
import re

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QHBoxLayout, QVBoxLayout, QWidget
from qfluentwidgets import CaptionLabel, CheckBox, ComboBox, LineEdit, PlainTextEdit, PushButton

from GUI_Qt.orbea.flow_layout import FlowLayout
from GUI_Qt.orbea.panels import StatusSelectionButton
from GUI_Qt.widgets.EmptyStateWidget import bind_debounced_search
from tools.kross_automation.run_report import KrossRunReport
from tools.kross_automation import KrossWorkflowOptions
from tools.orbea_automation.run_report import summarize_error


PRODUCT_STATUSES = (
    ('unprocessed', 'Not uploaded yet'), ('failed', 'Failed'),
    ('saved_automatically', 'Saved'), ('ready_for_review', 'Needs Save / review'),
    ('no_changes', 'No changes needed'), ('blocked_non_draft', 'Blocked: not Draft'),
    ('warnings', 'With warnings'), ('not_ready', 'Package not ready'),
)


class KrossProductToolbar(QWidget):
    def __init__(self, screen):
        super().__init__(screen)
        self.screen = screen
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(8)
        filters = FlowLayout()
        self.search = LineEdit()
        self.search.setMinimumWidth(180)
        self.search.setClearButtonEnabled(True)
        self.model = ComboBox()
        self.model.setMinimumWidth(170)
        self.status = ComboBox()
        self.status.setMinimumWidth(155)
        for widget in (self.search, self.model, self.status):
            filters.addWidget(widget)
        box.addLayout(filters)
        actions = FlowLayout()
        self.select_all, self.clear_selection, self.clear_list = (PushButton('') for _ in range(3))
        self.select_status = StatusSelectionButton(PRODUCT_STATUSES, lambda key: screen._select_status(key, True), self)
        self.unselect_status = StatusSelectionButton(PRODUCT_STATUSES, lambda key: screen._select_status(key, False), self)
        self.open_folder = PushButton('')
        for widget in (self.select_all, self.clear_selection, self.select_status, self.unselect_status,
                       self.open_folder, self.clear_list):
            actions.addWidget(widget)
        box.addLayout(actions)
        codes = FlowLayout()
        self.prefixes = LineEdit()
        self.prefixes.setMinimumWidth(180)
        self.include, self.exclude = PushButton(''), PushButton('')
        for widget in (self.prefixes, self.include, self.exclude):
            codes.addWidget(widget)
        box.addLayout(codes)
        self.summary = CaptionLabel('')
        self.summary.setWordWrap(True)
        box.addWidget(self.summary)
        self.select_all.clicked.connect(lambda: screen._select_visible(True))
        self.clear_selection.clicked.connect(lambda: screen._select_visible(False))
        self.clear_list.clicked.connect(screen._confirm_clear_products)
        self.open_folder.clicked.connect(screen._open_selected_folder)
        self.include.clicked.connect(lambda: screen._select_prefixes(True))
        self.exclude.clicked.connect(lambda: screen._select_prefixes(False))
        self.search.textChanged.connect(screen._filter_products)
        self.model.currentIndexChanged.connect(screen._filter_products)
        self.status.currentIndexChanged.connect(screen._filter_products)
        self.prefixes.textChanged.connect(screen._update_action_state)
        self.retranslate_ui()

    def retranslate_ui(self):
        tr = self.screen._t
        self.search.setPlaceholderText(tr('products.search', 'Search product, SKU or URL'))
        self.prefixes.setPlaceholderText(tr('products.prefixes', 'SKU prefixes or full codes, separated by commas'))
        for widget, key, fallback in (
            (self.select_all, 'select_visible', 'Select shown'),
            (self.clear_selection, 'unselect_visible', 'Unselect shown'),
            (self.clear_list, 'clear_list', 'Clear list'), (self.open_folder, 'open_folder', 'Open folder'),
            (self.include, 'include_codes', 'Include codes'), (self.exclude, 'exclude_codes', 'Exclude codes'),
        ):
            widget.setText(tr('products.' + key, fallback))
        for widget, checked in ((self.select_status, True), (self.unselect_status, False)):
            widget.retranslate_ui(lambda key, fallback: tr('products.' + key, fallback), checked=checked)
        current = self.status.currentData()
        self.status.blockSignals(True)
        self.status.clear()
        self.status.addItem(tr('products.all_statuses', 'All statuses'), userData='')
        for key, label in PRODUCT_STATUSES:
            self.status.addItem(tr('products.status.' + key, label), userData=key)
        self.status.setCurrentIndex(max(0, self.status.findData(current)))
        self.status.blockSignals(False)

    def populate_models(self, models):
        current = self.model.currentData()
        self.model.blockSignals(True)
        self.model.clear()
        self.model.addItem(self.screen._t('products.all_models', 'All models'), userData='')
        for name in sorted(set(filter(None, models)), key=str.casefold):
            self.model.addItem(name, userData=name)
        self.model.setCurrentIndex(max(0, self.model.findData(current)))
        self.model.blockSignals(False)

    def set_busy(self, busy, has_rows):
        # Filters remain available for inspecting a running job. Mutating its
        # product selection, paths or list is disabled until it has finished.
        for widget in (self.select_all, self.clear_selection, self.clear_list):
            widget.setEnabled(not busy and has_rows)
        for widget in (self.select_status, self.unselect_status):
            widget.set_available(not busy and has_rows)
        enabled = not busy and has_rows and bool(self.prefixes.text().strip())
        self.include.setEnabled(enabled)
        self.exclude.setEnabled(enabled)
        self.prefixes.setEnabled(not busy)
        self.open_folder.setEnabled(bool(self.screen._output_input.text().strip() or self.screen._selected_match()))


class KrossLogPanel(QWidget):
    def __init__(self, screen):
        super().__init__(screen)
        self.screen = screen
        self.model = KrossRunReport((), KrossWorkflowOptions.only())
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        tools = FlowLayout()
        self.level, self.product = ComboBox(), ComboBox()
        self.search = LineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(190)
        self.follow = CheckBox('')
        self.follow.setChecked(True)
        self.copy, self.open_log = PushButton(''), PushButton('')
        for widget in (self.level, self.product, self.search, self.follow, self.copy, self.open_log):
            tools.addWidget(widget)
        box.addLayout(tools)
        self.text = PlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setMinimumHeight(190)
        self.text.setMaximumHeight(300)
        box.addWidget(self.text)
        self.count = CaptionLabel('')
        self.count.setWordWrap(True)
        box.addWidget(self.count)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(100)
        self._timer.timeout.connect(self.refresh)
        self.level.currentIndexChanged.connect(self.refresh)
        self.product.currentIndexChanged.connect(self.refresh)
        bind_debounced_search(self.search, self.refresh, delay_ms=200, enable_clear_button=True)
        self.copy.clicked.connect(self.copy_log)
        self.open_log.clicked.connect(self.open_file)
        self.retranslate_ui()

    def retranslate_ui(self):
        tr = self.screen._t
        current = self.level.currentData()
        self.level.blockSignals(True)
        self.level.clear()
        for key, text in (('all', 'All levels'), ('info', 'Info'), ('warning', 'Warnings'), ('error', 'Errors')):
            self.level.addItem(tr('log.level_' + key, text), userData=key)
        self.level.setCurrentIndex(max(0, self.level.findData(current)))
        self.level.blockSignals(False)
        self.search.setPlaceholderText(tr('log.search', 'Search the log'))
        self.follow.setText(tr('log.follow', 'Follow latest'))
        self.copy.setText(tr('log.copy', 'Copy filtered log'))
        self.open_log.setText(tr('log.open', 'Open full log'))
        self._products()
        self.refresh()

    def bind(self, model):
        self.model = model
        self.search.clear()
        self.level.setCurrentIndex(0)
        self.product.setCurrentIndex(0)
        self.follow.setChecked(True)
        self._products()
        self.refresh()

    def _products(self):
        previous = self.product.currentData()
        names = sorted({entry.product for entry in self.model.entries if entry.product})
        if names == [self.product.itemData(i) for i in range(1, self.product.count())] and self.product.count():
            return
        self.product.blockSignals(True)
        self.product.clear()
        self.product.addItem(self.screen._t('log.all_products', 'All products'), userData='')
        for name in names:
            self.product.addItem(name, userData=name)
        self.product.setCurrentIndex(max(0, self.product.findData(previous)))
        self.product.blockSignals(False)

    def append(self, message, *, level=None, product='', stage=''):
        summary = summarize_error(message, stage)
        if level is None:
            level = 'error' if re.search(r'failed|error|stopped after|conflicting', message, re.I) else (
                'warning' if re.search(r'warning|skipped|missing|not found', message, re.I) else 'info')
        self.model.add_log(level, summary.headline, product, summary.stage, summary.technical)
        if not self._timer.isActive():
            self._timer.start()

    def entries(self):
        return self.model.filtered_entries(level=self.level.currentData() or 'all',
            product=self.product.currentData() or '', search=self.search.text())

    def refresh(self, *_):
        self._products()
        entries = self.entries()
        bar = self.text.verticalScrollBar()
        position = bar.value()
        self.text.setPlainText('\n'.join(entry.text(technical=False) for entry in entries[-1000:]))
        if self.follow.isChecked():
            bar.setValue(bar.maximum())
        else:
            bar.setValue(position)
        self.count.setText(self.model.storage_error or self.screen._t('log.count',
            '{shown} shown / {matching} matching / {total} total. Full details are saved in the run log.',
            shown=min(len(entries), 1000), matching=len(entries), total=len(self.model.entries)))
        self.open_log.setEnabled(bool(self.model.log_path and self.model.log_path.is_file()))

    def copy_log(self):
        QApplication.clipboard().setText('\n'.join(entry.text() for entry in self.entries()))

    def open_file(self):
        if self.model.log_path and self.model.log_path.is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.model.log_path.resolve())))
