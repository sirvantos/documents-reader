"""The project's own code checks (feature 15, contracts/codecheck-cli.md).

Standard library only. Reads the `.py` files under `paths` and `test_paths` of
`[tool.codecheck]` in `pyproject.toml`, and `pyproject.toml` itself. Touches no network,
database or data folder.

Every check is a function `(Context, SourceFile) -> Iterable[Finding]` listed in `CHECKS`;
add a new check by writing the function and appending it there.
"""

from __future__ import annotations

import argparse
import ast
import io
import ipaddress
import re
import sys
import tokenize
import tomllib
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from functools import cached_property
from itertools import combinations
from keyword import iskeyword
from pathlib import Path

DEFAULT_CONFIG = Path(__file__).resolve().parents[1] / "pyproject.toml"
CONFIG_ERROR = 2


class ConfigError(Exception):
    """The `[tool.codecheck]` section is missing or wrong."""


@dataclass(frozen=True)
class Config:
    paths: tuple[str, ...]
    test_paths: tuple[str, ...]
    duplicate_tokens: int
    network_modules: dict[str, str]
    writer_modules: dict[str, str]


@dataclass(frozen=True)
class Context:
    root: Path
    config: Config


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    col: int  # 1-based
    code: str
    text: str

    def render(self) -> str:
        return f"{self.path}:{self.line}:{self.col}: {self.code} {self.text}"


@dataclass(frozen=True)
class Comment:
    line: int
    col: int  # 0-based, as tokenize gives it
    text: str  # the whole comment, starting with `#`


@dataclass
class SourceFile:
    """One parsed file: text, lines, comments (never string contents) and a lazy AST."""

    rel: str
    text: str
    is_test: bool
    comments: list[Comment] = field(default_factory=list)
    token_error: str | None = None

    @cached_property
    def lines(self) -> list[str]:
        return self.text.splitlines()

    @cached_property
    def tree(self) -> ast.Module:
        return ast.parse(self.text, filename=self.rel)

    @cached_property
    def nodes(self) -> list[ast.AST]:
        """Every node of the tree: walked once, read by every check."""
        return list(ast.walk(self.tree))

    @cached_property
    def calls(self) -> list[tuple[ast.Call, str | None]]:
        """Every call with its dotted name through the imports (one walk per file)."""
        aliases = import_aliases(self.nodes)
        return [
            (node, dotted(node.func, aliases))
            for node in self.nodes
            if isinstance(node, ast.Call)
        ]

    @classmethod
    def load(cls, rel: str, text: str, is_test: bool) -> SourceFile:
        source = cls(rel=rel, text=text, is_test=is_test)
        try:
            for tok in tokenize.generate_tokens(io.StringIO(text).readline):
                if tok.type == tokenize.COMMENT:
                    source.comments.append(Comment(tok.start[0], tok.start[1], tok.string))
        except (tokenize.TokenError, IndentationError, SyntaxError) as exc:
            source.token_error = str(exc)
        return source


Check = Callable[[Context, SourceFile], Iterable[Finding]]


# --- exception comments (the noqa and type-ignore kinds) --------------------------------------

CODE = r"[A-Za-z]+\d+"
NOQA_RE = re.compile(
    rf"(?:^|#)\s*noqa\b(?:\s*:\s*(?P<codes>{CODE}(?:\s*,\s*{CODE})*))?(?P<rest>.*)$"
)
TYPE_IGNORE_RE = re.compile(r"(?:^|#)\s*type:\s*ignore\b(?:\[(?P<codes>[^\]]*)\])?(?P<rest>.*)$")
SEPARATORS = " \t—–-:;"
SECURITY_TEST_CODES = {"S105", "S106", "S107"}


@dataclass(frozen=True)
class InlineException:
    line: int
    col: int  # 0-based
    kind: str  # "noqa" or "type: ignore"
    codes: tuple[str, ...]  # empty: no codes given
    reason: str  # empty: no reason given


def _noqa_reason(rest: str) -> str:
    reason = rest.strip(SEPARATORS).strip()
    return "" if re.fullmatch(rf"(?:{CODE}[\s,]*)+", reason) else reason  # codes are no reason


def _type_ignore_reason(rest: str) -> str:
    """The reason of `# type: ignore[x]` is a further `# …` comment after it."""
    rest = rest.strip()
    return rest.lstrip("#").strip() if rest.startswith("#") else ""


def inline_exceptions(source: SourceFile) -> list[InlineException]:
    found: list[InlineException] = []
    for comment in source.comments:
        body = comment.text
        match = NOQA_RE.search(body)
        if match:
            codes = tuple(c.strip().upper() for c in (match["codes"] or "").split(",") if c.strip())
            reason = _noqa_reason(match["rest"]) if codes else ""
            found.append(InlineException(comment.line, comment.col, "noqa", codes, reason))
            continue
        match = TYPE_IGNORE_RE.search(body)
        if match:
            codes = tuple(c.strip() for c in (match["codes"] or "").split(",") if c.strip())
            reason = _type_ignore_reason(match["rest"])
            found.append(InlineException(comment.line, comment.col, "type: ignore", codes, reason))
    return found


def _needs_reason(source: SourceFile, exc: InlineException) -> bool:
    if not source.is_test:
        return True
    if exc.kind != "noqa":
        return False
    return any(code in SECURITY_TEST_CODES or code.startswith("DR") for code in exc.codes)


def check_exception_reasons(ctx: Context, source: SourceFile) -> Iterable[Finding]:
    """DR301: an exception without codes or without a reason."""
    for exc in inline_exceptions(source):
        if not _needs_reason(source, exc):
            continue
        where = (source.rel, exc.line, exc.col + 1, "DR301")
        if exc.kind == "noqa" and not exc.codes:
            yield Finding(
                *where,
                "исключение без кодов: # noqa — укажите код правила и причину, "
                "например # noqa: S608 — причина",
            )
        elif exc.kind == "type: ignore" and not exc.codes:
            yield Finding(
                *where,
                "исключение без кода: # type: ignore — укажите код в скобках и причину, "
                "например # type: ignore[index]  # причина",
            )
        elif not exc.reason:
            codes = ", ".join(exc.codes)
            if exc.kind == "noqa":
                example = f"# noqa: {codes}"
                hint = "допишите причину после кода"
            else:
                example = f"# type: ignore[{codes}]"
                hint = "допишите комментарий с причиной после скобок"
            yield Finding(*where, f"исключение без причины: {example} — {hint}")


# --- names of called functions -----------------------------------------------------------------


def import_aliases(nodes: Iterable[ast.AST]) -> dict[str, str]:
    """Local name → dotted name it was imported as (`from shutil import copy2` → `shutil.copy2`)."""
    aliases: dict[str, str] = {}
    for node in nodes:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    aliases[alias.asname] = alias.name
                else:
                    top = alias.name.split(".")[0]
                    aliases[top] = top
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            for alias in node.names:
                aliases[alias.asname or alias.name] = f"{node.module}.{alias.name}"
    return aliases


def dotted(node: ast.expr, aliases: dict[str, str]) -> str | None:
    """`os.path.join` for a chain of names rooted in an import, None otherwise."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name) or node.id not in aliases:
        return None
    return ".".join([aliases[node.id], *reversed(parts)])


def calls(source: SourceFile) -> Iterable[tuple[ast.Call, str | None]]:
    return source.calls


def _at(source: SourceFile, node: ast.AST, code: str, text: str) -> Finding:
    line = getattr(node, "lineno", 1)
    col = getattr(node, "col_offset", 0) + 1
    return Finding(source.rel, line, col, code, text)


# --- DR101: an address that is not on this machine -----------------------------------------------

URL_RE = re.compile(r"\b(?:https?|wss?|ftp)://(?P<authority>[^/\s'\"?#]*)")


def _host(authority: str) -> str:
    """The host of `user:pw@host:port` (a user part never hides the real host)."""
    hostport = authority.rpartition("@")[2]
    if hostport.startswith("["):
        return hostport.split("]", 1)[0] + "]"
    return hostport.split(":", 1)[0]


def _local_host(host: str) -> bool:
    host = host.strip("[]").lower()
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def check_foreign_addresses(ctx: Context, source: SourceFile) -> Iterable[Finding]:
    """DR101: a URL in a string whose host is neither localhost nor a loopback IP.

    An empty host (`"http://"`, the start of an f-string) or a template (`{host}`) is checked
    where the address is used, not here.
    """
    reported: set[int] = set()
    for node in source.nodes:
        if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
            continue
        if node.lineno in reported:
            continue
        for match in URL_RE.finditer(node.value):
            host = _host(match["authority"])
            if host and "{" not in host and not _local_host(host):
                reported.add(node.lineno)
                yield _at(
                    source, node, "DR101",
                    f"адрес не на этой машине: {match[0]} — данные не уходят с машины; "
                    "если адрес нужен (пример, справка), напишите исключение с причиной",
                )
                break


# --- DR102: a network client outside network_modules ---------------------------------------------

_HTTP_VERBS = ("get", "post", "put", "patch", "delete", "head", "options", "request", "stream")
NETWORK_CALLS = {
    *(f"httpx.{name}" for name in ("Client", "AsyncClient", *_HTTP_VERBS)),
    *(f"httpx2.{name}" for name in ("Client", "AsyncClient", *_HTTP_VERBS)),
    *(f"requests.{name}" for name in ("Session", *_HTTP_VERBS)),
    "openai.OpenAI", "openai.AsyncOpenAI", "openai.Client", "openai.AsyncClient",
    "urllib.request.urlopen", "urllib.request.build_opener", "urllib.request.urlretrieve",
    "http.client.HTTPConnection", "http.client.HTTPSConnection",
    "smtplib.SMTP", "smtplib.SMTP_SSL", "ftplib.FTP", "ftplib.FTP_TLS", "telnetlib.Telnet",
    "aiohttp.ClientSession", "aiohttp.request", "urllib3.PoolManager", "urllib3.request",
    "websockets.connect", "paramiko.SSHClient",
    "socket.socket", "socket.create_connection", "asyncio.open_connection",
    "xmlrpc.client.ServerProxy", "imaplib.IMAP4", "imaplib.IMAP4_SSL", "poplib.POP3",
    "poplib.POP3_SSL", "webbrowser.open", "anthropic.Anthropic", "ollama.Client",
    "huggingface_hub.InferenceClient", "huggingface_hub.hf_hub_download",
}  # what opens a connection; Response, MockTransport and timeouts do not


def _is_network_call(name: str) -> bool:
    return name in NETWORK_CALLS


def check_network_clients(ctx: Context, source: SourceFile) -> Iterable[Finding]:
    """DR102: a call into a network library outside the listed network modules."""
    if source.rel in ctx.config.network_modules:
        return
    for node, name in calls(source):
        if name and _is_network_call(name):
            yield _at(
                source, node, "DR102",
                f"сетевой вызов {name} вне сетевых модулей — в сеть ходят только модули "
                "из [tool.codecheck.network_modules] (к модели по петлевому адресу)",
            )


# --- DR103: a program that sends data off the machine ---------------------------------------------

SENDERS = {
    "scp", "ssh", "sftp", "rsync", "curl", "wget", "nc", "ncat", "netcat", "ftp", "lftp",
    "telnet", "socat", "rclone", "aws", "gsutil", "gcloud", "az", "gh", "sendmail", "mail",
    "mailx", "smbclient", "ssh-copy-id",
}
GIT_SENDING = {"push", "send-email", "request-pull"}
RUNNERS = (
    "subprocess.", "os.system", "os.popen", "os.exec", "os.spawn", "asyncio.create_subprocess",
)
SHELL_SPLIT = re.compile(r"\|\|?|&&|;|\n")


def _list_values(nodes: Iterable[ast.AST]) -> dict[str, list[ast.expr]]:
    """Name → the list or tuple literals assigned to it anywhere in the file."""
    values: dict[str, list[ast.expr]] = {}
    for node in nodes:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and isinstance(node.value, (ast.List, ast.Tuple))):
            values.setdefault(node.targets[0].id, []).append(node.value)
    return values


def _command_words(arg: ast.expr, lists: dict[str, list[ast.expr]]) -> list[str]:
    """Every literal word of a command: list elements (so `sh -c`, `env` and `sudo` wrappers
    do not hide the program), each part of a shell string, a list held in a variable."""
    if isinstance(arg, ast.Name):
        return [w for value in lists.get(arg.id, []) for w in _command_words(value, {})]
    if isinstance(arg, (ast.List, ast.Tuple)):
        return [w for element in arg.elts for w in _command_words(element, {})]
    while isinstance(arg, ast.BinOp):
        arg = arg.left
    if isinstance(arg, ast.JoinedStr) and arg.values:
        arg = arg.values[0]
    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
        return [word for part in SHELL_SPLIT.split(arg.value) for word in part.split()]
    return []


def _sender(words: list[str]) -> str | None:
    programs = [word.rsplit("/", 1)[-1] for word in words]
    for program in programs:
        if program in SENDERS:
            return program
    if "git" in programs and GIT_SENDING & set(programs):
        return "git push"
    return None


def check_sending_programs(ctx: Context, source: SourceFile) -> Iterable[Finding]:
    """DR103: scp, ssh, rsync, curl, wget, nc … started from the code."""
    lists = _list_values(source.nodes)
    for node, name in calls(source):
        if not name or not name.startswith(RUNNERS):
            continue
        command = node.args[0] if node.args else next(
            (k.value for k in node.keywords if k.arg == "args"), None
        )
        program = _sender(_command_words(command, lists)) if command is not None else None
        if program:
            yield _at(
                source, node, "DR103",
                f"запуск {program}: программа отправляет данные с машины — "
                "так данные не выносят (принцип I)",
            )


# --- DR106: a private key or a token ------------------------------------------------------------

SECRET_RES = (
    ("закрытый ключ", re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----")),
    ("токен вида sk-…", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}")),
    ("токен GitHub", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}")),
    ("ключ AWS", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("токен Slack", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    ("ключ Google", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
)


def check_secrets(ctx: Context, source: SourceFile) -> Iterable[Finding]:
    """DR106: a private key or a token-shaped string anywhere in the file, comments included."""
    for number, line in enumerate(source.lines, start=1):
        for what, pattern in SECRET_RES:
            match = pattern.search(line)
            if match:
                yield Finding(
                    source.rel, number, match.start() + 1, "DR106",
                    f"{what} в коде — секретов в репозитории нет; уберите его",
                )
                break


# --- DR104: writing files outside writer_modules -----------------------------------------------

WRITE_FUNCTIONS = {
    "os.makedirs", "os.mkdir", "os.remove", "os.unlink", "os.rename", "os.replace", "os.rmdir",
    "os.removedirs", "os.symlink", "os.link", "os.truncate",
    "shutil.copy", "shutil.copy2", "shutil.copyfile", "shutil.copytree", "shutil.move",
    "shutil.rmtree", "shutil.make_archive", "shutil.unpack_archive",
    "tempfile.mkdtemp", "tempfile.mkstemp", "tempfile.NamedTemporaryFile",
    "tempfile.TemporaryDirectory", "tempfile.TemporaryFile", "tempfile.SpooledTemporaryFile",
    "logging.FileHandler", "logging.handlers.RotatingFileHandler",
    "logging.handlers.TimedRotatingFileHandler",
}
OPEN_FUNCTIONS = {"io.open", "builtins.open", "codecs.open"}
WRITE_METHODS = {
    "write_text", "write_bytes", "mkdir", "unlink", "rmdir", "touch", "symlink_to", "hardlink_to",
}
ONE_TARGET_METHODS = {"rename", "replace"}  # Path.rename(target); str.replace takes two
SAVE_METHODS = {"save", "savefig"}  # images and PDFs saved to a path


def _write_mode(node: ast.Call, position: int) -> bool:
    mode: ast.expr | None = node.args[position] if len(node.args) > position else None
    for keyword in node.keywords:
        if keyword.arg == "mode":
            mode = keyword.value
    if mode is None:
        return False  # the default mode reads
    if not (isinstance(mode, ast.Constant) and isinstance(mode.value, str)):
        return True  # a mode the code does not show may write
    return any(flag in mode.value for flag in "wax+")


def _is_write(node: ast.Call, name: str | None) -> bool:
    func = node.func
    if name in WRITE_FUNCTIONS:
        return True
    if name and name.startswith("pathlib.Path."):  # Path.write_text(p, …) unbound
        return name.rsplit(".", 1)[1] in WRITE_METHODS | ONE_TARGET_METHODS
    if name in OPEN_FUNCTIONS or (isinstance(func, ast.Name) and func.id == "open"):
        return _write_mode(node, 1)
    if not isinstance(func, ast.Attribute) or name is not None:
        return False
    method = func.attr
    if method == "open":
        return _write_mode(node, 0)
    if method in WRITE_METHODS:
        return True
    if method in ONE_TARGET_METHODS:
        receiver_is_text = isinstance(func.value, (ast.Constant, ast.JoinedStr))
        return len(node.args) == 1 and not node.keywords and not receiver_is_text
    if method in SAVE_METHODS:
        return bool(node.args)
    return False


def check_writes(ctx: Context, source: SourceFile) -> Iterable[Finding]:
    """DR104: a file written, created or removed in a module that is not a listed writer."""
    if source.is_test or source.rel in ctx.config.writer_modules:
        return
    for node, name in calls(source):
        if _is_write(node, name):
            what = name or ast.unparse(node.func).rsplit(".", 1)[-1]
            yield _at(
                source, node, "DR104",
                f"запись в файл ({what}) в модуле не из списка писателей — добавьте модуль в "
                "[tool.codecheck.writer_modules] с причиной: откуда путь и чем он проверен "
                "(config.inside_data_dir)",
            )


# --- DR105: an own «inside the data folder» check -----------------------------------------------

SHARED_DATA_CHECK = "docreader/config.py"


def check_own_data_folder_checks(ctx: Context, source: SourceFile) -> Iterable[Finding]:
    """DR105: `relative_to` / `is_relative_to` against the data folder outside config.py."""
    if source.is_test or source.rel.endswith(SHARED_DATA_CHECK):
        return
    # names that hold the data folder: `data = settings.data_dir.resolve()`
    holders = {
        node.targets[0].id
        for node in source.nodes
        if isinstance(node, ast.Assign) and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name) and "data_dir" in ast.unparse(node.value)
    }

    def is_data_folder(arg: ast.expr) -> bool:
        names = {n.id for n in ast.walk(arg) if isinstance(n, ast.Name)}
        return "data_dir" in ast.unparse(arg) or bool(names & holders)

    for node in source.nodes:
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in ("relative_to", "is_relative_to")
            and node.args
        ):
            continue
        if is_data_folder(node.args[0]):
            yield _at(
                source, node, "DR105",
                f"своя проверка «внутри папки данных» ({node.func.attr}) — используйте "
                "общую config.inside_data_dir",
            )


# --- DR107: a model client that trusts the environment (lesson L-04) ----------------------------

_ENV_CLIENTS = {
    *(
        f"{module}.{name}"
        for module in ("httpx", "httpx2")
        for name in ("Client", "AsyncClient", *_HTTP_VERBS)
    ),
    "openai.DefaultHttpxClient", "openai.DefaultAsyncHttpxClient",  # httpx clients underneath
}
_OPENAI_CLIENTS = {
    "openai.OpenAI", "openai.AsyncOpenAI", "openai.Client", "openai.AsyncClient",
    "openai.AzureOpenAI", "openai.AsyncAzureOpenAI",
}
# requests reads proxy variables with no argument to stop it: only through an exception
_REQUESTS_CALLS = {f"requests.{name}" for name in ("Session", *_HTTP_VERBS)}


def _keyword(node: ast.Call, name: str) -> ast.expr | None:
    return next((k.value for k in node.keywords if k.arg == name), None)


def _is_checked_client(value: ast.expr | None, aliases: dict[str, str]) -> bool:
    """`http_client=` is a direct call of an httpx client (DR107 checks that call itself);
    None, a name or a factory call cannot be seen through."""
    return isinstance(value, ast.Call) and dotted(value.func, aliases) in _ENV_CLIENTS


def check_trusted_environment(ctx: Context, source: SourceFile) -> Iterable[Finding]:
    """DR107: an HTTP client that reads proxy variables and .netrc (trust_env not False), or
    an OpenAI client that builds such a client itself (no http_client)."""
    if source.is_test:
        return
    aliases = import_aliases(source.nodes)
    for node, name in calls(source):
        if name in _ENV_CLIENTS:
            value = _keyword(node, "trust_env")
            if not (isinstance(value, ast.Constant) and value.value is False):
                yield _at(
                    source, node, "DR107",
                    f"{name} без trust_env=False — клиент прочитает переменные прокси и .netrc, "
                    "запрос к модели может уйти с машины (принцип I)",
                )
        elif name in _OPENAI_CLIENTS and not _is_checked_client(
            _keyword(node, "http_client"), aliases
        ):
            yield _at(
                source, node, "DR107",
                f"{name} без своего http_client — свой клиент OpenAI читает переменные прокси; "
                "передайте вызов клиента httpx с trust_env=False прямо в http_client",
            )
        elif name in _REQUESTS_CALLS:
            yield _at(
                source, node, "DR107",
                f"{name} читает переменные прокси — к модели ходите через httpx с "
                "trust_env=False",
            )


# --- DR302: an `except` that loses the failure silently (lesson L-09) --------------------------


_EMPTY_FACTORIES = {"set", "list", "dict", "tuple", "frozenset"}


def _is_empty(value: ast.expr | None) -> bool:
    """None, "", b"", (), [], {} or set() and the like; 0 and False are answers, not empties."""
    if value is None:
        return True
    if isinstance(value, ast.Constant):
        return value.value is None or value.value in ("", b"")
    if isinstance(value, ast.Tuple | ast.List):
        return not value.elts
    if isinstance(value, ast.Dict):
        return not value.keys
    return (
        isinstance(value, ast.Call)
        and isinstance(value.func, ast.Name)
        and value.func.id in _EMPTY_FACTORIES
        and not value.args
        and not value.keywords
    )


def _says_nothing(stmt: ast.stmt) -> bool:
    if isinstance(stmt, ast.Pass | ast.Continue):
        return True
    if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant):
        return stmt.value.value is Ellipsis or isinstance(stmt.value.value, str)
    return isinstance(stmt, ast.Return) and _is_empty(stmt.value)


def check_silent_excepts(ctx: Context, source: SourceFile) -> Iterable[Finding]:
    """DR302: an `except` whose whole body is `pass`, `...`, a docstring, `continue` or a
    return of nothing. The exception goes on the `except` line (its first line)."""
    if source.is_test:
        return
    for node in source.nodes:
        if (
            isinstance(node, ast.ExceptHandler)
            and len(node.body) == 1
            and _says_nothing(node.body[0])
        ):
            yield _at(
                source, node, "DR302",
                "except без следа — сбой выглядит как «ничего нет»: назовите потерянное "
                "(счётчик, причина) или поставьте исключение с причиной",
            )


CHECKS: list[Check] = [
    check_exception_reasons,
    check_foreign_addresses,
    check_network_clients,
    check_sending_programs,
    check_secrets,
    check_writes,
    check_own_data_folder_checks,
    check_trusted_environment,
    check_silent_excepts,
]
# an exception with such a code on the line silences it; DR104 only through writer_modules
EXEMPTABLE = re.compile(r"DR10[1235-7]|DR302")


# --- DR201: duplicated code (research R-3, data-model section 4) -----------------------------

SKIPPED_TOKENS = frozenset({
    tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT,
    tokenize.ENCODING, tokenize.ENDMARKER,
})
STRING_TOKENS = frozenset({
    tokenize.STRING,
    # f-string parts are tokens of their own since Python 3.12
    *(getattr(tokenize, name) for name in ("FSTRING_START", "FSTRING_MIDDLE", "FSTRING_END")
      if hasattr(tokenize, name)),
})
HASH_BASE = 1_000_003
HASH_MOD = (1 << 61) - 1
Position = tuple[int, int]  # (line, column) as tokenize gives them


@dataclass(frozen=True)
class DupToken:
    symbol: str  # names, strings and numbers are normalised to one symbol each
    line: int


@dataclass(frozen=True)
class Place:
    path: str
    first: int  # first line of the fragment
    last: int


@dataclass(frozen=True)
class DuplicatePair:
    length: int  # in tokens
    a: Place
    b: Place
    exempt: bool

    def places(self) -> str:
        a, b = self.a, self.b
        return f"{a.path}:{a.first}-{a.last} ~ {b.path}:{b.first}-{b.last}"


@dataclass(frozen=True)
class DuplicateScan:
    pairs: list[DuplicatePair]
    total_tokens: int
    covered_tokens: int


def _is_docstring(body: list[ast.stmt]) -> bool:
    first = body[0] if body else None
    return (
        isinstance(first, ast.Expr)
        and isinstance(first.value, ast.Constant)
        and isinstance(first.value.value, str)
    )


def _dropped_spans(tree: ast.Module) -> list[tuple[Position, Position]]:
    """Spans of import statements and docstrings: no role for duplicates."""
    spans: list[tuple[Position, Position]] = []
    for node in ast.walk(tree):
        dropped: list[ast.stmt] = []
        if isinstance(node, ast.Import | ast.ImportFrom):
            dropped.append(node)
        elif isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            if _is_docstring(node.body):
                dropped.append(node.body[0])
        for stmt in dropped:
            if stmt.end_lineno is not None and stmt.end_col_offset is not None:
                start = (stmt.lineno, stmt.col_offset)
                spans.append((start, (stmt.end_lineno, stmt.end_col_offset)))
    return sorted(spans)


def _dup_symbol(tok: tokenize.TokenInfo) -> str:
    if tok.type == tokenize.NAME:
        return tok.string if iskeyword(tok.string) else "<name>"
    if tok.type in STRING_TOKENS:
        return "<string>"
    if tok.type == tokenize.NUMBER:
        return "<number>"
    return tok.string


def dup_tokens(source: SourceFile) -> list[DupToken]:
    """Normalised tokens of a file without comments, docstrings and imports."""
    spans = _dropped_spans(source.tree)
    out: list[DupToken] = []
    span = 0
    for tok in tokenize.generate_tokens(io.StringIO(source.text).readline):
        if tok.type in SKIPPED_TOKENS:
            continue
        while span < len(spans) and spans[span][1] <= tok.start:
            span += 1
        if span < len(spans) and spans[span][0] <= tok.start:
            continue
        out.append(DupToken(_dup_symbol(tok), tok.start[0]))
    return out


def _window_groups(streams: list[list[int]], window: int) -> Iterable[list[tuple[int, int]]]:
    """Groups of equal windows: lists of (stream number, start index), at least two each."""
    top = pow(HASH_BASE, window - 1, HASH_MOD)
    index: defaultdict[int, list[tuple[int, int]]] = defaultdict(list)
    for number, symbols in enumerate(streams):
        if len(symbols) < window:
            continue
        value = 0
        for symbol in symbols[:window]:
            value = (value * HASH_BASE + symbol) % HASH_MOD
        index[value].append((number, 0))
        for start in range(1, len(symbols) - window + 1):
            value = (value - symbols[start - 1] * top) * HASH_BASE + symbols[start + window - 1]
            value %= HASH_MOD
            index[value].append((number, start))
    for occurrences in index.values():
        if len(occurrences) < 2:
            continue
        by_content: defaultdict[tuple[int, ...], list[tuple[int, int]]] = defaultdict(list)
        for number, start in occurrences:  # a hash may collide: group by the real content
            by_content[tuple(streams[number][start:start + window])].append((number, start))
        yield from (group for group in by_content.values() if len(group) > 1)


def scan_duplicates(sources: list[SourceFile], window: int) -> DuplicateScan:
    """Find pairs of places with at least `window` equal normalised tokens."""
    files: list[tuple[SourceFile, list[DupToken]]] = []
    for source in sources:
        if source.is_test or source.token_error:
            continue
        try:
            files.append((source, dup_tokens(source)))
        except SyntaxError:  # noqa: DR302 — reported as DR000 by run_checks
            continue
    ids: dict[str, int] = {}
    streams = [[ids.setdefault(t.symbol, len(ids)) for t in tokens] for _, tokens in files]
    starts: defaultdict[tuple[int, int, int], list[int]] = defaultdict(list)
    for group in _window_groups(streams, window):
        for (na, ia), (nb, ib) in combinations(sorted(group), 2):
            starts[(na, nb, ia - ib)].append(ia)
    exempt_lines = [
        {exc.line for exc in inline_exceptions(source) if "DR201" in exc.codes}
        for source, _ in files
    ]
    pairs: list[DuplicatePair] = []
    covered: list[list[tuple[int, int]]] = [[] for _ in files]
    for (na, nb, diagonal), firsts in starts.items():
        firsts.sort()
        run_start = previous = firsts[0]
        for current in [*firsts[1:], -1]:
            if current != -1 and current == previous + 1:
                previous = current
                continue
            length = previous - run_start + window
            ib = run_start - diagonal
            if na != nb or -diagonal >= length:  # two places of one file must not overlap
                ta, tb = files[na][1], files[nb][1]
                a = Place(files[na][0].rel, ta[run_start].line, ta[run_start + length - 1].line)
                b = Place(files[nb][0].rel, tb[ib].line, tb[ib + length - 1].line)
                marked = any(
                    place.first <= line <= place.last
                    for place, lines in ((a, exempt_lines[na]), (b, exempt_lines[nb]))
                    for line in lines
                )
                pairs.append(DuplicatePair(length, a, b, marked))
                covered[na].append((run_start, run_start + length))
                covered[nb].append((ib, ib + length))
            run_start = previous = current
    pairs.sort(key=lambda p: (-p.length, p.a.path, p.a.first, p.b.path, p.b.first))
    return DuplicateScan(
        pairs,
        sum(len(tokens) for _, tokens in files),
        sum(_union_length(ranges) for ranges in covered),
    )


def _union_length(ranges: list[tuple[int, int]]) -> int:
    total = 0
    end = -1
    for start, stop in sorted(ranges):
        start = max(start, end)
        if stop > start:
            total += stop - start
            end = stop
    return total


def check_duplicates(ctx: Context, sources: list[SourceFile]) -> list[Finding]:
    """DR201: one finding per pair of equal places that has no exception."""
    scan = scan_duplicates(sources, ctx.config.duplicate_tokens)
    return [
        Finding(
            pair.a.path, pair.a.first, 1, "DR201",
            f"повтор {pair.length} лексем: {pair.places()} — вынесите общее или напишите "
            "исключение с причиной",
        )
        for pair in scan.pairs
        if not pair.exempt
    ]


def print_duplicates(ctx: Context, sources: list[SourceFile]) -> None:
    scan = scan_duplicates(sources, ctx.config.duplicate_tokens)
    exempt = sum(pair.exempt for pair in scan.pairs)
    share = f"{100 * scan.covered_tokens / scan.total_tokens if scan.total_tokens else 0:.1f}"
    print(
        f"порог {ctx.config.duplicate_tokens} лексем; пар {len(scan.pairs)} "
        f"(из них с исключением {exempt}); доля {share.replace('.', ',')}% лексем src+scripts"
    )
    for pair in scan.pairs:
        print(f"{pair.length} лексем: {pair.places()}{' (исключение)' if pair.exempt else ''}")


# --- rule-level exceptions in pyproject.toml ------------------------------------------------

S_CODE_RE = re.compile(r'"(S\d+)"')
HEADER_RE = re.compile(r"^\s*\[+([^\]]+)\]+\s*(?:#.*)?$")


@dataclass(frozen=True)
class RuleException:
    line: int
    col: int  # 1-based
    code: str
    reason: str  # empty: no comment


def _trailing_comment(line: str) -> str:
    """The `# …` after the last string quote on the line, or empty."""
    index = line.rfind('"')
    tail = line[index + 1 :] if index >= 0 else line
    pos = tail.find("#")
    return tail[pos + 1 :].strip() if pos >= 0 else ""


def pyproject_rule_exceptions(lines: list[str]) -> list[RuleException]:
    """Ruff `S` codes in `[tool.ruff.lint] ignore` and `[…per-file-ignores]` with their comments.

    Line based on purpose: `tomllib` drops comments. A comment counts if it trails the code's
    line or is a comment-only line directly above it.
    """
    result: list[RuleException] = []
    section = ""
    in_ignore = False
    depth = 0
    for number, line in enumerate(lines, start=1):
        header = HEADER_RE.match(line)
        if header and depth == 0:
            section = header[1].strip()
            in_ignore = False
            continue
        active = False
        starts = section == "tool.ruff.lint" and not in_ignore and re.match(r"^\s*ignore\s*=", line)
        if starts:
            in_ignore = True
            depth = 0
        if section == "tool.ruff.lint":
            active = in_ignore
        elif section == "tool.ruff.lint.per-file-ignores":
            active = True
        if not active:
            continue
        for match in S_CODE_RE.finditer(line):
            reason = _trailing_comment(line)
            if not reason and number >= 2:
                above = lines[number - 2].strip()
                if above.startswith("#"):
                    reason = above.lstrip("#").strip()
            result.append(RuleException(number, match.start(1) + 1, match[1], reason))
        if in_ignore:
            bare = re.sub(r'"[^"]*"', "", line).split("#", 1)[0]
            depth += bare.count("[") - bare.count("]")
            if depth <= 0:
                in_ignore = False
    return result


def check_pyproject(ctx: Context, lines: list[str]) -> Iterable[Finding]:
    for exc in pyproject_rule_exceptions(lines):
        if not exc.reason:
            yield Finding(
                "pyproject.toml",
                exc.line,
                exc.col,
                "DR301",
                f"исключение без причины: {exc.code} в настройках ruff — допишите комментарий "
                "с причиной в этой строке или строкой выше",
            )


# --- configuration --------------------------------------------------------------------------


def _str_list(table: dict[str, object], key: str) -> tuple[str, ...]:
    value = table.get(key)
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ConfigError(f"[tool.codecheck] {key} должен быть списком строк")
    return tuple(value)


def _reason_table(table: dict[str, object], key: str) -> dict[str, str]:
    value = table.get(key)
    if not isinstance(value, dict):
        raise ConfigError(f"[tool.codecheck.{key}] нет таблицы: добавьте пустую или с путями")
    result: dict[str, str] = {}
    for path, reason in value.items():
        if not isinstance(reason, str) or not reason.strip():
            raise ConfigError(f"[tool.codecheck.{key}] у «{path}» пустая причина — напишите её")
        result[path] = reason.strip()
    return result


def load_config(path: Path) -> Config:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConfigError(f"не удалось прочитать {path}: {exc.strerror}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path.name} не разобран: {exc}") from exc
    section = data.get("tool", {}).get("codecheck")
    if not isinstance(section, dict):
        raise ConfigError(f"в {path.name} нет раздела [tool.codecheck] — добавьте его")
    tokens = section.get("duplicate_tokens")
    if not isinstance(tokens, int) or isinstance(tokens, bool) or tokens <= 0:
        raise ConfigError("[tool.codecheck] duplicate_tokens должен быть целым числом больше 0")
    config = Config(
        paths=_str_list(section, "paths"),
        test_paths=_str_list(section, "test_paths"),
        duplicate_tokens=tokens,
        network_modules=_reason_table(section, "network_modules"),
        writer_modules=_reason_table(section, "writer_modules"),
    )
    for key, table in (("network_modules", config.network_modules),
                       ("writer_modules", config.writer_modules)):
        for rel in table:
            if not (path.parent / rel).is_file():
                raise ConfigError(
                    f"[tool.codecheck.{key}] «{rel}» — такого файла нет: уберите строку"
                )
    return config


# --- walking and running --------------------------------------------------------------------


def _py_files(root: Path, entries: Iterable[str]) -> list[Path]:
    files: set[Path] = set()
    for entry in entries:
        base = root / entry
        if base.is_file() and base.suffix == ".py":
            files.add(base)
        elif base.is_dir():
            files.update(p for p in base.rglob("*.py") if p.is_file())
    return sorted(files)


def _rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def collect_sources(ctx: Context, only: list[str]) -> list[SourceFile]:
    cfg = ctx.config
    missing = [item for item in only if not Path(item).exists()]
    if missing:
        raise ConfigError(f"нет такого пути: {', '.join(missing)}")
    wanted = [(root_rel, False) for root_rel in cfg.paths] + [(t, True) for t in cfg.test_paths]
    selected = {Path(item).resolve() for item in only}

    def chosen(path: Path) -> bool:
        return not selected or any(path == s or s in path.parents for s in selected)

    sources: list[SourceFile] = []
    seen: set[Path] = set()
    for entry, is_test in wanted:
        for path in _py_files(ctx.root, [entry]):
            if path in seen or not chosen(path.resolve()):
                continue
            seen.add(path)
            try:
                text = path.read_text(encoding="utf-8-sig")
            except (OSError, UnicodeDecodeError) as exc:
                source = SourceFile(rel=_rel(ctx.root, path), text="", is_test=is_test)
                source.token_error = f"не прочитан: {exc}"
                sources.append(source)
                continue
            sources.append(SourceFile.load(_rel(ctx.root, path), text, is_test))
    return sorted(sources, key=lambda s: s.rel)


def run_checks(ctx: Context, sources: list[SourceFile], with_pyproject: bool) -> list[Finding]:
    found: list[Finding] = []
    for source in sources:
        if source.token_error:
            found.append(
                Finding(source.rel, 1, 1, "DR000", f"файл не разобран: {source.token_error}")
            )
            continue
        try:
            source.tree  # noqa: B018 — parse once, report a syntax error as one finding
        except SyntaxError as exc:
            found.append(Finding(source.rel, exc.lineno or 1, 1, "DR000",
                                 f"файл не разобран: {exc.msg}"))
            continue
        exempt = {(exc.line, code) for exc in inline_exceptions(source)
                  if exc.kind == "noqa" for code in exc.codes}
        for check in CHECKS:
            found.extend(
                f for f in check(ctx, source)
                if not (EXEMPTABLE.fullmatch(f.code) and (f.line, f.code) in exempt)
            )
    pyproject = ctx.root / "pyproject.toml"
    if with_pyproject and pyproject.is_file():
        found.extend(check_pyproject(ctx, pyproject.read_text(encoding="utf-8").splitlines()))
    if with_pyproject:  # duplicates are a project-wide check: not for a run limited to paths
        found.extend(check_duplicates(ctx, sources))
    return sorted(found, key=lambda f: (f.path, f.line, f.col, f.code))


def plural_findings(count: int) -> str:
    if count % 100 in range(11, 15):
        word = "находок"
    elif count % 10 == 1:
        word = "находка"
    elif count % 10 in (2, 3, 4):
        word = "находки"
    else:
        word = "находок"
    return f"{count} {word}"


def print_exceptions(ctx: Context, sources: list[SourceFile]) -> None:
    counts: Counter[str] = Counter()
    for source in sources:
        for exc in inline_exceptions(source):
            if not _needs_reason(source, exc):
                continue
            codes = ",".join(exc.codes) or "(без кода)"
            kind = exc.kind if exc.kind == "noqa" else "type: ignore"
            print(f"{source.rel}:{exc.line}  {codes}  {exc.reason or '(нет причины)'}")
            for code in exc.codes or (kind,):
                counts[code] += 1
    pyproject = ctx.root / "pyproject.toml"
    if pyproject.is_file():
        lines = pyproject.read_text(encoding="utf-8").splitlines()
        for rule in pyproject_rule_exceptions(lines):
            print(f"pyproject.toml:{rule.line}  {rule.code}  {rule.reason or '(нет причины)'}")
            counts[rule.code] += 1
    for name, table in (
        ("writer_modules", ctx.config.writer_modules),
        ("network_modules", ctx.config.network_modules),
    ):
        for path, reason in sorted(table.items()):
            print(f"{path}  {name}  {reason}")
            counts[name] += 1
    print("== исключения по кодам")
    for code, number in sorted(counts.items()):
        print(f"{code}: {number}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Проверки кода проекта (feature 15).")
    parser.add_argument("paths", nargs="*", help="только эти файлы или папки")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="файл pyproject.toml")
    parser.add_argument("--exceptions", action="store_true", help="список всех исключений")
    parser.add_argument("--duplicates", action="store_true", help="замер дублирования")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    config_path: Path = args.config.resolve()
    try:
        config = load_config(config_path)
    except ConfigError as exc:
        print(f"ошибка настройки: {exc}", file=sys.stderr)
        return CONFIG_ERROR
    ctx = Context(root=config_path.parent, config=config)
    try:
        sources = collect_sources(ctx, args.paths)
    except ConfigError as exc:
        print(f"ошибка: {exc}", file=sys.stderr)
        return CONFIG_ERROR
    if args.exceptions:
        print_exceptions(ctx, sources)
        return 0
    if args.duplicates:
        print_duplicates(ctx, sources)
        return 0
    findings = run_checks(ctx, sources, with_pyproject=not args.paths)
    for finding in findings:
        print(finding.render())
    if findings:
        print(f"== codecheck: {plural_findings(len(findings))}")
        return 1
    print("== codecheck: находок нет")
    return 0


if __name__ == "__main__":
    sys.exit(main())
