"""F-028, F-030 (feature 15, T068): SQL and flows moved out of `cli.py` into their modules.

- `registry.document_ids` — the registry numbers in registry order (one query, not nine);
- `runs.set_run_details` — the model, prompt version and settings of a run, only the given ones;
- `gold.start_load` / `gold.finish_load` — the `gold_load` row of a load (gold and questions);
- `gold.load_file`, `blind.load_file` — the `eval load` and `eval blind load` flows from a path;
- `gold.write_template_file` — the template written to the data folder.

The CLI output of these commands is checked by the existing CLI tests and `compare_outputs.py`.
Written by the main session before the code (test-first): the implementer must not change it.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import psycopg
import pytest

from docreader import blind, catalog, gold, registry, runs
from docreader.errors import UserError
from docreader.stages import RunStage
from tests.integration.gold_fixtures import insert_documents

HEADER = "document_id;contract_number;amount_with_vat"


def _write_lines(path: Path, lines: list[str]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(("﻿" + "\r\n".join(lines) + "\r\n").encode("utf-8"))
    return path


# --- registry.document_ids ---------------------------------------------------------------


def test_document_ids_in_registry_order(db: psycopg.Connection) -> None:
    assert registry.document_ids(db) == []
    insert_documents(db, 3)
    assert registry.document_ids(db) == ["D-0001", "D-0002", "D-0003"]


# --- runs.set_run_details ----------------------------------------------------------------


def _run_row(db: psycopg.Connection, run_id: int) -> tuple:
    return db.execute(
        "SELECT model, prompt_version, settings FROM run WHERE id = %s", (run_id,)
    ).fetchone()


def test_set_run_details_changes_only_what_is_given(db: psycopg.Connection) -> None:
    run_id = runs.start_run(db, RunStage.EXTRACTION, {"a": 1})

    runs.set_run_details(db, run_id, model="m-1")
    assert _run_row(db, run_id) == ("m-1", None, {"a": 1})

    runs.set_run_details(db, run_id, prompt_version="p-2", settings={"b": 2})
    assert _run_row(db, run_id) == ("m-1", "p-2", {"b": 2})


# --- gold.start_load / gold.finish_load --------------------------------------------------


def test_start_and_finish_a_load(db: psycopg.Connection) -> None:
    load_id = gold.start_load(
        db, kind="questions", file_name="q.toml", file_bytes=b"x", counts={"loaded": 0}
    )
    row = db.execute(
        "SELECT kind, file_name, file_sha256, gold_sha256, counts FROM gold_load WHERE id = %s",
        (load_id,),
    ).fetchone()
    assert row == ("questions", "q.toml", hashlib.sha256(b"x").hexdigest(), "0" * 64,
                   {"loaded": 0})

    gold.finish_load(db, load_id, "a" * 64)
    assert db.execute(
        "SELECT gold_sha256 FROM gold_load WHERE id = %s", (load_id,)
    ).fetchone() == ("a" * 64,)


# --- gold.load_file ----------------------------------------------------------------------


def test_load_file_loads_a_template(db: psycopg.Connection, data_dir: Path) -> None:
    insert_documents(db, 2)
    path = _write_lines(data_dir / "template.csv", [HEADER, "D-0001;ДП-1;", "D-0002;ДП-2;"])

    parsed, report = gold.load_file(db, data_dir, path, yes=False)

    assert report.load_id is not None
    assert not report.needs_confirmation
    assert len(parsed.values) == 2
    stored = db.execute("SELECT document_id, file_name FROM gold_field f "
                        "JOIN gold_load l ON l.id = f.load_id ORDER BY document_id").fetchall()
    assert stored == [("D-0001", "template.csv"), ("D-0002", "template.csv")]


def test_load_file_writes_every_row(db: psycopg.Connection, data_dir: Path) -> None:
    insert_documents(db, 5)
    lines = [HEADER] + [f"D-{n:04d};ДП-{n};1 000,00" for n in range(1, 6)]
    path = _write_lines(data_dir / "template.csv", lines)

    gold.load_file(db, data_dir, path, yes=False)

    assert db.execute("SELECT count(*) FROM gold_field").fetchone() == (10,)


@pytest.mark.parametrize("name", ["gold.txt", "gold.xlsx"])
def test_load_file_wants_csv_or_json(db: psycopg.Connection, data_dir: Path, name: str) -> None:
    path = data_dir / name
    path.write_bytes(b"x")
    with pytest.raises(UserError, match=r"ожидается файл \.csv \(шаблон\) или \.json"):
        gold.load_file(db, data_dir, path, yes=False)


def test_load_file_missing_file(db: psycopg.Connection, data_dir: Path) -> None:
    path = data_dir / "none.csv"
    with pytest.raises(UserError, match=r"файл не читается: .*none\.csv"):
        gold.load_file(db, data_dir, path, yes=False)


def test_load_file_answers_without_build(db: psycopg.Connection, data_dir: Path) -> None:
    path = data_dir / "answers.json"
    path.write_text(json.dumps({"answers": []}), encoding="utf-8")
    with pytest.raises(gold.GoldFileError, match="в файле ответов нет поля build"):
        gold.load_file(db, data_dir, path, yes=False)


def test_load_file_answers_not_json(db: psycopg.Connection, data_dir: Path) -> None:
    path = data_dir / "answers.json"
    path.write_bytes(b"\xff\xfe not json")
    with pytest.raises(gold.GoldFileError, match="файл ответов не читается"):
        gold.load_file(db, data_dir, path, yes=False)


# --- blind.load_file ---------------------------------------------------------------------


def test_blind_load_file_wants_csv(db: psycopg.Connection, data_dir: Path) -> None:
    path = data_dir / "blind.json"
    path.write_bytes(b"{}")
    with pytest.raises(UserError, match=r"ожидается заполненный шаблон \.csv"):
        blind.load_file(db, data_dir, path, yes=False)


def test_blind_load_file_missing_file(db: psycopg.Connection, data_dir: Path) -> None:
    with pytest.raises(UserError, match=r"файл не читается: .*none\.csv"):
        blind.load_file(db, data_dir, data_dir / "none.csv", yes=False)


# --- gold.write_template_file ------------------------------------------------------------


def test_write_template_file_for_the_registry(db: psycopg.Connection, data_dir: Path) -> None:
    insert_documents(db, 2)

    written = gold.write_template_file(db, data_dir, None, None, "prototype")

    assert written.path.is_file()
    assert written.path.is_relative_to(data_dir)
    assert written.documents == 2
    assert written.fields == len(catalog.PROTOTYPE)
    assert written.path.read_bytes() == gold.write_template(
        catalog.PROTOTYPE, ["D-0001", "D-0002"]
    )


def test_write_template_file_for_chosen_documents(db: psycopg.Connection, data_dir: Path) -> None:
    insert_documents(db, 3)
    out = data_dir / "mine.csv"

    written = gold.write_template_file(db, data_dir, out, ["D-0003", "D-0001", "D-0003"], "queue1")

    assert written.path == out
    assert written.documents == 2
    assert written.fields == len(catalog.QUEUE1)
    assert out.read_bytes() == gold.write_template(catalog.QUEUE1, ["D-0001", "D-0003"])


def test_write_template_file_unknown_document(db: psycopg.Connection, data_dir: Path) -> None:
    insert_documents(db, 1)
    with pytest.raises(UserError, match="Документа нет в реестре: D-0099"):
        gold.write_template_file(db, data_dir, None, ["D-0099"], "prototype")
