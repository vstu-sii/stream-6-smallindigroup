# Baseline AI API — запуск и интеграция с Render

Lab3 · роль «Модель» · 13.12.2026.

Актуальный вариант облачного доступа без входящего туннеля —
[Render HTTPS relay](render-ai.md). Режимы local/proxy ниже также сохранены
для прямого и Docker-доступа.

Сервис реализует `POST /internal/ai/reviews/analyze` по [контракту](../api/openapi.yaml).
Это рабочий экспериментальный baseline Qwen3-4B-4bit, не модель с пройденными
продуктовыми порогами. [Результаты](experiments/lab3.md).

## Запуск на Mac (реальная генерация)

Из корня ветки `lab3-model-prototype`. Нужны Apple Silicon и заранее скачанные
веса revision `4dcb3d101c2a062e5c1d4bb173588c54ea6c4d25`.
В `.env.ai` запишите локальные пути и сгенерированный секрет:

```sh
cp .env.ai.example .env.ai
python3 -c 'import secrets; print(secrets.token_urlsafe(32))'
```

Секрет вставьте в `AI_WORKER_TOKEN`; не отправляйте его в PR. Установите
`AI_MODEL_DIR` и `AI_MODEL_PYTHON`. Путь Python должен указывать на окружение
с MLX из [lock-файла Lab1](../experiments/lab1/requirements-local.lock.txt),
который реально работает на Apple Silicon. Для обоих окружений (API и модель)
нужны зависимости `ml/requirements.txt`.

```sh
python3.12 -m venv .venv-ai
.venv-ai/bin/pip install -r backend/requirements.txt -r ml/requirements.txt
# Установка SDK в уже существующий изолированный MLX Python:
/path/to/mlx/python -m pip install -r ml/requirements.txt
set -a
source .env.ai
set +a
.venv-ai/bin/python -m uvicorn backend.model_app:app --host 127.0.0.1 --port 8001 --workers 1
```

Здесь `/path/to/mlx/python` — то же значение, что `AI_MODEL_PYTHON`, а не
системный Python. Веса runner не скачивает. Глобальный Python не меняется.
Один uvicorn worker; параллельность GPU — одна порция.

Проверка:

```sh
curl -fsS http://127.0.0.1:8001/health
curl -sS http://127.0.0.1:8001/internal/ai/reviews/analyze \
  -H "Authorization: Bearer $AI_WORKER_TOKEN" \
  -H 'Idempotency-Key: demo-batch:chunk-1:attempt-1' \
  -H 'Content-Type: application/json' \
  --data-binary @experiments/lab3/request.json
```

Повтор того же тела/ключа возвращает сохранённый результат без новой генерации.
Новая сессия эксперимента использует новые ключи; другой текст с прежним ключом —
409. Ключи и SQLite нельзя удалять для «повтора» живого задания.

## Переменные

| Переменная | Где | Назначение |
|---|---|---|
| `AI_MODE` | сервис | `local` на Mac, `proxy` для прямого upstream или `relay` для исходящего агента Mac |
| `AI_WORKER_TOKEN` | сервис | Обязательный входной bearer-секрет; без него запросы запрещены |
| `AI_MODEL_DIR` | local | Каталог pinned весов; SHA256 проверяется перед работой |
| `AI_MODEL_PYTHON` | local | Изолированный Python с MLX и `ml/requirements.txt` |
| `AI_RUNTIME_DIR` | сервис | SQLite идемпотентности и локальные traces; по умолчанию `.runtime` |
| `AI_ATTEMPT_TIMEOUT_SECONDS` | сервис | 90 по умолчанию, 1–170; включает загрузку весов; общий deadline задания задаёт worker |
| `TRACE_CAPTURE_CONTENT` | local | 0 по умолчанию; 1 сохраняет промпт и сырой ответ для учебных данных |
| `AI_RELAY_AGENT_TOKEN` | relay | Отдельный секрет Render ↔ Mac agent; локальный native-токен не передаётся в Render |
| `AI_UPSTREAM_URL` | proxy | Базовый HTTPS URL реального модельного сервиса, без пути endpoint |
| `AI_UPSTREAM_TOKEN` | proxy | Bearer-секрет этого модельного сервиса |
| `AI_API_URL` / `AI_API_TOKEN` | Delivery worker | Адрес сервиса и его `AI_WORKER_TOKEN`; использует клиент `ml/client.py`, сам сервер эти имена не читает |
| `PORT` | Docker/Render | Порт uvicorn в `Dockerfile.ai`, default 8000 |

В токенах нет доступа к провайдеру: платные API отсутствуют.
Наблюдаемость локальна, переменные Langfuse/OTLP не нужны, внешнего экспорта нет.
`.env.ai`, `.runtime/`, ключи и реальные отзывы в Git не попадают.

## Как вызывать с Render

**Вариант A (проще):** worker на Render напрямую вызывает модельный сервис
на Mac/выделенном модельном хосте по HTTPS:

`Render worker → HTTPS + bearer → model API → локальный MLX → JSON`.

На worker задать `AI_API_URL` и `AI_API_TOKEN`, передавать порции 1–10,
`Idempotency-Key` и общий остаток deadline. Готовый async-клиент:

```python
import httpx
from ml.client import analyze_batch

async with httpx.AsyncClient(trust_env=False) as client:
    response = await analyze_batch(client, AI_API_URL, AI_API_TOKEN, payload,
                                   base_key='job-017:chunk-01', remaining_seconds=180)
    # Проверить status_code, сохранить результат/неполноту; не подставлять [].
```

`base_key` сохраняется вместе с заданием в storage. Для следующей порции
передавать остаток времени всего задания, а не новые 180 секунд. Клиент делает
не более одной новой генерации; транспортный повтор и опрос сохраняют ключ.
Для завершившейся retryable-ошибки новая попытка разрешается только при
достаточном временном резерве. При будущей платной модели нужно добавить
резервирование расходов в worker, этот код платные модели не подключает.

**Вариант B (Docker HTTP-прокси на Render):** собрать `Dockerfile.ai`.
MLX и веса остаются на Mac; в Linux-образе только API, валидация и proxy.
Задать `AI_MODE=proxy`, `AI_WORKER_TOKEN`, `AI_UPSTREAM_URL`, `AI_UPSTREAM_TOKEN`.
Worker обращается к URL этого proxy. При сетевом таймауте proxy возвращает
409 REQUEST_IN_PROGRESS, поскольку не может утверждать остановку удалённой
генерации; повторить прежний ключ. 504 возвращает только local-сервис после
фактической остановки subprocess.

```sh
docker build -f Dockerfile.ai -t reviews-analyzer-ai:lab3 .
docker run --rm --name reviews-ai -p 127.0.0.1:8003:8000 --env-file .env.ai \
  -e AI_MODE=proxy -v reviews-ai-state:/app/.runtime reviews-analyzer-ai:lab3
```

В контейнере `AI_UPSTREAM_URL=http://host.docker.internal:8001` допустим
для локального теста; на Render требуется доступный HTTPS URL. Основной
командный Dockerfile, UI и настройки действующего Render-сервиса не изменены.
[Переменные Render](https://render.com/docs/configure-environment-variables),
[доступный порт](https://render.com/docs/web-services#port-binding).

**Ограничение подключения:** localhost и `host.docker.internal` не указывают
на Mac из облака. Для реального вызова с Render нужен HTTPS ingress или
согласованный туннель к Mac. Адрес/домен и секрет передаются команде отдельно,
не коммитятся. Публичный туннель здесь автоматически не открыт; конфигурация
существующего Render не менялась. Без доступного модельного хоста облачный
вызов ещё не введён в эксплуатацию. Сон/выключение Mac остановят доступность.

Локальная цепочка Linux Docker → host.docker.internal → Mac MLX проверена
реальным запросом: [smoke-результат](experiments/results/lab3/docker-smoke.json).
Команды Compose используют `docker compose --env-file .env.ai -f compose.ai.yml up --build`;
для Colima добавьте `--context colima` после `docker`, если это не текущий context.

## Трассировка и дашборд

[OpenTelemetry Python SDK](https://opentelemetry.io/docs/languages/python/instrumentation/)
охватывает каждую реальную генерацию. Есть trace/span IDs, версия модели и
промпта, batch/attempt/review, input/output tokens, latency, finish_reason и
пик памяти. До генерации пишется start-событие; по завершении — SDK span.
После принудительной остановки есть attempt_stopped; незавершённый span не
превращается в успешный. Транспортные повторы новых LLM spans не создают.

```sh
.venv-ai/bin/python -m ml.tracing.viewer --file .runtime/traces.jsonl --port 8002
```

Открыть `http://127.0.0.1:8002`. Дашборд слушает только loopback, экранирует
текст, не исполняет HTML из отзывов. Для синтетических экспериментов включить
`TRACE_CAPTURE_CONTENT=1` до запуска model API. При 0 содержимое не сохраняется,
SDK-метаданные остаются. Не отдавать дашборд через публичный туннель. Ротация
трасс пока ручная; файлы содержимого требуют такого же контроля доступа, как отзывы.

## Границы и ошибки

1–10 отзывов, text ≤4000 Unicode code points, тело ≤256 KiB; фактическая
токенизация ≤8192 входных токенов на отзыв. Текст не обрезается. Проверка
токенного лимита происходит до генерации, 422 не резервирует ключ.
Сервис загружает модель отдельным процессом на попытку: это медленнее
постоянного сервера, но позволяет остановить генерацию до ответа 504.

Техническая ошибка любого элемента отклоняет всю порцию. Невалидный JSON,
строка "null", чужая/неточная цитата, повторы кодов → 502. needs_review —
состояние неопределённости, не «проблем нет». Семантическое качество не
выводится из HTTP 200 и дословности цитат.

SQLite хранит успешные и терминальные результаты ≥24 ч. Не запускать
несколько uvicorn workers/реплик с раздельными SQLite для одного входного
ключа. Для горизонтального масштабирования нужен общий store/lease Delivery.
После аварии pending-ключ не освобождается раньше deadline+10 с; watchdog
останавливает дочерний процесс при смерти родителя. Обычная остановка по
таймауту убивает и дожидается процесса до 504.

## Подключение команды через Render

Конкретная бесплатная схема и управление временным HTTPS-адресом:
[docs/render-ai.md](render-ai.md), [Render Blueprint](../render-ai.yaml),
[start/status/stop](../experiments/lab3/share.py). Создание этих файлов не
означает, что туннель уже открыт или Render уже развёрнут; фактическое внешнее
подключение проверяется отдельным POST через URL Render.

## Lab4: отдельный opt-in кандидат I

Код: `ml/models/candidate_v4.py`, policy: `ml/models/pipeline_v4i.py`.
В `.env.ai` своего локального экземпляра добавьте
`AI_MODEL_MODULE=ml.models.candidate_v4` и отдельный `AI_RUNTIME_DIR`.
Остальные MODEL_DIR/MODEL_PYTHON/WORKER_TOKEN/TRACE переменные прежние.
По умолчанию запускается старый baseline. Для изолированного экземпляра
используйте localhost:8005, оставив live Lab3 на прежнем порту.

После установки переменных в окружение команда прежняя:

```sh
"$AI_MODEL_PYTHON" -m uvicorn backend.model_app:app --host 127.0.0.1 --port 8005 --workers 1
```

Никакой загрузки/инференса MLX внутри Render Linux: Render остаётся HTTPS relay
к нативному Mac. Здесь он не переключался. Реальный отдельный HTTP/cache smoke
автоматизирует `experiments/lab4/runtime_smoke.py`, с временным bearer без
публикации секрета. Кэш результатов analyzed хранится под AI_RUNTIME_DIR
в private extraction-v4.sqlite3; токен/SQLite не входят в Git.

Для отката верните `AI_MODEL_MODULE=ml.models.baseline`; используйте новый
runtime либо новые attempt keys, поскольку старые idempotency ответы
специально сохраняются. [Lab4](experiments/lab4.md), [цена](ml-cost.md),
[решения](ml-changes.md).

## Lab4 revision 2: рекомендуемый opt-in S2

Старый candidate_v4 описан выше как первая ревизия. Новый:
AI_MODEL_MODULE=ml.models.candidate_v4r2, AI_MODEL_DIR на
Qwen3-4B-Instruct-2507-4bit (SHA/ревизия в ml/prompts_v2/r2-selection.json).
Нужны отдельный runtime и новые attempt keys. Контракт POST прежний.
Health показывает actual model/prompt версии, hash старых весов не пройдёт.

Prefix-file (~453 MB) — private safetensors со статическим train-контекстом,
клонируется перед review; текущие reviews туда не записываются. JSON/code/IDs
проверяются строго, модельная severity в S2 advisory, конечная priority/metadata
защищена приложением. SQLite и prefix-файлы не публикуются. Удалять cache можно
только у остановленного собственного экземпляра, не live Lab3.

Cold-prefix AI-stage runtime100: 159,97 s, 100 новых generations, 0 extraction
hits. Полный CSV-to-report/Render cold start отдельно. Live Render не переключался.
[Результаты](experiments/lab4.md), [команды](../experiments/lab4/revision2/README.md).
