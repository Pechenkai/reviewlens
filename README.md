# ReviewLens

ReviewLens превращает CSV с отзывами о мобильном приложении в карту пользовательских проблем. Продакт-менеджер видит, сколько отзывов подтверждает каждую проблему, и может открыть оригинальные тексты с выделенными цитатами.

Учебный MVP для курса ВШЭ «Быстрое создание MVP с помощью AI». Гипотеза проекта состоит в том, что группировка жалоб с подтверждающими отзывами сокращает время ручного анализа. Ход проверки описан в [Lean Canvas](docs/lean-canvas/lean-canvas.md) и [отчёте об оценке](docs/evaluation.md).

## Быстрый запуск

Нужны **Python 3.12**, **uv**, **Node.js 22.13+ из ветки 22 или Node.js 24+** и **npm**. Для запуска через Gemini нужен собственный ключ проекта Google AI Studio с доступом к бесплатной квоте и отключённым биллингом. FakeLLM работает без ключа и запросов к провайдеру.

Оба компонента доступны в `main`. После клонирования репозитория выполняйте команды из этой инструкции. Контрольный снимок и результаты проверок указаны в [отчёте об интеграции](docs/integration-report.md).

### 1. Запустите backend

В первом терминале из корня проекта установите зависимости:

```bash
cd backend
uv sync --locked --python 3.12
```

Для реального анализа создайте локальный файл окружения:

```bash
test -e .env || cp .env.example .env
```

Получите ключ и впишите его в `LLM_API_KEY` в `backend/.env`. В шаблоне уже указаны Gemini 3.1 Flash-Lite, `json_schema` и origin frontend `http://localhost:5173`. Храните ключ только в локальном файле backend. [Ключи Google AI Studio](https://aistudio.google.com/apikey) · [Настройки LLM и квот](backend/docs/llm.md)

```bash
uv run --locked --env-file .env uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Для проверки интерфейса без внешнего LLM запустите backend командой ниже вместо предыдущей. FakeLLM использует предопределённые ответы для синтетических примеров.

```bash
PYTHONPATH=tests uv run --locked python -c 'import uvicorn; from app.main import create_app; from test_analysis_api import run_pipeline; uvicorn.run(create_app(analysis_runner=run_pipeline), host="127.0.0.1", port=8000)'
```

Проверка доступности — [GET /health](http://127.0.0.1:8000/health). Интерактивная документация — [Swagger UI](http://127.0.0.1:8000/docs).

### 2. Запустите frontend в HTTP-режиме

Во втором терминале из корня проекта:

```bash
cd frontend
npm ci
VITE_USE_MOCK_API=false VITE_API_BASE_URL=http://127.0.0.1:8000 npm run dev
```

Откройте [http://localhost:5173](http://localhost:5173). Если меняете адрес страницы Vite, обновите `REVIEWLENS_FRONTEND_ORIGIN` при запуске backend. Для CORS должны совпадать схема, хост и порт страницы. `localhost` и `127.0.0.1` — разные origin. Браузерный mock для отдельной репетиции включается через `VITE_USE_MOCK_API=true`. В HTTP-режиме ошибки backend отображаются в интерфейсе. [Frontend README](frontend/README.md)

### 3. Проверьте основной сценарий

Создайте небольшой синтетический CSV. FakeLLM распознает первую жалобу. Тот же файл подходит для первого запуска с Gemini.

```bash
printf 'text,rating\nLogin fails.,5\nWorks well.,5\n' > /tmp/reviewlens-smoke.csv
```

1. Выберите этот файл на экране загрузки и проверьте предпросмотр.
2. Нажмите «Запустить анализ». Интерфейс опрашивает backend и автоматически открывает готовый отчёт.
3. Сверьте число отзывов и откройте проблему из таблицы или диаграммы. Карточка показывает оригинал отзыва и дословный фрагмент, который подтверждает проблему.
4. Закройте карточку и нажмите «Новый анализ», чтобы вернуться к загрузке.

Кнопка «Попробовать на демо-данных» загружает серверную выборку из 200 отзывов. Для живого видео на 3–5 минут загрузите CSV из первых 30 отзывов этого набора. Это срез с оценками 1–2 для показа пользовательских жалоб. На бесплатной квоте Gemini ML-анализ занял 27,1 с для 30 отзывов, 50,5 с для первых 100 и 93,8 с для всех 200. Время браузерного опроса зависит от сеанса. [Полные замеры](docs/evaluation.md#производительность-и-размер-csv-для-демонстрации) · [Сценарий демонстрации](frontend/DEMO.md)

Подготовьте измеренный демо-срез из корня репозитория:

```bash
python3 - <<'PY_CSV'
import csv
from itertools import islice
from pathlib import Path

source = Path("backend/experiments/data/demo.csv")
target = Path("/tmp/reviewlens-demo-30.csv")
with source.open(encoding="utf-8-sig", newline="") as src:
    with target.open("w", encoding="utf-8", newline="") as dst:
        csv.writer(dst).writerows(islice(csv.reader(src), 31))
print(target)
PY_CSV
```

## Архитектура MVP

- **Frontend.** React, TypeScript и Vite. После загрузки CSV интерфейс показывает предпросмотр, опрашивает статус анализа и отображает отчёт с диаграммой, списком проблем и карточками.
- **Backend.** FastAPI валидирует CSV, запускает анализ в фоне и обслуживает статусы и результаты. Поддерживаются файлы UTF-8 и UTF-8 с BOM до 5 000 000 байт и 1 000 отзывов. Обязательна колонка `text`, колонки `rating`, `date`, `url` и `id` необязательны. [Контракт 1.0.0](docs/api_contract.md) · [OpenAPI](docs/openapi.yaml)
- **ML.** Рабочая конфигурация `v1/A1` последовательно извлекает атомарные жалобы, группирует их и формирует сводки в Gemini. Backend проверяет идентификаторы и дословность подтверждающих цитат, затем программно рассчитывает статистику. Доля проблемы равна числу подтверждающих её отзывов, делённому на число всех проанализированных отзывов. Один отзыв может подтверждать несколько проблем. Приоритет отражает распространённость. Профиль замеров использовал батч 20, параллелизм до 3, thinking по умолчанию Gemini, таймаут HTTP 60 с и общий таймаут 300 с. На размеченном holdout из 30 отзывов F1 извлечения составил 0,786. На голосовых жалобах были ложные слияния. [Описание пайплайна](backend/docs/ml.md) · [Оценка ML](docs/evaluation.md)

MVP рассчитан на локальный запуск одного backend-процесса и один активный анализ. Наборы и результаты хранятся в памяти и очищаются при перезапуске. Автоматический сбор отзывов, авторизация, мониторинг динамики и облачное развёртывание остаются за рамками проекта. [Лимиты и устройство backend](backend/README.md)

## Данные и инструменты AI

Серверная демо-выборка и экспериментальные выборки содержат отзывы о Perplexity AI из корпуса *User Perception of Generative AI in Mobile Applications: Google Play Store Reviews Dataset*, Üstün Özen и Fatih Demir, Mendeley Data, версия 1, DOI `10.17632/dnkdxxdpzk.1`. Лицензия источника и выборок — CC BY 4.0. Браузерная mock-выборка, примеры API и приведённый выше CSV синтетические. [Источник данных](https://data.mendeley.com/datasets/dnkdxxdpzk/1) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) · [Подготовка выборок](backend/experiments/data/README.md)

Команда использовала Codex (ChatGPT) для реализации, тестов и документации. Реальный анализ отзывов выполняет Gemini 3.1 Flash-Lite на backend. FakeLLM и браузерный mock используются для тестов и репетиций.

## Дополнительные эксперименты

Отдельный [эксперимент пользовательских исправлений](docs/feedback-learning.md) показывает сохранение примера объединения групп с согласия пользователя, его удаление и повторное использование в контексте Gemini. Для сравнения с конкурентом предусмотрен локальный оценщик полного времени, ручной проверки и обнаружения заранее отмеченных важных проблем. [Протокол измерения](docs/evaluation.md#дополнительные-эксперименты)

## Автоматизированные проверки

Из каталога `backend/`:

```bash
uv run --locked pytest -q -W error
uv run --locked ruff check
uv run --locked ruff format --check
```

Из каталога `frontend/` после `npm ci`:

```bash
npm run lint
npm run format:check
npm run typecheck
npm run test
npm run build
```

Проверки используют тестовые ответы и выполняются без ключа Gemini. [Backend README](backend/README.md) · [Frontend README](frontend/README.md)
