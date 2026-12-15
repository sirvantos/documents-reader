"""Backfill of the group «Сроки и гарантия» (feature 18, T017; data-model «Дозаполнение»).

A contract extracted before feature 18 has the prototype rows and the groups «НДС и валюта»
and «Оплата», checked, with analyst decisions, and no rows of `terms`; the tests make that
state by deleting the three rows after a full extraction. `extract` without arguments (and
`process`) asks only the request «Сроки и гарантия»; the rows, checks, statuses and decisions
of the other parts stay as they were (FR-004, FR-005, scenario 4.1).
"""

from __future__ import annotations

from typing import Any

import httpx2
import psycopg
import pytest
from psycopg import sql

from docreader import decisions, extraction, llm, pipeline
from docreader.config import load_settings
from docreader.extraction_groups import GROUPS, PAYMENT, TERMS, ExtractionGroup
from docreader.fields import EXTRACTED_NAMES, TERMS_FIELDS
from docreader.pipeline import ProcessRequest
from docreader.stages import Stage
from tests.fakes.embedding import HashEmbedder
from tests.fakes.llm import ScriptedModel
from tests.integration.check_fixtures import CONTRACTOR, CUSTOMER, END_2027, WITHOUT_1M
from tests.integration.extraction_fixtures import NOT_FOUND, answer, field, terms

# taken at import, before any test replaces it with a fake
_REAL_LOAD_CLIENT = llm.load_client

TERMS_ONLY = tuple(f.name for f in TERMS_FIELDS)
OTHERS = tuple(name for name in EXTRACTED_NAMES if name not in TERMS_ONLY)
_TABLES = ("field_value", "field_decision", "field_check", "field_status")
_EARLIER_PIECE = "НДС и валюта: тестовая причина прежнего запуска"
# a date the quote does not hold: the program rejects it («не подтверждено цитатой»)
_UNCONFIRMED = terms(
    work_end_date=field("31 декабря 2030 г.", "действует до «31» декабря 2027 г.", "5.1")
)


def _snapshot(db, doc: str, names: tuple[str, ...]) -> tuple[list[tuple[Any, ...]], ...]:
    return tuple(
        db.execute(
            sql.SQL(
                "SELECT * FROM {} WHERE document_id = %s AND field = ANY(%s) ORDER BY 1, 2, 3"
            ).format(sql.Identifier(table)),
            (doc, list(names)),
        ).fetchall()
        for table in _TABLES
    )


def _checks(db, doc: str) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]]]:
    """`field_check` and `field_status` of the other fields without run ids (no time columns)."""
    params = (doc, list(OTHERS))
    return (
        db.execute(
            "SELECT field, rule, outcome, reason FROM field_check"
            " WHERE document_id = %s AND field = ANY(%s) ORDER BY field, rule",
            params,
        ).fetchall(),
        db.execute(
            "SELECT field, status, reasons, flags, checks_version, settings_sha256"
            " FROM field_status WHERE document_id = %s AND field = ANY(%s) ORDER BY field",
            params,
        ).fetchall(),
    )


def _results(db, doc: str) -> dict[str, str]:
    return dict(
        db.execute(
            "SELECT field, result FROM field_value WHERE document_id = %s AND field = ANY(%s)",
            (doc, list(TERMS_ONLY)),
        ).fetchall()
    )


def _stage(db, doc: str) -> tuple[str, str | None]:
    return db.execute(
        "SELECT state, reason FROM stage_status WHERE document_id = %s AND stage = 'extraction'",
        (doc,),
    ).fetchone()


def _drop_terms(db, doc: str) -> None:
    """The state of a contract extracted and checked before feature 18: no `terms` rows."""
    with db.transaction():
        for table in _TABLES:
            db.execute(
                sql.SQL("DELETE FROM {} WHERE document_id = %s AND field = ANY(%s)").format(
                    sql.Identifier(table)
                ),
                (doc, list(TERMS_ONLY)),
            )


def _fail_rows(db, doc: str, names: tuple[str, ...]) -> None:
    db.execute(
        "UPDATE field_value SET result = 'failed', value_text = NULL, value_normalized = NULL,"
        " quote = NULL, quote_start = NULL, quote_end = NULL, clause_key = NULL, page = NULL,"
        " pages = NULL, proposed_value = NULL, proposed_quote = NULL, proposed_clause = NULL,"
        " reason = 'сбой' WHERE document_id = %s AND field = ANY(%s)",
        (doc, list(names)),
    )


def _decide(db, doc: str, name: str, text: str) -> None:
    """A correction taken as on the screen: the field as shown, then `decisions.decide`,
    which stores the decision and recomputes the document's statuses."""
    settings = load_settings()
    shown = decisions.current(db, settings, doc, name)
    decisions.decide(db, settings, shown, decisions.typed_decision(db, doc, name, text, "2.1"))


# the prototype answer without the price with VAT: a required field, so it waits for review
_NO_WITH_VAT = answer(
    contract_number=field("№ В-01/2026", "ДОГОВОР ПОДРЯДА № В-01/2026", "преамбула"),
    customer_name_short=CUSTOMER,
    contractor_name_short=CONTRACTOR,
    amount_without_vat=WITHOUT_1M,
    amount_with_vat=NOT_FOUND,
    contract_end_date=END_2027,
)


@pytest.fixture
def earlier(cli, db, use_model, terms_doc: str) -> str:
    """`vat-base` extracted with every group, checked, decided on, then its `terms` rows gone."""
    use_model(ScriptedModel(_NO_WITH_VAT))
    assert cli("extract", terms_doc).exit_code == 0
    assert set(_results(db, terms_doc)) == set(TERMS_ONLY)
    assert cli("check").exit_code == 0
    _decide(db, terms_doc, "amount_with_vat", "1 200 000,00")
    _drop_terms(db, terms_doc)
    return terms_doc


# --- which documents wait for `terms` ------------------------------------------------------


def test_fully_extracted_contract_is_not_due(db, terms_doc) -> None:
    assert extraction.backfill_due(db) == {}
    assert pipeline._candidates(db, {terms_doc})[Stage.EXTRACTION] is False


def test_contract_without_terms_rows_waits_for_terms_alone(db, earlier) -> None:
    assert extraction.backfill_due(db) == {earlier: [TERMS]}
    assert extraction.backfill_due(db, [earlier]) == {earlier: [TERMS]}


def test_failed_terms_rows_count_as_missing(db, terms_doc) -> None:
    _fail_rows(db, terms_doc, TERMS_ONLY)
    assert extraction.backfill_due(db) == {terms_doc: [TERMS]}


def test_one_terms_row_not_failed_is_enough(db, terms_doc) -> None:
    _fail_rows(db, terms_doc, TERMS_ONLY[:2])
    assert extraction.backfill_due(db) == {}


def test_failed_prototype_is_not_a_backfill(db, earlier) -> None:
    _fail_rows(db, earlier, ("contract_number",))
    assert extraction.backfill_due(db) == {}


def test_pending_stage_is_not_a_backfill(db, earlier) -> None:
    db.execute(
        "UPDATE stage_status SET state = 'pending', reason = NULL"
        " WHERE document_id = %s AND stage = 'extraction'",
        (earlier,),
    )
    assert extraction.backfill_due(db) == {}


def test_terms_and_payment_missing_wait_together_in_request_order(db, earlier) -> None:
    db.execute("DELETE FROM field_decision WHERE document_id = %s", (earlier,))
    db.execute(
        "DELETE FROM field_value WHERE document_id = %s AND field = ANY(%s)",
        (earlier, [f.name for f in PAYMENT.fields]),
    )
    due: list[ExtractionGroup] = [g for g in GROUPS if g in (PAYMENT, TERMS)]
    assert extraction.backfill_due(db) == {earlier: due}


# --- the run ------------------------------------------------------------------------------


def test_extract_asks_only_the_terms_request(cli, db, use_model, earlier) -> None:
    kept = _snapshot(db, earlier, OTHERS)
    assert kept[1], "the fixture must leave decisions on earlier fields"
    assert kept[2] and kept[3], "the fixture must leave check rows and statuses"
    model = use_model(ScriptedModel(strict_vat=True, strict_payment=True))
    result = cli("extract")
    assert result.exit_code == 0, result.stderr
    assert model.kinds == ["terms", "terms"]  # nothing in the sections → once over the text
    assert model.requests == [] and model.vat_requests == [] and model.payment_requests == []
    assert _snapshot(db, earlier, OTHERS) == kept
    assert _results(db, earlier) == dict.fromkeys(TERMS_ONLY, "not_found")
    assert extraction.backfill_due(db) == {}


def test_backfill_adds_its_reason_and_keeps_the_earlier_pieces(cli, db, use_model, earlier):
    db.execute(
        "UPDATE stage_status SET state = 'needs_review', reason = %s"
        " WHERE document_id = %s AND stage = 'extraction'",
        (_EARLIER_PIECE, earlier),
    )
    kept = _snapshot(db, earlier, OTHERS)
    use_model(ScriptedModel(terms=(_UNCONFIRMED,), strict_vat=True, strict_payment=True))
    assert cli("extract").exit_code == 0
    assert _results(db, earlier)["work_end_date"] == "rejected"
    state, reason = _stage(db, earlier)
    assert state == "needs_review"
    assert reason is not None
    assert _EARLIER_PIECE in reason
    assert "Сроки и гарантия: " in reason
    assert _snapshot(db, earlier, OTHERS) == kept


def test_failed_terms_backfill_keeps_the_other_parts(cli, db, use_model, earlier) -> None:
    kept = _snapshot(db, earlier, OTHERS)
    refused = httpx2.Response(400, json={"error": "bad"})
    use_model(ScriptedModel(terms=(refused,), strict_vat=True, strict_payment=True))
    assert cli("extract").exit_code == 0
    assert set(_results(db, earlier).values()) == {"failed"}
    state, reason = _stage(db, earlier)
    assert state == "failed"
    assert reason is not None and "Сроки и гарантия: " in reason
    assert "Оплата: " not in reason and "НДС и валюта: " not in reason
    assert _snapshot(db, earlier, OTHERS) == kept
    assert extraction.backfill_due(db) == {earlier: [TERMS]}

    model = use_model(ScriptedModel(strict_vat=True, strict_payment=True))
    assert cli("extract").exit_code == 0
    assert set(model.kinds) == {"terms"}
    assert set(_results(db, earlier).values()) == {"not_found"}
    assert "Сроки и гарантия: " not in (_stage(db, earlier)[1] or "")
    assert _snapshot(db, earlier, OTHERS) == kept


def test_failed_prototype_is_not_reset_by_the_backfill(cli, db, use_model, earlier) -> None:
    _fail_rows(db, earlier, ("contract_number",))
    db.execute(
        "UPDATE stage_status SET state = 'done', reason = NULL"
        " WHERE document_id = %s AND stage = 'extraction'",
        (earlier,),
    )
    model = use_model(ScriptedModel(strict_vat=True, strict_payment=True))
    assert cli("extract").exit_code == 0
    assert model.kinds == []
    assert _results(db, earlier) == {}
    (result,) = db.execute(
        "SELECT result FROM field_value WHERE document_id = %s AND field = 'contract_number'",
        (earlier,),
    ).fetchone()
    assert result == "failed"


# --- process and the lock ------------------------------------------------------------------


def test_process_counts_missing_terms_as_extraction_work(db, earlier) -> None:
    assert pipeline._candidates(db, None)[Stage.EXTRACTION] is True
    assert pipeline._candidates(db, {earlier})[Stage.EXTRACTION] is True


def test_process_stops_with_code_2_here(cli, db, earlier, monkeypatch) -> None:
    monkeypatch.setattr(llm, "load_client", _REAL_LOAD_CLIENT)  # DOCREADER_FORBID_MODELS=1
    result = cli("process")
    assert result.exit_code == 2, result.stdout + result.stderr
    assert "Остановлено на этапе «Извлечение»" in result.stdout
    assert _results(db, earlier) == {}


def test_process_backfills_the_terms_group(db, use_model, use_embedder, earlier) -> None:
    kept = _snapshot(db, earlier, OTHERS)
    checked = _checks(db, earlier)
    model = use_model(ScriptedModel(strict_vat=True, strict_payment=True))
    use_embedder(HashEmbedder())
    pipeline.process(db, load_settings(), ProcessRequest())
    assert set(model.kinds) == {"terms"}
    assert _results(db, earlier) == dict.fromkeys(TERMS_ONLY, "not_found")
    # `process` reruns the checks under a new run id: values and decisions stay whole,
    # the checks and statuses of the other fields stay but for their run ids
    assert _snapshot(db, earlier, OTHERS)[:2] == kept[:2]
    assert _checks(db, earlier) == checked


@pytest.mark.parametrize("command", ["extract", "process"])
def test_second_run_at_once_is_refused(cli, db, database_url, earlier, command) -> None:
    with psycopg.connect(database_url, autocommit=True) as holder:
        got = holder.execute("SELECT pg_try_advisory_lock(%s)", (pipeline.PROCESS_LOCK_KEY,))
        assert got.fetchone()[0] is True
        result = cli(command)
    assert result.exit_code == 1
    assert pipeline.BUSY in result.stderr
    assert _results(db, earlier) == {}
