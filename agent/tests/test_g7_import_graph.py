"""G7 automated AST import-graph gate test (Hard Constraint 7, spec Section 6.2)."""

from __future__ import annotations

import ast
from pathlib import Path

BANNED_PREFIXES = ("PyQt", "PySide", "tkinter", "wx", "webview", "streamlit")


def find_banned_imports(root: Path) -> list[tuple[Path, int, str]]:
    violations: list[tuple[Path, int, str]] = []
    for py_file in sorted(root.rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith(BANNED_PREFIXES):
                        violations.append((py_file, node.lineno, alias.name))
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module.startswith(BANNED_PREFIXES):
                    violations.append((py_file, node.lineno, node.module))
    return violations


def test_g7_import_graph(tmp_path: Path) -> None:
    src_dir = Path(__file__).parent.parent / "src" / "survey_agent"
    assert src_dir.is_dir()
    real_violations = find_banned_imports(src_dir)
    assert real_violations == [], f"Banned UI imports found: {real_violations}"

    # Synthetic negative test verifying the scanner detects banned imports
    bad_file = tmp_path / "bad_ui_leak.py"
    bad_file.write_text("import tkinter as tk\n", encoding="utf-8")
    synthetic_violations = find_banned_imports(tmp_path)
    assert len(synthetic_violations) == 1
    assert synthetic_violations[0][2] == "tkinter"
