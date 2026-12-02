"""Models, constants, exceptions, and text helpers for PIMBO product editing."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Any


PIMBO_PRODUCTS_URL = "https://pim.bo.ultrabike.lt/dashboard/products"
PIMBO_LOGIN_URL = "https://pim.bo.ultrabike.lt/dashboard/login"

DESCRIPTION_EXPORT_JS = r"""
// PIMBO_DESCRIPTION_EXPORT: compare saved HTML, never the iframe's editing DOM.
const frame = arguments[0];
if (!frame?.isConnected || !frame.contentDocument) return null;
const candidates = new Set();
for (const manager of [window.hugerte, window.tinymce]) {
    if (typeof manager?.get !== 'function') continue;
    for (const editor of manager.get()) candidates.add(editor);
}
const matching = [...candidates].filter(editor => {
    try {
        return editor.initialized && !editor.removed &&
            typeof editor.getDoc === 'function' && editor.getDoc() === frame.contentDocument;
    } catch (_) {
        return false;
    }
});
if (matching.length !== 1) return null;
const editor = matching[0];
const body = editor.getBody();
if (body?.getAttribute('contenteditable') !== 'true') return null;
return {html: editor.getContent({format: 'html'})};
"""

STATUS_CONTROL_JS = r"""
const main = arguments[0];
const visible = node => !!(node && node.getClientRects().length);
const clean = value => (value || '').replace(/\s+/g, ' ').replace(/\s*\*\s*$/, '').trim();
const labels = [...main.querySelectorAll('label,[data-field-label]')]
  .filter(node => visible(node) && clean(node.textContent).toLowerCase() === 'status');
if (labels.length !== 1) return null;
for (let node = labels[0].parentElement, depth=0; node && depth<6; node=node.parentElement, depth++) {
  const fields = [...node.querySelectorAll('label,[data-field-label]')].filter(visible);
  if (fields.length > 1) return null;
  const controls = [...node.querySelectorAll('button[role="combobox"],select')].filter(visible);
  if (controls.length === 1) return controls[0];
  if (controls.length > 1) return null;
}
return null;
"""


class PimPreparationStatus(str, Enum):
    READY_FOR_REVIEW = "ready_for_review"
    NO_CHANGES = "no_changes"
    SAVED_MANUALLY = "saved_manually"
    SAVED_AUTOMATICALLY = "saved_automatically"
    BLOCKED_NON_DRAFT = "blocked_non_draft"
    DISCARDED = "discarded"
    FAILED = "failed"


@dataclass(frozen=True)
class PimAiStepResult:
    step: str
    success: bool
    changed: bool = False
    attempts: int = 1
    detail: str = ""


@dataclass(frozen=True)
class PimPreparationResult:
    product_code: str
    product_id: str = ""
    initial_version: int | None = None
    initial_fields: dict[str, Any] = field(default_factory=dict)
    status: PimPreparationStatus = PimPreparationStatus.FAILED
    changed_fields: tuple[str, ...] = ()
    ai_steps: tuple[PimAiStepResult, ...] = ()
    warnings: tuple[str, ...] = ()
    final_url: str = ""
    failed_stage: str = ""
    error: str = ""
    history_id: int | None = None
    photo_upload: dict[str, Any] = field(default_factory=dict)
    description_diff: dict[str, str] = field(default_factory=dict)

    @property
    def ready_for_review(self) -> bool:
        return self.status == PimPreparationStatus.READY_FOR_REVIEW

    def with_status(
        self,
        status: PimPreparationStatus,
        *,
        error: str | None = None,
    ) -> "PimPreparationResult":
        return replace(self, status=status, error=self.error if error is None else error)

    def to_dict(self) -> dict[str, Any]:
        return {
            "product_code": self.product_code,
            "product_id": self.product_id,
            "initial_version": self.initial_version,
            "initial_fields": dict(self.initial_fields),
            "status": self.status.value,
            "changed_fields": list(self.changed_fields),
            "ai_steps": [
                {
                    "step": item.step,
                    "success": item.success,
                    "changed": item.changed,
                    "attempts": item.attempts,
                    "detail": item.detail,
                }
                for item in self.ai_steps
            ],
            "warnings": list(self.warnings),
            "final_url": self.final_url,
            "failed_stage": self.failed_stage,
            "error": self.error,
            "history_id": self.history_id,
            "photo_upload": dict(self.photo_upload),
            "description_diff": dict(self.description_diff),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PimPreparationResult":
        return cls(
            product_code=str(data.get("product_code") or ""),
            product_id=str(data.get("product_id") or ""),
            initial_version=data.get("initial_version"),
            initial_fields=dict(data.get("initial_fields") or {}),
            status=PimPreparationStatus(
                data.get("status") or PimPreparationStatus.FAILED.value
            ),
            changed_fields=tuple(data.get("changed_fields") or ()),
            ai_steps=tuple(
                PimAiStepResult(
                    step=str(item.get("step") or ""),
                    success=item.get("success") is True,
                    changed=item.get("changed") is True,
                    attempts=int(item.get("attempts") or 0),
                    detail=str(item.get("detail") or ""),
                )
                for item in data.get("ai_steps") or ()
            ),
            warnings=tuple(data.get("warnings") or ()),
            final_url=str(data.get("final_url") or ""),
            failed_stage=str(data.get("failed_stage") or ""),
            error=str(data.get("error") or ""),
            history_id=data.get("history_id"),
            photo_upload=dict(data.get("photo_upload") or {}),
            description_diff=dict(data.get("description_diff") or {}),
        )


class PimAutomationError(RuntimeError):
    """A current PIMBO editor operation could not be completed safely."""


class PimNonDraftError(PimAutomationError):
    def __init__(self, status: str):
        self.status = status
        super().__init__(f"Product status is {status!r}; automation is allowed only for Draft")


def _clean(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").replace("\u00a0", " ")).strip()


def _strip_html(value: str) -> str:
    return _clean(html.unescape(re.sub(r"<[^>]+>", " ", value or "")))


def _is_lithuanian_copy(value: str) -> bool:
    """Conservative language guard for generated long-form LT descriptions."""

    text = f" {_strip_html(value).casefold()} "
    if len(text) < 60:
        return False
    markers = (
        " ir ", " su ", " yra ", " bei ", " kad ", " skirt", " užtikrin",
        " dvira", " rėm", " važ", "ė", "ų", "š", "ž",
    )
    rejected = (
        "prašau pateikti",
        "pateikite produkto duomenis",
        "turimus produkto duomenis",
        "negaliu sugeneruoti",
        "neturiu produkto duomenų",
    )
    return (
        sum(marker in text for marker in markers) >= 3
        and not any(marker in text for marker in rejected)
    )
