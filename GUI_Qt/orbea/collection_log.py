"""Collection log using the upload run report's filters and detail presentation."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import re

from PySide6.QtCore import Qt, QTimer, QUrl, Slot
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import QApplication, QGridLayout, QHeaderView, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget
from qfluentwidgets import CheckBox, ComboBox, LineEdit, PlainTextEdit, PushButton, CaptionLabel, isDarkTheme

from GUI_Qt.styles.theme_config import get_status_text_color, get_subtle_border, get_surface_color, get_text_color
from tools.orbea_automation.run_report import LogEntry, OrbeaRunReport, summarize_error


@dataclass(frozen=True)
class CollectionLogEntry(LogEntry):
    browser: str = ''
    raw: str = ''

    def text(self, technical=True):
        return (f'[Browser {self.browser}] ' if self.browser else '') + super().text(technical)


def collection_entry(raw, *, stage='', previous_product=''):
    message = str(raw).strip()
    timestamp = datetime.now().astimezone().isoformat(timespec='seconds')
    stamp = re.match(r'^\[([^]]+)\]\s*', message)
    if stamp:
        try:
            timestamp = datetime.fromisoformat(stamp[1]).astimezone().isoformat(timespec='seconds')
            message = message[stamp.end():]
        except ValueError:
            pass
    browser = re.search(r'\[(?:Orbea )?browser (\d+)\]\s*', message, re.I)
    number = browser[1] if browser else ''
    if browser:
        message = message[:browser.start()] + message[browser.end():]
    product = re.search(r'\b[A-Z]\d{3,}[A-Z0-9]{2,}\b', message)
    product = product[0] if product else previous_product
    level = ('error' if re.search(r'\b(?:\w*Error|\w*Exception|Traceback|failed|partial)\b|timed out|did not finish loading|components are missing|No Orbea product photos could be saved', message, re.I)
             else 'warning' if re.search(r'\b(?:warning|warnings|unmatched|not_available|collected_with_warnings)\b|No exact .* result', message, re.I)
             else 'info')
    readable = re.sub(r'^(?:Orbea website:\s*|Orbea\s+)?' + re.escape(product) + r'(?:\s*\([^)]*\))?\s*[:—]\s*', '', message) if product else message
    for value, label in (('collected_with_warnings', 'Collected with warnings'), ('collected', 'Collected'),
                         ('code_match', 'Matched'), ('unmatched', 'No match found'), ('partial', 'Incomplete')):
        readable = re.sub(r'^' + value + r'\b', label, readable)
    summary = summarize_error(readable, stage)
    if message.startswith('Traceback'):
        lines = [line.strip() for line in message.splitlines() if line.strip()]
        return CollectionLogEntry(timestamp, 'error', product, stage, lines[-1], message, number, str(raw))
    return CollectionLogEntry(timestamp, level, product, stage, summary.headline, summary.technical, number, str(raw))


class CollectionLogView(QWidget):
    """The same log controls, row reuse, and collapsed traces as the upload board."""
    LIMIT = 10000
    VISIBLE_LIMIT = 2500

    def __init__(self, screen):
        super().__init__(screen)
        self.screen = screen
        self.entries = deque(maxlen=self.LIMIT)
        self.total = 0
        self.stage = ''
        self.log_path = None
        self.products = {}
        self._visible_entries = []
        self._dirty = False
        self.setMinimumWidth(0)
        body = QVBoxLayout(self)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(12)
        controls = QGridLayout()
        controls.setHorizontalSpacing(8)
        controls.setVerticalSpacing(8)
        body.addLayout(controls)
        self.level, self.log_product, self.browser, self.order = ComboBox(), ComboBox(), ComboBox(), ComboBox()
        self.search = LineEdit()
        self.search.setMinimumWidth(210)
        self.search.setClearButtonEnabled(True)
        self.auto_scroll = CheckBox()
        self.auto_scroll.setChecked(True)
        self.copy_log, self.open_log = PushButton(), PushButton()
        self._controls, self._toolbar_columns = controls, 0
        self._toolbar_widgets = (self.level, self.search, self.log_product, self.browser, self.order,
                                 self.auto_scroll, self.copy_log, self.open_log)
        for index, control in enumerate(self._toolbar_widgets):
            controls.addWidget(control, index // 5, index % 5)
        self._toolbar_columns = 5
        controls.setColumnStretch(1, 1)
        self.log = QTableWidget(0, 6)
        self.log.setMinimumHeight(420)
        self.log.setMinimumWidth(0)
        self.log.setWordWrap(True)
        self.log.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.log.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.log.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.log.verticalHeader().hide()
        self.log.verticalHeader().setDefaultSectionSize(36)
        self.log.horizontalHeader().setStretchLastSection(True)
        self.log.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for column, width in enumerate((80, 82, 120, 90, 140)):
            self.log.setColumnWidth(column, width)
        body.addWidget(self.log, 1)
        self.technical_toggle = PushButton()
        self.technical_toggle.setCheckable(True)
        self.technical_toggle.setEnabled(False)
        body.addWidget(self.technical_toggle, 0, Qt.AlignmentFlag.AlignLeft)
        self.technical = PlainTextEdit()
        self.technical.setReadOnly(True)
        self.technical.setMinimumHeight(160)
        self.technical.setMaximumHeight(240)
        self.technical.hide()
        self.technical_toggle.toggled.connect(self.technical.setVisible)
        body.addWidget(self.technical)
        self.log_count = CaptionLabel()
        self.log_count.setWordWrap(True)
        body.addWidget(self.log_count)
        self.storage_status = CaptionLabel()
        self.storage_status.setWordWrap(True)
        self.storage_status.setTextFormat(Qt.TextFormat.PlainText)
        body.addWidget(self.storage_status)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(150)
        self._timer.timeout.connect(self.flush)
        for combo in (self.level, self.log_product, self.browser, self.order):
            combo.currentIndexChanged.connect(self._filter_changed)
        self.search.textChanged.connect(self._filter_changed)
        self.log.itemSelectionChanged.connect(self._log_selected)
        self.log.cellDoubleClicked.connect(self._toggle_details)
        self.copy_log.clicked.connect(self._copy_log)
        self.open_log.clicked.connect(self._open_log)
        self.retranslate_ui()
        self.apply_theme()

    def _t(self, key, fallback, **kwargs):
        return self.screen._t('orbea.upload.report.' + key, fallback, **kwargs)

    def retranslate_ui(self):
        def choices(combo, values):
            selected = combo.currentData()
            combo.blockSignals(True)
            combo.clear()
            for value, key, fallback in values:
                combo.addItem(self._t(key, fallback), userData=value)
            combo.setCurrentIndex(max(0, combo.findData(selected)))
            combo.blockSignals(False)
        choices(self.level, [('all', 'level_all', 'All levels'), ('info', 'level_info', 'Info'),
                             ('warning', 'level_warning', 'Warnings'), ('error', 'level_error', 'Errors')])
        choices(self.order, [('time', 'by_time', 'By time'), ('product', 'by_product', 'By product')])
        if not self.log_product.count():
            self.log_product.addItem('', userData='')
            self.browser.addItem('', userData='')
        self.log_product.setItemText(0, self._t('all_products', 'All products'))
        self.browser.setItemText(0, self.screen._t('orbea.collection_log.all_browsers', 'All browsers'))
        self.search.setPlaceholderText(self._t('search', 'Search the log'))
        for widget, key, fallback in ((self.auto_scroll, 'auto_scroll', 'Auto-scroll'),
                (self.copy_log, 'copy', 'Copy'), (self.open_log, 'open_log', 'Open log file'),
                (self.technical_toggle, 'technical', 'Show technical details')):
            widget.setText(self._t(key, fallback))
        self.log.setHorizontalHeaderLabels([self._t('column_time', 'Time'), self._t('column_level', 'Level'),
            self._t('column_product', 'Product'), self.screen._t('orbea.collection_log.browser', 'Browser'),
            self._t('column_step', 'Step'), self._t('column_message', 'Message')])
        self._filter_changed()

    def set_run_folder(self, root):
        self.log_path = Path(root) / 'run.log' if root else None
        self.open_log.setEnabled(bool(self.log_path and self.log_path.is_file()))
        self.storage_status.setText(self._t('saved_log', 'Full log: {path}', path=self.log_path) if self.log_path else '')

    @Slot(str)
    def appendPlainText(self, message):
        if not message:
            return
        browser = re.search(r'\[(?:Orbea )?browser (\d+)\]', message, re.I)
        previous = self.products.get(browser[1], '') if browser else ''
        entry = collection_entry(message, stage=self.stage, previous_product=previous)
        self.entries.append(entry)
        self.total += 1
        if entry.browser and entry.product:
            self.products[entry.browser] = entry.product
        for combo, value in ((self.log_product, entry.product), (self.browser, entry.browser)):
            if value and combo.findData(value) < 0:
                combo.addItem(value, userData=value)
        self._dirty = True
        if not self._timer.isActive():
            self._timer.start()

    def toPlainText(self):
        return '\n'.join(entry.raw for entry in self.entries)

    def clear(self):
        self._timer.stop()
        self.entries.clear()
        self.total = 0
        self.stage = ''
        self.products.clear()
        self._visible_entries = []
        self.log.setRowCount(0)
        self.technical.clear()
        self.technical_toggle.setChecked(False)
        self.technical_toggle.setEnabled(False)
        for combo in (self.log_product, self.browser):
            combo.blockSignals(True)
            while combo.count() > 1:
                combo.removeItem(combo.count() - 1)
            combo.setCurrentIndex(0)
            combo.blockSignals(False)
        self.search.clear()
        self.level.setCurrentIndex(0)
        self.auto_scroll.setChecked(True)
        self.set_run_folder(None)
        self._filter_changed()

    def filtered_entries(self):
        entries = OrbeaRunReport.filtered_entries(self, level=self.level.currentData() or 'all',
            search=self.search.text(), product=self.log_product.currentData() or '',
            by_product=self.order.currentData() == 'product')
        browser = self.browser.currentData()
        return [entry for entry in entries if not browser or entry.browser == browser]

    def _filter_changed(self, *_):
        self._dirty = True
        self.flush(force=True)

    def flush(self, *, force=False):
        if not self._dirty and not force:
            return
        entries = self.filtered_entries()
        visible = entries[-self.VISIBLE_LIMIT:]
        old_scroll = self.log.verticalScrollBar().value()
        selected = self._visible_entries[self.log.currentRow()] if 0 <= self.log.currentRow() < len(self._visible_entries) else None
        previous = self._visible_entries
        reused = 0
        if previous and visible and not force:
            try:
                overlap = visible.index(previous[-1]) + 1
                if overlap <= len(previous) and previous[-overlap:] == visible[:overlap]:
                    reused = overlap
            except ValueError:
                pass
        self._visible_entries = visible
        self.log.setUpdatesEnabled(False)
        blocked = self.log.blockSignals(True)
        try:
            if reused:
                for _ in range(len(previous) - reused):
                    self.log.removeRow(0)
            self.log.setRowCount(len(visible))
            for row in range(reused, len(visible)):
                entry = visible[row]
                values = (entry.timestamp[11:19], self._t('level_' + entry.level, entry.level.capitalize()),
                          entry.product or self._t('run', 'Run'), entry.browser or '—', entry.stage,
                          entry.message + ('  […]' if entry.technical else ''))
                for column, value in enumerate(values):
                    item = QTableWidgetItem(value)
                    item.setToolTip(entry.message)
                    if entry.level != 'info':
                        item.setForeground(QColor(get_status_text_color(entry.level, isDarkTheme())))
                    self.log.setItem(row, column, item)
                self.log.resizeRowToContents(row)
            if selected in visible:
                self.log.selectRow(visible.index(selected))
            else:
                self.log.clearSelection()
                self.log.setCurrentCell(-1, -1)
        finally:
            self.log.blockSignals(blocked)
            self.log.setUpdatesEnabled(True)
        if self.auto_scroll.isChecked():
            self.log.scrollToBottom()
        else:
            self.log.verticalScrollBar().setValue(old_scroll)
        self._log_selected()
        self.log_count.setText(self._t('log_count',
            'Showing {shown} of {matching} matching entries · {total} total. Stack traces are collapsed by default.',
            shown=len(visible), matching=len(entries), total=self.total))
        self.open_log.setEnabled(bool(self.log_path and self.log_path.is_file()))
        self._dirty = False

    def _log_selected(self):
        row = self.log.currentRow()
        entry = self._visible_entries[row] if 0 <= row < len(self._visible_entries) else None
        self.technical_toggle.setEnabled(bool(entry and entry.technical))
        self.technical.setPlainText(entry.technical if entry else '')
        if not entry or not entry.technical:
            self.technical_toggle.setChecked(False)

    def _toggle_details(self, *_):
        if self.technical_toggle.isEnabled():
            self.technical_toggle.setChecked(not self.technical_toggle.isChecked())

    def _copy_log(self):
        QApplication.clipboard().setText('\n'.join(entry.text() for entry in self.filtered_entries()))

    def _open_log(self):
        if self.log_path and self.log_path.is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.log_path.resolve())))

    def apply_theme(self):
        dark = isDarkTheme()
        text, border, surface = get_text_color(dark), get_subtle_border(dark), get_surface_color(dark)
        self.log.setStyleSheet(f'''
            QTableWidget {{ background: {surface}; color: {text}; border: 1px solid {border}; border-radius: 8px; gridline-color: transparent; }}
            QTableWidget::item {{ padding: 8px; border-bottom: 1px solid {border}; }}
            QTableWidget::item:selected {{ background: {get_surface_color(dark, 'selected')}; color: {text}; }}
            QHeaderView::section {{ padding: 8px; background: {get_surface_color(dark, 'alternate')}; color: {text}; border: none; font-weight: 600; }}
        ''')
        self._filter_changed()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'log'):
            available = min(self.width(), self.screen._scroll.viewport().width() - 48)
            columns = 2
            for candidate in (8, 5, 3, 2):
                widths = [0] * candidate
                for index, widget in enumerate(self._toolbar_widgets):
                    widths[index % candidate] = max(widths[index % candidate], widget.minimumWidth(), widget.minimumSizeHint().width())
                if sum(widths) + 8 * (candidate - 1) <= available:
                    columns = candidate
                    break
            if columns != self._toolbar_columns:
                self._toolbar_columns = columns
                for column in range(8):
                    self._controls.setColumnStretch(column, 0)
                for index, widget in enumerate(self._toolbar_widgets):
                    self._controls.removeWidget(widget)
                    self._controls.addWidget(widget, index // columns, index % columns,
                        Qt.AlignmentFlag(0) if widget is self.search else Qt.AlignmentFlag.AlignLeft)
                self._controls.setColumnStretch(1, 1)
            narrow = self.width() < 950
            for column, value in enumerate((90, 95, 100, 75, 110) if narrow else (90, 100, 120, 90, 140)):
                self.log.setColumnWidth(column, value)
            self.log.resizeRowsToContents()
