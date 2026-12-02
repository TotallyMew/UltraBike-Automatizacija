"""Shared PIMBO browser-list client, filter models, and SKU lookup client."""

from __future__ import annotations

import hashlib
import re
import threading
import time
from dataclasses import asdict, dataclass
from typing import Any, Callable, Iterable

from Managers.PimboProductEditor import PimboProductEditor
from .constants import (
    COMPLETENESS_LABELS,
    PIMBO_PRODUCTS_URL,
    SORT_LABELS,
    STATUS_LABELS,
    STOCK_LABELS,
)


def _clean(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").replace("\u00a0", " ")).strip()


def _normalize_sku(value: Any) -> str:
    return re.sub(r"[^A-Z0-9._()/-]", "", str(value or "").upper())


def _parse_number(value: Any) -> float | int | None:
    if value is None:
        return None
    text = str(value).strip().replace("\u00a0", "").replace(",", ".")
    if not text or text in {"—", "-", "N/A"}:
        return None
    match = re.search(r"-?\d+(?:\.\d+)?", text)
    if not match:
        return None
    number = float(match.group(0))
    return int(number) if number.is_integer() else number


def _same_label(left: Any, right: Any) -> bool:
    def normalized(value: Any) -> str:
        return (
            _clean(value)
            .casefold()
            .replace("–", "-")
            .replace("—", "-")
            .replace("≥", ">=")
        )

    return normalized(left) == normalized(right)


@dataclass(frozen=True)
class FilterOption:
    """One live Pimbo select option, retaining its opaque backend value."""

    value: str
    label: str
    group: str = ""


@dataclass(frozen=True)
class PimboFilterOptions:
    statuses: tuple[FilterOption, ...] = ()
    families: tuple[FilterOption, ...] = ()
    categories: tuple[FilterOption, ...] = ()
    sources: tuple[FilterOption, ...] = ()
    stock: tuple[FilterOption, ...] = ()
    completeness_locales: tuple[FilterOption, ...] = ()
    completeness_buckets: tuple[FilterOption, ...] = ()
    sort: tuple[FilterOption, ...] = ()


@dataclass(frozen=True)
class PimboFilterSpec:
    """Shared PIMBO product-list filters used by supplier automations.

    The supplier search term is supplied by each browser client and Brand is
    reset to ``All brands``. Select values are the opaque values discovered
    from PIMBO, not labels.
    """

    statuses: tuple[str, ...] = ("Draft",)
    family_id: str = ""
    category_id: str = ""
    source_id: str = ""
    stock: str = "In stock"
    completeness_locale: str = "Overall"
    completeness_buckets: tuple[str, ...] = ()
    sort: str = "Recent"

    def __post_init__(self) -> None:
        statuses = tuple(
            dict.fromkeys(str(item).strip() for item in self.statuses if str(item).strip())
        )
        buckets = tuple(
            dict.fromkeys(
                str(item).strip()
                for item in self.completeness_buckets
                if str(item).strip()
            )
        )
        object.__setattr__(self, "statuses", statuses)
        object.__setattr__(self, "completeness_buckets", buckets)

    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["statuses"] = list(self.statuses)
        data["completeness_buckets"] = list(self.completeness_buckets)
        return data


class CancellationToken:
    """Small adapter accepted by both Qt workers and command-line callers."""

    def __init__(self, event: threading.Event | None = None) -> None:
        self._event = event or threading.Event()

    def cancel(self) -> None:
        self._event.set()

    def is_cancelled(self) -> bool:
        return self._event.is_set()

    def is_set(self) -> bool:
        return self._event.is_set()

    @property
    def event(self) -> threading.Event:
        return self._event


class RunCancelled(RuntimeError):
    """Internal control-flow exception used to produce a partial report."""


@dataclass(frozen=True)
class PimboSkuMatch:
    """Supplier-agnostic PIMBO variant SKU lookup outcome."""

    sku: str
    status: str
    pimbo_product_id: str = ""
    pimbo_product_name: str = ""
    pimbo_product_url: str = ""
    note: str = ""
    variant_skus: tuple[str, ...] = ()
    local_folder: str = ""


class PimboBrowserClient:
    """Cancellable controller for the existing authenticated Pimbo driver."""

    def __init__(
        self,
        driver: Any,
        *,
        cancellation: Any = None,
        search_term: str = "orbea",
        expected_brand: str | None = "orbea",
        run_name: str = "Orbea",
    ) -> None:
        self.driver = driver
        self.cancellation = cancellation
        self.search_term = _clean(search_term)
        self.expected_brand = _clean(expected_brand).casefold() if expected_brand else ""
        self.run_name = _clean(run_name) or "Pimbo"

    @staticmethod
    def _by():
        from selenium.webdriver.common.by import By

        return By

    @staticmethod
    def _keys():
        from selenium.webdriver.common.keys import Keys

        return Keys

    def _cancelled(self) -> bool:
        token = self.cancellation
        if token is None:
            return False
        if hasattr(token, "is_cancelled"):
            return bool(token.is_cancelled())
        if hasattr(token, "is_set"):
            return bool(token.is_set())
        return False

    def _check_cancelled(self) -> None:
        if self._cancelled():
            raise RunCancelled(f"The {self.run_name} run was stopped")

    def _wait_until(
        self,
        condition: Callable[[], Any],
        timeout: float,
        message: str,
    ) -> Any:
        deadline = time.monotonic() + timeout
        last_error: BaseException | None = None
        while time.monotonic() < deadline:
            self._check_cancelled()
            try:
                value = condition()
                if value:
                    return value
            except RunCancelled:
                raise
            except Exception as error:
                last_error = error
            time.sleep(0.15)
        detail = f": {last_error}" if last_error else ""
        raise TimeoutError(f"{message}{detail}")

    def _safe_click(
        self,
        target: Any | Callable[[], Any],
        message: str,
        *,
        attempts: int = 5,
    ) -> Any:
        """Click a PIMBO control even when its sticky toolbar overlaps it."""

        resolve = target if callable(target) else lambda: target
        last_error: BaseException | None = None
        for _attempt in range(max(1, attempts)):
            self._check_cancelled()
            try:
                element = resolve()
                if element is None:
                    raise RuntimeError("control is not available")
                try:
                    self.driver.execute_script(
                        "arguments[0].scrollIntoView({block:'center', inline:'nearest'});",
                        element,
                    )
                except Exception:
                    # Some lightweight test drivers do not implement scrolling.
                    pass
                try:
                    element.click()
                except Exception:
                    self.driver.execute_script("arguments[0].click();", element)
                return element
            except RunCancelled:
                raise
            except Exception as error:
                last_error = error
                time.sleep(0.15)
        detail = f": {last_error}" if last_error else ""
        raise RuntimeError(f"{message}{detail}")

    def _on_products_page(self) -> bool:
        return "/dashboard/products" in self.driver.current_url and not re.search(
            r"/dashboard/products/[^/?#]+", self.driver.current_url
        )

    def ensure_products_page(self, timeout: float = 20.0) -> None:
        By = self._by()
        if not self._on_products_page():
            if re.search(r"/dashboard/products/[^/?#]+", self.driver.current_url or ""):
                if PimboProductEditor(self.driver).is_dirty():
                    raise RuntimeError(
                        "The open PIMBO product has unsaved changes; the read-only "
                        f"{self.run_name} tool will not discard them."
                    )
            self.driver.get(PIMBO_PRODUCTS_URL)
        try:
            self._wait_until(
                lambda: self._on_products_page()
                and self.driver.find_elements(
                    By.CSS_SELECTOR, "input[placeholder='Search...']"
                ),
                timeout,
                "Pimbo Products did not become ready",
            )
        except TimeoutError as error:
            raise RuntimeError(
                "Pimbo is not ready. Log in using the app browser and open Products."
            ) from error

    def _filter_dialog(self) -> Any | None:
        By = self._by()
        for dialog in self.driver.find_elements(By.CSS_SELECTOR, "[role='dialog']"):
            try:
                if dialog.is_displayed():
                    return dialog
            except Exception:
                continue
        return None

    def _filter_button(self) -> Any:
        By = self._by()
        buttons = self.driver.find_elements(
            By.XPATH,
            "//button[@aria-haspopup='dialog' and contains(normalize-space(.), 'Filter')]",
        )
        displayed = [button for button in buttons if button.is_displayed()]
        if len(displayed) != 1:
            raise RuntimeError(f"Expected one Pimbo Filter button, found {len(displayed)}")
        return displayed[0]

    def _open_filter_dialog(self) -> Any:
        dialog = self._filter_dialog()
        if dialog is not None:
            return dialog
        self._safe_click(
            self._filter_button,
            "The Pimbo Filter button remained covered",
        )
        return self._wait_until(
            self._filter_dialog, 5.0, "The Pimbo filter dialog did not open"
        )

    def _close_filter_dialog(self) -> None:
        if self._filter_dialog() is not None:
            self._safe_click(
                self._filter_button,
                "The Pimbo Filter button remained covered",
            )
            self._wait_until(
                lambda: self._filter_dialog() is None,
                5.0,
                "The Pimbo filter dialog did not close",
            )

    @staticmethod
    def _button_is_active(button: Any) -> bool:
        classes = button.get_attribute("class") or ""
        data_active = button.get_attribute("data-active")
        return (
            "bg-foreground" in classes
            or button.get_attribute("aria-pressed") == "true"
            or data_active in {"", "true"} and data_active is not None
        )

    def _button(self, label: str) -> Any:
        By = self._by()
        dialog = self._open_filter_dialog()
        buttons = [
            button
            for button in dialog.find_elements(By.CSS_SELECTOR, "button")
            if _same_label(button.text, label)
        ]
        if len(buttons) != 1:
            raise RuntimeError(
                f"Expected one {label!r} filter button, found {len(buttons)}"
            )
        return buttons[0]

    def _active_button_labels(self, labels: tuple[str, ...]) -> tuple[str, ...]:
        active: list[str] = []
        for label in labels:
            try:
                if self._button_is_active(self._button(label)):
                    active.append(label)
            except RuntimeError:
                continue
        return tuple(active)

    def _set_button(self, label: str, active: bool) -> None:
        button = self._button(label)
        if self._button_is_active(button) == active:
            return
        self._safe_click(
            lambda: self._button(label),
            f"The Pimbo filter {label!r} remained covered",
        )
        self._wait_until(
            lambda: self._button_is_active(self._button(label)) == active,
            5.0,
            f"Pimbo filter {label!r} did not change",
        )

    def _select_label(self, select: Any, index: int) -> str:
        label = self.driver.execute_script(
            """
            const select = arguments[0];
            let node = select;
            for (let depth = 0; node && depth < 6; depth++, node = node.parentElement) {
              const direct = Array.from(node.children || []).find(child =>
                child.tagName === 'LABEL' || child.getAttribute?.('data-slot') === 'label');
              if (direct?.textContent?.trim()) return direct.textContent.trim();
              const previous = node.previousElementSibling;
              if (previous?.tagName === 'LABEL' && previous.textContent.trim()) {
                return previous.textContent.trim();
              }
            }
            return '';
            """,
            select,
        )
        if label:
            return _clean(label)
        return ("Brand", "Family", "Category", "Source", "Locale")[index] if index < 5 else f"Select {index + 1}"

    def _selects(self) -> dict[str, Any]:
        By = self._by()
        dialog = self._open_filter_dialog()
        result: dict[str, Any] = {}
        for index, select in enumerate(dialog.find_elements(By.CSS_SELECTOR, "select")):
            result[self._select_label(select, index).casefold()] = select
        return result

    def _named_select(self, label: str) -> Any:
        selects = self._selects()
        direct = selects.get(label.casefold())
        if direct is not None:
            return direct
        for name, select in selects.items():
            if label.casefold() in name:
                return select
        raise RuntimeError(f"The Pimbo {label} select was not found")

    def _select_options(self, label: str) -> tuple[FilterOption, ...]:
        By = self._by()
        select = self._named_select(label)
        options: list[FilterOption] = []
        for option in select.find_elements(By.TAG_NAME, "option"):
            group = ""
            try:
                parent = option.find_element(By.XPATH, "..")
                if parent.tag_name.casefold() == "optgroup":
                    group = parent.get_attribute("label") or ""
            except Exception:
                pass
            options.append(
                FilterOption(
                    value=str(option.get_attribute("value") or ""),
                    label=_clean(option.text),
                    group=_clean(group),
                )
            )
        return tuple(options)

    def _set_select_value(self, label: str, value: str) -> None:
        select = self._named_select(label)
        options = self._select_options(label)
        desired = str(value or "")
        if not desired:
            desired = options[0].value if options else ""
        elif desired not in {option.value for option in options}:
            matching = next(
                (option for option in options if _same_label(option.label, desired)), None
            )
            if matching is None:
                raise ValueError(f"Pimbo {label} option {value!r} no longer exists")
            desired = matching.value
        if str(select.get_attribute("value") or "") == desired:
            return
        self.driver.execute_script(
            """
            const select = arguments[0];
            const value = arguments[1];
            if (select.tomselect) {
              select.tomselect.setValue(value, false);
            } else {
              select.value = value;
              select.dispatchEvent(new Event('input', {bubbles: true}));
              select.dispatchEvent(new Event('change', {bubbles: true}));
            }
            """,
            select,
            desired,
        )
        self._wait_until(
            lambda: str(self._named_select(label).get_attribute("value") or "") == desired,
            5.0,
            f"Pimbo {label} did not change",
        )

    def discover_filter_options(self) -> PimboFilterOptions:
        self.ensure_products_page()
        self._open_filter_dialog()
        try:
            available_buttons = {
                _clean(button.text)
                for button in self._filter_dialog().find_elements(
                    self._by().CSS_SELECTOR, "button"
                )
                if _clean(button.text)
            }

            def fixed(labels: tuple[str, ...]) -> tuple[FilterOption, ...]:
                return tuple(
                    FilterOption(label, label)
                    for label in labels
                    if any(_same_label(label, value) for value in available_buttons)
                )

            return PimboFilterOptions(
                statuses=fixed(STATUS_LABELS),
                families=self._select_options("Family"),
                categories=self._select_options("Category"),
                sources=self._select_options("Source"),
                stock=fixed(STOCK_LABELS),
                completeness_locales=self._select_options("Locale"),
                completeness_buckets=fixed(COMPLETENESS_LABELS),
                sort=fixed(SORT_LABELS),
            )
        finally:
            self._close_filter_dialog()

    def _set_search(self) -> None:
        By = self._by()
        Keys = self._keys()
        search = self._wait_until(
            lambda: next(
                iter(
                    self.driver.find_elements(
                        By.CSS_SELECTOR, "input[placeholder='Search...']"
                    )
                ),
                None,
            ),
            10.0,
            "The Pimbo search field did not appear",
        )
        desired = self.search_term
        if _clean(search.get_attribute("value")).casefold() != desired.casefold():
            first_search = [search]

            def current_search() -> Any:
                if first_search:
                    return first_search.pop()
                return next(
                    iter(
                        self.driver.find_elements(
                            By.CSS_SELECTOR, "input[placeholder='Search...']"
                        )
                    ),
                    None,
                )

            search = self._safe_click(
                current_search,
                "The Pimbo search field remained covered",
            )
            search.send_keys(Keys.CONTROL, "a")
            search.send_keys(desired)
            search.send_keys(Keys.ENTER)
            self._wait_until(
                lambda: _clean(
                    self.driver.find_element(
                        By.CSS_SELECTOR, "input[placeholder='Search...']"
                    ).get_attribute("value")
                ).casefold()
                == desired.casefold(),
                5.0,
                f"The fixed {self.run_name} search was not applied",
            )

    def apply_filters(self, spec: PimboFilterSpec) -> None:
        self.ensure_products_page()
        self._set_search()
        self._open_filter_dialog()
        try:
            desired_statuses = set(spec.statuses)
            unknown_statuses = desired_statuses - set(STATUS_LABELS)
            if unknown_statuses:
                raise ValueError(f"Unknown Pimbo statuses: {sorted(unknown_statuses)}")
            for label in STATUS_LABELS:
                self._set_button(label, label in desired_statuses)

            # Brand is deliberately hidden in supplier tabs. Reset it so the
            # fixed supplier search is the sole brand restriction.
            self._set_select_value("Brand", "")
            self._set_select_value("Family", spec.family_id)
            self._set_select_value("Category", spec.category_id)
            self._set_select_value("Source", spec.source_id)
            self._set_select_value("Locale", spec.completeness_locale)

            if spec.stock not in STOCK_LABELS:
                raise ValueError(f"Unknown Pimbo stock filter: {spec.stock}")
            self._set_button(spec.stock, True)

            desired_buckets = set(spec.completeness_buckets)
            unknown_buckets = desired_buckets - set(COMPLETENESS_LABELS)
            if unknown_buckets:
                raise ValueError(
                    f"Unknown completeness filters: {sorted(unknown_buckets)}"
                )
            for label in COMPLETENESS_LABELS:
                self._set_button(label, label in desired_buckets)

            if spec.sort not in SORT_LABELS:
                raise ValueError(f"Unknown Pimbo sort option: {spec.sort}")
            self._set_button(spec.sort, True)
        finally:
            self._close_filter_dialog()

        self.go_to_page(1)
        self._verify_filters(spec)

    def _verify_filters(self, spec: PimboFilterSpec) -> None:
        By = self._by()
        search = self.driver.find_element(
            By.CSS_SELECTOR, "input[placeholder='Search...']"
        )
        if _clean(search.get_attribute("value")).casefold() != self.search_term.casefold():
            raise RuntimeError("Pimbo search verification failed")

        self._open_filter_dialog()
        try:
            if set(self._active_button_labels(STATUS_LABELS)) != set(spec.statuses):
                raise RuntimeError("Pimbo status filter verification failed")
            if set(self._active_button_labels(STOCK_LABELS)) != {spec.stock}:
                raise RuntimeError("Pimbo stock filter verification failed")
            if set(self._active_button_labels(COMPLETENESS_LABELS)) != set(
                spec.completeness_buckets
            ):
                raise RuntimeError("Pimbo completeness filter verification failed")
            if set(self._active_button_labels(SORT_LABELS)) != {spec.sort}:
                raise RuntimeError("Pimbo sort verification failed")
            for label, expected in (
                ("Family", spec.family_id),
                ("Category", spec.category_id),
                ("Source", spec.source_id),
                ("Locale", spec.completeness_locale),
            ):
                select = self._named_select(label)
                options = self._select_options(label)
                desired = expected or (options[0].value if options else "")
                if desired not in {option.value for option in options}:
                    matching = next(
                        (
                            option
                            for option in options
                            if _same_label(option.label, desired)
                        ),
                        None,
                    )
                    desired = matching.value if matching else desired
                if str(select.get_attribute("value") or "") != desired:
                    raise RuntimeError(f"Pimbo {label} verification failed")
        finally:
            self._close_filter_dialog()

        rows = self._wait_for_rows(allow_empty=True)
        self._verify_list_snapshots(self._list_snapshots(rows[:10]), spec)

    def _verify_list_snapshots(
        self, snapshots: list[dict[str, Any]], spec: PimboFilterSpec
    ) -> None:
        for snapshot in snapshots:
            brand = snapshot["brand"].casefold()
            status = snapshot["list_status"]
            stock = snapshot["list_stock"]
            # Supplier imports can have a missing Brand field. Only accept a
            # missing brand when the product title starts with the supplier.
            title_matches = re.match(
                rf"^{re.escape(self.expected_brand)}\b", snapshot["title"], re.IGNORECASE
            )
            if self.expected_brand and brand != self.expected_brand and not (
                not brand and title_matches
            ):
                raise RuntimeError(
                    f"Pimbo returned a non-{self.run_name} row: "
                    f"{snapshot['title']!r} (Brand: {snapshot['brand'] or '(empty)'})"
                )
            if spec.statuses and status not in spec.statuses:
                raise RuntimeError("Pimbo returned a row outside the selected status filters")
            if spec.stock == "In stock" and (stock or 0) <= 0:
                raise RuntimeError("Pimbo returned an out-of-stock row")
            if spec.stock == "Out of stock" and (stock or 0) > 0:
                raise RuntimeError("Pimbo returned an in-stock row")

    def _rows_signature(self, rows: list[Any]) -> tuple[str, ...]:
        return tuple(
            self.driver.execute_script(
                """return arguments[0].map(row => {
                    const link = row.querySelector("a[href*='/dashboard/products/']");
                    return link ? link.href : row.textContent.trim();
                });""",
                rows,
            )
        )

    def _wait_for_rows(
        self,
        *,
        allow_empty: bool = False,
        previous_rows: tuple[str, ...] | None = None,
    ) -> list[Any]:
        By = self._by()
        deadline = time.monotonic() + 15.0
        last_error: BaseException | None = None
        stable_signature = None
        stable_since = time.monotonic()
        while time.monotonic() < deadline:
            self._check_cancelled()
            try:
                if self._on_products_page():
                    rows = self.driver.find_elements(
                        By.CSS_SELECTOR,
                        "main table tbody tr[data-slot='table-row']",
                    )
                    loading = self.driver.execute_script(
                        "return !!document.querySelector(\"main [aria-busy='true'], main table .animate-spin, main [data-loading='true']\");"
                    )
                    signature = self._rows_signature(rows)
                    ready = not loading and (
                        rows
                        or (
                            allow_empty
                            and self.driver.find_elements(By.CSS_SELECTOR, "main table")
                        )
                    )
                    if previous_rows is not None and signature == previous_rows:
                        ready = False
                    if not ready or signature != stable_signature:
                        stable_signature = signature if ready else None
                        stable_since = time.monotonic()
                    elif time.monotonic() - stable_since >= 0.45:
                        return rows
            except Exception as error:
                last_error = error
                stable_signature = None
                stable_since = time.monotonic()
            time.sleep(0.15)
        detail = f": {last_error}" if last_error else ""
        raise TimeoutError(f"The Pimbo product list did not load{detail}")

    def _page_input(self) -> Any | None:
        By = self._by()
        candidates = self.driver.find_elements(
            By.CSS_SELECTOR, "main input[type='number'][min='1'][max]"
        )
        if len(candidates) > 1:
            raise RuntimeError(f"Expected one Pimbo page input, found {len(candidates)}")
        return candidates[0] if candidates else None

    def go_to_page(self, page_number: int) -> None:
        Keys = self._keys()
        page_input = self._page_input()
        if page_input is None:
            if page_number == 1:
                return
            raise RuntimeError("Pimbo pagination was not found")
        current = int(page_input.get_attribute("value") or "1")
        if current == page_number:
            self._wait_for_rows(allow_empty=True)
            return
        previous_rows = self._rows_signature(self._wait_for_rows(allow_empty=True))
        page_input = self._safe_click(
            self._page_input,
            "The Pimbo page field remained covered",
        )
        # React can submit a request for every digit typed (2, then 23).
        # Set the complete number in one input event to avoid racing requests.
        self.driver.execute_script(
            """const input = arguments[0];
            const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
            setter.call(input, arguments[1]);
            input.dispatchEvent(new Event('input', {bubbles: true}));
            input.dispatchEvent(new Event('change', {bubbles: true}));""",
            page_input,
            str(page_number),
        )
        page_input.send_keys(Keys.ENTER)
        self._wait_until(
            lambda: self._page_input() is not None
            and int(self._page_input().get_attribute("value") or "0") == page_number,
            12.0,
            f"Pimbo did not move to page {page_number}",
        )
        self._wait_for_rows(allow_empty=True, previous_rows=previous_rows)

    def _totals(self) -> tuple[int | None, int]:
        By = self._by()
        headings = self.driver.find_elements(
            By.XPATH, "//main//h1[contains(normalize-space(.), 'Products')]"
        )
        products = None
        if headings:
            match = re.search(r"\(([\d,.\s]+)\)", headings[0].text)
            if match:
                products = int(re.sub(r"\D", "", match.group(1)))
        page_input = self._page_input()
        pages = int(page_input.get_attribute("max") or "1") if page_input else 1
        return products, pages

    @staticmethod
    def _row_key(
        snapshot: dict[str, Any], page_number: int, row_number: int
    ) -> str:
        identity = snapshot.get("row_href") or (
            f"{page_number}\0{row_number}\0"
            f"{snapshot.get('title', '')}\0{snapshot.get('visible_code', '')}"
        )
        return hashlib.sha1(str(identity).encode("utf-8")).hexdigest()

    def _row_snapshot(self, row_index: int) -> tuple[Any, dict[str, Any]]:
        By = self._by()
        rows = self.driver.find_elements(
            By.CSS_SELECTOR, "main table tbody tr[data-slot='table-row']"
        )
        if row_index >= len(rows):
            raise IndexError(f"Pimbo product row {row_index + 1} disappeared")
        row = rows[row_index]
        return row, self._list_snapshots([row])[0]

    def _page_list_snapshots(self) -> list[dict[str, Any]]:
        """Read the rendered list page in one browser call, without clicking rows."""
        return self._list_snapshots()

    def _list_snapshots(self, rows: list[Any] | None = None) -> list[dict[str, Any]]:
        """Resolve cells by header so image/optional/reordered columns are safe."""
        self._check_cancelled()
        snapshots = self.driver.execute_script(
            r"""const rows = arguments[0] ?? Array.from(
                document.querySelectorAll("main table tbody tr[data-slot='table-row']")
            );
            const text = node => (node?.textContent || '').replace(/\s+/g, ' ').trim();
            return Array.from(rows, row => {
                const table = row.closest('table');
                const headers = Array.from(table?.tHead?.rows[0]?.cells || [],
                    cell => text(cell).toLowerCase());
                const missing = ['product', 'brand', 'qty', 'status'].filter(
                    name => !headers.includes(name));
                if (missing.length) {
                    throw new Error('Pimbo product list is missing columns: ' +
                        missing.join(', ') + '. Enable them in Columns.');
                }
                const cells = Array.from(row.children).filter(cell => cell.tagName === 'TD');
                const cell = name => cells[headers.indexOf(name)];
                const product = cell('product');
                const title = product?.querySelector('span.font-medium[title]');
                const code = product?.querySelector('span.font-mono');
                const link = product?.querySelector("a[href*='/dashboard/products/']");
                return {
                    title: title?.getAttribute('title') || text(title) || product?.querySelector('img[alt]')?.getAttribute('alt') || '',
                    visible_code: text(code),
                    row_href: link?.href || '',
                    brand: text(cell('brand')),
                    variant_count: text(cell('variants')),
                    list_stock: text(cell('qty')),
                    list_status: text(cell('status')),
                };
            });""",
            rows,
        )
        if not isinstance(snapshots, list):
            raise RuntimeError("The Pimbo product list could not be read")
        for snapshot in snapshots:
            for key in ("title", "visible_code", "row_href", "brand", "list_status"):
                snapshot[key] = _clean(snapshot.get(key))
            snapshot["visible_code"] = re.sub(r"\s+\+\d+$", "", snapshot["visible_code"])
            for key in ("variant_count", "list_stock"):
                snapshot[key] = _parse_number(snapshot.get(key))
        return snapshots

    def _restore_list(self, page: int, filters: PimboFilterSpec) -> None:
        try:
            self.driver.back()
            self._wait_until(
                self._on_products_page, 12.0, "Pimbo did not return to Products"
            )
            self._wait_for_rows(allow_empty=True)
        except RunCancelled:
            raise
        except Exception:
            self.driver.get(PIMBO_PRODUCTS_URL)
            self.apply_filters(filters)

        try:
            search = self.driver.find_element(
                self._by().CSS_SELECTOR, "input[placeholder='Search...']"
            ).get_attribute("value")
        except Exception:
            search = ""
        if _clean(search).casefold() != self.search_term.casefold():
            self.apply_filters(filters)
        self.go_to_page(page)


class SupplierPimboClient:
    """Find a PIMBO product by one of its variant SKUs without altering it."""

    match_type: type[Any] = PimboSkuMatch

    def __init__(self, driver: Any, *, timeout: float = 15.0) -> None:
        self.driver = driver
        self.timeout = timeout

    def _wait(
        self, predicate: Callable[[], Any], message: str, timeout: float | None = None
    ) -> Any:
        deadline = time.monotonic() + (timeout or self.timeout)
        error: Exception | None = None
        while time.monotonic() < deadline:
            try:
                value = predicate()
                if value:
                    return value
            except Exception as caught:
                error = caught
            time.sleep(0.15)
        detail = f": {error}" if error else ""
        raise RuntimeError(f"{message}{detail}")

    def _safe_click(
        self,
        target: Any | Callable[[], Any],
        message: str,
        *,
        attempts: int = 5,
    ) -> Any:
        """Retry PIMBO controls replaced or covered by its fixed toolbar."""

        resolve = target if callable(target) else lambda: target
        last_error: BaseException | None = None
        for _attempt in range(max(1, attempts)):
            try:
                element = resolve()
                if element is None:
                    raise RuntimeError("control is not available")
                try:
                    self.driver.execute_script(
                        "arguments[0].scrollIntoView({block:'center', inline:'nearest'});",
                        element,
                    )
                except Exception:
                    pass
                try:
                    element.click()
                except Exception:
                    self.driver.execute_script("arguments[0].click();", element)
                return element
            except Exception as error:
                last_error = error
                time.sleep(0.15)
        detail = f": {last_error}" if last_error else ""
        raise RuntimeError(f"{message}{detail}")

    @staticmethod
    def _visible(elements: Iterable[Any]) -> list[Any]:
        result: list[Any] = []
        for element in elements:
            try:
                if element.is_displayed():
                    result.append(element)
            except Exception:
                continue
        return result

    def _ensure_list(self) -> None:
        from selenium.webdriver.common.by import By

        if "/dashboard/products/" in (self.driver.current_url or ""):
            if PimboProductEditor(self.driver).is_dirty():
                raise RuntimeError("The open PIMBO product has unsaved changes")
        if "/dashboard/products" not in (
            self.driver.current_url or ""
        ) or "/dashboard/products/" in (self.driver.current_url or ""):
            self.driver.get(PIMBO_PRODUCTS_URL)
        self._wait(
            lambda: self._visible(
                self.driver.find_elements(
                    By.CSS_SELECTOR, "main input[placeholder='Search...']"
                )
            ),
            "PIMBO Products did not become ready. Log in and open Products first",
        )

    def _search_field(self) -> Any | None:
        from selenium.webdriver.common.by import By

        return next(
            iter(
                self._visible(
                    self.driver.find_elements(
                        By.CSS_SELECTOR, "main input[placeholder='Search...']"
                    )
                )
            ),
            None,
        )

    def _set_search(self, sku: str) -> None:
        from selenium.webdriver.common.keys import Keys

        field = self._wait(
            lambda: self._search_field(),
            "PIMBO search field was not found",
        )
        first_field = [field]

        def current_field() -> Any:
            if first_field:
                return first_field.pop()
            return self._search_field()

        field = self._safe_click(
            current_field,
            "The PIMBO SKU search field remained covered",
        )
        field.send_keys(Keys.CONTROL, "a")
        field.send_keys(sku)
        field.send_keys(Keys.ENTER)
        self._wait(
            lambda: _clean(self._search_field().get_attribute("value")).casefold()
            == sku.casefold(),
            "PIMBO SKU search was not applied",
            6.0,
        )
        time.sleep(0.35)

    def _rows(self) -> list[Any]:
        from selenium.webdriver.common.by import By

        return self._visible(
            self.driver.find_elements(
                By.CSS_SELECTOR, "main table tbody tr[data-slot='table-row']"
            )
        )

    def _row_info(self, row: Any) -> tuple[str, str, str]:
        from selenium.webdriver.common.by import By

        links = row.find_elements(By.CSS_SELECTOR, "a[href*='/dashboard/products/']")
        href = links[0].get_attribute("href") if links else ""
        titles = row.find_elements(By.CSS_SELECTOR, "span.font-medium[title]")
        title = _clean(titles[0].get_attribute("title") if titles else "")
        code = _clean(
            (row.find_elements(By.CSS_SELECTOR, "span.font-mono") or [row])[0].text
        )
        return href, title, code

    def _open_product_row(
        self,
        row_index: int,
        href: str,
        title: str,
        code: str,
    ) -> None:
        """Open a PIMBO result whose current UI may not contain an anchor."""

        if href:
            self.driver.get(href)
            return

        normalized_code = _normalize_sku(code)
        normalized_title = _clean(title).casefold()
        deadline = time.monotonic() + max(1.0, min(self.timeout, 6.0))
        last_error: Exception | None = None
        while time.monotonic() < deadline:
            try:
                rows = self._rows()
                target = None
                for row in rows:
                    _href, row_title, row_code = self._row_info(row)
                    if normalized_code and _normalize_sku(row_code) == normalized_code:
                        target = row
                        break
                    if normalized_title and _clean(row_title).casefold() == normalized_title:
                        target = row
                        break
                if (
                    target is None
                    and not normalized_code
                    and not normalized_title
                    and row_index < len(rows)
                ):
                    target = rows[row_index]
                if target is None:
                    raise RuntimeError("The matching PIMBO product row disappeared")
                self.driver.execute_script(
                    "arguments[0].scrollIntoView({block:'center'}); arguments[0].click();",
                    target,
                )
                return
            except Exception as error:
                # PIMBO replaces search rows while React applies the query. A
                # failed reference must be discarded, not clicked again.
                last_error = error
                time.sleep(0.15)
        detail = f": {last_error}" if last_error else ""
        raise RuntimeError(f"The matching PIMBO product row could not be opened{detail}")

    def _candidate_snapshots(self) -> list[tuple[int, str, str, str]]:
        deadline = time.monotonic() + max(1.0, min(self.timeout, 6.0))
        last_error: Exception | None = None
        while time.monotonic() < deadline:
            try:
                return [
                    (index, *self._row_info(row))
                    for index, row in enumerate(self._rows())
                ]
            except Exception as error:
                last_error = error
                time.sleep(0.15)
        detail = f": {last_error}" if last_error else ""
        raise RuntimeError(f"PIMBO search results kept refreshing{detail}")

    @staticmethod
    def _candidate_signature(
        candidates: Iterable[tuple[int, str, str, str]],
    ) -> tuple[tuple[str, str, str], ...]:
        return tuple(
            (str(href or ""), _clean(title), _normalize_sku(code))
            for _index, href, title, code in candidates
        )

    def _wait_for_fresh_candidates(
        self,
        previous_signature: tuple[tuple[str, str, str], ...] | None,
    ) -> list[tuple[int, str, str, str]]:
        """Wait past React's previous-query rows before opening a result."""

        deadline = time.monotonic() + max(1.5, min(self.timeout, 6.0))
        started = time.monotonic()
        last_signature: tuple[tuple[str, str, str], ...] | None = None
        stable_since = started
        latest: list[tuple[int, str, str, str]] = []
        while time.monotonic() < deadline:
            latest = self._candidate_snapshots()
            signature = self._candidate_signature(latest)
            now = time.monotonic()
            if signature != last_signature:
                last_signature = signature
                stable_since = now
            changed_from_previous = (
                previous_signature is None or signature != previous_signature
            )
            if changed_from_previous and now - stable_since >= 0.3:
                return latest
            # The same PIMBO product can legitimately match two of its variant
            # SKUs, so unchanged rows are allowed after a short refresh window.
            if now - started >= 1.5 and now - stable_since >= 0.3:
                return latest
            time.sleep(0.15)
        return latest

    def _variant_skus(self, expected_sku: str = "") -> set[str] | None:
        from selenium.webdriver.common.by import By

        try:
            values: set[str] = set()
            rows = self.driver.find_elements(
                By.CSS_SELECTOR,
                "div[role='tabpanel'] table tbody tr[data-slot='table-row']",
            )
            for row in rows:
                if not row.is_displayed():
                    continue
                cells = row.find_elements(By.CSS_SELECTOR, "td")
                if not cells:
                    continue
                links = cells[0].find_elements(
                    By.CSS_SELECTOR, "a[href*='/dashboard/variants/']"
                )
                raw = str(links[0].text if links else cells[0].text).replace("\xa0", " ")
                for line in raw.splitlines():
                    value = _normalize_sku(line)
                    if value:
                        values.add(value)
            for item in self.driver.find_elements(
                By.CSS_SELECTOR, "main a[href*='/dashboard/variants/']"
            ):
                if item.is_displayed():
                    raw = str(item.text or "").replace("\xa0", " ")
                    for line in raw.splitlines():
                        value = _normalize_sku(line)
                        if value:
                            values.add(value)
            return values or None
        except Exception:
            # Never expose a stale WebElement to the next poll.
            return None

    def find_by_variant_sku(self, sku: str) -> Any:
        from selenium.webdriver.common.by import By

        sku = _normalize_sku(sku)
        self._ensure_list()
        saw_candidates = False
        navigation_error = None
        for _search_attempt in range(3):
            try:
                previous_field = self._search_field()
                previous_value = _clean(
                    previous_field.get_attribute("value") if previous_field else ""
                )
            except Exception:
                previous_value = ""
            previous_candidates = self._candidate_snapshots()
            previous_signature = (
                self._candidate_signature(previous_candidates)
                if previous_value.casefold() != sku.casefold()
                else None
            )
            self._set_search(sku)
            candidates = self._wait_for_fresh_candidates(previous_signature)
            if not candidates:
                continue
            saw_candidates = True
            candidates.sort(key=lambda item: _normalize_sku(item[3]) != sku)
            for candidate_index, (row_index, href, title, code) in enumerate(candidates):
                matched_product = False
                try:
                    try:
                        self._open_product_row(row_index, href, title, code)
                        self._wait(
                            lambda: "/dashboard/products/"
                            in (self.driver.current_url or ""),
                            "PIMBO product did not open",
                        )
                    except RuntimeError as error:
                        # Discard the stale search snapshot and search the SKU
                        # again instead of failing the product immediately.
                        navigation_error = error
                        continue

                    def open_variants() -> PimboProductEditor:
                        editor = PimboProductEditor(self.driver)
                        editor.open_section("variants")
                        return editor

                    editor = self._wait(
                        open_variants,
                        "PIMBO Variants did not become ready",
                        8.0,
                    )
                    try:
                        variant_skus = self._wait(
                            lambda: (
                                values
                                if (values := self._variant_skus(sku)) is not None
                                and sku in values
                                else None
                            ),
                            f"PIMBO variant SKU {sku} did not become ready",
                            8.0,
                        )
                    except RuntimeError:
                        variant_skus = set()
                    if sku in variant_skus:
                        product_url = str(self.driver.current_url or "")
                        product_match = re.search(
                            r"/dashboard/products/([^/?#]+)", product_url
                        )
                        product_id = product_match.group(1) if product_match else ""
                        # Keep the verified product open. The upload service can
                        # continue in this same editor without an unnecessary
                        # round-trip to Products and back into the product.
                        matched_product = True
                        return self.match_type(
                            sku=sku,
                            status="pimbo_found",
                            pimbo_product_id=product_id,
                            pimbo_product_name=editor.product_name() or title,
                            pimbo_product_url=product_url,
                        )
                finally:
                    if (
                        not matched_product
                        and "/dashboard/products/" in (self.driver.current_url or "")
                    ):
                        self.driver.get(PIMBO_PRODUCTS_URL)
                        self._wait(
                            lambda: self._visible(
                                self.driver.find_elements(
                                    By.CSS_SELECTOR,
                                    "main input[placeholder='Search...']",
                                )
                            ),
                            "PIMBO did not return to Products",
                        )
                        if candidate_index < len(candidates) - 1:
                            self._set_search(sku)
                            self._wait_for_fresh_candidates(None)
            self._ensure_list()
        if navigation_error is not None:
            raise RuntimeError(
                f"PIMBO product could not be opened after retrying the SKU search: {navigation_error}"
            )
        if not saw_candidates:
            return self.match_type(
                sku, "pimbo_not_found", note="No PIMBO product matches this SKU"
            )
        return self.match_type(
            sku,
            "pimbo_not_found",
            note="SKU was not found in the PIMBO product variants",
        )
