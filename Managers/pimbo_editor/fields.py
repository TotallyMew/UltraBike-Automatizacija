"""Form inputs, Radix comboboxes, categories, attributes, specifications, variants, and SEO."""

from __future__ import annotations

import re
import time
from typing import Any, Iterable, Mapping

from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys

from Managers.pimbo_editor.models import PimAutomationError, _clean


class PimboFieldsMixin:
    """Read and write PIMBO form inputs, comboboxes, attributes, specifications, and SEO."""

    def _combobox_value(self, placeholder: str) -> str:
        self.open_section("general")
        field = self._find_visible(
            By.CSS_SELECTOR,
            f"main input[placeholder={self._css_string(placeholder)}]",
        )
        if field is None:
            return ""
        direct = _clean(field.get_attribute("value"))
        if direct:
            return direct
        value = self.driver.execute_script(
            """
            const input = arguments[0];
            const placeholder = (arguments[1] || '').toLowerCase();
            const scopes = [];
            const combo = input.closest('[role="combobox"]');
            if (combo && combo !== input) scopes.push(combo);
            let node = input.parentElement;
            for (let depth = 0; node && depth < 6; depth++, node = node.parentElement) {
              // Never widen the read to a card containing unrelated fields.
              const controls = Array.from(node.querySelectorAll('input, select, textarea'));
              if (controls.some(control => control !== input && control.type !== 'hidden')) break;
              if (!scopes.includes(node)) scopes.push(node);
            }
            for (const scope of scopes) {
              const controls = Array.from(scope.querySelectorAll('input, select, textarea'));
              if (controls.some(control => control !== input && control.type !== 'hidden')) continue;
              const copy = scope.cloneNode(true);
              copy.querySelectorAll('h1, h2, h3, h4, h5, h6, [role="heading"], label, input, select, textarea, [role="listbox"], [role="option"]')
                .forEach(node => node.remove());
              const values = (copy.innerText || copy.textContent || '').split(/\\n/)
                .map(v => v.replace(/\\*/g, '').trim()).filter(Boolean)
                .filter(v => !v.toLowerCase().includes(placeholder.replace('...', '')))
                .filter(v => !/^(brand|product family|family|product details|product categories|categories|category|required|draft|in review|published|disabled|status)$/i.test(v));
              if (values.length) return values[0];
            }
            return '';
            """,
            field,
            placeholder,
        )
        return _clean(value)

    def _field_after_label(self, label: str, *, placeholder: str | None = None) -> Any | None:
        panel = self._active_panel()
        if panel is None:
            return None
        label_literal = self._xpath_literal(label)
        suffix = f"[@placeholder={self._xpath_literal(placeholder)}]" if placeholder else ""
        xpath = (
            ".//*[translate(normalize-space(.), '*', '')=" + label_literal + "]"
            f"/following::input{suffix}[1]"
        )
        elements = panel.find_elements(By.XPATH, xpath)
        return next(iter(self._displayed(elements)), None)

    def product_name(self) -> str:
        self.open_section("general")
        field = self._field_after_label("Product Name")
        return _clean(field.get_attribute("value")) if field else ""

    def set_product_name(self, value: str) -> bool:
        self.open_section("general")
        field = self._field_after_label("Product Name")
        if field is None:
            raise PimAutomationError("Product Name input was not found")
        before = _clean(field.get_attribute("value"))
        if before == _clean(value):
            return False
        self._set_input_value(field, value)
        return True

    def ensure_lithuanian_name_from_english(self) -> bool:
        """Seed an empty LT product name from EN and finish in the LT locale."""

        self.switch_locale("lt")
        if self.product_name():
            return False

        english_name = ""
        try:
            self.switch_locale("en")
            english_name = self.product_name()
        finally:
            self.switch_locale("lt")

        if not english_name:
            raise PimAutomationError(
                "Lithuanian Product Name is empty and the English fallback is also empty"
            )
        changed = self.set_product_name(english_name)
        if not self.product_name():
            raise PimAutomationError(
                "English Product Name was not retained in the Lithuanian field"
            )
        return changed

    def _select_combobox(self, placeholder: str, value: str, *, required: bool = True) -> bool:
        self.open_section("general")
        field = self._find_visible(By.CSS_SELECTOR, f"main input[placeholder={self._css_string(placeholder)}]")
        if field is None:
            if required:
                raise PimAutomationError(f"PIMBO combobox {placeholder!r} was not found")
            return False
        before = self._combobox_value(placeholder)
        if before.casefold() == value.casefold():
            return False
        self._click(field)
        self._assert_bound_product()
        field.send_keys(Keys.CONTROL, "a")
        field.send_keys(value)
        literal = self._xpath_literal(value)

        def option() -> Any | None:
            candidates = self.driver.find_elements(
                By.XPATH,
                f"//*[@role='option' and normalize-space()={literal}] | //button[normalize-space()={literal}]",
            )
            return next(iter(self._displayed(candidates)), None)

        selected = self._wait_until(option, f"PIMBO option {value!r} was not found", 6.0)
        self._click(selected)
        self._wait_until(
            lambda: self._combobox_value(placeholder).casefold() == value.casefold(),
            f"PIMBO option {value!r} was not selected",
            5.0,
        )
        return True

    def set_brand(self, brand: str) -> bool:
        return self._select_combobox("Search brands...", brand)

    def product_family(self) -> str:
        return self._combobox_value("Search families...")

    def ensure_product_family(self, expected: str = "Dviračiai") -> bool:
        self.open_section("general")
        field = self._find_visible(By.CSS_SELECTOR, "main input[placeholder='Search families...']")
        if field is None:
            raise PimAutomationError("Product Family combobox was not found")
        current = self._combobox_value("Search families...")
        if current.casefold() == expected.casefold():
            return False
        # The family is an explicit workflow choice. A stale/incorrect current
        # value must be replaced, not treated as a reason to abandon the run.
        return self._select_combobox("Search families...", expected)

    def _selected_category(self) -> str:
        self.open_section("general")
        search = self._find_visible(By.CSS_SELECTOR, "main input[placeholder='Search categories...']")
        if search is None:
            return ""
        direct = _clean(search.get_attribute("value"))
        if direct:
            return direct
        value = self.driver.execute_script(
            """
            const input = arguments[0];
            const scopes = [];
            const combo = input.closest('[role="combobox"]');
            if (combo) scopes.push(combo);
            let node = input.parentElement;
            for (let depth = 0; node && depth < 4; depth++, node = node.parentElement) {
              if (!scopes.includes(node)) scopes.push(node);
            }
            for (const scope of scopes) {
              const matchingInputs = scope.querySelectorAll(
                'input[placeholder="Search categories..."]'
              );
              if (matchingInputs.length > 1) continue;
              const candidates = (scope.innerText || '').split(/\\n/)
                .map(v => v.trim()).filter(Boolean)
                .filter(v => !/search categories|product categor|magicai|suggest categor/i.test(v))
                .filter(v => !/^(category|categories|required|draft|in review|published|disabled|status|import)$/i.test(v));
              if (candidates.length) return candidates[0];
            }
            return '';
            """,
            search,
        )
        return _clean(value)

    @staticmethod
    def _valid_category(value: str) -> bool:
        normalized = _clean(value).casefold()
        return bool(normalized) and normalized not in {
            "import",
            "draft",
            "in review",
            "published",
            "disabled",
            "status",
            "category",
            "categories",
        }

    def attribute_value(self, name: str) -> str | None:
        self.open_section("attributes")
        field = self._field_after_label(name, placeholder="Search or add new...")
        if field is None:
            return None
        return _clean(field.get_attribute("value"))

    def set_attribute(self, name: str, value: str) -> bool | None:
        self._assert_bound_product()
        self.open_section("attributes")
        field = self._field_after_label(name, placeholder="Search or add new...")
        if field is None:
            return None
        before = _clean(field.get_attribute("value"))
        if before.casefold() == _clean(value).casefold():
            return False
        self._click(field)
        field.send_keys(Keys.CONTROL, "a")
        field.send_keys(value)
        literal = self._xpath_literal(value)
        candidates = self._wait_until(
            lambda: self._displayed(
                self.driver.find_elements(
                    By.XPATH,
                    f"//*[@role='option' and normalize-space()={literal}] | //button[normalize-space()={literal}]",
                )
            ),
            f"Attribute option {value!r} for {name!r} was not found",
            5.0,
        )
        self._click(candidates[0])
        return True

    def clear_attribute(self, name: str) -> bool | None:
        self.open_section("attributes")
        field = self._field_after_label(name, placeholder="Search or add new...")
        if field is None:
            return None
        if not _clean(field.get_attribute("value")):
            return False
        self._click(field)
        field.send_keys(Keys.CONTROL, "a")
        field.send_keys(Keys.BACKSPACE)
        return True

    def specification_value(self, name: str) -> str | None:
        self.open_section("specifications")
        field = self._field_after_label(name, placeholder="Enter value...")
        return _clean(field.get_attribute("value")) if field is not None else None

    def specification_field_count(self) -> int:
        """Return Family-provided specification row count without changing data."""
        self.open_section("specifications")
        panel = self._active_panel()
        if panel is None:
            return 0
        return len(panel.find_elements(By.CSS_SELECTOR, "input[placeholder='Enter value...']"))

    @staticmethod
    def validate_specification_transition(
        before: Iterable[str],
        after: Iterable[str],
    ) -> tuple[int, tuple[int, ...]]:
        """Return filled-empty count and indexes of illegally overwritten values."""
        old_values = list(before)
        new_values = list(after)
        filled = sum(
            1 for index, old in enumerate(old_values)
            if not _clean(old)
            and index < len(new_values)
            and _clean(new_values[index])
        )
        overwritten = tuple(
            index for index, old in enumerate(old_values)
            if _clean(old)
            and index < len(new_values)
            and _clean(new_values[index]) != _clean(old)
        )
        return filled, overwritten

    def _set_specification_in_open_section(
        self,
        name: str,
        value: str,
        *,
        overwrite: bool,
    ) -> bool | None:
        desired = _clean(value)
        changed = False
        last_error: Exception | None = None
        for _attempt in range(2):
            field = self._field_after_label(name, placeholder="Enter value...")
            if field is None:
                return None
            before = _clean(field.get_attribute("value"))
            if before == desired:
                return changed
            if before and not overwrite:
                return False
            self._set_input_value(field, value)
            changed = True
            try:
                self._wait_for_stable_specification_value(name, desired)
                return True
            except Exception as error:
                last_error = error
        raise PimAutomationError(
            f"Specification {name!r} did not retain {desired!r}: {last_error}"
        )

    def _wait_for_stable_specification_value(
        self,
        name: str,
        expected: str,
        *,
        timeout: float = 1.5,
        stable_for: float = 0.12,
    ) -> None:
        """Wait through React rerenders until a specification value is stable."""

        deadline = time.monotonic() + timeout
        stable_since: float | None = None
        last_value = ""
        while time.monotonic() < deadline:
            field = self._field_after_label(name, placeholder="Enter value...")
            if field is not None:
                try:
                    last_value = _clean(field.get_attribute("value"))
                except Exception:
                    last_value = ""
                if last_value == expected:
                    stable_since = stable_since or time.monotonic()
                    if time.monotonic() - stable_since >= stable_for:
                        return
                else:
                    stable_since = None
            time.sleep(0.04)
        raise PimAutomationError(
            f"Specification {name!r} remained {last_value!r}, expected {expected!r}"
        )

    def set_specification(
        self,
        name: str,
        value: str,
        *,
        overwrite: bool = True,
    ) -> bool | None:
        self.open_section("specifications")
        return self._set_specification_in_open_section(
            name,
            value,
            overwrite=overwrite,
        )

    def set_specifications(
        self,
        values: Mapping[str, str] | Iterable[tuple[str, str]],
        *,
        overwrite: bool = True,
        move_if_empty: Iterable[tuple[str, str]] = (),
    ) -> dict[str, bool | None]:
        """Set and migrate specification values after opening the tab once.

        Each ``move_if_empty`` pair is ``(legacy_name, target_name)``. The
        legacy value takes precedence over the planned target value when the
        target is empty. A populated target is preserved. The legacy value is
        cleared only after the target field has been found.
        """

        items = tuple(values.items() if isinstance(values, Mapping) else values)
        planned = dict(items)
        migrations = tuple(move_if_empty)
        migration_targets = {target for _source, target in migrations}
        self.open_section("specifications")

        results: dict[str, bool | None] = {}
        for source_name, target_name in migrations:
            source_field = self._field_after_label(
                source_name,
                placeholder="Enter value...",
            )
            target_field = self._field_after_label(
                target_name,
                placeholder="Enter value...",
            )
            source_value = _clean(
                source_field.get_attribute("value") if source_field is not None else ""
            )
            target_value = _clean(
                target_field.get_attribute("value") if target_field is not None else ""
            )
            fallback_value = _clean(planned.get(target_name, ""))

            if target_field is None and (source_value or fallback_value):
                raise PimAutomationError(
                    f"Target specification {target_name!r} was not found; "
                    f"legacy {source_name!r} was not cleared"
                )
            if target_field is None:
                results[target_name] = None
            elif target_value:
                results[target_name] = False
            elif source_value or fallback_value:
                results[target_name] = self._set_specification_in_open_section(
                    target_name,
                    source_value or fallback_value,
                    overwrite=True,
                )
            else:
                results[target_name] = False

            # Re-resolve after the target input event in case React rerendered
            # this specification group, then clear only the legacy value.
            source_field = self._field_after_label(
                source_name,
                placeholder="Enter value...",
            )
            if source_field is None:
                results[source_name] = None
            elif _clean(source_field.get_attribute("value")):
                results[source_name] = self._set_specification_in_open_section(
                    source_name,
                    "",
                    overwrite=True,
                )
            else:
                results[source_name] = False

        for name, value in items:
            if name in migration_targets:
                continue
            results[name] = self._set_specification_in_open_section(
                name,
                value,
                overwrite=overwrite,
            )
        return results

    @staticmethod
    def _variant_sizes_from_axis_text(value: str) -> list[str]:
        """Extract frame-size values from one labelled Variants axis block."""

        text = str(value or "").replace("\xa0", " ")
        label = re.search(
            r"(?im)(?:^|[\n;|])\s*"
            r"(?:frame\s+size|rėmo\s+dydis|remo\s+dydis|"
            r"rozmiar(?:\s+ramy)?|dydis|size)\s*(?::|[-–])?\s*",
            text,
        )
        if label is None:
            return []
        payload = text[label.end():]
        symbolic_pattern = (
            r"(?<![A-Z0-9])(?:XXXS|3XS|XXS|2XS|XS|XXXL|3XL|XXL|2XL|"
            r"XL|4XL|5XL|S|M|L)(?![A-Z0-9])"
        )
        values = re.findall(symbolic_pattern, payload.upper())
        values.extend(
            match.group(0).strip()
            for match in re.finditer(
                r"(?i)(?<![\d.,])\d{2}(?:[.,]\d+)?\s*(?:CM|[\"″])?(?![\d.,A-Z])",
                payload,
            )
        )
        return list(dict.fromkeys(_clean(item) for item in values if _clean(item)))

    @staticmethod
    def _standalone_variant_size(value: str) -> str:
        candidate = _clean(value)
        if re.fullmatch(
            r"(?i)(?:XXXS|3XS|XXS|2XS|XS|S|M|L|XL|XXL|2XL|XXXL|3XL|4XL|5XL|"
            r"\d{2}(?:[.,]\d+)?\s*(?:CM|[\"″])?)",
            candidate,
        ):
            return candidate
        return ""

    def collect_variant_sizes(self) -> list[str]:
        """Read frame sizes without opening or modifying any variant."""

        self.open_section("variants")
        panel = self._active_panel()
        if panel is None:
            return []
        values: list[str] = []

        def extend(items: Iterable[str]) -> None:
            for item in items:
                cleaned = _clean(item)
                if cleaned and cleaned.casefold() not in {
                    existing.casefold() for existing in values
                }:
                    values.append(cleaned)

        buttons = panel.find_elements(
            By.CSS_SELECTOR, "button[title='Edit axis values']"
        )
        for button in buttons:
            candidate_texts = [
                button.text or "",
                button.get_attribute("aria-label") or "",
            ]
            try:
                candidate_texts.extend(self.driver.execute_script(
                    """
                    const values = [];
                    let node = arguments[0];
                    for (let depth = 0; depth < 5 && node; depth += 1) {
                      node = node.parentElement;
                      if (node) values.push(node.innerText || '');
                    }
                    return values;
                    """,
                    button,
                ) or [])
            except Exception:
                pass
            for candidate in candidate_texts:
                parsed = self._variant_sizes_from_axis_text(candidate)
                if parsed:
                    extend(parsed)
                    break

        tables = panel.find_elements(By.CSS_SELECTOR, "table")
        for table in tables:
            # Some PIMBO layouts render "Size: M" in an axis-values cell.
            for cell in table.find_elements(By.CSS_SELECTOR, "tbody td"):
                extend(self._variant_sizes_from_axis_text(cell.text or ""))

            # Other layouts dedicate a table column to Size/Dydis/Rozmiar.
            headers = table.find_elements(By.CSS_SELECTOR, "thead th")
            size_columns = [
                index
                for index, header in enumerate(headers)
                if _clean(header.text).casefold() in {
                    "size",
                    "frame size",
                    "dydis",
                    "rėmo dydis",
                    "remo dydis",
                    "rozmiar",
                    "rozmiar ramy",
                }
            ]
            for row in table.find_elements(By.CSS_SELECTOR, "tbody tr"):
                cells = row.find_elements(By.CSS_SELECTOR, "td")
                for index in size_columns:
                    if index < len(cells):
                        extend((self._standalone_variant_size(cells[index].text),))
        return values

    def seo_copy(self) -> dict[str, str]:
        """Read localized SEO inputs by semantic label/placeholder."""
        self.open_section("seo")
        panel = self._active_panel()
        if panel is None:
            return {}
        result: dict[str, str] = {}
        elements = self._displayed(panel.find_elements(By.CSS_SELECTOR, "input, textarea"))
        for index, element in enumerate(elements):
            if (element.get_attribute("type") or "").casefold() in {
                "checkbox", "file", "hidden", "radio",
            }:
                continue
            value = _clean(element.get_attribute("value"))
            key = _clean(
                element.get_attribute("aria-label")
                or element.get_attribute("name")
                or element.get_attribute("placeholder")
                or f"seo_{index}"
            )
            if key:
                result[key] = value
        return result

    def localized_copy_snapshot(self, locale: str) -> dict[str, Any]:
        self.switch_locale(locale)
        return {
            "name": self.product_name(),
            "description": self.description_html(),
        }
