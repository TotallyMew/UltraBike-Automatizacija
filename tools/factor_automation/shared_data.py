"""Apply operator-supplied model content to explicit Factor variant SKUs."""
from __future__ import annotations

import hashlib
import html
import json
import re
import shutil
from dataclasses import dataclass, replace
from pathlib import Path

from Managers.PimboProductEditor import PimAutomationError, PimPreparationStatus, PimboProductEditor
from tools.pimbo_automation.checkpoint import atomic_write_json, utc_now
from tools.pimbo_automation.constants import PIMBO_PRODUCTS_URL
from tools.pimbo_automation.workflow import SupplierUploadWorkflow
from .model_copy import _CopyTimer, parse_codes
from .service import FactorPimboClient


LOCALES = ("lt", "en", "lv", "ee")


def _has_text(value):
    return bool(re.sub(r"<[^>]+>", "", html.unescape(str(value))).strip())


@dataclass(frozen=True)
class FactorSharedData:
    skus: tuple[str, ...]
    geometry: Path | None = None
    description: str | None = None
    family: str | None = None

    def validate(self):
        codes = tuple(parse_codes(self.skus))
        if not codes:
            raise ValueError("Enter at least one Factor SKU")
        if self.geometry is None and self.description is None and self.family is None:
            raise ValueError("Select geometry, description or Product Family")
        if self.description is not None and not _has_text(self.description):
            raise ValueError("Enter non-empty Lithuanian description HTML")
        if self.family is not None and not self.family.strip():
            raise ValueError("Enter the exact Pimbo Product Family name")
        geometry = Path(self.geometry).expanduser().resolve() if self.geometry is not None else None
        if geometry is not None:
            PimboProductEditor._geometry_replacement_files((geometry,))
        return replace(self, skus=codes, geometry=geometry, family=self.family.strip() if self.family is not None else None)

    def sources(self):
        return {"version": 1, "geometry_sha256": hashlib.sha256(self.geometry.read_bytes()).hexdigest() if self.geometry else None,
                "description": self.description, "family": self.family}


class FactorSharedDataService(SupplierUploadWorkflow):
    def __init__(self, driver, *, editor_factory=PimboProductEditor, pimbo_client_factory=None):
        self.pimbo_driver = driver
        self.editor_factory = editor_factory
        self.pimbo_client_factory = pimbo_client_factory or (lambda browser: FactorPimboClient(browser, editor_factory=editor_factory))

    @staticmethod
    def _cancelled(cancellation):
        return bool(cancellation and cancellation.is_cancelled())

    def _resolve(self, sku):
        match = self.pimbo_client_factory(self.pimbo_driver).find_by_variant_sku(sku)
        if match.status != "pimbo_found" or not match.pimbo_product_id:
            raise PimAutomationError(match.note or f"Pimbo variant {sku} was not found")
        editor = self.editor_factory(self.pimbo_driver)
        editor.wait_ready()
        if editor.product_id != match.pimbo_product_id:
            raise PimAutomationError("Resolved Pimbo product identity changed")
        editor.switch_locale("lt")
        return match, editor

    @staticmethod
    def _names(editor):
        values = {}
        try:
            for locale in LOCALES:
                editor.switch_locale(locale)
                values[locale] = editor.product_name()
        finally:
            editor.switch_locale("lt")
        return values

    @staticmethod
    def _descriptions(editor):
        values = {}
        try:
            for locale in LOCALES:
                editor.switch_locale(locale)
                values[locale] = editor.description_html(require_content=True)
        finally:
            editor.switch_locale("lt")
        return values

    @staticmethod
    def _apply_descriptions(editor, descriptions):
        names, changed = {}, False
        try:
            for locale in LOCALES:
                editor.switch_locale(locale)
                names[locale] = editor.product_name()
                changed = editor.set_description_html(descriptions[locale]) or changed
        finally:
            editor.switch_locale("lt")
        return names, changed

    def _verify(self, editor, *, family, descriptions, names, geometry):
        editor.switch_locale("lt")
        if family is not None and editor.product_family().casefold() != family.casefold():
            raise PimAutomationError("Product Family did not persist")
        if descriptions is not None:
            try:
                for locale in LOCALES:
                    editor.switch_locale(locale)
                    actual = editor.description_html(require_content=True)
                    if editor.normalize_description_html(actual) != editor.normalize_description_html(descriptions[locale]):
                        raise PimAutomationError("Shared description or an overwritten translation did not persist")
                    if editor.product_name() != names[locale]:
                        raise PimAutomationError("A variant name changed while applying the shared description")
            finally:
                editor.switch_locale("lt")
        if geometry is not None and editor.geometry_image_sources() != geometry:
            raise PimAutomationError("Shared geometry did not persist")

    def run(self, request, output_root, *, force=False, cancellation=None, progress=None, item_finished=None):
        request = request.validate()
        sources = request.sources()
        fingerprint = hashlib.sha256(json.dumps(sources, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
        folder = Path(output_root).resolve() / fingerprint[:24]
        checkpoint = folder / "factor-shared-data.json"
        state = json.loads(checkpoint.read_text(encoding="utf-8")) if checkpoint.is_file() else {
            "version": 1, "fingerprint": fingerprint, "sources": sources, "descriptions": None, "results": {}}
        if state.get("version") != 1 or state.get("fingerprint") != fingerprint or state.get("sources") != sources:
            raise ValueError("Saved Factor shared-content inputs do not match this run")
        descriptions = state.get("descriptions")
        if descriptions is not None and (not isinstance(descriptions, dict) or set(descriptions) != set(LOCALES)
                or any(not _has_text(value) for value in descriptions.values())
                or PimboProductEditor.normalize_description_html(descriptions["lt"]) != PimboProductEditor.normalize_description_html(request.description)):
            raise ValueError("Saved shared descriptions do not match the supplied HTML")
        state.update(skus=list(request.skus), cancelled=False, error="", checkpoint=str(checkpoint), active=None)

        def save():
            state["updated_at"] = utc_now()
            atomic_write_json(checkpoint, state)

        def say(sku, message):
            try:
                with (folder / "run.log").open("a", encoding="utf-8") as output:
                    output.write(f"{utc_now()} {sku}: {message}\n")
            except OSError:
                pass  # A log failure must not invalidate a verified save.
            if progress:
                progress(f"{sku}: {message}")

        save()
        geometry_file = None
        if request.geometry is not None:
            geometry_file = folder / ("geometry-source" + request.geometry.suffix.lower())
            if not geometry_file.is_file() or hashlib.sha256(geometry_file.read_bytes()).hexdigest() != sources["geometry_sha256"]:
                shutil.copyfile(request.geometry, geometry_file)
            if hashlib.sha256(geometry_file.read_bytes()).hexdigest() != sources["geometry_sha256"]:
                raise ValueError("The chosen geometry file changed while preparing the run")
        self.prepare_upload_batch((None, None), progress=progress)
        seen = {item["product_id"] for item in state["results"].values() if item.get("status") == "saved"}
        for sku in request.skus:
            if self._cancelled(cancellation):
                break
            previous = state["results"].get(sku)
            if previous and previous.get("status") in {"saved", "duplicate"} and not force:
                say(sku, "already completed; skipped")
                if item_finished:
                    item_finished(previous)
                continue
            result = {"sku": sku, "status": "failed", "stage": "resolve", "error": "", "product_id": "", "product_url": ""}
            timer = _CopyTimer()
            started_at = utc_now()

            def stage(name, message=None):
                result["stage"] = timer.step(name)
                state["active"] = {"sku": sku, "stage": name, "started_at": started_at, "stage_started_at": utc_now()}
                save()
                if message:
                    say(sku, message)

            match = None
            try:
                stage("resolve", "finding the exact Factor variant")
                match, editor = self._resolve(sku)
                result.update(product_id=editor.product_id, product_url=match.pimbo_product_url)
                if not re.match(r"^Factor\s+\S", editor.product_name(), re.I):
                    raise PimAutomationError(f"Pimbo product {sku} does not have a Factor name")
                aliases = [item for code, item in state["results"].items()
                           if code != sku and item.get("product_id") == editor.product_id and item.get("status") == "saved"]
                if editor.product_id in seen and (not force or aliases):
                    result.update(status="duplicate", stage="complete")
                    self.pimbo_driver.get(PIMBO_PRODUCTS_URL)
                else:
                    stage("draft")
                    base = replace(editor.begin("", capture_content=False), product_code=sku)
                    if base.status == PimPreparationStatus.BLOCKED_NON_DRAFT:
                        raise PimAutomationError(base.error or "Target is not Draft")
                    changed, steps = [], []
                    if request.family is not None:
                        stage("family", f"setting Product Family: {request.family}")
                        if editor.ensure_product_family(request.family):
                            changed.append("product_family")
                    names = None
                    if request.description is not None:
                        stage("description", "applying shared LT/EN/LV/EE descriptions")
                        if descriptions is None:
                            names = self._names(editor)
                            say(sku, "setting shared LT HTML and forcing EN/LV/EE translation")
                            editor.switch_locale("lt")
                            editor.set_description_html(request.description)
                            stage("translations")
                            step = editor.translate_lt_to_all(overwrite=True, allow_unchanged=True)
                            if not step.success:
                                raise PimAutomationError(step.detail or "Description translations failed")
                            steps.append(step)
                            translated = self._descriptions(editor)
                            for locale, name in names.items():
                                editor.switch_locale(locale)
                                editor.set_product_name(name)
                            editor.switch_locale("lt")
                            translated["lt"] = request.description
                            editor.set_description_html(request.description)
                            descriptions = state["descriptions"] = translated
                            save()
                            # These are the just-read translations; only LT and
                            # names needed restoring. Do not rewrite them again.
                            changed.append("descriptions")
                        else:
                            names, description_changed = self._apply_descriptions(editor, descriptions)
                            if description_changed:
                                changed.append("descriptions")
                    geometry = None
                    if geometry_file is not None:
                        stage("geometry", "replacing geometry from the selected local file")
                        if hashlib.sha256(geometry_file.read_bytes()).hexdigest() != sources["geometry_sha256"]:
                            raise PimAutomationError("The prepared shared geometry file changed during the run")
                        if editor.upload_geometry_images((geometry_file,), replace_existing=True) != 1:
                            raise PimAutomationError("The shared geometry image was not attached")
                        geometry = editor.geometry_image_sources()
                        if len(geometry) != 1 or not geometry[0]:
                            raise PimAutomationError("The uploaded geometry could not be verified")
                        changed.append("geometry_images")
                    stage("verify_form", "checking the selected shared content before Save")
                    self._verify(editor, family=request.family, descriptions=descriptions if request.description is not None else None,
                                 names=names, geometry=geometry)
                    stage("save", "saving the shared content")
                    reloaded = False
                    if editor.is_dirty() or "geometry_images" in changed:
                        prepared = editor.finish(base, changed_fields=changed, ai_steps=steps)
                        if prepared.status == PimPreparationStatus.READY_FOR_REVIEW:
                            saved = editor.save_and_verify(prepared, reload_after_save=True)
                            reloaded = True
                        else:
                            saved = prepared
                            # finish() verifies independently saved table images
                            # by reloading, even if the main form is unchanged.
                            reloaded = saved.status == PimPreparationStatus.SAVED_AUTOMATICALLY and geometry is not None
                        if saved.status != PimPreparationStatus.SAVED_AUTOMATICALLY:
                            raise PimAutomationError(saved.error or "Save verification failed")
                    stage("verify_saved", "verifying the saved content after reload")
                    if not reloaded:
                        self.pimbo_driver.get(result["product_url"])
                        editor = self.editor_factory(self.pimbo_driver)
                        editor.wait_ready()
                    if editor.product_id != result["product_id"]:
                        raise PimAutomationError("Product identity changed during read-back")
                    self._verify(editor, family=request.family, descriptions=descriptions if request.description is not None else None,
                                 names=names, geometry=geometry)
                    result.update(status="saved", stage="complete")
                    seen.add(editor.product_id)
                    # Keep the completion status while timing the navigation.
                    timer.step("return_to_products")
                    self.pimbo_driver.get(PIMBO_PRODUCTS_URL)
            except Exception as error:
                result["error"] = str(error)
                timer.step("recovery")
                try:
                    if match:
                        if not self.recover_after_failed_upload(match, progress=progress):
                            raise PimAutomationError("Cannot safely leave the failed Factor product")
                    elif re.search(r"/dashboard/products/[^/?#]+", str(self.pimbo_driver.current_url)):
                        raise PimAutomationError("An unverified Pimbo product is open")
                except Exception as recovery:
                    state["error"] = f"{error}; recovery: {recovery}"
            result.update(checked_at=utc_now(), **timer.finish())
            state["results"][sku] = result
            state["active"] = None
            save()
            try:
                with (folder / "factor-shared-timings.jsonl").open("a", encoding="utf-8") as output:
                    output.write(json.dumps(result, ensure_ascii=False) + "\n")
            except OSError as error:
                say(sku, f"Could not save stage timings: {error}")
            details = ", ".join(f"{name}={seconds:.1f}s" for name, seconds in result["stages"].items())
            say(sku, result["status"] + (f" — {result['error']}" if result["error"] else "")
                + f" · {result['seconds']:.1f}s ({details})")
            if item_finished:
                item_finished(result)
            if state["error"]:
                break
        state["cancelled"] = self._cancelled(cancellation)
        save()
        return state
