"""F-032 (feature 15, T069): the long functions split, long parameter lists replaced.

Structure only (AST, no import of gradio): `screen.run` builds the page from one function per tab;
`cli._build_parser` builds by command group; `prepare_b6.main` and `pageview.open_view` are
split; `search.search` and `quickstart_b5.summarize` take a settings dataclass instead of 8–11
parameters. Behaviour is checked by the existing screen, CLI and search tests.
Written by the main session before the code (test-first): the implementer must not change it.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "docreader"

TABS = ("questions", "documents", "queue", "intake")


def _tree(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"))


def _function(path: Path, name: str) -> ast.FunctionDef:
    for node in _tree(path).body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(f"{path.name}: no module-level function {name}")


def _length(node: ast.FunctionDef) -> int:
    assert node.end_lineno is not None
    return node.end_lineno - node.lineno + 1


def _parameters(node: ast.FunctionDef) -> int:
    a = node.args
    return len(a.posonlyargs) + len(a.args) + len(a.kwonlyargs)


def test_screen_run_is_short() -> None:
    assert _length(_function(SRC / "screen.py", "run")) <= 60


@pytest.mark.parametrize("tab", TABS)
def test_each_tab_has_its_own_function(tab: str) -> None:
    names = {
        node.name
        for node in _tree(SRC / "screen.py").body
        if isinstance(node, ast.FunctionDef)
    }
    assert any(tab in name and "tab" in name for name in names), tab


def test_no_function_of_the_screen_is_huge() -> None:
    long = {
        node.name: _length(node)
        for node in ast.walk(_tree(SRC / "screen.py"))
        if isinstance(node, ast.FunctionDef) and _length(node) > 250
    }
    assert long == {}


def test_parser_built_by_command_group() -> None:
    assert _length(_function(SRC / "cli.py", "_build_parser")) <= 80


@pytest.mark.parametrize(
    ("path", "name"),
    [(ROOT / "scripts" / "prepare_b6.py", "main"), (SRC / "pageview.py", "open_view")],
)
def test_long_functions_are_split(path: Path, name: str) -> None:
    assert _length(_function(path, name)) <= 80


def test_search_takes_a_settings_object() -> None:
    assert _parameters(_function(SRC / "search.py", "search")) <= 5


def test_summarize_takes_a_settings_object() -> None:
    assert _parameters(_function(ROOT / "scripts" / "quickstart_b5.py", "summarize")) <= 2
