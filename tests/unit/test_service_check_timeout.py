"""The service check waits a short time, not the work timeout (found in the Mac check of 12g).

`process` (feature 14) and the screen (12a, 12g) ask each model server once before any
work. A server alive but not answering held them for the work timeout (1800 s for the
language model). The check now waits `CHECK_TIMEOUT_S`; the work keeps its own timeout.
Only the HTTP transport is fake; the real clients run.
"""

from __future__ import annotations

from typing import Any

import httpx2
import pytest

from docreader import embedding, llm, pipeline, reranker, screenview
from docreader.config import EmbeddingSettings, ExtractionSettings, RerankerSettings
from docreader.errors import ModelUnavailable
from docreader.guards import CHECK_TIMEOUT_S


class Recorder:
    """A transport that records the read timeout of each request, then answers or hangs."""

    def __init__(self, answer: dict[str, Any] | None) -> None:
        self.answer = answer
        self.read_timeouts: list[float | None] = []

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.read_timeouts.append(request.extensions["timeout"]["read"])
        if self.answer is None:
            raise httpx2.ReadTimeout("no answer", request=request)
        return httpx2.Response(200, json=self.answer)

    @property
    def transport(self) -> httpx2.MockTransport:
        return httpx2.MockTransport(self.handle)


MODELS = {"object": "list", "data": [{"id": "m", "object": "model", "owned_by": "x"}]}
VECTORS = {"object": "list", "model": "e", "data": [
    {"object": "embedding", "index": 0, "embedding": [1.0, 0.0]}
], "usage": {"prompt_tokens": 1, "total_tokens": 1}}
SCORES = {"model": "r", "results": [{"index": 0, "relevance_score": 0.5}]}


def test_the_check_timeout_is_short() -> None:
    assert CHECK_TIMEOUT_S == 10


@pytest.mark.parametrize("make", ["llm", "embedding", "reranker"])
def test_check_waits_the_check_timeout(make: str) -> None:
    rec, client = _client(make, answer=True)

    client.check(timeout_s=CHECK_TIMEOUT_S)

    assert rec.read_timeouts == [CHECK_TIMEOUT_S]


@pytest.mark.parametrize("make", ["llm", "embedding", "reranker"])
def test_check_without_a_timeout_keeps_the_work_timeout(make: str) -> None:
    rec, client = _client(make, answer=True)

    client.check()

    assert rec.read_timeouts == [float(client.settings.timeout_s)]


@pytest.mark.parametrize("make", ["llm", "embedding", "reranker"])
def test_a_silent_server_says_it_did_not_answer_in_time(make: str) -> None:
    _, client = _client(make, answer=False)

    with pytest.raises(ModelUnavailable) as raised:
        client.check(timeout_s=CHECK_TIMEOUT_S)

    assert f"не ответил{'а' if make != 'reranker' else ''} за {CHECK_TIMEOUT_S} с" in str(
        raised.value
    )


def test_process_checks_with_the_short_timeout(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    seen: list[float | None] = []

    class Fake:
        def check(self, timeout_s: float | None = None) -> None:
            seen.append(timeout_s)

    monkeypatch.setattr(llm, "load_client", lambda settings: Fake())
    monkeypatch.setattr(embedding, "load_embedder", lambda settings: Fake())
    settings: Any = type("S", (), {"extraction": None, "embedding": None})()

    pipeline._check_one(pipeline.Stage.EXTRACTION, settings)
    pipeline._check_one(pipeline.Stage.INDEXING, settings)

    assert seen == [CHECK_TIMEOUT_S, CHECK_TIMEOUT_S]


def test_the_screen_checks_with_the_short_timeout() -> None:
    seen: list[float | None] = []

    class Fake:
        def check(self, timeout_s: float | None = None) -> None:
            seen.append(timeout_s)

    status = screenview._probe("llm", lambda: Fake())

    assert status.state is screenview.ServiceState.READY
    assert seen == [CHECK_TIMEOUT_S]


def _client(make: str, answer: bool) -> tuple[Recorder, Any]:
    if make == "llm":
        rec = Recorder(MODELS if answer else None)
        return rec, llm.load_client(
            ExtractionSettings(base_url="http://127.0.0.1:8080/v1"), rec.transport
        )
    if make == "embedding":
        rec = Recorder(VECTORS if answer else None)
        return rec, embedding.load_embedder(
            EmbeddingSettings(base_url="http://127.0.0.1:8081/v1"), rec.transport
        )
    rec = Recorder(SCORES if answer else None)
    return rec, reranker.load_reranker(RerankerSettings(), rec.transport)
