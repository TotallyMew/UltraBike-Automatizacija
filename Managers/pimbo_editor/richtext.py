"""HugeRTE/TinyMCE rich-text description reading, source dialog paste, and diff diagnostics."""

from __future__ import annotations

from typing import Mapping

from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By

from Managers.pimbo_editor.models import (
    DESCRIPTION_EXPORT_JS,
    PimAutomationError,
    _strip_html,
)


class PimboRichTextMixin:
    """Read, update, and verify HugeRTE/TinyMCE product descriptions."""

    def description_html(self, *, require_content: bool = False) -> str:
        """Read the current locale after the rich-text editor has initialized.

        Basic Info becomes ready before HugeRTE mounts its iframe and supplies
        the saved HTML. An absent iframe is not an empty description. Source
        copying additionally waits through the editor's initial blank body.
        Export through the instance bound to the visible iframe: its live DOM
        includes media previews, selection shims and resize handles, whereas
        getContent() serializes the description and restores media attributes.
        """
        self.open_section("general")

        def read():
            # Re-resolve on every poll: React may replace the editor while the
            # section or locale is loading.
            iframe = self._find_visible(By.CSS_SELECTOR, "main iframe.tox-edit-area__iframe")
            if iframe is None:
                return False
            exported = self.driver.execute_script(DESCRIPTION_EXPORT_JS, iframe)
            if not isinstance(exported, dict) or not isinstance(exported.get("html"), str):
                return False
            value = exported["html"]
            if require_content and not _strip_html(value):
                return False
            # A ready, genuinely empty editor is a valid read for setters.
            return (value,)

        message = (
            "PIMBO description is empty or its content did not finish loading"
            if require_content
            else "HugeRTE description export API did not become ready for the visible editor"
        )
        return self._wait_until(read, message)[0]

    def set_description_html(self, value: str) -> bool:
        self.description_diff = {}
        self._assert_bound_product()
        self.open_section("general")
        before = self.description_html()
        expected = self.normalize_description_html(value, editor_cleanup=True)
        if self.normalize_description_html(before, editor_cleanup=True) == expected:
            return False

        # Use HugeRTE's own HTML dialog so its model and React onChange receive
        # the entire formatted description. Editing only the iframe DOM can
        # look correct while leaving the product's description state unchanged.
        source_selector = "main .tox button[aria-label='Source code']"
        source = self._find_visible(By.CSS_SELECTOR, source_selector)
        if source is None:
            overflow = self._wait_until(
                lambda: self._find_visible(
                    By.CSS_SELECTOR,
                    "main .tox button[aria-label='Reveal or hide additional toolbar items']",
                ),
                "HugeRTE additional toolbar control was not found",
            )
            self._click(overflow)
            source = self._wait_until(
                lambda: self._find_visible(By.CSS_SELECTOR, source_selector),
                "HugeRTE Source code button was not found",
            )
        self._click(source)
        dialog_xpath = (
            "//div[@role='dialog' and contains(@class,'tox-dialog')]"
            "[.//*[normalize-space()='Source Code']]"
        )
        dialog = self._wait_until(
            lambda: self._find_visible(By.XPATH, dialog_xpath),
            "HugeRTE Source Code dialog did not open",
        )
        field = self._wait_until(
            lambda: next(iter(self._displayed(dialog.find_elements(By.CSS_SELECTOR, "textarea.tox-textarea"))), None),
            "HugeRTE Source Code textarea was not found",
        )
        self._assert_bound_product()
        # Update the source dialog's textarea in one input event. WebDriver
        # typing emits key events for every character of every translation.
        # The dialog's Save still applies HTML through HugeRTE and React.
        self._set_input_value(field, value)
        if field.get_attribute("value") != value:
            self._description_mismatch(value, field.get_attribute("value"), "Source Code textarea input")
        save = self._wait_until(
            lambda: next(iter(self._displayed(dialog.find_elements(By.XPATH, ".//button[normalize-space()='Save']"))), None),
            "HugeRTE Source Code Save button was not found",
        )
        self._click(save)
        self._wait_until(
            lambda: self._find_visible(By.XPATH, dialog_xpath) is None,
            "HugeRTE Source Code dialog did not close",
        )
        retained = None

        def matches():
            nonlocal retained
            retained = self.description_html()
            return self.normalize_description_html(retained, editor_cleanup=True) == expected

        try:
            self._wait_until(matches, "Description HTML did not match after applying Source Code", 6.0)
        except TimeoutException:
            self._description_mismatch(value, retained, "HTML after applying Source Code")
        return True

    def _description_mismatch(self, source: str, retained: str | None, stage: str) -> None:
        from Utilities.DescriptionDiff import description_difference, save_description_diff

        expected = self.normalize_description_html(source)
        actual = self.normalize_description_html(retained or "")
        summary = description_difference(expected, None if retained is None else actual)
        try:
            directory = self.description_diagnostics_dir
            if directory is None:
                from Utilities.AppPaths import get_default_logs_dir

                directory = get_default_logs_dir() / "description-diffs"
            self.description_diff = save_description_diff(
                source,
                retained,
                expected=expected,
                actual=actual,
                directory=directory,
                product_id=self._bound_product_id,
                stage=stage,
            )
        except OSError as error:
            raise PimAutomationError(
                f"Description verification failed ({stage}). {summary} "
                f"Could not save the diff report: {error}"
            ) from error
        raise PimAutomationError(
            f"Description verification failed ({stage}). {summary} "
            f"Description diff report: {self.description_diff['report_path']}"
        )

    def set_localized_descriptions(
        self,
        descriptions: Mapping[str, str],
    ) -> tuple[str, ...]:
        """Set supplied description locales and always return the editor to LT."""

        changed_locales: list[str] = []
        try:
            for locale in self.LOCALES:
                html_value = str(descriptions.get(locale) or "").strip()
                if not html_value:
                    continue
                self.switch_locale(locale)
                if self.set_description_html(html_value):
                    changed_locales.append(locale)
        finally:
            self.switch_locale("lt")
        return tuple(changed_locales)
