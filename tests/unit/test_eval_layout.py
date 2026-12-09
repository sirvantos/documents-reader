"""F-027, F-031 (feature 15, T067): the evaluation module split by its jobs.

- the search measurement lives in `search_eval`, the rule usefulness report in `checks_eval`;
  `evaluation` keeps the record writer, the comparison and the results table, and loading it
  no longer loads the search model clients;
- the two search stages are listed once (`outcomes.SEARCH_STAGES`), not in three places;
- the evaluation output of `render.py` lives in `render_eval`; `parse_duration` (input parsing,
  not output) lives in `cli`.

Moves only: what each command prints is checked by `compare_outputs.py` and the existing tests.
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


def _defined_in(module: str, name: str) -> str:
    obj = getattr(importlib.import_module(module), name)
    return getattr(obj, "__module__", module)


@pytest.mark.parametrize(
    ("module", "name"),
    [
        ("docreader.search_eval", "measure_search"),
        ("docreader.search_eval", "SearchReport"),
        ("docreader.checks_eval", "check_report"),
        ("docreader.checks_eval", "CheckReportRecord"),
        ("docreader.render_eval", "render_eval_search_text"),
        ("docreader.render_eval", "render_eval_results_text"),
        ("docreader.render_eval", "render_eval_load_text"),
        ("docreader.render_eval", "render_eval_blind_report_text"),
        ("docreader.render_eval", "render_review_time_text"),
        ("docreader.cli", "parse_duration"),
    ],
)
def test_names_live_in_their_new_modules(module: str, name: str) -> None:
    assert _defined_in(module, name) == module


def test_search_results_format_moves_with_the_measurement() -> None:
    from docreader import search_eval

    assert search_eval.SEARCH_RESULTS_FORMAT == "docreader-search-results/1"


def _module_level_names(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            names.update(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
    return names


def test_old_modules_no_longer_define_the_moved_parts() -> None:
    evaluation = _module_level_names(SRC / "evaluation.py")
    assert not evaluation & {"measure_search", "SearchReport", "check_report", "CheckReportRecord"}
    render = _module_level_names(SRC / "render.py")
    assert not {n for n in render if n.startswith("render_eval_")}
    assert not render & {"parse_duration", "format_duration", "render_review_time_text"}


def test_evaluation_does_not_load_the_search_model_clients() -> None:
    code = (
        "import json, sys\n"
        "import docreader.evaluation\n"
        "print(json.dumps(sorted(m for m in sys.modules if m.startswith('docreader'))))\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    ).stdout
    loaded = set(json.loads(out))
    assert not loaded & {"docreader.embedding", "docreader.reranker", "docreader.search"}


def test_search_stages_are_listed_once() -> None:
    from docreader import outcomes

    assert outcomes.SEARCH_STAGES == ("search_plain", "search_rerank")
    assert isinstance(outcomes.SEARCH_STAGES, tuple)


def _search_stage_collections(path: Path) -> list[int]:
    """Lines of module-level tuples, sets and frozensets that name a search stage."""
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    lines = []
    for node in tree.body:
        value = node.value if isinstance(node, (ast.Assign, ast.AnnAssign)) else None
        if value is None:
            continue
        collection = isinstance(value, (ast.Tuple, ast.Set)) or (
            isinstance(value, ast.Call)
            and isinstance(value.func, ast.Name)
            and value.func.id in {"frozenset", "set", "tuple"}
        )
        segment = ast.get_source_segment(source, value) or ""
        if collection and ("SEARCH_PLAIN" in segment or "search_plain" in segment):
            lines.append(node.lineno)
    return lines


def test_no_second_list_of_search_stages() -> None:
    found = {
        path.name: lines
        for path in sorted(SRC.glob("*.py"))
        if (lines := _search_stage_collections(path))
    }
    assert list(found) == ["outcomes.py"]
    assert len(found["outcomes.py"]) == 1


def _string_literals(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    }


def test_stage_names_written_out_only_in_outcomes() -> None:
    for path in sorted(SRC.glob("*.py")):
        if path.name == "outcomes.py":
            continue
        literals = _string_literals(path)
        assert "search_plain" not in literals, path.name
        assert "search_rerank" not in literals, path.name
