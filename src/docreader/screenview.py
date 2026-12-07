"""Areas of the web screen, built without Gradio and without the database (feature 12a).

Data model: specs/013-web-screen-shell/data-model.md (`ServiceStatus`, `AreaView`,
`ScreenView`); FR-005, FR-006. `build_screen_view(documents, statuses)` is a pure
function: the caller counts the documents of the registry and checks the services
with `service_statuses`.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from docreader import embedding, llm, reranker
from docreader.config import Settings
from docreader.errors import EnvironmentProblem, ModelUnavailable
from docreader.guards import models_forbidden


class ServiceState(StrEnum):
    READY = "ready"
    UNAVAILABLE = "unavailable"
    FORBIDDEN = "forbidden"
    DISABLED = "disabled"


class AreaState(StrEnum):
    PLACEHOLDER = "placeholder"
    NO_DATA = "no_data"
    SERVICES_MISSING = "services_missing"
    READY = "ready"  # the area works (12b: the page view)


@dataclass(frozen=True)
class ServiceStatus:
    service: str  # llm | embedding | reranker
    state: ServiceState
    message: str


@dataclass(frozen=True)
class AreaView:
    area: str
    title: str
    state: AreaState
    message: str
    feature: str


@dataclass(frozen=True)
class ScreenView:
    areas: list[AreaView]
    services: list[ServiceStatus]
    documents: int


SERVICE_NAMES = {
    "llm": "языковая модель",
    "embedding": "модель поиска",
    "reranker": "реранкер",
}

# (area, title, feature) in layout order
_AREAS = (
    ("questions", "Вопросы и ответы", "12c"),
    ("documents", "Список документов", "12d"),
    ("fields", "Таблица полей", "12d"),
    ("queue", "Очередь просмотра", "12e"),
    ("page", "Просмотр страницы", "12b"),
)
_NO_DATA_MESSAGE = "Данных пока нет — добавьте договоры: docreader add ПАПКА"
PAGE_HINT = (
    "Введите номер документа (например D-0001) и, если нужно, цитату: её текст"
    " или диапазон вида #1234-1302."
)
QUESTIONS_HINT = (
    "Введите вопрос о договорах. Договор — необязательно: номер вида D-0001,"
    " пусто — все договоры."
)
DOCUMENTS_HINT = "Выберите договор в списке."
FIELDS_HINT = "Таблица полей выбранного договора."
QUEUE_HINT = "Значения, которые ждут решения, по одному."
# areas already built, with what they say before any input
_READY = {"page": PAGE_HINT, "documents": DOCUMENTS_HINT, "fields": FIELDS_HINT,
          "queue": QUEUE_HINT}


def _probe(service: str, load: Callable[[], Any]) -> ServiceStatus:
    """Create the client and ask it; only the two environment errors are translated."""
    try:
        client = load()
    except ModelUnavailable as exc:  # subclass first
        return ServiceStatus(service, ServiceState.UNAVAILABLE, str(exc))
    except EnvironmentProblem as exc:
        state = ServiceState.FORBIDDEN if models_forbidden() else ServiceState.UNAVAILABLE
        return ServiceStatus(service, state, str(exc))
    try:
        client.check()
    except ModelUnavailable as exc:
        return ServiceStatus(service, ServiceState.UNAVAILABLE, str(exc))
    return ServiceStatus(service, ServiceState.READY, "")


def service_statuses(settings: Settings) -> list[ServiceStatus]:
    """State of the three model servers, computed on every call (no caching)."""
    statuses = [
        _probe("llm", lambda: llm.load_client(settings.extraction)),
        _probe("embedding", lambda: embedding.load_embedder(settings.embedding)),
    ]
    if settings.reranker.enabled:
        statuses.append(
            _probe("reranker", lambda: reranker.load_reranker(settings.reranker))
        )
    else:
        statuses.append(
            ServiceStatus("reranker", ServiceState.DISABLED, "Реранкер выключен в настройках")
        )
    return statuses


def questions_ready(statuses: list[ServiceStatus]) -> bool:
    return all(s.state in (ServiceState.READY, ServiceState.DISABLED) for s in statuses)


def _questions_area(statuses: list[ServiceStatus]) -> tuple[AreaState, str]:
    if questions_ready(statuses):
        return AreaState.READY, QUESTIONS_HINT
    parts = [
        f"{SERVICE_NAMES.get(s.service, s.service)} — {s.message}"
        for s in statuses
        if s.state not in (ServiceState.READY, ServiceState.DISABLED)
    ]
    return AreaState.SERVICES_MISSING, "Вопросы недоступны: " + "; ".join(parts)


def build_screen_view(documents: int, statuses: list[ServiceStatus]) -> ScreenView:
    """The five areas in layout order, from the document count and service states."""
    areas: list[AreaView] = []
    for area, title, feature in _AREAS:
        if area == "questions":
            state, message = _questions_area(statuses)
        elif documents == 0:
            state, message = AreaState.NO_DATA, _NO_DATA_MESSAGE
        elif area in _READY:
            state, message = AreaState.READY, _READY[area]
        else:
            state, message = AreaState.PLACEHOLDER, f"Появится в фиче {feature}"
        areas.append(AreaView(area, title, state, message, feature))
    return ScreenView(areas=areas, services=list(statuses), documents=documents)
