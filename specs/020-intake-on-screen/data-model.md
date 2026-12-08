# Data Model: Приём и обработка договоров с экрана (12g)

Схема базы не меняется. Пишет только функция обработки фичи 14 (приём, этапы, запуски).

## ProcessJob (в памяти процесса экрана, `screenjob.py`)

Одно на процесс экрана. Поля (под замком `threading.Lock`):

| Поле | Тип | Смысл |
|---|---|---|
| `state` | `JobState` | `idle` · `running` · `stopping` · `finished` · `refused` · `failed` |
| `request` | `ProcessRequest \| None` | что выбрано: пути копий, ID, или пусто — все незаконченные |
| `uploads` | `tuple[Path, ...]` | копии выбранных файлов во временной папке; пусто после приёма |
| `events` | `list[ProcessEvent]` | события функции обработки по порядку |
| `result` | `ProcessResult \| None` | итог, когда обработка закончилась |
| `message` | `str \| None` | текст отказа или ошибки (`refused`, `failed`) |
| `stage_version` | `int` | растёт на `IntakeDone`, на `StageFinished` и в конце |
| `started_at` | `float \| None` | время запуска (для «идёт N мин») |
| `rejected_files` | `tuple[tuple[str, str], ...]` | «имя файла — причина» из отчёта приёма; без путей |

Переходы: `idle|finished|refused|failed` → `running` (`start`); `running` → `stopping`
(`request_stop`); `running|stopping` → `finished` (итог), `refused` (`UserError`, в том числе
«Обработка уже идёт»), `failed` (другое исключение: показывается только тип исключения и
текст «Ошибка программы при обработке (<тип>) — запустите обработку снова; если повторится,
запустите `docreader process` в терминале», без его сообщения: оно может содержать текст
договора). `start` в `running|stopping` — отказ без изменения состояния.

Инварианты: после выхода потока `uploads` пусто и файлов на диске нет; соединение потока
закрыто; `stage_version` не убывает.

## JobSnapshot

Неизменяемая копия полей `ProcessJob` для показа (`state`, `events`, `result`, `message`,
`stage_version`, `started_at`, `stop_requested`, `rejected_files`).

## JobView (`processview.py`)

| Поле | Смысл |
|---|---|
| `status` | строка состояния: «Обработки нет» · «Идёт обработка: этап N из 6 — …» · «Останавливается после текущего документа…» · «Обработка закончена» · «Остановлено» · отказ |
| `progress` | последние строки хода (`render_process_progress`), не больше 20 |
| `summary` | `render_process_summary(result)` или пусто |
| `rejected` | строки «имя файла — причина» отклонённых при приёме, или пусто |
| `running` | идёт ли обработка (кнопки запуска неактивны, «Остановить» активна, вопросы закрыты) |
