"""Resumable local packages and the shared Draft-only Pimbo upload adapter."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

from Managers.PimboProductEditor import PimAutomationError, PimPreparationResult, PimPreparationStatus, PimboProductEditor
from tools.pimbo_automation.checkpoint import atomic_write_json, utc_now
from tools.pimbo_automation.pimbo_client import SupplierPimboClient
from tools.pimbo_automation.specifications import SpecificationPlan, sort_frame_sizes
from tools.pimbo_automation.workflow import SupplierUploadWorkflow, SupplierWorkflowOptions

from .catalogue import FactorCatalogue, geometry_data, render_geometry, specifications
from .workbook import FactorRow, parse_name

METADATA = "factor-product.json"
COLLECTION_STAGES = ("description", "specifications", "geometry", "photos")


@dataclass(frozen=True)
class FactorMatch:
    sku: str
    status: str = "local_ready"
    pimbo_product_id: str = ""
    pimbo_product_name: str = ""
    pimbo_product_url: str = ""
    factor_product_name: str = ""
    factor_url: str = ""
    local_folder: str = ""
    variant_skus: tuple[str, ...] = ()
    note: str = ""

    @property
    def ready(self):
        return bool(self.sku and self.local_folder and self.status in {"local_ready", "collected", "partial"})


@dataclass(frozen=True)
class FactorProductData:
    url: str
    name: str
    description_html: str
    specification_text: str
    image_urls: tuple[str, ...] = ()
    variant_skus: tuple[str, ...] = ()
    description_unavailable: bool = False
    geometry_unavailable: bool = False
    size_tables_unavailable: bool = True


@dataclass(frozen=True)
class FactorWorkflowOptions(SupplierWorkflowOptions):
    size_tables: bool = False


@dataclass(frozen=True)
class FactorUploadResult:
    match: FactorMatch
    preparation: PimPreparationResult
    downloaded_images: tuple[Path, ...] = ()
    product: FactorProductData | None = None
    dimensions_image: Path | None = None
    size_chart_image: Path | None = None
    options: FactorWorkflowOptions = field(default_factory=FactorWorkflowOptions)
    completed_stages: tuple[str, ...] = ()

    @property
    def succeeded(self):
        return self.preparation.status in {PimPreparationStatus.NO_CHANGES, PimPreparationStatus.READY_FOR_REVIEW, PimPreparationStatus.SAVED_AUTOMATICALLY}


def build_specification_plan(name, sizes, text, *, translator=None, product=None):
    parsed = parse_name(name)
    values = [("Modelis", parsed.model), ("Spalva", parsed.colour)]
    if parsed.wheel_size:
        values.append(("Ratų dydis", parsed.wheel_size))
    if ordered := sort_frame_sizes(sizes):
        values.append(("Galimi rėmo dydžiai", ", ".join(ordered)))
    source = "\n".join(f"{key}: {value}" for key, value in values) + "\n" + text if text.strip() else ""
    return SpecificationPlan(tuple(values), source)


class FactorCollectionService:
    def __init__(self, *, catalogue=None):
        self.catalogue = catalogue or FactorCatalogue()

    @staticmethod
    def package_path(row, output_root):
        return Path(output_root) / row.folder_name

    @staticmethod
    def _complete(folder, stage, record):
        value = record.get("stages", {}).get(stage, {})
        return value.get("status") in {"downloaded", "not_available"} and all(
            (folder / name).is_file() and (folder / name).resolve().is_relative_to(folder.resolve()) for name in value.get("files", []))

    def collect(self, rows, output_root, *, stages=COLLECTION_STAGES, force=False, stopped=lambda: False, progress=None):
        stages = tuple(stages)
        if not stages or set(stages) - set(COLLECTION_STAGES):
            raise ValueError("Select valid Factor collection stages")
        output_root = Path(output_root).resolve()
        results = []
        for index, row in enumerate(rows, 1):
            if stopped():
                break
            folder = self.package_path(row, output_root)
            folder.mkdir(parents=True, exist_ok=True)
            record = {"version": 1, "fingerprint": row.fingerprint, "row": asdict(row), "stages": {}}
            path = folder / METADATA
            if path.is_file():
                previous = json.loads(path.read_text(encoding="utf-8"))
                if previous.get("fingerprint") != row.fingerprint:
                    raise ValueError("Factor package identity differs from the Excel row")
                record = previous
            needed = [stage for stage in stages if force or not self._complete(folder, stage, record)]
            if progress:
                progress(f"{index}/{len(rows)} · {row.sku} · {row.parsed.colour}" + (" · already collected" if not needed else ""))
            if needed:
                try:
                    data, description, images, model_url = self.catalogue.fetch(row)
                    record["model_url"] = model_url
                    record["build_title"] = data["framesetTitle"]
                    record["image_urls"] = list(images)
                    record["available_sizes"] = list((data["buildOptions"]["frameset"].get("options", {}).get("Size") or {}).get("values", []))
                    for stage in needed:
                        if stopped():
                            break
                        if progress:
                            progress(f"{row.sku} · {stage}")
                        try:
                            files, status = [], "downloaded"
                            if stage == "description":
                                if not description:
                                    raise ValueError("No editorial description was found; review this model manually")
                                (folder / "description.html").write_text(description, encoding="utf-8")
                                files = ["description.html"]
                            elif stage == "specifications":
                                text = specifications(data, row)
                                (folder / "specifications.txt").write_text(text, encoding="utf-8")
                                files = ["specifications.txt"]
                            elif stage == "geometry":
                                content = data.get("content") or {}
                                geometry = geometry_data(content)
                                if geometry:
                                    atomic_write_json(folder / "geometry.json", geometry)
                                    render_geometry(geometry, folder / "tables/geometry.png", model=row.parsed.model,
                                        notes="\n".join(str(content.get(key) or "") for key in ("frameGeometryFooter", "frameGeometryNote")),
                                        diagram=self.catalogue.diagram(content))
                                    files = ["geometry.json", "tables/geometry.png"]
                                else:
                                    # Absence in a recognised build is distinct from a failed fetch.
                                    status = "not_available"
                            elif stage == "photos":
                                if not images:
                                    raise ValueError("No verified product photo exists for this exact colour/build")
                                (folder / "photos").mkdir(exist_ok=True)
                                for number, url in enumerate(images, 1):
                                    if stopped():
                                        raise RuntimeError("Stopped during photos; collect again to finish this stage")
                                    target = f"photos/product-{number:02}.jpg"
                                    self.catalogue.save_photo(url, folder / target)
                                    files.append(target)
                            record["stages"][stage] = {"status": status, "files": files, "updated_at": utc_now()}
                        except Exception as error:
                            record["stages"][stage] = {"status": "error", "error": str(error), "files": []}
                            if progress:
                                progress(f"{row.sku} · {stage}: {error}")
                        atomic_write_json(path, record)
                except Exception as error:
                    for stage in needed:
                        record["stages"][stage] = {"status": "error", "error": str(error), "files": []}
                    if progress:
                        progress(f"{row.sku}: {error}")
            record["updated_at"] = utc_now()
            atomic_write_json(path, record)
            results.append(record)
        return results


class _SavedSources:
    def capture_dimensions(self, *args, **kwargs):
        raise ValueError("Collect Factor geometry before uploading it")


class FactorPimboClient(SupplierPimboClient):
    """Resolve an exact SKU and read its Lithuanian mapping title."""
    def __init__(self, driver, *, editor_factory=PimboProductEditor):
        super().__init__(driver)
        self._factor_editor_factory = editor_factory

    def find_by_variant_sku(self, sku):
        match = super().find_by_variant_sku(sku)
        if match.status == "pimbo_found":
            editor = self._factor_editor_factory(self.driver)
            editor.wait_ready()
            if editor.product_id != match.pimbo_product_id:
                raise PimAutomationError("Pimbo product changed after Factor SKU resolution")
            editor.switch_locale("lt")
            match = replace(match, pimbo_product_name=editor.product_name())
        return match


class FactorUploadService(SupplierUploadWorkflow):
    supplier_label = "Factor"
    metadata_name = METADATA
    geometry_name = "tables/geometry.png"
    size_table_name = "tables/size-guide.png"
    replace_geometry_images = True
    workflow_options_type = FactorWorkflowOptions
    upload_result_type = FactorUploadResult
    product_data_type = FactorProductData
    required_specification_fields = ("Modelis", "Spalva")
    requires_source_specifications = True
    specification_value_migrations = ()
    build_specification_plan = staticmethod(build_specification_plan)

    def __init__(self, driver, *, editor_factory=PimboProductEditor, pimbo_client_factory=None):
        self.pimbo_driver = driver
        self.editor_factory = editor_factory
        self.pimbo_client_factory = pimbo_client_factory or (lambda value: FactorPimboClient(value, editor_factory=editor_factory))
        self.public_catalog = _SavedSources()
        self.translation_handler = None

    @staticmethod
    def source_url(match):
        return match.factor_url

    @staticmethod
    def source_name(match):
        return match.factor_product_name

    @staticmethod
    def _description_html(product):
        return product.description_html

    def specification_ai_exclusions(self, match, product):
        # Unspecified builder defaults must never become size/component facts.
        common = ("Lako užbaigimas", "Švaistiklių ilgis", "Vairo plotis", "Vairo iškyšos ilgis", "Rėmo dydis")
        if parse_name(match.pimbo_product_name).package != "complete-bike":
            return common + ("Padangos", "Pavarų skaičius", "Švaistikliai", "Priekiniai dantračiai",
                "Priekinis pavarų perjungėjas", "Galinis pavarų perjungėjas", "Pavarų rankenėlės",
                "Galinis žvaigždžių blokas", "Galinio žvaigždžių bloko diapazonas", "Grandinė",
                "Priekiniai stabdžiai", "Galiniai stabdžiai", "Stabdžių rankenėlės")
        return common

    @staticmethod
    def _record(folder):
        folder = Path(folder).resolve()
        data = json.loads((folder / METADATA).read_text(encoding="utf-8"))
        row = FactorRow(**data["row"])
        if data.get("version") != 1 or data.get("fingerprint") != row.fingerprint:
            raise ValueError("Factor package mapping is invalid; import and collect it again")
        return folder, data, row

    @classmethod
    def _read_package(cls, folder):
        folder, data, row = cls._record(folder)
        def text(stage, name):
            info = data.get("stages", {}).get(stage, {})
            return (folder / name).read_text(encoding="utf-8") if info.get("status") == "downloaded" and name in info.get("files", []) else ""
        status = "partial" if any(info.get("status") == "error" for info in data["stages"].values()) else "collected"
        match = FactorMatch(row.sku, status, pimbo_product_name=row.name, factor_product_name=row.name,
                            factor_url=row.url, local_folder=str(folder), variant_skus=(row.sku,))
        product = FactorProductData(row.url, row.name, text("description", "description.html"), text("specifications", "specifications.txt"),
                                    tuple(data.get("image_urls", [])), (row.sku,),
                                    geometry_unavailable=data["stages"].get("geometry", {}).get("status") == "not_available")
        return match, product

    def validate_package_target(self, saved_match, resolved_match):
        super().validate_package_target(saved_match, resolved_match)
        if parse_name(saved_match.pimbo_product_name) != parse_name(resolved_match.pimbo_product_name):
            raise PimAutomationError("Resolved Pimbo name/configuration differs from the collected Excel mapping")

    def local_photo_candidates(self, folder):
        folder, data, _ = self._record(folder)
        info = data["stages"].get("photos", {})
        if info.get("status") != "downloaded":
            return ()
        result = []
        for name in info.get("files", []):
            path = (folder / name).resolve()
            if not path.is_relative_to(folder / "photos") or not path.is_file():
                raise PimAutomationError("A verified Factor product photo is missing or outside its photo folder")
            result.append(path)
        return tuple(result)

    @staticmethod
    def _local_product_photo_is_uploadable(path):
        from PIL import Image
        try:
            with Image.open(path) as image:
                return max(image.size) >= 400
        except (OSError, ValueError):
            return False

    def validate_product_sources(self, product, selected):
        _, data, _ = self._record(self._upload_target.local_folder)
        requirements = {"geometry": selected.geometry, "description": selected.description_source or selected.description_magic_ai,
                        "specifications": selected.specifications_prefill or selected.specifications_magic_ai, "photos": selected.product_photos}
        for stage, required in requirements.items():
            if required and not FactorCollectionService._complete(Path(self._upload_target.local_folder), stage, data):
                raise PimAutomationError(f"Collect the missing or failed Factor {stage} stage first")

    def upload_and_save(self, match, output_root=None, *, options=None, progress=None):
        from Utilities.UploadResultsReport import result_record
        self._upload_target = match
        selected = options or FactorWorkflowOptions()
        result = None
        try:
            result = super().upload_and_save(match, output_root, options=selected, progress=progress)
            return result
        except Exception as error:
            target = self._upload_target
            result = FactorUploadResult(target, PimPreparationResult(target.sku, target.pimbo_product_id,
                status=PimPreparationStatus.FAILED, final_url=target.pimbo_product_url, error=str(error)), options=selected)
            raise
        finally:
            if result is not None:
                atomic_write_json(Path(match.local_folder) / "factor-upload-result.json", result_record(result))
