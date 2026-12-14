"""Settings and privacy guards (research R-8; principle I of the constitution).

- DOCREADER_DATA_DIR is required and must lie outside the repository.
- DOCREADER_DATABASE_URL must point to a local PostgreSQL (Unix socket or loopback).
- Optional $DOCREADER_DATA_DIR/settings.toml holds the thresholds.
"""

from __future__ import annotations

import ipaddress
import os
import re
import tomllib
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import psycopg
from psycopg.conninfo import conninfo_to_dict

from docreader.errors import EnvironmentProblem, UserError

DEFAULT_DATABASE_URL = "postgresql:///docreader"
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
SETTINGS_FILE = "settings.toml"


def _find_git_root(start: Path) -> Path | None:
    for candidate in (start, *start.parents):
        if (candidate / ".git").exists():
            return candidate
    return None


# Repository that contains this package (None when installed outside a checkout).
REPO_ROOT = _find_git_root(Path(__file__).resolve().parent)


@dataclass(frozen=True)
class ReadingSettings:
    """Thresholds of the [reading] section (data-model «Настройки», research R-13)."""

    header_band: float = 0.1
    header_min_share: float = 0.5
    header_min_pages: int = 3
    non_russian_min_letters: int = 3
    unreadable_min_letter_share: float = 0.6
    unreadable_max_bad_share: float = 0.05
    unreadable_max_vowelless_share: float = 0.4
    column_min_lines: int = 3
    column_min_gap: float = 20.0
    column_gap_tolerance: float = 15.0
    wide_gap_factor: float = 2.5
    rotated_min_angle: float = 5.0


@dataclass(frozen=True)
class RecognitionSettings:
    """Values of the [recognition] section (data-model «Настройки», research R-2, R-6, R-9)."""

    engine: str = "tesseract"
    dpi: int = 300
    try_rotations: bool = True
    page_min_quality: float = 0.90  # quickstart Б6, 2026-11-22 (SC-007)
    line_min_confidence: float = 0.60
    max_low_line_share: float = 0.20
    blank_max_ink_share: float = 0.003
    model_dir: str = ""


@dataclass(frozen=True)
class StructureSettings:
    """Values of the [structure] section (data-model «Настройки», research R-10)."""

    max_gap: int = 5
    requisites_pattern: str = r"реквизит|подписи\s+сторон|адреса\s+сторон|юридические\s+адреса"


EXTRACTION_MODES = ("md_json", "json", "json_schema")


@dataclass(frozen=True)
class ExtractionSettings:
    """Values of the [extraction] section (feature 05, research R-11).

    `base_url` may only point to this machine (`is_local_model_url`, principle I); it is
    checked here when the file is read and again by `llm.load_client`.
    """

    base_url: str = "http://127.0.0.1:8080/v1"
    model: str = "qwen3.6-27b-4bit"
    mode: str = "md_json"
    max_retries: int = 2
    timeout_s: int = 1800
    max_shown_chars: int = 150000
    temperature: float = 0.0
    seed: int = 0
    max_tokens: int = 2048
    # Qwen3 thinks before answering by default: the thoughts eat max_tokens before the JSON
    # (seen on the Mac with mlx_lm.server, 2026-11-23). `extra_body = {}` sends nothing.
    extra_body: dict = field(
        default_factory=lambda: {"chat_template_kwargs": {"enable_thinking": False}}
    )


@dataclass(frozen=True)
class EmbeddingSettings:
    """Values of the [embedding] section (feature 07, research R-9).

    `base_url` may only point to this machine (`is_local_model_url`, principle I); it is
    checked here when the file is read and again by `embedding.load_embedder`.
    """

    base_url: str = "http://127.0.0.1:8081/v1"
    model: str = "bge-m3"
    timeout_s: int = 120
    batch_size: int = 16
    # at most this many characters of label and text go to the model (research R-6)
    max_chars: int = 16000


@dataclass(frozen=True)
class SearchSettings:
    """Values of the [search] section (feature 08, research R-9)."""

    candidates: int = 30  # candidates of each way of search
    rrf_k: int = 60
    rerank_candidates: int = 30  # how many first fused candidates the reranker reads
    results: int = 8  # never above rerank_candidates


@dataclass(frozen=True)
class RerankerSettings:
    """Values of the [reranker] section (feature 08, research R-9).

    `base_url` may only point to this machine (`is_local_model_url`, principle I); it is
    checked here when the file is read and again by `reranker.load_reranker`.
    """

    enabled: bool = True  # analyst's decision 2026-11-24; kept or dropped by measurement
    base_url: str = "http://127.0.0.1:8082/v1"
    model: str = "bge-reranker-v2-m3"
    timeout_s: int = 60
    # at most this many characters of query, label and text in one pair (research R-7)
    max_chars: int = 16000


@dataclass(frozen=True)
class AnswerSettings:
    """Values of the [answer] section (feature 09, research R-2).

    The model connection is `[extraction]`; only the answer's own values live here.
    """

    passages: int = 8  # passages given to the model; never above search.rerank_candidates
    max_tokens: int = 2048  # limit of the model's reply
    max_retries: int = 2  # Instructor repeats after a reply not in form (not the quote retry)


@dataclass(frozen=True)
class TableSettings:
    """Values of the [table] section (feature 10, research R-2).

    The model connection is `[extraction]`; only the table answer's own values live here.
    """

    max_tokens: int = 512  # limit of the model's reply
    max_retries: int = 2  # Instructor repeats after a reply not in form
    list_rows: int = 20  # rows of the list printed in the terminal; full list with --json


@dataclass(frozen=True)
class CheckSettings:
    """Values of the [checks] section (feature 06, research R-6)."""

    vat_rate: float = 20.0  # VAT rate in percent, used by the amount checks
    # allowed VAT rates in percent; a rate not in the list needs review
    vat_rates: tuple[float, ...] = (0.0, 10.0, 20.0, 22.0)
    end_date_min: str = "2015-01-01"  # ISO date; earliest accepted contract end date
    end_date_max: str = "2040-12-31"  # ISO date; latest accepted contract end date


@dataclass(frozen=True)
class ScreenSettings:
    """Values of the [screen] section (feature 12a, research R-3).

    The address is not configurable: the screen listens on 127.0.0.1 only.
    """

    port: int = 8090  # 8080–8082 are the model servers


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    database_url: str
    text_min_chars: int = 20
    full_image_coverage: float = 0.85
    large_file_pages: int = 200
    reading: ReadingSettings = field(default_factory=ReadingSettings)
    recognition: RecognitionSettings = field(default_factory=RecognitionSettings)
    structure: StructureSettings = field(default_factory=StructureSettings)
    extraction: ExtractionSettings = field(default_factory=ExtractionSettings)
    embedding: EmbeddingSettings = field(default_factory=EmbeddingSettings)
    search: SearchSettings = field(default_factory=SearchSettings)
    reranker: RerankerSettings = field(default_factory=RerankerSettings)
    answer: AnswerSettings = field(default_factory=AnswerSettings)
    table: TableSettings = field(default_factory=TableSettings)
    checks: CheckSettings = field(default_factory=CheckSettings)
    screen: ScreenSettings = field(default_factory=ScreenSettings)

    @property
    def originals_dir(self) -> Path:
        return self.data_dir / "originals"

    @property
    def reports_dir(self) -> Path:
        return self.data_dir / "reports"

    def settings_for_run(self) -> dict:
        """Resolved values recorded in run.settings (principle VI)."""
        return {
            "page_kinds": {
                "text_min_chars": self.text_min_chars,
                "full_image_coverage": self.full_image_coverage,
            },
            "intake": {"large_file_pages": self.large_file_pages},
            "reading": asdict(self.reading),
            "recognition": asdict(self.recognition),
            "structure": asdict(self.structure),
            # base_url is not recorded: it says where the server ran, not how fields were got
            "extraction": {
                k: v for k, v in asdict(self.extraction).items() if k != "base_url"
            },
            "embedding": {
                k: v for k, v in asdict(self.embedding).items() if k != "base_url"
            },
        }


def load_settings(env: Mapping[str, str] = os.environ) -> Settings:
    data_dir = _resolve_data_dir(env)
    database_url = env.get("DOCREADER_DATABASE_URL", "").strip() or DEFAULT_DATABASE_URL
    _check_local_database(database_url, env)
    return Settings(data_dir=data_dir, database_url=database_url, **_read_settings_file(data_dir))


# --- data folder -------------------------------------------------------------


def _resolve_data_dir(env: Mapping[str, str]) -> Path:
    raw = env.get("DOCREADER_DATA_DIR", "").strip()
    if not raw:
        raise EnvironmentProblem(
            "Не задана папка данных — укажите DOCREADER_DATA_DIR (папка вне репозитория)"
        )
    data_dir = Path(raw).expanduser().resolve()

    repos = {r for r in (REPO_ROOT, _find_git_root(Path.cwd().resolve())) if r is not None}
    for repo in repos:
        if data_dir == repo or data_dir.is_relative_to(repo):
            raise EnvironmentProblem(
                f"Папка данных {data_dir} лежит внутри репозитория {repo} — "
                "укажите в DOCREADER_DATA_DIR папку вне репозитория"
            )

    if data_dir.exists() and not data_dir.is_dir():
        raise EnvironmentProblem(
            f"DOCREADER_DATA_DIR указывает на файл, а не на папку: {data_dir}"
        )
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise EnvironmentProblem(
            f"Не удалось создать папку данных {data_dir}: {exc.strerror} — "
            "проверьте DOCREADER_DATA_DIR"
        ) from exc
    return data_dir


def inside_data_dir(path: Path, data_dir: Path, *, allow_root: bool = False) -> Path:
    """`path` resolved, if it lies inside `data_dir`; otherwise `UserError` (feature 15, DR105).

    The one check «inside the data folder» of the project: symlinks are followed, so a link
    that points out of the folder is refused. The folder itself counts only with `allow_root`.
    """
    try:  # no `~` expansion: the path checked must be the path the caller writes
        root = data_dir.resolve()
        resolved = path.resolve()
    except (OSError, ValueError) as exc:  # a NUL byte, a symlink loop
        raise UserError(f"Путь {str(path)!r} не разобран: {exc} — укажите другой") from None
    if resolved == root:
        if allow_root:
            return resolved
        raise UserError(f"Путь {resolved} — сама папка данных, а нужен файл или папка внутри неё")
    if root not in resolved.parents:
        raise UserError(f"Путь {resolved} вне папки данных {root} — укажите путь внутри неё")
    return resolved


def new_file_path(
    data_dir: Path, out: Path | None, name: str, now: datetime | None = None
) -> Path:
    """Where a new CSV goes: `--out` inside the data folder, else `eval/<name>-<time>.csv`.
    Never over an existing file: an explicit `--out` that exists is refused, a generated
    name gets a counter."""
    if out is not None:
        try:
            inside_data_dir(out, data_dir, allow_root=True)
        except UserError:
            raise UserError(
                "Файл можно записать только в папку данных (DOCREADER_DATA_DIR): "
                "значения договоров не выносятся из неё"
            ) from None
        if out.exists():
            raise UserError(f"Файл {out.name} уже есть — укажите другой путь, поверх не пишу")
        return out
    stamp = f"{now or datetime.now():%Y%m%d-%H%M%S}"
    path = data_dir / "eval" / f"{name}-{stamp}.csv"
    counter = 1
    while path.exists():
        counter += 1
        path = data_dir / "eval" / f"{name}-{stamp}-{counter}.csv"
    return path


def relative_label(path: Path, data_dir: Path) -> str:
    """How a file is named in records and output: relative to the data folder when it lies
    inside it (links followed, as `inside_data_dir`), else only its own name — never where
    outside the data folder it is (F-006, feature 15)."""
    try:
        resolved = inside_data_dir(path, data_dir, allow_root=True)
    except UserError:
        return path.name
    return resolved.relative_to(data_dir.resolve()).as_posix()


def copy_file(settings: Settings, copy_path: str) -> Path:
    """The document copy whose path the database stores, resolved inside the folder of copies.

    Intake puts every copy in `originals_dir`; a stored path that leads anywhere else (`..`,
    absolute, a link out, another file of the data folder) is `UserError`: nothing is opened
    or deleted there (F-007, feature 15). The path is resolved: to delete a copy that is a
    link, delete `data_dir / copy_path` after this check, not the returned target.
    """
    path = settings.data_dir / copy_path
    try:
        return inside_data_dir(path, settings.originals_dir)
    except UserError:
        raise UserError(
            f"Копия документа записана в базе вне папки копий: {copy_path!r} — "
            "документ не тронут"
        ) from None


def output_folder(folder: Path, env: Mapping[str, str] = os.environ) -> Path:
    """`folder` resolved, if it lies in the data folder of `env` (the folder itself counts).

    For scripts that write files with contract values next to a file the analyst names
    (F-002, feature 15): checked before any model or database work. `UserError` outside,
    `EnvironmentProblem` without `DOCREADER_DATA_DIR`.
    """
    return inside_data_dir(folder, _resolve_data_dir(env), allow_root=True)


# --- database address ----------------------------------------------------------


def _is_local_host(host: str) -> bool:
    # Empty host or a path means a Unix socket; "@" prefix is a Linux abstract socket.
    return host == "" or host.startswith(("/", "@")) or host in LOCAL_HOSTS


def _check_local_database(url: str, env: Mapping[str, str]) -> None:
    try:
        params = conninfo_to_dict(url)
    except psycopg.ProgrammingError as exc:
        raise EnvironmentProblem(
            f"Не удалось разобрать DOCREADER_DATABASE_URL: {exc} — проверьте адрес базы"
        ) from exc

    # libpq falls back to these environment variables for keys missing in the URL.
    host = params.get("host") or env.get("PGHOST", "")
    hostaddr = params.get("hostaddr") or env.get("PGHOSTADDR", "")
    service = params.get("service") or env.get("PGSERVICE", "")

    problems = [h for h in str(host).split(",") if not _is_local_host(h.strip())]
    problems += [h for h in str(hostaddr).split(",") if h.strip() and h.strip() not in LOCAL_HOSTS]
    if service:
        problems.append(f"service={service}")
    if problems:
        raise EnvironmentProblem(
            "База данных должна быть локальной (Unix-сокет, localhost, 127.0.0.1 или ::1), "
            f"получено: {', '.join(problems)} — исправьте DOCREADER_DATABASE_URL / PGHOST"
        )


def is_local_model_url(url: str) -> bool:
    """True when `url` is http(s) to localhost or a loopback IP (the model server, R-1).

    No user part, no other host: the language model is reached only on this machine
    (principle I). Used by `[extraction] base_url` and by `llm.load_client`.
    """
    try:
        parts = urlsplit(url.strip())
        host = parts.hostname
    except ValueError:
        return False
    if parts.scheme not in ("http", "https") or not host or "@" in parts.netloc:
        return False
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


# --- settings.toml ---------------------------------------------------------------

def _in_unit_interval(v: Any) -> bool:
    return 0 <= v <= 1


def _is_iso_date(v: str) -> bool:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
        return False
    try:
        date.fromisoformat(v)
    except ValueError:
        return False
    return True


def _is_compilable_pattern(v: str) -> bool:
    if not v.strip():
        return False
    try:
        re.compile(v)
    except re.error:
        return False
    return True


# A rule of settings.toml: (field name, type, check, the expected value in words).
_Rule = tuple[str, type, Callable[[Any], bool], str]


def _range(key: str, kind: type, lo: float, hi: float) -> _Rule:
    """A rule `lo ≤ value ≤ hi` whose message is made from the same bounds (F-023)."""
    noun = "целое" if kind is int else "число"
    return (key, kind, lambda v: lo <= v <= hi, f"{noun} от {lo} до {hi}")


# `base_url` and `model` of the three model servers: [extraction], [embedding], [reranker].
_MODEL_SERVER_RULES: dict[str, _Rule] = {
    "base_url": (
        "base_url",
        str,
        is_local_model_url,
        "адрес http(s) на этой машине: localhost, 127.0.0.1 или ::1 (принцип I)",
    ),
    "model": ("model", str, lambda v: bool(v.strip()), "непустая строка"),
}

# table -> key -> (field name, type, validator, description of the allowed range)
_SCHEMA: dict[str, dict[str, _Rule]] = {
    "page_kinds": {
        "text_min_chars": ("text_min_chars", int, lambda v: v >= 1, "целое ≥ 1"),
        "full_image_coverage": (
            "full_image_coverage",
            float,
            lambda v: 0 < v <= 1,
            "число в (0, 1]",
        ),
    },
    "intake": {
        "large_file_pages": ("large_file_pages", int, lambda v: v >= 1, "целое ≥ 1"),
    },
    # Keys of [reading] map one-to-one to ReadingSettings fields.
    "reading": {
        "header_band": ("header_band", float, lambda v: 0 < v <= 1, "число в (0, 1]"),
        "header_min_share": ("header_min_share", float, lambda v: 0 < v <= 1, "число в (0, 1]"),
        "header_min_pages": ("header_min_pages", int, lambda v: v >= 1, "целое ≥ 1"),
        "non_russian_min_letters": (
            "non_russian_min_letters",
            int,
            lambda v: v >= 1,
            "целое ≥ 1",
        ),
        "unreadable_min_letter_share": (
            "unreadable_min_letter_share",
            float,
            lambda v: 0 < v <= 1,
            "число в (0, 1]",
        ),
        "unreadable_max_bad_share": (
            "unreadable_max_bad_share",
            float,
            lambda v: 0 < v <= 1,
            "число в (0, 1]",
        ),
        "unreadable_max_vowelless_share": (
            "unreadable_max_vowelless_share",
            float,
            lambda v: 0 < v <= 1,
            "число в (0, 1]",
        ),
        "column_min_lines": ("column_min_lines", int, lambda v: v >= 2, "целое ≥ 2"),
        "column_min_gap": ("column_min_gap", float, lambda v: v >= 0, "число ≥ 0"),
        "column_gap_tolerance": ("column_gap_tolerance", float, lambda v: v >= 0, "число ≥ 0"),
        "wide_gap_factor": ("wide_gap_factor", float, lambda v: v > 0, "число > 0"),
        "rotated_min_angle": (
            "rotated_min_angle",
            float,
            lambda v: 0 <= v < 90,
            "число в [0, 90)",
        ),
    },
    # Keys of [recognition] map one-to-one to RecognitionSettings fields.
    # engine is deliberately not checked against the engine table here (T010 does it).
    "recognition": {
        "engine": ("engine", str, lambda v: True, "строка"),
        "dpi": _range("dpi", int, 72, 1200),
        "try_rotations": ("try_rotations", bool, lambda v: True, "true или false"),
        "page_min_quality": ("page_min_quality", float, _in_unit_interval, "число в [0, 1]"),
        "line_min_confidence": ("line_min_confidence", float, _in_unit_interval, "число в [0, 1]"),
        "max_low_line_share": ("max_low_line_share", float, _in_unit_interval, "число в [0, 1]"),
        "blank_max_ink_share": ("blank_max_ink_share", float, _in_unit_interval, "число в [0, 1]"),
        "model_dir": ("model_dir", str, lambda v: True, "строка"),
    },
    # Keys of [structure] map one-to-one to StructureSettings fields.
    "structure": {
        "max_gap": _range("max_gap", int, 0, 20),
        "requisites_pattern": (
            "requisites_pattern",
            str,
            _is_compilable_pattern,
            "непустая строка — регулярное выражение, которое компилируется",
        ),
    },
}
_SCHEMA["extraction"] = {
    # Keys of [extraction] map one-to-one to ExtractionSettings fields (research R-11).
    **_MODEL_SERVER_RULES,
    "mode": (
        "mode",
        str,
        lambda v: v in EXTRACTION_MODES,
        "одно из: " + ", ".join(EXTRACTION_MODES),
    ),
    "max_retries": _range("max_retries", int, 0, 5),
    "timeout_s": _range("timeout_s", int, 10, 7200),
    "max_shown_chars": _range("max_shown_chars", int, 1000, 1_000_000),
    "temperature": _range("temperature", float, 0, 2),
    "seed": ("seed", int, lambda v: v >= 0, "целое ≥ 0"),
    "max_tokens": _range("max_tokens", int, 256, 16384),
    "extra_body": ("extra_body", dict, lambda v: True, "таблица TOML"),
}
_SCHEMA["embedding"] = {
    # Keys of [embedding] map one-to-one to EmbeddingSettings fields (research R-9).
    **_MODEL_SERVER_RULES,
    "timeout_s": _range("timeout_s", int, 1, 7200),
    "batch_size": _range("batch_size", int, 1, 256),
    "max_chars": _range("max_chars", int, 1, 1_000_000),
}
_SCHEMA["search"] = {
    # Keys of [search] map one-to-one to SearchSettings fields (feature 08, research R-9).
    "candidates": _range("candidates", int, 1, 500),
    "rrf_k": _range("rrf_k", int, 1, 1000),
    "rerank_candidates": _range("rerank_candidates", int, 1, 200),
    "results": _range("results", int, 1, 200),
}
_SCHEMA["reranker"] = {
    # Keys of [reranker] map one-to-one to RerankerSettings fields (research R-9).
    "enabled": ("enabled", bool, lambda v: True, "true или false"),
    **_MODEL_SERVER_RULES,
    "timeout_s": _range("timeout_s", int, 1, 3600),
    "max_chars": _range("max_chars", int, 1, 1_000_000),
}
_SCHEMA["answer"] = {
    # Keys of [answer] map one-to-one to AnswerSettings fields (feature 09, research R-2).
    "passages": _range("passages", int, 1, 200),
    "max_tokens": _range("max_tokens", int, 64, 32768),
    "max_retries": _range("max_retries", int, 0, 5),
}
_SCHEMA["table"] = {
    # Keys of [table] map one-to-one to TableSettings fields (feature 10, research R-2).
    "max_tokens": _range("max_tokens", int, 1, 8192),
    "max_retries": _range("max_retries", int, 0, 5),
    "list_rows": ("list_rows", int, lambda v: v >= 1, "целое не меньше 1"),
}
_SCHEMA["checks"] = {
    # Keys of [checks] map one-to-one to CheckSettings fields (feature 06, research R-6).
    "vat_rate": _range("vat_rate", float, 0, 100),
    "vat_rates": (
        "vat_rates",
        tuple,
        lambda v: bool(v) and all(0 <= x <= 100 for x in v),
        "непустой список чисел от 0 до 100",
    ),
    "end_date_min": ("end_date_min", str, _is_iso_date, "дата в формате ГГГГ-ММ-ДД"),
    "end_date_max": ("end_date_max", str, _is_iso_date, "дата в формате ГГГГ-ММ-ДД"),
}
_SCHEMA["screen"] = {
    # Keys of [screen] map one-to-one to ScreenSettings fields (feature 12a, research R-3).
    # No host key on purpose: the screen always listens on 127.0.0.1.
    "port": _range("port", int, 1024, 65535),
}
READING_TABLE = "reading"
RECOGNITION_TABLE = "recognition"
STRUCTURE_TABLE = "structure"
EXTRACTION_TABLE = "extraction"
EMBEDDING_TABLE = "embedding"
SEARCH_TABLE = "search"
RERANKER_TABLE = "reranker"
ANSWER_TABLE = "answer"
TABLE_TABLE = "table"
CHECKS_TABLE = "checks"
SCREEN_TABLE = "screen"


def _type_matches(kind: type, value: Any) -> bool:
    # bool is a subclass of int in Python, so numbers and booleans are told apart explicitly.
    if kind is bool:
        return isinstance(value, bool)
    if kind is str:
        return isinstance(value, str)
    if kind is dict:
        return isinstance(value, dict)
    if kind is tuple:  # a TOML array of numbers
        return isinstance(value, list) and all(_type_matches(float, item) for item in value)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return kind is float or isinstance(value, int)


def _convert(kind: type, value: Any) -> Any:
    """The value in the type of the setting; a TOML array of numbers becomes a tuple of floats."""
    if kind is tuple:
        return tuple(float(item) for item in value)
    return kind(value)


def _read_settings_file(data_dir: Path) -> dict:
    path = data_dir / SETTINGS_FILE
    if not path.exists():
        return {}

    def bad(detail: str) -> EnvironmentProblem:
        return EnvironmentProblem(f"Ошибка в {path} (settings.toml): {detail}")

    try:
        doc = tomllib.loads(path.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise bad(f"файл не разобран — {exc}") from exc

    values: dict = {}
    reading_values: dict = {}
    recognition_values: dict = {}
    structure_values: dict = {}
    extraction_values: dict = {}
    embedding_values: dict = {}
    search_values: dict = {}
    reranker_values: dict = {}
    answer_values: dict = {}
    table_values: dict = {}
    checks_values: dict = {}
    screen_values: dict = {}
    for table, entries in doc.items():
        if table not in _SCHEMA:
            raise bad(f"неизвестный раздел [{table}]")
        if not isinstance(entries, dict):
            raise bad(f"«{table}» должен быть разделом [{table}]")
        if table == READING_TABLE:
            target = reading_values
        elif table == RECOGNITION_TABLE:
            target = recognition_values
        elif table == STRUCTURE_TABLE:
            target = structure_values
        elif table == EXTRACTION_TABLE:
            target = extraction_values
        elif table == EMBEDDING_TABLE:
            target = embedding_values
        elif table == SEARCH_TABLE:
            target = search_values
        elif table == RERANKER_TABLE:
            target = reranker_values
        elif table == ANSWER_TABLE:
            target = answer_values
        elif table == TABLE_TABLE:
            target = table_values
        elif table == CHECKS_TABLE:
            target = checks_values
        elif table == SCREEN_TABLE:
            target = screen_values
        else:
            target = values
        for key, value in entries.items():
            if key not in _SCHEMA[table]:
                raise bad(f"неизвестный ключ {table}.{key}")
            field, kind, valid, allowed = _SCHEMA[table][key]
            if not _type_matches(kind, value):
                raise bad(f"{table}.{key} = {value!r}: нужно {allowed}")
            value = _convert(kind, value)
            if not valid(value):
                raise bad(f"{table}.{key} = {value!r}: нужно {allowed}")
            target[field] = value
    if READING_TABLE in doc:
        values["reading"] = ReadingSettings(**reading_values)
    if RECOGNITION_TABLE in doc:
        values["recognition"] = RecognitionSettings(**recognition_values)
    if STRUCTURE_TABLE in doc:
        values["structure"] = StructureSettings(**structure_values)
    if EXTRACTION_TABLE in doc:
        values["extraction"] = ExtractionSettings(**extraction_values)
    if EMBEDDING_TABLE in doc:
        values["embedding"] = EmbeddingSettings(**embedding_values)
    if SEARCH_TABLE in doc:
        search = SearchSettings(**search_values)
        if search.results > search.rerank_candidates:
            raise bad(
                f"search.results = {search.results}: нужно не больше "
                f"search.rerank_candidates ({search.rerank_candidates})"
            )
        values["search"] = search
    if RERANKER_TABLE in doc:
        values["reranker"] = RerankerSettings(**reranker_values)
    if ANSWER_TABLE in doc:
        answer = AnswerSettings(**answer_values)
        # checked after all sections are read, so the order in the file does not matter
        rerank_candidates = SearchSettings(**search_values).rerank_candidates
        if answer.passages > rerank_candidates:
            raise bad(
                f"answer.passages = {answer.passages}: нужно не больше "
                f"search.rerank_candidates ({rerank_candidates})"
            )
        values["answer"] = answer
    if TABLE_TABLE in doc:
        values["table"] = TableSettings(**table_values)
    if CHECKS_TABLE in doc:
        checks = CheckSettings(**checks_values)
        # checked on the complete section, so a missing bound falls back to its default
        if date.fromisoformat(checks.end_date_min) > date.fromisoformat(checks.end_date_max):
            raise bad(
                f"checks.end_date_min = {checks.end_date_min!r}: нужно не позже "
                f"checks.end_date_max ({checks.end_date_max})"
            )
        values["checks"] = checks
    if SCREEN_TABLE in doc:
        values["screen"] = ScreenSettings(**screen_values)
    return values
