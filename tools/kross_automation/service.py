"""A focused KROSS → PIMBO workflow.

KROSS has changed its catalogue/search routes over time, so discovery tries
the site's public search variants and validates a returned product page by its
SKU rather than trusting a result-card URL. PIMBO writes stay behind
:class:`PimboProductEditor` and are limited to Draft products.
"""

from __future__ import annotations

import html
import json
from contextlib import nullcontext
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from Managers.PimboProductEditor import (
    PimAiStepResult,
    PimAutomationError,
    PimPreparationResult,
    PimPreparationStatus,
    PimboProductEditor,
)
from Utilities.TranslationHandler import TranslationHandler
from tools.pimbo_automation.checkpoint import atomic_write_json
from tools.pimbo_automation.pimbo_client import (
    PimboBrowserClient,
    PimboFilterOptions,
    PimboFilterSpec,
)
from tools.supplier_upload import SupplierUploadWorkflow, sku_folder_name

from .catalog import KrossPublicCatalog
from .models import (
    IMAGE_SUFFIXES,
    KROSS_DESCRIPTION_NAME,
    KROSS_HOME_URL,
    KROSS_METADATA_NAME,
    KROSS_SPECIFICATIONS_NAME,
    MIN_KROSS_PRODUCT_PHOTO_LONG_EDGE,
    PIMBO_PRODUCTS_URL,
    PRODUCT_PHOTO_UPLOAD_BATCH_PAUSE_SECONDS,
    PRODUCT_PHOTO_UPLOAD_BATCH_SIZE,
    KrossCollectionOptions,
    KrossCollectionTarget,
    KrossDiscoveryResult,
    KrossMatch,
    KrossPimboProduct,
    KrossProductData,
    KrossUploadResult,
    KrossWorkflowOptions,
    _clean,
    is_kross_variant_sku,
    normalize_sku,
    parse_collection_targets,
    unique_skus,
)
from .pimbo import KrossPimboClient, KrossPimboScanner
from .specifications import (
    KrossSpecificationPlan,
    build_kross_specification_plan,
)
from .table_packages import validate_table_package


class KrossAutomationService(SupplierUploadWorkflow):
    """Collect filtered KROSS products locally, then prepare PIMBO from disk."""

    supplier_label = "KROSS"
    metadata_name = KROSS_METADATA_NAME
    workflow_options_type = KrossWorkflowOptions
    upload_result_type = KrossUploadResult
    product_data_type = KrossProductData
    # Name/size pre-fill must not move or clear existing component values.
    specification_value_migrations = ()
    replace_geometry_images = True
    replace_size_table_images = True

    def refresh_local_tables(self, matches, *, progress=None, cancelled=None):
        """Refresh every legacy pair before allowing any PIMBO table removal.

        Current verified pairs are reusable after a stopped/failed repair. Source
        descriptions, specifications, photos and package identities are untouched.
        """
        # A repair can contain just one local package. The ordinary one-product
        # uploader may reuse pending edits, but its source-download pass cannot
        # safely navigate away from an editor with unsaved changes.
        self.prepare_upload_batch((None, None), progress=progress)
        failures = []
        for index, match in enumerate(matches, start=1):
            if cancelled and cancelled():
                raise RuntimeError("KROSS table repair was stopped before uploading")
            if progress:
                progress(f"Redownloading tables {index}/{len(matches)} — {match.sku}")
            try:
                folder = Path(match.local_folder)
                saved, product = self._read_package(folder)
                url = (
                    (product.url if product else "")
                    or (saved.kross_url if saved else "")
                    or match.kross_url
                )
                if not product or not KrossPublicCatalog._hosted_by_kross(url):
                    raise ValueError("The local package has no verified KROSS source URL")
                try:
                    validate_table_package(folder, url)
                except ValueError:
                    captured = self.public_catalog.capture_dimensions(
                        product, folder / self.geometry_name, log=progress
                    )
                    if captured is None:
                        raise ValueError(
                            "KROSS did not publish a replacement table; existing PIMBO tables were kept"
                        )
                    validate_table_package(folder, url)
                else:
                    if progress:
                        progress(
                            f"{match.sku}: complete table pair already downloaded and verified"
                        )
            except Exception as error:
                failures.append(f"{match.sku}: {error}")
                if progress:
                    progress(f"Table refresh failed — {match.sku}: {error}")
        if failures:
            raise PimAutomationError(
                "No PIMBO tables were replaced because table downloads failed: "
                + "; ".join(failures)
            )

    def validate_product_sources(self, product, selected):
        if not (selected.geometry or selected.size_tables):
            return
        target = self._upload_target
        if target.local_folder:
            try:
                validate_table_package(
                    Path(target.local_folder),
                    (product.url if product else "") or target.kross_url,
                )
            except ValueError as error:
                raise PimAutomationError(str(error)) from error

    def upload_and_save(self, match, output_root=None, *, options=None, progress=None):
        from Utilities.UploadResultsReport import result_record

        selected = options or KrossWorkflowOptions()
        if (selected.geometry or selected.size_tables) and not selected.save:
            raise ValueError(
                "KROSS table replacement requires Save so the new attachments can be verified"
            )
        self._upload_target = match

        def persist(result):
            folder = (
                Path(result.match.local_folder)
                if result.match.local_folder
                else Path(output_root) / sku_folder_name(result.match.sku)
                if output_root
                else None
            )
            if folder is not None and folder.is_dir():
                try:
                    atomic_write_json(
                        folder / "kross-upload-result.json", result_record(result)
                    )
                except OSError as error:
                    if progress:
                        progress(f"Could not write the local upload result: {error}")

        try:
            result = super().upload_and_save(
                match, output_root, options=selected, progress=progress
            )
        except Exception as error:
            target = getattr(self, "_upload_target", match)
            persist(
                KrossUploadResult(
                    target,
                    PimPreparationResult(
                        target.sku,
                        target.pimbo_product_id,
                        status=PimPreparationStatus.FAILED,
                        final_url=target.pimbo_product_url,
                        error=str(error),
                    ),
                    options=selected,
                )
            )
            raise
        persist(result)
        return result

    @staticmethod
    def source_url(match):
        return match.kross_url

    @staticmethod
    def source_name(match):
        return match.kross_product_name

    @staticmethod
    def build_specification_plan(name, sizes, text, *, translator=None, product=None):
        return build_kross_specification_plan(name, sizes, text, translator=translator)

    def __init__(
        self,
        pimbo_driver: Any,
        *,
        public_catalog: KrossPublicCatalog | None = None,
        pimbo_client_factory: Callable[[Any], KrossPimboClient] = KrossPimboClient,
        pimbo_scanner_factory: Callable[[Any], KrossPimboScanner] = KrossPimboScanner,
        editor_factory: Callable[[Any], PimboProductEditor] = PimboProductEditor,
        translation_handler: Any = None,
        db_manager: Any = None,
    ) -> None:
        self.pimbo_driver = pimbo_driver
        self.public_catalog = public_catalog or KrossPublicCatalog(
            browser_driver=pimbo_driver,
        )
        self.pimbo_client_factory = pimbo_client_factory
        self.pimbo_scanner_factory = pimbo_scanner_factory
        self.editor_factory = editor_factory
        self.translation_handler = translation_handler
        if self.translation_handler is None and db_manager is not None:
            self.translation_handler = TranslationHandler(db_manager)

    def discover_filter_options(self) -> PimboFilterOptions:
        return self.pimbo_scanner_factory(self.pimbo_driver).discover_filter_options()

    def _open_editor(self, match):
        claim = getattr(self, "_parallel_product_claim", None)
        product_id = match.pimbo_product_id or self._pimbo_product_id(
            match.pimbo_product_url
        )
        if claim is not None and not claim(product_id):
            raise PimAutomationError("Another browser already owns this PIMBO product")
        return super()._open_editor(match)

    @staticmethod
    def _package_folder(output_root: Path, sku: str) -> Path:
        return Path(output_root) / sku_folder_name(sku)

    @staticmethod
    def _local_product_photo_is_uploadable(path: Path) -> bool:
        """Keep old local packages from uploading cached 110px thumbnails."""

        try:
            from PIL import Image

            with Image.open(path) as image:
                width, height = image.size
            return max(width, height) >= MIN_KROSS_PRODUCT_PHOTO_LONG_EDGE
        except Exception:
            # Preserve compatibility with manually supplied image formats that
            # Pillow cannot inspect; PIMBO remains the final format validator.
            return True

    @staticmethod
    def _write_package(
        folder: Path,
        match: KrossMatch,
        product: KrossProductData,
        options: KrossCollectionOptions,
        warnings: Sequence[str],
    ) -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": 1,
            "match": asdict(match),
            "product": asdict(product),
            "collection_stages": list(
                name for name in options.STAGES if getattr(options, name)
            ),
            "warnings": list(warnings),
        }
        target = folder / KROSS_METADATA_NAME
        target.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        if product.description_html:
            (folder / KROSS_DESCRIPTION_NAME).write_text(
                product.description_html,
                encoding="utf-8",
            )
        if product.specification_text:
            (folder / KROSS_SPECIFICATIONS_NAME).write_text(
                product.specification_text,
                encoding="utf-8",
            )
        return target

    @staticmethod
    def _read_package(
        folder: Path,
    ) -> tuple[KrossMatch | None, KrossProductData | None]:
        target = Path(folder) / KROSS_METADATA_NAME
        if not target.is_file():
            return None, None
        payload = json.loads(target.read_text(encoding="utf-8"))
        match_data = dict(payload.get("match") or {})
        product_data = dict(payload.get("product") or {})
        description_file = Path(folder) / KROSS_DESCRIPTION_NAME
        specifications_file = Path(folder) / KROSS_SPECIFICATIONS_NAME
        if not product_data.get("description_html") and description_file.is_file():
            product_data["description_html"] = description_file.read_text(
                encoding="utf-8"
            )
        if (
            not product_data.get("specification_text")
            and specifications_file.is_file()
        ):
            product_data["specification_text"] = specifications_file.read_text(
                encoding="utf-8"
            )
        if "variant_skus" in match_data:
            match_data["variant_skus"] = tuple(match_data.get("variant_skus") or ())
        for tuple_field in ("image_urls", "variant_skus"):
            if tuple_field in product_data:
                product_data[tuple_field] = tuple(product_data.get(tuple_field) or ())
        match = (
            KrossMatch(
                **{
                    name: match_data[name]
                    for name in KrossMatch.__dataclass_fields__
                    if name in match_data
                }
            )
            if match_data
            else None
        )
        product = (
            KrossProductData(
                **{
                    name: product_data.get(
                        name, () if name in {"image_urls", "variant_skus"} else ""
                    )
                    for name in KrossProductData.__dataclass_fields__
                }
            )
            if product_data
            else None
        )
        return match, product

    @classmethod
    def load_local_packages(cls, output_root: Path) -> KrossDiscoveryResult:
        root = Path(output_root)
        if not root.is_dir():
            return KrossDiscoveryResult(())
        matches: list[KrossMatch] = []
        for folder in sorted(
            (item for item in root.iterdir() if item.is_dir()),
            key=lambda item: item.name,
        ):
            # Run diagnostics live alongside SKU folders, but are not products.
            if folder.name.casefold() == "upload-reports":
                continue
            sku = normalize_sku(folder.name)
            if not sku:
                continue
            try:
                saved, _product = cls._read_package(folder)
            except Exception as error:
                matches.append(
                    KrossMatch(
                        sku=sku,
                        status="local_ready",
                        variant_skus=(sku,),
                        local_folder=str(folder),
                        note=(
                            f"Loaded local SKU folder, but {KROSS_METADATA_NAME} is invalid: {error}. "
                            "Photo/brand/family stages can still run."
                        ),
                    )
                )
                continue
            if saved is None:
                matches.append(
                    KrossMatch(
                        sku=sku,
                        status="local_ready",
                        variant_skus=(sku,),
                        local_folder=str(folder),
                        note="Loaded local SKU folder; source metadata is not available",
                    )
                )
                continue
            matches.append(
                replace(
                    saved,
                    sku=sku,
                    status="local_ready",
                    local_folder=str(folder),
                    note="Loaded from the local KROSS package",
                )
            )
        return KrossDiscoveryResult(tuple(matches))

    def collect_filtered(
        self,
        filters: PimboFilterSpec,
        output_root: Path,
        *,
        options: KrossCollectionOptions | None = None,
        progress: Callable[[int, int, str], None] | None = None,
        log: Callable[[str], None] | None = None,
    ) -> KrossDiscoveryResult:
        """Scan filtered PIMBO products, try every SKU, and save local packages."""

        selected = options or KrossCollectionOptions()
        root = Path(output_root)
        root.mkdir(parents=True, exist_ok=True)
        scanner = self.pimbo_scanner_factory(self.pimbo_driver)
        products = scanner.scan_products(filters, progress=progress, log=log)
        return self._collect_products(
            products,
            root,
            selected,
            progress=progress,
            log=log,
        )

    def collect_skus(
        self,
        skus: Iterable[str],
        output_root: Path,
        *,
        options: KrossCollectionOptions | None = None,
        progress: Callable[[int, int, str], None] | None = None,
        log: Callable[[str], None] | None = None,
    ) -> KrossDiscoveryResult:
        """Collect packages from pasted SKUs without scanning PIMBO variants."""

        return self.collect_inputs(
            skus,
            output_root,
            options=options,
            progress=progress,
            log=log,
        )

    def collect_inputs(
        self,
        values: Iterable[str | KrossCollectionTarget],
        output_root: Path,
        *,
        options: KrossCollectionOptions | None = None,
        progress: Callable[[int, int, str], None] | None = None,
        log: Callable[[str], None] | None = None,
    ) -> KrossDiscoveryResult:
        """Collect pasted SKUs and direct KROSS URLs without scanning PIMBO."""

        targets = parse_collection_targets(values)
        selected = options or KrossCollectionOptions()
        root = Path(output_root)
        root.mkdir(parents=True, exist_ok=True)
        matches: list[KrossMatch] = []
        total = len(targets)
        for index, target in enumerate(targets, start=1):
            if progress:
                progress(index - 1, total, f"Collecting KROSS data for {target.label}")
            try:
                if target.url and not KrossPublicCatalog._hosted_by_kross(target.url):
                    raise ValueError(
                        "Only public https://kross.pl product URLs are supported"
                    )
                product: KrossProductData | None = None
                kross_url = target.url
                kross_name = ""
                matched_sku = target.sku
                if kross_url:
                    if log:
                        log(f"Opening direct KROSS URL: {kross_url}")
                    # URL-only entries need the page metadata to derive the SKU.
                    # Explicit SKU/URL pairs can skip this fetch when only the
                    # dimensions stage is requested.
                    if not matched_sku or any(
                        (
                            selected.product_photos,
                            selected.description_source,
                            selected.specifications_source,
                        )
                    ):
                        product = self.public_catalog.fetch_product(kross_url)
                        kross_url = product.url
                        kross_name = product.name
                    page_variant_skus = tuple(
                        sku
                        for sku in (product.variant_skus if product is not None else ())
                        if is_kross_variant_sku(sku)
                    )
                    if not matched_sku and page_variant_skus:
                        matched_sku = page_variant_skus[0]
                    if not matched_sku:
                        raise ValueError(
                            "The KROSS page did not expose a real variant SKU; "
                            "paste it as SKU | URL"
                        )
                else:
                    if log:
                        log(f"Searching KROSS for pasted SKU {matched_sku}")
                    kross_url, kross_name = self.public_catalog.find_product_url(
                        matched_sku
                    )
                    if not kross_url:
                        matches.append(
                            KrossMatch(
                                sku=matched_sku,
                                status="kross_not_found",
                                variant_skus=(matched_sku,),
                                note="Pasted SKU was not found on kross.pl",
                            )
                        )
                        if progress:
                            progress(index, total, f"No KROSS page for {matched_sku}")
                        continue

                variants = unique_skus(
                    (
                        matched_sku,
                        *(page_variant_skus if kross_url and product is not None else ()),
                    )
                )
                pimbo = KrossPimboProduct(
                    product_id="",
                    product_name="",
                    product_url="",
                    visible_code=matched_sku,
                    variant_skus=variants or (matched_sku,),
                )
                match = self._collect_resolved_product(
                    pimbo,
                    matched_sku,
                    kross_url,
                    kross_name,
                    root,
                    selected,
                    log=log,
                    fetched_product=product,
                )
                matches.append(match)
                if progress:
                    progress(index, total, f"Collected {matched_sku}")
            except Exception as error:
                matches.append(
                    KrossMatch(
                        sku=matched_sku or target.url,
                        status="error",
                        kross_url=target.url,
                        variant_skus=(matched_sku,) if matched_sku else (),
                        note=str(error),
                    )
                )
                if progress:
                    progress(index, total, f"Could not collect {target.label}")
        return KrossDiscoveryResult(tuple(matches))

    def _collect_products(
        self,
        products: Iterable[KrossPimboProduct],
        root: Path,
        selected: KrossCollectionOptions,
        *,
        progress: Callable[[int, int, str], None] | None = None,
        log: Callable[[str], None] | None = None,
    ) -> KrossDiscoveryResult:
        products = tuple(products)
        matches: list[KrossMatch] = []
        total = len(products)
        for index, pimbo in enumerate(products, start=1):
            product_label = (
                pimbo.product_name or pimbo.product_id or pimbo.visible_code
            )
            if progress:
                progress(
                    index - 1, total, f"Searching KROSS variants for {product_label}"
                )
            if pimbo.error:
                matches.append(
                    KrossMatch(
                        sku=pimbo.visible_code,
                        status="error",
                        pimbo_product_name=pimbo.product_name,
                        variant_skus=pimbo.variant_skus,
                        note=pimbo.error,
                    )
                )
                continue
            matched_sku = ""
            kross_url = ""
            kross_name = ""
            for variant_index, sku in enumerate(pimbo.variant_skus, start=1):
                if log:
                    log(
                        f"{product_label}: checking variant "
                        f"{variant_index}/{len(pimbo.variant_skus)} — {sku}"
                    )
                kross_url, kross_name = self.public_catalog.find_product_url(sku)
                if kross_url:
                    matched_sku = sku
                    break
            if not matched_sku:
                matches.append(
                    KrossMatch(
                        sku=(
                            pimbo.variant_skus[0]
                            if pimbo.variant_skus
                            else pimbo.visible_code
                        ),
                        status="kross_not_found",
                        pimbo_product_id=pimbo.product_id,
                        pimbo_product_name=pimbo.product_name,
                        pimbo_product_url=pimbo.product_url,
                        variant_skus=pimbo.variant_skus,
                        note=f"None of {len(pimbo.variant_skus)} variant SKU(s) was found on kross.pl",
                    )
                )
                if progress:
                    progress(index, total, f"No KROSS page for {product_label}")
                continue
            match = self._collect_resolved_product(
                pimbo, matched_sku, kross_url, kross_name, root, selected, log=log
            )
            matches.append(match)
            if progress:
                progress(index, total, f"Collected {matched_sku}")
        return KrossDiscoveryResult(tuple(matches))

    def _collect_resolved_product(
        self,
        pimbo,
        matched_sku,
        kross_url,
        kross_name,
        root,
        selected,
        *,
        log=None,
        fetched_product=None,
    ):
        locks = getattr(self, "collection_package_locks", None)
        guard = (
            locks.hold(self._package_folder(root, matched_sku))
            if locks
            else nullcontext()
        )
        with guard:
            return self._collect_resolved_package(
                pimbo,
                matched_sku,
                kross_url,
                kross_name,
                root,
                selected,
                log=log,
                fetched_product=fetched_product,
            )

    def _collect_resolved_package(
        self,
        pimbo: KrossPimboProduct,
        matched_sku: str,
        kross_url: str,
        kross_name: str,
        root: Path,
        selected: KrossCollectionOptions,
        *,
        log: Callable[[str], None] | None = None,
        fetched_product: KrossProductData | None = None,
    ) -> KrossMatch:
        folder = self._package_folder(root, matched_sku)
        folder.mkdir(parents=True, exist_ok=True)
        warnings: list[str] = []
        needs_page_data = any(
            (
                selected.product_photos,
                selected.description_source,
                selected.specifications_source,
            )
        )
        product = KrossProductData(kross_url, kross_name, "", "", ())
        if fetched_product is not None:
            product = replace(
                fetched_product,
                description_html=(
                    fetched_product.description_html
                    if selected.description_source
                    else ""
                ),
                specification_text=(
                    fetched_product.specification_text
                    if selected.specifications_source
                    else ""
                ),
                image_urls=(
                    fetched_product.image_urls if selected.product_photos else ()
                ),
            )
        elif needs_page_data:
            try:
                fetched = self.public_catalog.fetch_product(kross_url)
                product = replace(
                    fetched,
                    description_html=(
                        fetched.description_html if selected.description_source else ""
                    ),
                    specification_text=(
                        fetched.specification_text
                        if selected.specifications_source
                        else ""
                    ),
                    image_urls=fetched.image_urls if selected.product_photos else (),
                )
            except Exception as error:
                warnings.append(f"KROSS product data: {error}")
        if selected.product_photos:
            try:
                downloaded = self.public_catalog.download_images(
                    product, folder, log=log
                )
                if not downloaded:
                    warnings.append("No KROSS product photos were downloaded")
            except Exception as error:
                warnings.append(f"Photos: {error}")
        if selected.dimensions:
            try:
                captured = self.public_catalog.capture_dimensions(
                    product,
                    folder / "dimensions-table.png",
                    log=log,
                )
                if captured is None:
                    warnings.append("KROSS product has no dimensions table")
            except Exception as error:
                warnings.append(f"Dimensions: {error}")

        status = "collected_with_warnings" if warnings else "collected"
        match = KrossMatch(
            sku=matched_sku,
            status=status,
            pimbo_product_id=pimbo.product_id,
            pimbo_product_name=pimbo.product_name,
            pimbo_product_url=pimbo.product_url,
            kross_product_name=product.name or kross_name,
            kross_url=kross_url,
            note="; ".join(warnings) if warnings else "KROSS data saved locally",
            variant_skus=pimbo.variant_skus,
            local_folder=str(folder),
        )
        self._write_package(folder, match, product, selected, warnings)
        return match

    def discover(
        self,
        skus: Iterable[str],
        *,
        progress: Callable[[int, int, str], None] | None = None,
        log: Callable[[str], None] | None = None,
    ) -> KrossDiscoveryResult:
        normalized = unique_skus(skus)
        client = self.pimbo_client_factory(self.pimbo_driver)
        matches: list[KrossMatch] = []
        for index, sku in enumerate(normalized, start=1):
            if progress:
                progress(index - 1, len(normalized), f"Finding {sku} in PIMBO")
            try:
                pimbo = client.find_by_variant_sku(sku)
                if pimbo.status != "pimbo_found":
                    matches.append(pimbo)
                    continue
                kross_url, kross_name = self.public_catalog.find_product_url(sku)
                if not kross_url:
                    matches.append(
                        replace(
                            pimbo,
                            status="kross_not_found",
                            note="SKU was found in PIMBO but is not sold on kross.pl",
                        )
                    )
                    continue
                matches.append(
                    replace(
                        pimbo,
                        status="found",
                        kross_product_name=kross_name,
                        kross_url=kross_url,
                        note="Ready to prepare",
                    )
                )
            except Exception as error:
                matches.append(KrossMatch(sku, "error", note=str(error)))
            finally:
                if progress:
                    progress(index, len(normalized), f"Checked {sku}")
        return KrossDiscoveryResult(tuple(matches))

    @staticmethod
    def _description_html(product: KrossProductData) -> str:
        if product.description_html:
            return product.description_html
        if product.name:
            return f"<p>{html.escape(product.name)}</p>"
        raise PimAutomationError("KROSS product has no usable description")


__all__ = [
    "IMAGE_SUFFIXES",
    "KROSS_DESCRIPTION_NAME",
    "KROSS_HOME_URL",
    "KROSS_METADATA_NAME",
    "KROSS_SPECIFICATIONS_NAME",
    "KrossAutomationService",
    "KrossCollectionOptions",
    "KrossCollectionTarget",
    "KrossDiscoveryResult",
    "KrossMatch",
    "KrossPimboClient",
    "KrossPimboProduct",
    "KrossPimboScanner",
    "KrossProductData",
    "KrossPublicCatalog",
    "KrossSpecificationPlan",
    "KrossUploadResult",
    "KrossWorkflowOptions",
    "MIN_KROSS_PRODUCT_PHOTO_LONG_EDGE",
    "PIMBO_PRODUCTS_URL",
    "PRODUCT_PHOTO_UPLOAD_BATCH_PAUSE_SECONDS",
    "PRODUCT_PHOTO_UPLOAD_BATCH_SIZE",
    "PimAiStepResult",
    "PimAutomationError",
    "PimPreparationResult",
    "PimPreparationStatus",
    "PimboBrowserClient",
    "PimboFilterOptions",
    "PimboFilterSpec",
    "PimboProductEditor",
    "_clean",
    "build_kross_specification_plan",
    "is_kross_variant_sku",
    "normalize_sku",
    "parse_collection_targets",
    "unique_skus",
]
