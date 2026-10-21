"""Explicit SKU mappings; configuration is inferred from Pimbo's slash titles."""
from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit


def clean(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()


def fold(value):
    return re.sub(r"[^a-z0-9]", "", clean(value).casefold())


def wheel_key(value):
    return fold(value).replace("sixtytwo", "62")


def model_key(value):
    key = fold(re.sub(r"^Factor\s+", "", clean(value), flags=re.I))
    # The shop calls the current OSTRO VAM generation V.A.M. 2.0.
    return {"ostrovam20": "ostrovam"}.get(key, key)


def wheel_family(value):
    return re.sub(r"(?:black|silver)$", "", wheel_key(value))


def factor_url(value):
    parts = urlsplit(clean(value))
    if (parts.scheme != "https" or parts.hostname not in {"factorbikes.com", "www.factorbikes.com", "eu.factorbikes.com"}
            or parts.username or parts.password or parts.port not in (None, 443)
            or not re.fullmatch(r"/(?:bikes|bike-builder)/[a-z0-9-]+/?", parts.path)):
        raise ValueError("Use a Factor https://…/bike-builder/… or /bikes/… URL")
    return urlunsplit(("https", parts.hostname, parts.path.rstrip("/"), parts.query, ""))


@dataclass(frozen=True)
class FactorName:
    model: str
    package: str
    groupset: str
    wheels: str
    colour: str
    suffix: str
    wheel_size: str = ""

    @property
    def build_key(self):
        return " | ".join((self.model, self.package, self.groupset or "—", self.wheels or "—", self.suffix)).casefold()


def parse_name(value):
    parts = re.split(r"\s*(?<!/)/(?!/)\s*", clean(value))
    if len(parts) < 3 or not re.match(r"^Factor\s+\S", parts[0], re.I) or not all(parts):
        raise ValueError("Name must be Factor model / [groupset /] [wheels /] colour / bicycle or frame-kit type")
    model, colour, suffix = parts[0], parts[-2], parts[-1]
    middle = parts[1:-2]
    if "surinkimo komplektas" in suffix.casefold():
        package = "kit-with-wheels" if "su ratais" in suffix.casefold() else "frame-kit"
        if len(middle) != (1 if package == "kit-with-wheels" else 0):
            raise ValueError("Frame-kit name has an ambiguous wheelset/groupset")
        groupset, wheels = "", middle[0] if middle else ""
    elif "dviratis" in suffix.casefold():
        if len(middle) != 2:
            raise ValueError("Complete-bike name must include groupset and wheelset")
        package, groupset, wheels = "complete-bike", middle[0], middle[1]
    else:
        raise ValueError("Unrecognised bicycle or frame-kit type in name")
    match = re.search(r'(\d{2}(?:[.,]\d+)?)\s*["″]', suffix)
    return FactorName(model, package, groupset, wheels, colour, suffix, f'{match[1]}"' if match else "")


@dataclass(frozen=True)
class FactorRow:
    sku: str
    name: str
    url: str
    model_url: str = ""
    size: str = ""
    tyres: str = ""
    crank: str = ""
    cockpit: str = ""
    seatpost: str = ""
    source: bool = False
    website_colour: str = ""
    website_wheels: str = ""

    @property
    def parsed(self):
        return parse_name(self.name)

    @property
    def group_key(self):
        extras = " | ".join(f"{key}={getattr(self, key)}" for key in ("size", "tyres", "crank", "cockpit", "seatpost"))
        return self.parsed.build_key + " | " + extras.casefold()

    @property
    def fingerprint(self):
        import json
        mapping = asdict(self)
        mapping.pop("source")
        for key in ("website_colour", "website_wheels"):
            if not mapping[key]:
                mapping.pop(key)  # Keep existing collected-package identities.
        return hashlib.sha256(json.dumps(mapping, sort_keys=True).encode()).hexdigest()

    @property
    def folder_name(self):
        return re.sub(r"[^A-Za-z0-9._-]", "_", self.sku)[:60] + "-" + self.fingerprint[:10]


ONE_ROUTES = {
    "frame-kit": "one-premium-package",
    "kit-with-wheels": "one-premium-package-w-wheels",
    "red": "one-sram-red-w-power-meter", "force": "one-sram-force-w-power-meter",
    "dura": "one-shimano-dura-ace", "ultegra": "one-shimano-ultegra",
}

OSTRO_ROUTES = {
    "frame-kit": "ostro-vam-premium-package", "kit-with-wheels": "ostro-vam-premium-package-w-wheels",
    "red": "ostro-vam-sram-red-w-power-meter-new", "force": "ostro-vam-sram-force-w-power-meter",
    "dura": "ostro-vam-shimano-dura-ace", "ultegra": "ostro-vam-shimano-ultegra",
}


def suggested_url(name):
    parsed = parse_name(name)
    model = model_key(parsed.model)
    routes = ONE_ROUTES if model == "one" else OSTRO_ROUTES if model == "ostrovam" else {}
    if not routes:
        return ""
    key = parsed.package if parsed.package != "complete-bike" else next(
        (key for key in ("red", "force", "dura", "ultegra") if key in parsed.groupset.casefold()), "")
    return "https://eu.factorbikes.com/bike-builder/" + routes[key] if key in routes else ""


ALIASES = {
    "sku": {"sku", "variant sku", "pimbo sku", "kodas"},
    "name": {"name", "product name", "pimbo product", "product", "pavadinimas"},
    "url": {"url", "factor url", "build url", "factor build url"},
    "model_url": {"model url", "factor model url"}, "size": {"size", "dydis"},
    "tyres": {"tyres", "tires", "padangos"}, "crank": {"crank", "crank length"},
    "cockpit": {"cockpit", "barstem"}, "seatpost": {"seatpost", "seat post"},
    "source": {"source", "šaltinis"},
}


def load_workbook(path):
    from openpyxl import load_workbook as open_book
    path = Path(path)
    if path.suffix.casefold() != ".xlsx":
        raise ValueError("Choose an .xlsx workbook")
    book = open_book(path, data_only=True, read_only=False)
    try:
        sheet = book["Factor"] if "Factor" in book.sheetnames else book.active
        raw = [row for row in sheet.iter_rows() if any(clean(c.value) for c in row)]
        if not raw:
            raise ValueError("Workbook has no product rows")
        headers = [clean(c.value).casefold() for c in raw[0]]
        columns = {}
        for key, aliases in ALIASES.items():
            matches = [i for i, value in enumerate(headers) if value in aliases]
            if len(matches) > 1:
                raise ValueError(f"Duplicate {key} columns")
            if matches:
                columns[key] = matches[0]
        if "sku" in columns or "name" in columns:
            if not {"sku", "name"} <= columns.keys():
                raise ValueError("Excel needs SKU and Name columns")
            raw = raw[1:]
        else:
            columns = {"sku": 0, "name": 1, "url": 2}
        result, seen, errors = [], set(), []
        for cells in raw:
            try:
                def value(key):
                    index = columns.get(key, len(cells))
                    if index >= len(cells):
                        return ""
                    cell = cells[index]
                    return clean(cell.hyperlink.target if key.endswith("url") and cell.hyperlink else cell.value)
                sku, name = value("sku"), value("name")
                if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._()/-]*", sku):
                    raise ValueError("SKU is empty or contains unsupported characters")
                if sku.upper() in seen:
                    raise ValueError(f"Duplicate SKU: {sku}")
                parse_name(name)
                url = value("url") or suggested_url(name)
                url = factor_url(url)
                if "/bike-builder/" not in url:
                    raise ValueError("Supply the exact build URL, including for frame kits")
                marker = value("source").casefold()
                if marker not in {"", "yes", "true", "1", "taip"}:
                    raise ValueError("Source must be Yes / TAIP or empty")
                model_url = value("model_url")
                result.append(FactorRow(sku, name, url, factor_url(model_url) if model_url else "",
                    **{key: value(key) for key in ("size", "tyres", "crank", "cockpit", "seatpost")}, source=bool(marker)))
                seen.add(sku.upper())
            except ValueError as error:
                errors.append(f"Row {cells[0].row}: {error}")
        if errors:
            raise ValueError("\n".join(errors))
        if not result:
            raise ValueError("Workbook has no product rows")
        return result
    finally:
        book.close()


def write_template(destination, rows=()):
    from openpyxl import Workbook
    from Utilities.ExportFiles import atomic_save_workbook
    book = Workbook()
    sheet = book.active
    sheet.title = "Factor"
    fields = ("sku", "name", "url", "model_url", "size", "tyres", "crank", "cockpit", "seatpost", "source")
    sheet.append(("SKU", "Name", "Factor URL", "Model URL", "Size", "Tyres", "Crank", "Cockpit", "Seatpost", "Source"))
    for row in rows:
        sheet.append(tuple(getattr(row, key) for key in fields[:-1]) + ("Yes" if row.source else "",))
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    for column, width in zip("ABCDEFGHIJ", (22, 100, 75, 55, 12, 25, 18, 18, 18, 12)):
        sheet.column_dimensions[column].width = width
    guide = book.create_sheet("Read me")
    for text in (
        "Required: SKU and the full Pimbo product Name. Factor URL is the exact bike-builder page.",
        "ONE URLs are suggested automatically when blank; verify the build before collection.",
        "Optional: Model URL, Size, Tyres, Crank, Cockpit, Seatpost. Blank means unspecified, not the first/default option.",
        "Source: Yes / TAIP selects the prepared Pimbo source within an identical build group. Otherwise the first row is suggested.",
        "Copying preserves target title, colour, photos, geometry and size-dependent fields. Frame kits and complete bikes stay separate.",
        "Fill your real Pimbo variant SKUs. Examples never invent SKUs or missing colour/build combinations.",
    ):
        guide.append((text,))
    guide.column_dimensions["A"].width = 150
    return atomic_save_workbook(book, destination)
