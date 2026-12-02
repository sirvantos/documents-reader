"""SC-002: `docreader process` gives the same results as the seven separate commands.

Task T011, research R-13. The same synthetic folder is processed twice in one throwaway
database: first by `add`, `recognize`, `read`, `parse`, `extract`, `check`, `index`,
then — after emptying the database and pointing the data folder elsewhere — by
`docreader process`. Run ids and times are ignored.
"""

from __future__ import annotations

from psycopg import sql

from tests.conftest import REGISTRY_TABLES
from tests.integration.process_fixtures import install_fakes, make_folder

SEPARATE = (("recognize",), ("read",), ("parse",), ("extract",), ("check",), ("index",))


def snapshot(db) -> dict[str, object]:
    return {
        "stages": db.execute(
            "SELECT document_id, stage, state, reason FROM stage_status"
            " ORDER BY document_id, stage"
        ).fetchall(),
        "runs": db.execute(
            "SELECT stage, count(*) FROM run GROUP BY stage ORDER BY stage"
        ).fetchall(),
        "fields": db.execute(
            "SELECT document_id, field, result, value_text, value_normalized, quote,"
            " quote_start, quote_end, clause_key, page FROM field_value"
            " ORDER BY document_id, field"
        ).fetchall(),
        "statuses": db.execute(
            "SELECT document_id, field, status FROM field_status ORDER BY document_id, field"
        ).fetchall(),
        "passages": db.execute(
            "SELECT document_id, clause_key, ordinal, part, start, end_, label, lemmas"
            " FROM passage ORDER BY document_id, ordinal"
        ).fetchall(),
        "vectors": db.execute(
            "SELECT document_id, clause_key, model, dims, input_chars, truncated"
            " FROM passage_vector ORDER BY document_id, clause_key"
        ).fetchall(),
    }


def empty(db) -> None:
    db.execute(
        sql.SQL("TRUNCATE {} RESTART IDENTITY CASCADE").format(
            sql.SQL(", ").join(sql.Identifier(t) for t in REGISTRY_TABLES)
        )
    )
    db.execute("UPDATE document_counter SET last_seq = 0")


def test_process_matches_the_seven_commands(
    cli, db, tmp_path, monkeypatch, use_engine, use_model, use_embedder
) -> None:
    folder = make_folder(tmp_path, scans=1, digital=2)

    install_fakes(use_engine, use_model, use_embedder, documents=3)
    assert cli("add", folder).exit_code == 0
    for args in SEPARATE:
        result = cli(*args)
        assert result.exit_code == 0, (args, result.stdout, result.stderr)
    separate = snapshot(db)
    assert separate["fields"] and separate["passages"] and separate["vectors"]

    empty(db)
    second_data = tmp_path / "data2"
    second_data.mkdir()
    monkeypatch.setenv("DOCREADER_DATA_DIR", str(second_data))
    install_fakes(use_engine, use_model, use_embedder, documents=3)
    result = cli("process", folder)
    assert result.exit_code == 0, (result.stdout, result.stderr)

    assert snapshot(db) == separate
