"""F-038, F-042 (feature 15, T072): failures that were silent.

- the orientation detector of the engine fails (`RuntimeError`): the output says
  `orientation_failed` — a broken detector is no longer the same as «unsure» (no real engine:
  the `fake_tesserocr` of `test_ocr_adapters.py`);
- `intake._fsync_dir` tolerates only `EINVAL` (macOS cannot fsync some folders); any other
  `OSError` fails the intake.

Written by the main session before the code (test-first): the implementer must not change it.
"""

# ruff: noqa: F811 - tests take imported fixtures as parameters
from __future__ import annotations

import errno
import os
from pathlib import Path

import pytest

from docreader import intake
from tests.unit.test_ocr_adapters import _Api, _engine, _FakeWord, _image, fake_tesserocr  # noqa: F401

WORDS = [_FakeWord("Договор", (10, 10, 120, 30), 90.0, ("Договор\n", 90.0, (10, 10, 120, 30)))]


class _BrokenOsd(_Api):
    def DetectOrientationScript(self) -> dict | None:
        raise RuntimeError("osd failed")


def test_a_broken_orientation_detector_is_reported(fake_tesserocr) -> None:
    engine = _engine(fake_tesserocr, WORDS, osd={})
    engine._osd = _BrokenOsd()
    output = engine.recognize(_image())
    assert output.orientation is None
    assert output.orientation_failed is True
    assert [ln.text for ln in output.lines] == ["Договор"]  # the page itself is recognised


@pytest.mark.parametrize(
    "osd", [{"orient_deg": 90, "orient_conf": 0.5}, {"orient_deg": 180, "orient_conf": 9.0}, None]
)
def test_unsure_or_found_orientation_is_not_a_failure(fake_tesserocr, osd) -> None:
    engine = _engine(fake_tesserocr, WORDS, osd=osd if osd is not None else {})
    if osd is None:
        engine._osd.osd = None
    assert engine.recognize(_image()).orientation_failed is False


def test_without_orientation_data_is_not_a_failure(fake_tesserocr) -> None:
    assert _engine(fake_tesserocr, WORDS).recognize(_image()).orientation_failed is False


# --- intake._fsync_dir -------------------------------------------------------------------


def _fsync_raising(code: int):
    def fsync(fd: int) -> None:
        raise OSError(code, os.strerror(code))

    return fsync


def test_fsync_dir_tolerates_einval(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(intake.os, "fsync", _fsync_raising(errno.EINVAL))
    intake._fsync_dir(tmp_path)  # no error


@pytest.mark.parametrize("code", [errno.EIO, errno.ENOSPC, errno.EACCES])
def test_fsync_dir_other_errors_fail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    monkeypatch.setattr(intake.os, "fsync", _fsync_raising(code))
    with pytest.raises(OSError) as caught:
        intake._fsync_dir(tmp_path)
    assert caught.value.errno == code


def test_fsync_dir_open_error_fails(tmp_path: Path) -> None:
    with pytest.raises(OSError) as caught:
        intake._fsync_dir(tmp_path / "missing")
    assert caught.value.errno == errno.ENOENT


def test_fsync_dir_closes_the_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    closed: list[int] = []
    real_close = os.close
    monkeypatch.setattr(intake.os, "fsync", _fsync_raising(errno.EIO))

    def close(fd: int) -> None:
        closed.append(fd)
        real_close(fd)

    monkeypatch.setattr(intake.os, "close", close)
    with pytest.raises(OSError):
        intake._fsync_dir(tmp_path)
    assert len(closed) == 1


def test_an_fsync_failure_stops_the_intake_without_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from docreader.errors import EnvironmentProblem

    source = tmp_path / "a.pdf"
    source.write_bytes(b"%PDF-1.4")

    def process(ctx: object, item: object) -> dict:
        raise OSError(errno.EIO, "Input/output error")  # as os.fsync(fd): no file name

    monkeypatch.setattr(intake, "_process_file", process)
    item = type("Item", (), {"path": source})()
    with pytest.raises(EnvironmentProblem) as caught:
        intake._process_or_reject(object(), item)  # type: ignore[arg-type]
    assert str(caught.value) == (
        "Ошибка ввода-вывода (Input/output error) — проверьте папку данных и свободное место"
    )
