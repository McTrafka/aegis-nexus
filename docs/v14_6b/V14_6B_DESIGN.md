# V14.6b — дизайн external-training worker (Stage 2A, только дизайн)

Статус: **проект для Project Lead Review. Не реализация.** Миграций, кода и изменений runtime в этом PR нет.
Основание: решение Project Lead от 2026-11-16 (Stage 2A). Утверждённый вход: dataset version `17df4f1f-a570-4853-b1a9-31830f74aa2f`, mapping `4bd34397-87f2-4956-8470-ffc9d293e509` (checksum `6b231c9d…caf8f`).

## 0. Границы

| | V14.6b (этот дизайн) | V14.6c (отдельное решение) |
|---|---|---|
| Worker-контейнер, роль `aegis_worker`, job/lease/heartbeat/retry | да | — |
| Проверка цепочки checksum, group split, предобработка, учёт строк | да — задача **`prepare`** | переиспользуется |
| Обучение модели, метрики модели, артефакт | **нет** | задача `train` |
| Запись в `ml_training_run` | **нет**, guard 0009 остаётся | открывается в V14.6c |
| Inference, публикация | нет | нет (по решению PL не строится) |

Задача `prepare` доказывает, что утверждённые данные можно детерминированно и без утечек превратить в train/validation/test с предобработкой — но *не* обучает модель. Результат: статистика разбиения и checksum. Значений из датасета и коэффициентов в нём нет.

## 1. Компоненты

```
aegis-frontend ──edge──> aegis-api ──internal──> aegis-postgres <──internal── aegis-ml-worker
                                                                                  │ ro
                                                    /var/lib/aegis-nexus/ml-quarantine
```

### 1.1 Контейнер `aegis-ml-worker`
- **Образ.** Тот же `aegis-nexus-api:<ver>`, другая точка входа: `python -m aegis_nexus.ml_worker`. Новых зависимостей нет — NumPy не нужен (см. `BENCHMARK.md` §4).
- **Сеть.** Только `aegis-internal` (`internal: true`): исходящего доступа нет, портов нет, сети `aegis-edge` нет. Postgres — единственный адресат. Отдельная защита — проверка при старте: если резолвится внешний DNS или доступен любой адрес вне `aegis-internal`, worker отказывается работать.
- **Файловая система.**
  - `read_only: true`, `tmpfs /tmp:size=64m`;
  - quarantine монтируется `:ro` — сейчас у API `:Z` rw, у worker будет `ro,z`, этикетка согласуется с решением по SELinux;
  - `/opt/aegis-nexus/import` не монтируется.
- **Безопасность процесса.** `cap_drop: ALL`, `no-new-privileges`, `user 10001:10001`, `init: true`, `pids_limit: 64`.
- **Ресурсы.** `cpus: 1.0`, `mem_limit: 512m`, `memswap_limit: 512m`, `OMP/OPENBLAS_NUM_THREADS=1` — по benchmark, сверяется с инвентаризацией VM.
- **Секреты.** `worker_db_password`, `ml_split_key` (новый, ≥ 32 байт). Секретов API worker не получает.
- **Healthcheck.** Файл-сердцебиение в `/tmp` с отметкой времени последнего цикла опроса; без HTTP-порта.

### 1.2 Роль БД `aegis_worker`
- `LOGIN`, `NOINHERIT`, `CONNECTION LIMIT 2`; отдельный пароль; без `CREATE` на схему.
- Прямых `INSERT/UPDATE/DELETE` на таблицы нет. Все изменения — только через `SECURITY DEFINER`-функции с `SET search_path = pg_catalog, public`:
  - `ml_prep_job_claim(worker_id)`;
  - `ml_prep_job_heartbeat(job_id, lease_token)`;
  - `ml_prep_job_complete(job_id, lease_token, result jsonb)`;
  - `ml_prep_job_fail(job_id, lease_token, code)`.
- `SELECT` только через представление `ml_worker_job_input_v`: для захваченной задачи — `storage_key`, `sha256`, `mapping_document`, `mapping_checksum`, `profile_checksum`, `policy_snapshot_checksum`, `row_count`, `asset_format`. Таблицы пользователей, аудита и сессий worker не видит.
- `aegis_app` получает только `EXECUTE` на `ml_prep_job_enqueue(...)` и `SELECT` результатов. Выполнять задачи он не может.

## 2. Модель данных (будущая forward-only миграция `0012`, здесь не создаётся)

`ml_training_prep_job` — новая таблица; `ml_training_run` не меняется.

| Колонка | Тип / ограничение |
|---|---|
| `id`, `organization_id` | uuid |
| `dataset_version_id`, `mapping_id` | FK; mapping обязан быть `approved` в момент постановки (триггер) |
| `mapping_checksum`, `profile_checksum`, `policy_snapshot_checksum`, `asset_sha256` | char(64): **закрепляются при постановке**; worker сверяет с текущими |
| `config` jsonb + `config_checksum` | версия алгоритма предобработки, реализация (`prep-python-1`), версия Python, seed, параметры split, лимиты |
| `status` | `queued`/`running`/`succeeded`/`failed`/`cancelled` (enum) |
| `attempt`, `max_attempts` | int, `max_attempts` ≤ 3 |
| `lease_owner`, `lease_token` uuid, `lease_expires_at`, `heartbeat_at` | lease |
| `result` jsonb + `result_checksum` | только агрегаты (§4.4) |
| `failure_code` | text, из закрытого списка (§4.5) |
| `requested_by`, `created_at`, `started_at`, `finished_at` | аудит |

Ограничения и триггеры:
- `succeeded` ⇒ `result` и `result_checksum` NOT NULL;
- `failed` ⇒ `failure_code` NOT NULL;
- переходы только `queued→running→{succeeded,failed}`, `running→queued` (истёкшая lease при `attempt < max_attempts`) и `queued→cancelled`;
- после терминального статуса строка неизменяема.
- Одна активная задача на пару (version, mapping): частичный уникальный индекс по `status IN ('queued','running')`.

## 3. Жизненный цикл задачи: job, lease, heartbeat, retry

1. **Постановка.** `ml_prep_job_enqueue`, право `ml_external_prep:run`, только при `AEGIS_ML_WORKER_ENABLED=true`. Проверки:
   - `ml_external_training_blockers()` пуст;
   - mapping `approved`, а его `policy_snapshot` всё ещё действителен;
   - закрепляются четыре checksum.
2. **Захват.** `UPDATE … WHERE id = (SELECT id … WHERE status='queued' ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1)`. Ставит `running`, `lease_token = gen_random_uuid()`, `lease_expires_at = now() + 120 s`, `attempt += 1`.
3. **Heartbeat.** Каждые 30 с продлевает lease, только при совпадении `lease_token`. Если продление не удалось, worker немедленно прекращает работу и отбрасывает результат.
4. **Завершение.** `complete` или `fail` принимаются только при совпадающем `lease_token` и статусе `running` — поздние результаты отбрасываются. Это тот же принцип, что у validation jobs в 0006.
5. **Reaper.** Встроен в цикл worker и в API, идемпотентен. При `lease_expires_at < now()`: если `attempt < max_attempts`, задача возвращается в `queued`; иначе — `failed` с кодом `lease_expired`.
6. **Повторы.** Повторяются только сбои инфраструктуры: OOM, потеря соединения, истёкшая lease. Расхождение checksum, нарушение учёта строк и политики **не повторяются** — сразу `failed`.

## 4. Конвейер задачи `prepare`

### 4.1 Цепочка проверок — fail-closed, до чтения строк
1. Повторно читаются текущие `mapping.status = approved`, `mapping_checksum`, `policy_snapshot_checksum`, `profile_checksum` версии и `asset.sha256`. Любое расхождение с закреплёнными при постановке — `checksum_drift.<что>`.
2. `mapping_checksum` пересчитывается из `mapping_document` по AEGIS-CANON-1 и должен совпасть с сохранённым.
3. `config_checksum` пересчитывается из `config`.
4. SHA-256 файла считается потоково и сверяется с `asset_sha256` — до разбора.
5. `ml_external_training_blockers()` должен быть пуст.

### 4.2 Чтение
- Потоковое (`csv.reader`) сразу в колоночные `array('d')` и списки категорий: на 50 000 строк это +1 МиБ против ~390 МиБ у `DictReader`, см. `BENCHMARK.md` §2.
- Читаются только колонки ролей `feature`, `target` и `group`. `identifier` и `ignore` не материализуются.
- Набор и порядок колонок обязан совпадать с профилем: заголовок сверяется с `ml_dataset_column`.
- `rows_read` обязан равняться `row_count` версии. Иначе — `accounting.row_count_mismatch`.
- Предел — 50 000 строк. Больше — `limits.rows_exceeded`, без частичной обработки.

### 4.3 Group split без пересечения `graph_instance_id`
- Токен группы — `HMAC-SHA256(ml_split_key, organization_id ‖ mapping_id ‖ group_value)`. Порядок групп определяется сортировкой токенов.
- Группы распределяются целиком по кумулятивной доле строк *до* группы. Границы 0.70 и 0.85 берутся из mapping.
- Инварианты проверяются **после** разбиения:
  - каждое значение group ровно в одной выборке, иначе `split.group_overlap`;
  - выборки не меньше `min_rows` (200/40/40), иначе `split.min_rows`;
  - пустых выборок нет.
- `split_checksum = sha256(canonical(sorted (token, part)))`. Сохраняется только checksum и количества: ни значений группы, ни токенов.
- Ожидание для утверждённого датасета: 16 групп по 24 строки → train 264–288, validation 48, test 48–72. Агрегатная проверка Stage 1.2 подтвердила, что вариантов ниже минимумов нет.

### 4.4 Предобработка и результат
- Параметры обучаются **только на train**:
  - числовые: медиана, среднее и стандартное отклонение;
  - категориальные: уровни с `min_frequency` и `max_categories`, плюс корзина «other».
- `preprocessing_checksum` считается по параметрам, которые хранятся только в памяти worker. В V14.6b сами параметры не сохраняются: в них есть статистики значений.
- **`result` хранит только агрегаты:**
  - `rows_read`; строки по выборкам; `excluded` по причинам; `groups_total` и по выборкам;
  - `group_overlap = 0`;
  - ширина design-матрицы; число уровней по каждому категориальному признаку;
  - `split_checksum`, `preprocessing_checksum`, `config_checksum`;
  - длительность и peak RSS.
- **Учёт строк — жёсткий инвариант:** `rows_read = train + validation + test + Σ excluded`. В V14.6b исключений по конструкции нет, поэтому сумма должна равняться `row_count` версии.

### 4.5 Коды отказа (закрытый список)
`checksum_drift.mapping | .profile | .policy_snapshot | .asset | .config`, `policy.blocked`, `mapping.not_approved`, `accounting.row_count_mismatch`, `accounting.sum_mismatch`, `schema.header_mismatch`, `split.group_overlap`, `split.min_rows`, `limits.rows_exceeded`, `limits.timeout`, `limits.memory`, `lease_expired`, `internal_error`.

## 5. Изменения API — аддитивные, OpenAPI `0.16.0`

| Метод | Путь | Право (RBAC) |
|---|---|---|
| POST | `/api/v1/ml/external-training/dataset-versions/{version_id}/preparations` | новое `ml_external_prep:run` (только Admin); тело: `mapping_id`; 409, если активная задача уже есть |
| GET | `/api/v1/ml/external-training/dataset-versions/{version_id}/preparations` | существующее `ml_external_training:read` |
| GET | `/api/v1/ml/external-training/preparations/{job_id}` | существующее `ml_external_training:read` |
| POST | `/api/v1/ml/external-training/preparations/{job_id}/cancel` | `ml_external_prep:run`, только `queued` |

- В `ml-capabilities.approved_external` добавляется `worker: bool`. `training`, `inference` и `publication` остаются `false`.
- Eligibility не меняется; поле `training_enabled` остаётся `false` в V14.6b.
- Порядок изменений: OpenAPI → TS-типы → contract tests. Клиенты 0.15.1 не ломаются.
- Аудит: `ml.external_training.prep_job.{enqueue,claim,complete,fail,cancel,lease_expired}` с id задачи, кодом и checksum, без значений.

## 6. Feature flags и откат

- `AEGIS_ML_WORKER_ENABLED`, по умолчанию `false`. Без него постановка задач отдаёт 403 `ml.worker.disabled`, а worker при старте завершается с кодом 0.
- Guard `ml_training_run` из 0009 **не меняется**: даже при включённом worker обучение невозможно на уровне БД.
- Откат: остановить `aegis-ml-worker` и выключить флаг. Миграция 0012 только аддитивная, таблица задач остаётся для аудита.

## 7. Связь с текущим состоянием

| Требование PL | Где в дизайне |
|---|---|
| worker container | §1.1 |
| роль `aegis_worker` | §1.2 |
| job / lease / heartbeat / retry | §2, §3 |
| group split без пересечения `graph_instance_id` | §4.3 |
| checksum предобработки и конфигурации | §2 (`config_checksum`), §4.4 |
| учёт всех строк | §4.2, §4.4 |
| fail-closed при расхождении checksum | §4.1, §4.5 |
| сеть отключена | §1.1 |
| read-only доступ к утверждённым данным | §1.1 (`:ro`), §1.2 (представление и функции) |
| лимиты ресурсов по benchmark | §1.1, `BENCHMARK.md` §5 |

Тест-план — `TEST_PLAN.md`, риски — `STAGE2A_REPORT.md`.
