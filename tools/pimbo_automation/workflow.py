"""Shared supplier-to-PIMBO upload workflow and workflow option base classes."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, ClassVar, Iterable
from urllib.parse import quote

from Managers.PimboProductEditor import (
    PimAiStepResult,
    PimAutomationError,
    PimPreparationResult,
    PimPreparationStatus,
    PimboProductEditor,
)
from .constants import (
    IMAGE_SUFFIXES,
    PIMBO_PRODUCTS_URL,
    PRODUCT_PHOTO_UPLOAD_BATCH_PAUSE_SECONDS,
    PRODUCT_PHOTO_UPLOAD_BATCH_SIZE,
)
from .lock import pimbo_driver_lock
from .pimbo_client import SupplierPimboClient


def _clean(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def normalize_sku(value: Any) -> str:
    return re.sub(r"[^A-Z0-9._()/-]", "", str(value or "").upper())


def sku_folder_name(value: Any) -> str:
    """Encode SKU separators for one local folder without changing its identity."""
    sku = normalize_sku(value)
    if sku in {"", ".", ".."}:
        raise ValueError("A product folder needs a valid SKU")
    return quote(sku, safe="()._-")


def unique_skus(values: Iterable[Any]) -> tuple[str, ...]:
    return tuple(
        dict.fromkeys(code for value in values if (code := normalize_sku(value)))
    )


@dataclass(frozen=True)
class SupplierWorkflowOptions:
    """Independently selectable stages for one supplier → PIMBO upload run."""

    STAGES: ClassVar[tuple[str, ...]] = (
        "product_photos",
        "size_tables",
        "geometry",
        "description_source",
        "description_magic_ai",
        "product_family",
        "brand",
        "category_magic_ai",
        "translations",
        "save",
        "specifications_prefill",
        "specifications_magic_ai",
    )

    product_photos: bool = True
    size_tables: bool = True
    geometry: bool = True
    brand: bool = True
    product_family: bool = True
    description_source: bool = True
    description_magic_ai: bool = True
    category_magic_ai: bool = True
    specifications_prefill: bool = True
    specifications_magic_ai: bool = True
    translations: bool = True
    save: bool = True

    @property
    def any_selected(self) -> bool:
        return any(getattr(self, name) for name in self.STAGES)

    @property
    def photos_only(self) -> bool:
        return self.product_photos and set(self.selected_stages) <= {
            "product_photos",
            "save",
        }

    @property
    def allows_multiple_products(self) -> bool:
        # Product photos are attached immediately by PIMBO, separately from form Save.
        return self.save or self.photos_only

    @property
    def needs_catalogue(self) -> bool:
        return any(
            (
                self.product_photos,
                self.size_tables,
                self.geometry,
                self.description_source,
                self.specifications_magic_ai,
            )
        )

    @property
    def needs_output_folder(self) -> bool:
        return self.product_photos or self.size_tables or self.geometry

    @property
    def selected_stages(self) -> tuple[str, ...]:
        return tuple(name for name in self.STAGES if getattr(self, name))

    @classmethod
    def only(cls, *stages: str):
        unknown = set(stages) - set(cls.STAGES)
        if unknown:
            raise ValueError(
                f"Unknown workflow stage(s): {', '.join(sorted(unknown))}"
            )
        selected = set(stages)
        return cls(**{name: name in selected for name in cls.STAGES})


@dataclass
class _UploadContext:
    """Mutable per-product state shared across decomposed upload stage methods."""

    workflow: "SupplierUploadWorkflow"
    match: Any
    resolved_match: Any
    output_root: Path | None
    selected: Any
    progress: Callable[[str], None] | None
    image_root: Path | None
    using_local_package: bool
    product: Any = None
    photo_paths: tuple[Path, ...] = ()
    dimensions_image: Path | None = None
    size_chart_image: Path | None = None
    downloaded_image_paths: tuple[Path, ...] = ()
    geometry_unavailable: bool = False
    size_tables_unavailable: bool = False
    description_unavailable: bool = False
    table_preflight_failed: bool = False
    unsafe_phase_one: bool = False
    editor: Any = None
    base: Any = None
    completed_stages: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    changed_fields: list[str] = field(default_factory=list)
    photo_upload: dict[str, Any] = field(default_factory=dict)
    ai_steps: list[Any] = field(default_factory=list)
    family_ready: bool | None = None
    description_ready: bool | None = None
    specification_plan: Any = None
    specification_source: str = ""
    specification_prefill_ready: bool = True
    specification_stage_requested: bool = False

    def notify_stage(self, stage: str, state: str, detail: Any = "") -> None:
        callback = getattr(self.progress, "stage_changed", None)
        if callable(callback):
            callback(stage, state, str(detail))

    def complete_stage(self, stage: str) -> None:
        self.completed_stages.append(stage)
        self.notify_stage(stage, "done")

    def add_warning(self, stage: str, detail: Any) -> None:
        message = f"{stage}: {_clean(detail)}"
        self.warnings.append(message)
        state = (
            "skipped"
            if str(detail).casefold().startswith("skipped because")
            else "failed"
        )
        self.notify_stage(stage, state, str(detail))
        if self.progress:
            self.progress(f"Warning — {message}")

    @staticmethod
    def require_ai_success(step: Any) -> PimAiStepResult:
        if not isinstance(step, PimAiStepResult) or not step.success:
            raise PimAutomationError(
                getattr(step, "detail", "") or "The selected MagicAI stage did not complete"
            )
        return step

    def ordered_completed_stages(self) -> tuple[str, ...]:
        return tuple(
            stage
            for stage in self.workflow.workflow_options_type.STAGES
            if stage in self.completed_stages
        )

    def normalize_preparation(
        self, preparation: PimPreparationResult
    ) -> PimPreparationResult:
        if self.warnings:
            return replace(
                preparation,
                status=PimPreparationStatus.FAILED,
                warnings=tuple(self.warnings),
                error="Selected stages did not complete: " + "; ".join(self.warnings),
            )
        if (
            preparation.status == PimPreparationStatus.FAILED
            and preparation.error == "PIMBO form has no reviewable unsaved changes"
        ):
            replacements = (
                self.workflow.replace_geometry_images
                and "geometry_images" in preparation.changed_fields
            ) or (
                self.workflow.replace_size_table_images
                and "size_table_images" in preparation.changed_fields
            )
            if replacements:
                return replace(
                    preparation,
                    failed_stage="save",
                    error="Table attachment persistence was not verified; retry the table upload",
                )
            return replace(
                preparation,
                status=PimPreparationStatus.NO_CHANGES,
                error="",
                warnings=tuple(self.warnings),
            )
        return replace(preparation, warnings=tuple(self.warnings))

    def make_result(self, preparation: PimPreparationResult) -> Any:
        preparation = replace(
            preparation,
            photo_upload=dict(self.photo_upload),
            description_diff=dict(getattr(self.editor, "description_diff", {}) or {}),
        )
        return self.workflow.upload_result_type(
            match=self.resolved_match,
            preparation=preparation,
            downloaded_images=self.downloaded_image_paths,
            product=self.product,
            dimensions_image=self.dimensions_image,
            size_chart_image=self.size_chart_image,
            options=self.selected,
            completed_stages=self.ordered_completed_stages(),
        )


class SupplierUploadWorkflow:
    supplier_label = "Supplier"
    geometry_name = "dimensions-table.png"
    size_table_name = "size-height-table.png"
    required_specification_fields = ("Modelis", "Spalva", "Lako užbaigimas", "Ratų dydis")
    requires_source_specifications = False
    replace_geometry_images = False
    replace_size_table_images = False
    specification_value_migrations = (("Svoris", "Dviračio svoris (kg)"),)

    def specification_ai_exclusions(self, match, product):
        return ()

    def validate_product_sources(self, product, selected):
        pass

    def local_photo_candidates(self, folder):
        return tuple(
            sorted(
                path
                for path in folder.iterdir()
                if path.is_file()
                and path.suffix.casefold() in IMAGE_SUFFIXES
                and path.name.casefold()
                not in {self.geometry_name, self.size_table_name}
            )
        )

    def geometry_upload_paths(self, path):
        return (path,) if path is not None else ()

    def table_upload_paths(self, geometry, size):
        return self.geometry_upload_paths(geometry) + (
            (size,) if size is not None else ()
        )

    def validate_package_target(self, saved_match, resolved_match):
        saved_id = saved_match.pimbo_product_id or self._pimbo_product_id(
            saved_match.pimbo_product_url
        )
        resolved_id = resolved_match.pimbo_product_id or self._pimbo_product_id(
            resolved_match.pimbo_product_url
        )
        if saved_id and resolved_id and saved_id != resolved_id:
            raise PimAutomationError(
                "The local package belongs to a different PIMBO product"
            )

    @staticmethod
    def _pimbo_product_id(url: str) -> str:
        match = re.search("/dashboard/products/([^/?#]+)", str(url or ""))
        return match.group(1) if match else ""

    def prepare_upload_batch(self, matches, *, progress=None):
        """Check existing edits before any multi-product result can be overwritten."""
        if len(matches) < 2:
            return
        current_id = self._pimbo_product_id(
            getattr(self.pimbo_driver, "current_url", "")
        )
        if not current_id:
            return
        editor = self.editor_factory(self.pimbo_driver)
        editor.wait_ready()
        if editor.is_dirty():
            name = editor.product_name() or current_id
            raise PimAutomationError(
                f"PIMBO has an open product with unsaved changes: {name}. "
                "Save or discard its changes and return to Products before retrying. "
                "No products in this batch were processed."
            )

    def recover_after_failed_upload(
        self, match: Any, *, progress: Callable[[str], None] | None = None
    ) -> bool:
        """Reset a failed batch item without discarding another product's edits."""
        with pimbo_driver_lock(self.pimbo_driver):
            return self._recover_after_failed_upload_locked(match, progress=progress)

    def _recover_after_failed_upload_locked(
        self, match: Any, *, progress: Callable[[str], None] | None = None
    ) -> bool:
        """Reset a failed batch item without discarding another product's edits.

        A failed MagicAI or upload step can leave PIMBO's Save button dirty. If
        the batch immediately searches for the next SKU, the normal navigation
        guard correctly refuses to leave that editor and every remaining item
        appears to fail. Only reload when the open product id is the id carried
        by the failed result; otherwise stop and let the operator inspect it.
        """
        current_url = str(getattr(self.pimbo_driver, "current_url", "") or "")
        current_id = self._pimbo_product_id(current_url)
        target_id = match.pimbo_product_id or self._pimbo_product_id(
            match.pimbo_product_url
        )
        if current_id:
            if not target_id or current_id != target_id:
                if progress:
                    progress(
                        f"Could not safely reset {match.sku}: the open PIMBO product is not the verified failed product"
                    )
                return False
            editor = self.editor_factory(self.pimbo_driver)
            if editor.is_dirty():
                if progress:
                    progress(
                        f"Discarding unsaved automation changes for failed {match.sku}"
                    )
                self.pimbo_driver.get(current_url)
                editor = self.editor_factory(self.pimbo_driver)
                editor.wait_ready()
                if (
                    self._pimbo_product_id(
                        getattr(self.pimbo_driver, "current_url", "")
                    )
                    != target_id
                ):
                    raise PimAutomationError(
                        f"The open PIMBO product changed while resetting {match.sku}"
                    )
                # A hard reload already discarded this verified failed item's
                # automation edits. PIMBO can enable Save from defaults on load;
                # that button alone cannot prove edits survived the reload.
        self.pimbo_driver.get(PIMBO_PRODUCTS_URL)
        if progress:
            progress(f"Browser reset after failed {match.sku}; continuing the batch")
        return True

    def _open_editor(self, match: Any) -> PimboProductEditor:
        """Open the target without reloading an already-open partial run."""
        current_url = str(getattr(self.pimbo_driver, "current_url", "") or "")
        current_id = self._pimbo_product_id(current_url)
        target_id = match.pimbo_product_id or self._pimbo_product_id(
            match.pimbo_product_url
        )
        if current_id and current_id == target_id:
            return self.editor_factory(self.pimbo_driver)
        if current_id:
            current_editor = self.editor_factory(self.pimbo_driver)
            if current_editor.is_dirty():
                raise PimAutomationError(
                    "A different PIMBO product has unsaved changes; switch or save it manually first"
                )
        self.pimbo_driver.get(match.pimbo_product_url)
        return self.editor_factory(self.pimbo_driver)

    def upload_and_save(
        self,
        match: Any,
        output_root: Path | None,
        *,
        options: Any = None,
        progress: Callable[[str], None] | None = None,
    ) -> Any:
        """Run the selected supplier stages with the shared PIMBO workflow."""
        with pimbo_driver_lock(self.pimbo_driver):
            return self._upload_and_save_locked(
                match, output_root, options=options, progress=progress
            )

    def _upload_and_save_locked(
        self,
        match: Any,
        output_root: Path | None,
        *,
        options: Any = None,
        progress: Callable[[str], None] | None = None,
    ) -> Any:
        """Run the selected supplier stages with the shared PIMBO workflow."""
        ctx = self._prepare_product(
            match, output_root, options=options, progress=progress
        )
        if ctx.base.status == PimPreparationStatus.BLOCKED_NON_DRAFT:
            return self.upload_result_type(
                match=ctx.resolved_match,
                preparation=ctx.base,
                downloaded_images=ctx.downloaded_image_paths,
                product=ctx.product,
                dimensions_image=ctx.dimensions_image,
                size_chart_image=ctx.size_chart_image,
                options=ctx.selected,
                completed_stages=tuple(ctx.completed_stages),
            )
        self._apply_images(ctx)
        self._apply_description(ctx)
        self._apply_metadata_and_translations(ctx)
        if (
            ctx.specification_stage_requested
            and ctx.family_ready is not False
            and not ctx.selected.save
        ):
            self._apply_specifications(
                ctx,
                target_changes=ctx.changed_fields,
                target_ai_steps=ctx.ai_steps,
                mark_unready_on_ai_error=False,
            )
        return self._verify_and_save(ctx)

    def _prepare_product(
        self,
        match: Any,
        output_root: Path | None,
        *,
        options: Any = None,
        progress: Callable[[str], None] | None = None,
    ) -> _UploadContext:
        """Validate inputs, load sources/assets, open Draft editor, and plan specs."""
        if not match.ready:
            raise ValueError(f"SKU {match.sku} is not ready for upload")
        selected = options or self.workflow_options_type()
        if not selected.any_selected:
            raise ValueError(f"Select at least one {self.supplier_label} workflow stage")
        if selected.needs_output_folder and output_root is None and not match.local_folder:
            raise ValueError("The selected image stages require an output folder")

        image_root = (
            Path(match.local_folder)
            if match.local_folder
            else Path(output_root) / sku_folder_name(match.sku)
            if output_root is not None
            else None
        )
        using_local_package = bool(image_root and image_root.is_dir())
        ctx = _UploadContext(
            workflow=self,
            match=match,
            resolved_match=match,
            output_root=output_root,
            selected=selected,
            progress=progress,
            image_root=image_root,
            using_local_package=using_local_package,
        )

        if using_local_package:
            if progress:
                progress(f"Finding PIMBO product by local package SKU {match.sku}")
            pimbo = self.pimbo_client_factory(self.pimbo_driver).find_by_variant_sku(
                match.sku
            )
            if pimbo.status != "pimbo_found":
                raise PimAutomationError(
                    pimbo.note or f"SKU {match.sku} was not found in PIMBO"
                )
            ctx.resolved_match = replace(
                match,
                pimbo_product_id=pimbo.pimbo_product_id,
                pimbo_product_name=pimbo.pimbo_product_name or match.pimbo_product_name,
                pimbo_product_url=pimbo.pimbo_product_url,
            )
            # Retain the verified identity if a later preparation step raises.
            self._upload_target = ctx.resolved_match
            if progress:
                progress(
                    f"Verified PIMBO product — {ctx.resolved_match.pimbo_product_name or ctx.resolved_match.pimbo_product_id}"
                )
            try:
                saved_match, ctx.product = self._read_package(image_root)
                if saved_match is not None:
                    self.validate_package_target(saved_match, ctx.resolved_match)
                    product_variant_skus = (
                        ctx.product.variant_skus if ctx.product else ()
                    )
                    package_skus = unique_skus(
                        (saved_match.sku, *saved_match.variant_skus, *product_variant_skus)
                    )
                    if package_skus and normalize_sku(match.sku) not in package_skus:
                        raise PimAutomationError(
                            f"Local package belongs to {saved_match.sku}, not {match.sku}"
                        )
            except Exception as error:
                raise PimAutomationError(
                    f"Could not read local {self.supplier_label} package: {error}"
                ) from error
        elif selected.needs_catalogue:
            if progress:
                progress(f"Reading {self.supplier_label} source data for {match.sku}")
            ctx.product = self.public_catalog.fetch_product(self.source_url(match))

        self.validate_product_sources(ctx.product, selected)

        if selected.product_photos:
            if using_local_package:
                if progress:
                    progress(
                        f"Loading local {self.supplier_label} product photos for {match.sku}"
                    )
                local_photo_candidates = self.local_photo_candidates(image_root)
                ctx.photo_paths = tuple(
                    path
                    for path in local_photo_candidates
                    if self._local_product_photo_is_uploadable(path)
                )
                skipped_thumbnails = len(local_photo_candidates) - len(ctx.photo_paths)
                if skipped_thumbnails and progress:
                    progress(
                        f"Ignored {skipped_thumbnails} thumbnail-sized local {self.supplier_label} photo(s)"
                    )
            else:
                if progress:
                    progress(
                        f"Downloading {self.supplier_label} product photos for {match.sku}"
                    )
                ctx.photo_paths = self.public_catalog.download_images(
                    ctx.product, image_root, log=progress
                )

        ctx.geometry_unavailable = bool(
            ctx.product and getattr(ctx.product, "geometry_unavailable", False)
        )
        ctx.size_tables_unavailable = bool(
            ctx.product and getattr(ctx.product, "size_tables_unavailable", False)
        )
        if selected.size_tables or selected.geometry:
            self._prepare_table_assets(ctx)

        ctx.table_preflight_failed = (
            self.replace_geometry_images or self.replace_size_table_images
        ) and (
            (
                selected.geometry
                and ctx.dimensions_image is None
                and not ctx.geometry_unavailable
            )
            or (
                selected.size_tables
                and ctx.size_chart_image is None
                and not ctx.size_tables_unavailable
            )
        )
        table_paths = self.table_upload_paths(ctx.dimensions_image, ctx.size_chart_image)
        ctx.downloaded_image_paths = ctx.photo_paths + table_paths
        if using_local_package and progress:
            progress(
                f"Local package preflight — photos: {len(ctx.photo_paths)}; "
                f"Geometry: {'yes' if ctx.dimensions_image else 'no'}; "
                f"Size tables: {'yes' if ctx.size_chart_image else 'no'}; "
                f"description: {len(ctx.product.description_html) if ctx.product else 0} chars; "
                f"specifications: {len(ctx.product.specification_text) if ctx.product else 0} chars"
            )
        if progress:
            progress("Preparing the verified PIMBO Draft product")
        ctx.editor = self._open_editor(ctx.resolved_match)
        if image_root is not None:
            ctx.editor.description_diagnostics_dir = image_root / "description-diffs"
        ctx.base = replace(ctx.editor.begin(""), product_code=ctx.resolved_match.sku)
        if ctx.base.status == PimPreparationStatus.BLOCKED_NON_DRAFT:
            return ctx

        ctx.description_unavailable = bool(
            ctx.product and getattr(ctx.product, "description_unavailable", False)
        )
        ctx.unsafe_phase_one = bool(ctx.table_preflight_failed)
        self._prepare_specification_plan(ctx)
        return ctx

    def _prepare_table_assets(self, ctx: _UploadContext) -> None:
        match = ctx.match
        selected = ctx.selected
        progress = ctx.progress
        image_root = ctx.image_root
        product = ctx.product
        if ctx.using_local_package:
            if selected.geometry:
                candidate = image_root / self.geometry_name
                ctx.dimensions_image = (
                    candidate
                    if candidate.is_file() and not ctx.geometry_unavailable
                    else None
                )
            if selected.size_tables:
                size_candidate = image_root / self.size_table_name
                ctx.size_chart_image = (
                    size_candidate
                    if size_candidate.is_file() and not ctx.size_tables_unavailable
                    else None
                )
            if progress:
                progress(
                    f"Loading selected local {self.supplier_label} table images for {match.sku}"
                )
            missing_selected_table = (
                selected.geometry
                and ctx.dimensions_image is None
                and not ctx.geometry_unavailable
            ) or (
                selected.size_tables
                and ctx.size_chart_image is None
                and not ctx.size_tables_unavailable
            )
            source_url = (product.url if product else "") or self.source_url(match)
            if missing_selected_table and source_url:
                if progress:
                    progress(
                        f"Local {self.supplier_label} table image is missing; recapturing it for {match.sku}"
                    )
                source_product = product or self.product_data_type(
                    source_url, self.source_name(match), "", "", ()
                )
                if source_product.url != source_url:
                    source_product = replace(source_product, url=source_url)
                try:
                    captured_dimensions = self.public_catalog.capture_dimensions(
                        source_product, image_root / self.geometry_name, log=progress
                    )
                    if selected.geometry:
                        ctx.dimensions_image = captured_dimensions
                    if selected.size_tables:
                        size_candidate = image_root / self.size_table_name
                        ctx.size_chart_image = (
                            size_candidate if size_candidate.is_file() else None
                        )
                except Exception as error:
                    ctx.add_warning(
                        f"{self.supplier_label} tables",
                        f"Could not recapture missing table: {error}",
                    )
        else:
            if progress:
                progress(
                    f"Capturing the full {self.supplier_label} dimensions table for {match.sku}"
                )
            captured_dimensions = self.public_catalog.capture_dimensions(
                product, image_root / self.geometry_name, log=progress
            )
            if selected.geometry:
                ctx.dimensions_image = captured_dimensions
            if selected.size_tables:
                size_candidate = image_root / self.size_table_name
                ctx.size_chart_image = (
                    size_candidate if size_candidate.is_file() else None
                )
        if selected.geometry and ctx.dimensions_image is None and not ctx.geometry_unavailable:
            ctx.add_warning("Geometry", f"No dimensions table was found in {image_root}")
        if (
            selected.size_tables
            and ctx.size_chart_image is None
            and not ctx.size_tables_unavailable
        ):
            ctx.add_warning(
                "Size tables", f"No SIZE/HEIGHT table was found in {image_root}"
            )

    def _prepare_specification_plan(self, ctx: _UploadContext) -> None:
        selected = ctx.selected
        progress = ctx.progress
        product = ctx.product
        editor = ctx.editor
        raw_specification_source = (
            product.specification_text
            if (selected.specifications_prefill or selected.specifications_magic_ai)
            and product
            else ""
        )
        missing_required_source = bool(
            (
                selected.specifications_magic_ai
                or (self.requires_source_specifications and selected.specifications_prefill)
            )
            and not raw_specification_source.strip()
        )
        if missing_required_source:
            ctx.add_warning(
                "Source specifications",
                f"No saved {self.supplier_label} component specifications were found; collect them before running specification stages",
            )
        ctx.specification_prefill_ready = not missing_required_source
        if selected.specifications_prefill:
            variant_sizes: tuple[str, ...] = ()
            try:
                if progress:
                    progress(
                        f"Reading PIMBO variant frame sizes for {self.supplier_label} pre-fill"
                    )
                variant_sizes = tuple(editor.collect_variant_sizes())
                if variant_sizes:
                    if progress:
                        progress(
                            f"Variant frame sizes read — {', '.join(variant_sizes)}"
                        )
                else:
                    ctx.specification_prefill_ready = False
                    if selected.save:
                        ctx.unsafe_phase_one = True
                    ctx.add_warning(
                        f"{self.supplier_label} specification pre-fill",
                        "No frame sizes were found in PIMBO Variants; the product was not pre-filled or saved",
                    )
            except Exception as error:
                ctx.specification_prefill_ready = False
                if selected.save:
                    ctx.unsafe_phase_one = True
                ctx.add_warning(
                    f"{self.supplier_label} specification pre-fill",
                    f"Variant sizes: {error}",
                )
            source_name = (
                ctx.resolved_match.pimbo_product_name
                or str((ctx.base.initial_fields or {}).get("product_name_lt") or "")
                or editor.product_name()
            )
            ctx.specification_plan = self.build_specification_plan(
                source_name,
                variant_sizes,
                raw_specification_source,
                translator=self.translation_handler,
                product=product,
            )
            planned_values = dict(ctx.specification_plan.values)
            missing_name_fields = tuple(
                name
                for name in self.required_specification_fields
                if not _clean(planned_values.get(name, ""))
            )
            if missing_name_fields:
                ctx.specification_prefill_ready = False
                if selected.save:
                    ctx.unsafe_phase_one = True
                ctx.add_warning(
                    f"{self.supplier_label} specification pre-fill",
                    f"Could not extract required product-name fields: {', '.join(missing_name_fields)}; the product was not pre-filled or saved",
                )
            elif ctx.specification_prefill_ready and progress:
                progress(
                    f"Verified {self.supplier_label} pre-fill data — "
                    f"{planned_values.get('Modelis', '')}; "
                    f"{planned_values.get('Spalva', '')}; "
                    f"{planned_values.get('Lako užbaigimas', '')}; "
                    f"{planned_values.get('Ratų dydis', '')}; "
                    f"{planned_values.get('Galimi rėmo dydžiai', '')}"
                )
        ctx.specification_source = (
            ctx.specification_plan.magic_ai_source
            if ctx.specification_plan is not None
            else raw_specification_source
        )
        if selected.specifications_magic_ai and not ctx.specification_source:
            ctx.add_warning(
                "Specifications MagicAI",
                f"{self.metadata_name} has no saved {self.supplier_label} specifications usable by MagicAI",
            )
        ctx.specification_stage_requested = selected.specifications_prefill or bool(
            selected.specifications_magic_ai and ctx.specification_source
        )

    def _apply_images(self, ctx: _UploadContext) -> None:
        """Upload product photos, arrange gallery order, and attach geometry/size tables."""
        selected = ctx.selected
        editor = ctx.editor
        progress = ctx.progress
        image_root = ctx.image_root

        if selected.product_photos:
            uploaded_photo_count = 0
            ctx.notify_stage("product_photos", "running")
            try:
                inspect_photos = getattr(editor, "prepare_product_photo_upload", None)
                should_upload = (
                    inspect_photos(has_replacements=bool(ctx.photo_paths))
                    if callable(inspect_photos)
                    else bool(ctx.photo_paths)
                )
                ctx.photo_upload = dict(getattr(editor, "photo_upload", {}) or {})
                if ctx.photo_upload.get("photos_removed") or ctx.photo_upload.get(
                    "placeholders_removed"
                ):
                    ctx.changed_fields.append("images")
                if not ctx.photo_paths:
                    raise PimAutomationError(
                        f"No product photos were found in {image_root}"
                        if ctx.using_local_package
                        else f"No {self.supplier_label} product photos could be downloaded"
                    )
                if not should_upload:
                    raise PimAutomationError(
                        "The product-photo gallery was not prepared for replacement"
                    )
                if ctx.photo_upload.get("photos_removed") and progress:
                    progress(
                        f'Removed {ctx.photo_upload["photos_removed"]} existing product photo(s); uploading downloaded replacements'
                    )
                total_photos = len(ctx.photo_paths) if should_upload else 0
                batches = tuple(
                    ctx.photo_paths[index : index + PRODUCT_PHOTO_UPLOAD_BATCH_SIZE]
                    for index in range(0, total_photos, PRODUCT_PHOTO_UPLOAD_BATCH_SIZE)
                )
                for batch_index, batch in enumerate(batches):
                    first = batch_index * PRODUCT_PHOTO_UPLOAD_BATCH_SIZE + 1
                    last = first + len(batch) - 1
                    if progress:
                        progress(
                            f"Uploading {self.supplier_label} product photos {first}–{last} of {total_photos}"
                        )
                    uploaded_photo_count += editor.upload_product_images(
                        batch, skip_if_present=False
                    )
                    if batch_index < len(batches) - 1:
                        if progress:
                            progress("Waiting for PIMBO to register the photo batch")
                        time.sleep(PRODUCT_PHOTO_UPLOAD_BATCH_PAUSE_SECONDS)
                if uploaded_photo_count:
                    ctx.changed_fields.append("images")
                ctx.complete_stage("product_photos")
            except Exception as error:
                ctx.add_warning("Product photos", error)
                ctx.photo_upload.update(action="failed", error=str(error))
            finally:
                observed = dict(getattr(editor, "photo_upload", {}) or {})
                ctx.photo_upload = (
                    {**observed, **ctx.photo_upload}
                    if ctx.photo_upload.get("action") == "failed"
                    else observed
                )
                ctx.photo_upload.setdefault(
                    "action", "uploaded" if uploaded_photo_count else "missing_photos"
                )
                ctx.photo_upload["uploaded_photos"] = max(
                    uploaded_photo_count, int(observed.get("uploaded_photos", 0))
                )
                if (
                    ctx.photo_upload.get("uploaded_photos")
                    or ctx.photo_upload.get("photos_removed")
                    or ctx.photo_upload.get("placeholders_removed")
                ) and "images" not in ctx.changed_fields:
                    ctx.changed_fields.append("images")

        # Orbea can arrange already-uploaded photos independently. New uploads
        # also receive this order after all media attachments are confirmed.
        arrange_photos = getattr(self, "arrange_product_photos", None)
        if callable(arrange_photos) and (
            getattr(selected, "photo_order", False)
            or (
                ctx.photo_upload.get("uploaded_photos", 0) > 0
                and self.can_arrange_product_photos(image_root)
            )
        ):
            try:
                ctx.notify_stage("photo_order", "running")
                if ctx.photo_upload.get("action") == "failed":
                    raise PimAutomationError(
                        "Finish the failed photo upload before arranging its gallery"
                    )
                if progress:
                    progress("Arranging Orbea photos: side → front → back")
                if (
                    arrange_photos(editor, image_root)
                    and "images" not in ctx.changed_fields
                ):
                    ctx.changed_fields.append("images")
                if getattr(selected, "photo_order", False):
                    ctx.complete_stage("photo_order")
            except Exception as error:
                ctx.add_warning("Product photo order", error)
                editor.photo_upload = dict(getattr(editor, "photo_upload", {}) or {})
                editor.photo_upload.update(order_action="failed", order_error=str(error))
            finally:
                ctx.photo_upload = dict(
                    getattr(editor, "photo_upload", {}) or ctx.photo_upload
                )

        if ctx.size_chart_image is not None and not ctx.table_preflight_failed:
            ctx.notify_stage("size_tables", "running")
            try:
                if progress:
                    progress(
                        f"Uploading the {self.supplier_label} SIZE/HEIGHT crop to Size tables"
                    )
                size_kwargs: dict[str, Any] = {"skip_if_present": False}
                if self.replace_size_table_images:
                    size_kwargs["replace_existing"] = True
                if editor.upload_size_table_images((ctx.size_chart_image,), **size_kwargs):
                    ctx.changed_fields.append("size_table_images")
                ctx.complete_stage("size_tables")
            except Exception as error:
                ctx.add_warning("Size tables", error)
                if self.replace_size_table_images:
                    ctx.unsafe_phase_one = True

        if ctx.dimensions_image is not None and not ctx.table_preflight_failed:
            ctx.notify_stage("geometry", "running")
            try:
                if progress:
                    progress(
                        f'{"Replacing" if self.replace_geometry_images else "Uploading"} the {self.supplier_label} Geometry images'
                    )
                geometry_kwargs: dict[str, Any] = {"skip_if_present": False}
                if self.replace_geometry_images:
                    geometry_kwargs["replace_existing"] = True
                if editor.upload_geometry_images(
                    self.geometry_upload_paths(ctx.dimensions_image), **geometry_kwargs
                ):
                    ctx.changed_fields.append("geometry_images")
                ctx.complete_stage("geometry")
            except Exception as error:
                ctx.add_warning("Geometry", error)
                if self.replace_geometry_images:
                    ctx.unsafe_phase_one = True

        for stage, unavailable in (
            ("geometry", ctx.geometry_unavailable),
            ("size_tables", ctx.size_tables_unavailable),
        ):
            if getattr(selected, stage) and unavailable:
                ctx.complete_stage(stage)
                ctx.notify_stage(
                    stage,
                    "skipped",
                    f"{self.supplier_label} does not publish this table",
                )
                if progress:
                    progress(
                        f'{self.supplier_label} does not publish {stage.replace("_", " ")}; skipping that upload'
                    )

    def _apply_description(self, ctx: _UploadContext) -> None:
        """Paste source description HTML and optionally run Description MagicAI."""
        selected = ctx.selected
        editor = ctx.editor
        progress = ctx.progress
        product = ctx.product

        if selected.description_source:
            ctx.notify_stage("description_source", "running")
            if ctx.description_unavailable:
                if progress:
                    progress(
                        f"{self.supplier_label} does not publish a source description; keeping the PIMBO description"
                    )
                ctx.complete_stage("description_source")
                ctx.notify_stage(
                    "description_source",
                    "skipped",
                    f"{self.supplier_label} does not publish a source description",
                )
            elif not product or not product.description_html:
                ctx.description_ready = False
                ctx.add_warning(
                    "Description source",
                    f"{self.metadata_name} has no saved {self.supplier_label} description",
                )
            else:
                try:
                    if progress:
                        progress(
                            f"Pasting and verifying the {self.supplier_label} source description"
                        )
                    if editor.set_description_html(self._description_html(product)):
                        ctx.changed_fields.append("description_lt_source")
                    ctx.description_ready = True
                    ctx.complete_stage("description_source")
                except Exception as error:
                    ctx.description_ready = False
                    ctx.add_warning("Description source", error)

        if selected.description_magic_ai:
            ctx.notify_stage("description_magic_ai", "running")
            if ctx.description_unavailable:
                if progress:
                    progress(
                        "Description MagicAI skipped because no source description is published"
                    )
                ctx.complete_stage("description_magic_ai")
                ctx.notify_stage(
                    "description_magic_ai",
                    "skipped",
                    "No source description is published",
                )
            elif ctx.description_ready is False:
                ctx.unsafe_phase_one = True
                ctx.add_warning(
                    "Description MagicAI",
                    f"Skipped because the {self.supplier_label} description was not pasted successfully",
                )
            else:
                try:
                    if progress:
                        progress(
                            "Running MagicAI for the verified non-empty description"
                        )
                    description_step = ctx.require_ai_success(
                        editor.generate_description()
                    )
                    ctx.ai_steps.append(description_step)
                    if progress and description_step.detail:
                        progress(description_step.detail)
                    ctx.complete_stage("description_magic_ai")
                except Exception as error:
                    ctx.unsafe_phase_one = True
                    ctx.add_warning("Description MagicAI", error)

    def _apply_metadata_and_translations(self, ctx: _UploadContext) -> None:
        """Apply product family, brand, Category MagicAI, translations, and family check."""
        selected = ctx.selected
        editor = ctx.editor
        progress = ctx.progress

        if selected.product_family:
            ctx.notify_stage("product_family", "running")
            try:
                if progress:
                    progress("Setting and verifying product family Dviračiai")
                if editor.ensure_product_family("Dviračiai"):
                    ctx.changed_fields.append("product_family")
                ctx.complete_stage("product_family")
                ctx.family_ready = True
            except Exception as error:
                ctx.family_ready = False
                if selected.save:
                    ctx.unsafe_phase_one = True
                ctx.add_warning("Product family", error)

        if selected.brand:
            ctx.notify_stage("brand", "running")
            try:
                if progress:
                    progress(f"Setting brand to {self.supplier_label}")
                if editor.set_brand(f"{self.supplier_label}"):
                    ctx.changed_fields.append("brand")
                ctx.complete_stage("brand")
            except Exception as error:
                if selected.save:
                    ctx.unsafe_phase_one = True
                ctx.add_warning("Brand", error)

        if selected.category_magic_ai:
            ctx.notify_stage("category_magic_ai", "running")
            try:
                if ctx.family_ready is False:
                    raise PimAutomationError(
                        "Product family Dviračiai could not be prepared"
                    )
                if not selected.product_family:
                    current_family = editor.product_family()
                    if current_family.casefold() != "dviračiai".casefold():
                        raise PimAutomationError(
                            f"Product family is {current_family or 'empty'}, expected Dviračiai"
                        )
                if progress:
                    progress("Running MagicAI for the Dviračiai category")
                category_step = ctx.require_ai_success(
                    editor.suggest_category("Dviračiai")
                )
                ctx.ai_steps.append(category_step)
                if progress and category_step.detail:
                    progress(f"Category selected — {category_step.detail}")
                ctx.complete_stage("category_magic_ai")
            except Exception as error:
                ctx.unsafe_phase_one = True
                ctx.add_warning("Category MagicAI", error)

        if selected.translations:
            ctx.notify_stage("translations", "running")
            try:
                if progress:
                    progress("Checking the Lithuanian product name before translation")
                if editor.ensure_lithuanian_name_from_english():
                    ctx.changed_fields.append("product_name_lt_from_en")
                    if progress:
                        progress(
                            "Lithuanian name was empty — copied the English name as the translation source"
                        )
                if progress:
                    progress(
                        "Translating product copy with overwrite existing translations enabled"
                    )
                ctx.ai_steps.append(
                    ctx.require_ai_success(editor.translate_lt_to_all(overwrite=True))
                )
                ctx.complete_stage("translations")
            except Exception as error:
                ctx.unsafe_phase_one = True
                ctx.add_warning("Translations", error)

        if ctx.specification_stage_requested and ctx.family_ready is None:
            try:
                current_family = editor.product_family()
                ctx.family_ready = current_family.casefold() == "dviračiai".casefold()
                if not ctx.family_ready:
                    ctx.add_warning(
                        f"{self.supplier_label} specifications",
                        f"Product family is {current_family or 'empty'}, expected Dviračiai",
                    )
                    if selected.save:
                        ctx.unsafe_phase_one = True
            except Exception as error:
                ctx.family_ready = False
                ctx.add_warning(
                    f"{self.supplier_label} specifications family check", error
                )
                if selected.save:
                    ctx.unsafe_phase_one = True

    def _apply_specification_prefill(
        self, ctx: _UploadContext, target_changes: list[str]
    ) -> None:
        if ctx.specification_plan is None:
            return
        ctx.notify_stage("specifications_prefill", "running")
        available = 0
        results = ctx.editor.set_specifications(
            ctx.specification_plan.values,
            overwrite=True,
            move_if_empty=self.specification_value_migrations,
        )
        changed_names: list[str] = []
        missing_names: list[str] = []

        def remember_changed(name: str) -> None:
            if name not in changed_names:
                changed_names.append(name)

        for name, _value in ctx.specification_plan.values:
            result = results.get(name)
            if result is None:
                missing_names.append(name)
                continue
            available += 1
            if result:
                remember_changed(name)
        for name in ("Svoris", "Dviračio svoris (kg)"):
            if results.get(name):
                remember_changed(name)
        for name in changed_names:
            target_changes.append(f"specification:{name}")
        changed = len(changed_names)
        if missing_names:
            raise PimAutomationError(
                "Required specification fields were not found: "
                + ", ".join(missing_names)
            )
        if available == 0:
            raise PimAutomationError(
                f"The current PIMBO family has none of the {self.supplier_label} pre-fill fields"
            )
        if "specifications_prefill" not in ctx.completed_stages:
            ctx.complete_stage("specifications_prefill")
        if ctx.progress:
            ctx.progress(
                f"{self.supplier_label} specification pre-fill replaced {changed} of {available} available field(s)"
            )

    def _apply_specifications(
        self,
        ctx: _UploadContext,
        *,
        target_changes: list[str],
        target_ai_steps: list[Any],
        mark_unready_on_ai_error: bool = False,
    ) -> None:
        """Apply specification pre-fill and Specifications MagicAI."""
        selected = ctx.selected
        progress = ctx.progress

        if selected.specifications_prefill and ctx.specification_prefill_ready:
            try:
                if progress:
                    progress(
                        f"Replacing {self.supplier_label} name, variant, and translated specification values"
                    )
                self._apply_specification_prefill(ctx, target_changes)
            except Exception as error:
                ctx.specification_prefill_ready = False
                ctx.add_warning(f"{self.supplier_label} specification pre-fill", error)

        if (
            selected.specifications_magic_ai
            and ctx.specification_source
            and ctx.specification_prefill_ready
        ):
            try:
                if progress:
                    progress("Running MagicAI for remaining empty Specifications")
                ctx.notify_stage("specifications_magic_ai", "running")
                exclusions = self.specification_ai_exclusions(
                    ctx.resolved_match, ctx.product
                )
                kwargs = {"excluded_fields": exclusions} if exclusions else {}
                specification_step = ctx.require_ai_success(
                    ctx.editor.fill_empty_specifications_with_ai(
                        ctx.specification_source, **kwargs
                    )
                )
                target_ai_steps.append(specification_step)
                if specification_step.changed:
                    target_changes.append("specifications")
                ctx.complete_stage("specifications_magic_ai")
            except Exception as error:
                ctx.add_warning("Specifications MagicAI", error)
                if mark_unready_on_ai_error:
                    ctx.specification_prefill_ready = False

    def _verify_and_save(self, ctx: _UploadContext) -> Any:
        """Finalize phase one, save if enabled, run post-save specifications, and save again."""
        editor = ctx.editor
        selected = ctx.selected
        progress = ctx.progress

        if any(
            stage in ctx.completed_stages
            for stage in (
                "description_source",
                "description_magic_ai",
                "category_magic_ai",
                "translations",
            )
        ):
            try:
                editor.switch_locale("lt")
            except Exception as error:
                ctx.add_warning("Return to LT locale", error)

        prepared = ctx.normalize_preparation(
            editor.finish(
                ctx.base,
                changed_fields=ctx.changed_fields,
                ai_steps=ctx.ai_steps,
                warnings=ctx.warnings,
            )
        )
        if not selected.save:
            return ctx.make_result(prepared)
        if prepared.status == PimPreparationStatus.SAVED_AUTOMATICALLY:
            ctx.complete_stage(
                "save"
            )  # Attachments persisted and were verified without form Save.
            if progress and set(prepared.changed_fields) & {
                "geometry_images",
                "size_table_images",
            }:
                progress(
                    "Table attachments saved immediately and verified after reload; no form Save was needed"
                )
        if ctx.unsafe_phase_one:
            prepared = replace(
                prepared,
                status=PimPreparationStatus.FAILED,
                warnings=tuple(ctx.warnings),
                error="Automatic Save was blocked because a required stage failed; the product was left unsaved. "
                + prepared.error,
            )
            return ctx.make_result(prepared)
        if prepared.status == PimPreparationStatus.READY_FOR_REVIEW:
            ctx.notify_stage("save", "running")
            if progress:
                progress(f"Saving completed first-phase {self.supplier_label} changes")
            try:
                prepared = ctx.normalize_preparation(editor.save_and_verify(prepared))
            except Exception as error:
                ctx.add_warning("First save", error)
                prepared = replace(
                    prepared,
                    status=PimPreparationStatus.FAILED,
                    warnings=tuple(ctx.warnings),
                    error=f"First save: {_clean(error)}",
                )
            if prepared.status == PimPreparationStatus.SAVED_AUTOMATICALLY:
                ctx.complete_stage("save")
        if prepared.status not in {
            PimPreparationStatus.SAVED_AUTOMATICALLY,
            PimPreparationStatus.NO_CHANGES,
        }:
            return ctx.make_result(prepared)

        if ctx.specification_stage_requested:
            if prepared.status == PimPreparationStatus.SAVED_AUTOMATICALLY:
                if progress:
                    progress("Waiting 1 second for the Dviračiai specification schema")
                time.sleep(1.0)
            if progress:
                progress("Opening Specifications after Save")
            specifications_base = replace(
                editor.begin(""), product_code=ctx.resolved_match.sku
            )
            if specifications_base.status == PimPreparationStatus.BLOCKED_NON_DRAFT:
                return ctx.make_result(specifications_base)
            specification_ai_steps: list[Any] = []
            specification_changes: list[str] = []
            self._apply_specifications(
                ctx,
                target_changes=specification_changes,
                target_ai_steps=specification_ai_steps,
                mark_unready_on_ai_error=True,
            )
            specifications_prepared = ctx.normalize_preparation(
                editor.finish(
                    specifications_base,
                    changed_fields=specification_changes,
                    ai_steps=specification_ai_steps,
                    warnings=ctx.warnings,
                )
            )
            if not ctx.specification_prefill_ready:
                specifications_prepared = replace(
                    specifications_prepared,
                    status=PimPreparationStatus.FAILED,
                    warnings=tuple(ctx.warnings),
                    error="Specification enrichment failed; the product was left with unsaved specification changes",
                )
            if specifications_prepared.status == PimPreparationStatus.READY_FOR_REVIEW:
                ctx.notify_stage("save", "running")
                if progress:
                    progress(f"Saving {self.supplier_label} specification changes")
                try:
                    specifications_prepared = ctx.normalize_preparation(
                        editor.save_and_verify(specifications_prepared)
                    )
                except Exception as error:
                    ctx.add_warning("Specifications save", error)
                    specifications_prepared = replace(
                        specifications_prepared,
                        status=PimPreparationStatus.FAILED,
                        warnings=tuple(ctx.warnings),
                        error=f"Specifications save: {_clean(error)}",
                    )
            combined_status = specifications_prepared.status
            if (
                combined_status == PimPreparationStatus.NO_CHANGES
                and prepared.status == PimPreparationStatus.SAVED_AUTOMATICALLY
            ):
                combined_status = prepared.status
            prepared = replace(
                specifications_prepared,
                product_code=ctx.resolved_match.sku,
                initial_version=ctx.base.initial_version,
                initial_fields=ctx.base.initial_fields,
                status=combined_status,
                changed_fields=tuple(
                    dict.fromkeys(
                        (*prepared.changed_fields, *specifications_prepared.changed_fields)
                    )
                ),
                ai_steps=tuple((*prepared.ai_steps, *specifications_prepared.ai_steps)),
                warnings=tuple(ctx.warnings),
            )
            if prepared.status == PimPreparationStatus.SAVED_AUTOMATICALLY:
                ctx.complete_stage("save")
        if progress:
            progress(
                f"Completed stages — {', '.join(ctx.ordered_completed_stages()) or 'none'}; warnings: {len(ctx.warnings)}"
            )
        return ctx.make_result(prepared)


__all__ = [
    "IMAGE_SUFFIXES",
    "PIMBO_PRODUCTS_URL",
    "PRODUCT_PHOTO_UPLOAD_BATCH_PAUSE_SECONDS",
    "PRODUCT_PHOTO_UPLOAD_BATCH_SIZE",
    "SupplierPimboClient",
    "SupplierUploadWorkflow",
    "SupplierWorkflowOptions",
    "_clean",
    "normalize_sku",
    "sku_folder_name",
    "unique_skus",
]
