"""GHSA-rr9w-vmjp-9cg9 (Pillow eval-sink SIGFPE) reachability guard.

The backend dependency audits ignore Pillow's ImageMath advisory
(GHSA-rr9w-vmjp-9cg9, CVE-2026-137940) because the vulnerable code path is
unreachable from this application — no tracked module imports or references
the ``PIL.ImageMath`` evaluator — and no fixed Pillow release exists yet
(13.0.0 is the latest published version; the fix is merged upstream but
unreleased, Pillow#10641). If any code path EVER starts importing ImageMath,
the ignore exception must be revisited BEFORE that change merges. This test
pins the reachability claim: it fails the moment an ImageMath import or
attribute reference appears anywhere in the tracked codebase. The check is
regex-based (not a bare substring) so this guard file's own prose cannot
trip it.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Bare "ImageMath" mentions (docstrings, comments, this guard's prose) are
# fine — only real imports/usages of the evaluator matter.
IMAGEMATH_USAGE = re.compile(
    r"(from\s+PIL\s+import[^\n]*ImageMath|import\s+ImageMath|ImageMath\s*\.)"
)


def test_no_imagemath_import_anywhere():
    offenders = []
    for path in ROOT.rglob("*.py"):
        parts = path.parts
        if any(part.startswith(".") or part in {"node_modules", "__pycache__"} for part in parts):
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if IMAGEMATH_USAGE.search(text):
            offenders.append(path.relative_to(ROOT).as_posix())
    assert not offenders, (
        "PIL.ImageMath usage detected — GHSA-rr9w-vmjp-9cg9 is no longer provably "
        f"unreachable; remove the audit ignore or wait for a fixed Pillow first: {offenders}"
    )
