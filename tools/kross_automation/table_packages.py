"""Version and verify KROSS table pairs before replacing PIMBO attachments."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image

from tools.pimbo_automation.checkpoint import atomic_write_json

DIMENSIONS_IMAGE_NAME = "dimensions-table.png"
SIZE_CHART_IMAGE_NAME = "size-height-table.png"
TABLE_CAPTURE_VERSION = 2
TABLE_MANIFEST_NAME = "kross-tables.json"


def _file_record(path: Path) -> dict:
    with Image.open(path) as image:
        image.load()
        dimensions = list(image.size)
    return {"sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "dimensions": dimensions}


def write_table_manifest(folder: Path, source_url: str, metrics: dict, *,
                         geometry_path: Path | None = None, size_path: Path | None = None) -> None:
    files = {DIMENSIONS_IMAGE_NAME: _file_record(geometry_path or folder / DIMENSIONS_IMAGE_NAME),
             SIZE_CHART_IMAGE_NAME: _file_record(size_path or folder / SIZE_CHART_IMAGE_NAME)}
    atomic_write_json(folder / TABLE_MANIFEST_NAME, {
        "capture_version": TABLE_CAPTURE_VERSION,
        "source_url": source_url.rstrip("/"),
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "table_dimensions": [int(metrics["tableWidth"]), int(metrics["tableHeight"])],
        "size_chart_height": int(metrics["sizeChartHeight"]),
        "row_labels": metrics["labels"],
        "files": files,
    })


def validate_table_package(folder: Path, source_url: str = "") -> dict:
    """Reject legacy, partial or modified pairs before either gallery is cleared."""
    try:
        data = json.loads((folder / TABLE_MANIFEST_NAME).read_text(encoding="utf-8"))
        if data["capture_version"] != TABLE_CAPTURE_VERSION:
            raise ValueError("old capture version")
        if source_url and data["source_url"] != source_url.rstrip("/"):
            raise ValueError("table source does not match the saved product")
        if data["row_labels"][:2] != ["SIZE", "HEIGHT (CM)"]:
            raise ValueError("SIZE/HEIGHT rows were not verified")
        width, height = data["table_dimensions"]
        crop_height = data["size_chart_height"]
        if min(width, height, crop_height) < 20 or crop_height > height:
            raise ValueError("invalid table dimensions")
        for name, dimensions in ((DIMENSIONS_IMAGE_NAME, [width, height]),
                                 (SIZE_CHART_IMAGE_NAME, [width, crop_height])):
            actual = _file_record(folder / name)
            if actual != data["files"][name] or actual["dimensions"] != dimensions:
                raise ValueError(f"{name} is incomplete or changed")
        return data
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ValueError(
            f"KROSS tables need redownloading in {folder.name}: {error}. "
            "Enable 'Redownload tables before uploading' or collect the product again."
        ) from error
