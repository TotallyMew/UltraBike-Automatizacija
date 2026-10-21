"""Saved Factor copy groups, from either explicit SKUs or an Excel mapping."""
import html
import json
import re
import time
import unicodedata
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from uuid import uuid4

from Managers.PimboChoices import choices_match
from Managers.PimboProductEditor import PimAutomationError, PimPreparationStatus
from tools.orbea_automation.checkpoint import atomic_write_json, utc_now
from tools.orbea_automation.model_copy import (OrbeaModelCopyService, OrbeaCopyGroup, OrbeaCopyRow,
    OrbeaModelTemplate, OrbeaCopyRunResult, OrbeaModelCopyResult)
from tools.supplier_upload import PIMBO_PRODUCTS_URL
from .workbook import load_workbook, parse_name

LOCALES = ("lt", "en", "lv", "ee")


def field_key(value):
    value = unicodedata.normalize("NFKD", str(value)).encode("ascii", "ignore").decode().casefold()
    return re.sub(r"\s+", " ", value).strip().rstrip(" *")


PROTECTED_SPECIFICATIONS = {"spalva", "lako uzbaigimas"}


class _CopyTimer:
    def __init__(self):
        self.started = self.since = time.perf_counter()
        self.current = "resolve"
        self.stages = {}

    def step(self, name):
        now = time.perf_counter()
        self.stages[self.current] = self.stages.get(self.current, 0) + now - self.since
        self.current, self.since = name, now
        return name

    def finish(self):
        self.step("finished")
        return {"seconds": round(self.since - self.started, 3),
                "stages": {name: round(seconds, 3) for name, seconds in self.stages.items()}}


def _record_copy_timing(checkpoint_path, result, timer, log, *, options=None):
    timing = timer.finish()
    record = {"timestamp": utc_now(), "sku": result.sku, "status": result.status, **timing}
    if options is not None:
        record["copy_choices"] = asdict(options)
    try:
        with checkpoint_path.with_name("factor-copy-timings.jsonl").open("a", encoding="utf-8") as output:
            output.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError as error:
        if log:
            log(f"Could not save Factor copy timings: {error}")
    if log:
        details = ", ".join(f"{name}={seconds:.1f}s" for name, seconds in timing["stages"].items())
        log(f"{result.sku}: {result.status}" + (f" — {result.error}" if result.error else "")
            + f" · {timing['seconds']:.1f}s ({details})")


@dataclass(frozen=True)
class FactorCopyOptions:
    names: bool = False
    descriptions: bool = True
    categories: bool = True
    attributes: bool = True
    specifications: bool = True
    translations: bool = True

    @property
    def any_selected(self):
        return any(getattr(self, name) for name in ("names", "descriptions", "categories", "attributes", "specifications"))

    @classmethod
    def from_dict(cls, value):
        if not isinstance(value, dict) or set(value) - set(cls.__dataclass_fields__):
            raise ValueError("Invalid Factor copy choices")
        if any(type(item) is not bool for item in value.values()):
            raise ValueError("Factor copy choices must be true or false")
        return cls(**value)


@dataclass
class FactorModelTemplate(OrbeaModelTemplate):
    options: dict = field(default_factory=dict)
    localized: dict = field(default_factory=dict)
    copy_version: int = 0


def parse_codes(values):
    parts = re.split(r"[\s,;]+", values.strip()) if isinstance(values, str) else list(values)
    codes = []
    for value in parts:
        value = str(value).strip().upper()
        if not value:
            continue
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9._()/-]*", value):
            raise ValueError(f"Invalid Pimbo SKU: {value}")
        if value in codes:
            raise ValueError(f"Duplicate Pimbo SKU: {value}")
        codes.append(value)
    return codes


def manual_group_definitions(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("groups"), list):
        raise ValueError("Invalid Factor copy groups file")
    ids = set()
    for group in data["groups"]:
        identifier = group.get("id")
        source = parse_codes(group.get("source", ""))
        targets = parse_codes(group.get("targets", []))
        if not identifier or identifier in ids or len(source) != 1 or not targets or source[0] in targets:
            raise ValueError("Each copy group needs a unique ID, one source SKU and different target SKUs")
        FactorCopyOptions.from_dict(group.get("options", {}))
        ids.add(identifier)
    return data["groups"]


def save_manual_group(path, name, source, targets, *, group_id=None, options=None):
    path = Path(path).resolve()
    groups = manual_group_definitions(path) if path.is_file() else []
    source_codes, targets = parse_codes(source), parse_codes(targets)
    if len(source_codes) != 1 or not targets or source_codes[0] in targets:
        raise ValueError("Enter one source SKU and at least one different target SKU")
    if group_id and not any(group["id"] == group_id for group in groups):
        raise ValueError("The edited Factor copy group no longer exists")
    definition = {"id": group_id or uuid4().hex, "name": str(name).strip() or source_codes[0],
                  "source": source_codes[0], "targets": targets, "options": asdict(options or FactorCopyOptions())}
    groups = [definition if group["id"] == group_id else group for group in groups] if group_id else groups + [definition]
    atomic_write_json(path, {"version": 1, "groups": groups})
    return definition["id"]


def delete_manual_group(path, group_id):
    groups = manual_group_definitions(path)
    if not any(group["id"] == group_id for group in groups):
        raise ValueError("The Factor copy group no longer exists")
    atomic_write_json(Path(path), {"version": 1, "groups": [group for group in groups if group["id"] != group_id]})


def set_manual_group_options(path, group_ids, options):
    """Apply field choices atomically to only the explicitly selected groups."""
    groups = manual_group_definitions(path)
    selected = set(group_ids)
    if not selected or not selected <= {group["id"] for group in groups}:
        raise ValueError("Select existing Factor copy groups")
    values = asdict(FactorCopyOptions.from_dict(asdict(options)))
    if not options.any_selected:
        raise ValueError("Select at least one field to copy")
    changed = 0
    for group in groups:
        if group["id"] in selected and asdict(FactorCopyOptions.from_dict(group.get("options", {}))) != values:
            group["options"] = dict(values)
            changed += 1
    if changed:
        atomic_write_json(Path(path), {"version": 1, "groups": groups})
    return changed


def load_copy_workbook(path):
    if Path(path).suffix.casefold() == ".json":
        return [OrbeaCopyGroup(item["id"], [OrbeaCopyRow(item["source"], "", True),
            *(OrbeaCopyRow(sku, "") for sku in item["targets"])], source_sku=item["source"])
            for item in manual_group_definitions(path)]
    groups = {}
    for row in load_workbook(path):
        group = groups.setdefault(row.group_key, OrbeaCopyGroup(row.group_key, []))
        group.rows.append(OrbeaCopyRow(row.sku, row.name, row.source))
    for group in groups.values():
        sources = [row for row in group.rows if row.source]
        if len(sources) > 1:
            group.error = group.workbook_error = "Multiple sources selected in the same Factor build group"
            group.status = "error"
            continue
        source = sources[0] if sources else group.rows[0]
        source.source = True
        group.source_sku = source.sku
        group.status = "pending" if group.targets else "no_targets"
    return list(groups.values())


def export_copy_results(state, destination):
    from openpyxl import Workbook
    from Utilities.ExportFiles import atomic_save_workbook
    book = Workbook()
    sheet = book.active
    sheet.title = "Factor copy results"
    sheet.append(("Source SKU", "Target SKU", "Product name", "Status", "Error", "Pimbo URL", "Checked at UTC"))
    results = {(item.ttcc, item.sku): item for item in state.results}
    for group in state.groups:
        for row in group.targets:
            item = results.get((group.ttcc, row.sku))
            sheet.append((group.source_sku, row.sku, item.title or row.title if item else row.title,
                item.status if item else group.status, item.error if item else group.error,
                item.product_url if item else "", item.checked_at if item else ""))
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    for column, width in zip("ABCDEFG", (22, 22, 100, 22, 80, 65, 28)):
        sheet.column_dimensions[column].width = width
    return atomic_save_workbook(book, destination)


class FactorModelCopyService(OrbeaModelCopyService):
    load_workbook = staticmethod(load_copy_workbook)
    template_type = FactorModelTemplate

    def __init__(self, driver, *, options=None, **kwargs):
        super().__init__(driver, **kwargs)
        self.options = options or FactorCopyOptions()
        self._expected_rows = None

    @classmethod
    def validate_template_fields(cls, template):
        if (any(field_key(name) in PROTECTED_SPECIFICATIONS for name in template.specifications)
                or any(field_key(name) == "spalva" for name in template.attributes)):
            raise ValueError("Saved Factor template contains protected colour/finish fields")
        options = FactorCopyOptions.from_dict(template.options)
        allowed_text = ({"name"} if options.names else set()) | ({"description"} if options.descriptions else set())
        allowed_locales = set(LOCALES if options.translations else ("lt",))
        if ((template.attributes and not options.attributes) or (template.specifications and not options.specifications)
                or (template.categories and not options.categories) or set(template.localized) - allowed_locales
                or any(set(values) - allowed_text for values in template.localized.values())):
            raise ValueError("Saved Factor template contains fields excluded by its copy choices")

    @staticmethod
    def checkpoint_path(workbook):
        path = Path(workbook).resolve()
        return path.parent / (path.stem + "_factor_copy") / "factor-copy-checkpoint.json"

    @staticmethod
    def _scope(groups):
        # Edited names/configurations invalidate snapshots as well as SKU edits.
        return [(group.ttcc, group.source_sku, [(row.sku, row.title) for row in group.rows]) for group in groups]

    def _resolve(self, sku):
        match, editor = super()._resolve(sku)
        editor.switch_locale("lt")
        # Verify the actual Pimbo title against this workbook before capturing
        # or modifying anything, even if a stale SKU now resolves elsewhere.
        if self._expected_rows is not None:
            expected = next((row for row in self._expected_rows if row.sku.upper() == sku.upper()), None)
            if expected is None or parse_name(editor.product_name()) != expected.parsed:
                raise ValueError(f"Pimbo name/configuration for {sku} differs from the Factor Excel mapping")
        elif not re.match(r"^Factor\s+\S", editor.product_name(), re.I):
            raise ValueError(f"Pimbo product {sku} does not have a Factor name")
        return match, editor

    def _configure(self, source):
        if not self.options.any_selected:
            raise ValueError("Select at least one field to copy")
        self._expected_rows = None if Path(source).suffix.casefold() == ".json" else load_workbook(source)

    @classmethod
    def load_checkpoint(cls, workbook, *, allow_scope_change=False):
        path = cls.checkpoint_path(workbook)
        data = json.loads(path.read_text(encoding="utf-8"))
        if (data.get("version") == 1 and data.get("workbook") == str(Path(workbook).resolve())
                and any(group.get("template") and "copy_version" not in group["template"] for group in data.get("groups", []))):
            if not allow_scope_change:
                raise ValueError("Factor copy fields changed. Read the source again.")
            groups = cls.load_workbook(workbook)
            previous = {group["ttcc"]: group for group in data["groups"]}
            for group in groups:
                old = previous.get(group.ttcc, {})
                if old.get("source_selected_in_app") and any(row.sku == old.get("source_sku") for row in group.rows):
                    cls._apply_source_choice(group, old["source_sku"])
            return OrbeaCopyRunResult(groups, [], path)
        state = super().load_checkpoint(workbook, allow_scope_change=allow_scope_change)
        definitions = {item["id"]: item for item in manual_group_definitions(workbook)} if Path(workbook).suffix.casefold() == ".json" else {}
        invalid = set()
        for group in state.groups:
            options = definitions.get(group.ttcc, {}).get("options")
            if group.template and (group.template.copy_version != 1 or
                    (options is not None and group.template.options != asdict(FactorCopyOptions.from_dict(options)))):
                if not allow_scope_change:
                    raise ValueError("Factor copy choices changed. Read the source again.")
                group.template, group.status, group.error = None, "pending", ""
                invalid.add(group.ttcc)
        state.results = [result for result in state.results if result.ttcc not in invalid]
        return state

    def capture_templates(self, workbook, *, selected_ttcc=None, progress=None, log=None, cancellation=None, item_finished=None):
        self._configure(workbook)
        path = self.checkpoint_path(workbook)
        state = self.load_checkpoint(workbook, allow_scope_change=True) if path.is_file() else OrbeaCopyRunResult(self.load_workbook(workbook), [], path)
        selected = set(selected_ttcc) if selected_ttcc is not None else {group.ttcc for group in state.groups}
        self.prepare_upload_batch((None, None), progress=log)
        for group in state.groups:
            if self._stop(cancellation):
                break
            if group.ttcc not in selected or group.workbook_error or not group.source_sku or not group.targets:
                continue
            match, editor = None, None
            old_template = group.template
            try:
                if progress:
                    progress(f"Reading Factor source {group.source_sku}")
                match, editor = self._resolve(group.source_sku)
                version, title = editor.current_version(), editor.product_name()
                categories = editor.selected_categories() if self.options.categories else []
                attributes = {name: values for name, values in editor.read_attribute_values().items()
                              if field_key(name) != "spalva"} if self.options.attributes else {}
                specs = {name: value for name, value in editor.read_specification_values().items()
                         if field_key(name) not in PROTECTED_SPECIFICATIONS} if self.options.specifications else {}
                localized = {}
                if self.options.names or self.options.descriptions:
                    for locale in LOCALES if self.options.translations else ("lt",):
                        editor.switch_locale(locale)
                        fields = {}
                        if self.options.names:
                            fields["name"] = editor.product_name()
                        if self.options.descriptions:
                            fields["description"] = editor.description_html(require_content=locale == "lt")
                        localized[locale] = fields
                editor.switch_locale("lt")
                description = localized.get("lt", {}).get("description", "")
                if self.options.descriptions and not re.sub(r"<[^>]+>", "", html.unescape(description)).strip():
                    raise PimAutomationError("Source LT description is empty")
                if self.options.categories and not categories:
                    raise PimAutomationError("Source has no selected categories")
                if editor.product_id != match.pimbo_product_id or version is None or editor.current_version() != version:
                    raise PimAutomationError("Source identity/version changed while reading")
                group.template = FactorModelTemplate(group.ttcc, group.source_sku, editor.product_id,
                    match.pimbo_product_url, version, "Factor", "", title, categories, attributes, specs, description,
                    options=asdict(self.options), localized=localized, copy_version=1)
                group.source_product_id, group.status, group.error = editor.product_id, "ready", ""
                if log:
                    log(f"{group.source_sku}: copy choices {json.dumps(asdict(self.options))}")
                    if self.options.categories:
                        log(f"{group.source_sku}: categories: " + "; ".join(item["label"] for item in categories))
                self._leave_read_only_product(editor, match.pimbo_product_id)
                if not old_template or old_template.fingerprint != group.template.fingerprint:
                    state.results = [item for item in state.results if item.ttcc != group.ttcc]
            except Exception as error:
                group.template, group.status, group.error = None, "error", str(error)
                state.results = [item for item in state.results if item.ttcc != group.ttcc]
                if log:
                    log(f"{group.source_sku}: {error}")
                try:
                    if editor is not None:
                        self._leave_read_only_product(editor, match.pimbo_product_id)
                    elif self._unverified_product_open():
                        raise PimAutomationError("Cannot leave an unverified source product")
                except Exception as recovery:
                    state.error = f"{error}; recovery: {recovery}"
            self._write(path, workbook, state.groups, state.results)
            if item_finished:
                item_finished(group)
            if state.error:
                break
        state.cancelled = self._stop(cancellation)
        self._write(path, workbook, state.groups, state.results)
        return state

    def _snapshot(self, editor):
        locales = (LOCALES if self.options.translations else ("lt",)) if self.options.names or self.options.descriptions else ()
        localized = {locale: editor.localized_copy_snapshot(locale) for locale in locales}
        editor.switch_locale("lt")
        return {"localized": localized, "categories": editor.selected_categories() if self.options.categories else [],
                "attributes": editor.read_attribute_values() if self.options.attributes else {},
                "specifications": editor.read_specification_values() if self.options.specifications else {}}

    def _expected(self, before, template):
        from copy import deepcopy
        expected = deepcopy(before)
        if self.options.categories:
            expected["categories"] = template.categories
        if self.options.attributes:
            expected["attributes"].update(template.attributes)
        if self.options.specifications:
            expected["specifications"].update(template.specifications)
        for locale, values in template.localized.items():
            for key, value in values.items():
                # Missing source translations do not erase a target's text.
                if value or locale == "lt":
                    expected["localized"][locale][key] = value
        return expected

    def _verify(self, editor, expected):
        actual = self._snapshot(editor)
        for locale in expected["localized"]:
            value, wanted = actual["localized"][locale], expected["localized"][locale]
            if value.get("name") != wanted.get("name") or editor.normalize_description_html(value.get("description")) != editor.normalize_description_html(wanted.get("description")):
                raise PimAutomationError(f"{locale.upper()} selected/preserved product text did not persist")
        if not choices_match(actual["categories"], expected["categories"], categories=True):
            raise PimAutomationError("Selected/preserved categories did not persist")
        if actual["attributes"] != expected["attributes"]:
            raise PimAutomationError("Selected/preserved attributes did not persist; Spalva must remain unchanged")
        if actual["specifications"] != expected["specifications"]:
            raise PimAutomationError("Selected/preserved specifications did not persist; Spalva and Lako užbaigimas must remain unchanged")

    def run(self, workbook, *, selected_ttcc=None, retry_failed=False, progress=None, log=None, cancellation=None, item_finished=None):
        self._configure(workbook)
        state = self.load_checkpoint(workbook)
        selected = set(selected_ttcc) if selected_ttcc is not None else {group.ttcc for group in state.groups}
        for group in state.groups:
            if group.ttcc in selected and group.template and group.template.options != asdict(self.options):
                raise ValueError("Factor copy choices changed. Read the source again.")
        self.prepare_upload_batch((None, None), progress=log)
        sources = {group.template.product_id for group in state.groups if group.template}
        sources.update(group.source_product_id for group in state.groups if group.source_product_id)
        source_skus = {group.source_sku for group in state.groups}
        seen = {item.product_id for item in state.results if item.status == "saved"}
        for group in state.groups:
            if self._stop(cancellation):
                break
            template = group.template
            if group.ttcc not in selected or not template or group.status != "ready":
                continue
            previous = {item.sku: item for item in state.results if item.ttcc == group.ttcc}
            pending = [row for row in group.targets
                if not (previous.get(row.sku) and previous[row.sku].status in {"saved", "duplicate", "source_product"})
                and (not retry_failed or (previous.get(row.sku) and previous[row.sku].status == "failed"))]
            if not pending:
                continue
            match, source = None, None
            try:
                match, source = self._resolve(group.source_sku)
                if source.product_id != template.product_id or source.current_version() != template.version:
                    raise PimAutomationError("Source changed. Read the source again before copying.")
                self._leave_read_only_product(source, match.pimbo_product_id)
            except Exception as error:
                group.status, group.error = "source_changed", str(error)
                try:
                    if source is not None:
                        self._leave_read_only_product(source, match.pimbo_product_id)
                    elif self._unverified_product_open():
                        raise PimAutomationError("Cannot leave an unverified source product")
                except Exception as recovery:
                    state.error = f"{error}; recovery: {recovery}"
                self._write(state.checkpoint_path, workbook, state.groups, state.results)
                if state.error:
                    break
                continue
            for row in pending:
                if self._stop(cancellation):
                    break
                result = OrbeaModelCopyResult(group.ttcc, group.source_sku, row.sku, "failed",
                    template_fingerprint=template.fingerprint, source_product_id=template.product_id, source_version=template.version)
                timer = _CopyTimer()
                stage, match = "resolve", None
                try:
                    if progress:
                        progress(f"Copying Factor {row.sku} from {group.source_sku}")
                    match, editor = self._resolve(row.sku)
                    result.product_id, result.product_url = editor.product_id, match.pimbo_product_url
                    if row.sku in source_skus or editor.product_id in sources or editor.product_id in seen:
                        result.status = "source_product" if row.sku in source_skus or editor.product_id in sources else "duplicate"
                        self._leave_read_only_product(editor, editor.product_id)
                    else:
                        seen.add(editor.product_id)
                        stage = timer.step("draft")
                        base = replace(editor.begin("", capture_content=False), product_code=row.sku)
                        if base.status == PimPreparationStatus.BLOCKED_NON_DRAFT:
                            raise PimAutomationError(base.error or "Target is not Draft")
                        before = self._snapshot(editor)
                        expected = self._expected(before, template)
                        stage = timer.step("categories")
                        if self.options.categories:
                            editor.set_categories(template.categories)
                        stage = timer.step("attributes")
                        changed_attributes = {name: values for name, values in template.attributes.items()
                                              if before["attributes"].get(name) != values}
                        if changed_attributes:
                            editor.set_attributes(changed_attributes)
                        stage = timer.step("specifications")
                        changed_specs = {name: value for name, value in template.specifications.items()
                                         if before["specifications"].get(name) != value}
                        written_specs = editor.set_specifications(changed_specs, overwrite=True) if changed_specs else {}
                        for name in changed_specs:
                            if written_specs.get(name) is None:
                                raise PimAutomationError(f"Specification {name!r} was not found")
                        stage = timer.step("text")
                        for locale, values in template.localized.items():
                            editor.switch_locale(locale)
                            if "name" in values and values["name"]:
                                editor.set_product_name(values["name"])
                            if "description" in values and (values["description"] or locale == "lt"):
                                editor.set_description_html(values["description"])
                        editor.switch_locale("lt")
                        stage = timer.step("verify_form")
                        self._verify(editor, expected)
                        result.title = editor.product_name()
                        stage = timer.step("save")
                        if editor.is_dirty():
                            prepared = editor.finish(base, changed_fields=("factor_copy",), ai_steps=())
                            saved = editor.save_and_verify(prepared)
                            if saved.status != PimPreparationStatus.SAVED_AUTOMATICALLY:
                                raise PimAutomationError(saved.error or "Save verification failed")
                        stage = timer.step("verify")
                        self.pimbo_driver.get(result.product_url)
                        editor = self.editor_factory(self.pimbo_driver)
                        editor.wait_ready()
                        if editor.product_id != result.product_id:
                            raise PimAutomationError("Product identity changed during read-back")
                        self._verify(editor, expected)
                        result.status = "saved"
                        timer.step("return_to_products")
                        self.pimbo_driver.get(PIMBO_PRODUCTS_URL)
                except Exception as error:
                    result.failed_stage, result.error = stage, str(error)
                    timer.step("recovery")
                    try:
                        if match:
                            if not self.recover_after_failed_upload(match, progress=log):
                                raise PimAutomationError("Cannot safely leave the failed target")
                        elif self._unverified_product_open():
                            raise PimAutomationError("Cannot leave an unverified target product")
                    except Exception as recovery:
                        state.error = f"{error}; recovery: {recovery}"
                state.results = [item for item in state.results if (item.ttcc, item.sku) != (group.ttcc, row.sku)] + [result]
                self._write(state.checkpoint_path, workbook, state.groups, state.results)
                if item_finished:
                    item_finished(result)
                _record_copy_timing(state.checkpoint_path, result, timer, log, options=self.options)
                if state.error:
                    break
            if state.error:
                break
        state.cancelled = self._stop(cancellation)
        self._write(state.checkpoint_path, workbook, state.groups, state.results)
        return state
