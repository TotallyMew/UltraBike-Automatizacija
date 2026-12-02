"""MagicAI modal automation for name, description, category, specifications, and translation."""

from __future__ import annotations

from typing import Any, Iterable

from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import Select

from Managers.pimbo_editor.models import (
    PimAiStepResult,
    PimAutomationError,
    _clean,
    _is_lithuanian_copy,
    _strip_html,
)


class PimboMagicAiMixin:
    """Automate PIMBO MagicAI panels and field/product translation dialogs."""

    def _magic_panel(self, heading: str) -> Any | None:
        literal = self._xpath_literal(heading)
        headings = self._displayed(
            self.driver.find_elements(
                By.XPATH,
                f"//main//*[self::h2 or self::h3][normalize-space()={literal}]",
            )
        )
        if not headings:
            return None
        candidates = headings[0].find_elements(
            By.XPATH,
            "ancestor::div[.//button[normalize-space()='Cancel']][1]",
        )
        return candidates[0] if candidates else headings[0].find_element(By.XPATH, "..")

    def _choose_magic_template(self, panel: Any, template: str) -> None:
        combos = self._displayed(panel.find_elements(By.CSS_SELECTOR, "[role='combobox']"))
        if not combos:
            raise PimAutomationError("MagicAI template combobox was not found")
        self._click(combos[0])
        literal = self._xpath_literal(template)
        option = self._wait_until(
            lambda: next(
                iter(
                    self._displayed(
                        self.driver.find_elements(
                            By.XPATH,
                            f"//*[@role='option' and normalize-space()={literal}] | //button[normalize-space()={literal}]",
                        )
                    )
                ),
                None,
            ),
            f"Required MagicAI template {template!r} was not found",
            6.0,
        )
        self._click(option)

    def _wait_magic_apply(self, panel: Any, timeout: float = 60.0) -> None:
        self._wait_until(
            lambda: next(
                (
                    button
                    for button in panel.find_elements(By.XPATH, ".//button[normalize-space()='Apply']")
                    if button.is_displayed() and button.is_enabled()
                ),
                None,
            ),
            "MagicAI did not produce an applicable result",
            timeout,
        )

    def _cancel_magic(self, panel: Any | None) -> None:
        if panel is None:
            return
        buttons = self._displayed(panel.find_elements(By.XPATH, ".//button[normalize-space()='Cancel']"))
        if buttons:
            self._click(buttons[-1])

    def generate_product_name(self) -> PimAiStepResult:
        self.switch_locale("lt")
        self.open_section("general")
        button = self._find_visible(
            By.CSS_SELECTOR,
            "main button[title='Generate product name with MagicAI']",
        )
        if button is None:
            raise PimAutomationError("Product name MagicAI button was not found")
        before = self.product_name()
        for attempt in (1, 2):
            self._click(button)
            panel = self._wait_until(
                lambda: self._magic_panel("MagicAI — Generate product name"),
                "Product name MagicAI panel did not open",
            )
            try:
                self._choose_magic_template(panel, self.title_template)
                action = "Generate" if attempt == 1 else "Regenerate"
                actions = self._displayed(panel.find_elements(By.XPATH, f".//button[normalize-space()='{action}']"))
                if not actions:
                    actions = self._displayed(panel.find_elements(By.XPATH, ".//button[normalize-space()='Generate']"))
                if not actions:
                    raise PimAutomationError("MagicAI Generate button was not found")
                self._click(actions[0])
                self._wait_magic_apply(panel)
                apply_button = self._displayed(panel.find_elements(By.XPATH, ".//button[normalize-space()='Apply']"))[0]
                self._click(apply_button)
                self._wait_until(
                    lambda: self._magic_panel("MagicAI — Generate product name") is None,
                    "Name MagicAI panel did not close",
                )
                generated = self.product_name()
                if len(generated) >= 5:
                    return PimAiStepResult("product_name", True, generated != before, attempt)
            except Exception:
                self._cancel_magic(panel)
                if attempt == 2:
                    raise
        raise PimAutomationError("MagicAI returned an invalid product name twice")

    def generate_description(self) -> PimAiStepResult:
        self.switch_locale("lt")
        self.open_section("general")
        before = self.description_html()
        if not _strip_html(before):
            raise PimAutomationError(
                "Description source is empty; Description MagicAI was not run"
            )
        for attempt in (1, 2):
            buttons = self._displayed(
                self.driver.find_elements(By.XPATH, "//main//button[normalize-space()='MagicAI']")
            )
            if not buttons:
                raise PimAutomationError("Description MagicAI button was not found")
            self._click(buttons[0])
            panel = self._wait_until(
                lambda: self._magic_panel("MagicAI — Generate description"),
                "Description MagicAI panel did not open",
            )
            try:
                self._choose_magic_template(panel, self.description_template)
                actions = self._displayed(
                    panel.find_elements(
                        By.XPATH,
                        ".//button[normalize-space()='Generate' or normalize-space()='Regenerate']",
                    )
                )
                if not actions:
                    raise PimAutomationError("Description MagicAI generate action was not found")
                self._click(actions[-1] if attempt > 1 else actions[0])
                self._wait_magic_apply(panel)
                apply_button = self._displayed(panel.find_elements(By.XPATH, ".//button[normalize-space()='Apply']"))[0]
                self._click(apply_button)
                self._wait_until(
                    lambda: self._magic_panel("MagicAI — Generate description") is None,
                    "Description MagicAI panel did not close",
                )
                generated = self.description_html()
                if _is_lithuanian_copy(generated):
                    return PimAiStepResult("description", True, generated != before, attempt)
                # Keep the generated copy and translate this description field
                # itself into LT. This is intentionally distinct from the
                # product-wide Translate action.
                try:
                    translated = self.translate_current_description_to_lt(generated)
                    if _is_lithuanian_copy(translated):
                        return PimAiStepResult(
                            "description",
                            True,
                            translated != before,
                            attempt,
                            "MagicAI description translated to Lithuanian using Translate current field",
                        )
                    raise PimAutomationError(
                        "Description field translation did not produce Lithuanian text"
                    )
                except Exception as translation_error:
                    # The original full KROSS description is the safe final
                    # fallback if the field-level translator itself fails.
                    self.set_description_html(before)
                    return PimAiStepResult(
                        "description",
                        True,
                        False,
                        attempt,
                        "Description field translation failed; kept the complete "
                        f"KROSS description ({translation_error})",
                    )
            except Exception:
                self._cancel_magic(panel)
                try:
                    if self.description_html() != before:
                        self.set_description_html(before)
                except Exception:
                    pass
                if attempt == 2:
                    raise
        raise PimAutomationError("MagicAI returned a non-Lithuanian or empty description twice")

    def suggest_category(self, family: str = "Dviračiai") -> PimAiStepResult:
        self.switch_locale("lt")
        self.open_section("general")
        button = self._find_visible(
            By.CSS_SELECTOR,
            "main button[title='Suggest categories with MagicAI']",
        )
        if button is None:
            raise PimAutomationError("Category MagicAI button was not found")
        before = self._selected_category()
        self._click(button)
        try:
            after = self._wait_until(
                lambda: (
                    value
                    if (value := self._selected_category()) != before
                    and self._valid_category(value)
                    else ""
                ),
                "Category MagicAI did not select a category",
                30.0,
            )
            return PimAiStepResult("category", True, True, 1, after)
        except TimeoutException as error:
            # MagicAI is allowed to retain an already-valid category. Do not
            # click it a second time and then wait for an artificial change.
            current = self._selected_category()
            if current == before and self._valid_category(current):
                return PimAiStepResult(
                    "category",
                    True,
                    False,
                    1,
                    f"MagicAI kept the existing category: {current}",
                )
            raise PimAutomationError(str(error)) from error

    def fill_empty_specifications_with_ai(
        self, source_text: str, *, excluded_fields: Iterable[str] = (),
    ) -> PimAiStepResult:
        """Fill empty values while preserving excluded fields, including blanks."""
        source_text = str(source_text or "").strip()
        if not source_text:
            raise PimAutomationError("Specification MagicAI source text is empty")
        self.open_section("specifications")
        panel = self._active_panel()
        if panel is None:
            raise PimAutomationError("Specifications panel was not found")
        buttons = self._displayed(panel.find_elements(By.XPATH, ".//button[normalize-space()='MagicAI']"))
        if not buttons:
            return PimAiStepResult("specifications", True, False, 0, "MagicAI unavailable for this product schema")

        spec_inputs = panel.find_elements(By.CSS_SELECTOR, "input[placeholder='Enter value...']")
        preserved = {}
        excluded_indexes = set()
        for name in dict.fromkeys(excluded_fields):
            field = self._field_after_label(name, placeholder="Enter value...")
            if field is not None:
                if field not in spec_inputs:
                    raise PimAutomationError(f"Excluded specification {name!r} could not be identified")
                preserved[name] = str(field.get_attribute("value") or "")
                excluded_indexes.add(spec_inputs.index(field))
        before = [str(item.get_attribute("value") or "") for item in spec_inputs]
        eligible_before = [value for index, value in enumerate(before) if index not in excluded_indexes]
        empty_before = sum(not _clean(value) for value in eligible_before)
        if empty_before == 0:
            return PimAiStepResult(
                "specifications", True, False, 0, "no empty specification fields"
            )

        last_filled = 0
        for attempt in (1, 2):
            panel = self._active_panel()
            buttons = self._displayed(
                panel.find_elements(By.XPATH, ".//button[normalize-space()='MagicAI']")
            ) if panel else []
            if not buttons:
                raise PimAutomationError("Specification MagicAI button was not found")
            self._click(buttons[0])
            textarea = self._wait_until(
                lambda: self._find_visible(By.CSS_SELECTOR, "main textarea"),
                "Specification MagicAI source field did not appear",
            )
            self._set_input_value(textarea, source_text)
            extract = self._wait_until(
                lambda: self._find_visible(By.XPATH, "//main//button[normalize-space()='Extract & fill']"),
                "Specification MagicAI Extract & fill button was not found",
            )
            try:
                self._click(extract)
                self._wait_until(
                    lambda: self._find_visible(By.XPATH, "//main//button[normalize-space()='Extract & fill']") is None,
                    "Specification MagicAI did not finish",
                    90.0,
                )
            finally:
                # PIMBO extracts all empty fields together. Restore manual fields
                # before validation or Save, even if extraction failed partway.
                for name, value in preserved.items():
                    restored = self._set_specification_in_open_section(name, value, overwrite=True)
                    if restored is None:
                        raise PimAutomationError(f"Excluded specification {name!r} could not be restored")
            panel = self._active_panel()
            after_inputs = panel.find_elements(By.CSS_SELECTOR, "input[placeholder='Enter value...']") if panel else []
            after = [str(item.get_attribute("value") or "") for item in after_inputs]
            if excluded_indexes and len(after) != len(before):
                raise PimAutomationError("Specification fields changed during MagicAI; product was not saved")
            last_filled, changed_existing = self.validate_specification_transition(
                eligible_before,
                [value for index, value in enumerate(after) if index not in excluded_indexes],
            )
            if changed_existing:
                raise PimAutomationError(
                    "Specification MagicAI changed already-filled fields; product was not saved"
                )
            if last_filled:
                return PimAiStepResult(
                    "specifications",
                    True,
                    True,
                    attempt,
                    f"filled {last_filled} of {empty_before} empty specifications",
                )
        raise PimAutomationError(
            f"Specification MagicAI filled 0 of {empty_before} empty fields after two attempts"
        )

    def _select_translation_source_lt(self, panel: Any) -> None:
        native_selects = self._displayed(panel.find_elements(By.TAG_NAME, "select"))
        for element in native_selects:
            options = Select(element).options
            for option in options:
                option_text = _clean(option.text).casefold()
                if (
                    option_text == "lt"
                    or "lithuanian" in option_text
                    or "lietuvi" in option_text
                ):
                    Select(element).select_by_visible_text(option.text)
                    return

        combos = self._displayed(panel.find_elements(By.CSS_SELECTOR, "[role='combobox']"))
        if not combos:
            raise PimAutomationError("Translation source language control was not found")
        combo = combos[0]
        current = _clean(combo.text or combo.get_attribute("value")).casefold()
        if current == "lt" or "lithuanian" in current or "lietuvi" in current:
            return
        self._click(combo)
        options = self._wait_until(
            lambda: self._displayed(
                self.driver.find_elements(
                    By.XPATH,
                    "//*[@role='option' and (contains(normalize-space(),'Lithuanian')"
                    " or normalize-space()='LT' or contains(normalize-space(),'Lietuvi'))]",
                )
            ),
            "Lithuanian translation source option was not found",
            6.0,
        )
        self._click(options[0])

    def _panel_checkbox(self, panel: Any, text: str) -> Any | None:
        literal = self._xpath_literal(text)
        candidates = panel.find_elements(
            By.XPATH,
            f".//*[@role='checkbox' and contains(@aria-label, {literal})]"
            f" | .//input[@type='checkbox' and contains(@aria-label, {literal})]"
            f" | .//label[contains(normalize-space(), {literal})]//*[@role='checkbox' or @type='checkbox']",
        )
        visible = self._displayed(candidates)
        return visible[0] if visible else (candidates[0] if candidates else None)

    @staticmethod
    def _checkbox_checked(element: Any) -> bool:
        return bool(
            element.is_selected()
            or element.get_attribute("aria-checked") == "true"
            or element.get_attribute("data-state") == "checked"
        )

    def _ensure_translation_checkbox(
        self,
        fallback_panel: Any,
        text: str,
        expected: bool,
    ) -> None:
        panel_title = "MagicAI — Translate product copy"

        def resolve() -> Any | None:
            panel = self._magic_panel(panel_title) or fallback_panel
            return self._panel_checkbox(panel, text)

        box = resolve()
        if box is None:
            raise PimAutomationError(f"{text} checkbox was not found")
        if self._checkbox_checked(box) != expected:
            self._click(box)
        self._wait_until(
            lambda: (
                candidate
                if (candidate := resolve()) is not None
                and self._checkbox_checked(candidate) == expected
                else None
            ),
            f"{text} checkbox did not become {'checked' if expected else 'unchecked'}",
            6.0,
        )

    def _current_field_translation_panel(self) -> Any | None:
        phrase = "translate current field"
        lower = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        upper = "abcdefghijklmnopqrstuvwxyz"
        dialogs = self._displayed(self.driver.find_elements(
            By.XPATH,
            "//*[@role='dialog' and .//*[contains(translate(normalize-space(.), "
            f"'{lower}', '{upper}'), '{phrase}')]]",
        ))
        if dialogs:
            return dialogs[-1]

        markers = self._displayed(self.driver.find_elements(
            By.XPATH,
            "//*[self::label or self::span or self::p or self::div]"
            "[contains(translate(normalize-space(.), "
            f"'{lower}', '{upper}'), '{phrase}')]",
        ))
        markers.sort(key=lambda item: len(_clean(getattr(item, "text", ""))))
        for marker in markers:
            containers = marker.find_elements(
                By.XPATH,
                "ancestor::div[.//button[normalize-space()='Translate']][1]",
            )
            visible = self._displayed(containers)
            if visible:
                return visible[0]
        return None

    def _description_translate_button(self) -> Any | None:
        self.open_section("general")
        iframe = self._find_visible(By.CSS_SELECTOR, "main iframe.tox-edit-area__iframe")
        if iframe is None:
            return None
        xpath = (
            "ancestor::div[.//button[normalize-space()='Translate' "
            "or contains(@title, 'Translate')]][1]"
            "//button[normalize-space()='Translate' or contains(@title, 'Translate')]"
        )
        buttons = self._displayed(iframe.find_elements(By.XPATH, xpath))
        return buttons[0] if buttons else None

    def _select_current_field_translation_target_lt(self, panel: Any) -> None:
        label_xpath = ".//*[normalize-space()='Translate to']/following::select[1]"
        native = self._displayed(panel.find_elements(By.XPATH, label_xpath))
        if not native:
            native = self._displayed(panel.find_elements(By.TAG_NAME, "select"))
        for element in native:
            selector = Select(element)
            for option in selector.options:
                text = _clean(option.text).casefold()
                if "lithuanian" in text or "lietuvi" in text or text.startswith("lt"):
                    selector.select_by_visible_text(option.text)
                    return

        combos = self._displayed(panel.find_elements(
            By.XPATH,
            ".//*[normalize-space()='Translate to']/following::*[@role='combobox'][1]",
        ))
        if not combos:
            combos = self._displayed(panel.find_elements(By.CSS_SELECTOR, "[role='combobox']"))
        if not combos:
            raise PimAutomationError("Description Translate to control was not found")
        self._click(combos[-1])
        options = self._wait_until(
            lambda: self._displayed(self.driver.find_elements(
                By.XPATH,
                "//*[@role='option' or self::button]"
                "[contains(normalize-space(), 'Lithuanian') "
                "or contains(normalize-space(), 'Lietuvi') "
                "or starts-with(normalize-space(), 'LT')]",
            )),
            "Lithuanian (LT) translation target was not found",
            8.0,
        )
        self._click(options[-1])

    def translate_current_description_to_lt(self, generated_html: str) -> str:
        """Translate the currently generated description field into Lithuanian."""

        self.switch_locale("lt")
        self.open_section("general")
        button = self._wait_until(
            self._description_translate_button,
            "Description field Translate button was not found",
            8.0,
        )
        self._click(button)
        panel = self._wait_until(
            self._current_field_translation_panel,
            "Description field translation dialog did not open",
            8.0,
        )
        current_field = self._panel_checkbox(panel, "Translate current field")
        if current_field is None:
            raise PimAutomationError("Translate current field checkbox was not found")
        checked = (
            current_field.is_selected()
            or current_field.get_attribute("aria-checked") == "true"
        )
        if not checked:
            self._click(current_field)
        self._select_current_field_translation_target_lt(panel)

        actions = self._displayed(
            panel.find_elements(By.XPATH, ".//button[normalize-space()='Translate']")
        )
        if not actions:
            raise PimAutomationError("Description field Translate action was not found")
        self._click(actions[-1])
        self._wait_until(
            lambda: self._current_field_translation_panel() is None,
            "Description field translation did not finish",
            120.0,
        )
        return self._wait_until(
            lambda: (
                current
                if (current := self.description_html()) != generated_html
                and _is_lithuanian_copy(current)
                else ""
            ),
            "Description field translation did not produce Lithuanian copy",
            30.0,
        )

    def _run_translation_dialog(self, overwrite: bool) -> bool:
        self.switch_locale("lt")
        button = self._wait_until(
            lambda: self._find_visible(
                By.XPATH,
                "//main//h1/following::button[normalize-space()='Translate'][1]",
            ),
            "Top-level PIMBO Translate button was not found",
        )
        self._click(button)
        panel = self._wait_until(
            lambda: self._magic_panel("MagicAI — Translate product copy"),
            "PIMBO translation panel did not open",
        )
        self._select_translation_source_lt(panel)
        for language in ("English", "Latvian", "Estonian"):
            self._ensure_translation_checkbox(panel, language, True)
        self._ensure_translation_checkbox(
            panel,
            "Overwrite existing translations",
            overwrite,
        )

        panel = self._wait_until(
            lambda: self._magic_panel("MagicAI — Translate product copy"),
            "PIMBO translation panel disappeared before confirmation",
            6.0,
        )
        actions = self._displayed(
            panel.find_elements(By.XPATH, ".//button[normalize-space()='Translate']")
        )
        if not actions:
            raise PimAutomationError("Translation confirmation button was not found")
        self._click(actions[-1])
        self._wait_until(
            lambda: self._magic_panel("MagicAI — Translate product copy") is None,
            "PIMBO translation did not finish",
            120.0,
        )
        return True

    @staticmethod
    def _translation_validation_error(
        before: dict[str, dict[str, Any]],
        after: dict[str, dict[str, Any]],
        *,
        allow_unchanged: bool = False,
    ) -> str:
        problems: list[str] = []
        for locale in ("en", "lv", "ee"):
            current = after.get(locale, {})
            if not _clean(current.get("name")):
                problems.append(f"{locale.upper()} name is empty")
            if not _strip_html(str(current.get("description") or "")):
                problems.append(f"{locale.upper()} description is empty")
            if current == before.get(locale) and not allow_unchanged:
                problems.append(f"{locale.upper()} copy was not updated")
        return "; ".join(problems)

    def translate_lt_to_all(self, *, overwrite: bool = True, allow_unchanged: bool = False) -> PimAiStepResult:
        before = {
            locale: self.localized_copy_snapshot(locale)
            for locale in ("en", "lv", "ee")
        }
        last_error = ""
        for attempt in (1, 2):
            try:
                completed = self._run_translation_dialog(overwrite) is True
                after = {
                    locale: self.localized_copy_snapshot(locale)
                    for locale in ("en", "lv", "ee")
                }
                last_error = self._translation_validation_error(
                    before, after, allow_unchanged=allow_unchanged and completed,
                )
                if not last_error:
                    self.switch_locale("lt")
                    return PimAiStepResult(
                        "translation", True, True, attempt, "LT → EN, LV, EE (overwrite)"
                    )
            except Exception as error:
                last_error = str(error)
                self._cancel_magic(self._magic_panel("MagicAI — Translate product copy"))
        self.switch_locale("lt")
        raise PimAutomationError(
            f"Translation validation failed after two attempts: {last_error}"
        )

    def run_full_magic_ai(self, source_text: str) -> tuple[PimAiStepResult, ...]:
        """Run the full product enrichment sequence, without saving."""

        steps = []
        for action in (
            self.generate_product_name,
            self.generate_description,
            lambda: self.suggest_category("Dviračiai"),
            lambda: self.fill_empty_specifications_with_ai(source_text),
            lambda: self.translate_lt_to_all(overwrite=True),
        ):
            step = action()
            if not isinstance(step, PimAiStepResult) or not step.success:
                raise PimAutomationError(getattr(step, "detail", "") or "A required MagicAI step failed")
            steps.append(step)
        self.switch_locale("lt")
        return tuple(steps)
