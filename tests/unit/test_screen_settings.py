"""[screen] section of settings.toml (feature 12a, research R-3, data-model «ScreenSettings»)."""

from pathlib import Path

import pytest

from docreader.config import ScreenSettings, Settings, load_settings
from docreader.errors import EnvironmentProblem


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    d = tmp_path / "data"
    d.mkdir()
    return d


def env_for(data_dir: Path) -> dict[str, str]:
    return {"DOCREADER_DATA_DIR": str(data_dir)}


def write_settings(data_dir: Path, text: str) -> None:
    (data_dir / "settings.toml").write_text(text, encoding="utf-8")


def test_screen_default_port_in_settings(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, database_url="postgresql:///docreader")
    assert settings.screen == ScreenSettings()
    assert settings.screen.port == 8090


def test_screen_default_without_settings_file(data_dir: Path) -> None:
    assert load_settings(env_for(data_dir)).screen.port == 8090


def test_screen_port_read_from_file(data_dir: Path) -> None:
    write_settings(data_dir, "[screen]\nport = 8091\n")
    assert load_settings(env_for(data_dir)).screen.port == 8091


@pytest.mark.parametrize("port", ["1024", "65535"])
def test_screen_port_bounds_accepted(data_dir: Path, port: str) -> None:
    write_settings(data_dir, f"[screen]\nport = {port}\n")
    assert load_settings(env_for(data_dir)).screen.port == int(port)


@pytest.mark.parametrize(
    "text",
    [
        "[screen]\nport = 1023\n",
        "[screen]\nport = 65536\n",
        "[screen]\nport = \"8090\"\n",
        "[screen]\nport = true\n",
        "[screen]\nport = 8090.5\n",
    ],
)
def test_bad_screen_port_rejected(data_dir: Path, text: str) -> None:
    write_settings(data_dir, text)
    pattern = r"settings\.toml.*screen\.port.*целое от 1024 до 65535"
    with pytest.raises(EnvironmentProblem, match=pattern):
        load_settings(env_for(data_dir))


def test_screen_host_key_is_unknown(data_dir: Path) -> None:
    write_settings(data_dir, "[screen]\nhost = \"0.0.0.0\"\n")
    with pytest.raises(EnvironmentProblem, match=r"settings\.toml.*неизвестный ключ screen\.host"):
        load_settings(env_for(data_dir))


def test_settings_for_run_has_no_screen_key(data_dir: Path) -> None:
    write_settings(data_dir, "[screen]\nport = 8091\n")
    resolved = load_settings(env_for(data_dir)).settings_for_run()
    assert "screen" not in resolved
