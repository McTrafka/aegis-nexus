# V14.6b Stage 2A — отчёт: инвентаризация, SELinux, TLS, benchmark, дизайн

Статус: **для Project Lead Review.** Только read-only инвентаризация, синтетический benchmark и дизайн.
Runtime, Docker, SELinux, compose, firewall, миграции и API не изменялись. Обучения не было, `ml_training_run = 0`.

Источник данных — `benchmarks/v14_6b/server_inventory.sh`, запуск на сервере 2026-11-16 в 15:07 (+05). Вывод не содержит секретов, переменных окружения с паролями и строк датасетов.

Связанные документы: `BENCHMARK.md`, `V14_6B_DESIGN.md`, `TEST_PLAN.md`.

---

## 1. Ресурсы VM

| Ресурс | Значение |
|---|---|
| ОС / ядро | AlmaLinux 9.8, 5.14.0-687.61.1.el9_8 |
| Гипервизор | KVM, полная виртуализация |
| CPU | 6 vCPU (6 ядер, 1 поток на ядро, 1 сокет), Intel Core i5-11600K @ 3.90 GHz; L2 3 MiB, L3 72 MiB, 1 NUMA-узел |
| Наборы инструкций | sse4_2, avx, avx2, fma, aes; **avx512 нет** |
| RAM | 7 684 MiB всего, 6 934 MiB доступно (в момент замера) |
| Swap | 7.9 GiB раздел LVM, занято 0; `vm.swappiness=60`, `overcommit_memory=0` |
| Диск | `/` xfs 192 GiB, занято 9.0 GiB (5 %), свободно 183 GiB; `/var/lib/docker` и `/var/backups` на том же томе |
| cgroup | v2 (`cgroup2fs`), Docker 29.9.2, драйвер `systemd`, runc, overlayfs, логи `local` (20m × 5, сжатие), `live-restore` |
| PostgreSQL | база 13 MB, каталог данных 68 MiB; крупнейшая таблица — `audit_event` (272 kB) |
| Quarantine | 740 KiB, 8 файлов |
| Backups | 33 MiB (`/var/backups/aegis-nexus`) |
| Docker | образы 1 GB (72.6 MB можно освободить), **build cache 4.35 GB (3.78 GB можно освободить)** |

## 2. Лимиты контейнеров и текущая загрузка

| Контейнер | CPU-лимит | Memory / +swap | PIDs | Корневая ФС | Пользователь | Capabilities | Загрузка сейчас (CPU / RAM / PIDs) |
|---|---|---|---|---|---|---|---|
| aegis-postgres | 1.5 | 1.5 GiB / **3 GiB** | 200 | **rw** | entrypoint стартует от root, но **все процессы работают как uid/gid 70 (postgres)**, см. §2.1 | не сброшены в compose; у процессов CapEff = 0 | 0.13 % / 96 MiB / 11 |
| aegis-api | 1.0 | 512 MiB / **1 GiB** | 150 | ro | 10001 | drop ALL | 0.74 % / 110 MiB / 7 |
| aegis-frontend | 0.5 | 128 MiB / **256 MiB** | 100 | ro | 101 | drop ALL | 0.06 % / 13 MiB / 8 |
| **Сумма** | **3.0 из 6** | **2.17 GiB из 7.5** | | | | | **~1 % / 219 MiB** |

- Load average 1.41 / 0.74 / 0.57 через 34 минуты после загрузки: пик в момент запуска backup и restore verify.
- У всех контейнеров `memswap` = 2 × `mem`: каждый может дополнительно уйти в swap на свой лимит памяти.

### 2.1 PostgreSQL — фактические идентичности процессов (read-only проверка 2026-11-16, 15:20)

| Проверка | Результат |
|---|---|
| `Config.User` | пустой: образ стартует entrypoint от root |
| PID 1 в контейнере | `postgres`, **Uid/Gid 70/70** (все 4 значения), Groups 70: entrypoint после подготовки каталога заменяет себя процессом postgres |
| Все процессы (11): postmaster, checkpointer, bgwriter, walwriter, autovacuum, logical replication, 5 сессий `aegis_app` | **uid/gid 70** у каждого |
| Capabilities процессов | CapEff = CapPrm = CapInh = CapAmb = **0**; CapBnd = `0xa80425fb` (14 стандартных capabilities Docker: chown, dac_override, fowner, fsetid, kill, setgid, setuid, setpcap, net_bind_service, net_raw, sys_chroot, mknod, audit_write, setfcap) |
| `NoNewPrivs` / Seccomp | 1 / 2 (фильтр) |
| Корневая ФС | overlay **rw** (`ReadonlyRootfs=false`) |
| Доступные на запись точки монтирования | `/var/lib/postgresql/data` (bind, xfs), `/dev/shm` tmpfs 256 MiB, `/dev` tmpfs, служебные bind'ы Docker (`/etc/hosts`, `/etc/hostname`, `/etc/resolv.conf`); `/var/run/postgresql` — на rw overlay |
| Владельцы | `/var/lib/postgresql/data` — postgres:root 700; `/var/run/postgresql` — postgres:postgres 3775 |

Вывод: entrypoint (root) и рабочие процессы (postgres, uid 70) — это разные стадии. Сервер БД работает **не** как root, эффективных capabilities у него нет. Остаются rw корневая ФС и стандартный bounding set. Это отдельная задача hardening (SE5), а не текущая уязвимость уровня «postgres работает от root».

### Рекомендованные лимиты worker (V14.6b)

| Параметр | Рекомендация | Обоснование |
|---|---|---|
| `cpus` | **1.0** | конвейер однопоточный (утилизация 0.93–1.0); 6 vCPU — после добавления worker сумма лимитов 4.0 |
| `mem_limit` | **512m** | **на сервере** пик 153 MiB (конвейер, 50 000 строк) + ~25 MiB байтов файла — запас ×2.9; для утверждённого датасета (384 строки) — 25 MiB |
| `memswap_limit` | **512m** (= mem) | без swap: OOM должен срабатывать быстро и давать понятный `failed` |
| `pids_limit` | 64 | один процесс |
| tmpfs `/tmp` | 64m | промежуточных файлов нет |
| Строк на задачу / время | 50 000 / 600 с | граница проверенного диапазона |

После добавления worker сумма лимитов памяти — 2.67 GiB из 7.5 GiB: запас ~4.8 GiB на ОС, page cache и backup/restore.

**Лимиты подтверждены серверным benchmark** (`BENCHMARK.md` §2a): 50 000 строк — 7.0 с wall и 153 MiB в контейнере с 1 CPU и 512 MiB без swap, без сети. Таймаут 600 с даёт запас около ×65. На сервере конвейер медленнее песочницы в 1.9–3.2 раза: CPU-время ≈ wall, троттлинга нет; вероятная причина — накладные расходы виртуализации.

## 3. SELinux — gap analysis

### Факты

| Проверка | Результат |
|---|---|
| `getenforce` | **Enforcing** (policy targeted, MLS включён) |
| Docker `SecurityOptions` | `seccomp` (builtin), `cgroupns` — **`selinux` отсутствует** |
| dockerd | `ExecStart=/usr/bin/dockerd -H fd:// …` без `--selinux-enabled`; в `daemon.json` нет `"selinux-enabled"` |
| `ProcessLabel` / `MountLabel` контейнеров | **пустые** у всех трёх |
| Фактический домен процессов | **`system_u:system_r:spc_t:s0`** — nginx (7), postgres (11), uvicorn (1) |

### Контексты bind-mount

| Источник | Контекст на хосте | Режим монтирования | Комментарий |
|---|---|---|---|
| `/var/lib/aegis-nexus/postgres/data` | `postgresql_db_t` | `rw,Z` | `:Z` не применяется: SELinux в Docker выключен |
| `/var/lib/aegis-nexus/ml-quarantine` | `var_lib_t` | `rw,Z` | то же |
| `/opt/aegis-nexus/import` | `usr_t` | `rw,Z` | то же |
| `/opt/aegis-nexus/secrets/*` (3 файла) | `usr_t` | ro, без метки | — |

### Анализ разрывов

| # | Разрыв | Риск | Предложение — не выполнять без отдельного решения |
|---|---|---|---|
| SE1 | Контейнеры работают как `spc_t` (super-privileged container): SELinux их **не ограничивает**, хотя хост в Enforcing | При побеге из контейнера процесс получает домен без MAC-ограничений; защита держится только на seccomp, `cap_drop`, non-root и `no-new-privileges` | Включить `"selinux-enabled": true` в `daemon.json` — сначала на стенде или в окне обслуживания: контейнеры получат `container_t` с MCS-категориями |
| SE2 | Метки `:Z` записаны в compose, но не действуют | После включения SE1 Docker **перемаркирует** каталоги в `container_file_t` с уникальной категорией. Каталог `postgres/data` потеряет `postgresql_db_t` — на хосте это не используется, но перемаркировка необратима без `restorecon` | Перед включением: backup + restore verify; зафиксировать текущие контексты (`ls -Z`); выполнить пробный перезапуск на копии |
| SE3 | Quarantine `:Z` (приватная метка) у API; будущий worker тоже должен его читать | `:Z` даёт метку одного контейнера, второй контейнер получит отказ в доступе | Для quarantine — `:z` (общая метка): у API `rw`, у worker `ro` |
| SE4 | Секреты `usr_t` монтируются без метки | После включения SE1 `container_t` может не прочитать `usr_t` — зависит от политики | На стенде проверить чтение; при отказе — `:z` на файлах секретов или перенос в `/var/lib/aegis-nexus/secrets` с `container_file_t` |
| SE5 | У postgres корневая ФС rw (overlay) и стандартный bounding set capabilities (14). Фактически процессы работают как uid 70 с CapEff = 0, `NoNewPrivs = 1` и seccomp (§2.1) | Профиль шире, чем у api и frontend; риск — в основном запись в корневую ФС и права entrypoint | **Отдельная задача hardening PostgreSQL** с тестами init (пустой каталог), restart, upgrade образа и restore. Явный `user` **не** рекомендуется до проверки совместимости с entrypoint официального образа: entrypoint стартует от root, чтобы выставить владельца каталога данных и перейти на postgres. Кандидаты для проверки: `cap_drop ALL` + минимальный `cap_add` для entrypoint, `read_only` + tmpfs `/var/run/postgresql` и `/tmp` |
| SE6 | Включение SELinux требует перезапуска dockerd | Сейчас `live-restore` = true, но смена режима SELinux применяется только к новым контейнерам — нужно пересоздание | Окно обслуживания: backup → смена `daemon.json` → `systemctl restart docker` → `compose up -d --force-recreate` → smoke → restore verify |

**Рекомендация:** включать SELinux для Docker **до** деплоя worker V14.6b, иначе worker тоже будет работать как `spc_t`. Шаги SE1–SE4 — отдельный план с откатом и разрешением Project Lead.

## 4. TLS — gap analysis

### Факты

| Проверка | Результат |
|---|---|
| Точки входа | `http://192.168.1.192:8080` (nginx frontend → proxy `/api/` → `api:8000`) и **`http://192.168.1.192:8000` (API напрямую)** |
| HTTPS | нет: `https://192.168.1.192/` недоступен, curl вернул 000 |
| Cookie | `AEGIS_COOKIE_SECURE=false`; SameSite=`strict` и httponly заданы в коде (`routers/authentication.py`); TTL сессии 480 мин |
| HSTS | нет — без TLS это ожидаемо |
| Заголовки на :8080 | CSP без inline, `X-Frame-Options DENY`, `nosniff`, `Referrer-Policy same-origin`, `Permissions-Policy`, `COOP same-origin`; `server_tokens off` (`Server: nginx` без версии) |
| Заголовки на :8000 | собственный набор API: CSP, DENY, `no-referrer`, `no-store` |
| nginx | 1.27.5; `X-Forwarded-Proto $scheme`; `client_max_body_size 50m` |
| firewalld (зона public) | сервисы ssh, **cockpit**, dhcpv6-client; rich rules разрешают TCP 8000 и 8080 только из 192.168.1.0/24 |
| Открытые порты (`ss -lntp`) | см. таблицу ниже (повторный read-only прогон 2026-11-16, 15:20) |

### Открытые TCP-порты (`ss -lntp`, `ip -br addr`, `docker ps`)

| Адрес | Порт | Процесс | Интерфейс | Нужен AEGIS? |
|---|---|---|---|---|
| 0.0.0.0, [::] | 22 | `sshd` (pid 884) | все: enp0s3 (192.168.1.192/24) и lo | нет — администрирование хоста; оставить, ограничение источников — вне AEGIS |
| 192.168.1.192 | 8080 | `docker-proxy` → `aegis-frontend:8080` | enp0s3 (LAN) | **да** — единственная пользовательская точка входа; при TLS (вариант A) — 8443 + редирект |
| 192.168.1.192 | 8000 | `docker-proxy` → `aegis-api:8000` | enp0s3 (LAN) | **нет** для пользователей — прямой обход nginx; по решению PL снять публикацию в этапе TLS. Используется `aegis_backup.sh` для SHA-256 OpenAPI — заменить на запрос через :8080 или изнутри контейнера |
| — | 5432 | `aegis-postgres` | только сети Docker (`5432/tcp` не опубликован) | да, внутренний; на хосте не слушает |

- Cockpit разрешён в зоне public firewalld, но **не слушает** — сокет не активен.
- `docker0` — DOWN, не используется. Сети compose — мосты `br-724dde837721` (172.19.0.0/16) и `br-94befe928d9d` (172.18.0.0/16).
- В firewall ничего не менялось.

### Анализ разрывов

| # | Разрыв | Риск |
|---|---|---|
| T1 | Нет TLS: логин, cookie сессии, CSRF-токен и все данные идут по LAN открытым текстом | Перехват сессии в локальной сети |
| T2 | `COOKIE_SECURE=false` | Cookie уйдёт и по HTTP; нужно true вместе с TLS |
| T3 | API опубликован в LAN напрямую на :8000, в обход nginx: два набора заголовков, две поверхности атаки | Обход единой точки входа; после включения TLS на nginx эта дыра останется |
| T4 | Опубликованные Docker-порты могут обходить firewalld: Docker сам управляет своими цепочками. Rich rules по 192.168.1.0/24 **не обязательно** реально ограничивают доступ | Порты 8000/8080 могут быть доступны шире, чем задумано (привязка к IP 192.168.1.192 ограничивает только интерфейс) |
| T5 | Cockpit открыт в зоне public | Лишняя панель управления в LAN (не AEGIS, но та же VM) |
| T6 | uvicorn запущен с `--proxy-headers`, но без `--forwarded-allow-ips`. По умолчанию доверяется только 127.0.0.1, поэтому `X-Forwarded-*` от nginx (адрес в сети `aegis-edge`) игнорируются, и API видит схему `http` и адрес nginx | Сейчас безопасно. Флаг `Secure` у cookie задаётся настройкой, а не схемой. При TLS: передавать `X-Forwarded-Proto https` из nginx и разрешить только адрес nginx; клиенту напрямую (:8000) не доверять |

### Варианты TLS termination — не включать без решения

| Вариант | Описание | Плюсы | Минусы |
|---|---|---|---|
| **A (рекомендуется)** | TLS в существующем `aegis-frontend` nginx: `listen 8443 ssl`; HTTP 8080 → 301 на 8443; сертификат от внутреннего CA организации или собственного CA с распространением на клиентов LAN; ключ — Docker secret `ro`; HSTS (сначала короткий max-age); `AEGIS_COOKIE_SECURE=true`; **снять публикацию :8000** (API только в сети `aegis-edge`) | Новых компонентов нет, единая точка входа, заголовки уже настроены | Нужен процесс выпуска и ротации сертификатов; ключ внутри контейнера nginx |
| B | Отдельный reverse proxy на хосте (nginx из AppStream, домен `httpd_t`) на 443, upstream — 127.0.0.1:8080 | Ключ вне контейнеров, SELinux для `httpd_t` уже готов | Ещё один сервис вне compose, отдельный жизненный цикл и обновления |
| C | Отдельный контейнер Caddy/nginx-TLS перед frontend | Автоматизация внутреннего CA (Caddy) | Новый образ и зависимость, ещё один контейнер для hardening |

Общие шаги для любого варианта:
1. Backup.
2. Выпустить сертификат (SAN: IP 192.168.1.192 и DNS-имя, если есть).
3. Включить TLS и редирект.
4. `COOKIE_SECURE=true`, затем пересоздать api.
5. Снять :8000 с хоста.
6. Обновить firewalld: 8443 из LAN; проверить, что Docker-порты реально ограничены (T4).
7. Smoke-тесты: вход, CSRF, загрузка файла, security headers, `Secure` у cookie.
8. Restore verify.

## 5. Benchmark (кратко; подробно — `BENCHMARK.md`)

| Строк | **Сервер**, чистый Python (1 CPU / 512 MiB, без сети): wall / CPU / peak RSS | Песочница, чистый Python: wall / peak RSS | Песочница, NumPy: wall / peak RSS | Пересечение групп | Повторы детерминированы |
|---:|---|---|---|---:|---|
| 384 | 0.078 с / 0.076 с / 25.2 MiB | 0.042 с / 18.6 MiB | 0.057 с / 36.6 MiB | 0 | да |
| 1 000 | 0.098 с / 0.098 с / 26.4 MiB | 0.053 с / 20.2 MiB | 0.060 с / 38.6 MiB | 0 | да |
| 10 000 | 1.347 с / 1.251 с / 48.6 MiB | 0.486 с / 44.1 MiB | 0.098 с / 67.5 MiB | 0 | да |
| 50 000 | 7.039 с / 7.014 с / 153.4 MiB | 2.221 с / 150.2 MiB | 0.268 с / 192.6 MiB | 0 | да |

На сервере учёт строк выполняется на всех размерах: сумма train/val/test = n, минимумы 200/40/40 соблюдены. Checksum предобработки и разбиения совпали с песочницей побайтово на всех размерах; checksum модели — на 384, 1 000 и 10 000 строк (на 50 000 — см. R5).

Отдельно:
- потоковый разбор CSV на 50 000 строк — 0.61 с и +1 MiB памяти; `DictReader` — 1.25 с и 476 MiB;
- многопоточный BLAS не ускоряет;
- checksum модели между Python и NumPy расходится на 50 000 строках (относительная разница 1.9·10⁻⁸) — внутри одной реализации совпадает.

**Решение по NumPy: не нужен.** Worker — на чистом Python, однопоточный. Новой зависимости в образе нет, нет и недетерминизма BLAS. Вернуться к вопросу — только если V14.6c потребует итеративных моделей или больше 200 000 строк (отдельный ADR).

## 6. Проект изменений API / DB V14.6b — сводка `V14_6B_DESIGN.md`

- V14.6b вводит **только задачу подготовки (`prepare`)**:
  - проверка цепочки checksum;
  - group split по `graph_instance_id` без пересечения групп;
  - предобработка, обученная только на train;
  - учёт всех строк;
  - результат — только агрегаты и checksum.
- Обучение, `ml_training_run`, inference и публикация не меняются: guard 0009 остаётся до V14.6c.
- **DB** (будущая аддитивная `0012`):
  - таблица `ml_training_prep_job` с lease, heartbeat и попытками, плюс неизменяемость терминальных строк;
  - роль `aegis_worker` без прямого DML: только `SECURITY DEFINER`-функции claim, heartbeat, complete, fail и представление входа;
  - `aegis_app` может только ставить задачу.
- **API** (аддитивный OpenAPI `0.16.0`):
  - `POST/GET …/dataset-versions/{id}/preparations`, `GET …/preparations/{job_id}`, `POST …/cancel`;
  - новое право `ml_external_prep:run`;
  - в capabilities — `worker`, `training_enabled` остаётся false;
  - флаг `AEGIS_ML_WORKER_ENABLED=false` по умолчанию.
- **Worker**:
  - тот же образ API, сеть только `aegis-internal`, без портов;
  - quarantine `:ro`, корневая ФС ro, `cap_drop ALL`, uid 10001;
  - лимиты 1 CPU / 512 MiB без swap;
  - fail-closed по закрытому списку кодов.

## 7. Тест-план — `TEST_PLAN.md`

Покрытие:
- unit: 10 проверок — split, предобработка, reader, учёт строк, детерминизм, отсутствие значений в результате;
- DB: 9 — права ролей, переходы статусов, `SKIP LOCKED`, lease, reaper, guard `ml_training_run`;
- integration: 5 — полный путь, расхождение checksum, kill/OOM, флаг выключен;
- security: 6;
- contract и compatibility: 4;
- производительность и release smoke.

## 8. Риски

| # | Риск | Влияние | Мера |
|---|---|---|---|
| R1 | Контейнеры работают как `spc_t` (SE1) | Нет MAC-изоляции; worker унаследует то же | Включить SELinux в Docker до деплоя V14.6b — отдельный план |
| R2 | Нет TLS, `COOKIE_SECURE=false`, API открыт на :8000 (T1–T3) | Перехват сессии в LAN, обход nginx | Вариант A §4 до любого использования с реальными пользователями |
| R3 | firewalld может не ограничивать Docker-порты (T4): порты 8000/8080 открывает `docker-proxy` на 192.168.1.192 | Доступ шире, чем задумано | Проверить с машины вне 192.168.1.0/24 и учесть в этапе TLS; firewall в Stage 2A не менялся |
| R4 | Малый датасет: 16 групп, по 2–3 графа в validation и test | Метрики V14.6c будут шумными (в синтетике на 384 строках test R² < 0 при RMSE 7.5) | В V14.6c — повторные group-разбиения или group-CV, отчёт с доверительными интервалами |
| R5 | Checksum модели не переносим между реализациями, а на 50 000 строк (alpha = 0.01, плохая обусловленность) — и между хостами при одной реализации | Ложные расхождения при смене реализации, образа или хоста | V14.6b (`prepare`) не затронут: checksum split и предобработки побайтово совпали на обеих машинах. Для V14.6c: образ (digest) и реализация входят в `config_checksum`; между хостами сравнивать метрики с допуском; рассмотреть alpha ≥ 0.1 |
| R6 | Разбор CSV через `DictReader` раздувает память ×20 | OOM в лимите 512 MiB на больших файлах | Только потоковый reader (дизайн §4.2), тест U6 |
| R7 | Ровно два допустимых approver | Если один недоступен, рассмотрение блокируется | Третий Admin (решение PL) |
| R8 | Build cache Docker 4.35 GB, из них 3.78 GB можно освободить | Пока не критично: диск 5 % | `docker builder prune` — только по отдельному разрешению |
| R9 | `memswap = 2 × mem` у всех контейнеров, swappiness 60 | При нагрузке контейнеры деградируют в swap вместо быстрого OOM | Для worker `memswap = mem`; для остальных — отдельное решение |
| R10 | Postgres: корневая ФС rw, bounding set по умолчанию (SE5); процессы при этом работают как uid 70 с CapEff = 0 | Профиль шире, чем у остальных контейнеров | Отдельная задача hardening PostgreSQL с тестами init, restart, upgrade и restore; явный `user` — только после проверки совместимости с entrypoint |
| R11 | Ложное срабатывание `leakage.name` и опасное предложение mapping в UI (#39, #40) | Ошибка оператора в будущих mapping | Исправить до появления следующих датасетов |

## 9. Graphify

Не применялся: в среде разработки он не установлен, а установка пакетов отключена. Связи mapping ↔ политика ↔ `ml_training_run` ↔ RBAC и устройство validation jobs (claim/lease) проверены вручную по коду и миграциям 0005, 0006, 0009.
