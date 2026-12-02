"""GUI_Qt/screens/NameGetterScreen.py

Batch product name retriever.

Reads product codes from an Excel file, searches each code on the
pim.bo product list via the External ID filter, and extracts the
product name from the results table (td.cell-name).

No navigation into individual product pages is needed — names are
read directly from the list view, making this very fast.
"""

from __future__ import annotations

import time

from PySide6.QtCore import Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QHeaderView, QTableWidgetItem
from qfluentwidgets import FluentIcon, isDarkTheme

from Config.Selectors import ProductListSelectors
from GUI_Qt.screens.BasePimboLookupScreen import (
    BasePimboLookupScreen,
    BasePimboLookupWorker,
    DropZoneWidget,
)
from GUI_Qt.styles.theme_config import get_status_text_color, get_text_color

__all__ = ["DropZoneWidget", "NameGetterWorker", "NameGetterScreen"]


class NameGetterWorker(BasePimboLookupWorker):
    """Searches each code on the product list and extracts the name."""

    done = Signal(int, int)  # found, errors

    STATUS_ERROR_KEY = "namegetter.status.error"
    STATUS_SKIPPED_KEY = "namegetter.status.skipped"
    LOG_INIT_BROWSERS_KEY = "namegetter.log.init_browsers"
    START_LOG_LABEL = "name getter"
    DIRTY_FORM_MESSAGE = (
        "Atidaryta forma turi neišsaugotų pakeitimų; vardų tikrinimas jos neatmes."
    )

    def __init__(self, main_window, codes: list[str], browser_count: int = 1):
        super().__init__(main_window, codes, browser_count)
        self._found = 0

    def _emit_no_session_done(self, total: int):
        self.done.emit(0, total)

    def _emit_done(self):
        self.done.emit(self._found, self._errors)

    def _setup_filter(self, driver) -> None:
        """Wait until the dashboard product search field is ready."""
        from selenium.webdriver.support import expected_conditions as EC
        from selenium.webdriver.support.ui import WebDriverWait

        driver.execute_script("window.scrollTo(0, 0);")
        WebDriverWait(driver, 10).until(
            EC.element_to_be_clickable(ProductListSelectors.SEARCH_NAME)
        )

    def _prepare_driver(self, driver):
        self._ensure_products_page(driver)
        self._setup_filter(driver)
        return None

    def _search_and_get_name(self, code: str, driver) -> str | None:
        """Search for a code using the dashboard search and return the name."""
        from selenium.common.exceptions import TimeoutException
        from selenium.webdriver.common.keys import Keys
        from selenium.webdriver.support import expected_conditions as EC
        from selenium.webdriver.support.ui import WebDriverWait

        search_input = WebDriverWait(driver, 5).until(
            EC.element_to_be_clickable(ProductListSelectors.SEARCH_NAME)
        )
        previous_rows = tuple(
            row.text for row in driver.find_elements(*ProductListSelectors.PRODUCT_ROWS)
        )
        search_input.send_keys(Keys.CONTROL, "a")
        search_input.send_keys(code)
        search_input.send_keys(Keys.ENTER)

        def exact_result_loaded(current_driver):
            exact = current_driver.find_elements(
                *ProductListSelectors.product_row_by_code(code)
            )
            current_rows = tuple(
                row.text
                for row in current_driver.find_elements(*ProductListSelectors.PRODUCT_ROWS)
            )
            return exact[0] if exact else (False if current_rows == previous_rows else False)

        try:
            row = WebDriverWait(driver, 8).until(exact_result_loaded)
        except TimeoutException:
            return None

        try:
            name_element = row.find_element(
                *ProductListSelectors.product_link_by_brand("")
            )
            return name_element.text.strip()
        except Exception:
            return None

    def _check_one(self, idx: int, code: str, driver, _context=None):
        tr = self.main.i18n.tr
        total = len(self.codes)
        code_upper = code.strip().upper()

        is_dup = False
        prev_name = ""
        with self._lock:
            if code_upper in self._seen:
                _, prev_name = self._seen[code_upper]
                self._processed_count += 1
                is_dup = True
        if is_dup:
            self.row_update.emit(idx, tr("namegetter.status.duplicate"), prev_name)
            self.log.emit(
                f"[{idx + 1}/{total}] {code} — {tr('namegetter.status.duplicate')}"
            )
            self._emit_progress()
            return

        t0 = time.perf_counter()
        self.row_update.emit(idx, tr("batchdesc.status.running"), "")
        self.log.emit(f"[{idx + 1}/{total}] {tr('namegetter.log.searching', code=code)}")

        try:
            name = self._search_and_get_name(code, driver)
            if name:
                status = tr("namegetter.status.found")
                with self._lock:
                    self._seen[code_upper] = (status, name)
                    self._found += 1
                self.row_update.emit(idx, status, name)
                self.log.emit(f"[{idx + 1}/{total}] {code} — {name}")
            else:
                status = tr("namegetter.status.not_found")
                with self._lock:
                    self._seen[code_upper] = (status, "")
                    self._errors += 1
                self.row_update.emit(idx, status, "")
                self.log.emit(f"[{idx + 1}/{total}] {code} — {status}")
        except Exception as e:
            status = f"{tr('namegetter.status.error')}: {e}"
            with self._lock:
                self._seen[code_upper] = (status, "")
                self._errors += 1
            self.row_update.emit(idx, status, "")
            self.log.emit(f"[{idx + 1}/{total}] {code} — {status}")

        self._record_elapsed(t0)


class NameGetterScreen(BasePimboLookupScreen):
    SCREEN_NAME = "NameGetterScreen"
    HEADER_ICON = FluentIcon.SEARCH
    TR_PREFIX = "namegetter"
    WORKER_CLASS = NameGetterWorker
    LOG_TAG = "NameGetter"
    TRACKER_KIND = "name_scanner"
    TRACKER_SCREEN = "product_lookup"
    TEMPLATE_FILENAME = "name_getter_template.xlsx"
    EXPORT_FILE_PREFIX = "product_names"
    EXPORT_COL_D_HEADER = "Name"
    EXPORT_COL_D_WIDTH = 60
    COL_D_TR_KEY = "namegetter.col.name"

    def _configure_table_columns(self):
        header = self._table.horizontalHeader()
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self._table.setColumnWidth(1, 160)
        self._table.setColumnWidth(2, 130)

    def _on_row_update(self, row: int, status: str, name: str):
        tr = self.tr
        item = QTableWidgetItem(status)

        if status == tr("namegetter.status.found"):
            item.setForeground(QColor(get_status_text_color("success", isDarkTheme())))
        elif status == tr("namegetter.status.duplicate"):
            item.setForeground(QColor(get_status_text_color("warning", isDarkTheme())))
        elif status == tr("batchdesc.status.running"):
            item.setForeground(QColor(get_text_color(isDarkTheme(), "secondary")))
        elif status == tr("batchdesc.status.pending"):
            pass
        else:
            item.setForeground(QColor(get_status_text_color("error", isDarkTheme())))

        self._table.setItem(row, 2, item)
        if name:
            self._table.setItem(row, 3, QTableWidgetItem(name))
        self._table.scrollToItem(item)

    def _on_done(self, found: int, errors: int):
        total = found + errors
        self._finish_run_ui(
            self._t("namegetter.done", found=found, errors=errors, total=total)
        )
