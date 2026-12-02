"""Read Factor's public page data, retaining the selected build and colour.

This parses JSON embedded in the normal product page. It does not call private
Shopify APIs, invent SKU mappings, or use the default rendered colour as a match.
"""
from __future__ import annotations

import html
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

from .workbook import clean, factor_url, fold, wheel_key, model_key, wheel_family


def walk(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from walk(child)


def page_data(source):
    soup = BeautifulSoup(source, "html.parser")
    for script in soup.find_all("script"):
        text = script.string or ""
        match = re.match(r"\s*window\.__remixContext\s*=\s*", text)
        if match:
            data, _ = json.JSONDecoder().raw_decode(text[match.end():])
            loaders = data.get("state", {}).get("loaderData", {})
            if isinstance(loaders, dict):
                return loaders
    raise ValueError("Factor page data was not found. The page may require verification or its format has changed.")


def description_html(loaders):
    """Keep editorial copy; omit commerce, related bikes, articles and menus."""
    fragments, seen = [], set()

    def visit(value):
        if isinstance(value, list):
            for item in value:
                visit(item)
        elif isinstance(value, dict):
            if value.get("__typename") in {"ProductRange", "RelatedArticles", "Article", "BikeModelCard", "SubModelCards"}:
                return
            body = value.get("body")
            if isinstance(body, str) and clean(body) and body not in seen:
                seen.add(body)
                heading = clean(value.get("headline") or value.get("title"))
                if heading:
                    fragments.append("<h2>" + html.escape(heading) + "</h2>")
                fragments.extend("<p>" + html.escape(clean(part)) + "</p>" for part in re.split(r"\n\s*\n", body) if clean(part))
            for key, child in value.items():
                if key not in {"menuContent", "shopifyData", "ENV", "env", "body", "metaDescription"}:
                    visit(child)

    for value in loaders.values():
        if isinstance(value, dict) and "content" in value:
            visit(value["content"])
    return "\n".join(fragments)


def build_data(loaders):
    matches = [value for value in loaders.values() if isinstance(value, dict) and "buildOptions" in value and "framesetTitle" in value]
    if len(matches) != 1:
        raise ValueError("The URL does not expose one Factor bike build")
    return matches[0]


def select_variants(data, row):
    parsed = row.parsed
    label = clean(data["framesetTitle"])
    model = clean(data.get("model"))
    if model_key(model) != model_key(parsed.model):
        raise ValueError(f"Factor page model {model!r} differs from {parsed.model!r}")
    title = label.casefold()
    if parsed.package == "complete-bike":
        keys = [key for key in ("red", "force", "ultegra", "dura", "rival", "105", "xx", "xtr", "super record") if key in parsed.groupset.casefold()]
        if not keys or not all(key in title for key in keys) or "premium" in title:
            raise ValueError(f"Factor build {label!r} differs from the groupset in the Excel name")
        published = " ".join(clean(item.get("details")) for item in (data.get("content") or {}).get("groupsetSpecs", []))
        expected_speed = re.search(r"\b([12])\s*x\s*(\d{1,2})\b", parsed.groupset, re.I)
        actual_speed = re.search(r"\b([12])\s*x\s*(\d{1,2})\b", published, re.I)
        if expected_speed and actual_speed and expected_speed.groups() != actual_speed.groups():
            raise ValueError("Factor groupset speed differs from the Excel build")
        if re.search(r"\bPM\b", parsed.groupset, re.I) and "powermeter" not in fold(label + published):
            raise ValueError("The Factor build does not confirm the requested power meter")
    elif "premium" not in title or (("wheel" in title) != (parsed.package == "kit-with-wheels")):
        raise ValueError(f"Factor build {label!r} differs from the frame-kit package in Excel")
    frame = data["buildOptions"].get("frameset") or {}
    variants = frame.get("variants") or []
    if row.website_wheels and wheel_family(row.website_wheels) != wheel_family(parsed.wheels):
        raise ValueError("The selected Factor wheelset differs from the product wheelset")
    desired = {"colour": row.website_colour or parsed.colour, "size": row.size,
               "wheelset": row.website_wheels or parsed.wheels}
    available = {fold(name) for name in (frame.get("options") or {})}
    for key, value in desired.items():
        if value and key not in available:
            # Some builds have a fixed wheelset instead of a wheelset selector.
            if key == "wheelset":
                published = " ".join(clean(x.get("details")) for x in (data.get("content") or {}).get("frameSpecs", []) if fold(x.get("title")) == "wheelset")
                if wheel_key(value) == wheel_key(published):
                    continue
            raise ValueError(f"Factor does not expose a verified {key} matching {value!r}")
    matches = []
    for variant in variants:
        options = {fold(x.get("name")): clean(x.get("value")) for x in variant.get("selectedOptions", [])}
        if all(not value or key not in available or
               (wheel_key(options.get(key)) == wheel_key(value) if key == "wheelset" else fold(options.get(key)) == fold(value))
               for key, value in desired.items()):
            matches.append(variant)
    if not matches:
        raise ValueError("No Factor variant matches the Excel colour, size and wheelset")
    return matches


def specifications(data, row):
    content = data.get("content") or {}
    sections = []
    for key, label in (("frameSpecs", "Published frame/platform specifications"), ("groupsetSpecs", "Groupset"), ("wheelsetSpecs", "Wheelset")):
        if (key == "groupsetSpecs" and row.parsed.package != "complete-bike") or (key == "wheelsetSpecs" and row.parsed.package == "frame-kit"):
            continue
        lines = []
        for item in content.get(key) or []:
            name = clean(item.get("title"))
            value = clean(BeautifulSoup(str(item.get("details") or ""), "html.parser").get_text(" ", strip=True))
            if name and value:
                if row.parsed.package == "frame-kit" and fold(name) in {"wheelset", "groupset", "tyres", "tires"}:
                    continue
                if fold(name) == "wheelset" and row.parsed.wheels:
                    if wheel_key(value) != wheel_key(row.parsed.wheels):
                        raise ValueError("The published wheelset specifications do not match the Excel wheelset")
                lines.append(f"{name}: {value}")
        if lines:
            sections.append(label + "\n" + "\n".join(lines))
    if not sections:
        raise ValueError("Factor published no component specifications for this build")
    text = "Product package: " + row.parsed.package + "\n"
    text += "Published compatibility/maximum dimensions are not evidence of fitted parts.\n\n"
    text += "\n\n".join(sections)
    if row.tyres:
        fitted_tyres = " ".join(clean(item.get("details")) for item in content.get("frameSpecs", [])
            if any(word in clean(item.get("title")).casefold() for word in ("tyre", "tire"))
            and not any(word in clean(item.get("title")).casefold() for word in ("clearance", "max", "recommend", "compatib", "width")))
        if fold(row.tyres) not in fold(fitted_tyres):
            raise ValueError("The requested tyres are not confirmed in the published build specifications")
    choices = []
    for field, category in (("crank", "crank"), ("cockpit", "barStem"), ("seatpost", "seatPost")):
        requested = getattr(row, field)
        if not requested:
            continue
        variants = (data["buildOptions"].get(category) or {}).get("variants") or []
        matched = [x for x in variants if fold(x.get("title")) == fold(requested)]
        if len(matched) != 1:
            raise ValueError(f"No unambiguous Factor {field} option matches {requested!r}")
        choices.append(f"Selected {field}: {matched[0]['title']}")
    return text + ("\n\nExplicit configuration\n" + "\n".join(choices) if choices else "")


def geometry_data(content):
    geometry = content.get("frameGeometry") or {}
    return next((node for node in walk(geometry) if isinstance(node.get("headers"), list) and isinstance(node.get("rows"), list)), None)


def _font_candidates(bold: bool = False) -> tuple[str, ...]:
    """Return cross-platform TrueType font candidates in preference order."""
    if sys.platform == "win32":
        windir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        names = ("arialbd.ttf", "segoeuib.ttf", "calibrib.ttf") if bold else ("arial.ttf", "segoeui.ttf", "calibri.ttf")
        os_paths = tuple(str(windir / name) for name in names)
    elif sys.platform == "darwin":
        names = (
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            "/Library/Fonts/Arial Bold.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
        ) if bold else (
            "/System/Library/Fonts/Supplemental/Arial.ttf",
            "/Library/Fonts/Arial.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
        )
        os_paths = names
    else:
        names = (
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
        ) if bold else (
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "/usr/share/fonts/TTF/DejaVuSans.ttf",
        )
        os_paths = names
    generic = (
        ("DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf", "Arial Bold.ttf", "DejaVuSans.ttf")
        if bold
        else ("DejaVuSans.ttf", "LiberationSans-Regular.ttf", "Arial.ttf")
    )
    return (*os_paths, *generic)


def render_geometry(geometry, destination, *, model, notes="", diagram=None):
    """Render every published size/row without a scrollable-table crop."""
    from PIL import Image, ImageDraw, ImageFont
    import textwrap

    def font(size, bold=False):
        for candidate in _font_candidates(bold):
            try:
                return ImageFont.truetype(candidate, size)
            except OSError:
                continue
        return ImageFont.load_default(size=size)

    rows = [geometry["headers"], *geometry["rows"]]
    columns = max(map(len, rows), default=0)
    if not columns or len(rows) < 2:
        raise ValueError("Factor geometry table is empty")
    normal, bold, title_font = font(20), font(20, True), font(30, True)
    widths = [max(80, min(380, max(int(normal.getlength(clean(row[i]))) + 32 if i < len(row) else 0 for row in rows))) for i in range(columns)]
    wrapped = [[textwrap.wrap(clean(row[i]) if i < len(row) else "", max(5, int(widths[i] / 12))) or [""] for i in range(columns)] for row in rows]
    heights = [max(len(cell) for cell in row) * 28 + 20 for row in wrapped]
    note_lines = [line for paragraph in notes.splitlines() for line in textwrap.wrap(paragraph, max(40, int(sum(widths) / 12)))]
    diagram_height = diagram.height if diagram is not None else 0
    width = max(sum(widths) + 64, diagram.width + 64 if diagram is not None else 0, 800)
    image = Image.new("RGB", (width, 110 + diagram_height + sum(heights) + len(note_lines) * 26 + 36), "white")
    draw = ImageDraw.Draw(image)
    draw.text((32, 25), model + " · Geometry", font=title_font, fill="#192c3b")
    y = 90
    if diagram is not None:
        image.paste(diagram.convert("RGB"), ((width - diagram.width) // 2, y))
        y += diagram_height + 20
    for index, (row, height) in enumerate(zip(wrapped, heights)):
        x = 32
        for i, lines in enumerate(row):
            draw.rectangle((x, y, x + widths[i], y + height), fill="#253c4f" if index == 0 else "#edf2f6" if index % 2 else "white", outline="#c9d2da")
            draw.multiline_text((x + 12, y + 10), "\n".join(lines), font=bold if index == 0 else normal, fill="white" if index == 0 else "#192c3b", spacing=5)
            x += widths[i]
        y += height
    for line in note_lines:
        draw.text((32, y + 15), line, font=normal, fill="#334c60")
        y += 26
    Path(destination).parent.mkdir(parents=True, exist_ok=True)
    image.save(destination)


class FactorCatalogue:
    def __init__(self, *, session=None, timeout=25):
        self._owns_session = session is None
        self.session = session or requests.Session()
        self.timeout = timeout
        self._pages = {}

    def close(self):
        if self._owns_session and self.session is not None:
            try:
                self.session.close()
            finally:
                self.session = None

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass

    def _get(self, url, *, media=False):
        def allowed(candidate):
            host = urlsplit(candidate).hostname
            return (urlsplit(candidate).scheme == "https" and host in
                    ({"cdn.shopify.com", "images.ctfassets.net", "factorbikes.com", "eu.factorbikes.com"} if media
                     else {"factorbikes.com", "www.factorbikes.com", "eu.factorbikes.com"}))
        if not allowed(url):
            raise ValueError("Unsupported Factor source host")
        for _ in range(5):
            response = self.session.get(url, timeout=self.timeout, allow_redirects=False)
            if response.status_code in {301, 302, 303, 307, 308}:
                url = urljoin(url, response.headers["Location"])
                if not allowed(url):
                    raise ValueError("Factor source redirected outside the supported source hosts")
                continue
            response.raise_for_status()
            if len(response.content) > 40_000_000:
                raise ValueError("Factor source is unexpectedly large")
            return response.content
        raise ValueError("Too many Factor redirects")

    def page(self, url):
        url = factor_url(url)
        if url not in self._pages:
            self._pages[url] = page_data(self._get(url).decode("utf-8"))
        return self._pages[url]

    def fetch(self, row):
        data, images = self.fetch_photos(row)
        # ONE and the regular catalogue use the loader's explicit model slug.
        model_url = row.model_url or "https://eu.factorbikes.com/bikes/" + data["model"]
        model = self.page(model_url)
        for loader in model.values():
            pages = (loader.get("content") or {}).get("pageCollection", {}).get("items", []) if isinstance(loader, dict) else []
            if pages and clean(pages[0].get("slug")).casefold() != "bikes/" + clean(data["model"]).casefold():
                raise ValueError("The description model URL differs from the selected Factor build")
        description = description_html(model)
        if not description:
            description = description_html(self.page(row.url))
        return data, description, images, model_url

    def fetch_photos(self, row):
        """Read only the selected build; photos need no editorial/model fetch."""
        data = build_data(self.page(row.url))
        variants = select_variants(data, row)
        images = []
        for variant in variants:
            image = variant.get("image") or {}
            url = image.get("url") or ""
            if url and "failover" not in url.casefold() and url not in images:
                images.append(url)
        return data, tuple(images)

    def save_photo(self, url, destination):
        from io import BytesIO
        from PIL import Image
        data = self._get(url, media=True)
        with Image.open(BytesIO(data)) as image:
            if max(image.size) < 400:
                raise ValueError("Factor returned a thumbnail instead of a product photo")
            rgba = image.convert("RGBA")
            background = Image.new("RGB", image.size, "white")
            background.paste(rgba, mask=rgba.getchannel("A"))
            background.save(destination, "JPEG", quality=95)

    def diagram(self, content):
        source = content.get("frameGeometryDiagram") or {}
        url = source.get("url")
        if not url:
            return None
        from io import BytesIO
        from PIL import Image
        data = self._get(url, media=True)
        if "svg" in source.get("contentType", "") or urlsplit(url).path.endswith(".svg"):
            from PySide6.QtCore import QByteArray, QRectF, QBuffer, QIODevice
            from PySide6.QtGui import QImage, QPainter
            from PySide6.QtSvg import QSvgRenderer
            renderer = QSvgRenderer(QByteArray(data))
            if not renderer.isValid():
                raise ValueError("Invalid Factor geometry diagram")
            size = renderer.defaultSize()
            height = max(1, round(1000 * size.height() / max(size.width(), 1)))
            target = QImage(1000, height, QImage.Format.Format_ARGB32)
            target.fill(0xFFFFFFFF)
            painter = QPainter(target)
            renderer.render(painter, QRectF(0, 0, 1000, height))
            painter.end()
            buffer = QBuffer()
            buffer.open(QIODevice.OpenModeFlag.WriteOnly)
            target.save(buffer, "PNG")
            return Image.open(BytesIO(bytes(buffer.data()))).convert("RGB")
        image = Image.open(BytesIO(data)).convert("RGB")
        image.thumbnail((1000, 750))
        return image
