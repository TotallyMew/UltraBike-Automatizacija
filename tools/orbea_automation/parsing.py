"""Leaf parsing helpers for Orbea product URLs, embedded JSON, and TTCC codes."""

from __future__ import annotations

import html as html_module
import json
import re
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from .catalogue import normalize_code
from .constants import ORBEA_PAGE_HOSTS


def template_code(sku: str) -> str:
    """Orbea model reference + TTCC, with size/colour removed from a variant."""
    code = normalize_code(sku)
    if re.fullmatch(r"[A-Z][A-Z0-9]{3}(?:[A-Z0-9]{4})?", code) and any(
        c.isdigit() for c in code[:4]
    ):
        return code[:4] + "TTCC"
    return ""


def normalize_orbea_product_url(value: str) -> str:
    """Return a canonical public Orbea product URL or raise ``ValueError``."""

    raw = str(value or "").strip()
    if raw and "://" not in raw:
        raw = f"https://{raw}"
    try:
        parsed = urlsplit(raw)
        port = parsed.port
    except ValueError as error:
        raise ValueError("Enter a valid Orbea product URL") from error
    if (
        parsed.scheme.lower() != "https"
        or (parsed.hostname or "").rstrip(".").lower() not in ORBEA_PAGE_HOSTS
        or parsed.username is not None
        or parsed.password is not None
        or port not in (None, 443)
    ):
        raise ValueError(
            "Only public https://www.orbea.com product URLs are supported"
        )
    path = re.sub(r"/{2,}", "/", parsed.path or "").rstrip("/")
    segments = [segment for segment in path.split("/") if segment]
    if len(segments) < 2 or segments[0].lower() in {"api", "build", "custom"}:
        raise ValueError("Enter a public Orbea bicycle product URL")
    host = (parsed.hostname or "").rstrip(".").lower()
    return urlunsplit(("https", host, path, "", ""))


def _decode_json_parse_value(raw: str) -> Any:
    """Decode the argument of the page's ``JSON.parse('...')`` assignment."""

    original = str(raw or "").strip()
    error = None
    # BeautifulSoup has already decoded the HTML attribute. Entities inside
    # JSON values (e.g. a component's 29&quot; HTML) must survive until that
    # component is rendered; decoding them first corrupts JSON string quoting.
    for candidate in dict.fromkeys((original, html_module.unescape(original))):
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            pass
        # Orbea encodes quotes as \u0022 in a JS single-quoted string.
        wrapped_body = re.sub(r'(?<!\\)"', r'\\"', candidate)
        try:
            decoded = json.loads(f'"{wrapped_body}"')
            return json.loads(decoded)
        except (json.JSONDecodeError, TypeError) as failure:
            error = failure
    raise ValueError("Orbea product configuration could not be decoded") from error


def _json_assignment(source: str, name: str) -> Any:
    match = re.search(
        rf"\b{re.escape(name)}\s*=\s*JSON\.parse\(\s*'(.+?)'\s*\)\s*;",
        source,
        flags=re.DOTALL,
    )
    if not match:
        return None
    return _decode_json_parse_value(match.group(1))
