from __future__ import annotations

import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Mapping


@dataclass(frozen=True)
class FilterOption:
    """One live Pimbo select option, retaining its opaque backend value."""

    value: str
    label: str
    group: str = ""


@dataclass(frozen=True)
class PimboFilterOptions:
    statuses: tuple[FilterOption, ...] = ()
    families: tuple[FilterOption, ...] = ()
    categories: tuple[FilterOption, ...] = ()
    sources: tuple[FilterOption, ...] = ()
    stock: tuple[FilterOption, ...] = ()
    completeness_locales: tuple[FilterOption, ...] = ()
    completeness_buckets: tuple[FilterOption, ...] = ()
    sort: tuple[FilterOption, ...] = ()


@dataclass(frozen=True)
class PimboFilterSpec:
    """Shared PIMBO product-list filters used by supplier automations.

    The supplier search term is supplied by each browser client and Brand is
    reset to ``All brands``. Select values are the opaque values discovered
    from PIMBO, not labels.
    """

    statuses: tuple[str, ...] = ("Draft",)
    family_id: str = ""
    category_id: str = ""
    source_id: str = ""
    stock: str = "In stock"
    completeness_locale: str = "Overall"
    completeness_buckets: tuple[str, ...] = ()
    sort: str = "Recent"

    def __post_init__(self) -> None:
        statuses = tuple(
            dict.fromkeys(str(item).strip() for item in self.statuses if str(item).strip())
        )
        buckets = tuple(
            dict.fromkeys(
                str(item).strip()
                for item in self.completeness_buckets
                if str(item).strip()
            )
        )
        object.__setattr__(self, "statuses", statuses)
        object.__setattr__(self, "completeness_buckets", buckets)

    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["statuses"] = list(self.statuses)
        data["completeness_buckets"] = list(self.completeness_buckets)
        return data


@dataclass(frozen=True)
class OrbeaRunConfig:
    catalogue_path: Path | None
    output_root: Path
    filters: PimboFilterSpec = field(default_factory=PimboFilterSpec)
    all_products: bool = True
    download_images: bool = True
    download_product_photos: bool = False
    browser_name: str = "chrome"
    max_products: int | None = None
    navigation_timeout: float = 25.0
    control_discovery_timeout: float = 3.0
    table_render_timeout: float = 8.0
    selector_timeout: float = 5.0
    image_retry_limit: int = 1
    product_code_prefix: str = ""
    collect_product_data: bool = False
    download_description: bool = False
    download_specifications: bool = False
    resume_run_dir: Path | None = None
    downloads_only: bool = False
    download_browser_count: int = 1
    search: str = field(default="orbea", init=False)

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "product_code_prefix", str(self.product_code_prefix or "").strip().upper()
        )
        object.__setattr__(
            self, "catalogue_path",
            Path(self.catalogue_path).expanduser().resolve() if self.catalogue_path else None,
        )
        object.__setattr__(
            self, "output_root", Path(self.output_root).expanduser().resolve()
        )
        if self.resume_run_dir is not None:
            run_dir = Path(self.resume_run_dir).expanduser().resolve()
            if run_dir.parent != self.output_root:
                raise ValueError("The saved run must belong to the selected output folder")
            object.__setattr__(self, "resume_run_dir", run_dir)
        if self.max_products is not None and self.max_products < 1:
            raise ValueError("max_products must be positive when supplied")
        for name in (
            "navigation_timeout",
            "control_discovery_timeout",
            "table_render_timeout",
            "selector_timeout",
        ):
            if float(getattr(self, name)) <= 0:
                raise ValueError(f"{name} must be positive")
        if self.image_retry_limit < 0:
            raise ValueError("image_retry_limit cannot be negative")
        if type(self.download_browser_count) is not int or not 1 <= self.download_browser_count <= 4:
            raise ValueError("download_browser_count must be between 1 and 4")

    def compatibility_dict(self, catalogue_sha256: str) -> dict[str, Any]:
        """Return fields that must match before an unfinished run can resume."""

        return {
            "catalogue_path": str(self.catalogue_path) if self.catalogue_path else "",
            "catalogue_sha256": catalogue_sha256,
            "filters": self.filters.as_dict(),
            "search": self.search,
            "product_code_prefix": self.product_code_prefix,
            "all_products": self.all_products,
            "download_images": self.download_images,
            "download_product_photos": self.download_product_photos,
            "collect_product_data": self.collect_product_data,
            "download_description": self.download_description,
            "download_specifications": self.download_specifications,
        }


@dataclass(frozen=True)
class RunProgress:
    stage: str
    current: int
    total: int | None
    message: str = ""
    counts: Mapping[str, int] = field(default_factory=dict)
    elapsed_seconds: float = 0.0
    eta_seconds: float | None = None
    run_dir: str = ""


@dataclass(frozen=True)
class OrbeaRunResult:
    run_dir: Path
    workbook_path: Path
    checkpoint_path: Path
    manifest_path: Path
    completed: bool
    cancelled: bool
    resumed: bool
    counts: Mapping[str, int] = field(default_factory=dict)


class OrbeaRunFailure(RuntimeError):
    """A failed run with any saved report and checkpoint still available."""

    def __init__(self, message: str, partial_result: OrbeaRunResult, *, reason: str = ""):
        super().__init__(message)
        self.partial_result = partial_result
        self.reason = reason


class CancellationToken:
    """Small adapter accepted by both Qt workers and command-line callers."""

    def __init__(self, event: threading.Event | None = None) -> None:
        self._event = event or threading.Event()

    def cancel(self) -> None:
        self._event.set()

    def is_cancelled(self) -> bool:
        return self._event.is_set()

    def is_set(self) -> bool:
        return self._event.is_set()

    @property
    def event(self) -> threading.Event:
        return self._event


class RunCancelled(RuntimeError):
    """Internal control-flow exception used to produce a partial report."""


class OrbeaDownloadSessionError(RuntimeError):
    """An owned downloader browser could not start or remain usable."""
