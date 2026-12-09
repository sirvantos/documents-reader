"""F-007 (feature 15, T056): `remove`, `verify` and `read` use the copy only inside the folder of
copies.

A copy path in the database that leads out of the folder of copies (`..` or absolute) stops
`remove` before anything changes: the outside file stays, the document and its rows stay, no
deletion is logged. Written by the main session before the code (test-first): the implementer
must not change it.
"""

from __future__ import annotations

import pytest

from docreader.stages import Stage
from tests.synthetic import make_pdfs as mk


@pytest.fixture
def one_doc(cli, tmp_path):  # type: ignore[no-untyped-def]
    folder = tmp_path / "in"
    folder.mkdir()
    mk.make_digital(folder / "a.pdf", pages=1, text_seed="alpha")
    result = cli("add", folder, "--json")
    assert result.exit_code == 0, result.stderr


@pytest.mark.parametrize("absolute", [False, True])
def test_copy_path_outside_is_not_deleted(  # type: ignore[no-untyped-def]
    cli, db, data_dir, tmp_path, one_doc, absolute
) -> None:
    outside = tmp_path / "outside.pdf"
    outside.write_bytes(b"%PDF-1.4 not ours")
    stored = str(outside) if absolute else "../outside.pdf"
    db.execute("UPDATE document SET copy_path = %s WHERE id = 'D-0001'", (stored,))
    db.commit()

    result = cli("remove", "D-0001", "--yes")

    assert result.exit_code == 1
    assert "вне папки копий" in result.stderr
    assert outside.read_bytes() == b"%PDF-1.4 not ours"
    assert db.execute("SELECT count(*) FROM document").fetchone()[0] == 1
    assert db.execute("SELECT count(*) FROM deletion_log").fetchone()[0] == 0


def _copy_path(db) -> str:  # type: ignore[no-untyped-def]
    return db.execute("SELECT copy_path FROM document WHERE id = 'D-0001'").fetchone()[0]


def test_remove_deletes_a_link_not_its_target(cli, db, data_dir, one_doc) -> None:  # type: ignore[no-untyped-def]
    copy = data_dir / _copy_path(db)
    target = data_dir / "originals" / "other.pdf"
    target.write_bytes(copy.read_bytes())
    copy.unlink()
    copy.symlink_to(target)

    result = cli("remove", "D-0001", "--yes")

    assert result.exit_code == 0, result.stderr
    assert not copy.is_symlink() and not copy.exists()
    assert target.read_bytes()  # the file the link pointed at is kept


def test_verify_reports_a_copy_outside_and_goes_on(  # type: ignore[no-untyped-def]
    cli, db, data_dir, tmp_path, one_doc
) -> None:
    folder = tmp_path / "in2"
    folder.mkdir()
    mk.make_digital(folder / "b.pdf", pages=1, text_seed="beta")
    assert cli("add", folder).exit_code == 0
    db.execute("UPDATE document SET copy_path = '../outside.pdf' WHERE id = 'D-0001'")
    db.commit()

    result = cli("verify")

    assert result.exit_code == 1, (result.stdout, result.stderr)
    lines = result.stdout.splitlines()
    assert [line for line in lines if "D-0001" in line] == [
        f"D-0001  {data_dir / '../outside.pdf'}  — путь копии вне папки копий — копия не открыта"
    ]
    assert not [line for line in lines if "D-0002" in line]
    assert lines[-1] == "Проверено: 2, с ошибками: 1"


def test_read_fails_the_document_with_a_reason(cli, db, one_doc) -> None:  # type: ignore[no-untyped-def]
    db.execute("UPDATE document SET copy_path = '../outside.pdf' WHERE id = 'D-0001'")
    db.commit()

    cli("read", "D-0001")

    state, reason = db.execute(
        "SELECT state, reason FROM stage_status WHERE document_id = 'D-0001' AND stage = %s",
        (Stage.READING,),
    ).fetchone()
    assert state == "failed"
    assert "вне папки копий" in reason
