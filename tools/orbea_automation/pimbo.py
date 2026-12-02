from __future__ import annotations

import hashlib
import re
from typing import Any, Callable
from urllib.parse import urljoin, urlsplit

from tools.pimbo_automation.checkpoint import utc_now
from tools.pimbo_automation.constants import (
    COMPLETENESS_LABELS,
    PIMBO_PRODUCTS_URL,
    SORT_LABELS,
    STATUS_LABELS,
    STOCK_LABELS,
)
from tools.pimbo_automation.pimbo_client import (
    PimboBrowserClient as _BasePimboBrowserClient,
    _clean,
    _same_label,
)
from .catalogue import (
    CatalogueIndex,
    MatchResult,
    normalize_code,
    parse_number,
)
from .checkpoint import RunCheckpoint
from .models import (
    FilterOption,
    OrbeaRunConfig,
    PimboFilterOptions,
    PimboFilterSpec,
    RunCancelled,
)
from .parsing import template_code


def list_variant_code(value: Any) -> str:
    """Read an exposed Orbea code without absorbing a '+3' variant count."""
    match = re.match(r"([A-Z][A-Z0-9]{3}(?:[A-Z0-9]{4})?)\b", _clean(value).upper())
    return match[1] if match and template_code(match[1]) else ""


class PimboBrowserClient(_BasePimboBrowserClient):
    """Orbea-specific Pimbo product-list scanner built on the shared client."""

    @classmethod
    def _list_row_key(
        cls, snapshot: dict[str, Any], page_number: int, row_number: int
    ) -> str:
        if snapshot.get("row_href"):
            return cls._row_key(snapshot, page_number, row_number)
        code = list_variant_code(snapshot.get("visible_code") or snapshot.get("sku"))
        if code:
            # Stable across pagination, title edits and changing '+N' labels.
            return hashlib.sha1(f"pimbo-list-sku\0{code}".encode("utf-8")).hexdigest()
        return cls._row_key(snapshot, page_number, row_number)

    @staticmethod
    def _list_row_detail(snapshot: dict[str, Any]) -> dict[str, Any]:
        sku = list_variant_code(snapshot.get("visible_code"))
        url = (
            urljoin(PIMBO_PRODUCTS_URL, str(snapshot.get("row_href") or ""))
            if snapshot.get("row_href")
            else ""
        )
        parts = urlsplit(url)
        product = re.fullmatch(r"/dashboard/products/([^/]+)/?", parts.path)
        if (
            parts.scheme != "https"
            or parts.hostname != urlsplit(PIMBO_PRODUCTS_URL).hostname
            or product is None
        ):
            url, product_id = "", ""
        else:
            product_id = product[1]
        return {
            "sku": sku,
            "sku_source": "Pimbo product list",
            "product_url": url,
            "product_id": product_id,
            # The list exposes aggregate stock, not this variant's stock.
            "variant_stock": None,
            "variant_count_found": None,
        }

    @staticmethod
    def _blank_entry_fields() -> dict[str, Any]:
        return MatchResult("", "", None).catalogue_fields()

    def collect(
        self,
        catalogue: CatalogueIndex,
        checkpoint: RunCheckpoint,
        config: OrbeaRunConfig,
        *,
        retry_failed: bool = False,
        row_progress: Callable[[int, int | None, str], None] | None = None,
        log: Callable[[str], None] | None = None,
    ) -> None:
        self.apply_filters(config.filters)
        products, pages = self._totals()
        checkpoint.set_totals(products=products, pages=pages)
        processed = checkpoint.processed_row_keys(retry_failed=retry_failed)
        # Older partial scans used position keys for rows without links. Retain
        # their completed work when resuming with the exposed list code.
        for saved in checkpoint.results:
            if saved.get("row_key") in processed:
                processed.add(
                    self._list_row_key(
                        saved, saved.get("page", 1), saved.get("row", 1)
                    )
                )
        product_ids = checkpoint.known_product_ids()
        newly_scanned = 0
        visited_rows = 0
        checkpoint.data["scan_source"] = "Pimbo product list"
        checkpoint.data["scan_completed"] = False

        if log:
            log(
                f"Filtered Pimbo list: {products or 'unknown'} products across {pages} pages"
            )
            log(
                "Reading exposed list codes and titles; product and Variants pages are not opened"
            )
            if config.product_code_prefix:
                log(f"Product code must start with: {config.product_code_prefix}")
        for page_number in range(1, pages + 1):
            self._check_cancelled()
            products, current_pages = self._totals()
            checkpoint.set_totals(products=products, pages=current_pages)
            if page_number > current_pages:
                break
            self.go_to_page(page_number)
            self._wait_for_rows(allow_empty=True)
            snapshots = self._page_list_snapshots()
            for row_number, snapshot in enumerate(snapshots, 1):
                self._check_cancelled()
                if (
                    config.max_products is not None
                    and newly_scanned >= config.max_products
                ):
                    checkpoint.data["scan_completed"] = False
                    checkpoint.save()
                    return
                visited_rows += 1
                if (
                    config.product_code_prefix
                    and not snapshot["visible_code"]
                    .upper()
                    .startswith(config.product_code_prefix)
                ):
                    if row_progress:
                        row_progress(
                            visited_rows,
                            products,
                            f"Skipped {snapshot['visible_code'] or '(no code)'}: code does not start with {config.product_code_prefix}",
                        )
                    continue
                row_key = self._list_row_key(snapshot, page_number, row_number)
                if row_key in processed:
                    if row_progress:
                        row_progress(visited_rows, products, "Reusing a saved list row")
                    continue
                likely, candidate_reason = catalogue.is_likely_bicycle(
                    snapshot["visible_code"], snapshot["title"]
                )
                detail = self._list_row_detail(snapshot)
                if not config.all_products and not likely:
                    match = MatchResult(
                        "excluded",
                        "catalogue prefilter",
                        None,
                        "No bicycle code/title candidate",
                    )
                elif detail["product_id"] and detail["product_id"] in product_ids:
                    match = MatchResult(
                        "duplicate",
                        "Pimbo product ID",
                        None,
                        "This Pimbo product was already processed",
                    )
                elif not detail["sku"]:
                    match = MatchResult(
                        "no_variant",
                        "Pimbo product list",
                        None,
                        "No recognised Orbea code was exposed in this list row",
                    )
                else:
                    match = MatchResult(
                        "unmatched",
                        "Pending Orbea TTCC search",
                        None,
                        "List code saved; URL lookup follows the Pimbo scan",
                    )
                result = {
                    "row_key": row_key,
                    "page": page_number,
                    "row": row_number,
                    "scanned_at": utc_now(),
                    "candidate_reason": candidate_reason,
                    **snapshot,
                    **detail,
                    "status": match.status,
                    "match_method": match.method,
                    "note": match.note,
                    **match.catalogue_fields(),
                }
                checkpoint.upsert_result(result)
                processed.add(row_key)
                if detail["product_id"]:
                    product_ids.add(detail["product_id"])
                newly_scanned += 1
                if row_progress:
                    row_progress(
                        visited_rows,
                        products,
                        f"{result.get('sku') or snapshot['visible_code']} → {result['status']}",
                    )

        checkpoint.data["scan_completed"] = True
        checkpoint.data["scan_completed_at"] = utc_now()
        checkpoint.save()


__all__ = [
    "COMPLETENESS_LABELS",
    "FilterOption",
    "PIMBO_PRODUCTS_URL",
    "PimboBrowserClient",
    "PimboFilterOptions",
    "PimboFilterSpec",
    "RunCancelled",
    "SORT_LABELS",
    "STATUS_LABELS",
    "STOCK_LABELS",
    "_clean",
    "_same_label",
    "list_variant_code",
    "normalize_code",
    "parse_number",
]
