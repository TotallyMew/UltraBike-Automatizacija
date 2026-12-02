"""Public kross.pl catalogue discovery, product parsing, image download, and dimensions capture."""

from __future__ import annotations

import html
import re
import time
from io import BytesIO
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence
from urllib.parse import quote, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from .dimensions import (
    KrossDimensionsNotAvailable,
    SIZE_CHART_IMAGE_NAME,
    capture_kross_dimensions_table,
)
from .models import (
    IMAGE_SUFFIXES,
    MIN_KROSS_PRODUCT_PHOTO_LONG_EDGE,
    KrossProductData,
    _clean,
    normalize_sku,
)


class KrossPublicCatalog:
    """Read KROSS public product pages and download their product images."""

    def __init__(
        self,
        session: requests.Session | None = None,
        *,
        timeout: float = 30.0,
        browser_driver: Any | None = None,
    ) -> None:
        self.session = session or requests.Session()
        self.timeout = timeout
        self.browser_driver = browser_driver
        self.session.headers.setdefault(
            "User-Agent",
            "UltraBike KROSS catalogue assistant/1.0 (+https://ultrabike.lt)",
        )

    def _get(self, url: str) -> requests.Response:
        response = self.session.get(url, timeout=self.timeout)
        response.raise_for_status()
        return response

    @staticmethod
    def _absolute(base_url: str, value: str) -> str:
        return urljoin(base_url, str(value or "").strip())

    @staticmethod
    def _hosted_by_kross(value: str) -> bool:
        parsed = urlparse(value)
        return parsed.scheme == "https" and parsed.netloc.casefold().endswith("kross.pl")

    @classmethod
    def _is_product_url(cls, value: str) -> bool:
        if not cls._hosted_by_kross(value):
            return False
        path = urlparse(value).path.rstrip("/").casefold()
        if not path or path.startswith("/catalogsearch/result"):
            return False
        return not any(
            path.startswith(prefix)
            for prefix in (
                "/customer",
                "/checkout",
                "/cart",
                "/wishlist",
                "/blog",
                "/kontakt",
                "/uslugi",
                "/salony-firmowe",
                "/mapa-sklepow",
            )
        )

    @staticmethod
    def _dismiss_browser_overlays(driver: Any) -> None:
        """Dismiss KROSS cookie/newsletter layers without retaining elements."""

        from selenium.webdriver.common.by import By

        selectors = (
            "#CybotCookiebotDialogBodyButtonDecline",
            "#CybotCookiebotDialogBodyLevelButtonLevelOptinAllowAll",
            "#onetrust-reject-all-handler",
            "#onetrust-accept-btn-handler",
        )
        text_labels = (
            "Nie, dziękuję",
            "Nie, dziekuje",
            "Odmowa",
            "Zezwól na wszystkie",
            "Akceptuję",
            "Akceptuj",
        )
        for _attempt in range(3):
            clicked = False
            for selector in selectors:
                try:
                    elements = driver.find_elements(By.CSS_SELECTOR, selector)
                except Exception:
                    elements = []
                for element in elements:
                    try:
                        if element.is_displayed():
                            driver.execute_script("arguments[0].click();", element)
                            clicked = True
                            break
                    except Exception:
                        continue
                if clicked:
                    break
            if not clicked:
                for label in text_labels:
                    literal = label.replace("'", "\\'")
                    try:
                        elements = driver.find_elements(
                            By.XPATH,
                            f"//button[contains(normalize-space(.), '{literal}')]|"
                            f"//*[@role='button' and contains(normalize-space(.), '{literal}') ]",
                        )
                    except Exception:
                        elements = []
                    for element in elements:
                        try:
                            if element.is_displayed():
                                driver.execute_script("arguments[0].click();", element)
                                clicked = True
                                break
                        except Exception:
                            continue
                    if clicked:
                        break
            if not clicked:
                break
            time.sleep(0.2)

        # The direct Magento search does not require either overlay. Hiding a
        # leftover known layer is a safe final fallback for browser automation.
        try:
            driver.execute_script(
                """
                for (const selector of [
                  '#CybotCookiebotDialog', '#CybotCookiebotDialogBodyUnderlay',
                  'div.snrs-modal', '#snrs-wp-subscriber'
                ]) {
                  for (const node of document.querySelectorAll(selector)) {
                    node.style.setProperty('display', 'none', 'important');
                  }
                }
                document.documentElement.style.removeProperty('overflow');
                document.body.style.removeProperty('overflow');
                """
            )
        except Exception:
            pass

    def _page_contains_sku(self, url: str, sku: str) -> bool:
        try:
            response = self._get(url)
        except requests.RequestException:
            return False
        text = normalize_sku(
            BeautifulSoup(response.text, "html.parser").get_text(" ", strip=True)
        )
        return normalize_sku(sku) in text

    @staticmethod
    def _visible(elements: Iterable[Any]) -> list[Any]:
        visible: list[Any] = []
        for element in elements:
            try:
                if element.is_displayed():
                    visible.append(element)
            except Exception:
                continue
        return visible

    def _find_product_url_in_browser(self, sku: str) -> tuple[str, str]:
        """Use Magento's direct search URL, avoiding the blocked search widget."""

        driver = self.browser_driver
        if driver is None:
            return "", ""
        sku = normalize_sku(sku)
        lookup_timeout = min(max(float(self.timeout), 1.0), 12.0)
        try:
            driver.set_page_load_timeout(lookup_timeout)
        except Exception:
            pass
        search_url = f"https://kross.pl/catalogsearch/result/?q={quote(sku)}"
        try:
            driver.get(search_url)
        except Exception:
            # Firefox can report a page-load timeout after the useful search DOM
            # is already present.  Inspect that partial page before giving up.
            pass
        self._dismiss_browser_overlays(driver)
        deadline = time.monotonic() + lookup_timeout
        while time.monotonic() < deadline:
            current_url = str(driver.current_url or "")
            try:
                page_html = str(driver.page_source or "")
                page_text = normalize_sku(page_html)
            except Exception:
                page_html = ""
                page_text = ""
            if self._is_product_url(current_url) and sku in page_text:
                try:
                    title = _clean(driver.title)
                except Exception:
                    title = ""
                return current_url, title
            if "BRAKWYNIKOWWYSZUKIWANIA" in page_text:
                return "", ""
            # Some KROSS searches show a result tile instead of redirecting.
            # Open likely product tiles in the browser and validate their page
            # against the exact SKU, avoiding slow serial requests in the
            # background while the old geometry page remains visible.
            if page_html:
                soup = BeautifulSoup(page_html, "html.parser")
                links: list[tuple[int, str, str]] = []
                seen: set[str] = set()
                for anchor in soup.select("a[href]"):
                    href = self._absolute(
                        current_url or search_url, anchor.get("href", "")
                    )
                    if href in seen or not self._is_product_url(href):
                        continue
                    parent = anchor.find_parent(
                        class_=re.compile(r"product|item|tile", re.IGNORECASE)
                    )
                    if parent is None:
                        continue
                    parent_text = normalize_sku(parent.get_text(" ", strip=True))
                    title = _clean(anchor.get_text(" ", strip=True))
                    image = anchor.select_one("img[alt]")
                    if not title and image is not None:
                        title = _clean(image.get("alt"))
                    seen.add(href)
                    links.append((0 if sku in parent_text else 1, href, title))
                if links:
                    for _priority, href, title in sorted(links)[:8]:
                        try:
                            driver.get(href)
                        except Exception:
                            pass
                        try:
                            candidate_url = str(driver.current_url or href)
                            candidate_text = normalize_sku(driver.page_source)
                        except Exception:
                            continue
                        if (
                            self._is_product_url(candidate_url)
                            and sku in candidate_text
                        ):
                            try:
                                browser_title = _clean(driver.title)
                            except Exception:
                                browser_title = ""
                            return candidate_url, browser_title or title
                    return "", ""
            time.sleep(0.15)
        return "", ""

    def find_product_url(self, sku: str) -> tuple[str, str]:
        """Find and validate one KROSS product page for ``sku``.

        Direct search URLs are tried first to keep discovery fast.  Every
        candidate is validated against the product page, so stale result cards
        and generic category pages cannot become upload targets.
        """

        sku = normalize_sku(sku)
        if not sku:
            return "", ""
        # With a connected browser, move away from the preceding geometry page
        # immediately.  Previously the browser appeared frozen there while up
        # to five background HTTP searches each waited on a network timeout.
        if self.browser_driver is not None:
            return self._find_product_url_in_browser(sku)
        candidates = (
            f"https://kross.pl/catalogsearch/result/?q={sku}",
            f"https://kross.pl/szukaj?query={sku}",
            f"https://kross.pl/search?query={sku}",
            f"https://kross.pl/search?q={sku}",
            f"https://kross.pl/search?search={sku}",
        )
        for search_url in candidates:
            try:
                response = self._get(search_url)
            except requests.RequestException:
                continue
            soup = BeautifulSoup(response.text, "html.parser")
            response_url = str(response.url or search_url)
            page_text = normalize_sku(soup.get_text(" ", strip=True))
            if self._is_product_url(response_url) and sku in page_text:
                return response_url, self._first_text(soup, ("main h1", "h1", "title"))
            links: list[tuple[int, str, str]] = []
            for anchor in soup.select("a[href]"):
                href = self._absolute(
                    response.url or search_url, anchor.get("href", "")
                )
                if not self._hosted_by_kross(href):
                    continue
                path = urlparse(href).path.rstrip("/").casefold()
                if not path or path in {"/", "/konto", "/koszyk", "/kontakt"}:
                    continue
                title = _clean(anchor.get_text(" ", strip=True))
                image = anchor.select_one("img[alt]")
                if not title and image is not None:
                    title = _clean(image.get("alt"))
                parent = anchor.find_parent(
                    class_=re.compile(r"product|item|tile", re.IGNORECASE)
                )
                parent_text = (
                    normalize_sku(parent.get_text(" ", strip=True)) if parent else ""
                )
                priority = 0 if sku in parent_text else 1 if parent is not None else 2
                if href not in {item[1] for item in links}:
                    links.append((priority, href, title))
            for _priority, href, title in sorted(links)[:80]:
                if self._page_contains_sku(href, sku):
                    return href, title
        return self._find_product_url_in_browser(sku)

    @staticmethod
    def _first_text(soup: BeautifulSoup, selectors: Sequence[str]) -> str:
        for selector in selectors:
            element = soup.select_one(selector)
            if element is not None:
                value = _clean(element.get_text(" ", strip=True))
                if value:
                    return value
        return ""

    @staticmethod
    def _html_fragment(element: Any) -> str:
        if element is None:
            return ""
        for unwanted in element.select("script, style, noscript"):
            unwanted.decompose()
        return str(element).strip()

    @staticmethod
    def _product_image_asset_key(image_url: str) -> str:
        """Collapse Magento full/thumbnail cache variants of the same asset."""

        path = urlparse(image_url).path
        match = re.search(
            r"/media/catalog/product/cache/[^/]+/(.+)$",
            path,
            flags=re.IGNORECASE,
        )
        return (match.group(1) if match else path).casefold()

    def _valid_product_image_urls(
        self,
        page_url: str,
        raw_urls: Iterable[str],
    ) -> list[str]:
        images: list[str] = []
        seen_assets: set[str] = set()
        for raw_url in raw_urls:
            image_url = self._absolute(page_url, raw_url)
            path = urlparse(image_url).path.casefold()
            asset_key = self._product_image_asset_key(image_url)
            if (
                self._hosted_by_kross(image_url)
                and path.endswith(IMAGE_SUFFIXES)
                and not path.endswith("/view.png")
                and asset_key not in seen_assets
            ):
                seen_assets.add(asset_key)
                images.append(image_url)
        return images

    def _product_gallery_images(self, soup: BeautifulSoup, page_url: str) -> list[str]:
        """Return only full-resolution product gallery sources, in display order."""

        gallery_sources = (
            (".kross-gallery-slide[data-large-src]", "data-large-src"),
            ("a.orbitvu-gallery-item-link[data-big_src]", "data-big_src"),
            ("[data-zoom-image]", "data-zoom-image"),
        )
        for selector, attribute in gallery_sources:
            images = self._valid_product_image_urls(
                page_url,
                (element.get(attribute) or "" for element in soup.select(selector)),
            )
            if images:
                return images

        # A single social-preview image is safer than treating carousel
        # thumbnail <img> elements as uploadable product photos.
        preview = soup.select_one("meta[property='og:image'][content]")
        return self._valid_product_image_urls(
            page_url,
            (preview.get("content") if preview is not None else "",),
        )

    def fetch_product(self, url: str) -> KrossProductData:
        if not self._hosted_by_kross(url):
            raise ValueError("Only public https://kross.pl product URLs are supported")
        try:
            response = self._get(url)
            page_url = response.url
            page_html = response.text
        except requests.RequestException:
            driver = self.browser_driver
            if driver is None:
                raise
            driver.get(url)
            deadline = time.monotonic() + self.timeout
            while time.monotonic() < deadline:
                try:
                    if (
                        str(driver.execute_script("return document.readyState"))
                        == "complete"
                    ):
                        break
                except Exception:
                    break
                time.sleep(0.1)
            page_url = driver.current_url
            page_html = driver.page_source
        soup = BeautifulSoup(page_html, "html.parser")
        title = self._first_text(soup, ("main h1", "h1", "meta[property='og:title']"))
        if not title:
            title = _clean(soup.title.string if soup.title else "")

        description = None
        for selector in (
            "#description",
            "[data-role='description']",
            ".product-description",
            ".product.info.detailed .description",
            ".description",
        ):
            candidate = soup.select_one(selector)
            if candidate is not None and _clean(candidate.get_text(" ", strip=True)):
                description = candidate
                break
        description_html = self._html_fragment(description)

        specs: list[str] = []
        seen_spec_rows: set[str] = set()
        for row in soup.select(
            "#additional tr, [id*='additional'] tr, .additional-attributes-table tr, "
            ".product-specifications tr, .specifications tr, dl"
        ):
            if getattr(row, "name", "") == "dl":
                pairs = zip(row.select("dt"), row.select("dd"))
            else:
                cells = row.select("th, td")
                pairs = [(cells[0], cells[1])] if len(cells) >= 2 else []
            for key_cell, value_cell in pairs:
                key = _clean(key_cell.get_text(" ", strip=True))
                value = _clean(value_cell.get_text(" ", strip=True))
                line = f"{key}: {value}" if key and value else ""
                if line and line not in seen_spec_rows:
                    seen_spec_rows.add(line)
                    specs.append(line)

        images = self._product_gallery_images(soup, page_url)
        variant_skus: list[str] = []
        for element in soup.select(
            "[itemprop='sku'], [data-sku], meta[itemprop='sku']"
        ):
            raw = (
                element.get("content")
                or element.get("data-sku")
                or element.get_text(" ", strip=True)
            )
            candidate = normalize_sku(raw)
            if candidate and candidate not in variant_skus:
                variant_skus.append(candidate)
        for raw in re.findall(
            r"""["'](?:sku|simple_sku|product_sku)["']\s*:\s*["']([^"']+)["']""",
            page_html,
            flags=re.IGNORECASE,
        ):
            candidate = normalize_sku(html.unescape(raw))
            if candidate and candidate not in variant_skus:
                variant_skus.append(candidate)
        for raw in re.findall(r"\bKR[A-Z0-9]{10,28}\b", page_html, flags=re.IGNORECASE):
            candidate = normalize_sku(raw)
            if candidate not in variant_skus:
                variant_skus.append(candidate)
        variant_skus.sort(
            key=lambda candidate: (not candidate.startswith("KR"), candidate)
        )
        return KrossProductData(
            url=page_url,
            name=title,
            description_html=description_html,
            specification_text="\n".join(specs),
            image_urls=tuple(images),
            variant_skus=tuple(variant_skus),
        )

    def download_images(
        self,
        product: KrossProductData,
        destination: Path,
        *,
        log: Callable[[str], None] | None = None,
    ) -> tuple[Path, ...]:
        destination.mkdir(parents=True, exist_ok=True)
        downloaded: list[Path] = []
        for index, image_url in enumerate(product.image_urls, start=1):
            suffix = Path(urlparse(image_url).path).suffix.casefold()
            suffix = suffix if suffix in IMAGE_SUFFIXES else ".jpg"
            target = destination / f"{index:02d}{suffix}"
            try:
                response = self._get(image_url)
                content_type = (response.headers.get("content-type") or "").casefold()
                if content_type and "image" not in content_type:
                    raise ValueError(f"unexpected content type {content_type}")
                from PIL import Image

                with Image.open(BytesIO(response.content)) as image:
                    width, height = image.size
                    image.load()
                if max(width, height) < MIN_KROSS_PRODUCT_PHOTO_LONG_EDGE:
                    raise ValueError(f"thumbnail-sized image ({width}x{height}px)")
                target.write_bytes(response.content)
                if target.stat().st_size:
                    downloaded.append(target)
                    if log:
                        log(f"Downloaded photo {index}/{len(product.image_urls)}")
            except Exception as error:
                if log:
                    log(f"Photo {index} skipped: {error}")
        return tuple(downloaded)

    def capture_dimensions(
        self,
        product: KrossProductData,
        destination: Path,
        *,
        log: Callable[[str], None] | None = None,
    ) -> Path | None:
        """Capture the full-width English geometry table when one is available."""

        if self.browser_driver is None:
            if log:
                log("Dimensions table skipped: no browser is connected")
            return None

        try:
            dimensions = capture_kross_dimensions_table(
                self.browser_driver,
                product.url,
                destination,
                timeout=self.timeout,
            )
        except KrossDimensionsNotAvailable:
            if log:
                log("KROSS product has no dimensions table; continuing without it")
            return None
        if log:
            size_chart = Path(destination).with_name(SIZE_CHART_IMAGE_NAME)
            suffix = " and separate SIZE/HEIGHT image" if size_chart.is_file() else ""
            log(
                f"Captured full dimensions table ({dimensions[0]}x{dimensions[1]} px){suffix}"
            )
        return Path(destination)
