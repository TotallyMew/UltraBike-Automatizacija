"""KROSS data models, workflow options, and SKU/target parsing helpers."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar, Iterable

from Managers.PimboProductEditor import PimPreparationResult, PimPreparationStatus
from tools.pimbo_automation.constants import (
    IMAGE_SUFFIXES,
    PIMBO_PRODUCTS_URL,
    PRODUCT_PHOTO_UPLOAD_BATCH_PAUSE_SECONDS,
    PRODUCT_PHOTO_UPLOAD_BATCH_SIZE,
)
from tools.pimbo_automation.workflow import SupplierWorkflowOptions

KROSS_HOME_URL = "https://kross.pl/"
KROSS_METADATA_NAME = "kross-product.json"
KROSS_DESCRIPTION_NAME = "description.html"
KROSS_SPECIFICATIONS_NAME = "specifications.txt"
MIN_KROSS_PRODUCT_PHOTO_LONG_EDGE = 400


def _clean(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").replace("\xa0", " ")).strip()


def normalize_sku(value: str) -> str:
    """Normalize presentation text while retaining punctuation used in Pimbo SKUs."""

    return re.sub(r"[^A-Za-z0-9._()/-]", "", str(value or "").upper())


def is_kross_variant_sku(value: str) -> bool:
    """Return whether a value has the shape of a real KROSS variant code."""

    return bool(re.fullmatch(r"KR[A-Z0-9]{12,28}", normalize_sku(value)))


def unique_skus(values: Iterable[str]) -> tuple[str, ...]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        sku = normalize_sku(value)
        if sku and sku not in seen:
            seen.add(sku)
            result.append(sku)
    return tuple(result)


@dataclass(frozen=True)
class KrossMatch:
    sku: str
    status: str
    pimbo_product_id: str = ""
    pimbo_product_name: str = ""
    pimbo_product_url: str = ""
    kross_product_name: str = ""
    kross_url: str = ""
    note: str = ""
    variant_skus: tuple[str, ...] = ()
    local_folder: str = ""

    @property
    def ready(self) -> bool:
        if self.status not in {
            "found",
            "collected",
            "collected_with_warnings",
            "local_ready",
        }:
            return False
        return bool(
            self.sku
            and (self.local_folder or (self.pimbo_product_url and self.kross_url))
        )


@dataclass(frozen=True)
class KrossDiscoveryResult:
    matches: tuple[KrossMatch, ...]

    @property
    def found(self) -> int:
        return sum(item.ready for item in self.matches)


@dataclass(frozen=True)
class KrossProductData:
    url: str
    name: str
    description_html: str
    specification_text: str
    image_urls: tuple[str, ...]
    variant_skus: tuple[str, ...] = ()


@dataclass(frozen=True)
class KrossCollectionTarget:
    """One manually supplied SKU, URL, or explicit SKU/URL pair."""

    sku: str = ""
    url: str = ""

    @property
    def label(self) -> str:
        return self.sku or self.url


def parse_collection_targets(
    values: Iterable[str | KrossCollectionTarget],
) -> tuple[KrossCollectionTarget, ...]:
    """Parse pasted SKUs, KROSS URLs, and ``SKU | URL`` pairs."""

    targets: list[KrossCollectionTarget] = []
    seen: set[tuple[str, str]] = set()
    for value in values:
        if isinstance(value, KrossCollectionTarget):
            candidates = (value,)
        else:
            text = str(value or "").strip()
            if not text:
                continue
            urls = re.findall(r"https?://[^\s|,;]+", text, flags=re.IGNORECASE)
            remainder = re.sub(r"https?://[^\s|,;]+", " ", text, flags=re.IGNORECASE)
            skus = unique_skus(re.split(r"[\s|,;]+", remainder))
            if urls:
                candidates_list = [
                    KrossCollectionTarget(skus[0] if skus else "", urls[0])
                ]
                candidates_list.extend(
                    KrossCollectionTarget(sku=sku) for sku in skus[1:]
                )
                candidates_list.extend(
                    KrossCollectionTarget(url=url) for url in urls[1:]
                )
                candidates = tuple(candidates_list)
            else:
                candidates = tuple(KrossCollectionTarget(sku=sku) for sku in skus)
        for candidate in candidates:
            normalized = KrossCollectionTarget(
                normalize_sku(candidate.sku), str(candidate.url or "").strip()
            )
            key = (normalized.sku, normalized.url.casefold())
            if (normalized.sku or normalized.url) and key not in seen:
                seen.add(key)
                targets.append(normalized)
    return tuple(targets)


@dataclass(frozen=True)
class KrossPimboProduct:
    product_id: str
    product_name: str
    product_url: str
    visible_code: str
    variant_skus: tuple[str, ...]
    error: str = ""


@dataclass(frozen=True)
class KrossCollectionOptions:
    """KROSS data that should be saved locally during the collection pass."""

    STAGES: ClassVar[tuple[str, ...]] = (
        "product_photos",
        "dimensions",
        "description_source",
        "specifications_source",
    )

    product_photos: bool = True
    dimensions: bool = True
    description_source: bool = True
    specifications_source: bool = True

    @property
    def any_selected(self) -> bool:
        return any(getattr(self, name) for name in self.STAGES)

    @classmethod
    def only(cls, *stages: str) -> "KrossCollectionOptions":
        unknown = set(stages) - set(cls.STAGES)
        if unknown:
            raise ValueError(
                f"Unknown KROSS collection stage(s): {', '.join(sorted(unknown))}"
            )
        selected = set(stages)
        return cls(**{name: name in selected for name in cls.STAGES})


@dataclass(frozen=True)
class KrossWorkflowOptions(SupplierWorkflowOptions):
    """Independently selectable stages for one KROSS → PIMBO run."""

    @classmethod
    def only(cls, *stages: str) -> "KrossWorkflowOptions":
        unknown = set(stages) - set(cls.STAGES)
        if unknown:
            raise ValueError(
                f"Unknown KROSS workflow stage(s): {', '.join(sorted(unknown))}"
            )
        selected = set(stages)
        return cls(**{name: name in selected for name in cls.STAGES})


@dataclass(frozen=True)
class KrossUploadResult:
    match: KrossMatch
    preparation: PimPreparationResult
    downloaded_images: tuple[Path, ...] = ()
    product: KrossProductData | None = None
    dimensions_image: Path | None = None
    size_chart_image: Path | None = None
    options: KrossWorkflowOptions = field(default_factory=KrossWorkflowOptions)
    completed_stages: tuple[str, ...] = ()

    @property
    def succeeded(self) -> bool:
        return self.preparation.status in {
            PimPreparationStatus.NO_CHANGES,
            PimPreparationStatus.READY_FOR_REVIEW,
            PimPreparationStatus.SAVED_AUTOMATICALLY,
        }
