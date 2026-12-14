# Стоимость модели — Lab4

14.12.2026. Только ранее установленная локальная Qwen3-4B-4bit / Apple Silicon. Cloud API **0 ₽**, новых моделей и платных тарифов не подключено. Электричество/амортизация не измерены.

## Холодное качество имеет цену

| Arm, 41 test | Input tokens | Output tokens | Generation s | Validation s |
|---|---:|---:|---:|---:|
| A | 35899 | 3164 | 176.629 | 1.625 |
| D | 58885 | 2792 | 243.290 | 1.586 |
| F | 71718 | 2061 | 268.733 | 1.736 |
| I | 71718 | 2061 | 268.733 | 1.028 |

I использует ту же генерацию F: её tokens/time здесь показаны как стоимость модельной части I, **это не новые вызовы**. Новая validation I измерена при reprocessing. Такая сумма частей не является новым end-to-end latency-тестом. Свежий end-to-end замер — ниже. Два прохода увеличили холодный compute относительно A; mean нельзя выдавать за измерение runtime100.

## Контекст: измерить и отклонить потери

C: input tune 10591 → 5875 (−44,5%), но recall 66,7% → 58,3%, critical остался пропущен. C отклонён.

G убирает metadata из ordinary payload I: input 21330 → 20862 (−2.2%), output 612 → 590. Recall 83.3% → 75.0%, precision 90.9% → 90.0%; valid 12/12 у обоих, critical missed 0/1 у обоих. G отклонён из-за потери полноты. Сокращение контекста без потери качества пока не подтверждено и в runtime не принято.


## Реальный HTTP до/после кэша

Порция — четыре известных critical отзыва; случайный bearer хранится только в памяти теста. Настоящий localhost API, новая MLX генерация, не заглушка.

| Сценарий | HTTP | Время ответа s | Новые model calls |
|---|---:|---:|---:|
| cold | 200 | 30.9233 | 8 |
| same_key | 200 | 0.0122 | 0 |
| new_attempt_cached | 200 | 0.4521 | 0 |
| restart_cached | 200 | 0.4164 | 0 |
| different_batch_no_cache | 200 | 29.8987 | 8 |

Новый attempt той же порции и повтор после restart дают **0 LLM input/output tokens**; запуск Python, SQLite и повторная проверка цитат остаются. Время предварительного startup/health до запроса не включено. Все results равны исходному I reprocessing и друг другу. Другой batch получил 8 новых генераций. SDK: 16 generation spans, 8 cache-hit spans; 401 без токена.

Ключ кэша: worker-token namespace, batch_id, весь ReviewInput, model/prompt/tool version. Только analyzed после strict schema/evidence; при чтении проверяется заново. TTL чтения 24h, max 1000, SQLite 0600. Просроченные строки удаляются при следующей записи: это не гарантия немедленного физического удаления с диска. Старый idempotency cache хранит ответ попытки отдельно.

Принятая эксплуатационная оптимизация — кэш без изменения результатов. Новый review/batch/token/version не получает чужой кэш. 509 реальных генераций локальны; Yandex и другие облачные модели не вызывались, веса не скачивались. Render/агент Lab3 не переключались, новых ресурсов Render не создавалось.

CI — стандартный ubuntu-latest в публичном репозитории: [условия GitHub-hosted runners](https://docs.github.com/en/actions/reference/runners/github-hosted-runners). Larger runners не используются.

[Raw и protocols](experiments/results/lab4/) · [выполненный notebook](experiments/lab4.ipynb) · [команды](../experiments/lab4/README.md).
