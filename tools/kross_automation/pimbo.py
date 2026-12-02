"""KROSS PIMBO product scanner and SKU lookup client."""

from __future__ import annotations

import re
import time
from typing import Any, Callable

from Managers.PimboProductEditor import PimboProductEditor
from tools.pimbo_automation.pimbo_client import (
    PimboBrowserClient,
    PimboFilterSpec,
    SupplierPimboClient,
)
from .models import (
    KrossMatch,
    KrossPimboProduct,
    _clean,
    normalize_sku,
    unique_skus,
)


class KrossPimboScanner(PimboBrowserClient):
    """Scan filtered KROSS products in PIMBO and retain every variant SKU."""

    def __init__(self, driver: Any, *, cancellation: Any = None) -> None:
        super().__init__(
            driver,
            cancellation=cancellation,
            search_term="kross",
            expected_brand="kross",
            run_name="KROSS",
        )

    def _variant_sku_snapshot(self) -> tuple[str, ...] | None:
        By = self._by()
        try:
            rows = self.driver.find_elements(
                By.CSS_SELECTOR,
                "div[role='tabpanel'] table tbody tr[data-slot='table-row']",
            )
            if not rows:
                return None
            values: list[str] = []
            for row in rows:
                cells = row.find_elements(By.CSS_SELECTOR, "td")
                if not cells:
                    continue
                links = cells[0].find_elements(
                    By.CSS_SELECTOR, "a[href*='/dashboard/variants/']"
                )
                sku = normalize_sku(links[0].text if links else cells[0].text)
                if sku and sku not in values:
                    values.append(sku)
            return tuple(values) or None
        except Exception:
            return None

    def _open_product(self, row_index: int) -> KrossPimboProduct:
        snapshot: dict[str, Any] | None = None
        last_error: BaseException | None = None
        for _attempt in range(8):
            self._check_cancelled()
            try:
                row, snapshot = self._row_snapshot(row_index)
                href = str(snapshot.get("row_href") or "")
                if href:
                    self.driver.get(href)
                else:
                    self.driver.execute_script(
                        "arguments[0].scrollIntoView({block:'center'}); arguments[0].click();",
                        row,
                    )
                self._wait_until(
                    lambda: bool(
                        re.search(
                            r"/dashboard/products/[^/?#]+",
                            str(self.driver.current_url or ""),
                        )
                    ),
                    15.0,
                    "The PIMBO product did not open",
                )
                break
            except Exception as error:
                last_error = error
                time.sleep(0.15)
        else:
            raise RuntimeError(f"The PIMBO product row kept refreshing: {last_error}")

        def open_variants() -> PimboProductEditor | None:
            try:
                editor = PimboProductEditor(self.driver)
                editor.open_section("variants")
                return editor
            except Exception:
                return None

        self._wait_until(open_variants, 10.0, "The PIMBO Variants section did not open")
        variants = self._wait_until(
            self._variant_sku_snapshot,
            10.0,
            "The PIMBO variant SKUs did not load",
        )
        product_url = str(self.driver.current_url or "")
        product_id = product_url.rstrip("/").split("/")[-1]
        return KrossPimboProduct(
            product_id=product_id,
            product_name=_clean((snapshot or {}).get("title")),
            product_url=product_url,
            visible_code=normalize_sku((snapshot or {}).get("visible_code", "")),
            variant_skus=unique_skus(variants),
        )

    def scan_products(
        self,
        filters: PimboFilterSpec,
        *,
        progress: Callable[[int, int, str], None] | None = None,
        log: Callable[[str], None] | None = None,
    ) -> tuple[KrossPimboProduct, ...]:
        self.apply_filters(filters)
        product_total, pages = self._totals()
        found: list[KrossPimboProduct] = []
        processed = 0
        if log:
            log(
                f"Filtered PIMBO list: {product_total or 'unknown'} KROSS products across {pages} page(s)"
            )
        for page in range(1, pages + 1):
            self._check_cancelled()
            if product_total is not None and processed >= product_total:
                break
            self.go_to_page(page)
            row_count = len(self._wait_for_rows(allow_empty=True))
            if product_total is not None:
                # The page input updates before the React table. On the final
                # page, _wait_for_rows can momentarily see the preceding page's
                # full row set. Never scan beyond the confirmed filtered total.
                row_count = min(row_count, max(product_total - processed, 0))
            for row_index in range(row_count):
                self._check_cancelled()
                if progress:
                    progress(
                        processed,
                        product_total or max(processed + row_count, 1),
                        f"Reading all variants for PIMBO product {processed + 1}",
                    )
                try:
                    product = self._open_product(row_index)
                    found.append(product)
                    if log:
                        log(
                            f"{product.product_name or product.product_id}: "
                            f"{len(product.variant_skus)} variant(s)"
                        )
                except Exception as error:
                    try:
                        _row, snapshot = self._row_snapshot(row_index)
                    except Exception:
                        snapshot = {}
                    failed = KrossPimboProduct(
                        product_id="",
                        product_name=_clean(snapshot.get("title")),
                        product_url="",
                        visible_code=normalize_sku(snapshot.get("visible_code", "")),
                        variant_skus=(),
                        error=str(error),
                    )
                    found.append(failed)
                    if log:
                        log(f"PIMBO product {processed + 1} skipped: {error}")
                finally:
                    self._restore_list(page, filters)
                processed += 1
                if progress:
                    progress(
                        processed,
                        product_total or processed,
                        f"Read variants for {processed} PIMBO product(s)",
                    )
        return tuple(found)


class KrossPimboClient(SupplierPimboClient):
    """Find a PIMBO product by one of its variant SKUs without altering it."""

    match_type = KrossMatch
