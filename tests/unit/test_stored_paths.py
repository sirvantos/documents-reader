"""F-005, F-007 (feature 15, T056): paths that come from outside are used only inside the folders
they belong to.

- `config.copy_file`: the copy path stored in the database is used only inside the folder of
  copies (`originals/`); a stored `..`, absolute path, a link out or another file of the data
  folder is an error, nothing is opened or deleted.
- `screen.intake_start`: only files inside the screen's upload folder are taken in and later
  deleted; a path the browser sends from elsewhere is refused, the file is untouched.

Written by the main session before the code (test-first): the implementer must not change it.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from docreader import config, pageview, screen
from docreader.config import Settings
from docreader.errors import UserError
from docreader.screenjob import JobState


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    data = tmp_path / "data"
    (data / "originals").mkdir(parents=True)
    return Settings(data_dir=data, database_url="postgresql:///unused")


@pytest.fixture
def outside(tmp_path: Path) -> Path:
    path = tmp_path / "outside.pdf"
    path.write_bytes(b"%PDF-1.4 not ours")
    return path


# --- the stored copy path (F-007) --------------------------------------------------------


def test_copy_inside_the_data_folder(settings: Settings) -> None:
    copy = settings.data_dir / "originals" / "ab" / "x.pdf"
    assert config.copy_file(settings, "originals/ab/x.pdf") == copy.resolve()


@pytest.mark.parametrize(
    "stored", ["../outside.pdf", "originals/../../outside.pdf", "eval/answers.csv", "originals"]
)
def test_copy_path_leaving_the_data_folder_refused(
    settings: Settings, outside: Path, stored: str
) -> None:
    with pytest.raises(UserError, match="вне папки копий"):
        config.copy_file(settings, stored)
    assert outside.exists()


def test_absolute_copy_path_refused(settings: Settings, outside: Path) -> None:
    with pytest.raises(UserError, match="вне папки копий"):
        config.copy_file(settings, str(outside))


def test_copy_through_a_link_out_refused(settings: Settings, outside: Path) -> None:
    (settings.data_dir / "originals" / "link.pdf").symlink_to(outside)
    with pytest.raises(UserError, match="вне папки копий"):
        config.copy_file(settings, "originals/link.pdf")


def test_page_view_does_not_open_a_copy_outside(settings: Settings, outside: Path) -> None:
    with pytest.raises(UserError, match="вне папки копий"):
        pageview.copy_state(settings, {"copy_path": "../outside.pdf", "sha256": "0" * 64})


# --- files chosen in the browser (F-005) -------------------------------------------------


def test_upload_root_holds_every_port(settings: Settings) -> None:
    root = screen.uploads_root(settings)
    assert root == settings.data_dir / "screen" / "tmp"
    assert screen.screen_temp_dir(settings, 8090).parent == root


@pytest.mark.parametrize("as_folder", [True, False])
def test_path_from_outside_the_uploads_refused(
    settings: Settings, outside: Path, as_folder: bool
) -> None:
    chosen = [str(outside)]
    step = screen.intake_start(
        settings, chosen if as_folder else None, None if as_folder else chosen
    )
    assert step.message == screen.NOT_UPLOADED
    assert outside.exists()  # neither taken in nor deleted
    assert screen.process_job(settings).snapshot().state is JobState.IDLE


def test_one_path_from_outside_refuses_the_whole_choice(
    settings: Settings, outside: Path
) -> None:
    upload = screen.screen_temp_dir(settings, 8090) / "hash0" / "a.pdf"
    upload.parent.mkdir(parents=True)
    upload.write_bytes(b"%PDF-1.4 upload")
    step = screen.intake_start(settings, [str(upload)], [str(outside)])
    assert step.message == screen.NOT_UPLOADED
    assert outside.exists() and upload.exists()
    assert screen.process_job(settings).snapshot().state is JobState.IDLE


def _upload(settings: Settings, *parts: str) -> Path:
    path = screen.uploads_root(settings).joinpath(*parts)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"%PDF-1.4 upload")
    return path


@pytest.mark.parametrize(
    "parts",
    [
        ("8090", "a.pdf"),  # not in a folder of its own
        ("8090", "pages", "D-0001-p1-x.png"),  # the page images of the screen
        ("a.pdf",),
    ],
)
def test_only_files_in_upload_folders_are_taken(
    settings: Settings, parts: tuple[str, ...]
) -> None:
    path = _upload(settings, *parts)
    with pytest.raises(UserError) as exc:
        screen.chosen_uploads(settings, [str(path)])
    assert str(exc.value) == screen.NOT_UPLOADED
    assert path.exists()


def test_a_folder_is_not_an_upload(settings: Settings) -> None:
    path = _upload(settings, "8090", "hash0", "a.pdf")
    for folder in (path.parent, path.parent.parent):
        with pytest.raises(UserError):
            screen.chosen_uploads(settings, [str(folder)])
    assert path.exists()


def test_a_folder_upload_keeps_its_subfolders(settings: Settings) -> None:
    path = _upload(settings, "8090", "hash0", "contracts", "2024", "a.pdf")
    assert screen.chosen_uploads(settings, [str(path)]) == [path.resolve()]


def test_chosen_uploads_inside_are_kept(settings: Settings) -> None:
    upload = screen.screen_temp_dir(settings, 8091) / "hash0" / "a.pdf"
    upload.parent.mkdir(parents=True)
    upload.write_bytes(b"%PDF-1.4 upload")
    assert screen.chosen_uploads(settings, [str(upload)], [str(upload)]) == [upload.resolve()]
