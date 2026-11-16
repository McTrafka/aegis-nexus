# V14.6b — тест-план (Stage 2A, проект)

Принципы:
- только синтетические данные: генератор `benchmarks/v14_6b/worker_benchmark.py` и fixtures с именами колонок, без значений внешних датасетов;
- в CI никаких реальных банковских и KZ-данных;
- каждый тест привязан к пункту дизайна `V14_6B_DESIGN.md`.

## 1. Unit (backend, pytest)

| # | Проверка | Дизайн |
|---|---|---|
| U1 | Group split: на 384×(16×24), 1 000, 10 000 и 50 000 строк пересечение групп равно 0; сумма строк равна n; порядок групп определяется только HMAC | §4.3 |
| U2 | Group split при границе ровно на 0.70 / 0.85 — правило «доля *до* группы» зафиксировано тестом | §4.3 |
| U3 | `split.min_rows`: 8 групп по 24 строки → отказ; нет fallback на `random_stratified` | §4.3 |
| U4 | Предобработка обучается только на train: изменение validation/test не меняет `preprocessing_checksum` | §4.4 |
| U5 | One-hot: `min_frequency`, `max_categories`, корзина «other», категория, которой нет в train | §4.4 |
| U6 | Потоковый reader: заголовок не совпадает с профилем → `schema.header_mismatch`; лишняя или недостающая колонка; BOM; CRLF | §4.2 |
| U7 | Учёт строк: `rows_read ≠ row_count` → `accounting.row_count_mismatch`; рассогласование суммы → `accounting.sum_mismatch` | §4.2, §4.4 |
| U8 | Детерминизм: 3 прогона в отдельных процессах с разным `PYTHONHASHSEED` дают одинаковые `split`/`preprocessing`/`config` checksum | §4.4, BENCHMARK §3 |
| U9 | `config_checksum` меняется при смене версии реализации, Python, seed или параметров | §2 |
| U10 | `result` не содержит значений из данных: сканер проверяет, что в JSON только числа, checksum и коды | §4.4 |

## 2. DB / миграция 0012 (pytest + PostgreSQL 17 в CI)

| # | Проверка |
|---|---|
| D1 | Миграция forward-only, аддитивная: 0001–0011 нетронуты, повторный запуск идемпотентен, реестр `schema_migrations` |
| D2 | `aegis_worker`: нет прямых INSERT/UPDATE/DELETE ни на одну таблицу; `SELECT` только через представление `ml_worker_job_input_v`; нет доступа к `app_user`, `audit_event`, сессиям |
| D3 | `aegis_app` не может вызвать claim / heartbeat / complete / fail |
| D4 | Постановка задачи при не-approved mapping, недействительном снимке политики или с блокером → отказ на уровне БД |
| D5 | Переходы статусов: недопустимый переход и изменение терминальной строки → отказ |
| D6 | Два параллельных claim (`SKIP LOCKED`) — задачу получает только один |
| D7 | Heartbeat / complete с чужим или устаревшим `lease_token` → отказ; поздний результат после reaper отбрасывается |
| D8 | Reaper: при `attempt < max` задача возвращается в `queued`, иначе `failed`/`lease_expired`; повтор идемпотентен |
| D9 | Guard `ml_training_run` из 0009 по-прежнему отклоняет INSERT/UPDATE от любой роли |

## 3. Integration (docker compose в CI, синтетический датасет)

| # | Сценарий |
|---|---|
| I1 | Полный путь: синтетический CSV → профиль → approve версии (2 approver) → mapping → approve (2 approver) → enqueue → worker → `succeeded`; агрегаты совпадают с ожидаемыми |
| I2 | Расхождение checksum между постановкой и захватом: подмена файла, изменение `policy_snapshot`, отзыв mapping → `failed` с нужным `checksum_drift.*`, без повторов |
| I3 | Kill worker во время lease → reaper → повторный захват → `succeeded`; ровно одно терминальное состояние |
| I4 | OOM: worker с `mem_limit: 64m` на 50 000 строках → `failed` с кодом `limits.memory` / `lease_expired`; данные не повреждены |
| I5 | `AEGIS_ML_WORKER_ENABLED=false`: API отвечает 403 `ml.worker.disabled`, worker завершается с кодом 0 |

## 4. Security

| # | Проверка |
|---|---|
| S1 | В контейнере worker внешнего DNS и TCP нет; из всех хостов доступен только `postgres:5432` |
| S2 | Корневая ФС read-only; запись в quarantine запрещена (`:ro`); `cap_drop ALL`; `no-new-privileges`; uid 10001 |
| S3 | Worker не получает секретов API: `app_db_password` и `ml_fingerprint_key` недоступны |
| S4 | SELinux: при включённой поддержке в dockerd у worker `container_t`, у quarantine — подходящий тип; отказ в записи фиксируется в AVC — зависит от решения по SELinux |
| S5 | RBAC: Analyst/Viewer не могут ставить и отменять задачи; автор mapping может (постановка — не голос) |
| S6 | В аудите нет значений из данных, токенов групп и путей quarantine |

## 5. Contract и compatibility (frontend + backend)

| # | Проверка |
|---|---|
| C1 | OpenAPI `0.16.0` → типы TS → contract test на каждый новый запрос (метод, URL, payload) |
| C2 | `check_openapi_contract.py`: в 0.15.1 нет ни удалённых путей, ни изменённых схем; только добавления |
| C3 | Клиент 0.4.1 против API 0.16.0: все существующие экраны работают, `capabilities.worker` игнорируется |
| C4 | `training`, `inference` и `publication` в capabilities остаются `false`; `training_enabled` в eligibility остаётся `false` |

## 6. Производительность и регрессия

| # | Проверка |
|---|---|
| P1 | Синтетический benchmark в CI: 384, 1 000 и 10 000 строк; бюджет wall ≤ 2 с и peak RSS ≤ 128 MiB на 10 000 (×2 к замеру в песочнице) |
| P2 | Ручной прогон на сервере (после разрешения): 50 000 строк в лимитах 1 CPU / 512 MiB |

## 7. Release smoke (сервер, после разрешения на деплой)

- Сохраняются существующие проверки: health, версии, миграции, hardening контейнеров, restore verify.
- Новое:
  - `aegis-ml-worker` healthy, без портов, в сети только `aegis-internal`;
  - `prepare`-задача на утверждённом mapping `4bd34397` → `succeeded`;
  - сумма строк = 384; `group_overlap = 0`; ожидаемое разбиение train/validation/test — 264–288 / 48 / 48–72;
  - `ml_training_run` = 0.
