"""F-034, F-035, F-045, F-047, F-048 (feature 15, T071): commands that run at the same time.

- every stage command and `add`, `remove` take the processing lock of `process`: while another
  processing command runs they answer «Обработка уже идёт…» with exit 1 and do nothing; the
  read-only subcommands of `check` do not take it;
- `stages.lock` / `stages.set_state` on a document whose stage row is gone raise a clear error
  instead of updating nothing;
- a second `add` of the same file that loses the race on the unique hash returns the existing
  document instead of failing;
- `migrate` takes a transaction-level advisory lock and checks what is applied under it;
- the screen's connections have a `lock_timeout`; a lock wait that runs out becomes a clear
  message instead of a hung screen.

Two connections stand for two commands. Written by the main session before the code
(test-first): the implementer must not change it.
"""

from __future__ import annotations

import psycopg
import pytest

from docreader import db as dbmod
from docreader import intake, pipeline, screen, stages
from docreader.config import load_settings
from docreader.errors import UserError
from docreader.stages import Stage, State
from tests.integration.gold_fixtures import insert_documents
from tests.synthetic import make_pdfs

BUSY = "Обработка уже идёт в другой команде — дождитесь её окончания"


def _pdf(tmp_path) -> object:
    folder = tmp_path / "in"
    folder.mkdir(parents=True, exist_ok=True)
    return make_pdfs.make_digital(folder / "a.pdf")


def _hold(database_url: str) -> psycopg.Connection:
    holder = psycopg.connect(database_url, autocommit=True)
    got = holder.execute("SELECT pg_try_advisory_lock(%s)", (pipeline.PROCESS_LOCK_KEY,))
    assert got.fetchone()[0] is True
    return holder


# --- the processing lock (F-034) ---------------------------------------------------------


@pytest.mark.parametrize(
    "args",
    [
        ("read", "--all"),
        ("parse", "--all"),
        ("extract", "--all"),
        ("check", "--all"),
        ("index", "--all"),
        ("recognize", "--all"),
        ("remove", "D-0001", "--yes"),
        ("reclassify", "D-0001"),
    ],
)
def test_stage_commands_refuse_while_processing(cli, database_url, db, tmp_path, args) -> None:
    pdf = _pdf(tmp_path)
    assert cli("add", pdf).exit_code == 0
    holder = _hold(database_url)
    try:
        runs_before = db.execute("SELECT count(*) FROM run").fetchone()[0]
        result = cli(*args)
        assert result.exit_code == 1, result.stderr
        assert BUSY in result.stderr
        assert db.execute("SELECT count(*) FROM run").fetchone()[0] == runs_before
        assert db.execute("SELECT count(*) FROM document").fetchone()[0] == 1
    finally:
        holder.close()


def test_add_refuses_while_processing(cli, database_url, db, tmp_path) -> None:
    pdf = _pdf(tmp_path)
    holder = _hold(database_url)
    try:
        result = cli("add", pdf)
        assert result.exit_code == 1, result.stderr
        assert BUSY in result.stderr
        assert db.execute("SELECT count(*) FROM document").fetchone()[0] == 0
    finally:
        holder.close()


@pytest.mark.parametrize("args", [("check", "summary"), ("list",)])
def test_read_only_commands_do_not_wait_for_processing(cli, database_url, args) -> None:
    holder = _hold(database_url)
    try:
        result = cli(*args)
        assert result.exit_code == 0, result.stderr
    finally:
        holder.close()


def test_the_lock_is_free_after_a_stage_command(cli, database_url, tmp_path) -> None:
    pdf = _pdf(tmp_path)
    assert cli("add", pdf).exit_code == 0
    assert cli("read", "--all").exit_code == 0
    holder = _hold(database_url)  # asserts the lock could be taken
    holder.close()


# --- a stage row that is gone (F-035) ----------------------------------------------------


def test_lock_on_a_missing_stage_row_says_so(db) -> None:
    insert_documents(db, 1)  # a registry row without stage rows
    with pytest.raises(UserError, match="D-0001"), db.transaction():
        stages.lock(db, "D-0001", Stage.STRUCTURE)


def test_set_state_on_a_missing_stage_row_says_so(db) -> None:
    insert_documents(db, 1)
    with pytest.raises(UserError, match="D-0001"), db.transaction():
        stages.set_state(db, "D-0001", Stage.STRUCTURE, State.DONE, None, None)


def test_set_state_on_an_existing_row_still_works(db) -> None:
    insert_documents(db, 1)
    with db.transaction():
        stages.create_pending(db, "D-0001")
    with db.transaction():
        stages.lock(db, "D-0001", Stage.STRUCTURE)
        stages.set_state(db, "D-0001", Stage.STRUCTURE, State.DONE, None, None)
    assert db.execute(
        "SELECT state FROM stage_status WHERE document_id = 'D-0001' AND stage = %s",
        (Stage.STRUCTURE,),
    ).fetchone() == (State.DONE,)


# --- two `add` of one file (F-045) -------------------------------------------------------


def test_add_that_loses_the_race_returns_the_existing_document(
    cli, db, tmp_path, monkeypatch
) -> None:
    pdf = _pdf(tmp_path)
    assert cli("add", pdf).exit_code == 0
    # the other `add` registered the file after this one looked for it: the first lookup
    # misses, later ones see the committed row
    real = intake._find_existing
    calls = {"n": 0}

    def late(conn: psycopg.Connection, sha256: str) -> str | None:
        calls["n"] += 1
        return None if calls["n"] == 1 else real(conn, sha256)

    monkeypatch.setattr(intake, "_find_existing", late)

    result = cli("add", "--json", pdf)

    assert result.exit_code == 0, result.stderr
    assert '"existing"' in result.stdout and "D-0001" in result.stdout
    assert db.execute("SELECT count(*) FROM document").fetchone() == (1,)
    assert db.execute("SELECT last_seq FROM document_counter").fetchone() == (1,)


# --- `migrate` (F-047) -------------------------------------------------------------------


def test_migrate_waits_for_the_migration_lock(empty_database_url) -> None:
    with psycopg.connect(empty_database_url, autocommit=True) as holder, \
            psycopg.connect(empty_database_url, autocommit=True) as migrating:
        holder.execute("BEGIN")
        holder.execute("SELECT pg_advisory_xact_lock(%s)", (dbmod.MIGRATION_LOCK_KEY,))
        migrating.execute("SET lock_timeout = '300ms'")
        with pytest.raises(psycopg.errors.LockNotAvailable):
            dbmod.apply_migrations(migrating)
        holder.execute("ROLLBACK")


def test_migrate_rechecks_under_the_lock(empty_database_url, monkeypatch) -> None:
    with psycopg.connect(empty_database_url, autocommit=True) as conn:
        assert dbmod.apply_migrations(conn)  # everything applied
        # a second migrate that read «nothing applied» before the first one finished
        real = dbmod._applied_versions
        calls = {"n": 0}

        def stale_first(c: psycopg.Connection) -> set[str]:
            calls["n"] += 1
            return set() if calls["n"] == 1 else real(c)

        monkeypatch.setattr(dbmod, "_applied_versions", stale_first)
        assert dbmod.apply_migrations(conn) == []


# --- the screen's lock wait (F-048) ------------------------------------------------------


def test_screen_connection_has_a_lock_timeout(cli_env, database_url, data_dir) -> None:
    cli_env(database_url)
    with screen.screen_connection(load_settings()) as conn:
        shown = conn.execute("SHOW lock_timeout").fetchone()[0]
    assert shown not in ("0", "0ms")


def test_screen_lock_wait_becomes_a_clear_message(cli_env, database_url, db) -> None:
    cli_env(database_url)
    insert_documents(db, 1)
    with db.transaction():
        stages.create_pending(db, "D-0001")
    with psycopg.connect(database_url, autocommit=True) as other:
        other.execute("BEGIN")
        stages.lock(other, "D-0001", Stage.CHECKS)  # a command holds the row
        with pytest.raises(UserError) as err, \
                screen.screen_connection(load_settings()) as conn, conn.transaction():
            stages.lock(conn, "D-0001", Stage.CHECKS)
        assert err.value.exit_code == 1
        assert str(err.value) == screen.SCREEN_BUSY
        other.execute("ROLLBACK")
