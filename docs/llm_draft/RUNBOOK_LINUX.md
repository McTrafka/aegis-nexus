# Запуск LLM-черновика на Linux-сервере (Docker Compose)

Статус: инструкция составлена по конфигурации `compose.llm.yaml` и проверена командой `docker compose config`.
Против настоящего Ollama-образа и реальных весов она **не запускалась**. Первый прогон выполняет оператор,
ошибки в шагах 2–5 нужно вернуть в этот файл.

Модуль экспериментальный. По умолчанию выключен. Метрики качества (синтетика, один прогон): компоненты F1 0.90,
зависимости F1 0.58, около 77 с на случай на CPU. Подробности: `docs/llm_draft/HANDOFF.md`.

## 1. Принцип

- Ollama запускается отдельным контейнером в профиле `llm`, только в сети `aegis-internal` (`internal: true`, выхода наружу нет).
- Образ и веса модели **не скачиваются на сервере**. Их готовят на другой машине с интернетом и переносят.
- API общается с Ollama по `http://ollama:11434`. Функция включается флагом `AEGIS_LLM_DRAFT_ENABLED=true`.
- API должен работать **одним процессом**: очередь задач хранится в памяти. Второй процесс при включённом флаге не стартует (файловая блокировка).

## 2. Подготовка образа (на машине с интернетом)

```bash
docker pull ollama/ollama:<версия>
docker inspect --format '{{index .RepoDigests 0}}' ollama/ollama:<версия>   # запишите sha256
docker save ollama/ollama:<версия> | gzip > ollama-image.tar.gz
sha256sum ollama-image.tar.gz > ollama-image.tar.gz.sha256
```

На сервере: `sha256sum -c ollama-image.tar.gz.sha256 && gunzip -c ollama-image.tar.gz | docker load`.
В `.env` укажите ссылку **с дайджестом**: `AEGIS_OLLAMA_IMAGE=ollama/ollama@sha256:<дайджест>`. Без неё compose не стартует.

## 3. Подготовка весов (на машине с интернетом)

```bash
export OLLAMA_MODELS=$PWD/models
ollama serve &          # локальный Ollama с интернетом
ollama pull qwen2.5:7b-instruct
tar -C "$OLLAMA_MODELS" -czf ollama-models.tar.gz .
sha256sum ollama-models.tar.gz > ollama-models.tar.gz.sha256
```

На сервере:

```bash
sha256sum -c ollama-models.tar.gz.sha256
sudo mkdir -p /var/lib/aegis-nexus/ollama/models
sudo tar -C /var/lib/aegis-nexus/ollama/models -xzf ollama-models.tar.gz
sudo chown -R 10001:10001 /var/lib/aegis-nexus/ollama
```

Лицензия модели: Apache 2.0 (сверьте на https://ollama.com/library/qwen2.5 перед использованием).

## 4. Переменные `.env`

| Переменная | Значение по умолчанию | Назначение |
|---|---|---|
| `AEGIS_OLLAMA_IMAGE` | нет, обязательна | образ Ollama, закреплённый по дайджесту |
| `AEGIS_LLM_DRAFT_ENABLED` | `false` | включает API черновиков |
| `AEGIS_LLM_MODEL` | `qwen2.5:7b-instruct` | имя модели в Ollama |
| `AEGIS_LLM_TIMEOUT_SECONDS` | `180` | таймаут одного запроса к модели |
| `AEGIS_LLM_MAX_ACTIVE_JOBS` | `3` | лимит активных задач (дальше ответ 429) |
| `AEGIS_OLLAMA_MEM_LIMIT` | `8g` | лимит памяти контейнера |
| `AEGIS_OLLAMA_CPUS` | `4` | лимит CPU |
| `AEGIS_OLLAMA_KEEP_ALIVE` | `10m` | сколько держать модель в памяти |

## 5. Запуск и проверка

```bash
docker compose -f compose.yaml -f compose.backend.yaml -f compose.llm.yaml --profile llm config >/dev/null && echo OK
docker compose -f compose.yaml -f compose.backend.yaml -f compose.llm.yaml --profile llm up -d
docker compose ps                      # ollama должен стать healthy
docker compose exec ollama ollama list # видна qwen2.5:7b-instruct
```

Ожидаемо: `ollama` healthy; `api` стартует без ошибки блокировки. Проверка из интерфейса: роль Modeler или Admin,
страница «Импорт», блок «Черновик по описанию». Первый запрос занимает порядка минуты и более на CPU.

Проверка изоляции: `docker compose exec ollama sh -c 'wget -T 3 -qO- https://example.com'` должна завершиться ошибкой.

## 6. GPU (необязательно)

Файл рассчитан на CPU. Для NVIDIA нужен NVIDIA Container Toolkit и отдельный overlay с `deploy.resources.reservations.devices`.
Он не входит в репозиторий и не проверялся.

## 7. Типичные проблемы

- `set AEGIS_OLLAMA_IMAGE ...`: не задана переменная образа.
- `ollama list` пуст: веса лежат не в `/var/lib/aegis-nexus/ollama/models` или владелец не 10001.
- Job завершается `llm_draft.unavailable` или `llm_draft.model_missing`: Ollama недоступен, модель не загружена, мало памяти (смотрите `docker stats`) или таймаут мал для CPU.
- API не стартует, ошибка про lock: запущен второй процесс API (несколько воркеров). Оставьте один.
- `llm_draft.audit_unavailable`: не удалась запись в журнал аудита, результат намеренно не выдаётся; проверьте БД.
- Ответ 503 `llm_draft.disabled`: флаг `AEGIS_LLM_DRAFT_ENABLED` выключен.
- `llm_draft.external_endpoint_refused`: `AEGIS_LLM_BASE_URL` указывает не на локальный адрес.

## 8. Откат

Уберите `-f compose.llm.yaml` и `--profile llm` (или поставьте `AEGIS_LLM_DRAFT_ENABLED=false`) и перезапустите стек. Данные БД не затрагиваются.
