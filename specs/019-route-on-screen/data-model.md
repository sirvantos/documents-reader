# Data Model: Маршрут и условия в ответе на экране (12f)

Новых таблиц, столбцов и миграций нет. Фича ничего не пишет в базу (FR-011). Ниже — данные
в памяти: общий результат «маршрут → ответ» и данные для показа.

## `RouteDecision` (фича 11, `routing.py`) — дополнение

| Поле | Было | Стало |
|---|---|---|
| `method` | `cues` / `document` / `default` | + `manual` — маршрут выбран аналитиком на экране (R-2) |

`manual_route(route, question, document)`: `route` ∈ {`table`, `text`}; `group=None`;
`document_id` — договор поля «Договор» только при `text` (иначе `None`); `document_source`
— `parameter` при договоре, иначе `None`; `second_part=False`; `several_documents=False`;
`counting_cue=counting_cue(question)`; `version=ROUTING_VERSION`. `choose_route`
`manual` не возвращает никогда.

## `Routed` (новый, `asking.py`)

| Поле | Тип | Смысл |
|---|---|---|
| `decision` | `RouteDecision` | маршрут и как он выбран |
| `notes` | `list[str]` | коды пометок `render.route_notes` в постоянном порядке |
| `table` | `TableAnswer \| None` | ответ по таблице (фича 10), если маршрут «таблица» |
| `text` | `Answer \| None` | ответ по тексту (фича 09), если маршрут «текст» |

Правило: ровно одно из `table` / `text` не `None`, по `decision.route`.

## `QuestionEntry` (12c, `screen.py`) — дополнение

| Поле | Тип | Смысл |
|---|---|---|
| `question` | `str` | вопрос как введён |
| `document_id` | `str \| None` | поле «Договор» |
| `route` | `RouteDecision` | новое |
| `notes` | `list[str]` | новое |
| `answer` | `Answer \| None` | было обязательным; теперь `None` у ответа по таблице |
| `table` | `TableAnswer \| None` | новое |
| `shas` | `dict[str, str]` | суммы текста договоров ответа по тексту (12c R-7); `{}` у таблицы |
| `fingerprint` | `str \| None` | отпечаток таблицы на момент ответа по таблице (R-6) |
| `warnings` | `list[str]` | предупреждения над ответом (`SCREEN_COUNTING`) |

`eq=False`, как в 12c. История — новые первыми; ничего не сохраняется между запусками
экрана (12c FR-011).

## Данные для показа (`routeview.py`, без Gradio)

**`RouteLineView`**: `line` — строка маршрута, как первая строка `render_route_lines`;
`notes` — тексты `SCREEN_NOTES` по кодам; `warnings` — предупреждения записи
(`SCREEN_COUNTING`); `other_route` — `table`/`text` для кнопки «Выполнить по …».

**`TableView`**:

| Поле | Смысл |
|---|---|
| `head` | заголовок, как первая строка `ask-table` (`render.table_head`) |
| `condition` | «Условие: …» (`tq.describe`) или `None` |
| `matched` | «Совпали наименования: …» или `None` |
| `other` | «Выполнен первый запрос; не выполнено: …» или `None` |
| `heading` | «Договоры (N)» / «Из каких договоров (N)» / «Таких договоров нет.» |
| `rows` | `tuple[TableRowView, ...]` — все строки |
| `shown` | сколько строк показывать сразу (`[table] list_rows`) |
| `excluded` | «Не учтено (J): …» или `None` |
| `reason` | «Причина: …» при отказе, уточнении, неподдержанном вопросе, недопустимом запросе модели, ошибке |
| `refused_note` | «Поиск по тексту не подставляется» при отказе, иначе `None` |
| `provenance` | «Получено: …», как у `ask-table` |
| `stale` | пометка R-6 или `None` |

**`TableRowView`**: `document_id`, `number`, `customer`, `contractor`, `without_vat`,
`with_vat`, `end_date`, `clause`, `removed: bool` (договора больше нет в реестре).
Пометки «непроверенное» на экране нет: ответ по таблице считает только проверенные
значения (FR-014). `question_views` отдаёт пары `(RouteLineView, AnswerView | TableView)`
в порядке истории (analyze U4). Тексты ячеек — `render.table_cell_text` (те же слова, что в командной строке).

**`COLUMN_FIELDS`**: колонка таблицы ответа → поле каталога (`None` у ID и «пункт»);
`cell_target(row_value, column) -> (document_id, field | None)`.
