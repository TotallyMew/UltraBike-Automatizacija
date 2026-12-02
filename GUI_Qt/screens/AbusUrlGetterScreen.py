"""GUI_Qt/screens/AbusUrlGetterScreen.py

Looks up ABUS product URLs from UltraBike or bare ABUS product codes.
"""

from __future__ import annotations

import re
import time
from urllib.parse import quote_plus, urljoin

from Config.Selectors import AbusSelectors
from GUI_Qt.screens.BaseBrandUrlGetterScreen import (
    BaseBrandUrlGetterScreen,
    BaseBrandUrlGetterWorker,
)


def extract_abus_code(raw_code: str) -> str:
    """Extract the bare ABUS code from UB-prefixed or plain values."""
    value = (raw_code or "").strip()
    ub_match = re.search(r"\bUB-([A-Za-z0-9]+)", value, re.IGNORECASE)
    if ub_match:
        return ub_match.group(1)
    token_match = re.search(r"[A-Za-z0-9]{4,}", value)
    return token_match.group(0) if token_match else value


class AbusUrlGetterWorker(BaseBrandUrlGetterWorker):
    COOKIE_BUTTON_CANDIDATES = AbusSelectors.COOKIE_BUTTON_CANDIDATES

    def _lookup_urls(self, search_code: str) -> list[str]:
        search_url = AbusSelectors.SEARCH_URL.format(query=quote_plus(search_code))
        self.log.emit(f"Opening {search_url}")
        self._navigate_to(search_url)
        self._accept_cookies()
        urls = self._wait_for_search_results(search_code)
        if urls or self._has_no_results():
            return urls

        self._navigate_to(AbusSelectors.BASE_URL)
        self._accept_cookies()
        return self._search_with_page_ui(search_code)

    def _wait_for_search_results(self, search_code: str) -> list[str]:
        from selenium.webdriver.support.ui import WebDriverWait

        try:
            WebDriverWait(self.driver, 8).until(
                lambda d: self._collect_matching_urls(search_code) or self._has_no_results()
            )
        except Exception:
            pass
        return self._collect_matching_urls(search_code)

    def _search_with_page_ui(self, search_code: str) -> list[str]:
        from selenium.webdriver.common.keys import Keys
        from selenium.webdriver.support import expected_conditions as EC
        from selenium.webdriver.support.ui import WebDriverWait

        input_el = None

        for locator in AbusSelectors.SEARCH_INPUT_CANDIDATES:
            try:
                input_el = WebDriverWait(self.driver, 2).until(
                    EC.visibility_of_element_located(locator)
                )
                break
            except Exception:
                continue

        if input_el is None:
            for locator in AbusSelectors.SEARCH_OPEN_CANDIDATES:
                try:
                    opener = WebDriverWait(self.driver, 2).until(
                        EC.element_to_be_clickable(locator)
                    )
                    self.driver.execute_script("arguments[0].click();", opener)
                    time.sleep(0.3)
                    for input_locator in AbusSelectors.SEARCH_INPUT_CANDIDATES:
                        try:
                            input_el = WebDriverWait(self.driver, 2).until(
                                EC.visibility_of_element_located(input_locator)
                            )
                            break
                        except Exception:
                            continue
                    if input_el is not None:
                        break
                except Exception:
                    continue

        if input_el is None:
            return []

        try:
            input_el.clear()
        except Exception:
            pass
        input_el.send_keys(search_code)
        time.sleep(0.2)

        clicked_show_all = False
        for locator in AbusSelectors.SHOW_ALL_RESULTS:
            try:
                button = WebDriverWait(self.driver, 2).until(
                    EC.element_to_be_clickable(locator)
                )
                self.driver.execute_script("arguments[0].click();", button)
                clicked_show_all = True
                break
            except Exception:
                continue

        if not clicked_show_all:
            input_el.send_keys(Keys.ENTER)

        try:
            WebDriverWait(self.driver, 6).until(
                lambda d: self._collect_matching_urls(search_code) or self._has_no_results()
            )
        except Exception:
            pass

        return self._collect_matching_urls(search_code)

    def _collect_matching_urls(self, search_code: str) -> list[str]:
        seen = set()
        exact_matches = []
        fallback_matches = []
        lowered_code = search_code.lower()

        try:
            cards = self.driver.find_elements(*AbusSelectors.PRODUCT_CARD)
        except Exception:
            cards = []

        if not cards:
            try:
                cards = self.driver.find_elements(*AbusSelectors.PRODUCT_LINK)
            except Exception:
                cards = []

        for card in cards:
            try:
                href = (card.get_attribute("href") or "").strip()
                text = (card.text or "").strip()
                title = (card.get_attribute("title") or "").strip()
                outer_html = (card.get_attribute("outerHTML") or "").strip()
            except Exception:
                continue

            if not href:
                continue

            url = urljoin(AbusSelectors.BASE_URL, href)
            if url in seen:
                continue

            seen.add(url)
            fallback_matches.append(url)

            haystack = " ".join([url, text, title, outer_html]).lower()
            if lowered_code in haystack or f"/product/{lowered_code}" in url.lower():
                exact_matches.append(url)

        if exact_matches:
            return exact_matches
        if len(fallback_matches) == 1:
            return fallback_matches

        return fallback_matches

    def _has_no_results(self) -> bool:
        try:
            return any(
                el.is_displayed() for el in self.driver.find_elements(*AbusSelectors.NO_RESULTS)
            )
        except Exception:
            return False


class AbusUrlGetterScreen(BaseBrandUrlGetterScreen):
    SCREEN_NAME = "AbusUrlGetterScreen"
    TR_PREFIX = "abusurl"
    WORKER_CLASS = AbusUrlGetterWorker
    LOG_TAG = "AbusUrlGetter"
    TRACKER_SCREEN = "abus_url_getter"
    EXPORT_FILE_PREFIX = "abus_urls"
    EXPORT_SHEET_TITLE = "ABUS URLs"
    EXPORT_COL_C_WIDTH = 16
    TABLE_COL_WIDTHS = (170, 140, 130)

    def _parse_code_row(self, original_code: str) -> dict[str, str]:
        return {
            "original_code": original_code,
            "search_code": extract_abus_code(original_code),
        }
