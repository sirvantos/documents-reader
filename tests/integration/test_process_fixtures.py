"""Checks of the feature 14 fixtures: the synthetic folder goes through every stage.

Runs `add`, `recognize`, `read`, `parse`, `extract`, `check` and `index` in turn (the
stages of `docreader process`, task T001) on one scan and two digital contracts with
the fakes of tests/integration/process_fixtures.py.
"""

from __future__ import annotations

from tests.integration.process_fixtures import install_fakes, make_folder

OK_STATES = ("done", "needs_review")


def test_fixture_folder_goes_through_every_stage(
    cli, db, tmp_path, use_engine, use_model, use_embedder
) -> None:
    folder = make_folder(tmp_path, scans=1, digital=2)
    install_fakes(use_engine, use_model, use_embedder, documents=3)

    for args in (
        ("add", folder),
        ("recognize",),
        ("read",),
        ("parse",),
        ("extract",),
        ("check",),
        ("index",),
    ):
        result = cli(*args)
        assert result.exit_code == 0, (args, result.stdout, result.stderr)

    documents = db.execute("SELECT id FROM document ORDER BY id").fetchall()
    assert len(documents) == 3
    states = db.execute(
        "SELECT document_id, stage, state, reason FROM stage_status ORDER BY document_id, stage"
    ).fetchall()
    assert states, "no stage rows"
    for doc_id, stage, state, reason in states:
        assert state in OK_STATES, (doc_id, stage, state, reason)
