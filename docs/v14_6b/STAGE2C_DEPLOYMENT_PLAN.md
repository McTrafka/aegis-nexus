# V14.6b Stage 2C — план развёртывания и активации prepare worker

Статус: **PENDING REVIEW** (редакция 2, с решениями Project Lead от 2026-11-16). Это только план.
По этому документу не выполнялись: deploy, миграции на сервере, активация worker, включение флага,
изменения SELinux, TLS, firewall и порта 8000.
V14.6c (обучение на внешних данных) не входит в план и не одобрена.

Исходное состояние:
- `main` = `f1827fdc` (merge PR #43): API `0.16.0-working`, frontend `0.5.0-working`, миграция `0012`,
  `compose.worker.yaml` (profile `worker`, флаг `false`);
- сервер: V14.6a.1 (API `0.15.1-working`, frontend `0.4.1-working`, миграции до `0011`), тег `v0.15.1-working`;
- Docker на сервере работает без поддержки SELinux: контейнеры в домене `spc_t`, метки `:Z` не действуют
  (`STAGE2A_REPORT.md` §3);
- TLS нет, API опубликован на `192.168.1.192:8000` (`STAGE2A_REPORT.md` §4).

Связанные документы: `V14_6B_DESIGN.md`, `BENCHMARK.md`, `STAGE2A_REPORT.md`, `TEST_PLAN.md`,
`CHANGELOG_V14_6B.md`.

---

## Решения Project Lead (2026-11-16)

| # | Решение |
|---|---|
| D1 | **C1 выполняется до C2:** код 0.16.0 устанавливается с выключенным worker до включения SELinux в Docker |
| D2 | **C2 обязателен до C4:** без SELinux в Docker worker не активируется |
| D3 | **TLS не блокирует C4**, но активация и все действия этапа C4 выполняются только через frontend `:8080` из доверенной LAN; прямой API `:8000` для активации не используется |
| D4 | **Fingerprint split key обязателен** (C0.7) |
| D5 | **Агрегатная предпроверка разрешена** — только перечисленные в §5.3 агрегаты, без значений групп |
| D6 | **C5:** отчёт только при выполнении обоих условий — минимум 5 успешных prepare-задач **и** минимум 7 календарных дней наблюдения |

---

## 0. Принципы

1. **Разделить установку кода и активацию.** Сначала на сервер выкатывается 0.16.0 с выключенным worker.
   Активация — отдельный этап с отдельным разрешением.
2. **Каждый этап — отдельный gate.** Следующий этап начинается только после отчёта и решения Project Lead.
3. **Обучения нет ни на одном этапе.** Guard `ml_training_run` из 0009 не меняется, `training_enabled = false`,
   `synthetic_only` не меняется. Проверка `ml_training_run = 0` входит в каждый этап.
4. **Откат на каждом шаге.** Выключение worker (§6.4) не меняет данные: задачи и аудит остаются.
5. **Без значений датасета.** Ни один скрипт, лог и отчёт не выводит строки датасета, значения групп и секреты.
   На сервере — только агрегатные read-only проверки (§5.3).

## 1. Этапы и gates

| Этап | Что делается | Изменяет runtime | Gate (решение PL) |
|---|---|---|---|
| **C0** | Код для развёртывания: установщик, скрипты активации и smoke, fingerprint split key, правки compose — отдельные PR | нет | review и merge каждого PR |
| **C1** | Установка 0.16.0 / 0.5.0 + миграция 0012, **worker не создаётся**, флаг `false` (до C2, решение D1) | да: API, frontend, схема БД | разрешение на deploy C1 |
| **C2** | Включение поддержки SELinux в Docker (SE1–SE6) — отдельный план и окно обслуживания | да: dockerd, перемаркировка | отдельное решение PL; **обязательно до C4** (D2) |
| **C3** | Подготовка worker без активации: секреты, проверка изоляции, пробный запуск с флагом `false`, агрегатная предпроверка | контейнер стартует и сразу завершается | разрешение на C3 |
| **C4** | Активация через `:8080` из доверенной LAN (D3): LOGIN для роли, флаг `true` у API и worker, контрольная prepare-задача | да | разрешение на активацию |
| **C5** | Эксплуатация и наблюдение: ≥ 5 успешных задач **и** ≥ 7 дней (D6) | — | отчёт PL |

TLS (вариант A) и снятие публикации `:8000` — отдельный этап. По решению D3 он не блокирует C4.

---

## 2. C0 — код для развёртывания (отдельные PR, без deploy)

| # | Изменение | Зачем |
|---|---|---|
| C0.1 | `install_v14_6b.sh` + `README_RELEASE_V14_6B.md` по образцу `install_v14_6a1.sh` | preflight, backups, checkout по SHA, build, серверные тесты, миграция 0012 (пропуск, если уже зарегистрирована), deploy api/frontend, smoke, restore verify, автоматический откат runtime |
| C0.2 | `scripts/v14_6b_release_checks.sql` | агрегатные проверки после 0012: регистрация `0012`; роль `aegis_worker` с `NOLOGIN`; у роли **0 прав на таблицы и последовательности**; ровно 6 EXECUTE-функций; `ml_training_prep_job = 0`; `ml_training_run = 0`; утверждённые версии не изменились (как в 6a.1) |
| C0.3 | Тест совместимости отката: **образ API 0.15.1 на БД с 0012** (CI-job) | откат C1 оставляет 0012 в БД; нужно доказать, что 0.15.1 поверх неё работает |
| C0.4 | `scripts/v14_6b_worker_activate.sh` (`--prepare`, `--check`, `--enable`, `--disable`) | идемпотентная подготовка, активация и деактивация (§5, §6) без ручного SQL; пароль и ключ генерируются в файлы и никуда не выводятся |
| C0.5 | `scripts/v14_6b_prepare_smoke.py` | контрольная задача C4 через `:8080` (§6.2): постановка Admin-ом, повторный POST → 409 при остановленном worker, ожидание терминального статуса, проверка агрегатов, аудита и `ml_training_run = 0` |
| C0.6 | `compose.worker.yaml` и `compose.backend.yaml`: quarantine `:z` (общая метка) — у API `rw`, у worker `ro` | после включения SELinux (C2) приватная `:Z` у API закроет файлы для worker (SE3) |
| C0.7 | **Fingerprint split key** (обязателен, D4) — §2.1 | смена ключа видна как `checksum_drift.config`, а не меняет разбиение молча |
| C0.8 | Флаг API и worker — один параметр `.env` (`AEGIS_ML_WORKER_ENABLED`) в обоих compose-файлах | постановку проверяет флаг **в API**: без него задачи не ставятся (403 `ml.worker.disabled`) |

C0.6–C0.8 — изменения кода, они идут с полным CI. Утверждённые mapping и их checksum это не затрагивает:
C0.7 меняет только `config` и `config_checksum` новых prepare-задач.

### 2.1 C0.7 — fingerprint split key

| Правило | Реализация |
|---|---|
| API **не получает** `ml_split_key` | секрет монтируется только в контейнер worker |
| Используется несекретный `split_key_id` | `split_key_id = SHA-256("aegis.ml.prep.split-key-id.v1" ‖ 0x1F ‖ key)`, hex 64 |
| ID вычисляется из домена и ключа | `--prepare` (C0.4) читает файл ключа, считает ID и пишет его в несекретный параметр API `AEGIS_ML_SPLIT_KEY_ID` |
| API закрепляет ID в `config` | `build_config` добавляет `split_key_id`, значит ID входит в `config_checksum`. Флаг `true` без корректного `AEGIS_ML_SPLIT_KEY_ID` (64 hex) → API не ставит задачу (fail-closed) |
| Worker пересчитывает ID из секрета | при старте и в каждой задаче, по той же формуле |
| Несовпадение → `checksum_drift.config` | worker сравнивает пересчитанный ID с `config.split_key_id`, задача `failed`, без повторов |
| Ротация запрещена при `queued` и `running` задачах | `--prepare --rotate-split-key` отказывает, если `count(*) WHERE status IN ('queued','running') > 0`; после ротации новый ID выставляется в API до включения флага |

---

## 3. C1 — установка 0.16.0 с выключенным worker (до C2)

### Предусловия
- Merge C0.1–C0.3 и C0.7, C0.8. CI зелёный. C0.7 входит в C1, чтобы формат `config` не менялся после установки.
- Свежий backup и restore verify на текущей версии.
- Свободно ≥ 10 GiB на `/`. Build cache 4.35 GiB можно освободить через `docker builder prune` — только с разрешения.

### Шаги (выполняет установщик, лог detached через `nohup setsid`)
1. `--preflight`: только чтение.
   - baseline = `v0.15.1-working`, release = SHA из `main`;
   - чистое дерево; зарегистрированы `0001`–`0011`;
   - есть секреты `app_db_password`, `ml_fingerprint_key`;
   - снимок утверждённых версий: id, checksum, число одобрений, target.
2. Backups: PostgreSQL dump, Git bundle, архив исходников, теги образов для отката, снимок утверждённых версий.
3. Checkout release, `compose build --pull api frontend` (classic builder, как в 6a.1).
4. Серверные тесты (`run_v14_server_tests.sh`).
5. Миграция `0012` в транзакции. Роль `aegis_worker` создаётся `NOLOGIN`.
6. `compose up -d --no-deps api frontend` **только с `compose.yaml` + `compose.backend.yaml`**.
   `compose.worker.yaml` не подключается, флаг `false`, `AEGIS_ML_SPLIT_KEY_ID` не задан.
7. Release smoke 0.16.0:
   - версия API и frontend;
   - `approved_external.worker = false`, POST preparations → 403 `ml.worker.disabled`;
   - `ml_feature_mapping` без изменений; `ml_training_prep_job = 0`; `ml_training_run = 0`.
8. Release checks SQL (C0.2) и restore verify.

### Критерии приёмки C1
- Все проверки шагов 7–8 — PASS; утверждённые версии и mapping не изменились (сравнение снимков).
- В `docker ps` нет `aegis-ml-worker`; у `aegis_worker` `rolcanlogin = false`.
- UI: карточка «Подготовка данных (не обучение)», отметка «worker отключён», кнопка постановки неактивна.

### Откат C1
- Автоматически при любой ошибке до завершения: baseline checkout, образы `0.15.1`/`0.4.1`, пересоздание контейнеров.
- Миграция `0012` не откатывается (forward-only). Она только добавляет объекты; совместимость 0.15.1 доказывает C0.3.
- Ручной откат после приёмки — тот же сценарий по сохранённым тегам образов.

---

## 4. C2 — SELinux для Docker (обязательно до C4)

Решение PL по Stage 2A и D2: поддержка SELinux в Docker обязательна до активации worker.
Без неё worker работал бы в `spc_t`, как остальные контейнеры, и MAC его не ограничивал бы.

Отдельный план и окно обслуживания (SE1–SE6 из `STAGE2A_REPORT.md` §3):
1. Backup + restore verify; зафиксировать `ls -Z` всех bind-mount и секретов.
2. Стенд или копия: `"selinux-enabled": true` в `daemon.json` → `systemctl restart docker` →
   `compose up -d --force-recreate` → smoke. Проверить:
   - чтение секретов `usr_t` (SE4);
   - перемаркировку каталога данных PostgreSQL (SE2).
3. На сервере — тот же порядок, процессы в `container_t` с MCS-категориями.
4. После C2 quarantine монтируется с общей меткой `:z` (C0.6): API `rw`, worker `ro`.

Критерий: у `aegis-api`, `aegis-frontend`, `aegis-postgres` непустой `ProcessLabel`, домен `container_t`;
smoke и restore verify — PASS.

Откат: вернуть `daemon.json`, перезапустить dockerd, пересоздать контейнеры, `restorecon` по сохранённым контекстам.

---

## 5. C3 — подготовка worker без активации

### 5.1 Секреты и split key ID (`v14_6b_worker_activate.sh --prepare`; значения не выводятся)
| Файл / параметр | Содержимое | Кому доступен |
|---|---|---|
| `secrets/worker_db_password` | случайные 32 байта (base64), `0400` | только worker и шаг `ALTER ROLE` |
| `secrets/ml_split_key` | случайные 32 байта (hex), **отличается** от `ml_fingerprint_key`, `0400` | **только worker** |
| `AEGIS_ML_SPLIT_KEY_ID` | несекретный SHA-256 ID ключа (§2.1) | API; выводится в лог для сверки |

### 5.2 Проверки изоляции (до любой активации)
1. `docker compose -f compose.yaml -f compose.backend.yaml -f compose.worker.yaml --profile worker config`:
   - нет `ports`; сеть только `aegis-internal` (`internal: true`);
   - quarantine `:ro`; `read_only`; tmpfs `/tmp` 64m;
   - `cap_drop ALL`, `no-new-privileges`, `user 10001:10001`;
   - `cpus 1`, `mem 512m`, `memswap 512m`, `pids 64`;
   - `ml_split_key` смонтирован только в `ml-worker`, не в `api`.
2. Пробный запуск **с флагом `false`**: `compose --profile worker up ml-worker`. Ожидается:
   - выход с кодом 0 и строка «prepare worker is disabled»;
   - в журнале PostgreSQL нет подключений `aegis_worker`.
3. `docker inspect aegis-ml-worker` — фактические лимиты совпадают с п. 1; `ProcessLabel` — `container_t` (после C2).
4. Проверка отсутствия сети одноразовым контейнером того же образа в `aegis-internal`.
   TCP к `1.1.1.1:443` и `8.8.8.8:53` и DNS-резолв внешнего имени должны завершаться ошибкой.
5. Проверка `ro`: попытка записи в quarantine из одноразового контейнера с тем же монтированием → `Read-only file system`.

### 5.3 Агрегатная предпроверка контрольного mapping (разрешена, D5)

Выводятся **только** перечисленные агрегаты. Значения групп, строки датасета, имена файлов и ключ не выводятся.
Метаданные mapping (`mapping_document`) проверяются на поддерживаемость:
- `split.strategy = group`, ровно одна колонка `group`;
- нет роли `time`; `dedup = none`; `outliers = none`;
- типы признаков — numeric, categorical или boolean.

| Агрегат | Что считается | Ожидание для контрольного mapping |
|---|---|---|
| `row_count` | число строк версии (профиль) | **384** |
| `groups_count` | число различных значений колонки `group` | **16** |
| `min_group_size` / `max_group_size` / `avg_group_size` | размеры групп | **24 / 24 / 24** |
| `projected_train` / `projected_validation` / `projected_test` | строки по частям по правилу split 70/15/15 (доля строк до группы) | **288 / 48 / 48** |
| `group_overlap` | число групп более чем в одной части | **0** |
| `min_rows_ok` | все части ≥ минимумов mapping (200 / 40 / 40) | **true** |

Агрегаты считаются одноразовым процессом с правами только на чтение. Результат — одна строка JSON
с полями из таблицы.

### 5.4 Ожидаемое состояние контрольного mapping

| Параметр | Значение |
|---|---|
| Датасет / версия | №2 `02_aegis_nexus_scenario_dataset_UTF8`, версия v2 (`approved`, target `impact_score`) |
| Mapping | утверждённый (два независимых Admin) |
| Колонка `group` | **`graph_instance_id`** |
| Строк | **384** |
| Групп | **16 по 24 строки** |
| Ожидаемый split | **288 / 48 / 48** (train / validation / test) |
| Минимумы mapping | 200 / 40 / 40 — выполняются |

При равных группах 288/48/48 не зависит от split key: от ключа зависит только то, какие группы
попадут в каждую часть. Поэтому расхождение с 288/48/48 при `succeeded` — повод остановиться и разобраться.

### Откат C3
`compose --profile worker rm -sf ml-worker`; секреты и `AEGIS_ML_SPLIT_KEY_ID` удалить или оставить по решению PL.
Роль остаётся `NOLOGIN`, флаг `false`.

---

## 6. C4 — активация (отдельное разрешение)

Все действия этапа выполняются через frontend `http://192.168.1.192:8080` с машины доверенной LAN (D3).
Прямой API `:8000` не используется. Скрипт `v14_6b_prepare_smoke.py` обращается к `:8080/api/v1`.

### 6.1 Включение (`v14_6b_worker_activate.sh --enable`)
1. Backup + снимок агрегатов: `ml_training_prep_job`, `ml_training_run`, утверждённые mapping.
2. `ALTER ROLE aegis_worker LOGIN PASSWORD '<из файла>' CONNECTION LIMIT 3`.
   Пароль передаётся через stdin в `psql`, в командную строку и лог не попадает.
3. `AEGIS_ML_WORKER_ENABLED=true` и `AEGIS_ML_SPLIT_KEY_ID` для **API**; пересоздать только `api`.
   **Worker пока не запускается.**

### 6.2 Контрольная задача и проверка повторной постановки (`v14_6b_prepare_smoke.py`)
1. API включён, **worker остановлен** (`docker ps` — нет `aegis-ml-worker`).
2. Под Admin `aegisadmin` через `:8080`: POST preparations для контрольного mapping → **201**, `kind = prepare`,
   `status = queued`.
3. Задача **остаётся `queued`**: повторное чтение через 10 с — `queued`, `attempt = 0`.
4. Повторный POST для того же mapping → **409** `ml.prep_job.active_exists`.
5. Только после этого: `compose --profile worker up -d ml-worker`. Проверить:
   - самопроверка сети прошла (нет exit 3);
   - ключ split прочитан, ID совпал (нет exit 4);
   - в журнале цикл `reap` + `claim`.
6. Ожидание до 600 с. Итог `succeeded`, иначе `failed` с кодом из закрытого списка:
   - `rows_read = row_count = 384`, `train + validation + test + excluded = rows_read`;
   - **split 288 / 48 / 48**, `groups.total = 16`, `group_overlap = 0`;
   - `config.split_key_id` совпадает с `AEGIS_ML_SPLIT_KEY_ID`;
   - аудит `enqueue`, `claim`, `complete` без значений датасета;
   - `ml_training_run = 0`, `training_enabled = false`, `synthetic_only = true`.
7. После задачи:
   - файл в quarantine не изменился (sha256 до и после);
   - фактическое потребление памяти worker < 512 MiB (`docker stats`), без OOM.

### 6.3 Критерии немедленной деактивации
- Любой `checksum_drift.*` на неизменённых данных; `internal_error` дважды подряд.
- `lease_expired` без явной причины (OOM, рестарт).
- Split контрольной задачи ≠ 288 / 48 / 48 при `succeeded`.
- Любое появление строк в `ml_training_run`.
- Значения датасета в логах или аудите.
- Worker смог открыть внешнее соединение.

### 6.4 Деактивация (`v14_6b_worker_activate.sh --disable`)

Reaper вызывается только worker-ом (каждый цикл) или явно. **После остановки worker сам он не выполнится**,
поэтому сценарий вызывает его явно.

1. **Флаг API → `false`**: пересоздать только `api`. Новые задачи → 403 `ml.worker.disabled`.
   Worker продолжает работать, чтобы штатно завершить текущую задачу.
2. **Проверка running-задач:** `SELECT count(*) FROM ml_training_prep_job WHERE status = 'running'`.
   Задачи `queued` остаются в очереди: worker продолжает их брать, пока работает.
   Если их нужно снять, это делает Admin отменой через UI `:8080`.
3. **Штатное ожидание до 600 с** (лимит задачи): опрос каждые 10 с, пока `running > 0`.
4. **Аварийная остановка worker:** если через 600 с `running > 0` или сработал критерий §6.3 —
   `compose --profile worker stop -t 30 ml-worker` (при зависании — `kill`). Иначе worker останавливается штатно.
5. **Явный reaper после окончания lease:** дождаться `max(lease_expires_at)` running-задач (не больше lease 120 с
   после последнего heartbeat), затем `SELECT ml_prep_job_reap()` от имени `aegis_app`.
   Задача уходит в `queued` (если остались попытки) или `failed` с `lease_expired`.
6. **Проверка `running = 0`.** Если не 0 — повторить шаг 5 после истечения lease. Без `running = 0` шаг 7 не выполняется.
7. **`ALTER ROLE aegis_worker NOLOGIN`.**
8. Итог: `running = 0`, worker остановлен, роль `NOLOGIN`, флаг `false`, `ml_training_run = 0`.
   Задачи и аудит остаются для расследования; удаление строк запрещено триггером.

---

## 7. C5 — эксплуатация и отчёт

- Журнал worker: только идентификаторы задач, статусы и коды. Ротация через драйвер `local` Docker (20m × 5).
- Наблюдение: статусы и коды отказа (агрегатный SQL), число попыток, длительность от `started_at` до `finished_at`,
  пиковая память worker.
- `restart: on-failure:5`: повторяющийся exit 3 или 4 остановит контейнер, а не зациклит его.
- **Отчёт PL — только после выполнения обоих условий (D6):**
  1. минимум **5 успешных** (`succeeded`) prepare-задач;
  2. минимум **7 календарных дней** наблюдения с момента активации C4.

  Если одно условие выполнено раньше другого, наблюдение продолжается. Критерии §6.3 действуют весь период.
- Содержание отчёта: число задач по статусам и кодам; сводка split (без значений групп); пиковая память и
  длительность; инциденты и деактивации; подтверждение `ml_training_run = 0`.

---

## 8. Риски

| # | Риск | Мера |
|---|---|---|
| R1 | Активация без SELinux оставит worker в `spc_t` | C2 обязателен до C4 (D2) |
| R2 | `:Z` у API закроет quarantine для worker после C2 | C0.6: общая метка `:z` |
| R3 | Смена `ml_split_key` меняет разбиение незаметно | C0.7 обязателен (D4): `split_key_id` в `config`, несовпадение → `checksum_drift.config`, ротация только без активных задач |
| R4 | Флаг включён только у worker — задачи не ставятся | C0.8: один параметр для API и worker |
| R5 | Неравные или мелкие группы → `split.min_rows` | агрегатная предпроверка §5.3; для контрольного mapping ожидается 16 × 24 → 288/48/48 |
| R6 | OOM kill → `lease_expired` и до 3 повторов | лимит 512 MiB с запасом ×2.9 (benchmark); критерий остановки §6.3 |
| R7 | Откат C1 оставляет 0012 в БД | C0.3: совместимость 0.15.1 с 0012 в CI |
| R8 | Нет TLS: Admin-сессии идут по LAN открытым текстом | D3: активация только через `:8080` из доверенной LAN; TLS — отдельный этап |
| R9 | Docker-порты могут обходить firewalld (T4) | worker портов не публикует; общий вопрос — этап TLS |
| R10 | Остановленный worker не освобождает lease сам | §6.4: явный `ml_prep_job_reap()` после окончания lease и проверка `running = 0` |
