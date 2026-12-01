"""The test helper of field rows (T001) reads back through fieldview and checks.

A synthetic contract is added, read and parsed; the helper inserts the extraction, the
statuses and the decisions, and the readers of features 05, 06 and 12d see them.
"""

from __future__ import annotations

import json
from pathlib import Path

import psycopg
import pytest

from docreader import checks, fieldview
from docreader.config import Settings, load_settings
from docreader.fields import FIELD_NAMES
from tests.integration.field_rows import insert_decision, insert_extraction, insert_statuses
from tests.synthetic.make_pdfs import make_contract_ru

DOC = "D-0001"


@pytest.fixture
def settings(cli) -> Settings:  # type: ignore[no-untyped-def]
    return load_settings()


@pytest.fixture
def contract(cli, db: psycopg.Connection, tmp_path: Path) -> str:  # type: ignore[no-untyped-def]
    path = make_contract_ru(tmp_path / "contract.pdf", pages=2)
    result = cli("add", path, "--json")
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout)["files"][0]["document_id"] == DOC
    assert cli("read").exit_code == 0
    assert cli("parse").exit_code == 0
    return DOC


def _text(db: psycopg.Connection) -> str:
    return db.execute(
        "SELECT text FROM document_text WHERE document_id = %s", (DOC,)
    ).fetchone()[0]  # type: ignore[index]


def test_found_values_read_back_with_their_quotes(db, contract) -> None:  # type: ignore[no-untyped-def]
    run = insert_extraction(db, contract)
    view = fieldview.load_fields(db, 1)
    assert view.run_id == run
    assert view.state == "done"
    assert [f.field for f in view.fields] == list(FIELD_NAMES)
    text = _text(db)
    for field in view.fields:
        assert field.result == "found"
        assert field.quote is not None
        assert field.quote_start is not None and field.quote_end is not None
        assert field.quote == text[field.quote_start : field.quote_end]
        assert field.clause_id is not None
        assert not field.clause_missing
        assert field.page is not None and field.pages == [field.page]
        assert field.reason is None


@pytest.mark.parametrize(
    "variants",
    [
        {"contract_number": "not_found"},
        {"customer_name_short": "rejected", "amount_with_vat": "not_found"},
        {field: "rejected" for field in FIELD_NAMES[:3]},
    ],
)
def test_variants_read_back(db, contract, variants: dict[str, str]) -> None:  # type: ignore[no-untyped-def]
    insert_extraction(db, contract, variants=variants)
    view = fieldview.load_fields(db, 1)
    by_field = {f.field: f for f in view.fields}
    for name, variant in variants.items():
        field = by_field[name]
        assert field.result == variant
        assert field.value_text is None and field.quote is None
        assert field.clause_id is None and field.page is None and field.pages is None
        if variant == "rejected":
            assert field.reason
        else:
            assert field.reason is None
    for name in FIELD_NAMES:
        if name not in variants:
            assert by_field[name].result == "found"


def test_statuses_are_fresh_for_the_extraction(db, settings, contract) -> None:  # type: ignore[no-untyped-def]
    run = insert_extraction(db, contract)
    insert_statuses(
        db,
        settings,
        contract,
        run,
        statuses={"contract_number": ("needs_review", ("тестовая причина",), ("system_changed",))},
    )
    stored = checks.stored_status(db, contract)
    assert stored is not None
    assert not checks.is_stale(stored, extraction_run_id=run, settings=settings.checks)
    rows = dict(
        (field, (status, list(reasons), list(flags)))
        for field, status, reasons, flags in db.execute(
            "SELECT field, status, reasons, flags FROM field_status WHERE document_id = %s",
            (contract,),
        )
    )
    assert rows["contract_number"] == ("needs_review", ["тестовая причина"], ["system_changed"])
    assert rows["amount_with_vat"] == ("accepted", [], [])
    assert len(rows) == len(FIELD_NAMES)


def test_decisions_are_readable(db, contract) -> None:  # type: ignore[no-untyped-def]
    insert_extraction(db, contract)
    insert_decision(db, contract, "contract_number", "correct", value_text="тестовое значение")
    insert_decision(db, contract, "customer_name_short", "confirm")
    insert_decision(
        db, contract, "contractor_name_short", "absent", system_result="not_found"
    )
    rows = db.execute(
        "SELECT field, kind, value_text, value_normalized, system_result FROM field_decision"
        " WHERE document_id = %s ORDER BY field",
        (contract,),
    ).fetchall()
    assert rows == [
        ("contract_number", "correct", "тестовое значение", "тестовое значение", "found"),
        ("contractor_name_short", "absent", None, None, "not_found"),
        ("customer_name_short", "confirm", None, None, "found"),
    ]
