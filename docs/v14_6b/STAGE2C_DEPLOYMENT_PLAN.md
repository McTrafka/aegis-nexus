# V14.6b Stage 2C — план развёртывания и активации prepare worker

Статус: **PENDING REVIEW.** Это только план. Deploy, миграции на сервере, активация worker,
включение флага, изменения SELinux, TLS, firewall и порта 8000 по этому документу не выполнялись.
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

## 0. Принципы

1. **Разделить установку кода и активацию.** Сначала на сервер выкатывается 0.16.0 с выключенным worker.
   Активация — отдельный этап с отдельным разрешением.
2. **Каждый этап — отдельный gate.** Следующий этап начинается только после отчёта и решения Project Lead.
3. **Обучения нет ни на одном этапе.** Guard `ml_training_run` из 0009 не меняется, `training_enabled = false`,
   `synthetic_only` не меняется. Проверка `ml_training_run = 0` входит в каждый этап.
4. **Откат на каждом шаге.** Kill switch для активации — флаг `false` и остановка контейнера,
   без изменения данных.
5. **Без значений датасета.** Ни один скрипт, лог и отчёт не выводит строки датасета, значения групп и секреты.
   На сервере — только агрегатные read-only проверки.

## 1. Этапы и gates

| Этап | Что делается | Изменяет runtime | Gate (решение PL) |
|---|---|---|---|
| **C0** | Код для развёртывания: установщик, скрипты активации и smoke, правки compose — отдельные PR | нет | review и merge каждого PR |
| **C1** | Установка 0.16.0 / 0.5.0 + миграция 0012, **worker не создаётся**, флаг `false` | да: API, frontend, схема БД | разрешение на deploy C1 |
| **C2** | Включение поддержки SELinux в Docker (SE1–SE6) — отдельный план и окно обслуживания | да: dockerd, перемаркировка | отдельное решение PL (обязательное условие C4) |
| **C3** | Подготовка worker без активации: секреты, проверка изоляции, пробный запуск с флагом `false` | контейнер стартует и сразу завершается | разрешение на C3 |
| **C4** | Активация: LOGIN для роли, флаг `true` у API и worker, одна контрольная prepare-задача | да | разрешение на активацию |
| **C5** | Эксплуатация и наблюдение, критерии остановки | — | отчёт через N задач |

TLS (вариант A) и снятие публикации `:8000` — отдельный этап по решению PL. Он не блокирует C1–C4,
но cookie и токены по-прежнему идут по LAN открытым текстом.

---

## 2. C0 — код для развёртывания (отдельные PR, без deploy)

| # | Изменение | Зачем |
|---|---|---|
| C0.1 | `install_v14_6b.sh` + `README_RELEASE_V14_6B.md` по образцу `install_v14_6a1.sh` | preflight, backups, checkout по SHA, build, серверные тесты, миграция 0012 (пропуск, если уже зарегистрирована), deploy api/frontend, smoke, restore verify, автоматический откат runtime |
| C0.2 | `scripts/v14_6b_release_checks.sql` | агрегатные проверки после 0012: регистрация `0012`, роль `aegis_worker` с `NOLOGIN`, у роли **0 прав на таблицы и последовательности**, ровно 6 EXECUTE-функций, `ml_training_prep_job = 0`, `ml_training_run = 0`, неизменность утверждённых версий (как в 6a.1) |
| C0.3 | Тест совместимости отката: **образ API 0.15.1 на БД с 0012** (CI-job) | откат C1 оставляет 0012 в БД; нужно доказать, что 0.15.1 работает поверх неё |
| C0.4 | `scripts/v14_6b_worker_activate.sh` (`--check`, `--enable`, `--disable`) | идемпотентная активация и деактивация (§5, §6) без ручного SQL; пароль генерируется в файл и никуда не выводится |
| C0.5 | `scripts/v14_6b_prepare_smoke.py` | контрольная задача C4: постановка Admin-ом, ожидание терминального статуса, проверка агрегатов, `group_overlap = 0`, учёта строк, аудита без значений, `ml_training_run = 0` |
| C0.6 | `compose.worker.yaml` и `compose.backend.yaml`: quarantine `:z` (общая метка) — у API `rw`, у worker `ro` | после включения SELinux (C2) приватная `:Z` у API закроет файлы для worker (SE3) |
| C0.7 | `config` задачи: добавить отпечаток split key (HMAC-id ключа, не сам ключ) | сейчас смена `ml_split_key` молча меняет разбиение при тех же checksum mapping и config; с отпечатком смена ключа видна как `checksum_drift.config` |
| C0.8 | Флаг API и worker — через один `.env`-параметр (`AEGIS_ML_WORKER_ENABLED`) в обоих compose-файлах | постановка задачи проверяет флаг **в API**, а не в worker: без флага в API задачи не ставятся (403 `ml.worker.disabled`) |

C0.6–C0.8 — изменения кода, они идут с полным CI. C0.7 меняет `config_checksum` для новых задач.
Утверждённые mapping и их checksum это не затрагивает.

---

## 3. C1 — установка 0.16.0 с выключенным worker

### Предусловия
- Merge C0.1–C0.3. CI зелёный.
- Свежий backup и restore verify на текущей версии.
- Свободно ≥ 10 GiB на `/` (build cache 4.35 GiB можно освободить: `docker builder prune` — только с разрешения).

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
6. `compose up -d --no-deps api frontend` **только с `compose.yaml` + `compose.backend.yaml`**. `compose.worker.yaml` не подключается.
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

## 4. C2 — SELinux для Docker (обязательное условие активации)

Решение PL по Stage 2A: поддержка SELinux в Docker обязательна до deploy worker.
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

### Секреты (создаёт `v14_6b_worker_activate.sh --prepare`; значения не выводятся)
| Файл | Содержимое | Права |
|---|---|---|
| `secrets/worker_db_password` | случайные 32 байта (base64) | владелец — uid контейнера, `0400` |
| `secrets/ml_split_key` | случайные 32 байта (hex), **отличается** от `ml_fingerprint_key` | `0400`; ротация только когда нет активных задач (см. C0.7) |

### Проверки изоляции (до любой активации)
1. `docker compose -f compose.yaml -f compose.backend.yaml -f compose.worker.yaml --profile worker config`:
   - нет `ports`; сеть только `aegis-internal` (`internal: true`);
   - quarantine `:ro`; `read_only`; tmpfs `/tmp` 64m;
   - `cap_drop ALL`, `no-new-privileges`, `user 10001:10001`;
   - `cpus 1`, `mem 512m`, `memswap 512m`, `pids 64`.
2. Пробный запуск **с флагом `false`**: `compose --profile worker up ml-worker`. Ожидается:
   - выход с кодом 0 и строка «prepare worker is disabled»;
   - в журнале PostgreSQL нет подключений `aegis_worker`.
3. `docker inspect aegis-ml-worker` — фактические лимиты совпадают с п. 1; `ProcessLabel` — `container_t` (после C2).
4. Проверка отсутствия сети одноразовым контейнером того же образа в `aegis-internal`.
   TCP к `1.1.1.1:443` и `8.8.8.8:53` и DNS-резолв внешнего имени должны завершаться ошибкой.
5. Проверка `ro`: попытка записи в quarantine из одноразового контейнера с тем же монтированием → `Read-only file system`.

### Предпроверка утверждённого mapping (только метаданные, read-only)
Первая контрольная задача пойдёт на утверждённый mapping v2 датасета №2. Нужно заранее убедиться,
что V14.6b его поддерживает: иначе будет 409 `ml.prep_job.mapping_unsupported` или отказ `split.min_rows`.
- По `mapping_document` (метаданные, не строки):
  - `split.strategy = group`, ровно одна колонка `group` (ожидается `graph_instance_id`);
  - нет роли `time`, `dedup = none`, `outliers = none`;
  - типы признаков — numeric, categorical или boolean.
- Агрегат: число строк версии (384) и **число различных групп** — без вывода самих значений.
  При минимумах 200/40/40 и долях 70/15/15 разбиение может не пройти из-за мелких или крупных групп.
  Это не ошибка worker: тогда задача честно завершится `split.min_rows`.

### Откат C3
`compose --profile worker rm -sf ml-worker`; секреты удалить или оставить по решению PL.
Роль остаётся `NOLOGIN`.

---

## 6. C4 — активация (отдельное разрешение)

### Шаги (`v14_6b_worker_activate.sh --enable`)
1. Backup + снимок агрегатов: `ml_training_prep_job`, `ml_training_run`, утверждённые mapping.
2. `ALTER ROLE aegis_worker LOGIN PASSWORD '<из файла>' CONNECTION LIMIT 3`.
   Пароль передаётся через stdin в `psql`, в командную строку и лог не попадает.
3. `AEGIS_ML_WORKER_ENABLED=true` **для API** (пересоздать только `api`) и для worker.
4. `compose --profile worker up -d ml-worker`. Проверить:
   - самопроверка сети прошла (нет exit 3);
   - ключ split прочитан (нет exit 4);
   - в журнале цикл `reap` + `claim`.
5. Контрольная задача (`v14_6b_prepare_smoke.py`, под Admin `aegisadmin`):
   - POST preparations → 201, `kind = prepare`;
   - через ≤ 600 с статус `succeeded`, иначе `failed` с кодом из закрытого списка;
   - при `succeeded`: `rows_read = row_count = 384`, `train + validation + test + excluded = rows_read`,
     `group_overlap = 0`, все три части непусты;
   - аудит `enqueue`, `claim`, `complete` без значений датасета;
   - повторная постановка во время активной задачи → 409;
   - `ml_training_run = 0`, `training_enabled = false`, `synthetic_only = true`.
6. После задачи:
   - файл в quarantine не изменился (sha256 до и после);
   - фактическое потребление памяти worker < 512 MiB (`docker stats`), без OOM.

### Критерии остановки (немедленная деактивация)
- Любой `checksum_drift.*` на неизменённых данных; `internal_error` дважды подряд.
- `lease_expired` без явной причины (OOM, рестарт).
- Любое появление строк в `ml_training_run`.
- Значения датасета в логах или аудите.
- Worker смог открыть внешнее соединение.

### Деактивация (kill switch, `--disable`)
1. `AEGIS_ML_WORKER_ENABLED=false` у API (пересоздать `api`): новые задачи → 403.
2. `compose --profile worker stop ml-worker`. Незавершённая задача освободится через reaper после истечения lease (120 с).
3. `ALTER ROLE aegis_worker NOLOGIN`.
4. Задачи и аудит остаются для расследования. Строки не удаляются: удаление запрещено триггером.

---

## 7. C5 — эксплуатация

- Журнал worker: только идентификаторы задач, статусы и коды. Ротация через драйвер `local` Docker (20m × 5).
- Наблюдение: статусы и коды отказа задач (агрегатный SQL); число попыток; длительность от `started_at` до `finished_at`.
- `restart: on-failure:5`: повторяющийся exit 3 или 4 остановит контейнер, а не зациклит его.
- Отчёт PL после первых N задач (предлагается N = 5 или 2 недели): распределение статусов, коды, пиковая память.

---

## 8. Риски

| # | Риск | Мера |
|---|---|---|
| R1 | Активация без SELinux оставит worker в `spc_t` | C2 — обязательное условие C4 |
| R2 | `:Z` у API закроет quarantine для worker после C2 | C0.6: общая метка `:z` |
| R3 | Смена `ml_split_key` меняет разбиение незаметно | C0.7: отпечаток ключа в `config` |
| R4 | Флаг включён только у worker — задачи не ставятся | C0.8: один параметр для API и worker |
| R5 | Мелкие или крупные группы → `split.min_rows` на 384 строках | предпроверка агрегатов в C3; это корректный отказ, не дефект |
| R6 | OOM kill → `lease_expired` и до 3 повторов | лимит 512 MiB с запасом ×2.9 (benchmark); критерий остановки C4 |
| R7 | Откат C1 оставляет 0012 в БД | C0.3: совместимость 0.15.1 с 0012 в CI |
| R8 | Нет TLS: Admin-сессии, ставящие задачи, идут по LAN открытым текстом | отдельный этап TLS (вариант A) — желательно до C4 |
| R9 | Docker-порты могут обходить firewalld (T4) | worker портов не публикует; общий вопрос — этап TLS |

## 9. Вопросы к Project Lead

1. Порядок: подтвердить, что C2 (SELinux) обязателен **до** C4, а TLS — отдельно, не блокируя C4.
2. Делать ли C1 до C2 (установка кода без worker), или сначала C2, затем C1?
3. C0.7 (отпечаток split key в `config`) — включить в C0 или принять риск R3 с регламентом «не ротировать»?
4. Контрольный датасет для C4 — утверждённый mapping v2 датасета №2? Нужно разрешение на агрегатную
   предпроверку (число строк и число различных групп, без значений).
5. N задач и срок наблюдения для отчёта C5.
