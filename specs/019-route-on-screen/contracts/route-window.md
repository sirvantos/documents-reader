# Контракт: маршрут и ответ по таблице в окне вопросов (12f)

## 1. Программный вход

```text
asking.ask_routed(conn, settings, question, document, *, route=None, passages=None,
                  include_unreviewed=False) -> Routed
    # route=None: routing.choose_route(question, document); иначе routing.manual_route
    # «таблица» → table_answer.ask_table; «текст» → answer.ask(document_id=decision.document_id)
    # notes = render.route_notes(decision, passages, include_unreviewed, table_outcome)
    # UserError — пустой вопрос, неверный --passages; DocreaderError службы — как сейчас
asking.manual_refusal(route, document) -> str | None
    # "table" и непустой document → текст отказа (FR-013), иначе None
asking.table_fingerprint(conn, settings) -> str
    # sha256 строк table_answer.load_rows (R-6)
routing.manual_route(route, question, document) -> RouteDecision   # method="manual"
render.route_line(decision) -> str            # первая строка render_route_lines
render.table_head(answer) -> str              # первая строка render_table_text
render.table_cell_text(cell, shown) -> str    # слова ячейки строки договора
render.excluded_line(result) -> str | None    # «Не учтено (J): …»
routeview.build_route_view(decision, notes, warnings) -> RouteLineView
routeview.build_table_view(answer, list_rows, *, removed, stale) -> TableView
routeview.cell_target(row_value, column) -> tuple[str, str | None]
screen.field_link(settings, document_id, field) -> questionview.Link | None
```

`cli._cmd_ask_auto` = `ask_routed` + прежняя печать; текст, `--json` и коды выхода
`ask --auto` не меняются.

## 2. Окно «Вопросы»

Над полем вопроса: поле «Вопрос», поле «Договор» (12c), выбор маршрута «Маршрут»:
«авто» (по умолчанию), «таблица», «текст»; кнопка «Спросить».

Отправка:
1. пустой вопрос — сообщение 12c, ничего не выполняется;
2. маршрут «таблица» вручную и непустое «Договор» — текст `manual_refusal` в строке
   состояния, модель не вызывается, вопрос и выбор маршрута остаются;
3. иначе «Ответ формируется…», поле и кнопки неактивны (вопросы по одному, очередь
   `model`); затем `ask_routed` под `_MODEL_LOCK`; ответ первым в истории; выбор маршрута
   снова «авто»; поле и кнопка активны.

Ответ в истории (сверху вниз):

| Часть | Ответ по тексту | Ответ по таблице |
|---|---|---|
| «Вопрос: …» | да | да |
| строка маршрута и пометки (`! …`) | да | да |
| предупреждения | `SCREEN_COUNTING` при ручном «текст» и признаке подсчёта | — |
| пометка «устарел» | 12c (суммы текста) | R-6 (отпечаток таблицы) |
| тело | как 12c | заголовок; условие; совпавшие наименования; «выполнен первый запрос»; список (`Dataframe`, `list_rows` строк + «Все договоры (N)»); «Не учтено»; причина; «Получено» |
| кнопка другого маршрута | «Выполнить по таблице» | «Выполнить по тексту» |

Колонки списка: «ID», «Номер», «Заказчик», «Подрядчик», «Без НДС», «С НДС», «Окончание»,
«Пункт». У непроверенного значения в ячейке — слова командной строки («…, требует
просмотра»); у удалённого договора в «ID» — «D-…, удалён из реестра».

Щелчок по ячейке списка:

| Ячейка | Действие |
|---|---|
| «ID», «Пункт» | вкладка «Документы», открыт договор, как выбор строки списка 12d |
| значение с цитатой | справа страница с выделенной цитатой, как «Открыть» в таблице полей 12d |
| значение без цитаты | как «ID» |
| договор удалён | под ответом «Договор D-… удалён из реестра», ничего не открывается |

Кнопка другого маршрута: тот же вопрос и то же поле «Договор», ручной маршрут; дальше —
как «Спросить» с п. 2–3; прежний ответ не меняется.

## 3. Доступность

| Языковая модель | Модель поиска, реранкер | Окно | Маршрут «текст» |
|---|---|---|---|
| нет | любые | неактивно, причина в области (12a, 12c) | — |
| есть | нет | активно; в области «Ответы по тексту недоступны: …» | причина службы в строке состояния |
| есть | есть | активно | ответ |

На сервере разработки (`DOCREADER_FORBID_MODELS=1`) окно неактивно, как в 12c.
