"""Paste products, map one URL per build, review colours, collect and upload photos."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import shutil
import time
from dataclasses import replace
from pathlib import Path

from Managers.PimboProductEditor import PimboProductEditor, PimPreparationStatus
from tools.pimbo_automation.checkpoint import atomic_write_json, utc_now
from tools.pimbo_automation.constants import PIMBO_PRODUCTS_URL
from .catalogue import FactorCatalogue, build_data, select_variants
from .model_copy import parse_codes
from .service import FactorCollectionService, FactorUploadService, FactorWorkflowOptions
from .workbook import FactorRow, clean, factor_url, fold, wheel_key, wheel_family, suggested_url


def parse_products(text):
    rows, seen, errors = [], set(), []
    for number, cells in enumerate(csv.reader(io.StringIO(text), delimiter="\t"), 1):
        cells = [clean(cell) for cell in cells]
        if not any(cells):
            continue
        if number == 1 and {cell.casefold() for cell in cells} >= {"sku", "name"}:
            continue
        try:
            if len(cells) not in (2, 3):
                raise ValueError("Paste Name and SKU columns, with an optional Factor build URL")
            name, sku = (cells[0], cells[1]) if cells[0].casefold().startswith("factor ") else (cells[1], cells[0])
            sku, = parse_codes((sku,))
            if sku in seen:
                raise ValueError(f"Duplicate SKU: {sku}")
            row = FactorRow(sku, name, factor_url(cells[2]) if len(cells) == 3 and cells[2] else suggested_url(name))
            row.parsed
            rows.append(row)
            seen.add(sku)
        except ValueError as error:
            errors.append(f"Row {number}: {error}")
    if errors:
        raise ValueError("\n".join(errors))
    if not rows:
        raise ValueError("Paste at least one product name and SKU")
    return rows


def group_rows(rows):
    groups = {}
    for row in rows:
        groups.setdefault(row.group_key, []).append(row)
    return groups


def match_choice(value, choices, *, wheel=False):
    key = wheel_key if wheel else fold
    exact = [choice for choice in choices if key(choice) == key(value)]
    return exact[0] if len(exact) == 1 else ""


class _PhotoEditor(PimboProductEditor):
    def begin(self, product_code, **_kwargs):
        return super().begin(product_code, capture_content=False)

    def save_and_verify(self, result):
        return super().save_and_verify(result, reload_after_save=True)


class PhotoUploadService(FactorUploadService):
    def __init__(self, driver, **kwargs):
        super().__init__(driver, editor_factory=kwargs.pop("editor_factory", _PhotoEditor), **kwargs)


class FactorPhotoService:
    def __init__(self, *, catalogue=None, upload_factory=PhotoUploadService):
        self.catalogue = catalogue or FactorCatalogue()
        self.upload_factory = upload_factory

    def inspect(self, rows, *, refresh=False, stopped=lambda: False, progress=None):
        if refresh:
            self.catalogue._pages.clear()
        result = {}
        for key, members in group_rows(rows).items():
            if stopped():
                break
            row = members[0]
            info = {"url": row.url, "colours": [], "wheelsets": [], "title": "", "error": ""}
            try:
                if progress:
                    progress(f"{row.parsed.model} · {row.parsed.groupset or row.parsed.package}: reading build choices")
                url = factor_url(row.url)
                if "/bike-builder/" not in url:
                    raise ValueError("Supply the exact bike-builder URL for this build")
                data = build_data(self.catalogue.page(url))
                options = data["buildOptions"]["frameset"].get("options", {})
                colours = next((v.get("values", []) for k, v in options.items() if fold(k) == "colour"), [])
                variants = data["buildOptions"]["frameset"].get("variants", [])
                pictured = {fold(choice.get("value")) for variant in variants
                    if (variant.get("image") or {}).get("url") and "failover" not in variant["image"]["url"].casefold()
                    for choice in variant.get("selectedOptions", []) if fold(choice.get("name")) == "colour"}
                colours = [colour for colour in colours if fold(colour) in pictured]
                wheels = next((v.get("values", []) for k, v in options.items() if fold(k) == "wheelset"), [])
                if not wheels and row.parsed.wheels:
                    wheels = [clean(item.get("details")) for item in (data.get("content") or {}).get("frameSpecs", [])
                              if fold(item.get("title")) == "wheelset"]
                wheels = [w for w in wheels if wheel_family(w) == wheel_family(row.parsed.wheels)] if row.parsed.wheels else []
                if not colours:
                    raise ValueError("This build exposes no verified colours")
                # Validate model/package/groupset before offering its choices.
                # This sample is inspection only, never an automatic colour map.
                select_variants(data, replace(row, website_colour=colours[0], website_wheels=wheels[0] if wheels else ""))
                info.update(colours=colours, wheelsets=wheels, title=data["framesetTitle"])
            except Exception as error:
                info["error"] = str(error)
                if progress:
                    progress(f"{row.sku}: {error}")
            result[key] = info
        return result

    @staticmethod
    def _log(root, progress):
        root.mkdir(parents=True, exist_ok=True)

        def log(message):
            try:
                with (root / "run.log").open("a", encoding="utf-8") as output:
                    output.write(f"{utc_now()} {message}\n")
            except OSError:
                pass
            if progress:
                progress(message)
        return log

    def collect(self, rows, root, *, force=False, stopped=lambda: False, progress=None):
        root = Path(root).resolve()
        catalogue, downloaded = self.catalogue, set()
        if force:
            catalogue._pages.clear()
        cache = root / ".photo-cache"
        cache.mkdir(parents=True, exist_ok=True)

        class PhotoCatalogue:
            def fetch(self, row):
                data, images = catalogue.fetch_photos(row)
                return data, "", images, ""

            def save_photo(self, url, destination):
                cached = cache / (hashlib.sha256(url.encode()).hexdigest() + ".jpg")
                if not cached.is_file() or not FactorUploadService._local_product_photo_is_uploadable(cached) or (force and url not in downloaded):
                    temporary = cached.with_suffix(".part")
                    catalogue.save_photo(url, temporary)
                    temporary.replace(cached)
                downloaded.add(url)
                shutil.copyfile(cached, destination)

        return FactorCollectionService(catalogue=PhotoCatalogue()).collect(rows, root, stages=("photos",), force=force,
            stopped=stopped, progress=self._log(root, progress))

    def upload(self, rows, root, driver, *, force=False, stopped=lambda: False, progress=None, item_finished=None):
        root = Path(root).resolve()
        checkpoint = root / "factor-photo-upload.json"
        state = json.loads(checkpoint.read_text("utf-8")) if checkpoint.is_file() else {"version": 1, "results": {}}
        if state.get("version") != 1 or not isinstance(state.get("results"), dict):
            raise ValueError("Invalid saved Factor photo progress")
        log = self._log(root, progress)
        service = self.upload_factory(driver)
        service.prepare_upload_batch((None, None), progress=log)
        state.update(cancelled=False, error="", selected=[row.fingerprint for row in rows])
        options = FactorWorkflowOptions.only("product_photos", "save")
        for row in rows:
            if stopped():
                break
            started, match, attempted = time.perf_counter(), None, False
            result = {"sku": row.sku, "status": "failed", "error": "", "product_id": ""}
            try:
                folder = FactorCollectionService.package_path(row, root)
                if FactorUploadService._record(folder)[2] != row:
                    raise ValueError("Downloaded photo mapping differs from the selected product")
                match, _ = FactorUploadService._read_package(folder)
                paths = service.local_photo_candidates(folder)
                if not paths:
                    raise ValueError("Download and review this product's photos first")
                hashes = [hashlib.sha256(path.read_bytes()).hexdigest() for path in paths]
                previous = state["results"].get(row.fingerprint)
                if previous and previous["status"] == "saved" and previous.get("photo_hashes") == hashes and not force:
                    log(f"{row.sku}: photos already saved; skipped")
                    if item_finished:
                        item_finished(previous)
                    continue
                attempted = True
                uploaded = service.upload_and_save(match, options=options, progress=log)
                match = uploaded.match
                result["product_id"] = match.pimbo_product_id
                if uploaded.preparation.status != PimPreparationStatus.SAVED_AUTOMATICALLY:
                    raise ValueError(uploaded.preparation.error or "Photo Save verification failed")
                result.update(status="saved", photo_hashes=hashes)
                driver.get(PIMBO_PRODUCTS_URL)
            except Exception as error:
                result["error"] = str(error)
                verified = getattr(service, "_upload_target", None) if attempted else None
                try:
                    if verified and not service.recover_after_failed_upload(verified, progress=log):
                        state["error"] = "Cannot safely leave the failed Pimbo product"
                except Exception as recovery:
                    state["error"] = f"Cannot safely leave the failed Pimbo product: {recovery}"
            result.update(checked_at=utc_now(), seconds=round(time.perf_counter() - started, 3))
            state["results"][row.fingerprint] = result
            state["updated_at"] = utc_now()
            atomic_write_json(checkpoint, state)
            log(f"{row.sku}: {result['status']} · {result['seconds']:.1f}s" + (f" · {result['error']}" if result["error"] else ""))
            if item_finished:
                item_finished(result)
            if state["error"]:
                break
        state["cancelled"] = stopped()
        atomic_write_json(checkpoint, state)
        return state
