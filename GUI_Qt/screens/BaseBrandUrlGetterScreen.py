"""GUI_Qt/screens/BaseBrandUrlGetterScreen.py

Shared base classes for brand URL finder screens
(ABUS, Oakley, Castelli) and Excel-table brand tools.
"""

from __future__ import annotations

import os
import time
from datetime import datetime

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill

from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from qfluentwidgets import (
    CaptionLabel,
    CardWidget,
    FluentIcon,
    IconWidget,
    InfoBar,
    InfoBarPosition,
    PrimaryPushButton,
    PushButton,
    ScrollArea,
    TitleLabel,
    isDarkTheme,
    qconfig,
)

from GUI_Qt.screens.BasePimboLookupScreen import (
    DropZoneWidget,
    apply_results_table_theme,
)
from GUI_Qt.styles.screen_theme import (
    CARD_SPACING,
    CONTENT_SPACING,
    ICON_TEXT_GAP,
    PAGE_MARGINS,
    PAGE_SPACING,
    TOOLBAR_MARGINS,
    apply_screen_theme,
    enforce_transparent_labels,
)
from GUI_Qt.styles.theme_config import (
    COLORS,
    SIZES,
    get_status_text_color,
    get_text_color,
)
from GUI_Qt.widgets import enable_table_copy, show_file_saved_bar
from GUI_Qt.widgets.EmptyStateWidget import TableEmptyStack
from GUI_Qt.widgets.ResponsiveWidget import ResponsiveWidget
from GUI_Qt.widgets.workspace import WorkspaceColumns, card, heading


# ---------------------------------------------------------------------------
# Background worker base
# ---------------------------------------------------------------------------

class BaseBrandUrlGetterWorker(QThread):
    """Cancellable Selenium worker that looks up brand product URLs row by row."""

    row_update = Signal(int, str, str)
    progress_update = Signal(int, int)
    done = Signal(int, int)
    log = Signal(str)

    COOKIE_BUTTON_CANDIDATES: tuple = ()

    def __init__(self, driver, rows: list[dict[str, str]]):
        super().__init__()
        self.driver = driver
        self.rows = rows
        self._stop = False

    def request_stop(self):
        self._stop = True

    def run(self):
        found = 0
        errors = 0

        tr = getattr(getattr(self.main, "i18n", None), "tr", None)
        def _st(key: str, fallback: str) -> str:
            if callable(tr):
                val = tr(key)
                if val != key:
                    return val
            return fallback

        for idx, row in enumerate(self.rows):
            if self._stop:
                self.row_update.emit(idx, _st("urlgetter.status.skipped", "Skipped"), "")
                continue

            search_code = row["search_code"]
            self.progress_update.emit(idx + 1, len(self.rows))
            self.row_update.emit(idx, _st("urlgetter.status.searching", "Searching"), "")
            self.log.emit(f"Searching {search_code}")

            try:
                status, urls = self._lookup_row(row)
                if urls:
                    found += 1
                    status = status or (
                        _st("urlgetter.status.found", "Found")
                        if len(urls) == 1
                        else _st("urlgetter.status.multiple", "Multiple results")
                    )
                    self.row_update.emit(idx, status, "\n".join(urls))
                else:
                    errors += 1
                    self.row_update.emit(idx, status or _st("urlgetter.status.not_found", "Not found"), "")
            except Exception as e:
                errors += 1
                self.row_update.emit(idx, f"Error: {e}", "")

        self.done.emit(found, errors)

    def _lookup_row(self, row: dict[str, str]) -> tuple[str, list[str]]:
        return "", self._lookup_urls(row["search_code"])

    def _lookup_urls(self, search_code: str) -> list[str]:
        raise NotImplementedError

    def _navigate_to(self, url: str):
        try:
            self.driver.switch_to.alert.accept()
            time.sleep(0.2)
        except Exception:
            pass

        try:
            self.driver.get(url)
        except Exception:
            self.driver.execute_script("window.location.href = arguments[0];", url)

    def _accept_cookies(self) -> bool:
        for locator in self.COOKIE_BUTTON_CANDIDATES:
            try:
                for btn in self.driver.find_elements(*locator):
                    if btn.is_displayed() and btn.is_enabled():
                        self.driver.execute_script("arguments[0].click();", btn)
                        time.sleep(0.2)
                        return True
            except Exception:
                continue
        return False


# ---------------------------------------------------------------------------
# Main screen base
# ---------------------------------------------------------------------------

class BaseBrandUrlGetterScreen(ResponsiveWidget):
    """Shared Excel-drop + results-table + WorkspaceColumns brand URL finder."""

    SCREEN_NAME = "BaseBrandUrlGetterScreen"
    TR_PREFIX = ""
    WORKER_CLASS: type[BaseBrandUrlGetterWorker] | None = None
    LOG_TAG = "BrandUrlGetter"
    TRACKER_KIND = "url_scanner"
    TRACKER_SCREEN = ""
    EXPORT_FILE_PREFIX = "brand_urls"
    EXPORT_SHEET_TITLE = "URLs"
    EXPORT_COL_C_WIDTH = 16
    TABLE_COL_WIDTHS = (170, 140, 130)

    def __init__(self, main_window, *, embedded: bool = False):
        super().__init__(main_window)
        self.main = main_window
        self._t = main_window.i18n.tr
        self._embedded = embedded
        if embedded:
            self.setProperty("embeddedWorkspace", True)
        self._worker: QThread | None = None
        self._rows: list[dict[str, str]] = []
        self._file_path: str | None = None
        self._title: TitleLabel | None = None
        self._subtitle: CaptionLabel | None = None
        self._workspace: WorkspaceColumns | None = None

        self._build_ui()
        self.retranslate_ui()
        qconfig.themeChangedFinished.connect(self._on_theme_changed)

    def _on_theme_changed(self):
        apply_screen_theme(
            self, self.SCREEN_NAME, scroll=self._scroll, content=self._container
        )
        secondary = get_text_color(isDarkTheme(), "secondary")
        for label in (self._subtitle, self._file_label, self._progress_label):
            if label is not None:
                label.setStyleSheet(
                    f"color: {secondary}; background: transparent; border: none;"
                )
        self._drop_zone._apply_style(False)
        self._update_table_theme()
        enforce_transparent_labels(self)

    def _build_ui(self):
        root = QVBoxLayout(self)
        if self._embedded:
            root.setContentsMargins(0, 0, 0, 0)
            root.setSpacing(0)
        else:
            root.setContentsMargins(*PAGE_MARGINS)
            root.setSpacing(PAGE_SPACING)

        self._scroll = ScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setStyleSheet("QScrollArea { border: none; background: transparent; }")
        root.addWidget(self._scroll)

        self._container = QWidget()
        self._layout = QVBoxLayout(self._container)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(CONTENT_SPACING)
        self._scroll.setWidget(self._container)

        apply_screen_theme(
            self, self.SCREEN_NAME, scroll=self._scroll, content=self._container
        )

        self._browse_btn = PushButton(FluentIcon.FOLDER, "")
        self._browse_btn.clicked.connect(self._browse_file)

        self._file_label = CaptionLabel("")
        self._file_label.setStyleSheet(
            f"color: {get_text_color(isDarkTheme(), 'secondary')};"
        )

        self._export_btn = PushButton(FluentIcon.SAVE, "")
        self._export_btn.setEnabled(False)
        self._export_btn.clicked.connect(self._export_results)

        self._start_btn = PrimaryPushButton(FluentIcon.PLAY, "")
        self._start_btn.setEnabled(False)
        self._start_btn.clicked.connect(self._on_start_stop)

        self._drop_zone = DropZoneWidget(self._t, compact=self._embedded)
        self._drop_zone.file_dropped.connect(self._on_file_dropped)

        self._progress_label = CaptionLabel("")
        self._progress_label.setStyleSheet(
            f"color: {get_text_color(isDarkTheme(), 'secondary')};"
        )

        self._table = QTableWidget(0, 5)
        self._table.horizontalHeader().setStretchLastSection(True)
        self._configure_table_columns()
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.verticalHeader().setVisible(False)
        self._table.setMinimumHeight(320 if self._embedded else 300)
        enable_table_copy(self._table)
        self._table_stack = TableEmptyStack(
            self._table,
            "Load an Excel file to preview and run lookups",
            "Drop an .xlsx file above or click Browse to load product codes.",
            icon=FluentIcon.DOCUMENT,
            parent=self,
        )
        model = self._table.model()
        if model is not None:
            model.rowsInserted.connect(self._sync_table_empty_state)
            model.rowsRemoved.connect(self._sync_table_empty_state)
            model.modelReset.connect(self._sync_table_empty_state)

        toolbar_card = CardWidget()
        toolbar_layout = QGridLayout(toolbar_card)
        toolbar_layout.setContentsMargins(*TOOLBAR_MARGINS)
        toolbar_layout.setSpacing(CARD_SPACING)
        toolbar_layout.addWidget(self._browse_btn, 0, 0)
        toolbar_layout.addWidget(self._file_label, 0, 1)
        toolbar_layout.setColumnStretch(1, 1)

        if self._embedded:
            workspace = WorkspaceColumns()
            self._workspace = workspace
            self._layout.addWidget(workspace)

            workspace.main_layout.addWidget(toolbar_card)
            workspace.main_layout.addWidget(self._drop_zone)
            table_card, table_box = card()
            table_box.addWidget(self._table_stack)
            workspace.main_layout.addWidget(table_card)
            workspace.main_layout.addStretch()

            run_card, run_box = card()
            run_box.addWidget(heading(self.main, "layout.run"))
            run_box.addWidget(self._start_btn)
            run_box.addWidget(self._progress_label)
            workspace.side_layout.addWidget(run_card)

            output_card, output_box = card()
            output_box.addWidget(heading(self.main, "layout.output"))
            output_box.addWidget(self._export_btn)
            workspace.side_layout.addWidget(output_card)
            workspace.side_layout.addStretch()
        else:
            header = QHBoxLayout()
            header.setSpacing(ICON_TEXT_GAP)
            icon = IconWidget(FluentIcon.DOCUMENT)
            icon.setFixedSize(SIZES["icon_lg"], SIZES["icon_lg"])
            header.addWidget(icon)

            title_col = QVBoxLayout()
            title_col.setSpacing(2)
            self._title = TitleLabel("")
            self._subtitle = CaptionLabel("")
            self._subtitle.setStyleSheet(
                f"color: {get_text_color(isDarkTheme(), 'secondary')};"
            )
            title_col.addWidget(self._title)
            title_col.addWidget(self._subtitle)
            header.addLayout(title_col)
            header.addStretch()
            self._layout.addLayout(header)

            toolbar_layout.addWidget(self._export_btn, 1, 0)
            toolbar_layout.addWidget(self._start_btn, 1, 1)
            self._layout.addWidget(toolbar_card)
            self._layout.addWidget(self._drop_zone)
            self._layout.addWidget(self._progress_label)
            self._layout.addWidget(self._table_stack, 1)

        self._sync_table_empty_state()
        self._update_table_theme()
        enforce_transparent_labels(self)

    def _sync_table_empty_state(self, *_args):
        if hasattr(self, "_table_stack"):
            self._table_stack.set_empty(self._table.rowCount() == 0)

    def _configure_table_columns(self):
        header = self._table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        for col, width in enumerate(self.TABLE_COL_WIDTHS, start=1):
            self._table.setColumnWidth(col, width)

    def _update_table_theme(self):
        apply_results_table_theme(self._table)

    def retranslate_ui(self):
        self._t = self.main.i18n.tr
        if self._title is not None:
            self._title.setText(self._t(f"{self.TR_PREFIX}.title"))
        if self._subtitle is not None:
            self._subtitle.setText(self._t(f"{self.TR_PREFIX}.subtitle"))
        self._browse_btn.setText(self._t(f"{self.TR_PREFIX}.browse"))
        if self._worker and self._worker.isRunning():
            self._start_btn.setText(self._t(f"{self.TR_PREFIX}.stop"))
        else:
            self._start_btn.setText(self._t(f"{self.TR_PREFIX}.start"))
        self._export_btn.setText(self._t(f"{self.TR_PREFIX}.export"))
        self._table.setHorizontalHeaderLabels([
            self._t(f"{self.TR_PREFIX}.col.index"),
            self._t(f"{self.TR_PREFIX}.col.original_code"),
            self._t(f"{self.TR_PREFIX}.col.search_code"),
            self._t(f"{self.TR_PREFIX}.col.status"),
            self._t(f"{self.TR_PREFIX}.col.url"),
        ])
        self._drop_zone.tr = self._t
        self._drop_zone.retranslate_ui()

    def _on_file_dropped(self, path: str):
        if path == "__browse__":
            self._browse_file()
            return
        self._load_file(path)

    def _browse_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            self._t("batch.file.select_excel.title"),
            "",
            "Excel files (*.xlsx);;All files (*.*)",
        )
        if path:
            self._load_file(path)

    def _parse_code_row(self, original_code: str) -> dict[str, str]:
        raise NotImplementedError

    def _load_file(self, path: str):
        try:
            wb = openpyxl.load_workbook(path, read_only=True)
            ws = wb.active
            rows: list[dict[str, str]] = []

            for excel_row in ws.iter_rows(min_row=1, max_col=1, values_only=True):
                value = excel_row[0]
                if value is None:
                    continue
                original_code = str(value).strip()
                if not original_code:
                    continue
                if original_code.strip().lower() in {"code", "product code", "original code"}:
                    continue
                rows.append(self._parse_code_row(original_code))
            wb.close()

            if not rows:
                InfoBar.warning(
                    self._t("common.error"),
                    self._t(f"{self.TR_PREFIX}.no_codes"),
                    parent=self,
                    position=InfoBarPosition.TOP,
                    duration=3000,
                )
                return

            self._rows = rows
            self._file_path = path
            self._file_label.setText(os.path.basename(path))
            self._table.setRowCount(len(rows))

            for idx, row in enumerate(rows):
                self._table.setItem(idx, 0, QTableWidgetItem(str(idx + 1)))
                self._table.setItem(idx, 1, QTableWidgetItem(row["original_code"]))
                self._table.setItem(idx, 2, QTableWidgetItem(row["search_code"]))
                status = QTableWidgetItem(self._t("batchdesc.status.pending"))
                status.setForeground(QColor(get_text_color(isDarkTheme(), "secondary")))
                self._table.setItem(idx, 3, status)
                self._table.setItem(idx, 4, QTableWidgetItem(""))

            self._start_btn.setEnabled(True)
            self._export_btn.setEnabled(False)
            self._drop_zone.setVisible(False)
            self._sync_table_empty_state()
            self._progress_label.setText(
                self._t(f"{self.TR_PREFIX}.loaded", count=len(rows))
            )
        except Exception as e:
            InfoBar.error(
                self._t("common.error"),
                str(e),
                parent=self,
                position=InfoBarPosition.TOP,
                duration=5000,
            )

    def _on_start_stop(self):
        if self._worker and self._worker.isRunning():
            self._worker.request_stop()
            self._start_btn.setEnabled(False)
            return

        if not self._rows:
            return

        driver = getattr(self.main, "driver", None)
        if driver is None:
            InfoBar.warning(
                self._t("common.error"),
                self._t("batchdesc.no_session"),
                parent=self,
                position=InfoBarPosition.TOP,
                duration=3000,
            )
            return

        for idx in range(self._table.rowCount()):
            status = QTableWidgetItem(self._t("batchdesc.status.pending"))
            status.setForeground(QColor(get_text_color(isDarkTheme(), "secondary")))
            self._table.setItem(idx, 3, status)
            self._table.setItem(idx, 4, QTableWidgetItem(""))

        self._start_btn.setText(self._t(f"{self.TR_PREFIX}.stop"))
        self._start_btn.setIcon(FluentIcon.CLOSE)
        self._browse_btn.setEnabled(False)
        self._export_btn.setEnabled(False)

        self._worker = self.WORKER_CLASS(driver, self._rows)
        self._worker.row_update.connect(self._on_row_update)
        self._worker.progress_update.connect(self._on_progress)
        self._worker.done.connect(self._on_done)
        self._worker.log.connect(lambda msg: print(f"[{self.LOG_TAG}] {msg}"))
        if hasattr(self.main, "track_worker"):
            self.main.track_worker(
                self._worker,
                self.TRACKER_KIND,
                self.TRACKER_SCREEN,
                total=len(self._rows),
            )
        self._worker.start()

    def _on_row_update(self, row: int, status: str, url: str):
        item = QTableWidgetItem(status)
        if status == "Found":
            item.setForeground(QColor(get_status_text_color("success", isDarkTheme())))
        elif status == "Multiple results":
            item.setForeground(
                QColor(
                    COLORS["focus_ring_dark"]
                    if isDarkTheme()
                    else COLORS["focus_ring_light"]
                )
            )
        elif status in ("Searching", "Skipped", "Not found second part"):
            item.setForeground(QColor(get_status_text_color("warning", isDarkTheme())))
        else:
            item.setForeground(QColor(get_status_text_color("error", isDarkTheme())))

        self._table.setItem(row, 3, item)
        self._table.setItem(row, 4, QTableWidgetItem(url))
        self._table.scrollToItem(item)

    def _on_progress(self, current: int, total: int):
        self._progress_label.setText(
            self._t(f"{self.TR_PREFIX}.progress", current=current, total=total)
        )

    def _on_done(self, found: int, errors: int):
        self._start_btn.setText(self._t(f"{self.TR_PREFIX}.start"))
        self._start_btn.setIcon(FluentIcon.PLAY)
        self._start_btn.setEnabled(True)
        self._browse_btn.setEnabled(True)
        self._export_btn.setEnabled(True)

        total = found + errors
        text = self._t(
            f"{self.TR_PREFIX}.done", found=found, errors=errors, total=total
        )
        self._progress_label.setText(text)
        InfoBar.success(
            self._t(f"{self.TR_PREFIX}.done_title"),
            text,
            parent=self,
            position=InfoBarPosition.TOP,
            duration=5000,
        )

    def _export_results(self):
        if self._table.rowCount() == 0:
            return

        path, _ = QFileDialog.getSaveFileName(
            self,
            self._t(f"{self.TR_PREFIX}.export"),
            f"{self.EXPORT_FILE_PREFIX}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx",
            "Excel files (*.xlsx)",
        )
        if not path:
            return

        try:
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = self.EXPORT_SHEET_TITLE

            headers = ["#", "Original Code", "Search Code", "Status", "URL"]
            header_font = Font(bold=True, color="FFFFFF")
            header_fill = PatternFill(
                start_color="4472C4", end_color="4472C4", fill_type="solid"
            )

            for col, header in enumerate(headers, 1):
                cell = ws.cell(row=1, column=col, value=header)
                cell.font = header_font
                cell.fill = header_fill
                cell.alignment = Alignment(horizontal="center")

            for row in range(self._table.rowCount()):
                for col in range(5):
                    item = self._table.item(row, col)
                    ws.cell(row=row + 2, column=col + 1, value=item.text() if item else "")

            ws.column_dimensions["A"].width = 8
            ws.column_dimensions["B"].width = 24
            ws.column_dimensions["C"].width = self.EXPORT_COL_C_WIDTH
            ws.column_dimensions["D"].width = 18
            ws.column_dimensions["E"].width = 100

            wb.save(path)
            show_file_saved_bar(
                self,
                self._t("common.success"),
                self._t(f"{self.TR_PREFIX}.exported"),
                path,
            )
        except Exception as e:
            InfoBar.error(
                self._t("common.error"),
                str(e),
                parent=self,
                position=InfoBarPosition.TOP,
                duration=5000,
            )
