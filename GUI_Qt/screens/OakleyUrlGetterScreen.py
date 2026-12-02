"""GUI_Qt/screens/OakleyUrlGetterScreen.py

Looks up Oakley product URLs from UltraBike product codes.
"""

from __future__ import annotations

import re
from urllib.parse import quote_plus, urljoin

from Config.Selectors import OakleySelectors
from GUI_Qt.screens.BaseBrandUrlGetterScreen import (
    BaseBrandUrlGetterScreen,
    BaseBrandUrlGetterWorker,
)


def extract_oakley_code(raw_code: str) -> str:
    """Extract OO9208-4738 from UB-OO9208-4738."""
    value = (raw_code or "").strip()
    ub_match = re.search(r"\bUB-(.+)$", value, re.IGNORECASE)
    if ub_match:
        return ub_match.group(1).strip()
    return value


class OakleyUrlGetterWorker(BaseBrandUrlGetterWorker):
    COOKIE_BUTTON_CANDIDATES = OakleySelectors.COOKIE_BUTTON_CANDIDATES

    def _lookup_urls(self, search_code: str) -> list[str]:
        target_url = OakleySelectors.SEARCH_URL.format(query=quote_plus(search_code))
        self.log.emit(f"Opening {target_url}")
        self._navigate_to(target_url)
        self._accept_cookies()

        urls = self._wait_for_search_results(search_code)
        if urls or self._has_no_results():
            return urls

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

        try:
            opener = WebDriverWait(self.driver, 3).until(
                EC.element_to_be_clickable(OakleySelectors.SEARCH_OPEN)
            )
            self.driver.execute_script("arguments[0].click();", opener)
        except Exception:
            pass

        input_el = WebDriverWait(self.driver, 5).until(
            EC.visibility_of_element_located(OakleySelectors.SEARCH_INPUT)
        )
        try:
            input_el.clear()
        except Exception:
            pass
        input_el.send_keys(search_code)

        try:
            submit = self.driver.find_element(*OakleySelectors.SEARCH_SUBMIT)
            self.driver.execute_script("arguments[0].click();", submit)
        except Exception:
            input_el.send_keys(Keys.ENTER)

        return self._wait_for_search_results(search_code)

    def _collect_matching_urls(self, search_code: str) -> list[str]:
        seen = set()
        exact_matches = []
        fallback_matches = []

        lowered_code = search_code.lower().strip()
        compact_code = re.sub(r"[^a-z0-9]", "", lowered_code)

        try:
            tiles = self.driver.find_elements("css selector", ".prod-tile")
        except Exception:
            tiles = []

        for tile in tiles:
            try:
                if not tile.is_displayed():
                    continue
            except Exception:
                pass

            try:
                sku = (tile.get_attribute("data-ct-sku") or "").strip()
                upc = (tile.get_attribute("data-ct-upc") or "").strip()
                name = (tile.get_attribute("data-ct-name") or "").strip()
                html = (tile.get_attribute("outerHTML") or "").strip()
            except Exception:
                sku = ""
                upc = ""
                name = ""
                html = ""

            href = ""
            for selector in [
                "a.product-name[href*='/product/']",
                "a.product-url[href*='/product/']",
                "a.preview_image[href*='/product/']",
                "a[href*='/product/']",
            ]:
                try:
                    link = tile.find_element("css selector", selector)
                    href = (link.get_attribute("href") or "").strip()
                    if href:
                        break
                except Exception:
                    continue

            if not href:
                try:
                    footer_href = (
                        tile.find_element("css selector", ".prod-tile_footer").get_attribute(
                            "data-href"
                        )
                        or ""
                    )
                    href = footer_href.strip()
                except Exception:
                    href = ""

            if not href:
                continue

            url = urljoin(OakleySelectors.BASE_URL, href)
            if url in seen:
                continue

            seen.add(url)
            fallback_matches.append(url)

            haystack = " ".join([sku, upc, name, url, html]).lower()
            compact_haystack = re.sub(r"[^a-z0-9]", "", haystack)

            if lowered_code in haystack or compact_code in compact_haystack:
                exact_matches.append(url)

        if exact_matches:
            return exact_matches
        if fallback_matches:
            return fallback_matches

        try:
            links = self.driver.find_elements(*OakleySelectors.PRODUCT_LINK)
        except Exception:
            links = []

        for link in links:
            try:
                href = (link.get_attribute("href") or "").strip()
                if not href:
                    continue

                url = urljoin(OakleySelectors.BASE_URL, href)
                if url in seen:
                    continue

                seen.add(url)
                fallback_matches.append(url)
            except Exception:
                continue

        return fallback_matches

    def _has_no_results(self) -> bool:
        try:
            visible_tiles = self.driver.find_elements("css selector", ".prod-tile")
            if any(tile.is_displayed() for tile in visible_tiles):
                return False
        except Exception:
            pass

        try:
            lists = self.driver.find_elements(
                "css selector", ".prod-tiles-list[data-items-length]"
            )
            for list_el in lists:
                raw_count = (list_el.get_attribute("data-items-length") or "").strip()
                if raw_count.isdigit() and int(raw_count) > 0:
                    return False
        except Exception:
            pass

        try:
            counter_text = self.driver.find_element(
                "css selector",
                ".search-header-title-container .counter",
            ).text.lower()
            match = re.search(r"(\d+)\s*results?", counter_text)
            if match:
                return int(match.group(1)) == 0
        except Exception:
            pass

        try:
            header_text = self.driver.find_element(
                "css selector",
                ".search-header-title-container",
            ).text.lower()
            match = re.search(r"\((\d+)\s*results?\)", header_text)
            if match:
                return int(match.group(1)) == 0
        except Exception:
            pass

        try:
            return any(
                el.is_displayed()
                for el in self.driver.find_elements(*OakleySelectors.NO_RESULTS)
            )
        except Exception:
            return False


class OakleyUrlGetterScreen(BaseBrandUrlGetterScreen):
    SCREEN_NAME = "OakleyUrlGetterScreen"
    TR_PREFIX = "oakleyurl"
    WORKER_CLASS = OakleyUrlGetterWorker
    LOG_TAG = "OakleyUrlGetter"
    TRACKER_SCREEN = "oakley_url_getter"
    EXPORT_FILE_PREFIX = "oakley_urls"
    EXPORT_SHEET_TITLE = "Oakley URLs"
    EXPORT_COL_C_WIDTH = 18
    TABLE_COL_WIDTHS = (180, 150, 130)

    def _parse_code_row(self, original_code: str) -> dict[str, str]:
        return {
            "original_code": original_code,
            "search_code": extract_oakley_code(original_code),
        }
