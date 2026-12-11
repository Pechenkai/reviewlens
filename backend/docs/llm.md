# Настройка бесплатного LLM для ReviewLens

Используется один OpenAI-совместимый клиент Chat Completions. Базовый вариант —
`gemini-3.1-flash-lite` через Gemini Developer API. Каждый запуск привязан к одному
эндпоинту и одной модели. При ошибке клиент не переключается на другую модель или
провайдера. Автотесты используют fake-клиент и HTTPX MockTransport.

## Доступ и credentials

Проверка условий и публичного каталога проведена 9 декабря 2026 года по московскому
времени. Доступ конкретного аккаунта и его остаток квоты подтверждаются в консоли
провайдера. Для этого этапа используйте аккаунт или проект с Free plan и без
подключённого платного биллинга.

Из текущего окружения GET без ключа к каталогу Gemini OpenAI-compatible дал
HTTP 404, к нативному каталогу Gemini — HTTP 403, к Groq — HTTP 403, а к
OpenRouter — HTTP 200. Эти ответы подтверждают ответ соответствующих HTTPS
узлов. Доступ конкретного аккаунта к генерации остаётся непроверенным.

| Вариант | `LLM_BASE_URL` и `LLM_MODEL` | Структурированный вывод, контекст и ограничения |
| --- | --- | --- |
| Gemini Developer API | `https://generativelanguage.googleapis.com/v1beta/openai`, `gemini-3.1-flash-lite` | `json_schema` через совместимый API, 1 048 576 входных и 65 536 выходных токенов. Free Tier указан в прайсе, фактические RPM/TPM/RPD смотрите в AI Studio. РФ отсутствует в официальном списке доступных стран. [Модель](https://aistudio.google.com/docs/models/gemini-3.1-flash-lite) · [Прайс](https://ai.google.dev/gemini-api/docs/pricing) · [OpenAI compatibility](https://aistudio.google.com/docs/openai) · [Регионы](https://aistudio.google.com/docs/available-regions) · [Квоты](https://aistudio.google.com/docs/rate-limits) |
| GPT-OSS 120B через Groq | `https://api.groq.com/openai/v1`, `openai/gpt-oss-120b` | `json_schema` strict, контекст 131 072. Groq публикует ориентир около 500 токенов/с. [Модели](https://console.groq.com/docs/models) · [Structured Outputs](https://console.groq.com/docs/structured-outputs) |
| GPT-OSS 20B через Groq | `https://api.groq.com/openai/v1`, `openai/gpt-oss-20b` | `json_schema` strict, контекст 131 072. Ориентир Groq около 1 000 токенов/с. [Модели](https://console.groq.com/docs/models) · [Structured Outputs](https://console.groq.com/docs/structured-outputs) |
| Qwen 3.8 27B через Groq | `https://api.groq.com/openai/v1`, `qwen/qwen3.8-27b` | `json_schema` strict, контекст 131 072. Preview, ориентир Groq около 450 токенов/с. [Модели](https://console.groq.com/docs/models) · [Structured Outputs](https://console.groq.com/docs/structured-outputs) |
| OpenRouter Free | `https://openrouter.ai/api/v1` | Указывайте конкретный `:free` ID и один маршрут `LLM_OPENROUTER_PROVIDER`. Из публичного каталога подтвердились нулевые цены входа и выхода и поддержка `structured_outputs` у `meta/muse-ember-1.1:free` на `meta` и `particle-ai/particle-1:free` на `particle-ai/us`. Маршруты могут исчезнуть. [Маршруты Meta](https://openrouter.ai/api/v1/models/meta/muse-ember-1.1:free/endpoints) · [Маршруты Particle](https://openrouter.ai/api/v1/models/particle-ai/particle-1:free/endpoints) · [Квоты](https://openrouter.ai/docs/api/reference/limits) |

Для трёх указанных моделей Groq опубликованы ориентиры Free plan 30 RPM, 1 000 RPD,
8 000 TPM и 200 000 TPD. Сверяйте лимиты своего аккаунта. Опубликованные скорости
Groq — скорости генерации, фактическая задержка ReviewLens и качество русского
языка будут измеряться на одной выборке. [Квоты Groq](https://console.groq.com/docs/rate-limits)

Для OpenRouter клиент отправляет список из одного разрешённого маршрута, выключает
fallback, требует поддержки переданных параметров и устанавливает нулевую
максимальную цену входа, выхода и запроса. Для бесплатных моделей базовая квота
OpenRouter — 20 RPM и 50 RPD без пополнения. [Маршрутизация](https://openrouter.ai/docs/guides/routing/provider-selection) · [Квоты](https://openrouter.ai/docs/api/reference/limits)

1. Для Gemini создайте ключ в [Google AI Studio](https://aistudio.google.com/apikey)
   в поддерживаемом регионе, выбрав подходящий проект на Free tier. Сверьте способ
   авторизации с [руководством Google](https://aistudio.google.com/docs/api-key).
   Если используются реальные отзывы, отдельно проверьте условия обработки данных.
   Прайс Google отмечает использование данных бесплатного уровня для улучшения
   продуктов. [Тарифы и обработка данных](https://ai.google.dev/gemini-api/docs/pricing)
2. Для Groq создайте ключ в [GroqCloud API Keys](https://console.groq.com/keys) и
   проверьте, что workspace остался на Free plan. [Billing FAQ](https://console.groq.com/docs/billing-faqs)
3. Для OpenRouter создайте ключ в [настройках API Keys](https://openrouter.ai/settings/keys)
   без пополнения баланса. Перед прогоном проверьте текущий `:free` маршрут.
4. Храните ключ только в окружении. Для интерактивного Bash можно ввести его
   без вывода в терминал. Файл `backend/.env` исключён из Git.

```bash
read -rsp 'LLM API key: ' LLM_API_KEY
printf '\n'
export LLM_API_KEY
export LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai
export LLM_MODEL=gemini-3.1-flash-lite
```

## Режимы вывода и лимиты

Значения по умолчанию приведены в [`.env.example`](../.env.example).
`LLM_RESPONSE_MODE=json_schema` передаёт схему в `response_format`.
`json_object` просит JSON-объект средствами API и передаёт схему в инструкции.
`prompt` передаёт схему только в инструкции. Режимы выбираются явно, локальная
валидация пайплайна применяется во всех режимах.

- `LLM_TIMEOUT_SECONDS=60` ограничивает одну HTTP-попытку.
- `LLM_MAX_RETRIES=3` ограничивает повторы временных транспортных ошибок,
  HTTP 408, 429 и некоторых 5xx. Ошибки авторизации, оплаты и параметров не
  повторяются. Учитывается `Retry-After` в секундах или HTTP-дате. Если OpenRouter
  сообщает исчерпание дневной квоты через `X-RateLimit-Reset`, клиент также учитывает
  момент сброса. Ожидание больше 30 секунд завершает текущий прогон управляемой
  ошибкой.
- `LLM_REQUESTS_PER_MINUTE=8` разносит попытки по времени, а
  `LLM_MAX_REQUESTS=24` ограничивает суммарное число фактических попыток одного
  экземпляра клиента, включая повторы. Это локальные пределы, общую квоту
  аккаунта контролирует провайдер.
- `LLM_MAX_CONCURRENCY=3` ограничивает одновременные HTTP-запросы.
  `LLM_BATCH_SIZE=20` задаёт верхнюю границу числа отзывов в батче. Для
  контролируемых экспериментов можно указать до 40.
  Если аккаунт Groq ограничен 8 000 TPM, начинайте с маленьких батчей и небольшой
  частоты запросов. Лимит RPM сам по себе не учитывает длину текста.
- `LLM_MAX_OUTPUT_TOKENS=4096` ограничивает размер ответа в запросе.
  `ANALYSIS_TIMEOUT_SECONDS=300` ограничивает анализ целиком.

Эксперименты отправляют реальные запросы при явном сетевом запуске. HTTP API
использует реальный профиль при его наличии. Для первого прогона используйте
небольшой синтетический батч после проверки бесплатной квоты.

## Thinking и задержка Gemini 3.1 Flash-Lite

Для извлечения и группировки начните с `LLM_REASONING_EFFORT=minimal`.
Это минимальный доступный уровень для Gemini 3.1 Flash-Lite и текущий выбор
провайдера по умолчанию. Явное значение закрепляет настройку эксперимента.
Уровень `minimal` оставляет модели возможность рассуждать. `none` для Gemini 3
недоступен. Клиент передаёт `reasoning_effort` вместе с `response_format` и
использует прежнюю локальную проверку структуры и цитат. Настройка поддерживает
`minimal`, `low`, `medium`, `high` только на совместимом маршруте этой модели.
Оставьте переменную пустой, чтобы не передавать её провайдеру. Числовой
`thinking_budget` одновременно с `reasoning_effort` не задаётся.
[OpenAI compatibility](https://aistudio.google.com/docs/openai#thinking) ·
[Уровни thinking](https://aistudio.google.com/docs/thinking#thinking-levels) ·
[Structured output](https://aistudio.google.com/docs/openai#structured-output)

Транспорт хранит причины и HTTP-коды фактических попыток, время запроса, очередь
по параллелизму, ожидание RPM и фактический retry backoff. Время успешного
HTTP-запроса включает сеть и генерацию. Отдельное время внутри модели из
этого измерения определить нельзя. При параллельной работе длительности
отдельных попыток могут пересекаться. В диагностике отсутствуют ключи, тела
запросов и ответов и тексты исключений.

При наличии сведений от провайдера сохраняются токены запроса, ответа и
рассуждения. Отсутствие счётчика reasoning означает `null`. При подсчёте
токенов ответа reasoning не следует прибавлять к указанному провайдером
`completion_tokens` повторно.
[Тарификация выходных токенов Gemini](https://aistudio.google.com/docs/models/gemini-3.1-flash-lite#pricing) ·
[Счётчики нативного API](https://aistudio.google.com/api-reference/generate-content)

В первом tuning-прогоне было 95,56 секунды, из них 66,38 на извлечение,
5,97 на группировку и 23,21 на сводки. Сохранились пять HTTP-попыток и два
транспортных повтора. По этому агрегату нельзя установить статус или причину
каждой попытки, длину backoff или объём reasoning tokens. Таймаут в 60 секунд
действует на одну попытку. Три повтора разрешают до четырёх попыток, а общий
таймаут анализа ограничивает весь процесс. При 8 RPM новые запросы начинаются
с интервалом не менее 7,5 секунды. Не меняйте эти параметры одновременно с
архитектурой A1/A2, если сравниваете её задержку.
