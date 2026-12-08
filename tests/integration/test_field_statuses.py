"""Statuses and decisions of one contract's fields, shared by `fields` and the screen
(feature 12d; T002).

research R-2; data-model.md «`fieldview.FieldStatusView`»; FR-005, FR-006, FR-009, SC-002.
Synthetic contracts; values, statuses and decisions are inserted by `field_rows.py`.
Written by the main session; the implementer must not edit, weaken, skip or delete these
tests (CLAUDE.md «Model routing»).
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import psycopg
import pytest

from docreader import fieldview
from docreader.config import Settings, load_settings
from docreader.fields import FIELD_NAMES, PROTOTYPE_FIELDS
from tests.integration.field_rows import insert_decision, insert_extraction, insert_statuses
from tests.synthetic.make_pdfs import make_contract_ru

DOC = "D-0001"
NUMBER, CUSTOMER, CONTRACTOR, NET, GROSS, END = FIELD_NAMES
LABELS = {f.name: f.label for f in PROTOTYPE_FIELDS}
NO_STATUSES = "Статусы: проверки не выполнены или устарели — docreader check D-0001"


@pytest.fixture
def settings(cli) -> Settings:  # type: ignore[no-untyped-def]
    return load_settings()


@pytest.fixture
def contract(cli, db: psycopg.Connection, tmp_path: Path) -> str:  # type: ignore[no-untyped-def]
    path = make_contract_ru(tmp_path / "contract.pdf", pages=2)
    assert cli("add", path).exit_code == 0
    assert cli("read").exit_code == 0
    assert cli("parse").exit_code == 0
    return DOC


@pytest.fixture
def checked(db, settings, contract) -> int:  # type: ignore[no-untyped-def]
    run = insert_extraction(db, DOC, variants={END: "not_found", NET: "rejected"})
    insert_statuses(
        db, settings, DOC, run,
        statuses={
            GROSS: ("needs_review", ("сумма прописью не совпадает", "НДС не сходится"), ()),
            NET: ("rejected", ("значение отклонено",), ()),
            END: ("not_found", (), ()),
            CUSTOMER: ("accepted", (), ("human_confirmed",)),
            CONTRACTOR: ("needs_review", (), ("human_corrected", "system_changed")),
        },
    )
    insert_decision(db, DOC, CUSTOMER, "confirm")
    insert_decision(db, DOC, CONTRACTOR, "correct", value_text="Исправленное Имя")
    return run


def block(out: str, field: str) -> list[str]:
    """The lines of one field in `fields` text, its own first line included."""
    lines = out.splitlines()
    starts = [
        next(i for i, ln in enumerate(lines) if ln.startswith(LABELS[name]))
        for name in FIELD_NAMES
    ]
    at = FIELD_NAMES.index(field)
    end = starts[at + 1] if at + 1 < len(starts) else len(lines)
    return [ln.strip() for ln in lines[starts[at]:end]]


# --- load_statuses ------------------------------------------------------------------------


def test_statuses_of_every_field(db, settings, checked) -> None:
    got = fieldview.load_statuses(db, settings, DOC)
    assert got is not None and set(got) == set(FIELD_NAMES)
    assert got[NUMBER] == fieldview.FieldStatusView("accepted", (), None, None, True)
    assert got[GROSS].status == "needs_review"
    assert got[GROSS].reasons == ("сумма прописью не совпадает", "НДС не сходится")
    assert got[NET].status == "rejected"
    assert got[END].status == "not_found"
    assert (got[CUSTOMER].decision, got[CUSTOMER].decision_value) == ("confirm", None)
    assert got[CUSTOMER].decision_holds is True
    assert (got[CONTRACTOR].decision, got[CONTRACTOR].decision_value) == (
        "correct", "Исправленное Имя",
    )
    assert got[CONTRACTOR].decision_holds is False  # flag system_changed
    # feature 12e (T008): the flags and the normalised decision value, for `Shown`
    assert "system_changed" in got[CONTRACTOR].flags
    assert got[CONTRACTOR].decision_normalized is not None
    assert got[CUSTOMER].decision_normalized is None
    stored = dict(db.execute(
        "SELECT field, flags FROM field_status WHERE document_id = %s", (DOC,)).fetchall())
    assert {f: v.flags for f, v in got.items()} == {f: tuple(v) for f, v in stored.items()}


def test_no_statuses_without_checks(db, settings, contract) -> None:
    insert_extraction(db, DOC)
    assert fieldview.load_statuses(db, settings, DOC) is None


def test_statuses_of_another_extraction_are_stale(db, settings, contract) -> None:
    first = insert_extraction(db, DOC)
    insert_statuses(db, settings, DOC, first)
    insert_extraction(db, DOC)  # a newer extraction replaces the values
    assert fieldview.load_statuses(db, settings, DOC) is None


def test_statuses_of_another_rules_version_are_stale(db, settings, checked) -> None:
    db.execute("UPDATE field_status SET checks_version = 'old' WHERE document_id = %s", (DOC,))
    assert fieldview.load_statuses(db, settings, DOC) is None


def test_statuses_of_other_settings_are_stale(db, settings, checked) -> None:
    other = replace(settings, checks=replace(settings.checks, vat_rate="0.10"))
    assert fieldview.load_statuses(db, other, DOC) is None


def test_fields_view_has_the_text_sum(db, checked) -> None:
    row = db.execute(
        "SELECT text_sha256 FROM document_text WHERE document_id = %s", (DOC,)
    ).fetchone()
    assert fieldview.load_fields(db, 1).text_sha256 == row[0]


# --- docreader fields -------------------------------------------------------------------


def test_fields_text_has_a_status_line_per_field(cli, checked) -> None:
    out = cli("fields", DOC).stdout
    assert "статус: принято" in block(out, NUMBER)
    assert "статус: требует просмотра — сумма прописью не совпадает; НДС не сходится" in (
        block(out, GROSS)
    )
    assert "статус: отклонено — значение отклонено" in block(out, NET)
    assert "статус: не найдено" in block(out, END)
    assert sum(ln.strip().startswith("статус: ") for ln in out.splitlines()) == 6
    assert NO_STATUSES not in out


def test_fields_text_has_the_decisions(cli, checked) -> None:
    out = cli("fields", DOC).stdout
    assert "решение аналитика: подтверждено" in block(out, CUSTOMER)
    assert (
        "решение аналитика: исправлено на «Исправленное Имя» — принято на прежнем значении "
        "системы и не действует"
    ) in block(out, CONTRACTOR)
    assert not any(ln.startswith("решение аналитика") for ln in block(out, NUMBER))


def test_fields_text_absent_decision(cli, db, settings, contract) -> None:
    run = insert_extraction(db, DOC)
    insert_statuses(db, settings, DOC, run,
                    statuses={END: ("not_found", (), ("human_absent",))})
    insert_decision(db, DOC, END, "absent")
    assert "решение аналитика: в договоре нет" in block(cli("fields", DOC).stdout, END)


def test_fields_text_without_statuses(cli, db, contract) -> None:
    insert_extraction(db, DOC)
    out = cli("fields", DOC).stdout
    lines = out.splitlines()
    assert lines[1] == NO_STATUSES or lines[2] == NO_STATUSES
    assert not any(ln.strip().startswith("статус: ") for ln in lines)


def test_fields_json_has_status_and_text_sum(cli, checked) -> None:
    data = json.loads(cli("fields", DOC, "--json").stdout)
    assert len(data["text_sha256"]) == 64
    by_field = {f["field"]: f for f in data["fields"]}
    assert by_field[NUMBER]["status"] == {
        "status": "accepted", "reasons": [], "decision": None, "decision_value": None,
        "decision_holds": True, "flags": [], "decision_normalized": None,
    }
    assert by_field[CONTRACTOR]["status"]["decision_holds"] is False


def test_fields_json_without_statuses(cli, db, contract) -> None:
    insert_extraction(db, DOC)
    data = json.loads(cli("fields", DOC, "--json").stdout)
    assert all(f["status"] is None for f in data["fields"])
