# ReviewLens MVP API

Утверждённая версия `1.0.0` по задаче [#1](https://github.com/Pechenkai/reviewlens/issues/1). [OpenAPI 3.1](openapi.yaml) задаёт форму запросов и ответов. Этот документ фиксирует переходы, правила импорта и расчёт метрик. [Примеры JSON](examples/) предназначены для mock API. Все отзывы в примерах синтетические.

## Маршруты

| Метод и путь | Запрос | Успех |
| --- | --- | --- |
| `POST /api/reviews/upload` | `multipart/form-data`, одно обязательное поле `file` | `200 DatasetUploadResponse` |
| `POST /api/reviews/demo` | Без тела | `200 DatasetUploadResponse` |
| `POST /api/analysis` | `application/json`, `AnalysisCreateRequest` | `202 AnalysisCreateResponse` для нового или активного анализа, `200 AnalysisCreateResponse` для завершённого |
| `GET /api/analysis/{analysis_id}` | Обязательный идентификатор в пути | `200 AnalysisResponse`, включая состояние `failed` |
| `GET /api/analysis/{analysis_id}/issues/{issue_id}` | Два обязательных идентификатора в пути | `200 IssueDetails` |
| `GET /health` | Без тела | `200 {"status":"ok"}`. Проверка доступности backend без обращения к LLM |

Все ответы содержат JSON. Идентификаторы — непрозрачные непустые строки. При подстановке в путь кодируйте каждый сегмент URL отдельно. Используйте настраиваемый base URL. При раздельном локальном запуске backend разрешает настроенный origin frontend через CORS, в том числе preflight для `POST` с JSON. Ответ CORS на HTTP 429 открывает заголовок `Retry-After` через `Access-Control-Expose-Headers`. В запросах MVP нет авторизации и cookies.

## Импорт CSV

```csv
text,rating,date,url,id
"После обновления не могу войти, уведомления запаздывают",1,2026-12-01,,app_21
"Удобное приложение",5,,,
"Notifications arrive late
after the last update.",,,https://example.com/reviews/23,
```

| Колонка | Обязательность | Правило |
| --- | --- | --- |
| `text` | Обязательная | Непустой текст RU, EN или смешанный. Пробельная строка считается пустой. Исходный текст после декодирования CSV сохраняется, включая пробелы и переносы |
| `rating` | Необязательная | Целое от 1 до 5. Пустая ячейка даёт `null` |
| `date` | Необязательная | Реальная календарная дата в формате `YYYY-MM-DD`. Пустая ячейка даёт `null` |
| `url` | Необязательная | Абсолютный HTTP(S) URL. Пустая ячейка даёт `null` |
| `id` | Необязательная | Внешний идентификатор может повторяться. Каждой принятой записи присваивается собственный внутренний `Review.id` |

- Поддерживаются UTF-8 и UTF-8 с BOM, разделитель — запятая, кавычки — двойные. В полях в кавычках допустимы запятые, двойные кавычки в записи `""` и переносы. Порядок колонок произвольный, регистр заголовков значим. Заголовки должны быть непустыми и уникальными. Неизвестные колонки игнорируются при совпадении числа полей с заголовком.
- Лимит файла — **5 000 000 байт** самого файла, включая BOM и заголовок. Лимит — **1000 записей отзывов** без заголовка и пустых физических строк вне полей в кавычках. Запись с пустым `text`, неверными метаданными или отличающимся числом полей отклоняет весь файл. Заголовок без отзывов даёт `EMPTY_DATASET`. Усечение и частичное принятие отсутствуют.
- Имя файла должно заканчиваться на `.csv` без учёта регистра. Обработка содержимого опирается на декодирование и CSV-парсер, с любым MIME-типом файловой части. Одинаковый текст или внешний `id` не приводят к объединению записей.
- `preview` содержит первые `min(total_reviews, 10)` отзывов в порядке CSV. По этому массиву нельзя вычислять статистику всего набора, если в наборе больше десяти записей. `average_rating` рассчитывается по всему набору. Полей предупреждений нет, поскольку строки с ошибками отклоняются.
- Демо создаёт набор по тем же правилам, с реальным запуском анализа по возвращённому `dataset_id`. Повторная загрузка файла или вызов демо создаёт новый `dataset_id`. Идемпотентность запуска действует в пределах одного `dataset_id`.

```bash
curl -F 'file=@reviews.csv' "$REVIEWLENS_BASE_URL/api/reviews/upload"
curl -X POST "$REVIEWLENS_BASE_URL/api/reviews/demo"
curl -H 'Content-Type: application/json' \
  --data '{"dataset_id":"dataset_001"}' "$REVIEWLENS_BASE_URL/api/analysis"
curl "$REVIEWLENS_BASE_URL/api/analysis/analysis_001"
curl "$REVIEWLENS_BASE_URL/api/analysis/analysis_001/issues/issue_001"
curl "$REVIEWLENS_BASE_URL/health"
```

Подставляйте возвращённые сервисом идентификаторы. При отправке браузерного `FormData` браузер сам выставляет заголовок `Content-Type` с boundary.

## Модели

Все перечисленные поля обязательны, кроме `AnalysisResponse.error`, которое обязательно только при `failed` и отсутствует в остальных статусах. Запись `T | null` означает, что JSON-ключ присутствует и может содержать `null`. Примеры всех форм ответа приведены в OpenAPI, включая запуск, состояния и ошибки.

| Модель | Поля и ограничения | Пример |
| --- | --- | --- |
| `Review` | `id: string`, `text: string`, `rating: integer 1–5 \| null`, `date: YYYY-MM-DD \| null`, `url: HTTP(S) URL \| null`. Текст и ID непустые | Элемент `preview[0]` в [ответе загрузки](examples/dataset_upload_response.json) |
| `IssueReview` | Все поля `Review` и `evidence: string[]` с одним или несколькими непустыми точными фрагментами `text`. Фрагменты относятся к конкретной проблеме | Элемент `reviews[0]` в [карточке проблемы](examples/issue_details_response.json) |
| `Dataset` | Метаданные сохранённого набора. `dataset_id: string`, `filename: string` непустое, `total_reviews: integer 1–1000`, `average_rating: number 1–5 \| null`. Исходные отзывы доступны backend по ID набора | Поля верхнего уровня [ответа загрузки](examples/dataset_upload_response.json) без `preview` |
| `DatasetUploadResponse` | Поля `Dataset` и `preview: Review[]` длиной 1–10 | [Загрузка CSV](examples/dataset_upload_response.json), [набор без оценок](examples/empty_dataset_upload_response.json) |
| `AnalysisCreateRequest` | `dataset_id: string`. Дополнительные поля не принимаются | `{"dataset_id":"dataset_001"}` |
| `AnalysisCreateResponse` | `analysis_id: string`, `status: "pending" \| "processing" \| "completed"` | [Новый запуск](examples/analysis_create_response.json) |
| `AnalysisStatus` | `pending`, `processing`, `completed`, `failed` | `"processing"` |
| `AnalysisStage` | `preprocessing`, `extraction`, `clustering`, `aggregation`. Используется только при `processing` | `"extraction"` |
| `AnalysisSummary` | `total_reviews: integer 1–1000`, `negative_reviews: integer 0–1000 \| null`, `reviews_with_issues: integer 0–1000`, `average_rating: number 1–5 \| null`, `total_issues: integer ≥0`, `duration_seconds: number ≥0` | `summary` в [завершённом анализе](examples/analysis_completed_response.json) |
| `AnalysisResponse` | `analysis_id: string`, `status: AnalysisStatus`, `stage: AnalysisStage \| null`, `progress: integer 0–100 \| null`, `summary: AnalysisSummary \| null`, `issues: Issue[]` и, при `failed`, вложенный `error` | [Выполняется](examples/analysis_processing_response.json), [завершён](examples/analysis_completed_response.json), [ошибка анализа](examples/analysis_failed_response.json) |
| `Issue` | `id: string` в пределах анализа, `title: string`, `description: string`, `review_count: integer 1–1000`, `review_share: number (0, 1]`, `average_rating: number 1–5 \| null`, `priority: IssuePriority`. Строки непустые | Элемент `issues[0]` в [завершённом анализе](examples/analysis_completed_response.json) |
| `IssueDetails` | Поля `Issue` и `reviews: IssueReview[]` длиной 1–1000, все уникальные подтверждающие отзывы в порядке CSV | [Детали проблемы](examples/issue_details_response.json) |
| `IssuePriority` | `high`, `medium`, `low` | `"high"` |
| `ApiError` | `error: {code: string, message: string}`. `code` — перечисление из таблицы ошибок, `message` — непустой текст для пользователя | [Ошибка CSV](examples/api_error_response.json) |

## Запуск, состояния и polling

Для существующего датасета сервис атомарно проверяет последний запуск и доступность слота. Первый вызов возвращает `202` с `pending`, не дожидаясь завершения анализа. Повторный вызов для `pending` или `processing` возвращает `202` с тем же ID и текущим статусом. Для `completed` возвращается `200` с тем же ID. После `failed` новый явный `POST` может создать новый анализ с новым ID. Предыдущий `failed` остаётся доступен по своему ID до очищения данных. Для другого датасета при занятом слоте возвращается `429` с `Retry-After: 2`. В MVP один активный анализ на экземпляр сервиса, без очереди ожидания. Повторный анализ идентичного файла доступен через повторную загрузку и запуск по новому `dataset_id`. Кеш экспериментов относится к ML и находится за пределами публичного API.

```mermaid
stateDiagram-v2
    [*] --> pending
    pending --> processing
    pending --> failed
    processing --> completed
    processing --> failed
    completed --> [*]
    failed --> [*]
```

| Статус | `stage` | `progress` | `summary` | `issues` | `error` |
| --- | --- | --- | --- | --- | --- |
| `pending` | `null` | `null` | `null` | `[]` | Отсутствует |
| `processing` | Текущий этап | `null` в первой реализации. Схема допускает измеренный целый процент 0–99 | `null` | `[]` | Отсутствует |
| `completed` | `null` | `100` | Итоговая статистика | Массив, в том числе пустой | Отсутствует |
| `failed` | `null` | `null` | `null` | `[]` | `ANALYSIS_FAILED`, `ANALYSIS_TIMEOUT` или `LLM_UNAVAILABLE` и сообщение |

Этапы идут в порядке `preprocessing → extraction → clustering → aggregation`. Между опросами могут пройти несколько этапов или весь анализ. Неисправимая ошибка, включая превышение предельного времени, переводит анализ в `failed` без частичного отчёта. Предел считается с принятия анализа. Backend настраивает его через `ANALYSIS_TIMEOUT_SECONDS=300`, где 300 секунд — значение по умолчанию. При истечении времени анализ атомарно переходит в `failed` с кодом `ANALYSIS_TIMEOUT`, и слот освобождается. Запоздалый результат не может перезаписать терминальное состояние. Применимость лимитов проверяется после выбора LLM-провайдера. Размеры батчей учитывают длину отзывов и контекстное окно модели. `duration_seconds` измеряет время от перехода в `processing` до публикации завершённого результата, без ожидания старта.

- Успешный `POST /api/analysis` передаёт ID для `GET` при любом возвращённом статусе. Опрос выполняется примерно раз в 2 секунды, последовательно. `GET` возвращает `Cache-Control: no-store`. При `completed` или `failed` опрос останавливается.
- Начальный ориентир для клиентского таймаута отдельного локального запроса — 10 секунд. Временный сетевой сбой опроса позволяет повторить `GET` с тем же ID. Клиент может предложить запросить статус вручную с тем же ID после локального периода ожидания. Таймаут интерфейса не меняет серверное состояние.
- `failed` в HTTP 200 означает, что сохранённое состояние прочитано. Покажите вложенную ошибку и предложите явный повторный запуск. При `404 ANALYSIS_NOT_FOUND` остановите опрос и предложите заново загрузить данные. При `429` повторять запуск можно после паузы из `Retry-After`.
- Локальный MVP предполагает хранение в памяти одного worker. После перезапуска ранее выданные ID могут возвращать `404`. Frontend отменяет текущий опрос при смене набора или уходе со страницы.
- До `completed` запрос карточки существующего анализа возвращает `409`. Для завершённого анализа неизвестный ID проблемы даёт `404`. Все связанные отзывы возвращаются одним ответом.

## Метрики и порядок

| Поле | Расчёт |
| --- | --- |
| `total_reviews` | Число принятых отзывов всего набора. Обрабатываются и отзывы без оценок |
| `negative_reviews` | Число отзывов с оценкой 1 или 2. Отзывы без оценки не входят в счётчик. Если в наборе нет ни одной оценки, результат `null` |
| `reviews_with_issues` | Число уникальных отзывов в объединении всех опубликованных проблем, включая подтверждённые одним отзывом |
| `average_rating` | Среднее арифметическое по известным оценкам в соответствующем наборе или группе. Если оценок нет, результат `null` |
| `total_issues` | Длина `issues`. Достаточно одного подтверждающего отзыва |
| `duration_seconds` | Фактическое время выполнения успешного анализа в секундах |
| `review_count` | Число уникальных внутренних ID в одной группе. В деталях равно длине `reviews` |
| `review_share` | `review_count / total_reviews`. Frontend преобразует долю в проценты только для отображения |
| `priority` | `high` при доле ≥0,15, `medium` при 0,05 ≤ доля <0,15, `low` при доле <0,05. Пороги применяются к доле до округления |

Один отзыв может подтверждать несколько проблем. Внутри одной группы он учитывается один раз, поэтому сумма долей групп может превышать 1, но отдельные счётчики не превышают `total_reviews`. Сортировка `issues` — убывание `review_count`, при равенстве — лексикографическое возрастание `id`. Числа и приоритет вычисляются программно. Приоритет отражает только распространённость жалоб и не оценивает критичность или бизнес-влияние. Тексты и метаданные подтверждающих отзывов берутся из принятого датасета. Каждый элемент `evidence` должен быть точной непустой подстрокой `text`. При внутренней нормализации backend восстанавливает оригинальный фрагмент. Допустимы только подтверждённые исходным текстом цитаты. В предпросмотре `Review` поля `evidence` нет.

В примерах `analysis_001` анализирует `dataset_001`. Вход подтверждают `review_001–003`, задержку уведомлений — `review_001` и `review_004`. Экспорт подтверждает только `review_005`. Объединение содержит пять отзывов, при этом `review_001` входит в две группы. `analysis_002` анализирует `dataset_002` без оценок и проблем. `analysis_003` иллюстрирует недоступность провайдера после запуска, а `analysis_004` — истечение таймаута.

## Ошибки

Ошибка HTTP имеет форму `{"error":{"code":"INVALID_CSV","message":"CSV-файл не содержит обязательную колонку text."}}`. Используйте `code` для ветвления, а `message` для отображения. Технические подробности из FastAPI и от LLM-провайдера преобразуются к этому контракту. Тексты ошибок не содержат секретов, трассировок или промптов.

| HTTP | Код | Когда |
| --- | --- | --- |
| 400 | `INVALID_CSV` | Неверная кодировка, синтаксис CSV или заголовок. В том числе отсутствующая колонка `text` |
| 404 | `DATASET_NOT_FOUND` | Неизвестный `dataset_id` при запуске |
| 404 | `ANALYSIS_NOT_FOUND` | Неизвестный `analysis_id` при чтении статуса или карточки |
| 404 | `ISSUE_NOT_FOUND` | Проблема отсутствует в завершённом анализе |
| 409 | `ANALYSIS_NOT_COMPLETED` | Запрошена карточка существующего анализа в `pending`, `processing` или `failed` |
| 413 | `FILE_TOO_LARGE`, `TOO_MANY_REVIEWS` | Превышен лимит байтов файла или записей |
| 422 | `EMPTY_DATASET` | У CSV есть корректный заголовок, но нет отзывов |
| 422 | `INVALID_FILE_TYPE` | Имя файла не заканчивается на `.csv` |
| 422 | `INVALID_CSV` | Неверное число полей, пустой `text` или невалидные метаданные в записи |
| 422 | `VALIDATION_ERROR` | Невалидный запрос, например нет файла, тело не соответствует схеме или JSON не читается. Заменяет стандартный ответ FastAPI со списком `detail` |
| 429 | `ANALYSIS_BUSY` | Слот занят другим анализом. В ответе `Retry-After: 2` |
| 500 | `INTERNAL_ERROR` | Необработанная ошибка HTTP-операции |
| 503 | `LLM_UNAVAILABLE` | Сервис уже знает, что не может начать новый анализ, например провайдер не настроен |
| 200 со статусом `failed` | `ANALYSIS_FAILED`, `ANALYSIS_TIMEOUT`, `LLM_UNAVAILABLE` | Сбой после принятия анализа. Ошибка вложена в `AnalysisResponse` |

## Совместимость и передача frontend

Проверка опирается на предварительные маршруты и JSON из постановки. Для сравнения использованы пять переданных фронтенду маршрутов и примеры из постановки. Сохранены пять пар «метод + путь», имя `file`, входной `dataset_id`, опубликованные имена и типы полей, значения статусов и форма ошибок. `GET /health` добавлен отдельно. Синхронный сценарий из исходного backlog уточнён новым заданием: загрузка теперь даёт предпросмотр, анализ запускается отдельно и читается опросом. Асинхронный сценарий описан в backend-задаче [#8](https://github.com/Pechenkai/reviewlens/issues/8).

Для frontend:

1. Возьмите [openapi.yaml](openapi.yaml) из `feature/api-contract` как вход генератора TypeScript-типов, например `openapi-typescript docs/openapi.yaml -o <путь-к-типам>`.
2. В mock API используйте [ответ загрузки](examples/dataset_upload_response.json) и [ответ запуска](examples/analysis_create_response.json). На последовательных `GET` возвращайте [processing](examples/analysis_processing_response.json), затем [completed](examples/analysis_completed_response.json). Для карточек используйте [отзывы о входе](examples/issue_details_response.json) и [отзывы об уведомлениях](examples/second_issue_details_response.json) и [единичный отзыв об экспорте](examples/singleton_issue_details_response.json). Поле `evidence` содержит оригинальные фрагменты для выбранной проблемы.
3. Проверьте отдельно [пустой отчёт](examples/empty_analysis_response.json) после [загрузки набора без проблем](examples/empty_dataset_upload_response.json), [сбой анализа](examples/analysis_failed_response.json), [таймаут](examples/analysis_timeout_response.json) и [ошибку загрузки](examples/api_error_response.json) с HTTP 400. В ветке пустого отчёта mock запуска возвращает `{"analysis_id":"analysis_002","status":"pending"}` с HTTP 202. Для сбоя или таймаута он возвращает такой же статус запуска с `analysis_003` или `analysis_004` соответственно. В smoke UI проверьте, что повторный запуск воспринимает оба успешных HTTP-кода, а метрики остаются согласованными при пересечении групп. Подпишите приоритет как распространённость, без шкалы критичности.
4. После интеграции переключите base URL на локальный backend. Привязка интерфейса к конкретным ID из примеров используется только в mock API.

OpenAPI версии `1.0.0` служит эталоном внешнего поведения. При реализации сравнивайте с ним схемы Pydantic, runtime OpenAPI FastAPI, примеры и HTTP-ответы. Дополнительные поля ответа клиент должен игнорировать. Смена маршрута, обязательности, типа, значения enum, HTTP-статуса или семантики метрики требует согласования с frontend.

Справочные материалы — [OpenAPI 3.1](https://spec.openapis.org/oas/v3.1.1.html), [обработка ошибок FastAPI](https://fastapi.tiangolo.com/tutorial/handling-errors/).
