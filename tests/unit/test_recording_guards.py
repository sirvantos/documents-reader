"""F-008, F-009, F-010 (feature 15, T058): the guards of the recording commands.

- F-008: `DOCREADER_TEST_DATABASE_URL` must be a local database, as in `tests/conftest.py`,
  before a throwaway database is created and dropped on it;
- F-009: a recording takes a PDF only with its generator companion `<name>.truth.json` (a
  real PDF put under `tests/synthetic/` has none), and the variant read from the companion
  becomes a file name only (no folders);
- F-010: the model address is written into the throwaway `settings.toml` as a TOML string.

No model, no database: the guards run before either. Written by the main session before the
code (test-first): the implementer must not change it.
"""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

import pytest

from tests.synthetic import make_pdfs, record_extraction, record_recognition, recording

NO_COMPANION = record_recognition.NO_COMPANION


@pytest.fixture
def synthetic(tmp_path: Path) -> Path:
    d = tmp_path / "synthetic"
    (d / "out").mkdir(parents=True)
    return d


# --- F-008 --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url", ["postgresql://db.example.com/postgres", "host=10.0.0.7 dbname=postgres"]  # noqa: DR101 — чужой адрес базы, который защита должна отклонить
)
def test_remote_test_database_refused(url: str) -> None:
    with pytest.raises(recording.RecordingRefused) as exc:
        recording.check_environment({recording.TEST_DB_ENV: url}, lambda: None)  # type: ignore[arg-type,return-value]
    assert exc.value.code == 2
    assert "локальной" in str(exc.value)
    assert recording.TEST_DB_ENV in str(exc.value)
    assert "DOCREADER_DATABASE_URL" not in str(exc.value).replace(recording.TEST_DB_ENV, "")


def test_pghost_of_the_environment_counts() -> None:
    env = {recording.TEST_DB_ENV: "postgresql:///postgres", "PGHOST": "db.example.com"}
    with pytest.raises(recording.RecordingRefused):
        recording.check_environment(env, lambda: None)  # type: ignore[arg-type,return-value]


def test_local_test_database_accepted() -> None:
    env = {recording.TEST_DB_ENV: "postgresql:///postgres"}
    checked = recording.check_environment(env, lambda: None)  # type: ignore[arg-type,return-value]
    assert checked.database_url == "postgresql:///postgres"


# --- F-009 --------------------------------------------------------------------------------


def test_pdf_without_its_companion_refused(synthetic: Path) -> None:
    pdf = make_pdfs.make_extraction_contract(synthetic / "out" / "base.pdf")
    with pytest.raises(record_recognition.RefusedPath, match=re.escape(NO_COMPANION)):
        record_recognition.check_pdfs([pdf], synthetic)


def test_pdf_with_its_companion_accepted(synthetic: Path) -> None:
    pdf = make_pdfs.make_extraction_contract(synthetic / "out" / "base.pdf", truth=True)
    assert pdf.with_suffix(".truth.json").is_file()
    assert record_recognition.check_pdfs([pdf], synthetic) == [pdf.resolve()]


def test_outside_still_refused_first(synthetic: Path, tmp_path: Path) -> None:
    pdf = make_pdfs.make_extraction_contract(tmp_path / "real.pdf", truth=True)
    with pytest.raises(record_recognition.RefusedPath, match=re.escape(record_recognition.REFUSED)):
        record_recognition.check_pdfs([pdf], synthetic)


def test_extraction_recording_refuses_a_pdf_without_companion(
    synthetic: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pdf = make_pdfs.make_extraction_contract(synthetic / "out" / "base.pdf")
    code = record_extraction.main([str(pdf)], synthetic_dir=synthetic, env={})
    assert code == 1  # before the environment (which would give 2)
    assert NO_COMPANION in capsys.readouterr().err


def test_recognition_recording_refuses_a_pdf_without_companion(
    synthetic: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pdf = make_pdfs.make_extraction_contract(synthetic / "out" / "scan.pdf")
    assert record_recognition.main([str(pdf)], synthetic_dir=synthetic) == 1
    assert NO_COMPANION in capsys.readouterr().err


@pytest.mark.parametrize("variant", ["../../evil", "/tmp/evil", "a/b/evil"])
def test_variant_is_a_file_name_only(synthetic: Path, variant: str) -> None:
    pdf = synthetic / "out" / "scan.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    pdf.with_suffix(".truth.json").write_text(json.dumps({"variant": variant}), encoding="utf-8")
    assert record_recognition._variant(pdf) == "evil"
    assert record_recognition.check_pdfs([pdf], synthetic) == [pdf.resolve()]


@pytest.mark.parametrize(
    "companion",
    ["{}", "[]", "not json", '{"variant": 5}', '{"variant": ""}', '{"variant": ".."}',
     '{"variant": "a/.."}'],
)
def test_companion_that_names_no_variant_refused(synthetic: Path, companion: str) -> None:
    pdf = synthetic / "out" / "scan.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    pdf.with_suffix(".truth.json").write_text(companion, encoding="utf-8")
    with pytest.raises(record_recognition.RefusedPath, match=re.escape(NO_COMPANION)):
        record_recognition.check_pdfs([pdf], synthetic)


def test_companion_linked_from_outside_refused(synthetic: Path, tmp_path: Path) -> None:
    pdf = make_pdfs.make_extraction_contract(synthetic / "out" / "base.pdf")
    real = tmp_path / "base.truth.json"
    real.write_text(json.dumps({"variant": "base"}), encoding="utf-8")
    pdf.with_suffix(".truth.json").symlink_to(real)
    with pytest.raises(record_recognition.RefusedPath, match=re.escape(NO_COMPANION)):
        record_recognition.check_pdfs([pdf], synthetic)


# --- F-010 --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "base_url",
    [
        "http://127.0.0.1:8080/v1", 'http://127.0.0.1:8080/v1"\n[x]\ny = "1', "a\\b",
        "a\U0001F600", "a\x7fb", "a\x00\x1fb",
    ],
)
def test_base_url_is_a_toml_string(base_url: str) -> None:
    parsed = tomllib.loads(recording.settings_toml(base_url))
    assert parsed == {"extraction": {"base_url": base_url}}
