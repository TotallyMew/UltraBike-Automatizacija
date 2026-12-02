"""GUI_Qt/screens/SpecCheckerScreen.py

Batch specification template checker.

Reads product codes from an Excel file, navigates to each product in the
pim.bo admin panel, and checks whether the specification template has been
applied (i.e. spec rows exist on the Specifications tab).

Supports multi-browser parallel checking via BrowserSessionManager.
"""

from __future__ import annotations

import time

from PySide6.QtCore import Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QTableWidgetItem
from qfluentwidgets import FluentIcon, isDarkTheme

from GUI_Qt.screens.BasePimboLookupScreen import (
    BasePimboLookupScreen,
    BasePimboLookupWorker,
    DropZoneWidget,
)
from GUI_Qt.styles.theme_config import get_status_text_color, get_text_color
from Managers.PimboProductEditor import PimAutomationError, PimboProductEditor
from Utilities.ProductNavigationHandler import ProductNavigationHandler

__all__ = ["DropZoneWidget", "SpecCheckerWorker", "SpecCheckerScreen"]


class SpecCheckerWorker(BasePimboLookupWorker):
    done = Signal(int, int, int)  # has_specs, no_specs, errors

    STATUS_ERROR_KEY = "speccheck.status.error"
    STATUS_SKIPPED_KEY = "speccheck.status.skipped"
    LOG_INIT_BROWSERS_KEY = "speccheck.log.init_browsers"
    START_LOG_LABEL = "spec check"
    DIRTY_FORM_MESSAGE = (
        "Atidaryta forma turi neišsaugotų pakeitimų; tikrinimas jos neatmes."
    )

    def __init__(self, main_window, codes: list[str], browser_count: int = 1):
        super().__init__(main_window, codes, browser_count)
        self._has_specs = 0
        self._no_specs = 0

    def _emit_no_session_done(self, total: int):
        self.done.emit(0, 0, total)

    def _emit_done(self):
        self.done.emit(self._has_specs, self._no_specs, self._errors)

    def _prepare_driver(self, driver):
        nav = ProductNavigationHandler(driver, logger=self.main.logger)
        nav.set_retry_callback(lambda op: False)
        return nav

    def _check_one(self, idx: int, code: str, driver, nav):
        from selenium.common.exceptions import TimeoutException

        tr = self.main.i18n.tr
        total = len(self.codes)
        code_upper = code.strip().upper()

        is_dup = False
        prev_status = ""
        with self._lock:
            if code_upper in self._seen:
                prev_status, _ = self._seen[code_upper]
                self._processed_count += 1
                is_dup = True
        if is_dup:
            self.row_update.emit(idx, tr("speccheck.status.duplicate"), prev_status)
            self.log.emit(
                f"[{idx + 1}/{total}] {code} — {tr('speccheck.status.duplicate')}"
            )
            self._emit_progress()
            return

        t0 = time.perf_counter()
        self.row_update.emit(idx, tr("batchdesc.status.running"), "")
        self.log.emit(f"[{idx + 1}/{total}] {tr('speccheck.log.checking', code=code)}")

        notes_parts: list[str] = []

        try:
            clicked_leave = self._ensure_products_page(driver)
            if clicked_leave:
                notes_parts.append(tr("speccheck.note.left_unsaved"))

            try:
                nav.navigate_to_product("", code)
            except ValueError:
                status = tr("speccheck.status.not_found")
                notes = " / ".join(notes_parts) if notes_parts else ""
                with self._lock:
                    self._seen[code_upper] = (status, notes)
                    self._errors += 1
                self.row_update.emit(idx, status, notes)
                self.log.emit(f"[{idx + 1}/{total}] {code} — {status}")
                self._record_elapsed(t0)
                return

            try:
                editor = PimboProductEditor(driver, self.main.logger)
                editor.open_section("specifications")
            except (PimAutomationError, TimeoutException):
                status = tr("speccheck.status.no_specs_tab")
                notes = " / ".join(notes_parts) if notes_parts else ""
                with self._lock:
                    self._seen[code_upper] = (status, notes)
                    self._errors += 1
                self.row_update.emit(idx, status, notes)
                self.log.emit(f"[{idx + 1}/{total}] {code} — {status}")
                self._record_elapsed(t0)
                return

            if editor.specification_field_count() > 0:
                status = tr("speccheck.status.has_specs")
                with self._lock:
                    self._has_specs += 1
            else:
                status = tr("speccheck.status.no_specs")
                with self._lock:
                    self._no_specs += 1

            notes = " / ".join(notes_parts) if notes_parts else ""
            with self._lock:
                self._seen[code_upper] = (status, notes)
            self.row_update.emit(idx, status, notes)
            self.log.emit(f"[{idx + 1}/{total}] {code} — {status}")

        except Exception as e:
            status = f"{tr('speccheck.status.error')}: {e}"
            notes = " / ".join(notes_parts) if notes_parts else ""
            with self._lock:
                self._seen[code_upper] = (status, notes)
                self._errors += 1
            self.row_update.emit(idx, status, notes)
            self.log.emit(f"[{idx + 1}/{total}] {code} — {status}")

        self._record_elapsed(t0)


class SpecCheckerScreen(BasePimboLookupScreen):
    SCREEN_NAME = "SpecCheckerScreen"
    HEADER_ICON = FluentIcon.CHECKBOX
    TR_PREFIX = "speccheck"
    WORKER_CLASS = SpecCheckerWorker
    LOG_TAG = "SpecChecker"
    TRACKER_KIND = "spec_scanner"
    TRACKER_SCREEN = "spec_checker"
    TEMPLATE_FILENAME = "spec_checker_template.xlsx"
    EXPORT_FILE_PREFIX = "spec_check_results"
    EXPORT_COL_D_HEADER = "Notes"
    EXPORT_COL_D_WIDTH = 30
    COL_D_TR_KEY = "speccheck.col.notes"

    def _on_row_update(self, row: int, status: str, notes: str):
        tr = self.tr
        item = QTableWidgetItem(status)

        if status == tr("speccheck.status.has_specs"):
            item.setForeground(QColor(get_status_text_color("success", isDarkTheme())))
        elif status == tr("speccheck.status.duplicate"):
            item.setForeground(QColor(get_status_text_color("warning", isDarkTheme())))
        elif status == tr("batchdesc.status.running"):
            item.setForeground(QColor(get_text_color(isDarkTheme(), "secondary")))
        elif status == tr("batchdesc.status.pending"):
            pass
        else:
            item.setForeground(QColor(get_status_text_color("error", isDarkTheme())))

        self._table.setItem(row, 2, item)
        if notes:
            notes_item = QTableWidgetItem(notes)
            notes_item.setForeground(
                QColor(get_status_text_color("warning", isDarkTheme()))
            )
            self._table.setItem(row, 3, notes_item)
        self._table.scrollToItem(item)

    def _on_done(self, has_specs: int, no_specs: int, errors: int):
        total = has_specs + no_specs + errors
        self._finish_run_ui(
            self._t(
                "speccheck.done",
                has=has_specs,
                no=no_specs,
                errors=errors,
                total=total,
            )
        )
