"""`eval highlight pick|load`: the SC-003 check of highlighting on the screen (feature 12b).

T016 (contracts/cli.md; data-model.md «Файл отметок SC-003»; research R-9). Field values
are inserted by the test on read synthetic contracts: found ones with real `text_span`
ranges and the current text hash, a not-found one, and one extracted from an older text.
"""

from __future__ import annotations

import csv
import hashlib
from datetime import datetime
from pathlib import Path

import psycopg
import pytest

from docreader.config import Settings, load_settings
from docreader.errors import UserError
from docreader.highlight_eval import LoadResult, load, load_lines, pick, pick_lines
from tests.integration.test_recognize import add
from tests.integration.test_recognize_reading import read
from tests.synthetic.make_pdfs import make_contract_ru

NOW = datetime(2026, 11, 29, 17, 15, 0)
FIELDS = ("contract_number", "customer_name_short", "amount_with_vat", "contract_end_date")
HEADER = ["n", "document", "field", "quote", "text_sha256", "mark"]
OLD_SHA = "e" * 64


@pytest.fixture
def settings(cli) -> Settings:
    return load_settings()


def _run(db: psycopg.Connection) -> int:
    row = db.execute(
        "INSERT INTO run (stage, code_version, settings) VALUES ('extraction', 't', '{}')"
        " RETURNING id"
    ).fetchone()
    assert row is not None
    return int(row[0])


def _found(db, doc: str, field: str, start: int, end: int, sha: str, run: int) -> None:
    text = db.execute(
        "SELECT text FROM document_text WHERE document_id = %s", (doc,)
    ).fetchone()[0]
    page = db.execute(
        "SELECT page_number FROM text_span WHERE document_id = %s AND start <= %s"
        " ORDER BY start DESC LIMIT 1",
        (doc, start),
    ).fetchone()[0]
    db.execute(
        "INSERT INTO field_value (document_id, field, result, value_text, value_normalized,"
        " quote, quote_start, quote_end, clause_key, page, pages, source_text_sha256, run_id)"
        " VALUES (%s, %s, 'found', 'x', 'x', %s, %s, %s, '1', %s, %s, %s, %s)",
        (doc, field, text[start:end], start, end, page, [page], sha, run),
    )


@pytest.fixture
def values(cli, db, tmp_path: Path) -> dict[str, list[str]]:
    """Two read contracts: 4 found values each with the current text, one not found,
    one found value from an older text. Returns the found pairs per document."""
    docs, _ = add(  # two different files: identical bytes would be one document
        cli, tmp_path / "docs",
        lambda p: make_contract_ru(p, pages=3), lambda p: make_contract_ru(p, pages=2),
    )
    assert len(set(docs)) == 2
    for doc in docs:
        read(cli, doc)
    run = _run(db)
    found: dict[str, list[str]] = {}
    for doc in docs:
        sha = db.execute(
            "SELECT text_sha256 FROM document_text WHERE document_id = %s", (doc,)
        ).fetchone()[0]
        spans = db.execute(
            "SELECT start, end_ FROM text_span WHERE document_id = %s ORDER BY start", (doc,)
        ).fetchall()
        for i, field in enumerate(FIELDS):
            _found(db, doc, field, spans[2 * i][0], spans[2 * i + 1][1], sha, run)
        db.execute(
            "INSERT INTO field_value (document_id, field, result, source_text_sha256, run_id)"
            " VALUES (%s, 'amount_without_vat', 'not_found', %s, %s)",
            (doc, sha, run),
        )
        _found(db, doc, "contractor_name_short", spans[0][0], spans[0][1], OLD_SHA, run)
        found[doc] = list(FIELDS)
    return found


def _rows(path: Path) -> list[dict[str, str]]:
    raw = path.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf"), "the file must start with a UTF-8 BOM"
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, delimiter=";")
        assert reader.fieldnames == HEADER
        return list(reader)


def _write(path: Path, rows: list[dict[str, str]], header: list[str] = HEADER) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=header, delimiter=";", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _marked(path: Path, marks: list[str]) -> list[dict[str, str]]:
    rows = _rows(path)
    for row, mark in zip(rows, marks, strict=False):
        row["mark"] = mark
    _write(path, rows)
    return rows


def _case_sha(row: dict[str, str]) -> str:
    content = ";".join(row[k] for k in HEADER[1:])
    return hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]


# --- pick ------------------------------------------------------------------------------


def test_pick_writes_the_marks_file(db, settings, values) -> None:
    result = pick(db, settings, count=5, seed=7, now=NOW)
    assert result.path == settings.data_dir / "eval" / "highlight-20261129-171500.csv"
    rows = _rows(result.path)
    assert [r["n"] for r in rows] == ["1", "2", "3", "4", "5"]
    assert (result.rows, result.candidates, result.seed) == (5, 8, 7)
    current = dict(db.execute("SELECT document_id, text_sha256 FROM document_text").fetchall())
    for row in rows:
        assert row["field"] in values[row["document"]]  # found values with the current text
        start, end = db.execute(
            "SELECT quote_start, quote_end FROM field_value WHERE document_id = %s AND field = %s",
            (row["document"], row["field"]),
        ).fetchone()
        assert row["quote"] == f"#{start}-{end}"
        assert row["text_sha256"] == current[row["document"]][:16]
        assert row["mark"] == ""
    assert len({(r["document"], r["field"]) for r in rows}) == 5
    assert result.documents == len({r["document"] for r in rows})


def test_pick_holds_no_contract_text(db, settings, values) -> None:
    result = pick(db, settings, count=30, seed=1, now=NOW)
    content = result.path.read_text(encoding="utf-8-sig")
    for (text,) in db.execute("SELECT text FROM document_text"):
        for i in range(0, max(len(text) - 21, 1)):
            assert text[i:i + 21] not in content


def test_same_seed_same_rows(db, settings, values) -> None:
    a = _rows(pick(db, settings, count=4, seed=99, now=NOW).path)
    b = _rows(pick(db, settings, count=4, seed=99, now=datetime(2026, 11, 29, 18, 0, 0)).path)
    assert a == b


def test_fewer_candidates_than_asked(db, settings, values) -> None:
    result = pick(db, settings, count=30, seed=3, now=NOW)
    assert (result.rows, result.candidates) == (8, 8)
    lines = pick_lines(result, settings)
    assert lines[0] == "Выбрано цитат: 8 из 8 найденных значений (документов: 2, зерно 3)"
    assert lines[1] == f"Файл: {result.path}"
    assert lines[2] == (
        "Откройте каждую строку на экране (docreader ui): «Документ» и «Цитата» из файла;"
        " отметьте «верно» или «неверно» в столбце mark."
    )


def test_pick_without_found_values(db, settings, cli) -> None:
    message = "Нет найденных значений полей: сначала `docreader extract`"
    with pytest.raises(UserError, match=message):
        pick(db, settings, count=30, seed=1, now=NOW)


# --- load ------------------------------------------------------------------------------


def test_load_writes_a_highlight_record(db, settings, values) -> None:
    path = pick(db, settings, count=5, seed=7, now=NOW).path
    rows = _marked(path, ["верно", "верно", "неверно", "", "Верно "])
    result = load(db, settings, path, label="b4")
    assert (result.correct, result.wrong, result.unlabeled) == (3, 1, 1)
    stage, label, metrics, from_file = db.execute(
        "SELECT stage, label, metrics, from_file FROM eval_result WHERE id = %s",
        (result.record,),
    ).fetchone()
    assert (stage, label) == ("highlight", "b4")
    assert from_file is not None and from_file.endswith("highlight-20261129-171500.csv")
    overall = metrics["overall"]
    assert overall["counts"] == {"correct": 3, "wrong": 1, "unlabeled": 1}
    assert overall["scored"] == 4
    assert overall["share"] == pytest.approx(0.75)
    cases = db.execute(
        "SELECT case_key, document_id, field, outcome, gold_sha FROM eval_case"
        " WHERE result_id = %s ORDER BY case_key",
        (result.record,),
    ).fetchall()
    expected = sorted(
        (f"{r['document']}/{r['field']}", r["document"], r["field"], outcome, _case_sha(r))
        for r, outcome in zip(rows, ["correct", "correct", "wrong", "unlabeled", "correct"],
                              strict=True)
    )
    assert cases == expected


def test_load_lines() -> None:
    assert load_lines(LoadResult(record=17, correct=28, wrong=2, unlabeled=0)) == [
        "Запись 17 (highlight): верно 28, неверно 2, не отмечено 0 — доля верных 0,93 (28 из 30)"
    ]
    assert load_lines(LoadResult(record=18, correct=20, wrong=4, unlabeled=6)) == [
        "Запись 18 (highlight): верно 20, неверно 4, не отмечено 6 — доля верных 0,83 (20 из 24)",
        "Замечание: для SC-003 нужно не меньше 30 отмеченных цитат (сейчас 24).",
    ]


def _records(db) -> int:
    return int(db.execute("SELECT count(*) FROM eval_result").fetchone()[0])


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ("unknown_mark", "строка 3"),
        ("repeat", "повтор"),
        ("changed_text", "строка 2"),
        ("unknown_document", "строка 2"),
    ],
)
def test_load_errors_write_no_record(db, settings, values, change: str, message: str) -> None:
    path = pick(db, settings, count=3, seed=5, now=NOW).path
    rows = _rows(path)
    if change == "unknown_mark":
        rows[1]["mark"] = "может быть"
    elif change == "repeat":
        rows[2]["document"], rows[2]["field"] = rows[0]["document"], rows[0]["field"]
    elif change == "changed_text":
        rows[0]["text_sha256"] = "0" * 16
    else:
        rows[0]["document"] = "D-9999"
    _write(path, rows)
    before = _records(db)
    with pytest.raises(UserError, match=message):
        load(db, settings, path, label="")
    assert _records(db) == before


def test_load_missing_file_or_column(db, settings, values, tmp_path: Path) -> None:
    with pytest.raises(UserError):
        load(db, settings, tmp_path / "nope.csv", label="")
    path = pick(db, settings, count=2, seed=5, now=NOW).path
    _write(path, _rows(path), header=HEADER[:-1])
    with pytest.raises(UserError, match="mark"):
        load(db, settings, path, label="")
    assert _records(db) == 0


# --- the record in the results table ---------------------------------------------------


def test_record_shows_in_results_show_and_compare(cli, db, settings, values) -> None:
    path = pick(db, settings, count=3, seed=5, now=NOW).path
    _marked(path, ["верно", "верно", "неверно"])
    first = load(db, settings, path, label="a").record
    _marked(path, ["верно", "верно", "верно"])
    second = load(db, settings, path, label="b").record
    results = cli("eval", "results")
    assert results.exit_code == 0, results.stderr
    line = next(ln for ln in results.stdout.splitlines() if ln.lstrip().startswith(str(first)))
    assert "выделение" in line
    assert "верно 2/3 (67%)" in line
    shown = cli("eval", "show", first)
    assert shown.exit_code == 0, shown.stderr
    assert "выделение" in shown.stdout and "Случаев по фильтру: 3" in shown.stdout
    compared = cli("eval", "compare", first, second)
    assert compared.exit_code == 0, compared.stderr


# --- the eval highlight subcommands (CLI wiring) ----------------------------------------


def _pick_path(stdout: str) -> Path:
    line = next(ln for ln in stdout.splitlines() if ln.startswith("Файл: "))
    return Path(line.removeprefix("Файл: "))


def test_cli_highlight_pick(cli, values) -> None:
    result = cli("eval", "highlight", "pick", "--count", "3", "--seed", "5")
    assert result.exit_code == 0, result.stderr
    lines = result.stdout.splitlines()
    assert lines[0].startswith("Выбрано цитат: 3 из 8")
    assert any(ln.startswith("Файл: ") for ln in lines)
    assert _pick_path(result.stdout).is_file()


def test_cli_highlight_pick_without_values(cli) -> None:
    result = cli("eval", "highlight", "pick")
    assert result.exit_code == 1
    assert "Нет найденных значений полей" in result.stderr


def test_cli_highlight_pick_count_below_one(cli, values) -> None:
    result = cli("eval", "highlight", "pick", "--count", "0")
    assert result.exit_code == 1
    assert "--count: целое ≥ 1" in result.stderr


def test_cli_highlight_load(cli, db, settings, values) -> None:
    picked = cli("eval", "highlight", "pick", "--count", "3", "--seed", "5")
    assert picked.exit_code == 0, picked.stderr
    path = _pick_path(picked.stdout)
    _marked(path, ["верно", "верно", "неверно"])
    result = cli("eval", "highlight", "load", str(path), "--label", "x")
    assert result.exit_code == 0, result.stderr
    first = result.stdout.splitlines()[0]
    assert first.startswith("Запись ")
    assert "(highlight)" in first


def test_cli_highlight_load_missing_file(cli, values, tmp_path: Path) -> None:
    result = cli("eval", "highlight", "load", str(tmp_path / "nope.csv"))
    assert result.exit_code == 1
    assert result.stderr
