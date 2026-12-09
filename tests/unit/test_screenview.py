"""Areas of the web screen, built without Gradio and without the database (feature 12a).

Data model: specs/013-web-screen-shell/data-model.md (`AreaView`, `ScreenView`); FR-005.
`build_screen_view(documents, statuses)` is a pure function: the caller counts the
documents of the registry and checks the services.
"""

from __future__ import annotations

import subprocess
import sys

import pytest

from docreader.screenview import AreaView, ScreenView, build_screen_view

ORDER = ["questions", "documents", "fields", "queue", "page"]  # 12e: the queue tab
TITLES = {
    "questions": "Вопросы и ответы",
    "documents": "Список документов",
    "fields": "Таблица полей",
    "queue": "Очередь просмотра",
    "page": "Просмотр страницы",
}
FEATURES = {
    "questions": "12c", "documents": "12d", "fields": "12d", "queue": "12e", "page": "12b",
}
ADD_HINT = "docreader add ПАПКА"


def _areas(view: ScreenView) -> dict[str, AreaView]:
    return {a.area: a for a in view.areas}


@pytest.mark.parametrize("documents", [0, 3])
def test_five_areas_in_layout_order_with_titles_and_features(documents: int) -> None:
    view = build_screen_view(documents, [])
    assert [a.area for a in view.areas] == ORDER
    for a in view.areas:
        assert a.title == TITLES[a.area]
        assert a.feature == FEATURES[a.area]
        assert a.message.strip()


def test_empty_registry_shows_no_data_with_add_hint() -> None:
    areas = _areas(build_screen_view(0, []))
    for name in ("documents", "fields", "queue", "page"):
        assert areas[name].state == "no_data", name
        assert ADD_HINT in areas[name].message, name
    assert areas["questions"].state == "ready"  # feature 12c


def test_with_documents_every_area_is_built() -> None:
    # 12b, 12c and 12d built the last placeholders of 12a
    view = build_screen_view(3, [])
    assert view.documents == 3
    for a in view.areas:
        assert a.state == "ready", a.area
        assert ADD_HINT not in a.message, a.area


def test_documents_areas_have_their_hints() -> None:  # feature 12d
    areas = _areas(build_screen_view(3, []))
    assert areas["documents"].message == "Выберите договор в списке."
    assert areas["fields"].message == "Таблица полей выбранного договора."
    assert areas["queue"].message == "Значения, которые ждут решения, по одному."  # 12e


def test_view_is_rebuilt_not_cached() -> None:
    assert build_screen_view(0, []).documents == 0
    assert build_screen_view(5, []).documents == 5


def test_module_does_not_import_gradio() -> None:
    code = "import sys, docreader.screenview; print('gradio' in sys.modules)"
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    ).stdout.strip()
    assert out == "False"


# --- services (T009; data-model.md `ServiceStatus`; research R-6; FR-006; SC-005) -----

import dataclasses  # noqa: E402
import socket  # noqa: E402

import httpx2  # noqa: E402

from docreader.config import Settings  # noqa: E402
from docreader.screenview import ServiceStatus, questions_ready, service_statuses  # noqa: E402
from tests.fakes.embedding import DownEmbedder, HashEmbedder  # noqa: E402
from tests.fakes.llm import ScriptedModel  # noqa: E402
from tests.fakes.reranker import DownReranker, TableReranker  # noqa: E402

SERVICE_ORDER = ["llm", "embedding", "reranker"]
SERVICE_NAMES = {"llm": "языковая модель", "embedding": "модель поиска", "reranker": "реранкер"}


def _plain_settings(tmp_path) -> Settings:  # type: ignore[no-untyped-def]
    return Settings(data_dir=tmp_path, database_url="postgresql:///unused")


def _down_model() -> ScriptedModel:
    return ScriptedModel(models_error=httpx2.ConnectError("connection refused"))


def _by_service(statuses: list[ServiceStatus]) -> dict[str, ServiceStatus]:
    return {s.service: s for s in statuses}


def test_all_services_ready_with_fakes(
    tmp_path, use_model, use_embedder, use_reranker
) -> None:
    use_model(ScriptedModel())
    use_embedder(HashEmbedder())
    use_reranker(TableReranker())
    statuses = service_statuses(_plain_settings(tmp_path))
    assert [s.service for s in statuses] == SERVICE_ORDER
    assert [s.state for s in statuses] == ["ready", "ready", "ready"]
    assert questions_ready(statuses)


def test_search_model_down(tmp_path, use_model, use_embedder, use_reranker) -> None:
    use_model(ScriptedModel())
    use_embedder(DownEmbedder())
    use_reranker(TableReranker())
    s = _by_service(service_statuses(_plain_settings(tmp_path)))
    assert s["embedding"].state == "unavailable"
    assert "запустите" in s["embedding"].message
    assert s["llm"].state == "ready" and s["reranker"].state == "ready"
    # feature 12f (research R-8, plan «Отступления» 3): the table route needs only the
    # language model, so the window stays open; text questions report the service
    assert questions_ready(list(s.values()))


def test_language_model_down(tmp_path, use_model, use_embedder, use_reranker) -> None:
    use_model(_down_model())
    use_embedder(HashEmbedder())
    use_reranker(DownReranker())
    s = _by_service(service_statuses(_plain_settings(tmp_path)))
    assert s["llm"].state == "unavailable"
    assert s["reranker"].state == "unavailable"
    assert s["embedding"].state == "ready"


def test_reranker_disabled_is_not_needed(
    tmp_path, use_model, use_embedder, use_reranker
) -> None:
    use_model(ScriptedModel())
    use_embedder(HashEmbedder())
    down = DownReranker()
    use_reranker(down)
    base = _plain_settings(tmp_path)
    settings = dataclasses.replace(
        base, reranker=dataclasses.replace(base.reranker, enabled=False)
    )
    statuses = service_statuses(settings)
    assert _by_service(statuses)["reranker"].state == "disabled"
    assert down.requests == 0
    assert questions_ready(statuses)


def test_forbidden_on_this_machine_opens_no_socket(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # DOCREADER_FORBID_MODELS=1 is set by the autouse fixture; no fakes installed
    def no_connect(self, address):  # type: ignore[no-untyped-def]
        raise AssertionError(f"a socket was opened: {address!r}")

    monkeypatch.setattr(socket.socket, "connect", no_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", no_connect)
    statuses = service_statuses(_plain_settings(tmp_path))
    assert [s.state for s in statuses] == ["forbidden", "forbidden", "forbidden"]
    for s in statuses:
        assert "не запускается" in s.message
    assert not questions_ready(statuses)


def test_address_not_on_this_machine_is_unavailable(
    tmp_path, monkeypatch: pytest.MonkeyPatch, use_embedder, use_reranker
) -> None:
    monkeypatch.delenv("DOCREADER_FORBID_MODELS", raising=False)
    use_embedder(HashEmbedder())
    use_reranker(TableReranker())
    base = _plain_settings(tmp_path)
    settings = dataclasses.replace(
        base, extraction=dataclasses.replace(base.extraction, base_url="http://10.1.2.3:8080/v1")  # noqa: DR101 — чужой адрес, который защита должна отклонить
    )
    s = _by_service(service_statuses(settings))
    assert s["llm"].state == "unavailable"
    assert "не на этой машине" in s["llm"].message


def test_statuses_are_computed_on_every_call(
    tmp_path, use_model, use_embedder, use_reranker
) -> None:
    model = use_model(ScriptedModel())
    use_embedder(HashEmbedder())
    use_reranker(TableReranker())
    settings = _plain_settings(tmp_path)
    service_statuses(settings)
    service_statuses(settings)
    assert len([u for u in model.urls if u.endswith("/models")]) == 2


def test_questions_area_names_missing_services() -> None:
    statuses = [
        ServiceStatus("llm", "unavailable", "Модель недоступна — запустите сервер модели"),
        ServiceStatus("embedding", "ready", ""),
        ServiceStatus("reranker", "disabled", ""),
    ]
    with_docs = _areas(build_screen_view(2, statuses))
    q = with_docs["questions"]
    assert q.state == "services_missing"
    assert SERVICE_NAMES["llm"] in q.message
    assert "запустите сервер модели" in q.message
    assert SERVICE_NAMES["embedding"] not in q.message
    for name in ("documents", "fields", "queue", "page"):
        assert with_docs[name] == _areas(build_screen_view(2, []))[name]


def test_page_area_is_ready_with_documents() -> None:  # feature 12b
    page = _areas(build_screen_view(3, []))["page"]
    assert page.state == "ready"
    assert "D-0001" in page.message and "#1234-1302" in page.message


def test_questions_area_is_ready_with_the_hint() -> None:  # feature 12c
    statuses = [
        ServiceStatus("llm", "ready", ""),
        ServiceStatus("embedding", "ready", ""),
        ServiceStatus("reranker", "disabled", ""),
    ]
    q = _areas(build_screen_view(2, statuses))["questions"]
    assert q.state == "ready"
    assert q.message == (
        "Введите вопрос о договорах. Договор — необязательно: номер вида D-0001,"
        " пусто — все договоры."
    )


# --- feature 12f: the window needs the services of the chosen route (T008) ------------


def _questions_message(statuses: list[ServiceStatus]) -> tuple[str, str]:
    from docreader.screenview import build_screen_view

    area = next(a for a in build_screen_view(3, statuses).areas if a.area == "questions")
    return area.state, area.message


def _status(service: str, state: str, message: str = "") -> ServiceStatus:
    from docreader.screenview import ServiceState

    return ServiceStatus(service, ServiceState(state), message)


def test_ready_by_the_language_model_only() -> None:
    llm_down = [_status("llm", "unavailable", "нет ответа"), _status("embedding", "ready"),
                _status("reranker", "ready")]
    assert not questions_ready(llm_down)
    state, message = _questions_message(llm_down)
    assert state == "services_missing"
    assert message == "Вопросы недоступны: языковая модель — нет ответа"


@pytest.mark.parametrize("down", ["embedding", "reranker"])
def test_text_services_missing_keeps_the_window(down: str) -> None:
    statuses = [_status("llm", "ready"),
                _status("embedding", "unavailable" if down == "embedding" else "ready",
                        "запустите сервер"),
                _status("reranker", "unavailable" if down == "reranker" else "ready",
                        "запустите сервер")]
    assert questions_ready(statuses)
    state, message = _questions_message(statuses)
    assert state == "ready"
    assert message == f"Ответы по тексту недоступны: {SERVICE_NAMES[down]} — запустите сервер"


def test_both_text_services_missing() -> None:
    statuses = [_status("llm", "ready"), _status("embedding", "unavailable", "a"),
                _status("reranker", "unavailable", "b")]
    assert _questions_message(statuses) == (
        "ready", "Ответы по тексту недоступны: модель поиска — a; реранкер — b")


def test_disabled_reranker_is_not_reported() -> None:
    statuses = [_status("llm", "ready"), _status("embedding", "ready"),
                _status("reranker", "disabled", "выключен")]
    state, message = _questions_message(statuses)
    assert state == "ready" and "недоступны" not in message
