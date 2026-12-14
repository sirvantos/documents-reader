"""Showing the group «Сроки и гарантия» in `fields` and the fields view (feature 18, T018).

The synthetic contract `vat-base` goes through `extract` with scripted answers (every group
answers «не найдено»); the terms rows are then written with prepared values (`set_terms`).
"""

from __future__ import annotations

import json

import pytest

from docreader import decisions
from docreader.config import load_settings
from docreader.errors import UserError
from docreader.fields import DISPLAY_NAMES, GROUP_NAMES, TERMS_FIELDS
from docreader.fieldview import load_fields, load_statuses

TERMS_NAMES = tuple(f.name for f in TERMS_FIELDS)
SHOWN_AFTER_PAYMENT = ("contract_end_date", *TERMS_NAMES)


def test_fields_view_has_sixteen_fields_terms_after_payment(db, terms_doc) -> None:
    names = [f.field for f in load_fields(db, 1).fields]
    assert names == list(DISPLAY_NAMES)
    assert len(names) == 16
    assert tuple(names[-4:]) == SHOWN_AFTER_PAYMENT
    assert names.index("work_end_date") == names.index("retention_share") + 2


def test_found_terms_values_are_shown_like_the_prototype(db, terms_doc, set_terms) -> None:
    set_terms(terms_doc)
    by_name = {f.field: f for f in load_fields(db, 1).fields}
    months = by_name["warranty_works_months"]
    assert months.label == "гарантия на работы, месяцев"
    assert (months.result, months.value_normalized) == ("found", "24")
    assert months.quote is not None
    assert months.clause_id is not None and months.clause_id.startswith(f"{terms_doc}/")
    assert by_name["work_end_date"].value_normalized == "2027-10-31"
    assert by_name["performance_security_amount"].value_normalized == "4146474.12"


def test_not_found_terms_rows_are_shown_without_value_and_place(db, terms_doc) -> None:
    by_name = {f.field: f for f in load_fields(db, 1).fields}
    for name in TERMS_NAMES:
        row = by_name[name]
        assert row.result == "not_found"
        assert row.value_normalized is None and row.quote is None and row.clause_id is None


def test_contract_without_terms_rows_shows_thirteen_fields_without_error(db, terms_doc) -> None:
    db.execute(
        "DELETE FROM field_value WHERE document_id = %s AND field = ANY(%s)",
        (terms_doc, list(TERMS_NAMES)),
    )
    names = [f.field for f in load_fields(db, 1).fields]
    assert names == [n for n in DISPLAY_NAMES if n not in TERMS_NAMES]
    assert len(names) == 13


def test_contract_without_any_group_rows_still_shows_the_prototype(db, terms_doc) -> None:
    db.execute(
        "DELETE FROM field_value WHERE document_id = %s AND field = ANY(%s)",
        (terms_doc, list(GROUP_NAMES)),
    )
    assert len(load_fields(db, 1).fields) == 6


def test_a_missing_prototype_row_is_still_an_error(db, terms_doc) -> None:
    db.execute(
        "DELETE FROM field_value WHERE document_id = %s AND field = 'contract_end_date'",
        (terms_doc,),
    )
    with pytest.raises(UserError, match="неполные"):
        load_fields(db, 1)


def test_fields_command_prints_sixteen_rows_in_order(cli, terms_doc, set_terms) -> None:
    set_terms(terms_doc)
    assert cli("check").exit_code == 0
    result = cli("fields", terms_doc)
    assert result.exit_code == 0, result.stderr
    out = result.stdout
    for label in ("срок окончания работ", "гарантия на работы, месяцев", "обеспечение исполнения"):
        assert label in out
    assert (
        out.index("гарантийное удержание")
        < out.index("дата окончания")
        < out.index("срок окончания работ")
        < out.index("гарантия на работы, месяцев")
        < out.index("обеспечение исполнения")
    )


def test_fields_json_lists_the_terms_fields_after_payment(cli, terms_doc, set_terms) -> None:
    set_terms(terms_doc)
    result = cli("fields", terms_doc, "--json")
    assert result.exit_code == 0, result.stderr
    names = [row["field"] for row in json.loads(result.stdout)["fields"]]
    assert names == list(DISPLAY_NAMES)
    assert len(names) == 16


def test_decision_on_a_terms_field_is_shown_like_the_prototype(
    cli, db, terms_doc, set_terms
) -> None:
    # a real violation (warranty 0 months) puts the field in the queue, where a decision is open
    set_terms(terms_doc, warranty_works_months=("found", "0"))
    assert cli("check").exit_code == 0
    settings = load_settings()
    shown = decisions.current(db, settings, terms_doc, "warranty_works_months")
    decisions.decide(
        db, settings, shown,
        decisions.typed_decision(db, terms_doc, "warranty_works_months", "60", "2.1"),
    )
    statuses = load_statuses(db, settings, terms_doc)
    assert statuses is not None
    status = statuses["warranty_works_months"]
    assert (status.decision, status.decision_value, status.decision_holds) == (
        "correct", "60", True
    )
    result = cli("fields", terms_doc)
    assert result.exit_code == 0, result.stderr
    assert "решение аналитика: исправлено на «60»" in result.stdout


def test_fields_command_on_a_contract_without_terms_rows_still_works(
    cli, db, terms_doc
) -> None:
    db.execute(
        "DELETE FROM field_value WHERE document_id = %s AND field = ANY(%s)",
        (terms_doc, list(TERMS_NAMES)),
    )
    result = cli("fields", terms_doc)
    assert result.exit_code == 0, result.stderr
    assert "срок окончания работ" not in result.stdout
    assert all(label in result.stdout for label in ("срок оплаты", "дата окончания"))
