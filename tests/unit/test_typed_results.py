"""F-033 (feature 15, T070): results between modules have named types, SQL rows are read by name.

- `checks.CheckReport.totals`, `CheckReport.to_json` and `CheckSummary.to_json` return a
  `TypedDict` (as T054 did for the stage results), not a bare `dict`;
- a query that always returns one row goes through `db.fetch_row` (a row or an error), not
  `fetchone()` with `# type: ignore[index]` or `assert row is not None`;
- `checks.py`, `evaluation.py` and `checks_eval.py` read their SQL rows by name (a `NamedTuple`,
  unpacking or a row factory), not `row[3]`.

The JSON these produce is unchanged (existing tests of `check --json` and `eval`).
Written by the main session before the code (test-first): the implementer must not change it.
"""

from __future__ import annotations

import ast
import typing
from pathlib import Path

import pytest

from docreader import checks

SRC = Path(__file__).resolve().parents[2] / "src" / "docreader"


def _is_typed_dict(tp: object) -> bool:
    return typing.is_typeddict(tp)


def test_check_report_totals_is_typed() -> None:
    fget = checks.CheckReport.totals.fget
    assert fget is not None
    assert _is_typed_dict(typing.get_type_hints(fget)["return"])


@pytest.mark.parametrize("cls", [checks.CheckReport, checks.CheckSummary])
def test_to_json_is_typed(cls: type) -> None:
    assert _is_typed_dict(typing.get_type_hints(cls.to_json)["return"])


def test_typed_totals_keep_the_keys() -> None:
    report = checks.CheckReport(run_id=1)
    assert set(report.totals) == {"checked", "skipped", "fields"}
    assert set(report.to_json()) == {"run_id", "checks_version", "documents", "totals"}


def test_single_rows_go_through_fetch_row() -> None:
    offenders = []
    for path in sorted(SRC.glob("*.py")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if "type: ignore[index]" in line or "assert row is not None" in line:
                offenders.append(f"{path.name}:{number}")
    assert offenders == []


def _row_subscripts(path: Path) -> list[int]:
    """Lines where a name containing «row» is subscripted by an integer literal."""
    lines = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if (
            isinstance(node, ast.Subscript)
            and isinstance(node.value, ast.Name)
            and "row" in node.value.id
            and isinstance(node.slice, ast.Constant)
            and isinstance(node.slice.value, int)
        ):
            lines.append(node.lineno)
    return lines


@pytest.mark.parametrize("name", ["checks.py", "evaluation.py", "checks_eval.py"])
def test_sql_rows_read_by_name(name: str) -> None:
    assert _row_subscripts(SRC / name) == []
