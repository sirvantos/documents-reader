"""The terms group on the screen «Документы и поля» (feature 18, T018, R-8, FR-005).

By the plan's decision (question 1) the screen groups by catalog sections: `work_end_date`
stands under «Сроки» with `contract_end_date`, the warranty and the security under
«Гарантия и обеспечение».
"""

from __future__ import annotations

from docreader import decisions, docview
from docreader.config import load_settings
from docreader.fieldview import load_fields, load_statuses
from docreader.render import status_word


def _table(db, cli, doc: str) -> docview.FieldsTable:
    assert cli("check").exit_code == 0
    statuses = load_statuses(db, load_settings(), doc)
    assert statuses is not None
    return docview.build_fields_table(doc, load_fields(db, 1), statuses)


def _rows(table: docview.FieldsTable, title: str) -> list[str]:
    (group,) = [g for g in table.groups if g.title == title]
    return [r.field for r in group.rows]


def test_terms_fields_stand_under_catalog_sections_after_payment(
    db, cli, terms_doc, set_terms
) -> None:
    set_terms(terms_doc)
    table = _table(db, cli, terms_doc)
    titles = [g.title for g in table.groups]
    assert titles.index("Оплата") < titles.index("Сроки") < titles.index("Гарантия и обеспечение")
    assert _rows(table, "Сроки") == ["contract_end_date", "work_end_date"]
    assert _rows(table, "Гарантия и обеспечение") == [
        "warranty_works_months",
        "performance_security_amount",
    ]
    assert sum(len(g.rows) for g in table.groups) == 16


def test_terms_rows_carry_status_like_the_prototype_rows(db, cli, terms_doc, set_terms) -> None:
    set_terms(terms_doc)
    table = _table(db, cli, terms_doc)
    stored = load_statuses(db, load_settings(), terms_doc)
    assert stored is not None
    rows = {r.field: r for g in table.groups for r in g.rows}
    for name in ("work_end_date", "warranty_works_months", "performance_security_amount"):
        assert rows[name].status == status_word(stored[name].status)
        assert rows[name].status
    assert rows["contract_end_date"].status


def test_decision_on_a_terms_field_is_in_the_screen_row(db, cli, terms_doc, set_terms) -> None:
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
    table = docview.build_fields_table(terms_doc, load_fields(db, 1), statuses)
    rows = {r.field: r for g in table.groups for r in g.rows}
    assert rows["warranty_works_months"].decision == "решение аналитика: исправлено на «60»"
    assert rows["work_end_date"].decision == ""


def test_not_found_terms_rows_are_listed(db, cli, terms_doc) -> None:
    table = _table(db, cli, terms_doc)
    assert "work_end_date" in _rows(table, "Сроки")
    assert _rows(table, "Гарантия и обеспечение") == [
        "warranty_works_months",
        "performance_security_amount",
    ]


def test_contract_without_terms_rows_has_no_warranty_section_and_no_error(
    db, cli, terms_doc
) -> None:
    db.execute(
        "DELETE FROM field_value WHERE document_id = %s AND field = ANY(%s)",
        (terms_doc, ["work_end_date", "warranty_works_months", "performance_security_amount"]),
    )
    table = _table(db, cli, terms_doc)
    assert table.message == ""
    assert "Гарантия и обеспечение" not in [g.title for g in table.groups]
    assert _rows(table, "Сроки") == ["contract_end_date"]
    assert sum(len(g.rows) for g in table.groups) == 13
