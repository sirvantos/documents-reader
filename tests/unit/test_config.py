"""Settings and privacy guards (research R-8, R-6 «Защита принципа I», FR-013)."""

import json
from pathlib import Path

import pytest

from docreader.config import REPO_ROOT, load_settings
from docreader.errors import EnvironmentProblem


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    d = tmp_path / "data"
    d.mkdir()
    return d


def env_for(data_dir: Path, **extra: str) -> dict[str, str]:
    return {"DOCREADER_DATA_DIR": str(data_dir), **extra}


def write_settings(data_dir: Path, text: str) -> None:
    (data_dir / "settings.toml").write_text(text, encoding="utf-8")


# --- data folder -----------------------------------------------------------


def test_missing_data_dir_variable() -> None:
    with pytest.raises(EnvironmentProblem, match="DOCREADER_DATA_DIR"):
        load_settings({})


def test_empty_data_dir_variable() -> None:
    with pytest.raises(EnvironmentProblem, match="DOCREADER_DATA_DIR"):
        load_settings({"DOCREADER_DATA_DIR": "  "})


def test_repo_root_is_detected() -> None:
    assert REPO_ROOT is not None
    assert (REPO_ROOT / ".git").exists()
    assert (REPO_ROOT / "pyproject.toml").exists()


@pytest.mark.parametrize("inside", [".", "data", "tests/some/deep/folder"])
def test_data_dir_inside_repository_rejected(inside: str) -> None:
    # The path does not have to exist: the check runs before anything is created.
    with pytest.raises(EnvironmentProblem, match="репозитор"):
        load_settings({"DOCREADER_DATA_DIR": str(REPO_ROOT / inside)})


def test_data_dir_inside_repository_via_relative_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(REPO_ROOT / "tests")
    with pytest.raises(EnvironmentProblem, match="репозитор"):
        load_settings({"DOCREADER_DATA_DIR": "../somewhere"})


def test_data_dir_inside_git_repo_of_cwd_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Guard also holds when the package is installed outside the repository:
    # a data folder inside the git checkout the command is run from is rejected.
    other_repo = tmp_path / "checkout"
    (other_repo / ".git").mkdir(parents=True)
    monkeypatch.chdir(other_repo)
    with pytest.raises(EnvironmentProblem, match="репозитор"):
        load_settings({"DOCREADER_DATA_DIR": str(other_repo / "data")})


def test_data_dir_outside_repository_accepted(data_dir: Path) -> None:
    settings = load_settings(env_for(data_dir))
    assert settings.data_dir == data_dir.resolve()


def test_data_dir_tilde_expanded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    settings = load_settings({"DOCREADER_DATA_DIR": "~/docreader-data"})
    assert settings.data_dir == (tmp_path / "docreader-data").resolve()


def test_missing_data_dir_is_created(tmp_path: Path) -> None:
    target = tmp_path / "new" / "data"
    settings = load_settings({"DOCREADER_DATA_DIR": str(target)})
    assert target.is_dir()
    assert settings.data_dir == target.resolve()


def test_data_dir_that_is_a_file_rejected(tmp_path: Path) -> None:
    f = tmp_path / "file"
    f.write_text("x")
    with pytest.raises(EnvironmentProblem, match="DOCREADER_DATA_DIR"):
        load_settings({"DOCREADER_DATA_DIR": str(f)})


# --- database address --------------------------------------------------------


def test_database_url_default(data_dir: Path) -> None:
    assert load_settings(env_for(data_dir)).database_url == "postgresql:///docreader"


@pytest.mark.parametrize(
    "url",
    [
        "postgresql:///docreader",
        "postgresql://%2Fvar%2Frun%2Fpostgresql/docreader",
        "postgresql:///docreader?host=/tmp",
        "postgresql://localhost/docreader",
        "postgresql://localhost:5433/docreader",
        "postgresql://user:pw@127.0.0.1/docreader",
        "postgresql://[::1]/docreader",
        "host=localhost dbname=docreader",
        "dbname=docreader",
    ],
)
def test_local_database_accepted(data_dir: Path, url: str) -> None:
    settings = load_settings(env_for(data_dir, DOCREADER_DATABASE_URL=url))
    assert settings.database_url == url


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://db.example.com/docreader",
        "postgresql://10.0.0.5/docreader",
        "postgresql://localhost,db.example.com/docreader",
        "postgresql:///docreader?host=db.example.com",
        "postgresql:///docreader?hostaddr=10.0.0.5",
        "host=192.168.1.10 dbname=docreader",
        "postgresql:///docreader?service=remote",
    ],
)
def test_remote_database_rejected(data_dir: Path, url: str) -> None:
    with pytest.raises(EnvironmentProblem, match="локальн"):
        load_settings(env_for(data_dir, DOCREADER_DATABASE_URL=url))


@pytest.mark.parametrize(
    "var, value",
    [("PGHOST", "db.example.com"), ("PGHOSTADDR", "10.0.0.5"), ("PGSERVICE", "remote")],
)
def test_remote_database_via_libpq_environment_rejected(
    data_dir: Path, var: str, value: str
) -> None:
    # libpq falls back to PGHOST/PGHOSTADDR/PGSERVICE when the URL names no host.
    with pytest.raises(EnvironmentProblem, match="локальн"):
        load_settings(env_for(data_dir, **{var: value}))


def test_local_pghost_accepted(data_dir: Path) -> None:
    load_settings(env_for(data_dir, PGHOST="/var/run/postgresql"))


def test_unparseable_database_url_rejected(data_dir: Path) -> None:
    with pytest.raises(EnvironmentProblem, match="DOCREADER_DATABASE_URL"):
        load_settings(env_for(data_dir, DOCREADER_DATABASE_URL="postgresql://[bad"))


# --- settings.toml -----------------------------------------------------------


def test_defaults_without_settings_file(data_dir: Path) -> None:
    s = load_settings(env_for(data_dir))
    assert s.text_min_chars == 20
    assert s.full_image_coverage == 0.85
    assert s.large_file_pages == 200


def test_overrides_applied(data_dir: Path) -> None:
    write_settings(
        data_dir,
        "[page_kinds]\ntext_min_chars = 5\nfull_image_coverage = 1\n"
        "[intake]\nlarge_file_pages = 3\n",
    )
    s = load_settings(env_for(data_dir))
    assert (s.text_min_chars, s.full_image_coverage, s.large_file_pages) == (5, 1.0, 3)


def test_partial_override_keeps_other_defaults(data_dir: Path) -> None:
    write_settings(data_dir, "[page_kinds]\nfull_image_coverage = 0.9\n")
    s = load_settings(env_for(data_dir))
    assert (s.text_min_chars, s.full_image_coverage, s.large_file_pages) == (20, 0.9, 200)


@pytest.mark.parametrize(
    "text",
    [
        "[page_kinds]\ntext_min_chars = 0\n",
        "[page_kinds]\ntext_min_chars = 2.5\n",
        "[page_kinds]\ntext_min_chars = true\n",
        "[page_kinds]\nfull_image_coverage = 0\n",
        "[page_kinds]\nfull_image_coverage = 1.01\n",
        "[page_kinds]\nfull_image_coverage = \"0.8\"\n",
        "[intake]\nlarge_file_pages = 0\n",
        "[page_kinds]\nunknown_key = 1\n",
        "[unknown_table]\nx = 1\n",
        "page_kinds = 1\n",
        "this is not toml",
    ],
)
def test_bad_settings_rejected(data_dir: Path, text: str) -> None:
    write_settings(data_dir, text)
    with pytest.raises(EnvironmentProblem, match=r"settings\.toml"):
        load_settings(env_for(data_dir))


def test_settings_for_run_is_json_serialisable(data_dir: Path) -> None:
    write_settings(data_dir, "[page_kinds]\ntext_min_chars = 7\n")
    resolved = load_settings(env_for(data_dir)).settings_for_run()
    assert json.loads(json.dumps(resolved)) == {
        "page_kinds": {"text_min_chars": 7, "full_image_coverage": 0.85},
        "intake": {"large_file_pages": 200},
        "reading": {
            "header_band": 0.1,
            "header_min_share": 0.5,
            "header_min_pages": 3,
            "non_russian_min_letters": 3,
            "unreadable_min_letter_share": 0.6,
            "unreadable_max_bad_share": 0.05,
            "unreadable_max_vowelless_share": 0.4,
            "column_min_lines": 3,
            "column_min_gap": 20.0,
            "column_gap_tolerance": 15.0,
            "wide_gap_factor": 2.5,
            "rotated_min_angle": 5.0,
        },
        "recognition": {
            "engine": "tesseract",
            "dpi": 300,
            "try_rotations": True,
            "page_min_quality": 0.9,
            "line_min_confidence": 0.6,
            "max_low_line_share": 0.2,
            "blank_max_ink_share": 0.003,
            "model_dir": "",
        },
        "structure": {
            "max_gap": 5,
            "requisites_pattern": r"реквизит|подписи\s+сторон|адреса\s+сторон|юридические\s+адреса",
        },
        "extraction": {  # feature 05; base_url is not recorded
            "model": "qwen3.6-27b-4bit",
            "mode": "md_json",
            "max_retries": 2,
            "timeout_s": 1800,
            "max_shown_chars": 150000,
            "temperature": 0.0,
            "seed": 0,
            "max_tokens": 2048,
            "extra_body": {"chat_template_kwargs": {"enable_thinking": False}},
        },
        "embedding": {  # feature 07; base_url is not recorded
            "model": "bge-m3",
            "timeout_s": 120,
            "batch_size": 16,
            "max_chars": 16000,
        },
    }


# --- [checks] (feature 06) ----------------------------------------------------


def test_checks_defaults_without_settings_file(data_dir: Path) -> None:
    c = load_settings(env_for(data_dir)).checks
    assert c.vat_rate == 20.0
    assert c.end_date_min == "2015-01-01"
    assert c.end_date_max == "2040-12-31"


def test_checks_values_read_from_file(data_dir: Path) -> None:
    write_settings(
        data_dir,
        "[checks]\nvat_rate = 18\nend_date_min = \"2016-01-01\"\n"
        "end_date_max = \"2030-06-30\"\n",
    )
    c = load_settings(env_for(data_dir)).checks
    assert (c.vat_rate, c.end_date_min, c.end_date_max) == (18.0, "2016-01-01", "2030-06-30")
    assert isinstance(c.vat_rate, float)


def test_checks_partial_override_keeps_other_defaults(data_dir: Path) -> None:
    write_settings(data_dir, "[checks]\nvat_rate = 0\n")
    c = load_settings(env_for(data_dir)).checks
    assert (c.vat_rate, c.end_date_min, c.end_date_max) == (0.0, "2015-01-01", "2040-12-31")


@pytest.mark.parametrize("vat", ["0", "100", "7.5"])
def test_checks_vat_rate_bounds_accepted(data_dir: Path, vat: str) -> None:
    write_settings(data_dir, f"[checks]\nvat_rate = {vat}\n")
    assert load_settings(env_for(data_dir)).checks.vat_rate == float(vat)


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ("[checks]\nvat_rate = -1\n", "vat_rate"),
        ("[checks]\nvat_rate = 100.5\n", "vat_rate"),
        ("[checks]\nvat_rate = \"20\"\n", "vat_rate"),
        ("[checks]\nvat_rate = true\n", "vat_rate"),
        ("[checks]\nend_date_min = \"2015-13-01\"\n", "end_date_min"),
        ("[checks]\nend_date_max = \"31.12.2040\"\n", "end_date_max"),
        ("[checks]\nend_date_min = 2015\n", "end_date_min"),
        ("[checks]\nend_date_min = \"2041-01-01\"\n", "end_date_min"),
        (
            "[checks]\nend_date_min = \"2020-01-01\"\nend_date_max = \"2019-12-31\"\n",
            "end_date_min",
        ),
        ("[checks]\nunknown_key = 1\n", "unknown_key"),
    ],
)
def test_bad_checks_settings_rejected(data_dir: Path, text: str, key: str) -> None:
    write_settings(data_dir, text)
    with pytest.raises(EnvironmentProblem, match=rf"settings\.toml.*checks\.{key}"):
        load_settings(env_for(data_dir))


# --- [table] (feature 10) -----------------------------------------------------


def test_table_defaults_without_settings_file(data_dir: Path) -> None:
    t = load_settings(env_for(data_dir)).table
    assert (t.max_tokens, t.max_retries, t.list_rows) == (512, 2, 20)


def test_table_values_read_from_file(data_dir: Path) -> None:
    write_settings(data_dir, "[table]\nmax_tokens = 1024\nmax_retries = 0\nlist_rows = 5\n")
    t = load_settings(env_for(data_dir)).table
    assert (t.max_tokens, t.max_retries, t.list_rows) == (1024, 0, 5)


def test_table_partial_override_keeps_other_defaults(data_dir: Path) -> None:
    write_settings(data_dir, "[table]\nlist_rows = 50\n")
    t = load_settings(env_for(data_dir)).table
    assert (t.max_tokens, t.max_retries, t.list_rows) == (512, 2, 50)


@pytest.mark.parametrize(
    "text",
    [
        "[table]\nmax_tokens = 1\n",
        "[table]\nmax_tokens = 8192\n",
        "[table]\nmax_retries = 0\n",
        "[table]\nmax_retries = 5\n",
        "[table]\nlist_rows = 1\n",
    ],
)
def test_table_bounds_accepted(data_dir: Path, text: str) -> None:
    write_settings(data_dir, text)
    load_settings(env_for(data_dir))


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ("[table]\nmax_tokens = 0\n", "max_tokens"),
        ("[table]\nmax_tokens = 8193\n", "max_tokens"),
        ("[table]\nmax_tokens = \"512\"\n", "max_tokens"),
        ("[table]\nmax_retries = -1\n", "max_retries"),
        ("[table]\nmax_retries = 6\n", "max_retries"),
        ("[table]\nmax_retries = 2.0\n", "max_retries"),
        ("[table]\nlist_rows = 0\n", "list_rows"),
        ("[table]\nlist_rows = true\n", "list_rows"),
        ("[table]\nunknown_key = 1\n", "unknown_key"),
    ],
)
def test_bad_table_settings_rejected(data_dir: Path, text: str, key: str) -> None:
    write_settings(data_dir, text)
    with pytest.raises(EnvironmentProblem, match=rf"settings\.toml.*table\.{key}"):
        load_settings(env_for(data_dir))


# --- inside_data_dir: the one «inside the data folder» check (feature 15, DR105) ----------


def test_inside_data_dir_accepts_a_path_inside(tmp_path: Path) -> None:
    from docreader.config import inside_data_dir

    data = tmp_path / "data"
    (data / "checks").mkdir(parents=True)
    target = data / "checks" / "queue-1"
    assert inside_data_dir(target, data) == target.resolve()


@pytest.mark.parametrize("outside", ["../elsewhere", "/etc", "checks/../../x"])
def test_inside_data_dir_rejects_a_path_outside(tmp_path: Path, outside: str) -> None:
    from docreader.config import inside_data_dir
    from docreader.errors import UserError

    data = tmp_path / "data"
    data.mkdir()
    target = Path(outside) if outside.startswith("/") else data / outside
    with pytest.raises(UserError) as err:
        inside_data_dir(target, data)
    assert "папк" in str(err.value)


def test_inside_data_dir_rejects_the_folder_itself_unless_allowed(tmp_path: Path) -> None:
    from docreader.config import inside_data_dir
    from docreader.errors import UserError

    data = tmp_path / "data"
    data.mkdir()
    with pytest.raises(UserError):
        inside_data_dir(data, data)
    assert inside_data_dir(data, data, allow_root=True) == data.resolve()


def test_inside_data_dir_follows_symlinks_out(tmp_path: Path) -> None:
    from docreader.config import inside_data_dir
    from docreader.errors import UserError

    data = tmp_path / "data"
    data.mkdir()
    (tmp_path / "outside").mkdir()
    (data / "link").symlink_to(tmp_path / "outside")
    with pytest.raises(UserError):
        inside_data_dir(data / "link" / "page.html", data)


def test_inside_data_dir_rejects_a_sibling_with_the_same_prefix(tmp_path: Path) -> None:
    from docreader.config import inside_data_dir
    from docreader.errors import UserError

    data = tmp_path / "data"
    data.mkdir()
    with pytest.raises(UserError):
        inside_data_dir(tmp_path / "data2" / "x.csv", data)


def test_inside_data_dir_resolves_a_relative_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from docreader.config import inside_data_dir
    from docreader.errors import UserError

    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.chdir(data)
    assert inside_data_dir(Path("eval/x.csv"), data) == (data / "eval" / "x.csv").resolve()
    with pytest.raises(UserError):
        inside_data_dir(Path("../x.csv"), data)


def test_inside_data_dir_accepts_a_link_that_stays_inside(tmp_path: Path) -> None:
    from docreader.config import inside_data_dir

    data = tmp_path / "data"
    (data / "real").mkdir(parents=True)
    (data / "link").symlink_to(data / "real")
    assert inside_data_dir(data / "link" / "x.csv", data) == (data / "real" / "x.csv").resolve()


def test_inside_data_dir_turns_a_bad_path_into_a_user_error(tmp_path: Path) -> None:
    from docreader.config import inside_data_dir
    from docreader.errors import UserError

    with pytest.raises(UserError):
        inside_data_dir(Path("a\0b"), tmp_path)
