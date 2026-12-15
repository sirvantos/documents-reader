"""Fake language models: HTTP transports for the `openai` client (feature 05, research R-2).

Only the transport is replaced, so the real `openai` client and Instructor run in tests
(answer parsing, retries) and no socket is opened. `llm.load_client(settings, transport)`
takes them (contracts/model.md).

- `ScriptedModel` — answers written in the test (level 1).
- `RecordedModel` — answers recorded from the real model on synthetic contracts by
  `python -m tests.synthetic.record_extraction` (feature 05) or
  `python -m tests.synthetic.record_answers` (feature 09) (level 2). Never edited by hand.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import httpx2

REPO_ROOT = Path(__file__).resolve().parents[2]
RECORDINGS_DIR = REPO_ROOT / "tests" / "recordings" / "05-field-extraction"
RERECORD = "uv run python -m tests.synthetic.record_extraction"
FAKE_MODEL_ID = "fake-model"
# Fields of a chat request that decide the answer (contracts/model.md); `openai` sends the
# keys of `extra_body` at the top level of the body, so the rest is gathered back into it.
_BODY_KEYS = ("messages", "model", "temperature", "seed", "max_tokens")


class StaleRecording(AssertionError):
    """A recording does not match the code: re-record it on the analyst's Mac."""

    def __init__(self, variant: str, detail: str, rerecord: str = RERECORD) -> None:
        super().__init__(
            f"запись {variant} устарела: перезапишите ответы на ноутбуке — {rerecord} ({detail})"
        )


def request_sha256(body: dict[str, Any]) -> str:
    """SHA-256 of the canonical JSON of the request fields that decide the answer."""
    extra = {k: v for k, v in body.items() if k not in _BODY_KEYS and k != "extra_body"}
    extra.update(body.get("extra_body") or {})
    canonical: dict[str, Any] = {k: body.get(k) for k in _BODY_KEYS}
    canonical["extra_body"] = extra
    text = json.dumps(canonical, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def completion_body(content: str, model: str = FAKE_MODEL_ID) -> dict[str, Any]:
    """An OpenAI chat completion response carrying `content`."""
    return {
        "id": "chatcmpl-fake",
        "object": "chat.completion",
        "created": 0,
        "model": model,
        "choices": [
            {
                "index": 0,
                "finish_reason": "stop",
                "message": {"role": "assistant", "content": content},
            }
        ],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }


def _models_body(model_id: str) -> dict[str, Any]:
    return {"object": "list", "data": [{"id": model_id, "object": "model", "owned_by": "local"}]}


# The answer of the group «НДС и валюта» (feature 16) when a test scripts none: nothing found.
VAT_NOT_FOUND = json.dumps(
    {
        name: {"found": False, "value": None, "quote": None, "clause": None}
        for name in ("vat_rate", "vat_amount", "currency")
    },
    ensure_ascii=False,
)

# The answer of the group «Оплата» (feature 17) when a test scripts none: nothing found.
PAYMENT_NOT_FOUND = json.dumps(
    {
        name: {"found": False, "value": None, "quote": None, "clause": None}
        for name in ("payment_days", "payment_day_kind", "advance_share", "retention_share")
    },
    ensure_ascii=False,
)

# The answer of the group «Сроки и гарантия» (feature 18) when a test scripts none: nothing found.
TERMS_NOT_FOUND = json.dumps(
    {
        name: {"found": False, "value": None, "quote": None, "clause": None}
        for name in ("work_end_date", "warranty_works_months", "performance_security_amount")
    },
    ensure_ascii=False,
)

Answer = str | Exception | httpx2.Response


def _system_holds(body: dict[str, Any], prompt: str) -> bool:
    # Instructor may append the answer schema to the system message
    messages = body.get("messages") or []
    content = messages[0].get("content") if messages else None
    return isinstance(content, str) and prompt in content


def is_vat_request(body: dict[str, Any]) -> bool:
    """A request of the group «НДС и валюта» (feature 16): its system message holds the
    group's prompt."""
    from docreader import extraction_vat_prompt

    return _system_holds(body, extraction_vat_prompt.SYSTEM_PROMPT)


def is_payment_request(body: dict[str, Any]) -> bool:
    """A request of the group «Оплата» (feature 17): its system message holds the group's
    prompt."""
    from docreader import extraction_payment_prompt

    return _system_holds(body, extraction_payment_prompt.SYSTEM_PROMPT)


def is_terms_request(body: dict[str, Any]) -> bool:
    """A request of the group «Сроки и гарантия» (feature 18): its system message holds the
    group's prompt."""
    from docreader import extraction_terms_prompt

    return _system_holds(body, extraction_terms_prompt.SYSTEM_PROMPT)


def is_group_request(body: dict[str, Any]) -> bool:
    """A request of any field group, not of the prototype."""
    return is_vat_request(body) or is_payment_request(body) or is_terms_request(body)


def _reply(answer: Answer) -> httpx2.Response:
    if isinstance(answer, httpx2.Response):
        return answer
    if isinstance(answer, Exception):
        raise answer
    return httpx2.Response(200, json=completion_body(answer))


class ScriptedModel:
    """Answers written in the test, in order.

    `answers` items: a string — the content of the next chat answer; an `httpx` exception
    (`httpx2.ConnectError(...)`, `httpx2.ReadTimeout(...)`) — raised instead of answering;
    an `httpx2.Response` — returned as is (for example an HTTP 400 of the server).
    `models_error` makes `GET /models` raise it (model server down before the run).

    Requests of the group «НДС и валюта» (feature 16) take their answers from `vat`, in
    order, and are kept in `vat_requests`; once `vat` is used up (or not given) the group
    gets `VAT_NOT_FOUND`, so a test of the prototype fields scripts only their answers.
    `strict_vat` makes a missing group answer an HTTP 500 instead.

    Requests of the group «Оплата» (feature 17) work the same way with `payment`,
    `payment_requests`, `PAYMENT_NOT_FOUND` and `strict_payment`. `kinds` lists every chat
    request in order: "prototype", "vat", "payment" or "terms".

    Requests of the group «Сроки и гарантия» (feature 18) work the same way with `terms`,
    `terms_requests`, `TERMS_NOT_FOUND` and `strict_terms`.
    """

    def __init__(
        self,
        *answers: Answer,
        vat: tuple[Answer, ...] | list[Answer] = (),
        strict_vat: bool = False,
        payment: tuple[Answer, ...] | list[Answer] = (),
        strict_payment: bool = False,
        terms: tuple[Answer, ...] | list[Answer] = (),
        strict_terms: bool = False,
        models_error: Exception | None = None,
    ) -> None:
        self._answers = list(answers)
        self._vat = list(vat)
        self._strict_vat = strict_vat
        self._payment = list(payment)
        self._strict_payment = strict_payment
        self._terms = list(terms)
        self._strict_terms = strict_terms
        self._models_error = models_error
        self.requests: list[dict[str, Any]] = []
        self.vat_requests: list[dict[str, Any]] = []
        self.payment_requests: list[dict[str, Any]] = []
        self.terms_requests: list[dict[str, Any]] = []
        self.kinds: list[str] = []
        self.urls: list[str] = []
        self.transport = httpx2.MockTransport(self._handle)

    def add(self, *answers: Answer) -> None:
        self._answers.extend(answers)

    def add_vat(self, *answers: Answer) -> None:
        self._vat.extend(answers)

    def add_payment(self, *answers: Answer) -> None:
        self._payment.extend(answers)

    def add_terms(self, *answers: Answer) -> None:
        self._terms.extend(answers)

    @property
    def remaining_terms(self) -> int:
        return len(self._terms)

    @property
    def remaining(self) -> int:
        return len(self._answers)

    @property
    def remaining_vat(self) -> int:
        return len(self._vat)

    @property
    def remaining_payment(self) -> int:
        return len(self._payment)

    def _handle(self, request: httpx2.Request) -> httpx2.Response:
        self.urls.append(str(request.url))
        if request.method == "GET" and request.url.path.endswith("/models"):
            if self._models_error is not None:
                raise self._models_error
            return httpx2.Response(200, json=_models_body(FAKE_MODEL_ID))
        if request.method == "POST" and request.url.path.endswith("/chat/completions"):
            body = json.loads(request.content)
            if is_vat_request(body):
                self.kinds.append("vat")
                self.vat_requests.append(body)
                return _group_reply(self._vat, self._strict_vat, VAT_NOT_FOUND)
            if is_payment_request(body):
                self.kinds.append("payment")
                self.payment_requests.append(body)
                return _group_reply(self._payment, self._strict_payment, PAYMENT_NOT_FOUND)
            if is_terms_request(body):
                self.kinds.append("terms")
                self.terms_requests.append(body)
                return _group_reply(self._terms, self._strict_terms, TERMS_NOT_FOUND)
            self.kinds.append("prototype")
            self.requests.append(body)
            if not self._answers:
                # a 500, not an exception: openai would turn an exception into a connection
                # error and hide that the test gave too few answers
                return httpx2.Response(500, json={"error": "ScriptedModel: no answers left"})
            return _reply(self._answers.pop(0))
        return httpx2.Response(404, json={"error": f"unexpected {request.method} {request.url}"})


def _group_reply(answers: list[Answer], strict: bool, not_found: str) -> httpx2.Response:
    """The next scripted answer of a group; then «nothing found», or an HTTP 500 if `strict`."""
    if answers:
        return _reply(answers.pop(0))
    if strict:
        return httpx2.Response(500, json={"error": "ScriptedModel: no group answers"})
    return _reply(not_found)


def load_recording(
    variant: str, recordings_dir: Path = RECORDINGS_DIR, rerecord: str = RERECORD
) -> dict[str, Any]:
    path = recordings_dir / f"{variant}.json"
    if not path.is_file():
        raise StaleRecording(variant, f"нет файла {path.name}", rerecord)
    return json.loads(path.read_text(encoding="utf-8"))


class RecordedModel:
    """Answers recorded from the real model, looked up by the SHA-256 of the request.

    The recording is checked when the fake is made: a different prompt version, prompt
    fingerprint or generator version raises `StaleRecording` at once. A request whose
    fingerprint is not in the recording gets an HTTP 500 (an exception inside the
    transport would be turned into a connection error by `openai`) and is kept in
    `unknown_requests`; `assert_fresh()` raises `StaleRecording` for it after the run.
    """

    def __init__(
        self,
        variant: str,
        *,
        prompt_version: str | None = None,
        prompt_sha256: str | None = None,
        generator_version: int | None = None,
        recordings_dir: Path = RECORDINGS_DIR,
        rerecord: str = RERECORD,
    ) -> None:
        if prompt_version is None or prompt_sha256 is None:
            from docreader import extraction_prompt

            prompt_version = prompt_version or extraction_prompt.PROMPT_VERSION
            prompt_sha256 = prompt_sha256 or extraction_prompt.prompt_sha256()
        if generator_version is None:
            from tests.synthetic.make_pdfs import GENERATOR_VERSION

            generator_version = GENERATOR_VERSION
        self.variant = variant
        self.rerecord = rerecord
        self.recording = load_recording(variant, recordings_dir, rerecord)
        for key, expected in (
            ("prompt_version", prompt_version),
            ("prompt_sha256", prompt_sha256),
            ("generator_version", generator_version),
        ):
            if self.recording.get(key) != expected:
                raise StaleRecording(
                    variant,
                    f"{key}: в записи {self.recording.get(key)!r}, в коде {expected!r}",
                    rerecord,
                )
        self._by_request: dict[str, list[dict[str, Any]]] = {}
        for exchange in sorted(self.recording["exchanges"], key=lambda e: e["attempt"]):
            self._by_request.setdefault(exchange["request_sha256"], []).append(
                exchange["response"]
            )
        self.unknown_requests: list[str] = []
        self.vat_requests = 0
        self.payment_requests = 0
        self.terms_requests = 0
        self.transport = httpx2.MockTransport(self._handle)

    def _handle(self, request: httpx2.Request) -> httpx2.Response:
        if request.method == "GET" and request.url.path.endswith("/models"):
            return httpx2.Response(200, json=_models_body(self.recording.get("served_model", "")))
        body = json.loads(request.content)
        if is_vat_request(body):
            # the group «НДС и валюта» (feature 16) has no recordings yet (analyst's task
            # T033): its request gets «nothing found», never a recorded answer of feature 05
            self.vat_requests += 1
            return _reply(VAT_NOT_FOUND)
        if is_payment_request(body):
            # the group «Оплата» (feature 17) has no recordings either (analyst's task T027)
            self.payment_requests += 1
            return _reply(PAYMENT_NOT_FOUND)
        if is_terms_request(body):
            # the group «Сроки и гарантия» (feature 18) has no recordings either
            self.terms_requests += 1
            return _reply(TERMS_NOT_FOUND)
        digest = request_sha256(body)
        answers = self._by_request.get(digest)
        if not answers:
            self.unknown_requests.append(digest)
            return httpx2.Response(500, json={"error": "RecordedModel: request not recorded"})
        return httpx2.Response(200, json=answers.pop(0))

    def assert_fresh(self) -> None:
        if self.unknown_requests:
            raise StaleRecording(
                self.variant,
                f"запросов нет в записи: {len(self.unknown_requests)}",
                self.rerecord,
            )


def write_recording(path: Path, recording: dict[str, Any]) -> None:
    """Write a recording file (the record command, and tests that build one in tmp_path)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(recording, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def exchanges_for(body: dict[str, Any], responses: Iterable[dict[str, Any]]) -> list[dict]:
    """Exchanges of one request answered by `responses` in attempt order (test helper)."""
    digest = request_sha256(body)
    return [
        {"request_sha256": digest, "attempt": n, "response": r}
        for n, r in enumerate(responses, start=1)
    ]
