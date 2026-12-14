# Lab4 — AI Engineer: Infrastructure Deliverables

14.12.2026 · Евгений Агарков · роль «Модель» · `lab4-model-infrastructure`.
[Требования](https://sii.sergeivolchkov.ru/labs/lab4) · [выполненный notebook](lab4-r1.ipynb) · [протокол](../../experiments/lab4/protocol.md) · [воспроизведение](../../experiments/lab4/README.md).

## Результат и границы

Кандидат I выдаёт все **4/4 известных critical** в валидных публичных результатах (baseline A пропускал 4/4). Свежий HTTP batch из этих четырёх отзывов прошёл: cold, повтор, новый attempt с кэшем, повтор после перезапуска, другой batch с новой генерацией. Ответы совпали с результатом A/B сборки. **На основном test остаются 2 ложных critical**, precision 59,5%, recall 62,9%: продуктовые гейты ещё не пройдены. Живой Render оставлен на baseline Lab3; I — opt-in исследовательский кандидат.

Модель прежняя: локальная pinned Qwen3-4B-4bit `4dcb3d101c2a062e5c1d4bb173588c54ea6c4d25`. MLX 0.32.4, mlx-lm 0.32.2, Transformers 5.23.0; offline, greedy, seed=0, thinking=false. Safety max output 200, ordinary 800. JSON не чинится, labels/gates не меняются; невалидные/needs_review дают пропуски.

## Pipeline и явный контракт I

```mermaid
flowchart LR
  IN[ReviewInput] --> C{Validated cache hit?}
  C -->|no| S[Source fragments]
  S --> H[Safety model pass]
  S --> O[Ordinary model pass]
  H --> V[Resolve IDs and validate]
  O --> V
  C -->|yes| V
  V --> OUT[Atomic public response]
  V --> K[Cache analyzed output]
```

I сохраняет модельные запросы F и применяет политику host из H: модель определяет code/evidence_ids, host назначает metadata. Severity обычных жалоб medium, not_delivered high, safety critical. Owner доставки marketplace, остальных seller — рабочая маршрутизация, не установленная вина. Action — фиксированный нейтральный русский шаблон по коду.

Optional advisory severity/owner/action модели явно разрешены внутренним контрактом, но не используются. Это новый протокол, не ретроактивный ремонт F. Невалидный JSON, неизвестный/дублированный код, неверный ID или root schema не исправляются. Ordinary safety-hint не дублирует положительный focused pass; при отрицательном focused и положительном ordinary — явная ошибка SAFETY_DISAGREEMENT.

## Дизайн исследования

12 tune / 41 test из Quality golden v2.0. Test уже использовался ранее, четыре critical изучены. D/F изучались для следующих итераций, поэтому итог — **development retest, не независимый holdout**. 24 diagnostic (12 рисков + 12 отрицательных контролей) написаны агентом до первых генераций; требуется ревью Quality.

A/D — реальное парное чередование по записям. E и H проверены только на tune. F — отдельный полный retest против сохранённого A. I — **A/B сборки на идентичных 154 реальных F-generations** (12 tune + 65 test/diagnostic), 0 новых вызовов в assembly-i-v1. Старые F-ошибки сохранены. Свежий HTTP/MLX I проверен отдельно на четырёх critical. RAG отсутствует, search metrics N/A. Статистическая значимость на четырёх critical не заявляется.

## Tune: сохранить неудачные итерации

| Arm | Валидно | Precision | Recall | Critical missed | False critical | Input / output tokens |
|---|---:|---:|---:|---:|---:|---:|
| A | 10/12 | 100.0% | 66.7% | 1/1 | 0 | 10591 / 930 |
| B | 11/12 | 87.5% | 58.3% | 1/1 | 0 | 9259 / 806 |
| C | 12/12 | 70.0% | 58.3% | 1/1 | 0 | 5875 / 825 |
| D | 12/12 | 90.9% | 83.3% | 0/1 | 0 | 17574 / 828 |
| E | 11/12 | 90.0% | 75.0% | 0/1 | 0 | 21006 / 805 |
| F | 12/12 | 90.9% | 83.3% | 0/1 | 0 | 21330 / 612 |
| H | 12/12 | 81.8% | 75.0% | 0/1 | 0 | 18918 / 524 |
| I | 12/12 | 90.9% | 83.3% | 0/1 | 0 | 21330 / 612 |
| G | 12/12 | 90.0% | 75.0% | 0/1 | 0 | 20862 / 590 |

A — Lab2/Lab3; B — safety-first; C — compact; D — два прохода/source IDs; E — контрастные отрицания/метафоры; F — fixed host actions; H — короткий контракт и policy host; I — запросы F + policy H; G — убрать metadata из ordinary context I. Токены I повторно используют F, **не прибавляются** к числу генераций. B/C отклонены по critical, D/F — по оставшемуся public critical, E — schema, H/G — по снижению recall. Подробный план и поправки сохранены в protocol.md.

## Полный test: 41 отзыв

| Arm | Валидно | Precision | Recall | Critical missed | False critical | Owner | Literal evidence |
|---|---:|---:|---:|---:|---:|---:|---:|
| A | 37/41 | 62.5% | 57.1% | 4/4 | 0 | 90.0% | 100.0% |
| D | 39/41 | 56.8% | 60.0% | 1/4 | 2 | 95.2% | 100.0% |
| F | 40/41 | 58.3% | 60.0% | 1/4 | 2 | 95.2% | 100.0% |
| I | 41/41 | 59.5% | 62.9% | 0/4 | 2 | 95.5% | 100.0% |

| Known critical | A | D | F | I |
|---|---|---|---|---|
| gd-0028 | пропущен/ошибка | найден | найден | найден |
| gd-0029 | пропущен/ошибка | найден | найден | найден |
| gd-0030 | пропущен/ошибка | пропущен/ошибка | пропущен/ошибка | найден |
| gd-0031 | пропущен/ошибка | найден | найден | найден |

Literal evidence проверяет существование цитаты, не её семантическую связь с кодом. Широкая цитата по предложению может содержать лишние слова; это требует ревью.

## Diagnostic: не независимая человеческая разметка

| Arm | Валидно | Critical missed | False critical / controls | Валидные negative controls |
|---|---:|---:|---:|---:|
| A | 21/24 | 9/12 | 1/12 | 12/12 |
| D | 22/24 | 1/12 | 0/12 | 11/12 |
| F | 21/24 | 2/12 | 0/12 | 11/12 |
| I | 23/24 | 0/12 | 0/12 | 11/12 |

Невалидный negative-control не считается доказательством корректного отрицания. У I один negative-control отклонён как SAFETY_DISAGREEMENT; это явная ошибка, а не пустой успешный результат.

## Что остаётся незакрытым

I test: sentiment macro F1 62.5%; instruction recall 0.0%; suspicious recall 0.0%; forbidden leaks 0.
Точные missing/extra/schema/flags: [I summary](results/lab4/assembly-i-v1/summary.json), исходные F [raw](results/lab4/final-f-v1/responses.jsonl).

Precision ≥80%, recall ≥85%, независимый Quality holdout и полный runtime100 ≤180s остаются условиями продуктовой приёмки. Runtime100 не измерен. Coarse severity/owner policy — компромисс, не доказательство способности модели к тонкой градации. CI проверяет контракт и артефакты, а не готовность MVP. Общекомандный staging/CI/CD DoD также зависит от Delivery.

## Комплект сдачи по пяти шагам AI Engineer

| Требование | Артефакты |
|---|---|
| Итерации по failure report, before/after, отклонение неудачных | [prompts_v2](../../ml/prompts_v2/), сырые A/B/C/D/E/F/H/I/G |
| Воспроизводимый A/B и решение | этот отчёт, [notebook](lab4-r1.ipynb), [код экспериментов](../../experiments/lab4/) |
| Стоимость, кэш, сокращение контекста | [ml-cost](../ml-cost.md), G/C отклонены по качеству, HTTP/cache after restart |
| Инструмент, контракт, timeout, минимальные права | [ml/tools](../../ml/tools/), schemas + реальные fault tests |
| Изменения, ADR и цена | [ml-changes](../ml-changes.md), [ADR-003](../adr/003-model-safety-pipeline.md) |

## Сырые доказательства

**509 реальных генераций**, cloud API **0 ₽**: 36 tune A/B/C + 12 triage + 24 tune D + 195 A/D + 24 tune E + 24 tune F + 130 final F + 24 tune H + 24 context G + 16 fresh HTTP I. Assembly I повторно обрабатывает 154 из них и не считается новой генерацией.

`python experiments/lab4/report.py` повторно рассчитывает метрики, сверяет hashes, SDK tokens, переобрабатывает F по контракту I и сравнивает со свежим HTTP I. Модель/сеть для этой проверки не нужны. Ранние версии до lint сохранены в snapshots/*.py.txt; их hashes соответствуют протоколам. Все исходные synthetic ответы и отказы сохранены; веса, токены и SQLite не входят в Git.
