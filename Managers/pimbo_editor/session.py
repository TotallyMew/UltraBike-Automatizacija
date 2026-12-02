"""Navigation, readiness, product binding, dirty checks, save/version verification, and publishing."""

from __future__ import annotations

import re
import time
from dataclasses import replace
from typing import Any, Callable, Iterable

from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import Select

from Managers.pimbo_editor.models import (
    STATUS_CONTROL_JS,
    PimAiStepResult,
    PimAutomationError,
    PimNonDraftError,
    PimPreparationResult,
    PimPreparationStatus,
    _clean,
    _strip_html,
)


class PimboSessionMixin:
    """Product page navigation, binding guards, dirty state, save, and publish lifecycle."""

    def _assert_bound_product(self) -> None:
        if self._bound_product_id and self.product_id != self._bound_product_id:
            raise PimAutomationError("A different PIMBO product is open; preparation stopped before editing it")

    def _log(self, message: str, **context: Any) -> None:
        if self.logger:
            self.logger.log("PimboProductEditor", message, **context)

    def _log_error(self, message: str, exception: Exception | None = None, **context: Any) -> None:
        if self.logger:
            self.logger.error("PimboProductEditor", message, exception=exception, **context)

    @staticmethod
    def _xpath_literal(value: str) -> str:
        if "'" not in value:
            return f"'{value}'"
        if '"' not in value:
            return f'"{value}"'
        return "concat(" + ', "\'", '.join(f"'{part}'" for part in value.split("'")) + ")"

    @staticmethod
    def _css_string(value: str) -> str:
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'

    def _wait_until(
        self,
        predicate: Callable[[], Any],
        message: str,
        timeout: float | None = None,
    ) -> Any:
        deadline = time.monotonic() + (self.timeout if timeout is None else timeout)
        last_error: Exception | None = None
        while time.monotonic() < deadline:
            try:
                value = predicate()
                if value:
                    return value
            except Exception as error:  # DOM may rerender between polls
                last_error = error
            time.sleep(0.15)
        suffix = f": {last_error}" if last_error else ""
        raise TimeoutException(f"{message}{suffix}")

    @staticmethod
    def _displayed(elements: Iterable[Any]) -> list[Any]:
        visible: list[Any] = []
        for element in elements:
            try:
                if element.is_displayed():
                    visible.append(element)
            except Exception:
                continue
        return visible

    def _find_visible(self, by: str, value: str) -> Any | None:
        return next(iter(self._displayed(self.driver.find_elements(by, value))), None)

    def _click(self, element: Any) -> None:
        self._assert_bound_product()
        self.driver.execute_script("arguments[0].scrollIntoView({block:'center'});", element)
        try:
            element.click()
        except Exception:
            self._assert_bound_product()
            self.driver.execute_script("arguments[0].click();", element)

    def _set_input_value(self, element: Any, value: str) -> None:
        self._assert_bound_product()
        value = str(value or "")
        self.driver.execute_script(
            """
            const element = arguments[0];
            const value = arguments[1];
            const proto = element instanceof HTMLTextAreaElement
              ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
            const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
            if (setter) setter.call(element, value); else element.value = value;
            element.dispatchEvent(new Event('input', {bubbles: true}));
            element.dispatchEvent(new Event('change', {bubbles: true}));
            """,
            element,
            value,
        )

    def wait_ready(self) -> None:
        self._wait_until(
            lambda: re.search(r"/dashboard/products/[^/?#]+", self.driver.current_url or "")
            and self._find_visible(By.CSS_SELECTOR, "main h1"),
            "PIMBO product editor did not become ready",
        )

    @property
    def product_id(self) -> str:
        match = re.search(r"/dashboard/products/([^/?#]+)", self.driver.current_url or "")
        return match.group(1) if match else ""

    def external_id(self) -> str:
        field = self._find_visible(By.CSS_SELECTOR, "input[placeholder='ERP / supplier identifier']")
        return _clean(field.get_attribute("value")) if field else ""

    def current_status(self) -> str:
        candidates = self.driver.find_elements(
            By.XPATH,
            "//main//*[translate(normalize-space(.),'*','')='Status']"
            "/following::*[self::input or self::button or @role='combobox'][1]",
        )
        for element in candidates:
            value = _clean(element.get_attribute("value") or element.text)
            if value.casefold() in {"draft", "in review", "published", "disabled"}:
                return value.title()

        try:
            value = self.driver.execute_script(
                """
                const allowed = new Set(['draft', 'in review', 'published', 'disabled']);
                const nodes = Array.from(document.querySelectorAll('main *'));
                const label = nodes.find(node =>
                  (node.textContent || '').replace('*', '').trim().toLowerCase() === 'status');
                let current = label?.parentElement;
                for (let depth = 0; current && depth < 6; depth++, current = current.parentElement) {
                  const lines = (current.innerText || '').split(/\\n/)
                    .map(v => v.trim().toLowerCase()).filter(Boolean);
                  const status = lines.find(line => allowed.has(line));
                  if (status) return status;
                }
                return '';
                """
            )
            if _clean(value).casefold() in {"draft", "in review", "published", "disabled"}:
                return _clean(value).title()
        except Exception:
            pass

        heading = self._find_visible(By.CSS_SELECTOR, "main h1")
        if heading is not None:
            badges = heading.find_elements(By.XPATH, "following::*[1]")
            if badges:
                value = _clean(badges[0].text)
                if value:
                    return value
        return "Unknown"

    def current_version(self) -> int | None:
        def read_visible_version() -> int | None:
            elements = self.driver.find_elements(
                By.XPATH,
                "//main//*[translate(normalize-space(.),'*','')='Version']"
                "/following::*[normalize-space()][1]",
            )
            for element in elements:
                text = element.text or element.get_attribute("textContent") or ""
                match = re.search(r"\d+", _clean(text))
                if match:
                    return int(match.group(0))
            return None

        version = read_visible_version()
        if version is not None:
            return version
        try:
            self.open_section("metadata")
        except Exception:
            return None
        version = read_visible_version()
        if version is not None:
            return version
        return None

    def save_button(self) -> Any | None:
        return self._find_visible(By.XPATH, "//main//button[normalize-space()='Save']")

    def is_dirty(self) -> bool:
        button = self.save_button()
        if button is None or not button.is_enabled():
            return False
        return not any(
            button.get_attribute(name) in {"", "true", "disabled"}
            for name in ("disabled", "aria-disabled", "data-disabled")
            if button.get_attribute(name) is not None
        )

    def _save_is_settled(self) -> bool:
        """A disabled Save while a request is running is not a completed Save."""
        button = self.save_button()
        if button is None or self.is_dirty():
            return False
        if any(button.get_attribute(name) == "true" for name in ("aria-busy", "data-loading")):
            return False
        return not self._displayed(button.find_elements(
            By.CSS_SELECTOR, ".animate-spin,[aria-busy='true'],[data-loading='true']"))

    def assert_draft(self, expected_code: str = "") -> tuple[int | None, str]:
        self.wait_ready()
        actual_code = self.external_id()
        if expected_code and actual_code.casefold() != expected_code.strip().casefold():
            raise PimAutomationError(
                f"Opened product code {actual_code!r}, expected {expected_code!r}"
            )
        status = self.current_status()
        if status.casefold() != "draft":
            raise PimNonDraftError(status)
        version = self.current_version()
        if version is None:
            raise PimAutomationError(
                "PIMBO product version could not be read before preparation"
            )
        return version, actual_code

    def begin(self, product_code: str, *, capture_content: bool = True) -> PimPreparationResult:
        """Guard a Draft edit; scoped copiers can supply their own field snapshot."""
        self._assert_bound_product()
        product_id = self.product_id
        if not product_id:
            raise PimAutomationError("No PIMBO product is open")
        try:
            version, actual_code = self.assert_draft(product_code)
            if self.product_id != product_id:
                raise PimAutomationError("PIMBO product changed during preparation checks")
            self._bound_product_id = product_id
            self._photo_upload_product_id = ""
            self.photo_upload = {}
            self._geometry_upload_changed = False
            self._geometry_upload_error = ""
            self._geometry_expected_sources = None
            self._size_table_upload_changed = False
            self._size_table_upload_error = ""
            self._size_table_expected_sources = None
            initial_fields = self.capture_field_state() if capture_content else {
                "status": "Draft", "external_id": actual_code}
            self._assert_bound_product()
            return PimPreparationResult(
                product_code=product_code,
                product_id=self.product_id,
                initial_version=version,
                initial_fields=initial_fields,
                final_url=self.driver.current_url,
            )
        except PimNonDraftError as error:
            return PimPreparationResult(
                product_code=product_code,
                product_id=self.product_id,
                initial_version=self.current_version(),
                status=PimPreparationStatus.BLOCKED_NON_DRAFT,
                final_url=self.driver.current_url,
                error=str(error),
            )

    def capture_field_state(self) -> dict[str, Any]:
        """Capture a compact pre-change state for audit and review."""
        self.switch_locale("lt")
        name = self.product_name()
        description = self.description_html()
        return {
            "status": self.current_status(),
            "external_id": self.external_id(),
            "product_name_lt": name,
            "description_lt_present": bool(_strip_html(description)),
            "brand": self._combobox_value("Search brands..."),
            "product_family": self._combobox_value("Search families..."),
            "category": self._selected_category(),
        }

    def open_section(self, section: str) -> None:
        self._assert_bound_product()
        desired = self.SECTION_VALUES.get(section.casefold(), section.casefold())
        selects = self._displayed(self.driver.find_elements(By.CSS_SELECTOR, "main select"))
        for select_element in selects:
            if select_element.get_attribute("value") == desired:
                self._wait_until(lambda: self._section_is_ready(desired),
                                 f"PIMBO section {section!r} did not open", 5.0)
                return
            options = select_element.find_elements(By.TAG_NAME, "option")
            values = {str(option.get_attribute("value") or "") for option in options}
            if desired in values:
                Select(select_element).select_by_value(desired)
                self._wait_until(
                    lambda: self._section_is_ready(desired),
                    f"PIMBO section {section!r} did not open",
                    5.0,
                )
                return

        labels = {
            "general": "Basic Info",
            "variants": "Variants",
            "attributes": "Attributes",
            "specifications": "Specifications",
            "seo": "SEO",
            "metadata": "Metadata",
        }
        label = labels.get(desired, section)
        tabs = self._displayed(
            self.driver.find_elements(
                By.XPATH,
                f"//main//*[@role='tab' or self::button][starts-with(normalize-space(), {self._xpath_literal(label)})]",
            )
        )
        if not tabs:
            raise PimAutomationError(f"PIMBO section {section!r} was not found")
        if tabs[0].get_attribute("aria-selected") != "true" and tabs[0].get_attribute("data-state") != "active":
            self._click(tabs[0])
        self._wait_until(
            lambda: self._section_is_ready(desired),
            f"PIMBO section {section!r} did not open",
        )

    def _section_is_ready(self, section: str) -> bool:
        panel = self._active_panel()
        if panel is None:
            return False
        if section == "general":
            return bool(
                panel.find_elements(
                    By.CSS_SELECTOR,
                    "input[placeholder='ERP / supplier identifier']",
                )
                or "Product Name" in (panel.text or "")
            )
        if section == "variants":
            return bool(
                panel.find_elements(By.CSS_SELECTOR, "button[title='Edit axis values']")
                or "Variants" in (panel.text or "")
            )
        if section == "attributes":
            return bool(
                panel.find_elements(
                    By.CSS_SELECTOR,
                    "input[placeholder='Search or add new...']",
                )
                or "Attributes" in (panel.text or "")
            )
        if section == "specifications":
            return bool(
                panel.find_elements(
                    By.CSS_SELECTOR,
                    "input[placeholder='Enter value...']",
                )
                or "Specifications" in (panel.text or "")
            )
        if section == "seo":
            return "SEO" in (panel.text or "")
        if section == "metadata":
            return "Version" in (panel.text or "") or "Metadata" in (panel.text or "")
        return True

    def _active_panel(self) -> Any | None:
        panels = self.driver.find_elements(By.CSS_SELECTOR, "main [role='tabpanel']")
        for panel in panels:
            try:
                if panel.is_displayed() and panel.get_attribute("inert") is None:
                    return panel
            except Exception:
                continue
        return next(iter(self._displayed(panels)), None)

    def switch_locale(self, locale: str) -> None:
        locale = locale.casefold()
        if locale not in self.LOCALES:
            raise ValueError(f"Unsupported PIMBO locale: {locale}")
        xpath = (
            "//main//h1/following::button[normalize-space()="
            f"{self._xpath_literal(locale.upper())}][1]"
        )
        button = self._wait_until(
            lambda: self._find_visible(By.XPATH, xpath),
            f"PIMBO locale button {locale.upper()} was not found",
        )
        classes = button.get_attribute("class") or ""
        if "bg-background" not in classes:
            self._click(button)
            self._wait_until(
                lambda: "bg-background" in ((self._find_visible(By.XPATH, xpath).get_attribute("class") or "")),
                f"PIMBO locale {locale.upper()} did not activate",
            )

    def finish(
        self,
        base: PimPreparationResult,
        *,
        changed_fields: Iterable[str] = (),
        ai_steps: Iterable[PimAiStepResult] = (),
        warnings: Iterable[str] = (),
    ) -> PimPreparationResult:
        if base.status == PimPreparationStatus.BLOCKED_NON_DRAFT:
            return base
        changed = tuple(dict.fromkeys(str(item) for item in changed_fields if item))
        if (self.photo_upload.get("photos_removed") or self.photo_upload.get("placeholders_removed")) and "images" not in changed:
            changed += ("images",)
        if self._geometry_upload_changed and "geometry_images" not in changed:
            changed += ("geometry_images",)
        if self._size_table_upload_changed and "size_table_images" not in changed:
            changed += ("size_table_images",)
        result = replace(
            base,
            status=PimPreparationStatus.READY_FOR_REVIEW,
            changed_fields=changed,
            photo_upload=dict(self.photo_upload),
            ai_steps=tuple(ai_steps),
            warnings=tuple(warnings),
            final_url=self.driver.current_url,
        )
        if not base.product_id or self.product_id != base.product_id:
            return replace(result, status=PimPreparationStatus.FAILED,
                           error="PIMBO product changed during preparation")
        if self._geometry_upload_error:
            return replace(result, status=PimPreparationStatus.FAILED, failed_stage="geometry",
                           error=self._geometry_upload_error)
        if self._size_table_upload_error:
            return replace(result, status=PimPreparationStatus.FAILED, failed_stage="size_tables",
                           error=self._size_table_upload_error)
        failed_steps = [step for step in result.ai_steps if not step.success]
        if failed_steps:
            return replace(result, status=PimPreparationStatus.FAILED,
                           failed_stage=failed_steps[0].step,
                           error=failed_steps[0].detail or "A required MagicAI step failed")
        if not self.is_dirty():
            persisted_fields = {"images"} if self.photo_upload.get("persisted") else set()
            table_fields = set()
            if self._geometry_expected_sources is not None:
                table_fields.add("geometry_images")
            if self._size_table_expected_sources is not None:
                table_fields.add("size_table_images")
            if changed and set(changed) <= persisted_fields | table_fields:
                if table_fields:
                    # Pimbo persists gallery attachments independently of the
                    # main form. A disabled Save button is not persistence
                    # evidence: reload and check the exact expected URLs first.
                    try:
                        self._verify_saved_tables()
                    except Exception as error:
                        return replace(result, status=PimPreparationStatus.FAILED, failed_stage="save",
                                       error=f"Table attachment persistence verification failed: {error}")
                return replace(result, status=PimPreparationStatus.SAVED_AUTOMATICALLY)
            return replace(
                result,
                status=PimPreparationStatus.FAILED,
                error="PIMBO form has no reviewable unsaved changes",
            )
        return result

    def verify_manual_save(self, result: PimPreparationResult) -> PimPreparationResult:
        """Verify a human Save using both dirty state and Activity version."""

        if result.status != PimPreparationStatus.READY_FOR_REVIEW:
            return result.with_status(
                PimPreparationStatus.FAILED,
                error="Only a ready_for_review product can be confirmed as saved",
            )
        if self.product_id != result.product_id or self.external_id().casefold() != result.product_code.casefold():
            return result.with_status(
                PimPreparationStatus.FAILED,
                error="A different PIMBO product is open; manual Save cannot be confirmed",
            )
        try:
            self._wait_until(
                lambda: not self.is_dirty(),
                "PIMBO still has unsaved changes",
                self.timeout,
            )
        except TimeoutException as error:
            return result.with_status(
                PimPreparationStatus.FAILED,
                error=str(error),
            )
        if result.initial_version is None:
            return result.with_status(
                PimPreparationStatus.FAILED,
                error="Initial PIMBO product version was not available",
            )
        try:
            self._wait_until(
                lambda: (
                    value
                    if (value := self.current_version()) is not None
                    and value > result.initial_version
                    else None
                ),
                "PIMBO product version did not increase after manual Save",
                self.timeout,
            )
        except TimeoutException as error:
            return result.with_status(PimPreparationStatus.FAILED, error=str(error))
        try:
            self._verify_saved_tables()
        except Exception as error:
            return result.with_status(PimPreparationStatus.FAILED, error=str(error))
        return result.with_status(PimPreparationStatus.SAVED_MANUALLY, error="")

    def _status_control(self) -> Any | None:
        main = self._find_visible(By.CSS_SELECTOR, "main")
        return self.driver.execute_script(STATUS_CONTROL_JS, main) if main is not None else None

    def _publication_status(self) -> str:
        control = self._status_control()
        if control is None:
            raise PimAutomationError("The unique PIMBO Status dropdown was not found")
        if control.tag_name.casefold() == "select":
            return _clean(Select(control).first_selected_option.text).casefold()
        values = control.find_elements(By.CSS_SELECTOR, '[data-slot="select-value"]')
        return _clean(values[0].text if len(values) == 1 else control.text).casefold()

    def publish_and_verify(self, result: PimPreparationResult) -> PimPreparationResult:
        """Explicit final Draft → Published action, separate from Draft editing.

        Only a clean, verified product can be published. Save must increment
        its version and Published must survive a reload. An already Published
        product is rechecked without another Save, making retries idempotent.
        """
        def guard():
            self._assert_bound_product()
            if not result.product_id or self.product_id != result.product_id:
                raise PimAutomationError("PIMBO product changed; publication was cancelled")

        def saved_publication(initial_version, *, allow_unchanged=False):
            guard()
            if self.is_dirty() or self._publication_status() != "published":
                return False
            version = self.current_version()
            return version is not None and (version >= initial_version if allow_unchanged else version > initial_version)

        try:
            self.wait_ready()
            guard()
            self._bound_product_id = result.product_id
            if self.is_dirty():
                raise PimAutomationError("PIMBO has unsaved changes; save or discard them before publishing")
            status = self._wait_until(lambda: value if (value := self._publication_status())
                in {"draft", "published", "in review", "disabled"} else None,
                "The PIMBO Status field did not finish loading", self.timeout)
            if status not in {"draft", "published"}:
                return replace(result, status=PimPreparationStatus.BLOCKED_NON_DRAFT,
                    failed_stage="publish_products", error=f"Cannot publish a product with status {status!r}; expected Draft")
            if result.status not in {PimPreparationStatus.SAVED_AUTOMATICALLY, PimPreparationStatus.NO_CHANGES}:
                if result.status != PimPreparationStatus.BLOCKED_NON_DRAFT or status != "published":
                    raise PimAutomationError("Earlier preparation did not succeed; publication was cancelled")
            version = self.current_version()
            if version is None:
                raise PimAutomationError("PIMBO product version was unavailable before publishing")
            if result.initial_version is None:
                result = replace(result, initial_version=version,
                    initial_fields=result.initial_fields or {"status": status})
            guard()
            url = self.driver.current_url
            if status == "published":
                self.driver.get(url)
                self.wait_ready()
                self._wait_until(lambda: saved_publication(version, allow_unchanged=True),
                    "The already Published status did not survive reload", self.timeout)
                return replace(result, status=PimPreparationStatus.SAVED_AUTOMATICALLY
                    if result.status == PimPreparationStatus.SAVED_AUTOMATICALLY else PimPreparationStatus.NO_CHANGES,
                    failed_stage="", error="", final_url=self.driver.current_url)

            control = self._status_control()
            if control is None or not control.is_enabled():
                raise PimAutomationError("The PIMBO Status dropdown is disabled or unavailable")
            if control.tag_name.casefold() == "select":
                Select(control).select_by_visible_text("Published")
            else:
                self._click(control)

                def published_option():
                    guard()
                    fresh = self._status_control()
                    popup_id = fresh.get_attribute("aria-controls") if fresh is not None else ""
                    popups = self.driver.find_elements(By.ID, popup_id) if popup_id else []
                    options = [option for popup in popups if popup.is_displayed()
                        and popup.get_attribute("role") == "listbox"
                        for option in popup.find_elements(By.CSS_SELECTOR, '[role="option"]')
                        if option.is_displayed() and option.is_enabled()
                        and option.get_attribute("aria-disabled") != "true" and _clean(option.text) == "Published"]
                    return options[0] if len(options) == 1 else None

                self._click(self._wait_until(published_option,
                    "The exact Published option did not load in the Status dropdown", self.timeout))
            self._wait_until(lambda: self._publication_status() == "published",
                "Published did not remain selected in the Status dropdown", self.timeout)
            guard()
            if self.current_version() != version:
                raise PimAutomationError("PIMBO product version changed; publication Save was cancelled")
            button = self.save_button()
            if button is None or not button.is_enabled() or not self.is_dirty():
                raise PimAutomationError("PIMBO has no enabled Save action for publication")
            guard()
            self._click(button)
            self._wait_until(lambda: saved_publication(version),
                "Publication Save did not finish with a new version and Published status", max(self.timeout, 20.0))
            self.driver.get(url)
            self.wait_ready()
            self._wait_until(lambda: saved_publication(version),
                "Published status did not persist after reload", self.timeout)
            return replace(result, status=PimPreparationStatus.SAVED_AUTOMATICALLY,
                changed_fields=tuple(dict.fromkeys((*result.changed_fields, "status"))),
                failed_stage="", error="", final_url=self.driver.current_url)
        except Exception as error:
            return replace(result, status=PimPreparationStatus.FAILED,
                failed_stage="publish_products", error=str(error), final_url=self.driver.current_url)

    def save_and_verify(self, result: PimPreparationResult, *, reload_after_save: bool = False) -> PimPreparationResult:
        """Save a prepared Draft product and verify the version increment.

        This is intentionally opt-in: callers must have already prepared a
        ``READY_FOR_REVIEW`` result and explicitly choose an action labelled as
        saving.  The same checks used for manual-save verification protect
        against saving a different product or a non-Draft product.
        """

        if result.status != PimPreparationStatus.READY_FOR_REVIEW:
            return result.with_status(
                PimPreparationStatus.FAILED,
                error="Only a ready_for_review product can be saved automatically",
            )
        if self.product_id != result.product_id:
            return result.with_status(
                PimPreparationStatus.FAILED,
                error="A different PIMBO product is open; automatic Save was cancelled",
            )
        if self.current_status().casefold() != "draft":
            return result.with_status(
                PimPreparationStatus.BLOCKED_NON_DRAFT,
                error="Product is no longer Draft; automatic Save was cancelled",
            )
        if result.initial_version is None:
            return result.with_status(
                PimPreparationStatus.FAILED,
                error="Initial PIMBO product version was not available",
            )

        if self.current_version() != result.initial_version:
            return result.with_status(PimPreparationStatus.FAILED,
                error="PIMBO product version changed during preparation; automatic Save was cancelled")
        button = self.save_button()
        if button is None or not button.is_enabled() or not self.is_dirty():
            return result.with_status(
                PimPreparationStatus.FAILED,
                error="PIMBO form has no enabled Save action",
            )

        try:
            self._click(button)
            self._wait_until(
                lambda: not self.is_dirty(),
                "PIMBO still has unsaved changes after automatic Save",
                max(self.timeout, 20.0),
            )
            if reload_after_save:
                # Shared content already needs a persisted-field read-back.
                # Read its version from that same fresh page, not stale Metadata.
                self._wait_until(self._save_is_settled, "PIMBO Save request did not finish before reload",
                                 max(self.timeout, 20.0))
                self.driver.refresh()
                self.wait_ready()
                if self.product_id != result.product_id or self.current_status().casefold() != "draft" or self.is_dirty():
                    raise PimAutomationError("PIMBO product identity, Draft status or clean state changed after Save reload")
            self._wait_until(
                lambda: (
                    version
                    if (version := self.current_version()) is not None
                    and version > result.initial_version
                    else None
                ),
                "PIMBO product version did not increase after automatic Save",
                max(self.timeout, 20.0),
            )
            if reload_after_save:
                self._verify_saved_tables(reload=False)
            else:
                self._verify_saved_tables()
        except Exception as error:
            return result.with_status(PimPreparationStatus.FAILED, error=str(error))
        return result.with_status(PimPreparationStatus.SAVED_AUTOMATICALLY, error="")
