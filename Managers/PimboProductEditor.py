"""Current OmnioPIM product editor automation.

Backwards-compatible re-export facade over ``Managers.pimbo_editor``.
"""

from __future__ import annotations

from Managers.PimboChoices import PimboChoiceMixin
from Managers.PimboContentInspection import PimboContentInspectionMixin
from Managers.pimbo_editor import (
    DESCRIPTION_EXPORT_JS,
    PIMBO_LOGIN_URL,
    PIMBO_PRODUCTS_URL,
    STATUS_CONTROL_JS,
    PimAiStepResult,
    PimAutomationError,
    PimNonDraftError,
    PimPreparationResult,
    PimPreparationStatus,
    PimboProductEditor,
    _clean,
    _is_lithuanian_copy,
    _strip_html,
)

__all__ = [
    "DESCRIPTION_EXPORT_JS",
    "PIMBO_LOGIN_URL",
    "PIMBO_PRODUCTS_URL",
    "STATUS_CONTROL_JS",
    "PimAiStepResult",
    "PimAutomationError",
    "PimNonDraftError",
    "PimPreparationResult",
    "PimPreparationStatus",
    "PimboChoiceMixin",
    "PimboContentInspectionMixin",
    "PimboProductEditor",
    "_clean",
    "_is_lithuanian_copy",
    "_strip_html",
]
