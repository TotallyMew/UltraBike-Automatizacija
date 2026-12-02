"""Readable, local evidence for a failed description paste comparison."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import difflib
import html
from pathlib import Path
import re

from bs4 import BeautifulSoup


def description_difference(source: str, retained: str | None) -> str:
    if retained is None:
        return "The description editor could not be read before verification timed out."
    expected, actual = (BeautifulSoup(value, "html.parser") for value in (source, retained))
    text = lambda soup: re.sub(r"\s+", " ", soup.get_text(" ", strip=True)).strip()
    details = ["Visible text matches." if text(expected) == text(actual)
               else "Visible text differs (content or text order changed)."]
    for label, extract in (
        ("tags", lambda soup: Counter(node.name for node in soup.find_all(True))),
        ("attributes", lambda soup: Counter(
            f"{node.name}.{key}" for node in soup.find_all(True) for key in node.attrs)),
    ):
        before, after = extract(expected), extract(actual)
        for action, counts in (("Removed", before - after), ("Added", after - before)):
            if counts:
                details.append(f"{action} {label}: " + ", ".join(
                    f"{name} ({count})" for name, count in sorted(counts.items())) + ".")
    details.append("The normalized HTML differs; inspect changed values and markup in the diff.")
    return " ".join(details)


def save_description_diff(source: str, retained: str | None, *, expected: str,
                          actual: str, directory: Path, product_id: str,
                          stage: str) -> dict[str, str]:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
    safe_id = re.sub(r"[^\w.-]", "_", product_id or "unknown")[:100]
    folder = Path(directory) / f"{stamp}-{safe_id}"
    folder.mkdir(parents=True, exist_ok=True)
    summary = description_difference(expected, None if retained is None else actual)
    # One element per line makes compact Magento HTML readable in both diffs.
    lines = lambda value: re.sub(r">\s*<", ">\n<", value).splitlines()
    before, after = lines(expected), lines(actual)
    diff = "\n".join(difflib.unified_diff(
        before, after, fromfile="Expected source HTML", tofile="Retained PIMBO HTML", lineterm=""))
    if not diff:
        # Preserve evidence for differences only in whitespace between tags.
        diff = "Expected normalized HTML:\n" + repr(expected) + "\nRetained normalized HTML:\n" + repr(actual)
    (folder / "source.html").write_text(source, encoding="utf-8")
    (folder / "retained.html").write_text(retained or "", encoding="utf-8")
    (folder / "description.diff.txt").write_text(
        f"Product: {product_id}\nStage: {stage}\n{summary}\n\n{diff}\n", encoding="utf-8")
    report = difflib.HtmlDiff(wrapcolumn=100).make_file(
        before, after, fromdesc="Expected source HTML", todesc="Retained PIMBO HTML", charset="utf-8")
    report = report.replace("<body>", "<body><h1>Description comparison failed</h1><p>" +
                            html.escape(stage + ": " + summary) + "</p>", 1)
    report_path = folder / "description-diff.html"
    report_path.write_text(report, encoding="utf-8")
    return {"report_path": str(report_path), "diff_path": str(folder / "description.diff.txt"),
            "source_path": str(folder / "source.html"), "retained_path": str(folder / "retained.html"),
            "summary": summary, "stage": stage}
