"""GHSA-rr9w-vmjp-9cg9 (Pillow eval-sink SIGFPE) reachability guard.

The backend dependency audits ignore Pillow's ImageMath advisory
(GHSA-rr9w-vmjp-9cg9, CVE-2026-137940) because the vulnerable code path is
unreachable from this application — no tracked module imports or references
the ``PIL.ImageMath`` evaluator — and no fixed Pillow release exists yet
(13.0.0 is the latest published version; the fix is merged upstream but
unreleased, Pillow#10641). If any code path EVER starts importing ImageMath,
the ignore exception must be revisited BEFORE that change merges. This test
pins the reachability claim: it fails the moment an ImageMath import or
attribute reference appears anywhere in the tracked codebase.

Detection is AST-based so prose that merely names the module cannot trip it.
A string fallback covers dynamic-import forms that never appear as import
statements. Self-tests pin every import form the previous regex missed.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_SKIP_DIR_NAMES = frozenset({"node_modules", "__pycache__"})

# Dynamic-import fallback: import_module / __import__ of the evaluator module,
# including quote-style variants. Built from fragments so this guard file's
# own self-test fixtures cannot trip the tree scan.
_DYNAMIC_IMPORT_FALLBACK = re.compile(
    r"""(?:importlib\s*\.\s*)?import_module\s*\(\s*['"]PIL\.ImageMath['"]"""
    r"""|__import__\s*\(\s*['"]PIL\.ImageMath['"]"""
)


def _is_imagemath_module(name: str | None) -> bool:
    if not name:
        return False
    return name == "ImageMath" or name == "PIL.ImageMath" or name.startswith("PIL.ImageMath.")


class _ImageMathVisitor(ast.NodeVisitor):
    def __init__(self) -> None:
        self.found = False

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            if _is_imagemath_module(alias.name):
                self.found = True
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if _is_imagemath_module(node.module):
            self.found = True
        if node.module == "PIL":
            for alias in node.names:
                if alias.name == "ImageMath":
                    self.found = True
        self.generic_visit(node)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if node.attr == "ImageMath":
            self.found = True
        if isinstance(node.value, ast.Name) and node.value.id == "ImageMath":
            self.found = True
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        is_dynamic = (isinstance(func, ast.Name) and func.id == "__import__") or (
            isinstance(func, ast.Attribute) and func.attr == "import_module"
        )
        if is_dynamic and node.args:
            arg0 = node.args[0]
            if isinstance(arg0, ast.Constant) and isinstance(arg0.value, str):
                if _is_imagemath_module(arg0.value):
                    self.found = True
        self.generic_visit(node)


def source_reaches_imagemath(source: str) -> bool:
    """Return True if ``source`` imports or dynamically loads PIL.ImageMath."""
    if _DYNAMIC_IMPORT_FALLBACK.search(source):
        return True
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return bool(
            re.search(
                r"(from\s+PIL(?:\.ImageMath)?\s+import|import\s+(?:PIL\.)?ImageMath|ImageMath\s*\.)",
                source,
            )
        )
    visitor = _ImageMathVisitor()
    visitor.visit(tree)
    return visitor.found


def _iter_scanned_python_files() -> list[Path]:
    files: list[Path] = []
    for path in ROOT.rglob("*.py"):
        parts = path.parts
        if any(part.startswith(".") or part in _SKIP_DIR_NAMES for part in parts):
            continue
        files.append(path)
    return files


def test_no_imagemath_import_anywhere():
    offenders = []
    for path in _iter_scanned_python_files():
        text = path.read_text(encoding="utf-8", errors="ignore")
        if source_reaches_imagemath(text):
            offenders.append(path.relative_to(ROOT).as_posix())
    assert not offenders, (
        "PIL.ImageMath usage detected — GHSA-rr9w-vmjp-9cg9 is no longer provably "
        f"unreachable; remove the audit ignore or wait for a fixed Pillow first: {offenders}"
    )


def _dynamic_import_module_source() -> str:
    module = "PIL." + "ImageMath"
    return f"import importlib\nimportlib.import_module({module!r})\n"


def _dunder_import_source() -> str:
    module = "PIL." + "ImageMath"
    return f"__import__({module!r})\n"


@pytest.mark.parametrize(
    ("label", "source"),
    [
        ("from PIL import ImageMath", "from PIL import ImageMath\n"),
        ("import ImageMath", "import ImageMath\n"),
        ("ImageMath attribute", "value = ImageMath.eval('1 + 1')\n"),
        ("import PIL.ImageMath", "import PIL.ImageMath\n"),
        ("from PIL.ImageMath import eval", "from PIL.ImageMath import eval\n"),
        ("from PIL.ImageMath import lambda_eval", "from PIL.ImageMath import lambda_eval\n"),
        ("importlib.import_module", None),
        ("dunder __import__", None),
    ],
)
def test_imagemath_guard_catches_each_import_form(label: str, source: str | None) -> None:
    if label == "importlib.import_module":
        source = _dynamic_import_module_source()
    elif label == "dunder __import__":
        source = _dunder_import_source()
    assert source is not None
    assert source_reaches_imagemath(source), f"guard missed ImageMath form: {label}"


@pytest.mark.parametrize(
    "source",
    [
        "from PIL import Image, ImageOps, ImageDraw, ImageFilter, ImageFont, ImageSequence\n",
        "import PIL.Image as pil_image\n",
        '"""Mentions PIL.ImageMath in prose only."""\n',
        "# ImageMath is unused here\nfrom PIL import Image\n",
    ],
)
def test_imagemath_guard_allows_non_evaluator_pil_use(source: str) -> None:
    assert not source_reaches_imagemath(source)


def test_launch_readiness_lists_actual_pil_modules() -> None:
    text = (ROOT / "LAUNCH_READINESS.md").read_text(encoding="utf-8")
    risk_line = next(
        line for line in text.splitlines() if line.startswith("5. **Pillow `GHSA-rr9w-vmjp-9cg9`")
    )
    for module in (
        "tools/image_storage.py",
        "tools/lcp_image.py",
        "tools/marketing_tools.py",
        "tools/floorplan_image_scan.py",
        "tools/video_generator.py",
    ):
        assert module in risk_line
    assert "only PIL use" not in risk_line
    assert "nothing imports ImageMath" in risk_line
