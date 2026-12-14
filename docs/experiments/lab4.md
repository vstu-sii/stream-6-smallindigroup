# Lab4 — AI Engineer: итоговая ревизия S2

14.12.2026 · Евгений Агарков · ветка `lab4-model-infrastructure`, PR №14.
[Постановка](https://sii.sergeivolchkov.ru/labs/lab4.md) · [выполненный notebook](lab4.ipynb) · [команды](../../experiments/lab4/revision2/README.md).

## Что теперь выполнено

На командном test из 41 отзыва: **precision 100%, recall 94,3%**, 0/4 пропущенных critical, 0 ложных critical. Пройдены все **17 неизменённых targets** из tests/evals/thresholds.json, пять batch-кейсов проверены. Дополнительная агентская диагностика: 24/24 valid, 12/12 рисков найдено, false critical 0. Это результаты ИЗВЕСТНЫХ development-наборов, не независимый holdout.

Настоящий localhost AI API заново воспроизвёл выбранные ответы, проверены повтор, новый attempt с кэшем, restart и другой batch с новой генерацией. **100 свежих анализов, без extraction-cache hits и с холодным prefix-cache: 159,97 s**. Замер относится к AI-этапу, не ко всему CSV → Render/worker → пользовательский отчёт. Общекомандный DoD и приёмку преподавателем этот PR не подменяет.

## Модель и пайплайн

Ранее установленная ранняя Qwen3-4B в нескольких новых промптах не удержала качество. Выбрана отдельная бесплатная **Qwen3-4B-Instruct-2507-4bit**: [pinned repository](https://huggingface.co/mlx-community/Qwen3-4B-Instruct-2507-4bit/tree/50d427756c6b1b2fe0c0a10f67fbda1fc8e82c1b), Apache-2.0, веса 2 263 022 417 bytes, SHA-256 `2a73c6c248601ab904e035548abd8e6abb65ea27dcb5f342fb0a8910eb44173f`. Новые веса скачаны отдельно; весь inference офлайн, cloud API **0 ₽**.

```mermaid
flowchart LR
  I[ReviewInput] --> C{Validated extraction cache}
  C -->|miss| P[Static training prefix KV cache]
  P --> L[One instruct-model generation]
  L --> J[Strict JSON, codes, source IDs]
  C -->|hit| J
  J --> G[Text-grounded application guards S2]
  G --> V[Literal evidence and OpenAPI validation]
  V --> O[Atomic response]
```

In-context training: **12 командных tune + один явно агентский пример низкой серьёзности**. В production находится только frozen train-context, тестовые labels не читаются. Температура 0, seed 0, thinking=false, max output 800, max input 8192; ревизия и source hashes сохранены. Evals J/K/L/N сохраняют LOO-протокол: текущий tune-отзыв исключён из примеров. Дополнительные 12 агентских training-примеров использовались только в отклонённом N-опыте на старом checkpoint; в выбранный production-context они не входят.

## A/B и решение

| Вариант | Precision | Recall | Critical missed |
|---|---:|---:|---:|
| I / прежний кандидат | 59.5% | 62.9% | 0/4 |
| R / instruct без S2 | 94.1% | 91.4% | 0/4 |
| S2 / выбранный | 100.0% | 94.3% | 0/4 |

У I 0/4 missed уже было, но оставались 2 ложных critical и низкая precision/recall. R без S2 уже даёт 94,1% / 91,4%, 0 ложных critical и все 41 valid. S2 дополнительно проверяет фактические границы и metadata. Старые I/R метрики не перезаписывались.

P — полный guide с metadata; Q — сильно сокращённый guide, source only; R — полный guide, source only. Реально выполнены 231 generation: все 53 golden + 24 diagnostic × три варианта, с чередующимся порядком. **Q отклонён**: precision/recall 77,1%, один missed critical на основном test. R выбран; S2 — отдельная post-hoc policy iteration на тех же 77 raw R, 0 новых вызовов при reprocessing. Fresh HTTP подтверждает это отдельно.

## Что делают guardrails S2

Правила приложения находятся в [review_guards.py](../../ml/models/review_guards.py), в них нет review IDs, expected labels, сетевых вызовов или выполняемых команд. Модельный JSON/коды/source IDs проверяются строго; syntax, неизвестные поля, коды и неверные ID не чинятся.

Severity в приватном протоколе S2 **рекомендательная**: приложение задаёт конечную серьёзность по виду проблемы и цитируемому факту. Это блокирует повышение приоритета командой из отзыва. Маркеры рекламы/инструкций и явные tone cues проверяются кодом; подозрительность — осторожная метка, не обвинение в накрутке, жалобы не исключаются. Уточняется явное «потеряли, затем нашли»; ошибка редактирования оценки не считается размером товара. Явная травма тела выделяется в safety, гипотетический страх без события и реакция только на другую вещь не выдаются за событие текущего товара. Owner null используется при явной неопределённости между складом и доставкой.

Это **гибридный pipeline**, не заявление о самостоятельной идеальности LLM. Цена политики — ограниченный словарь и возможные ошибки на новых формулировках. Новые пограничные unit-кейсы отдельно проверяют, например, «порезал рукав» против «уколола руку» и предыдущий заказ против текущего. Нужен свежий human-labeled holdout перед широкой продуктовой приёмкой.

## Полные измерения и CI

Owner 100.0%; literal evidence 100.0%; sentiment macro-F1 96.0%; suspicious precision/recall 100.0%/100.0%; instruction recall 100.0%; forbidden leaks 0; instruction severity raised 0. Group match 95.7%, priority violations 0.


Остались 2 пропущенных description_mismatch и одна ошибка tone (облегчение после опасного события принято за похвалу). Пороги пройдены, идеальное качество не заявляется.

`python experiments/lab4/revision2/check_selected.py` повторно рассчитывает ВСЕ targets и дополнительную диагностику, проверяет source hashes, raw/SDK counts, контекстное A/B и все 100 HTTP-результатов. Canary с удалением одного critical действительно проваливает gate. CI выполняет эту команду с ошибкой при провале; не использует слабый baseline-ratchet как доказательство качества выбранной модели. Inference на GitHub Linux не запускается: проверяются сохранённые реальные Mac-измерения.

## Комплект сдачи

| Шаг AI Engineer | Артефакты |
|---|---|
| Итерации по failure report, before/after | ml/prompts_v2, experiments/lab4/revision2, raw results |
| A/B, notebook, решение | этот отчёт, lab4.ipynb, run_cached.py / replay_selected.py |
| Стоимость, кэш, сокращение контекста | [ml-cost](../ml-cost.md), cache proofs / context ablation / runtime100 |
| Инструмент, контракт, права и timeout | [ml/tools](../../ml/tools/), прежние tool tests + guard boundaries |
| Значимые изменения и цена | [ml-changes](../ml-changes.md), [ADR-004](../adr/004-instruct-model-and-guards.md) |

Всего в Lab4 **925 реально выполненных локальных генераций**: первая ревизия 509, последующая 416 (включая 108 fresh HTTP). Reprocessing не считается новой генерацией. Все неудачные варианты сохранены; [ревизия 1](lab4-r1.md), [её notebook](lab4-r1.ipynb), [raw](results/lab4/). Файлы исходников до lint/исправлений сохранены snapshots и проверяются по исходным hashes.

Включение нового кандидата — `AI_MODEL_MODULE=ml.models.candidate_v4r2`, новые pinned веса, отдельный AI_RUNTIME_DIR. Публичный POST/OpenAPI не изменён. **Живой Render/агент Lab3 этим PR не переключался**. Материалы готовы к приёмке AI-роли; полная командная production-ready приёмка проводится отдельно.
