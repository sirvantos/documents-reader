"""One processing command at a time (feature 14, task T013; research R-8, FR-012).

The lock is a session-level PostgreSQL advisory lock: it goes away with the connection
that holds it, also when that process crashes.
"""

from __future__ import annotations

import psycopg
import pytest

from docreader import pipeline, reading
from docreader.config import load_settings
from docreader.errors import UserError
from docreader.pipeline import Outcome, ProcessRequest
from tests.integration.process_fixtures import install_fakes, make_folder

BUSY = "Обработка уже идёт в другой команде — дождитесь её окончания"


@pytest.fixture
def folder(cli, tmp_path, use_engine, use_model, use_embedder):
    made = make_folder(tmp_path, scans=1, digital=2)
    install_fakes(use_engine, use_model, use_embedder, documents=3)
    return made


def hold_lock(database_url: str) -> psycopg.Connection:
    holder = psycopg.connect(database_url, autocommit=True)
    got = holder.execute("SELECT pg_try_advisory_lock(%s)", (pipeline.PROCESS_LOCK_KEY,))
    assert got.fetchone()[0] is True
    return holder


def lock_is_free(database_url: str) -> bool:
    with psycopg.connect(database_url, autocommit=True) as probe:
        free = probe.execute(
            "SELECT pg_try_advisory_lock(%s)", (pipeline.PROCESS_LOCK_KEY,)
        ).fetchone()[0]
        if free:
            probe.execute("SELECT pg_advisory_unlock(%s)", (pipeline.PROCESS_LOCK_KEY,))
        return bool(free)


def test_second_process_refuses_before_doing_anything(folder, db, database_url) -> None:
    holder = hold_lock(database_url)
    try:
        with pytest.raises(UserError) as err:
            pipeline.process(db, load_settings(), ProcessRequest(paths=(folder,)))
        assert str(err.value) == BUSY
        assert err.value.exit_code == 1
        assert db.execute("SELECT count(*) FROM run").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM document").fetchone()[0] == 0
    finally:
        holder.close()


def test_cli_exits_with_code_1_while_another_process_runs(folder, cli, database_url) -> None:
    holder = hold_lock(database_url)
    try:
        result = cli("process", folder)
    finally:
        holder.close()
    assert result.exit_code == 1
    assert BUSY in result.stderr


def test_lock_of_a_crashed_command_goes_away_with_its_connection(
    folder, db, database_url
) -> None:
    holder = hold_lock(database_url)
    holder.close()  # no unlock: the process died
    result = pipeline.process(db, load_settings(), ProcessRequest(paths=(folder,)))
    assert result.outcome is Outcome.DONE


def test_process_releases_the_lock_when_it_ends(folder, db, database_url) -> None:
    pipeline.process(db, load_settings(), ProcessRequest(paths=(folder,)))
    assert lock_is_free(database_url)


def test_lock_released_after_an_interrupt(folder, db, database_url, monkeypatch) -> None:
    def interrupt(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(reading, "read_documents", interrupt)
    result = pipeline.process(db, load_settings(), ProcessRequest(paths=(folder,)))
    assert result.outcome is Outcome.INTERRUPTED
    assert lock_is_free(database_url)


def test_lock_released_after_an_exception(folder, db, database_url, monkeypatch) -> None:
    def broken(*args, **kwargs):
        raise RuntimeError("programming error")

    monkeypatch.setattr(reading, "read_documents", broken)
    with pytest.raises(RuntimeError):
        pipeline.process(db, load_settings(), ProcessRequest(paths=(folder,)))
    assert lock_is_free(database_url)


def test_separate_stage_commands_wait_for_no_one_but_refuse(folder, cli, database_url) -> None:
    # feature 15 (F-034, T071) changed R-8: stage commands take the lock too and refuse at once
    assert cli("add", folder).exit_code == 0
    holder = hold_lock(database_url)
    try:
        result = cli("read")
        assert result.exit_code == 1
        assert BUSY in result.stderr
    finally:
        holder.close()
