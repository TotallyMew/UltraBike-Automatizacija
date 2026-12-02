"""GUI_Qt/screens/CastelliUrlGetterScreen.py

Looks up Castelli product URLs from UltraBike product codes.
"""

from __future__ import annotations

import re
import time
from urllib.parse import quote_plus

from Config.Selectors import CastelliSelectors
from GUI_Qt.screens.BaseBrandUrlGetterScreen import (
    BaseBrandUrlGetterScreen,
    BaseBrandUrlGetterWorker,
)


def extract_castelli_code(raw_code: str) -> str:
    """Extract 4401237 from UB-4401237-002."""
    value = (raw_code or "").strip()
    match = re.search(r"UB-(\d+)-", value, re.IGNORECASE)
    if match:
        return match.group(1)
    digits = re.search(r"\d{6,}", value)
    return digits.group(0) if digits else value


def extract_castelli_color(raw_code: str) -> str:
    """Extract 002 from UB-4401237-002."""
    value = (raw_code or "").strip()
    match = re.search(r"UB-\d+-([A-Za-z0-9]+)", value, re.IGNORECASE)
    return match.group(1) if match else ""


class CastelliUrlGetterWorker(BaseBrandUrlGetterWorker):
    COOKIE_BUTTON_CANDIDATES = CastelliSelectors.COOKIE_BUTTON_CANDIDATES

    def _lookup_row(self, row: dict[str, str]) -> tuple[str, list[str]]:
        return self._lookup_urls(row["search_code"], row.get("color_code", ""))

    def _lookup_urls(self, search_code: str, color_code: str = "") -> tuple[str, list[str]]:
        target_url = CastelliSelectors.SEARCH_URL.format(query=quote_plus(search_code))
        self.log.emit(f"Opening {target_url}")
        self._navigate_to(target_url)
        self._dismiss_castelli_overlays()

        # The country chooser can redirect after "Choose"; return to the exact
        # search URL once overlays are gone.
        if search_code not in (self.driver.current_url or ""):
            self._navigate_to(target_url)
            self._dismiss_castelli_overlays()

        return self._wait_for_result(search_code, color_code)

    def _dismiss_castelli_overlays(self):
        """Dismiss cookies/country popups in whichever order they appear."""
        for _ in range(3):
            changed = False
            if self._accept_cookies():
                changed = True
            if self._handle_country_modal():
                changed = True
            if self._accept_cookies():
                changed = True
            if not changed:
                break

    def _handle_country_modal(self) -> bool:
        from selenium.webdriver.support.ui import Select

        try:
            country_elements = self.driver.find_elements(*CastelliSelectors.COUNTRY_SELECT)
            if not country_elements:
                return False
            country_select = country_elements[0]
            if not country_select.is_displayed():
                return False
        except Exception:
            return False

        try:
            Select(country_select).select_by_value("LT")
        except Exception:
            pass

        try:
            language_select = self.driver.find_element(*CastelliSelectors.LANGUAGE_SELECT)
            Select(language_select).select_by_value("en")
        except Exception:
            pass

        try:
            for choose_btn in self.driver.find_elements(
                *CastelliSelectors.COUNTRY_CHOOSE_BUTTON
            ):
                if choose_btn.is_displayed() and choose_btn.is_enabled():
                    self.driver.execute_script("arguments[0].click();", choose_btn)
                    time.sleep(0.5)
                    return True
        except Exception:
            pass
        return False

    def _open_search_box(self):
        from selenium.webdriver.support import expected_conditions as EC
        from selenium.webdriver.support.ui import WebDriverWait

        try:
            WebDriverWait(self.driver, 2).until(
                EC.visibility_of_element_located(CastelliSelectors.SEARCH_INPUT)
            )
            return
        except Exception:
            pass

        for locator in CastelliSelectors.SEARCH_OPEN_CANDIDATES:
            try:
                opener = WebDriverWait(self.driver, 2).until(
                    EC.element_to_be_clickable(locator)
                )
                self.driver.execute_script("arguments[0].click();", opener)
                WebDriverWait(self.driver, 4).until(
                    EC.visibility_of_element_located(CastelliSelectors.SEARCH_INPUT)
                )
                return
            except Exception:
                continue

        raise RuntimeError("Castelli search field was not found")

    def _wait_for_result(self, search_code: str, color_code: str = "") -> tuple[str, list[str]]:
        from selenium.webdriver.support.ui import WebDriverWait

        time.sleep(0.5)

        try:
            result = WebDriverWait(self.driver, 6).until(
                lambda d: (
                    d.find_elements(*CastelliSelectors.PRODUCT_LINK)
                    or d.find_elements(*CastelliSelectors.NO_RESULTS)
                )
            )
        except Exception:
            return "Not found", []

        product_links = self.driver.find_elements(*CastelliSelectors.PRODUCT_LINK)
        if product_links:
            return self._select_matching_urls(product_links, search_code, color_code)

        _ = result
        return "Not found", []

    def _select_matching_urls(
        self, links, search_code: str, color_code: str = ""
    ) -> tuple[str, list[str]]:
        base_urls = []
        matched_urls = []
        seen = set()
        match_token = f"{search_code}_{color_code}_".lower() if color_code else ""

        for link in links:
            url = (link.get_attribute("href") or "").strip()
            if not url or url in seen:
                continue

            seen.add(url)

            # Castelli reuses onclick productClick data across color slides, so
            # match only against the actual href/title variant code.
            haystack = " ".join([
                url,
                link.get_attribute("title") or "",
            ]).lower()

            if search_code.lower() in haystack:
                base_urls.append(url)

            if match_token and match_token in haystack:
                matched_urls.append(url)

        if matched_urls:
            return "Found", [matched_urls[0]]

        if color_code and base_urls:
            return "Not found second part", []

        if base_urls:
            return ("Found" if len(base_urls) == 1 else "Multiple results"), base_urls

        return "Not found", []


class CastelliUrlGetterScreen(BaseBrandUrlGetterScreen):
    SCREEN_NAME = "CastelliUrlGetterScreen"
    TR_PREFIX = "castelliurl"
    WORKER_CLASS = CastelliUrlGetterWorker
    LOG_TAG = "CastelliUrlGetter"
    TRACKER_SCREEN = "castelli_url_getter"
    EXPORT_FILE_PREFIX = "castelli_urls"
    EXPORT_SHEET_TITLE = "Castelli URLs"
    EXPORT_COL_C_WIDTH = 16
    TABLE_COL_WIDTHS = (170, 140, 130)

    def _parse_code_row(self, original_code: str) -> dict[str, str]:
        return {
            "original_code": original_code,
            "search_code": extract_castelli_code(original_code),
            "color_code": extract_castelli_color(original_code),
        }
