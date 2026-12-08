"""`ProcessJob` with the real `pipeline.process` (feature 12g, T007; T013 adds services).

SC-002: the screen gives the same results as `docreader process` for the same files. The
files are copied into the temporary folder of the screen as the browser upload puts them
(`<temp>/<hash>/<name>`, research R-3). Synthetic contracts and the fakes of feature 14.
"""

from __future__ import annotations

import shutil
import threading
from pathlib import Path

import pytest

from docreader import pipeline, reading, screen, screenjob
from docreader.config import load_settings
from docreader.errors import UserError
from docreader.pipeline import Outcome, ProcessRequest
from docreader.screenjob import JobState, ProcessJob
from tests.integration.process_fixtures import install_fakes, make_folder
from tests.integration.test_process import cell, runs_of
from tests.integration.test_process_lock import hold_lock
from tests.integration.test_process_parity import empty, snapshot

PORT = 8090


def upload(folder: Path, port: int = PORT) -> list[Path]:
    """Copy the folder's files as the browser upload does: one folder per file."""
    temp = screen.screen_temp_dir(load_settings(), port)
    copies = []
    for n, path in enumerate(sorted(p for p in folder.rglob("*") if p.is_file())):
        target = temp / f"upload{n}" / path.name
        target.parent.mkdir(parents=True)
        shutil.copy2(path, target)
        copies.append(target)
    return copies


def run_job(uploads: list[Path]) -> screenjob.JobSnapshot:
    job = ProcessJob(load_settings())
    assert job.start(screenjob.upload_request(uploads), uploads=uploads) is None
    assert job.join(120)
    return job.snapshot()


def names(db) -> list[str]:  # type: ignore[no-untyped-def]
    return [n for (n,) in db.execute("SELECT original_name FROM document ORDER BY seq")]


def test_screen_matches_process(  # type: ignore[no-untyped-def]
    cli, db, tmp_path, monkeypatch, use_engine, use_model, use_embedder
) -> None:
    folder = make_folder(tmp_path, scans=1, digital=2)
    install_fakes(use_engine, use_model, use_embedder, documents=3)
    by_command = cli("process", folder)
    assert by_command.exit_code == 0, (by_command.stdout, by_command.stderr)
    expected, expected_names = snapshot(db), names(db)

    empty(db)
    second_data = tmp_path / "data2"
    second_data.mkdir()
    monkeypatch.setenv("DOCREADER_DATA_DIR", str(second_data))
    install_fakes(use_engine, use_model, use_embedder, documents=3)
    uploads = upload(folder)

    snap = run_job(uploads)

    assert snap.state is JobState.FINISHED, snap.message
    assert snap.result is not None and snap.result.outcome.value == "done"
    assert snapshot(db) == expected  # SC-002
    assert names(db) == expected_names  # the original file names, not temp names
    assert not any(p.exists() for p in uploads)
    temp = screen.screen_temp_dir(load_settings(), PORT)
    assert not any(p.is_file() for p in temp.rglob("*"))


def test_intake_note_says_from_the_screen(  # type: ignore[no-untyped-def]
    cli, db, tmp_path, use_engine, use_model, use_embedder
) -> None:
    folder = make_folder(tmp_path, scans=0, digital=2)
    install_fakes(use_engine, use_model, use_embedder, documents=2)

    snap = run_job(upload(folder))

    assert snap.state is JobState.FINISHED, snap.message
    notes = {note for (note,) in db.execute("SELECT note FROM document")}
    assert notes == {screenjob.UPLOAD_NOTE} == {"загружен с экрана"}


def test_rejected_file_by_name(  # type: ignore[no-untyped-def]
    cli, db, tmp_path, use_engine, use_model, use_embedder
) -> None:
    folder = make_folder(tmp_path, scans=0, digital=2)
    (folder / "notes.txt").write_text("не договор", encoding="utf-8")
    install_fakes(use_engine, use_model, use_embedder, documents=2)

    snap = run_job(upload(folder))

    assert snap.state is JobState.FINISHED, snap.message
    assert len(snap.rejected_files) == 1
    name, reason = snap.rejected_files[0]
    assert name == "notes.txt" and reason
    assert len(names(db)) == 2


def test_folder_without_pdfs_is_like_add(  # type: ignore[no-untyped-def]
    cli, db, tmp_path
) -> None:
    folder = tmp_path / "no-pdf"
    folder.mkdir()
    (folder / "a.txt").write_text("один", encoding="utf-8")
    (folder / "b.docx").write_bytes(b"PK\x03\x04")

    snap = run_job(upload(folder))

    assert snap.state is JobState.FINISHED, snap.message
    assert {name for name, _ in snap.rejected_files} == {"a.txt", "b.docx"}
    intake_runs = db.execute("SELECT count(*) FROM run WHERE stage = 'intake'").fetchone()[0]
    assert intake_runs == 1  # the intake run and its report are written, as `add` does
    stage_runs = db.execute("SELECT count(*) FROM run WHERE stage <> 'intake'").fetchone()[0]
    assert stage_runs == 0
    assert names(db) == []


# --- T013 (US3): services and the lock --------------------------------------------------
# FR-007, FR-008; research R-5. The same checks as `docreader process`: the screen adds none.


def test_services_unavailable_finish_before_any_stage(  # type: ignore[no-untyped-def]
    cli, db, tmp_path, use_engine, use_model, use_embedder
) -> None:
    import httpx2

    from docreader import render
    from tests.fakes.llm import ScriptedModel

    folder = make_folder(tmp_path, scans=0, digital=2)
    install_fakes(use_engine, use_model, use_embedder, documents=2)
    use_model(ScriptedModel(models_error=httpx2.ConnectError("connection refused")))

    snap = run_job(upload(folder))

    assert snap.state is JobState.FINISHED, snap.message
    assert snap.result is not None
    assert snap.result.outcome is Outcome.SERVICES_UNAVAILABLE
    summary = render.render_process_summary(snap.result)
    assert summary.splitlines()[0] == "Нельзя начать: недоступны службы"
    assert any(line.startswith("  языковая модель: ") for line in summary.splitlines())
    assert db.execute("SELECT count(*) FROM run WHERE stage <> 'intake'").fetchone()[0] == 0
    assert len(names(db)) == 2  # intake done, as `process`


def test_forbidden_models_stop_at_extraction_as_the_command(  # type: ignore[no-untyped-def]
    cli, db, tmp_path
) -> None:
    from docreader import render

    folder = make_folder(tmp_path, scans=0, digital=2)  # no fakes: the real loaders

    snap = run_job(upload(folder))

    assert snap.state is JobState.FINISHED, snap.message
    assert snap.result is not None
    summary = render.render_process_summary(snap.result)
    assert (
        "Остановлено на этапе «Извлечение»: На этой машине языковая модель не запускается"
        in summary
    )
    for doc in ("D-0001", "D-0002"):
        for stage in ("reading", "structure"):
            assert cell(db, doc, stage)[0] in ("done", "needs_review"), (doc, stage)
    assert runs_of(db, "checks") == []


def test_lock_held_by_a_command_refuses_and_deletes_the_copies(  # type: ignore[no-untyped-def]
    cli, db, tmp_path, database_url
) -> None:
    folder = make_folder(tmp_path, scans=0, digital=2)
    uploads = upload(folder)
    holder = hold_lock(database_url)
    try:
        snap = run_job(uploads)
    finally:
        holder.close()

    assert snap.state is JobState.REFUSED
    assert snap.message == pipeline.BUSY
    assert not any(p.exists() for p in uploads)
    assert names(db) == []


def test_a_command_is_refused_while_the_screen_processes(  # type: ignore[no-untyped-def]
    cli, db, tmp_path, monkeypatch, use_engine, use_model, use_embedder
) -> None:
    gate, inside = threading.Event(), threading.Event()
    real = reading.read_documents

    def held(*args, **kwargs):  # type: ignore[no-untyped-def]
        inside.set()
        assert gate.wait(120)
        return real(*args, **kwargs)

    monkeypatch.setattr(reading, "read_documents", held)
    folder = make_folder(tmp_path, scans=0, digital=2)
    install_fakes(use_engine, use_model, use_embedder, documents=2)
    uploads = upload(folder)
    job = ProcessJob(load_settings())
    job.start(screenjob.upload_request(uploads), uploads=uploads)
    try:
        assert inside.wait(120)
        with pytest.raises(UserError) as refused:
            pipeline.process(db, load_settings(), ProcessRequest())
        assert str(refused.value) == pipeline.BUSY
    finally:
        gate.set()
        assert job.join(120)
    assert job.snapshot().state is JobState.FINISHED


def test_source_of_an_upload_names_the_file_not_the_temp_copy(  # type: ignore[no-untyped-def]
    cli, db, tmp_path, use_engine, use_model, use_embedder
) -> None:
    """The temp copy is deleted after intake: the registry must not point at it."""
    folder = make_folder(tmp_path, scans=0, digital=2)
    install_fakes(use_engine, use_model, use_embedder, documents=2)

    snap = run_job(upload(folder))

    assert snap.state is JobState.FINISHED, snap.message
    rows = db.execute("SELECT original_name, source_path FROM document ORDER BY seq").fetchall()
    assert rows and all(source == f"загружен с экрана: {name}" for name, source in rows)
    shown = cli("show", "D-0001").stdout
    assert f"Источник: загружен с экрана: {rows[0][0]}" in shown
    assert "screen/tmp" not in shown


def test_source_of_the_command_is_still_the_path(cli, db, tmp_path) -> None:  # type: ignore[no-untyped-def]
    folder = make_folder(tmp_path, scans=0, digital=2)
    assert cli("add", folder).exit_code == 0
    sources = [s for (s,) in db.execute("SELECT source_path FROM document")]
    assert sources and all(s.startswith(str(folder)) for s in sources)
