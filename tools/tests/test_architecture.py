from __future__ import annotations

import ast
import re
import unittest
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKIP_PARTS = {".git", "__pycache__", ".venv", "venv", "build", "dist", "out", "output", ".pytest_cache"}


def _iter_python_files(base: Path):
    for p in base.rglob("*.py"):
        if any(part in SKIP_PARTS for part in p.parts):
            continue
        yield p


def _tarjan_scc(graph: dict[str, set[str]]) -> list[list[str]]:
    index = 0
    stack: list[str] = []
    on_stack: set[str] = set()
    indices: dict[str, int] = {}
    lowlink: dict[str, int] = {}
    sccs: list[list[str]] = []

    def strongconnect(node: str) -> None:
        nonlocal index
        indices[node] = lowlink[node] = index
        index += 1
        stack.append(node)
        on_stack.add(node)
        for neighbor in graph.get(node, ()):
            if neighbor not in graph:
                continue
            if neighbor not in indices:
                strongconnect(neighbor)
                lowlink[node] = min(lowlink[node], lowlink[neighbor])
            elif neighbor in on_stack:
                lowlink[node] = min(lowlink[node], indices[neighbor])
        if lowlink[node] == indices[node]:
            component: list[str] = []
            while True:
                w = stack.pop()
                on_stack.remove(w)
                component.append(w)
                if w == node:
                    break
            sccs.append(component)

    for node in sorted(graph):
        if node not in indices:
            strongconnect(node)
    return sccs


class ArchitectureHealthTests(unittest.TestCase):
    def test_no_utf8_bom_or_syntax_errors_or_bare_excepts(self):
        bom_files = []
        bare_excepts = []
        for path in _iter_python_files(ROOT):
            raw = path.read_bytes()
            if raw.startswith(b"\xef\xbb\xbf"):
                bom_files.append(str(path.relative_to(ROOT)))
            tree = ast.parse(raw.decode("utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler) and node.type is None:
                    bare_excepts.append(f"{path.relative_to(ROOT)}:{node.lineno}")
        self.assertEqual(bom_files, [], f"UTF-8 BOM found in: {bom_files}")
        self.assertEqual(bare_excepts, [], f"Bare except: clauses found in: {bare_excepts}")

    def test_zero_circular_imports_and_zero_cross_brand_imports_in_tools(self):
        tools_dir = ROOT / "tools"
        modules: dict[str, Path] = {}
        for path in _iter_python_files(tools_dir):
            if "tests" in path.parts:
                continue
            rel = path.relative_to(ROOT).with_suffix("")
            parts = list(rel.parts)
            if parts[-1] == "__init__":
                parts = parts[:-1]
            modules[".".join(parts)] = path

        graph: dict[str, set[str]] = defaultdict(set)
        cross_brand: list[str] = []
        brand_pkgs = ("tools.orbea_automation", "tools.kross_automation", "tools.factor_automation")

        for mod, path in modules.items():
            graph[mod]
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            pkg_parts = mod.split(".") if path.name == "__init__.py" else mod.split(".")[:-1]
            src_brand = next((b for b in brand_pkgs if mod == b or mod.startswith(b + ".")), None)

            def _record(target: str) -> None:
                if target in modules and target != mod:
                    graph[mod].add(target)
                if src_brand is not None:
                    for other in brand_pkgs:
                        if other != src_brand and (target == other or target.startswith(other + ".")):
                            cross_brand.append(f"{mod} -> {target}")

            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        _record(alias.name)
                elif isinstance(node, ast.ImportFrom):
                    if node.level > 0:
                        base_parts = pkg_parts[: len(pkg_parts) - (node.level - 1)]
                        if node.module:
                            base_parts = base_parts + node.module.split(".")
                        base = ".".join(base_parts)
                        _record(base)
                        for alias in node.names:
                            _record(f"{base}.{alias.name}")
                    elif node.module:
                        _record(node.module)
                        for alias in node.names:
                            _record(f"{node.module}.{alias.name}")

        cycles = [sorted(c) for c in _tarjan_scc(graph) if len(c) > 1]
        self.assertEqual(cycles, [], f"Circular imports detected in tools/: {cycles}")
        self.assertEqual(cross_brand, [], f"Cross-brand imports detected: {cross_brand}")

    def test_frontend_invariants(self):
        gui_dir = ROOT / "GUI_Qt"
        self.assertFalse((gui_dir / "layouts").exists(), "GUI_Qt/layouts/ surgery layer must stay deleted")
        self.assertFalse((ROOT / "Uploaders").exists(), "Orphaned Uploaders/ must stay deleted")
        self.assertFalse((ROOT / "Scrapers").exists(), "Orphaned Scrapers/ must stay deleted")

        qmessagebox_hits = []
        tr_shadow_hits = []
        for path in _iter_python_files(gui_dir):
            text = path.read_text(encoding="utf-8")
            for lineno, line in enumerate(text.splitlines(), 1):
                if "QMessageBox" in line:
                    qmessagebox_hits.append(f"{path.relative_to(ROOT)}:{lineno}")
                if re.search(r"\bself\.tr\s*=", line):
                    tr_shadow_hits.append(f"{path.relative_to(ROOT)}:{lineno}")
        self.assertEqual(qmessagebox_hits, [], f"Raw QMessageBox usages found: {qmessagebox_hits}")
        self.assertEqual(tr_shadow_hits, [], f"self.tr = shadowing QObject.tr() found: {tr_shadow_hits}")


if __name__ == "__main__":
    unittest.main()
