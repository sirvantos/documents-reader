# Data Model: Список документов и таблица полей (12d)

Новых таблиц и миграций нет. Читаются `document`, `page`, `page_recognition`,
`stage_status`, `run`, `document_text`, `field_value`, `field_status`, `field_decision`
через общие функции (research R-1). Ниже — расширения общих типов и типы в памяти.

## Расширения общих функций

### `fieldview.FieldsView` + `text_sha256: str`

Сумма текста, на котором получены значения (равна текущей: `load_fields` иначе даёт
«поля устарели»). В `--json` — ключ `text_sha256`.

### `fieldview.FieldStatusView` (новый, по полю) и `load_statuses`

| Поле | Тип | Смысл |
|---|---|---|
| `status` | `str` | `accepted` \| `needs_review` \| `rejected` \| `not_found` (фича 06) |
| `reasons` | `tuple[str, ...]` | причины правил, как хранит `field_status.reasons` |
| `decision` | `str \| None` | `confirm` \| `correct` \| `absent` \| `None` |
| `decision_value` | `str \| None` | исправленное значение (`field_decision.value_text`) для `correct` |
| `decision_holds` | `bool` | `False`, когда у статуса признак `system_changed` |

`load_statuses(conn, settings, document_id) -> dict[str, FieldStatusView] | None` —
`None`, когда проверки не выполнены или устарели (`stored_status` + `is_stale`).

### Этап в `registry.show_document` / `list_documents`

`stages[stage]` получает ключ `run: {"id", "started_at" (ISO), "code_version", "label"} |
None` (research R-3).

### `pageview.copy_state(settings, document_row) -> str`

`"ok"` \| `"missing"` \| `"changed"`; сумма с кэшем по пути, размеру и времени изменения
(research R-8).

### `checks.extraction_runs(conn, doc_ids) -> dict[str, int]`

`max(run_id)` значений полей по документу одним запросом (research R-11).

## Типы `docview` (без Gradio и без базы; только `tuple`, research R-10)

### `PartyCell`

| Поле | Тип | Смысл |
|---|---|---|
| `text` | `str` | значение или «—» |
| `mark` | `str` | «» \| «требует просмотра» \| «отклонено» \| «не найдено» \| «поля не извлечены» \| «проверки не выполнены или устарели» |

Из `table_query.Cell` (`CellState`): `EFFECTIVE` → значение, `UNREVIEWED` → значение
и «требует просмотра», `NEEDS_REVIEW` → «—» и «требует просмотра», `REJECTED` → «—»
и «отклонено», `NOT_FOUND` → «—» и «не найдено», `NO_EXTRACTION` → «—» и «поля не
извлечены», `CHECKS_STALE` → «—» и «проверки не выполнены или устарели» (слова — как
у таблицы фичи 10 в `render.py`).

### `DocListRow`

| Поле | Тип | Смысл |
|---|---|---|
| `document_id` | `str` | `D-0001` |
| `name` | `str` | имя файла (`original_name`) |
| `number`, `customer`, `contractor` | `PartyCell` | столбцы FR-001 |
| `stages` | `tuple[tuple[str, str, str], ...]` | (этап, слово состояния, причина или «») в порядке `STAGES`; «—» для этапа без строки |

`build_rows(documents, cells) -> tuple[DocListRow, ...]`: `documents` — результат
`list_documents`, `cells` — `load_rows`; порядок как в реестре. `table_cells(rows)` —
строки для `gr.Dataframe` (значение и пометка в одной ячейке: «значение ⚠ требует
просмотра»). `filter_rows(rows, text)` — research R-6. `review_line(row)` — строка причин
выбранного документа (FR-002): «Требует просмотра: <этап> — <причина>; …» по этапам
в состоянии «требует просмотра» (названия этапов — как у `show`) или «».

### `FieldRow`

| Поле | Тип | Смысл |
|---|---|---|
| `field`, `label` | `str` | имя и подпись поля |
| `value` | `str` | `value_normalized` и «как в тексте: «…»» для найденного; «не найдено»; причина отказа модели для `rejected`/`failed` |
| `status` | `str` | слово статуса, с «⚠ » впереди у «требует просмотра» и «отклонено» (FR-005), или «проверки не выполнены или устарели» |
| `reasons` | `str` | причины через «; » |
| `attention` | `bool` | `needs_review` или `rejected` (FR-005) |
| `decision` | `str` | «» или строка решения (research R-7) |
| `quote` | `str` | цитата одной строкой или «» |
| `where` | `str` | «D-0001/2.2, стр. 2» или «пункт не найден в разборе» |
| `link` | `questionview.Link \| None` | только у найденного значения с цитатой |

### `FieldGroup(title: str, rows: tuple[FieldRow, ...])` и `FieldsTable`

| Поле | Тип | Смысл |
|---|---|---|
| `document_id` | `str` | |
| `header` | `str` | строка-заголовок `fields` (извлечение от …, запуск, модель, состояние) |
| `groups` | `tuple[FieldGroup, ...]` | группы каталога в порядке каталога, только с извлекаемыми полями |
| `message` | `str` | текст вместо таблицы («Поля D-… не извлекались — …», «Поля устарели — …») или «» |
| `statuses_note` | `str` | «» или «Статусы: проверки не выполнены или устарели — docreader check D-…» |

`build_fields_table(document_id, view_or_error, statuses) -> FieldsTable`.

### `PageLine` и `DetailsView`

`PageLine(number, kind, chars, image_share, recognition)` — строки для таблицы страниц
(`recognition` — текст распознавания страницы, как его печатает `show` (общая функция
`render.py`: «распознано <движок> <версия>, … оценка Q» или «ошибка распознавания: …»),
или «»).
`DetailsView(lines: tuple[str, ...], pages: tuple[PageLine, ...], copy: str)` —
`lines` повторяют блоки `show` до «Страницы:» включая этапы с запусками; `copy` —
«на месте» \| «копия не найдена в папке данных» \| «копия изменена (SHA-256 не совпадает);
проверить: docreader verify». `build_details(show_dict, copy_state) -> DetailsView`.

## Состояние вкладки (`gr.State`)

`rows: tuple[DocListRow, ...]` (загружено при открытии страницы и после «Обновить»),
`selected: str | None` (ID документа). Ничего не пишется в базу (12a FR-015).
