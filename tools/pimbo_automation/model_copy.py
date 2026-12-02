"""Shared checkpointed model-copy primitives used by Orbea and Factor workflows."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any

from Managers.PimboProductEditor import PimAutomationError, PimboProductEditor
from .checkpoint import atomic_write_json, utc_now
from .constants import PIMBO_PRODUCTS_URL
from .pimbo_client import SupplierPimboClient
from .workflow import SupplierUploadWorkflow


@dataclass
class CopyRow:
    sku: str
    title: str
    source: bool = False


@dataclass
class ModelTemplate:
    ttcc: str
    source_sku: str
    product_id: str
    product_url: str
    version: int
    model: str
    suffix: str
    title: str
    categories: list[dict]
    attributes: dict[str, list[str]]
    specifications: dict[str, str]
    description_html: str

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256(
            json.dumps(asdict(self), sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest()


@dataclass
class CopyGroup:
    ttcc: str
    rows: list[CopyRow]
    source_sku: str = ""
    status: str = "pending"
    error: str = ""
    template: ModelTemplate | None = None
    source_product_id: str = ""
    source_selected_in_app: bool = False
    workbook_error: str = ""

    @property
    def targets(self) -> list[CopyRow]:
        return [row for row in self.rows if row.sku != self.source_sku]

    @property
    def has_multiple_bikes(self) -> bool:
        return len({row.sku for row in self.rows}) > 1


@dataclass
class ModelCopyResult:
    ttcc: str
    source_sku: str
    sku: str
    status: str
    product_id: str = ""
    product_url: str = ""
    title: str = ""
    failed_stage: str = ""
    error: str = ""
    template_fingerprint: str = ""
    checked_at: str = field(default_factory=utc_now)
    source_product_id: str = ""
    source_version: int | None = None
    colour_name: str = ""
    colour_attribute: list[str] = field(default_factory=list)
    colour_mapping_fingerprint: str = ""


@dataclass
class CopyRunResult:
    groups: list[CopyGroup]
    results: list[ModelCopyResult]
    checkpoint_path: Path
    cancelled: bool = False
    error: str = ""


class BaseModelCopyService(SupplierUploadWorkflow):
    """Base checkpointed model-copy workflow shared across brands."""

    template_type: type[ModelTemplate] = ModelTemplate
    load_workbook: Any = None

    def __init__(
        self,
        driver,
        *,
        editor_factory=PimboProductEditor,
        pimbo_client_factory=SupplierPimboClient,
    ):
        self.pimbo_driver = driver
        self.editor_factory = editor_factory
        self.pimbo_client_factory = pimbo_client_factory
        self._stopped = False
        self._parallel_checkpoint = None
        self._parallel_scope: set[str] = set()

    def configure_parallel(self, checkpoint, scope):
        self._parallel_checkpoint = checkpoint
        self._parallel_scope = set(scope)

    def _read_state(self, workbook):
        return (
            self._parallel_checkpoint.snapshot()
            if self._parallel_checkpoint is not None
            else self.load_checkpoint(workbook)
        )

    def _persist_state(self, path, workbook, groups, results):
        if self._parallel_checkpoint is not None:
            self._parallel_checkpoint.persist(self._parallel_scope, groups, results)
        else:
            self._write(path, workbook, groups, results)

    def cancel(self):
        self._stopped = True

    def _stop(self, cancellation):
        return self._stopped or bool(cancellation and cancellation.is_cancelled())

    @classmethod
    def validate_template_fields(cls, template):
        pass

    def _resolve(self, sku):
        match = self.pimbo_client_factory(self.pimbo_driver).find_by_variant_sku(sku)
        if match.status != "pimbo_found" or not match.pimbo_product_id:
            raise PimAutomationError(match.note or f"Pimbo variant {sku} was not found")
        editor = self.editor_factory(self.pimbo_driver)
        editor.wait_ready()
        if editor.product_id != match.pimbo_product_id:
            raise PimAutomationError("Resolved Pimbo product identity changed")
        return match, editor

    def _leave_read_only_product(self, editor, product_id):
        # Sources and duplicate targets are only inspected. Discard editor
        # defaults only while the verified product is still open.
        if editor.product_id != product_id:
            raise PimAutomationError(
                "Inspected product identity changed; browser recovery is unsafe"
            )
        self.pimbo_driver.get(PIMBO_PRODUCTS_URL)

    def _unverified_product_open(self):
        return bool(
            self._pimbo_product_id(getattr(self.pimbo_driver, "current_url", ""))
        )

    @staticmethod
    def _scope(groups):
        return [
            (group.ttcc, group.source_sku, [row.sku for row in group.rows])
            for group in groups
        ]

    @classmethod
    def _write(cls, path, workbook, groups, results):
        atomic_write_json(
            path,
            {
                "version": 1,
                "workbook": str(Path(workbook).resolve()),
                "groups": [asdict(group) for group in groups],
                "results": [asdict(result) for result in results],
                "updated_at": utc_now(),
            },
        )

    @classmethod
    def load_checkpoint(cls, workbook, *, allow_scope_change=False):
        path = cls.checkpoint_path(workbook)
        data = json.loads(path.read_text(encoding="utf-8"))
        if (
            not isinstance(data, dict)
            or data.get("version") != 1
            or data.get("workbook") != str(Path(workbook).resolve())
            or not isinstance(data.get("groups"), list)
        ):
            raise ValueError("Model-copy checkpoint belongs to another workbook or version")
        groups = []
        for value in data["groups"]:
            value = dict(value)
            value["rows"] = [CopyRow(**row) for row in value["rows"]]
            value["template"] = (
                cls.template_type(**value["template"]) if value.get("template") else None
            )
            groups.append(CopyGroup(**value))
        for group in groups:
            template = group.template
            if template and (
                template.ttcc != group.ttcc
                or template.source_sku != group.source_sku
                or not template.product_id
                or not isinstance(template.version, int)
                or template.version < 0
            ):
                raise ValueError("Invalid saved model template")
            if template:
                cls.validate_template_fields(template)
        results = [ModelCopyResult(**item) for item in data.get("results", [])]
        allowed = {
            (group.ttcc, group.source_sku, row.sku)
            for group in groups
            for row in group.targets
        }
        if any((item.ttcc, item.source_sku, item.sku) not in allowed for item in results):
            raise ValueError("Checkpoint results are outside the Excel scope")
        fingerprints = {
            group.ttcc: group.template.fingerprint for group in groups if group.template
        }
        if any(item.template_fingerprint != fingerprints.get(item.ttcc) for item in results):
            raise ValueError("Checkpoint result belongs to another source snapshot")
        current = cls.load_workbook(workbook)
        previous = {group.ttcc: group for group in groups}
        for group in current:
            old = previous.get(group.ttcc)
            if (
                old
                and old.source_selected_in_app
                and not group.workbook_error
                and (not old.source_sku or any(row.sku == old.source_sku for row in group.rows))
            ):
                cls._apply_source_choice(group, old.source_sku)
            elif (
                old
                and not old.source_sku
                and not old.source_selected_in_app
                and old.status in {"unmarked", "no_targets"}
                and not old.template
                and not old.workbook_error
                and not group.workbook_error
                and [row.sku for row in old.rows] == [row.sku for row in group.rows]
            ):
                # Older checkpoints had no default. Adopt the first bike without
                # treating it as an explicit app choice or changing workbook marks.
                old.source_sku = group.source_sku
                for row in old.rows:
                    row.source = row.sku == old.source_sku
                old.status, old.error = group.status, group.error
        invalid_templates = {group.ttcc for group in groups if group.template}
        changed = (
            cls._scope(groups) != cls._scope(current)
            or any(
                group.workbook_error and group.ttcc in invalid_templates
                for group in current
            )
            or any(
                group.ttcc in previous
                and group.workbook_error != previous[group.ttcc].workbook_error
                for group in current
            )
        )
        if changed:
            if not allow_scope_change:
                raise ValueError("Excel sources or target rows changed. Read sources again.")
            # Keep only snapshots whose full source/target scope is unchanged.
            # New or changed groups must be read again before they can be copied.
            groups = [
                previous[group.ttcc]
                if group.ttcc in previous
                and not group.workbook_error
                and cls._scope([group]) == cls._scope([previous[group.ttcc]])
                else group
                for group in current
            ]
            valid = {
                group.ttcc: group.template.fingerprint
                for group in groups
                if group.template
            }
            results = [
                item for item in results if valid.get(item.ttcc) == item.template_fingerprint
            ]
        return CopyRunResult(groups, results, path)

    @staticmethod
    def _apply_source_choice(group, sku):
        if group.workbook_error:
            raise ValueError(group.workbook_error)
        if sku and not any(row.sku == sku for row in group.rows):
            raise ValueError(f"Source {sku} is not in TTCC group {group.ttcc}")
        group.source_sku = sku
        for row in group.rows:
            row.source = row.sku == sku
        group.source_selected_in_app = True
        group.template, group.source_product_id, group.error = None, "", ""
        group.status = (
            "unmarked" if not sku else "no_targets" if not group.targets else "pending"
        )

    @classmethod
    def select_source(cls, workbook, ttcc, sku, *, state=None):
        path = cls.checkpoint_path(workbook)
        if state is None:
            state = (
                cls.load_checkpoint(workbook, allow_scope_change=True)
                if path.is_file()
                else CopyRunResult(cls.load_workbook(workbook), [], path)
            )
        elif Path(state.checkpoint_path).resolve() != path:
            raise ValueError("Source choices belong to another workbook")
        group = next((group for group in state.groups if group.ttcc == ttcc), None)
        if group is None:
            raise ValueError(f"TTCC group {ttcc} is not in this workbook")
        if group.source_sku != sku or not group.source_selected_in_app:
            # Commit a replacement only after the atomic write succeeds. The UI
            # may reuse a verified snapshot while workbook/checkpoint stamps match.
            group = replace(group, rows=[replace(row) for row in group.rows])
            cls._apply_source_choice(group, sku)
            state = replace(
                state,
                groups=[
                    group if item.ttcc == ttcc else item for item in state.groups
                ],
                results=[item for item in state.results if item.ttcc != ttcc],
                cancelled=False,
                error="",
            )
        cls._write(path, workbook, state.groups, state.results)
        return state
