"""F-004, F-021 (feature 15, T055): one HTTP client for both model servers.

The language model (`llm.load_client`) and the search model (`embedding.load_embedder`) are
reached through one `llm.make_openai_client`: it ignores proxy variables (`trust_env`) and
does not follow redirects, so a request can only go to the checked local address (principle
I). No request leaves the test: the real transport is only built, never used; the model ban
is lifted inside a test by `monkeypatch` only. Written by the main session before the code
(test-first): the implementer must not change it.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx2
import pytest

from docreader import embedding, llm
from docreader.config import EmbeddingSettings, ExtractionSettings
from docreader.errors import ModelUnavailable

PROXY = "http://10.1.1.1:3128"  # noqa: DR101 — чужой адрес прокси, которым клиент не должен пользоваться
ELSEWHERE = "http://10.2.2.2:8080/v1/models"  # noqa: DR101 — чужой адрес перенаправления, по которому клиент не должен идти


def _llm(transport: httpx2.BaseTransport | None = None) -> Any:
    return llm.load_client(ExtractionSettings(), transport)._openai


def _embedding(transport: httpx2.BaseTransport | None = None) -> Any:
    return embedding.load_embedder(EmbeddingSettings(), transport)._client


LOADERS: list[Callable[..., Any]] = [_llm, _embedding]


@pytest.fixture
def proxies(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "https_proxy", "http_proxy"):
        monkeypatch.setenv(name, PROXY)
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)


@pytest.mark.parametrize("load", LOADERS)
def test_real_transport_ignores_proxies_and_redirects(
    monkeypatch: pytest.MonkeyPatch, proxies: None, load: Callable[..., Any]
) -> None:
    monkeypatch.delenv("DOCREADER_FORBID_MODELS")
    http = load()._client  # built, no request is sent
    assert http.trust_env is False
    assert http.follow_redirects is False
    # no proxy transport mounted from the environment (a private httpx2 attribute: if this
    # fails after an httpx2 upgrade, the attribute was renamed — `trust_env` is the rule)
    assert not http._mounts


@pytest.mark.parametrize("load", LOADERS)
def test_fake_transport_also_ignores_proxies_and_redirects(
    proxies: None, load: Callable[..., Any]
) -> None:
    http = load(httpx2.MockTransport(lambda request: httpx2.Response(200)))._client
    assert http.trust_env is False
    assert http.follow_redirects is False


@pytest.mark.parametrize("load", [llm.load_client, embedding.load_embedder])
def test_redirect_is_not_followed(load: Callable[..., Any]) -> None:
    seen: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(str(request.url))
        return httpx2.Response(307, headers={"location": ELSEWHERE})

    settings = ExtractionSettings() if load is llm.load_client else EmbeddingSettings()
    client = load(settings, httpx2.MockTransport(handler))
    with pytest.raises((ModelUnavailable, embedding.EmbeddingRequestError)):
        client.check()  # each client reports the 307 its own way; neither follows it
    assert len(seen) == 1  # the redirect target was never asked
    assert seen[0].startswith(settings.base_url + "/")


def test_one_client_builder_for_both(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    real = llm.make_openai_client

    def recording(base_url: str, *args: Any, **kwargs: Any) -> Any:
        calls.append(base_url)
        return real(base_url, *args, **kwargs)

    monkeypatch.setattr(llm, "make_openai_client", recording)
    transport = httpx2.MockTransport(lambda request: httpx2.Response(200))
    llm.load_client(ExtractionSettings(), transport)
    embedding.load_embedder(EmbeddingSettings(), transport)
    assert calls == [ExtractionSettings().base_url, EmbeddingSettings().base_url]
