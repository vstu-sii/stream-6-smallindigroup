# Lab4 revision 2: воспроизведение бесплатно

[Итог](../../../docs/experiments/lab4.md) · [цена](../../../docs/ml-cost.md) · [ADR-004](../../../docs/adr/004-instruct-model-and-guards.md).

## Проверка без модели/сети

Python 3.12, из корня ветки:

```sh
python -m pip install -r backend/requirements-dev.txt
python experiments/lab4/report.py
python experiments/lab4/revision2/check_selected.py
PYTHONPATH=backend python -m pytest backend/tests experiments/lab4/test_tool.py experiments/lab4/test_cache.py experiments/lab4/test_pipeline.py experiments/lab4/revision2/test_guards.py tests/evals -m 'not slow' -q
```

Установка пакетов использует интернет, не model API. После установки checker
офлайн, Linux CI не запускает MLX. Он проверяет все 17 исходных targets и extra
safety diagnostic, raw/SDK/source hashes, контекстное A/B, canary по удалению
critical, каждый из 100 свежих HTTP-результатов и реальный cold-prefix AI budget.
Это не слабый baseline-ratchet. Test уже изучался, не независимый holdout.

## Новые реальные прогоны на Apple Silicon

Нужен существующий MLX venv (mlx 0.32.4, mlx-lm 0.32.2, Transformers 5.23.0).
Раннеры не скачивают веса и включают HF offline. Бесплатные веса:
mlx-community/Qwen3-4B-Instruct-2507-4bit, revision
50d427756c6b1b2fe0c0a10f67fbda1fc8e82c1b, SHA-256
2a73c6c248601ab904e035548abd8e6abb65ea27dcb5f342fb0a8910eb44173f.
[Источник](https://huggingface.co/mlx-community/Qwen3-4B-Instruct-2507-4bit).

```sh
MODEL_PYTHON=/absolute/path/to/venv/bin/python
MODEL_DIR=/absolute/path/to/Qwen3-4B-Instruct-2507-4bit
"$MODEL_PYTHON" experiments/lab4/revision2/run_instruct_l.py --model-dir "$MODEL_DIR" --session instruct-loo-new --split loo-tune
"$MODEL_PYTHON" experiments/lab4/revision2/cache_proof.py --model-dir "$MODEL_DIR" --arm r --session prefix-proof-new
"$MODEL_PYTHON" experiments/lab4/revision2/run_cached.py --model-dir "$MODEL_DIR" --session context-abc-new
"$MODEL_PYTHON" experiments/lab4/revision2/runtime.py --model-dir "$MODEL_DIR" --session runtime-new
```

Session уникальная; предыдущие файлы не перезаписываются. runtime.py — новые
реальные HTTP/MLX вызовы с временным bearer, отдельным localhost API; сервер
закрывается в finally, live Lab3 не трогается. Для исходных raw использовалась
версия до удаления unused import, сохранённая в snapshots/runtime-r2-v1.py.txt.
Старый API первой ревизии сохранён в ../snapshots/ai-runtime-v1.py.txt.
Неудачный prefix v1 и исходник сохранены, v2 proof прошёл побайтное сравнение.

replay_selected.py/replay_guards.py — оригинальные writers reprocessing-опытов,
не новые generation runs; безопасная повторная проверка — check_selected.py.
context_ablation.py повторяет одинаковые S2 guards для P/R в новой session.
12 дополнительных auxiliary-training записей использованы только в отклонённом
N на старом checkpoint. Выбранный context использует 12 team tune + один low
example. Training replay не является validation; primary metrics — только 41 test.

## Отдельный native API

В приватном .env.ai: AI_MODEL_MODULE=ml.models.candidate_v4r2,
AI_MODEL_DIR на новые pinned веса, AI_MODEL_PYTHON на MLX venv,
отдельный AI_RUNTIME_DIR, собственный AI_WORKER_TOKEN. Секреты не публикуются.
После экспорта этих переменных:

```sh
"$AI_MODEL_PYTHON" -m uvicorn backend.model_app:app --host 127.0.0.1 --port 8005 --workers 1
```

API и health показывают actual model/prompt versions. Wrong weights → 503;
невалидный JSON/code/ID → 502; parent deadline → kill до 504. Prefix-cache
safetensors + SQLite приватны и игнорируются Git. Для отката — старый module и
старые веса, новый runtime/attempt keys. Render/Linux остаётся relay/proxy к Mac,
новые веса в Docker не включаются. Командное переключение не выполнялось.
