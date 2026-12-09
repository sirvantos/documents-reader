"""F-026, F-029 (feature 15, T066): logic modules do not depend on output modules.

- `recognition`, `asking` and `check_queue` load neither `render` (the output module) nor
  `review` (the feature 02 review stack with questions, extraction, rules, search);
- `KIND_LABELS` lives in `pdfpages`, `route_notes` in `routing`, the review page parts
  (`PageImages`, `Shown`, `new_build`, `MAX_IMAGES`) in `review_page`; a module that still
  offers one of these names offers the same object, not a copy;
- `blind` repeats no `evaluation` constant as a literal.

Written by the main session before the code (test-first): the implementer must not change it.
"""

from __future__ import annotations

import ast
import importlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src" / "docreader"


def _loaded_after_import(module: str) -> set[str]:
    """Modules of `docreader` loaded by importing `module` in a fresh interpreter."""
    code = (
        "import importlib, json, sys\n"
        f"importlib.import_module({module!r})\n"
        "print(json.dumps(sorted(m for m in sys.modules if m.startswith('docreader'))))\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    ).stdout
    return set(json.loads(out))


@pytest.mark.parametrize(
    "module", ["docreader.recognition", "docreader.asking", "docreader.check_queue"]
)
def test_logic_modules_do_not_load_output_modules(module: str) -> None:
    loaded = _loaded_after_import(module)
    assert "docreader.render" not in loaded
    assert "docreader.review" not in loaded


def _defined_in(module: str, name: str) -> str:
    obj = getattr(importlib.import_module(module), name)
    return getattr(obj, "__module__", module)


def test_kind_labels_live_in_pdfpages() -> None:
    from docreader import pdfpages, render

    assert pdfpages.KIND_LABELS == {
        "text": "готовый текст",
        "scan": "скан",
        "scan_with_text": "скан со встроенным текстом",
    }
    assert render.KIND_LABELS is pdfpages.KIND_LABELS


def test_route_notes_live_in_routing() -> None:
    from docreader import render, routing

    assert _defined_in("docreader.routing", "route_notes") == "docreader.routing"
    if hasattr(render, "route_notes"):
        assert render.route_notes is routing.route_notes


@pytest.mark.parametrize("name", ["PageImages", "Shown", "new_build"])
def test_review_page_parts_live_in_review_page(name: str) -> None:
    from docreader import review, review_page

    assert _defined_in("docreader.review_page", name) == "docreader.review_page"
    if hasattr(review, name):
        assert getattr(review, name) is getattr(review_page, name)


def test_max_images_lives_in_review_page() -> None:
    from docreader import review, review_page

    assert review_page.MAX_IMAGES == 3
    assert getattr(review, "MAX_IMAGES", 3) == 3


def _string_literals(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    }


def test_blind_uses_the_evaluation_constants() -> None:
    from docreader import evaluation

    literals = _string_literals(SRC / "blind.py")
    assert evaluation.ABSENT_WORD not in literals
    assert evaluation.GOLD_SEPARATOR not in literals
