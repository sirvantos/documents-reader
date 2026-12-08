"""`docreader eval review-time` — the SC-004 measurement in the results table (12e, T018).

research R-9; contracts/review.md §5; data-model.md «`eval_result.stage`». Written by the
main session; the implementer must not edit, weaken, skip or delete these tests.
"""

from __future__ import annotations

import json

import pytest

ARGS = ("--values", "30", "--screen", "4:30", "--page", "9:00")
METRICS = {
    "values": 30, "screen_seconds": 270, "page_seconds": 540,
    "screen_per_value": 9.0, "page_per_value": 18.0, "ratio": 0.5,
}


def _records(db) -> list[tuple]:  # type: ignore[no-untyped-def]
    return db.execute(
        "SELECT id, stage, label, metrics, provenance FROM eval_result ORDER BY id"
    ).fetchall()


def test_writes_one_record(cli, db) -> None:  # type: ignore[no-untyped-def]
    result = cli("eval", "review-time", *ARGS, "--label", "12e")
    assert result.exit_code == 0, result.stderr
    rows = _records(db)
    assert len(rows) == 1
    record, stage, label, metrics, provenance = rows[0]
    assert (stage, label) == ("review_time", "12e")
    assert metrics == METRICS
    assert provenance.get("code_version")
    assert db.execute("SELECT count(*) FROM eval_case").fetchone()[0] == 0
    assert result.stdout.splitlines() == [
        f"Запись {record}: этап review_time, метка «12e»",
        "Значений: 30",
        "Экран: 4:30 (270 с), 9.0 с на значение",
        "Страница очереди: 9:00 (540 с), 18.0 с на значение",
        "Отношение экран/страница: 0.50",
    ]


def test_json(cli, db) -> None:  # type: ignore[no-untyped-def]
    result = cli("eval", "review-time", *ARGS, "--json")
    assert result.exit_code == 0, result.stderr
    data = json.loads(result.stdout)
    record = _records(db)[0][0]
    assert data == {"id": record, "label": "", **METRICS}


@pytest.mark.parametrize(
    "args",
    [
        ("--values", "0", "--screen", "4:30", "--page", "9:00"),
        ("--values", "30", "--screen", "0:00", "--page", "9:00"),
        ("--values", "30", "--screen", "4:30", "--page", "9:61"),
        ("--values", "30", "--screen", "четыре", "--page", "9:00"),
    ],
)
def test_bad_input_writes_nothing(cli, db, args: tuple[str, ...]) -> None:  # type: ignore[no-untyped-def]
    result = cli("eval", "review-time", *args)
    assert result.exit_code == 1
    assert result.stderr.strip()
    assert "Traceback" not in result.stderr
    assert _records(db) == []


def test_results_and_show(cli, db) -> None:  # type: ignore[no-untyped-def]
    assert cli("eval", "review-time", *ARGS, "--label", "12e").exit_code == 0
    record = _records(db)[0][0]
    results = cli("eval", "results")
    assert results.exit_code == 0, results.stderr
    line = next(ln for ln in results.stdout.splitlines() if ln.lstrip().startswith(str(record)))
    assert "время просмотра" in line
    assert "0.50" in line
    shown = cli("eval", "show", record)
    assert shown.exit_code == 0, shown.stderr
    assert "время просмотра" in shown.stdout
    assert "screen_per_value" in shown.stdout or "9.0" in shown.stdout
