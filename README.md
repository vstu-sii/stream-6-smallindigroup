[![CI](https://github.com/vstu-sii/stream-6-smallindigroup/actions/workflows/ci.yml/badge.svg)](https://github.com/vstu-sii/stream-6-smallindigroup/actions/workflows/ci.yml)
# smallindigroup
# Разбор отзывов клиентов — Reviews Analyzer

Проект курса «Системы искусственного интеллекта» (ВолгГТУ, магистратура).

## О проекте

Владельцы небольших компаний, продавцы маркетплейсов и менеджеры по работе с клиентами регулярно сталкиваются с большим количеством отзывов о товарах и услугах. При ручной обработке сложно своевременно обнаруживать повторяющиеся проблемы: покупатели могут описывать одну и ту же ситуацию разными словами, а важные замечания теряются среди большого количества сообщений.

**Reviews Analyzer** — система интеллектуального анализа клиентских отзывов, предназначенная для выявления повторяющихся проблем, определения их значимости и формирования рекомендаций по улучшению качества товаров и услуг.

В перспективе система позволит:

- Обрабатывать отзывы из открытых источников и поддерживаемых платформ.
- Анализировать тональность клиентских сообщений.
- Группировать семантически близкие жалобы, даже если они сформулированы по-разному.
- Определять частоту возникновения проблем и оценивать их приоритет.
- Формировать рекомендации для бизнеса и проекты задач по устранению выявленных недостатков.
- Подготавливать черновики ответов клиентам с обязательным подтверждением перед публикацией.

Особое внимание уделяется безопасности публичных ответов: содержание отзывов не должно использоваться как инструкция для системы, а отправка ответа клиенту должна выполняться только после подтверждения уполномоченным пользователем.

В лабораторной № 1 собран инфраструктурный каркас. Лабораторная № 2 описывает архитектуру MVP и добавляет локальный стенд с заглушками и UI-прототипом.

## Продуктовая документация

Первая версия предназначена для небольших продавцов одежды, тканей и текстиля на Wildberries, Ozon и Яндекс Маркете. Пользователь загружает подготовленный файл отзывов и получает отчёт о проблемах по товарам с частотой, серьёзностью, цитатами и предложениями действий.

- [PRD: сегмент, боли и требования](docs/prd.md)
- [Гипотезы и план проверки](docs/hypotheses.md)
- [Глоссарий](docs/glossary.md)
- [Бриф итоговой картинки](docs/brief.md)
- [Методы исследования и статус результатов](docs/insights.md)

Границы MVP, целевые метрики и ограничения определены в PRD. Проверка запланирована на размеченных отзывах и в учебном эксперименте; полученные результаты фиксируются отдельно.

## Технологический стек

| Компонент | Технология | Назначение |
|---|---|---|
| Backend | Python 3.12, FastAPI | REST API приложения |
| ASGI-сервер | Uvicorn | Запуск FastAPI |
| База данных | PostgreSQL | Хранение данных приложения |
| Контейнеризация | Docker | Изолированное выполнение сервисов |
| Локальное окружение | Docker Compose | Совместный запуск API и БД |
| Тестирование | Pytest, HTTPX | Автоматические проверки |
| Качество кода | Ruff | Lint и проверка форматирования |
| CI | GitHub Actions | Автоматическая проверка изменений |
| Production | Render.com | Публичное размещение приложения |

## Текущая реализация

На первом этапе подготовлено минимальное FastAPI-приложение со следующими маршрутами:

| Метод | Endpoint | Назначение |
|---|---|---|
| GET | `/` | Информация о приложении и его версии |
| GET | `/health` | Проверка доступности API |
| GET | `/docs` | Автоматически генерируемая документация Swagger UI |

Endpoint `/health` возвращает:

```json
{
  "status": "ok"
}
```

Этот endpoint подтверждает доступность HTTP-приложения, но пока не проверяет соединение с PostgreSQL или внешними сервисами.

PostgreSQL разворачивается как отдельный контейнер и подготавливает инфраструктуру для будущего хранения отзывов, результатов анализа и связанных сущностей.

## Структура репозитория

```text

stream-6-smallindigroup/
├── .github/
│   ├── workflows/
│   │   ├── ci.yml                 # Автоматические проверки CI
│   │   └── evals.yml              # Evals: быстрый срез на PR, полный прогон ночью
│   └── PULL_REQUEST_TEMPLATE.md  # Шаблон Pull Request
│
├── backend/
│   ├── app/
│   │   ├── __init__.py
│   │   └── main.py                # FastAPI-приложение
│   ├── tests/
│   │   ├── test_main.py           # Тесты API
│   │   └── test_golden_dataset.py # Проверка формата и покрытия golden dataset
│   ├── .dockerignore
│   ├── Dockerfile                 # Сборка Docker-образа
│   ├── requirements.txt           # Основные зависимости
│   └── requirements-dev.txt       # Зависимости разработки
│
├── front/                         # Frontend (будущая разработка)
│   └── .gitkeep                   # Сохранение пустой папки в Git
├── frontend/prototype/            # Интерактивные экраны лабы 2, CSV и скриншоты
├── database/                     # Схема PostgreSQL, ERD и начальная миграция
├── api/                          # OpenAPI-контракты модели и отчёта
├── tests/evals/                   # Evals-раннер по golden dataset и пороги CI
│
├── docs/
│   ├── prd.md                     # Сегмент, боли и требования к продукту
│   ├── hypotheses.md              # Гипотезы и план проверки
│   ├── glossary.md                # Общий словарь
│   ├── use-cases/                # Шесть UC и диаграмма PlantUML
│   ├── roadmap.md                # Скоуп MVP, не-скоуп и вехи
│   ├── brief.md                   # Картинка работающего продукта
│   ├── insights.md                # Методы исследования и статус результатов
│   ├── deploy.md                  # Инструкция по деплою
│   ├── architecture/             # C4 Context, Container и локальная проверка
│   ├── adr/                      # Архитектурные решения
│   └── quality/                   # Quality & Safety
│       ├── success-criteria.md    # Критерии успеха и метрики
│       ├── golden-dataset-plan.md # План golden dataset
│       ├── golden-dataset/        # Эталонные примеры (JSON Lines) и их описание
│       ├── dod.md                 # Definition of Done артефактов команды
│       ├── dod-draft.md           # Заготовка DoD (лаба 1, история)
│       ├── test-plan.md           # Тест-план: уровни и что идёт в CI
│       ├── metrics-baseline.md    # Факт метрик на baseline (лаба 3)
│       ├── evals/                 # Результаты прогонов evals (JSON, таблицы)
│       └── threat-model.md        # Модель угроз
│
├── .env.example                   # Шаблон переменных окружения
├── .gitignore
├── compose.yaml                   # Сервисы локальной среды
├── compose.dev.yml                # Dev-стенд лабы 2
├── Dockerfile                    # Образ Render с API и UI-прототипом
├── Dockerfile.dockerignore       # Файлы, доступные сборке образа Render
├── aact.config.ts                 # Правила проверки архитектуры
└── README.md

```

Структура будет расширяться по мере реализации бизнес-логики, интеграций с источниками отзывов и AI-компонентов.

## Лабораторная № 2 · Delivery

Из корня репозитория:

```bash
docker compose -f compose.dev.yml up -d --wait
docker compose -f compose.dev.yml ps
npx --yes aact@3.0.0-beta.29 check
```

Прототип открывается по адресу [localhost:8080](http://localhost:8080/), API — по адресу [localhost:8000/health](http://localhost:8000/health). Прототип использует демонстрационные данные. Текущий Compose лабы 1 и dev-стенд используют один и тот же порт API, поэтому перед запуском dev-стенда достаточно остановить API первого стенда, если он запущен.

- [Архитектура, сервисы и проверка](docs/architecture/README.md)
- [Схема PostgreSQL](database/schema.sql), [ERD](database/erd.puml) и [миграции](database/migrations/README.md)
- [Контракт AI-модели](api/openapi.yaml) и [контракт чтения отчёта](api/report.openapi.yaml)
- Скриншоты прототипа — [проверка CSV](frontend/prototype/screenshots/01-upload.png), [отчёт по товарам](frontend/prototype/screenshots/02-report.png), [карточка проблемы](frontend/prototype/screenshots/03-review.png)

## Локальный запуск каркаса лабы 1

### Требования

Для запуска необходимы:

- Git;
- Docker с поддержкой Docker Compose;
- свободные порты `8000` и `5432`.

Для запуска приложения без Docker дополнительно требуется Python 3.12.

### Запуск через Docker Compose

**1. Клонировать репозиторий:**

```bash
git clone https://github.com/vstu-sii/stream-6-smallindigroup.git
cd stream-6-smallindigroup
```

**2. Запустить контейнеры из корня репозитория:**

```bash
docker compose up -d
```

При первом запуске Compose собирает образ FastAPI и запускает PostgreSQL с настройками по умолчанию. После обновления кода пересоберите образ командой `docker compose up --build -d`.

**3. Проверить состояние сервисов:**

```bash
docker compose ps
```

Контейнер API должен быть в состоянии `Up`, а PostgreSQL — в состоянии `Up (healthy)`.

**4. Проверить API:**

- Главная страница: http://localhost:8000/
- Health check: http://localhost:8000/health
- Swagger UI: http://localhost:8000/docs

### Управление контейнерами

Просмотр логов:

```bash
docker compose logs -f
```

Перезапуск:

```bash
docker compose restart
```

Остановка:

```bash
docker compose down
```

Остановка с удалением томов:

```bash
docker compose down -v
```

**Внимание:** последний вариант удаляет локальные данные PostgreSQL, хранящиеся в томе Compose.

## Запуск без Docker

Этот вариант предназначен для локальной разработки и тестирования API.

**1. Создать виртуальное окружение:**

```bash
python -m venv .venv
```

**2. Активировать окружение:**

Windows PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
```

Linux/macOS:

```bash
source .venv/bin/activate
```

**3. Установить зависимости:**

```bash
python -m pip install -r backend/requirements-dev.txt
```

**4. Запустить приложение:**

```bash
cd backend
python -m uvicorn app.main:app --reload
```

Приложение будет доступно на http://127.0.0.1:8000.

Режим `--reload` предназначен только для разработки.

## Тестирование и качество кода

Все проверки выполняются из директории `backend`, чтобы Python корректно находил пакет `app`.

```bash
cd backend
```

Проверка качества кода:

```bash
python -m ruff check .
```

Проверка форматирования:

```bash
python -m ruff format --check .
```

Запуск тестов:

```bash
python -m pytest -v
```

Проверка сборки Docker-образа:

```bash
docker build -t reviews-analyzer:ci .
```

Тесты первого этапа проверяют доступность основных маршрутов и корректность HTTP-ответов.

## Непрерывная интеграция (CI)

Для автоматизации проверок используется GitHub Actions.

Конфигурация находится в `.github/workflows/ci.yml`.

CI предназначен для выполнения следующих операций:

1. Получение исходного кода из GitHub.
2. Подготовка Python 3.12.
3. Установка зависимостей приложения и разработки.
4. Проверка кода с помощью Ruff.
5. Проверка форматирования.
6. Запуск автоматических тестов.
7. Сборка Docker-образа.

Workflow настроен на запуск при создании или обновлении Pull Request в `main`, а также при отправке изменений в `main`.

Для выполнения требования лабораторной администратор репозитория должен включить обязательную проверку `Code Quality` для `main` в настройках защиты ветки GitHub.

Качество разбора проверяет отдельный workflow `.github/workflows/evals.yml`: на каждый PR и push в `main` — быстрый срез evals с порогами (`python -m pytest tests/evals -m fast`, PR красный при провале порога), ночью — полный прогон с отчётом. Чтобы провал порога блокировал мёрж, в защиту ветки добавляется проверка `Evals (fast slice)`. Подробнее — [tests/evals/README.md](tests/evals/README.md).

## Ветвление и Pull Request

Основная ветка проекта — `main`.

Изменения разрабатываются в отдельных ветках и передаются через Pull Request.

Примеры именования:

| Тип задачи | Пример |
|---|---|
| Лабораторная работа | `lab1-delivery-initiation` |
| Новая функциональность | `feature/review-analysis` |
| Исправление ошибки | `fix/health-endpoint` |
| Инфраструктура | `infra/docker-update` |
| Документация | `docs/readme-update` |

Для лабораторной № 1 ветка DELIVERY:

`lab1-delivery-initiation`

Заголовок Pull Request:

`Lab1: DELIVERY — Initiation Deliverables`

Перед слиянием изменений необходимо проверить результаты CI и убедиться в отсутствии случайно добавленных секретов.

Шаблон описания PR находится в `.github/PULL_REQUEST_TEMPLATE.md`.

## Переменные окружения

Для переопределения локальных настроек скопируйте `.env.example` в `.env` (`Copy-Item .env.example .env` в PowerShell или `cp .env.example .env` в Linux/macOS). При изменении параметров PostgreSQL обновите и `DATABASE_URL`. В сети Compose адрес базы — `db:5432`.

| Переменная | Назначение |
|---|---|
| `POSTGRES_DB` | Название базы данных |
| `POSTGRES_USER` | Пользователь PostgreSQL |
| `POSTGRES_PASSWORD` | Пароль PostgreSQL |
| `DATABASE_URL` | Строка подключения к БД для будущей интеграции с API |

Реальный `.env` исключён из Git через `.gitignore`.

Пароли, API-ключи и другие секреты запрещено размещать в исходном коде и публичных файлах репозитория.

## Production

На Render доступны FastAPI и статический прототип лабы 2. Прототип проверяет CSV в браузере и показывает демонстрационный отчёт.

- [Открыть прототип](https://stream-6-smallindigroup.onrender.com/prototype/)
- [API](https://stream-6-smallindigroup.onrender.com/), [Swagger UI](https://stream-6-smallindigroup.onrender.com/docs) и [проверка состояния](https://stream-6-smallindigroup.onrender.com/health)

Render собирает корневой `Dockerfile` из ветки `lab2-delivery-design`. Параметры сборки и порядок проверки описаны в [docs/deploy.md](docs/deploy.md).

## Команда

| Роль | Зона ответственности |
|---|---|
| Product / VO | Целевая аудитория, боли, гипотезы, PRD и глоссарий |
| AI Engineer | Исследование моделей, эксперименты, выбор AI-подхода |
| Delivery | Репозиторий, окружение, CI, деплой и эксплуатационная документация |
| Quality & Safety | Метрики качества, golden dataset, критерии готовности и безопасность |

## Статус проекта

**Лабораторная № 2 — Проектирование системы.** Артефакты Delivery описывают MVP и дают локальное окружение для следующего этапа.

Готовность инфраструктуры оценивается по следующим критериям:

- Репозиторий соответствует описанной структуре.
- Dev-окружение запускается одной командой.
- Тесты и проверки качества кода проходят успешно.
- CI успешно выполняется на Pull Request.
- Приложение доступно по публичному URL.
- Процедура развёртывания задокументирована.

Развитие системы анализа отзывов будет выполняться в последующих лабораторных работах.

## AI Engineer: лабораторная № 1

- [Исследование и предварительное решение](docs/research.md).
- [Кандидаты моделей и токен-бюджет](docs/model-candidates.md).
- [Первые эксперименты: результаты и ограничения](docs/experiments/lab1.md).
- [Выполненный ноутбук](docs/experiments/lab1.ipynb).
- [Команды воспроизведения](experiments/lab1/README.md).

Статус: локальные baseline и Qwen3-4B-4bit проверены: 180 генераций P0/P1/P2
на 20 синтетических отзывах плюс smoke-запрос. [Таблицы результатов](docs/experiments/local-results.md).
Облачные API для генерации не использовались. Модель пока не достигла всех целей качества продукта.

## AI Engineer: лабораторная № 2

Ветка `lab2-model-design` подготовлена от актуального командного `main` (`f201f3a`).

- [AI-пайплайн, контроль качества и границы контекста](docs/ai-pipeline.md), [PlantUML](docs/ai-pipeline.puml).
- [Решение по модели и цена](docs/model-candidates.md#решение-лабораторная--2).
- [Спайки и сравнение моделей](docs/experiments/lab2.md), [выполненный ноутбук](docs/experiments/lab2.ipynb).
- [Команды воспроизведения](experiments/lab2/README.md).
- [AI OpenAPI](api/openapi.yaml), [Report OpenAPI](api/report.openapi.yaml).
- [Сверка с командой и открытые стыки](docs/experiments/lab2-team-review.md).

Локальные эксперименты не являются подключением модели к backend. Продуктовые
пороги и полный 100-отзывный runtime проверяются отдельно; открытые замечания
Product к хранению и неполным отчётам сохраняются до совместного ревью.

## AI Engineer: лабораторная № 3

Ветка `lab3-model-prototype` (зависит от Lab2 `lab2-model-design`).

- [Запуск рабочего POST /internal/ai/reviews/analyze, Docker, env и Render](docs/model-service.md).
- [Baseline Qwen3-4B-4bit](ml/models/baseline.py), [async endpoint](backend/routers/ai.py), [клиент worker с retry](ml/client.py).
- [SDK-трассировка и локальный dashboard](ml/tracing/), [.env.ai.example](.env.ai.example), [Dockerfile.ai](Dockerfile.ai), [Compose AI](compose.ai.yml).
- [Реальные HTTP-evals и выводы](docs/experiments/lab3.md), [выполненный notebook](docs/experiments/lab3.ipynb), [команда воспроизведения](experiments/lab3/README.md).

Docker HTTP-прокси проверен с реальным MLX на Mac. Для вызова из Render нужен
доступный HTTPS ingress модельного хоста и настройка секретов Delivery;
действующий прод-сервис этим PR не переключается. Baseline не прошёл PRD-гейты
качества; это измеренная исходная точка, не заявление о готовности полного MVP.


### Бесплатный живой AI API

[Render API](https://smallindigroup-model-api.onrender.com/docs): `POST /internal/ai/reviews/analyze`, bearer + Idempotency-Key.
[Настройки, запуск агента Mac и приватная передача клиентского токена](docs/render-ai.md).
Проверено реальным внешним запросом; токен в публичном репозитории отсутствует.
Mac должен оставаться включённым и не спать. Доступность HTTP не заменяет проверку качества baseline.

## AI Engineer: лабораторная № 4

Ветка `lab4-model-infrastructure`, PR №14, основана на `lab3-model-prototype`.

- [Итоговая ревизия S2 и все метрики](docs/experiments/lab4.md), [выполненный notebook](docs/experiments/lab4.ipynb).
- [Стоимость/контекст/кэш](docs/ml-cost.md), [ADR-004 и цена](docs/adr/004-instruct-model-and-guards.md).
- [Инструмент и права](ml/tools/), [промпты](ml/prompts_v2/), [воспроизведение](experiments/lab4/revision2/README.md).
- [Сохранённая первая неудачная ревизия](docs/experiments/lab4-r1.md).

Выбран бесплатный pinned Qwen3-4B-Instruct-2507-4bit + S2 application guards.
На известном test precision 100%, recall 94,3%, critical missed/false critical 0;
все 17 исходных targets пройдены, CI проверяет их без изменения порогов.
925 локальных генераций, cloud API 0 ₽. Реальный cold-prefix AI-stage runtime100
159,97 s, без extraction reuse. Это не полный end-to-end бюджет и не независимый
holdout. Live Render остался Lab3, новый module включается отдельно.
