"""Shared specification plan and frame-size sorting helpers."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from typing import Any, Iterable


def _clean(value: Any) -> str:
    return re.sub(
        r"\s+", " ", html.unescape(str(value or "")).replace("\xa0", " ")
    ).strip()


@dataclass(frozen=True)
class SpecificationPlan:
    """Direct pre-fill fields plus the component source passed to MagicAI."""

    values: tuple[tuple[str, str], ...]
    magic_ai_source: str


_SIZE_ORDER = {
    "XXXS": 0,
    "3XS": 0,
    "XXS": 1,
    "2XS": 1,
    "XS": 2,
    "S": 3,
    "M": 4,
    "L": 5,
    "XL": 6,
    "XXL": 7,
    "2XL": 7,
    "XXXL": 8,
    "3XL": 8,
    "4XL": 9,
    "5XL": 10,
}


def sort_frame_sizes(values: Iterable[str]) -> tuple[str, ...]:
    """Deduplicate and sort frame sizes from XXXS through XXXL, then numbers."""

    unique: dict[str, str] = {}
    for value in values:
        size = _clean(value)
        if size:
            unique.setdefault(size.casefold(), size)

    def key(size: str) -> tuple[int, float, str]:
        upper = size.upper()
        if upper in _SIZE_ORDER:
            return 0, float(_SIZE_ORDER[upper]), ""
        numeric = re.fullmatch(r"(\d+(?:[.,]\d+)?)\s*(?:CM|\"|″)?", upper)
        if numeric:
            return 1, float(numeric.group(1).replace(",", ".")), ""
        return 2, 0.0, size.casefold()

    return tuple(sorted(unique.values(), key=key))
