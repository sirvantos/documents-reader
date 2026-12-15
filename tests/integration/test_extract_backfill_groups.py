"""Backfill by groups (feature 17, T018; research R-1, data-model «Дозаполнение»).

A contract extracted before feature 17 has the prototype rows and the group «НДС и валюта»
and no rows of «Оплата»; the test makes that state by deleting the group's rows after a
full extraction. `extract` without arguments (and `process`) asks only the missing groups,
together; the prototype rows, the rows of groups already extracted and the analyst's
decisions stay byte for byte (FR-004, scenario 4.1).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx2
import pytest
from psycopg import sql

from docreader import decisions, extraction, pipeline
from docreader.config import load_settings
from docreader.extraction_groups import GROUPS, PAYMENT, TERMS, VAT, ExtractionGroup
from docreader.fields import EXTRACTED_NAMES, VAT_NAMES
from docreader.fields import FIELD_NAMES as PROTOTYPE_NAMES
from docreader.pipeline import ProcessRequest
from docreader.stages import Stage
from tests.fakes.embedding import HashEmbedder
from tests.fakes.llm import ScriptedModel
from tests.integration.extraction_fixtures import NOT_FOUND
from tests.integration.test_check_vat import _prototype
from tests.integration.test_extract_vat_group import BASE_GROUP, add_vat, extract

PAYMENT_NAMES = tuple(f.name for f in PAYMENT.fields)
PROTOTYPE = _prototype("В-01/2026", amount_with_vat=NOT_FOUND)


def _rows(db, doc: str, table: str, fields: tuple[str, ...]) -> list[tuple[Any, ...]]:
    query = sql.SQL(
        "SELECT * FROM {} WHERE document_id = %s AND field = ANY(%s) ORDER BY field"
    ).format(sql.Identifier(table))
    return db.execute(query, (doc, list(fields))).fetchall()


def _results(db, doc: str, names: tuple[str, ...]) -> dict[str, str]:
    return {
        field: result
        for field, result in db.execute(
            "SELECT field, result FROM field_value WHERE document_id = %s AND field = ANY(%s)",
            (doc, list(names)),
        )
    }


def _stage(db, doc: str) -> tuple[str, str | None]:
    return db.execute(
        "SELECT state, reason FROM stage_status WHERE document_id = %s AND stage = 'extraction'",
        (doc,),
    ).fetchone()


def _drop(db, doc: str, *groups: ExtractionGroup) -> None:
    names = [f.name for g in groups for f in g.fields]
    db.execute(
        "DELETE FROM field_value WHERE document_id = %s AND field = ANY(%s)", (doc, names)
    )


def _snapshot(db, doc: str, names: tuple[str, ...]) -> tuple[list, list, list, list]:
    return tuple(  # type: ignore[return-value]  # fixed-length tuple of four row lists
        _rows(db, doc, table, names)
        for table in ("field_value", "field_decision", "field_check", "field_status")
    )


@pytest.fixture
def full(cli, db, use_model, tmp_path: Path) -> str:
    """A contract extracted with every group, checked, with a decision on a prototype field."""
    (doc,) = add_vat(cli, tmp_path / "in", "vat-base")
    extract(cli, use_model, doc, BASE_GROUP, prototype=PROTOTYPE)
    assert set(_results(db, doc, EXTRACTED_NAMES)) == set(EXTRACTED_NAMES)
    assert cli("check").exit_code == 0
    settings = load_settings()
    shown = decisions.current(db, settings, doc, "amount_with_vat")
    decisions.decide(
        db, settings, shown,
        decisions.typed_decision(db, doc, "amount_with_vat", "1 200 000,00", "2.1"),
    )
    return doc


# --- which groups wait -----------------------------------------------------------------


def test_fully_extracted_contract_is_not_due(db, full) -> None:
    assert extraction.backfill_due(db) == {}
    assert pipeline._candidates(db, {full})[Stage.EXTRACTION] is False


def test_missing_payment_group_is_due_alone(db, full) -> None:
    _drop(db, full, PAYMENT)
    assert extraction.backfill_due(db) == {full: [PAYMENT]}


def test_missing_groups_are_due_together_in_request_order(db, full) -> None:
    _drop(db, full, PAYMENT, VAT, TERMS)
    assert extraction.backfill_due(db) == {full: list(GROUPS)}


def test_only_limits_the_due_documents(db, full) -> None:
    _drop(db, full, PAYMENT)
    assert extraction.backfill_due(db, [full]) == {full: [PAYMENT]}
    assert extraction.backfill_due(db, ["D-9999"]) == {}
    assert extraction.backfill_due(db, set()) == {}


def test_failed_group_rows_count_as_missing(db, full) -> None:
    db.execute(
        "UPDATE field_value SET result = 'failed', value_text = NULL, value_normalized = NULL,"
        " quote = NULL, quote_start = NULL, quote_end = NULL, clause_key = NULL, page = NULL,"
        " pages = NULL, proposed_value = NULL, proposed_quote = NULL, proposed_clause = NULL,"
        " reason = 'сбой' WHERE document_id = %s AND field = ANY(%s)",
        (full, list(PAYMENT_NAMES)),
    )
    assert extraction.backfill_due(db) == {full: [PAYMENT]}


def test_failed_prototype_is_not_a_backfill(db, full) -> None:
    _drop(db, full, PAYMENT)
    db.execute(
        "UPDATE field_value SET result = 'failed', value_text = NULL, value_normalized = NULL,"
        " quote = NULL, quote_start = NULL, quote_end = NULL, clause_key = NULL, page = NULL,"
        " pages = NULL, proposed_value = NULL, proposed_quote = NULL, proposed_clause = NULL,"
        " reason = 'сбой' WHERE document_id = %s AND field = 'contract_number'",
        (full,),
    )
    assert extraction.backfill_due(db) == {}


def test_pending_stage_is_not_a_backfill(db, full) -> None:
    _drop(db, full, PAYMENT)
    db.execute(
        "UPDATE stage_status SET state = 'pending', reason = NULL"
        " WHERE document_id = %s AND stage = 'extraction'",
        (full,),
    )
    assert extraction.backfill_due(db) == {}


def test_no_prototype_rows_is_not_a_backfill(db, full) -> None:
    db.execute("DELETE FROM field_decision WHERE document_id = %s", (full,))
    _drop(db, full, PAYMENT)
    db.execute(
        "DELETE FROM field_value WHERE document_id = %s AND field = ANY(%s)",
        (full, list(PROTOTYPE_NAMES)),
    )
    assert extraction.backfill_due(db) == {}


def test_group_names_come_from_the_groups_not_a_copy_in_sql() -> None:
    # the old constant query with the three VAT names is gone (research R-1)
    for group in GROUPS:
        for spec in group.fields:
            assert f"'{spec.name}'" not in extraction._GROUP_DUE


# --- the run -----------------------------------------------------------------------------


def test_extract_asks_only_the_missing_payment_group(cli, db, use_model, full) -> None:
    _drop(db, full, PAYMENT)
    kept = _snapshot(db, full, PROTOTYPE_NAMES + VAT_NAMES)
    assert kept[1], "the fixture must leave a decision on a prototype field"
    assert kept[2] and kept[3], "the fixture must leave check rows and statuses"
    model = use_model(ScriptedModel(strict_vat=True))
    result = cli("extract")
    assert result.exit_code == 0, result.stderr
    assert model.requests == [] and model.vat_requests == []
    assert model.payment_requests
    assert set(model.kinds) == {"payment"}
    assert _snapshot(db, full, PROTOTYPE_NAMES + VAT_NAMES) == kept
    assert set(_results(db, full, PAYMENT_NAMES).values()) == {"not_found"}
    assert extraction.backfill_due(db) == {}


def test_extract_asks_both_missing_groups_in_one_run(cli, db, use_model, full) -> None:
    _drop(db, full, PAYMENT, VAT)
    kept = _snapshot(db, full, PROTOTYPE_NAMES)
    model = use_model(ScriptedModel(vat=(BASE_GROUP,), strict_vat=True))
    assert cli("extract").exit_code == 0
    assert model.requests == []
    assert len(model.vat_requests) == 1
    assert model.payment_requests
    # «НДС и валюта» before «Оплата», as in GROUPS
    assert model.kinds[0] == "vat" and set(model.kinds[1:]) == {"payment"}
    assert _snapshot(db, full, PROTOTYPE_NAMES) == kept
    assert set(_results(db, full, VAT_NAMES).values()) == {"found"}
    assert set(_results(db, full, PAYMENT_NAMES).values()) == {"not_found"}
    assert extraction.backfill_due(db) == {}


def test_nothing_to_backfill_sends_nothing(cli, db, use_model, full) -> None:
    model = use_model(ScriptedModel(strict_vat=True, strict_payment=True))
    assert cli("extract").exit_code == 0
    assert model.kinds == []


def test_failed_payment_backfill_keeps_the_other_parts(cli, db, use_model, full) -> None:
    _drop(db, full, PAYMENT)
    kept = _snapshot(db, full, PROTOTYPE_NAMES + VAT_NAMES)
    model = use_model(
        ScriptedModel(payment=(httpx2.Response(400, json={"error": "bad"}),), strict_vat=True)
    )
    assert cli("extract").exit_code == 0
    assert model.requests == [] and model.vat_requests == []
    assert set(_results(db, full, PAYMENT_NAMES).values()) == {"failed"}
    state, reason = _stage(db, full)
    assert state == "failed"
    assert reason is not None and "Оплата: " in reason
    assert "НДС и валюта: " not in reason
    assert _snapshot(db, full, PROTOTYPE_NAMES + VAT_NAMES) == kept
    assert extraction.backfill_due(db) == {full: [PAYMENT]}

    model = use_model(ScriptedModel(strict_vat=True))
    assert cli("extract").exit_code == 0
    assert set(model.kinds) == {"payment"}
    assert set(_results(db, full, PAYMENT_NAMES).values()) == {"not_found"}
    assert "Оплата: " not in (_stage(db, full)[1] or "")
    assert _snapshot(db, full, PROTOTYPE_NAMES + VAT_NAMES) == kept


def test_explicit_selection_asks_every_request(cli, db, use_model, full) -> None:
    _drop(db, full, PAYMENT)
    model = use_model(ScriptedModel(PROTOTYPE, vat=(BASE_GROUP,), strict_vat=True))
    assert cli("extract", full).exit_code == 0
    assert len(model.requests) == 1
    assert len(model.vat_requests) == 1
    assert model.payment_requests


# --- process -----------------------------------------------------------------------------


def test_process_counts_a_missing_payment_group_as_extraction_work(db, full) -> None:
    _drop(db, full, PAYMENT)
    assert pipeline._candidates(db, None)[Stage.EXTRACTION] is True
    assert pipeline._candidates(db, {full})[Stage.EXTRACTION] is True


def test_process_checks_the_language_model_before_the_backfill(
    cli, db, use_model, full
) -> None:
    _drop(db, full, PAYMENT)
    use_model(ScriptedModel(models_error=httpx2.ConnectError("down")))
    result = cli("process")
    assert result.exit_code == 2, result.stdout + result.stderr
    assert _results(db, full, PAYMENT_NAMES) == {}


def test_process_backfills_the_payment_group(db, use_model, use_embedder, full) -> None:
    _drop(db, full, PAYMENT)
    kept = _snapshot(db, full, PROTOTYPE_NAMES + VAT_NAMES)
    model = use_model(ScriptedModel(strict_vat=True))
    use_embedder(HashEmbedder())
    pipeline.process(db, load_settings(), ProcessRequest())
    assert set(model.kinds) == {"payment"}
    assert set(_results(db, full, PAYMENT_NAMES)) == set(PAYMENT_NAMES)
    # `process` also runs the check stage, which rewrites check rows under a new run id;
    # only the extraction rows and decisions must stay (the `extract` tests cover the rest)
    assert _snapshot(db, full, PROTOTYPE_NAMES + VAT_NAMES)[:2] == kept[:2]
