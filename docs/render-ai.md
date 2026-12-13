# Бесплатное подключение модельного API к Render

Модель генерирует на Mac; Render запускает только лёгкий HTTP proxy:

`команда → Render Free → HTTPS Cloudflare Quick Tunnel → Mac API → Qwen3-4B`.

[Render Blueprint](../render-ai.yaml) задаёт только `plan: free` и отключает
автодеплой. Файл сам не создаёт облачных ресурсов. Существующий командный
сервис UI/API из Delivery сохраняется; модельный proxy — отдельный сервис.
До запуска нужно проверить отсутствие платного плана и дополнительных
расходов в workspace (лимит расходов 0, либо отсутствие платёжного метода).
Платный API модели не используется.

## На Mac

Нужны pinned веса и окружение из [инструкции модели](model-service.md),
официальный `cloudflared` из [Cloudflare](https://developers.cloudflare.com/tunnel/downloads/).
В текущей рабочей копии CLI скачан в `.runtime/bin/cloudflared` и не коммитится.

После согласия на публичный HTTPS-канал через Cloudflare:

```sh
/path/to/mlx/python experiments/lab3/share.py start \
  --python /path/to/mlx/python \
  --model-dir /path/to/Qwen3-4B-4bit
/path/to/mlx/python experiments/lab3/share.py status
/path/to/mlx/python experiments/lab3/share.py stop
```

Скрипт сохраняет токен в `.runtime/worker-token`, конфигурацию/процессы/URL —
в `.runtime/sharing*.json`. Файлы секретов имеют режим 0600. start не выводит
токен, stop завершает запущенные скриптом API и туннель. Не создаёт службы
автозапуска и не меняет параметры сна. TRACE_CAPTURE_CONTENT=0: содержимое
новых отзывов не записывается в трассы.

Cloudflare маршрутизирует запросы и тексты отзывов; доступ к генерации требует
bearer-секрета. URL не является секретом аутентификации. Дашборд трасс не
публикуется через туннель (он отдельный loopback-порт).

[Quick Tunnel](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)
не требует аккаунта/домена, URL временный и меняется при перезапуске.
Mac должен оставаться включённым и не спать. Это учебный доступ без гарантии
uptime, не круглосуточное размещение весов в облаке.

## На Render

Для сервиса из `Dockerfile.ai`:

| Ключ | Значение |
|---|---|
| `AI_MODE` | `proxy` |
| `AI_UPSTREAM_URL` | URL из share.py status, `https://….trycloudflare.com`, без пути endpoint |
| `AI_UPSTREAM_TOKEN` | Содержимое локального `.runtime/worker-token`, только как Secret |
| `AI_WORKER_TOKEN` | Отдельный случайный секрет для клиентов Render proxy |
| `AI_ATTEMPT_TIMEOUT_SECONDS` | `90` |

У клиента команды: `AI_API_URL=https://<service>.onrender.com`,
`AI_API_TOKEN=<AI_WORKER_TOKEN Render>`. Секреты передаются участникам приватно,
не добавляются в GitHub, URL запросов, логи и примеры curl с буквальным ключом.

После замены URL туннеля нужно изменить только `AI_UPSTREAM_URL` в Render и
перезапустить proxy; адрес Render для команды останется прежним. Ключ
идемпотентности и тело транспортного повтора не меняются.

Проверка полноценного подключения: запрос без токена →401; реальный тестовый
отзыв с токеном через Render →200 с model_version, prompt_version и results;
повтор того же тела/ключа даёт сохранённый результат без новой генерации.
Один `/health`=200 не является доказательством обращения к модели.

## Бесплатные ограничения

У Render Free есть общий лимит часов workspace, сон после простоя, квоты
bandwidth/build. При наличии платёжного метода возможно начисление за
превышение некоторых квот; поэтому до deploy нужен явный нулевой spend limit.
[Официальные ограничения](https://render.com/docs/free). Не включать paid
instance, платный диск, cron или платного worker. Идемпотентность остаётся
на Mac, а не в эфемерной файловой системе Render.
