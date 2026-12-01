"""The run of the current result of each stage in `show` and `list` (feature 12d; T004).

research R-3; FR-011, SC-004. Synthetic contracts only. Written by the main session; the
implementer must not edit, weaken, skip or delete these tests (CLAUDE.md «Model routing»).
"""


from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest

from docreader import registry
from docreader.config import load_settings
from tests.integration.test_recognize import add
from tests.integration.test_recognize_reading import read
from tests.synthetic.make_pdfs import make_contract_ru


@pytest.fixture
def doc(cli, db, tmp_path: Path) -> str:
    (doc_id,), _ = add(cli, tmp_path / "contract", lambda p: make_contract_ru(p, pages=2))
    read(cli, doc_id)
    return doc_id


def reading_run(db, doc_id: str) -> tuple[int, datetime, str, str | None]:
    row = db.execute(
        "SELECT r.id, r.started_at, r.code_version, r.label FROM stage_status s"
        " JOIN run r ON r.id = s.run_id WHERE s.document_id = %s AND s.stage = 'reading'",
        (doc_id,),
    ).fetchone()
    assert row is not None, "reading has no run: the test setup is wrong"
    return row


def test_show_document_carries_the_run_of_each_stage(db, doc) -> None:
    run_id, started, version, label = reading_run(db, doc)
    shown = registry.show_document(db, load_settings(), 1)
    assert shown["stages"]["reading"]["run"] == {
        "id": run_id,
        "started_at": started.isoformat(),
        "code_version": version,
        "label": label,
    }


def test_a_stage_without_a_run_has_none(db, doc) -> None:
    shown = registry.show_document(db, load_settings(), 1)
    pending = [s for s, info in shown["stages"].items() if info["state"] == "pending"]
    assert pending, "the contract should have pending stages after read"
    for stage in pending:
        if db.execute(
            "SELECT run_id FROM stage_status WHERE document_id = %s AND stage = %s",
            (doc, stage),
        ).fetchone()[0] is None:
            assert shown["stages"][stage]["run"] is None


def test_list_rows_carry_the_same_run(db, doc) -> None:
    listed = registry.list_documents(db)[0]
    shown = registry.show_document(db, load_settings(), 1)
    assert listed["stages"]["reading"]["run"] == shown["stages"]["reading"]["run"]


def test_show_text_prints_the_run(cli, db, doc) -> None:
    run_id, started, version, _ = reading_run(db, doc)
    out = cli("show", doc).stdout
    line = next(ln for ln in out.splitlines() if ln.startswith("  Чтение: "))
    assert line.endswith(
        f"(запуск {run_id}, {started.strftime('%Y-%m-%d %H:%M')}, версия {version})"
    )


def test_show_text_prints_the_label_inside_the_brackets(cli, db, doc) -> None:
    run_id, started, version, _ = reading_run(db, doc)
    db.execute("UPDATE run SET label = 'б4' WHERE id = %s", (run_id,))
    db.commit()
    out = cli("show", doc).stdout
    line = next(ln for ln in out.splitlines() if ln.startswith("  Чтение: "))
    assert line.endswith(
        f"(запуск {run_id}, {started.strftime('%Y-%m-%d %H:%M')}, версия {version}, метка б4)"
    )


def test_show_text_stage_without_run_has_no_brackets(cli, db, doc) -> None:
    out = cli("show", doc).stdout
    for ln in out.splitlines():
        if ln.startswith("  Индексация: ") or ln.startswith("  Извлечение: "):
            assert "(запуск" not in ln


def test_show_json_has_run_per_stage(cli, db, doc) -> None:
    data = json.loads(cli("show", doc, "--json").stdout)
    assert set(data["stages"]["reading"]["run"]) == {
        "id", "started_at", "code_version", "label",
    }
