# AEGIS NEXUS — чистая установка облачного демонстрационного стенда

Процедура для нового публичного сервера **Rocky Linux 9 x86_64**. Все шаги выполняет `install_cloud_demo.sh`.

> **Статус.** Стенд предназначен для пилота на **синтетических** данных. Релиз остаётся «НА РАССМОТРЕНИИ / не сертифицирован для промышленной эксплуатации». Обработчик подготовки данных (worker) и LLM-черновик выключены. Реальные датасеты, внешнее обучение и inference не используются.

## 1. Что устанавливается

| Компонент | Версия | Сеть | Порты наружу |
|---|---|---|---|
| PostgreSQL | `postgres:17-alpine` | `aegis-internal` (`internal: true`) | нет |
| API | `aegis-nexus-api:0.16.2-working` (сборка) | `aegis-internal` + `aegis-edge` | нет |
| Frontend | `aegis-nexus-frontend:0.9.0-working` (сборка) | `aegis-edge` | нет |
| Edge (TLS) | `nginx-unprivileged:1.27.5-alpine@sha256:65e3e85d…` | `aegis-edge` | **80, 443** |

- **Миграции:** `0001`–`0014`, строго по списку с проверкой sha256 каждого файла.
- **Compose:** только `compose.yaml` + `compose.backend.yaml` + `compose.cloud.yaml`. Файлы `compose.worker.yaml` и `compose.llm.yaml` не используются.
- **Снаружи доступны:** SSH 22, HTTP 80 (ACME и редирект), HTTPS 443.
- **Только внутри Docker:** API `:8000`, frontend `:8080`, PostgreSQL `:5432`.

## 2. Данные от владельца сервера

1. **Провайдер и сеть:** провайдер, регион, публичный IPv4 (`AEGIS_EXPECTED_PUBLIC_IP`); IPv6 — есть ли и нужен ли.
2. **Домен:** `AEGIS_PUBLIC_HOSTNAME` (строчными буквами) и запись `A` на этот IPv4. Запись `AAAA` — только если IPv6 будет обслуживаться.
3. **Сертификат:** e-mail для Let's Encrypt (`AEGIS_ACME_EMAIL`). Передаётся только на сервере, в Git не попадает.
4. **Сервер:** образ Rocky Linux 9 x86_64; не меньше 2 vCPU, 4 ГБ RAM и 40 ГБ SSD.
5. **SSH:** пользователь, публичный ключ оператора, по возможности — разрешённые IP для SSH.
6. **Фильтр провайдера (security group):** кто им управляет; разрешить только 22/80/443.
7. **Доступ к репозиторию:** read-only token или deploy key для клонирования (см. §4).
8. **Бэкапы:** куда хранить их вне сервера (процедура — PR 4).
9. **Администраторы:** название организации, часовой пояс, логины трёх администраторов. Пароли вводятся интерактивно и в чат не передаются.
10. **Пилот:** политика данных, состав пользователей, срок, дата удаления стенда, требования к стране размещения.

## 3. Подготовка хоста (оператор, один раз)

Установщик **проверяет** эти условия, но сам пакеты не ставит.

```bash
dnf -y install dnf-plugins-core epel-release git curl openssl python3 util-linux iproute chrony firewalld
dnf config-manager --add-repo https://download.docker.com/linux/rhel/docker-ce.repo
dnf -y install docker-ce docker-ce-cli containerd.io docker-compose-plugin container-selinux certbot
```

```bash
install -d -m 0755 /etc/docker
cat > /etc/docker/daemon.json <<'JSON'
{ "selinux-enabled": true, "live-restore": true, "log-driver": "json-file", "log-opts": { "max-size": "20m", "max-file": "5" } }
JSON
systemctl enable --now chronyd firewalld docker
```

- **Проверка:** `getenforce` → `Enforcing`; `docker info --format '{{.SecurityOptions}}'` содержит `name=selinux`; `docker compose version` ≥ 2.24.0.
- **Версии** Docker, Compose и certbot запишите в журнал приёмки.

## 4. Установщик с точного коммита

На рабочей станции с доступом к репозиторию:
```bash
git fetch origin
git show <RELEASE_SHA>:install_cloud_demo.sh > install_cloud_demo.sh
sha256sum install_cloud_demo.sh
scp install_cloud_demo.sh root@<server>:/root/
```
На сервере сверьте sha256.

Репозиторий закрытый. Для клонирования используйте read-only token, переданный через `GIT_ASKPASS`. Токен не должен попасть в аргументы и в историю shell:
```bash
install -d -m 0700 /root/.aegis-git
read -rs TOKEN && printf '%s' "$TOKEN" > /root/.aegis-git/token && unset TOKEN && chmod 0600 /root/.aegis-git/token
printf '#!/bin/sh\ncase "$1" in Username*) echo x-access-token;; *) cat /root/.aegis-git/token;; esac\n' > /root/.aegis-git/askpass
chmod 0700 /root/.aegis-git/askpass
export GIT_ASKPASS=/root/.aegis-git/askpass
```
После установки удалите токен (`/root/.aegis-git`). Повторному запуску и продолжению (`resume`) ни сеть для Git, ни токен не нужны.

## 5. Порядок установки

Общие параметры:
```bash
export AEGIS_RELEASE_COMMIT=<40-hex>
export AEGIS_PUBLIC_HOSTNAME=<fqdn>
export AEGIS_EXPECTED_PUBLIC_IP=<ipv4>
```

| Шаг | Команда | Изменяет систему |
|---|---|---|
| 1 | `bash install_cloud_demo.sh --preflight` | нет |
| 2 | `bash install_cloud_demo.sh --dry-run` — точный план: коммит, образы, 15 миграций по порядку, файлы, firewall, units | нет |
| 3 | `bash install_cloud_demo.sh` — установка, edge в режиме **bootstrap** (только ACME на :80) | да |
| 4 | Снаружи: DNS указывает на сервер, порт 80 доступен | нет |
| 5 | `AEGIS_ACME_EMAIL=<email> bash install_cloud_demo.sh --issue-certificate --acme-staging` — тест на staging | да |
| 6 | `AEGIS_ACME_EMAIL=<email> bash install_cloud_demo.sh --issue-certificate` — боевой сертификат. Staging-сертификат заменяется с `--force-renewal` | да |
| 7 | `bash install_cloud_demo.sh --verify` | нет |
| 8 | Создание администраторов (§7) | да |
| (опц.) | `bash install_cloud_demo.sh --harden-ssh` — sshd: только ключи, `reload` (сессии не рвутся). Drop-in ставится через временный файл и атомарный rename; прежний файл сохраняется. При ошибке `sshd -t`, reload или `sshd -T` прежнее состояние восстанавливается (каждая файловая операция проверяется), затем снова выполняются `sshd -t` и reload. Если прежний файл вернуть или новый удалить не удалось — **CRITICAL**, копия прежнего файла сохраняется. Уже установленный drop-in всё равно проверяется через `sshd -T` | да |

**Preflight** (только чтение) проверяет:
- запуск от root, x86_64, Rocky 9;
- SELinux Enforcing, Docker с SELinux, Compose ≥ 2.24.0;
- NTP; DNS: имя указывает только на ожидаемый IP;
- доступность Docker Hub, npm, PyPI и ACME;
- репозиторий — **только для свежей установки** (`fresh`): `GIT_TERMINAL_PROMPT=0 git ls-remote <repo> refs/heads/main` с настроенным `GIT_ASKPASS` — только чтение, учётные данные не выводятся. При `resume` и `installed` удалённый репозиторий и учётные данные не нужны: локальный checkout проверяется на месте (detached на RELEASE, RELEASE в локальном `origin/main`, нет лишних файлов, установщик совпадает с релизом);
- порты 80/443 свободны (или их держит aegis-edge);
- не меньше 20 ГиБ свободного места;
- наличие certbot и утилит; firewalld запущен; ровно один интерфейс с IPv4-маршрутом по умолчанию; нет IPv6; зона этого интерфейса безопасна (п. 11 ниже); sshd на порту 22;
- состояние установки (`fresh` / `resume` / `installed` / `conflict`);
- при существующем checkout — итоговый `docker compose config`: порты публикует только edge.

**Установка выполняет по порядку:**
1. **Блокировки и лог:** lock от параллельного запуска, `umask 077`; лог в `/var/log/aegis-nexus/cloud-install-<utc>/` (каталог 0700, файлы 0600).
2. **Checkout:** `git clone --no-checkout` и `checkout --detach <SHA>`. Коммит обязан быть в `origin/main`; проверяются sha256 миграций, версии образов и наличие deploy-файлов.
   - **Запускаемый установщик сверяется побайтно** с `install_cloud_demo.sh` в этом коммите; расхождение — остановка.
   - **Целостность checkout:** проверяются tracked, untracked и ignored файлы. Разрешены только `.env`, три файла секретов и содержимое `import/`. Любой другой файл (например, `frontend/.npmrc`, `backend/src/sitecustomize.py`, лишний compose-файл) останавливает и preflight, и установку.
3. **Секреты** в `/opt/aegis-nexus/secrets` создаются **один раз** через `openssl rand` с записью сразу в файл:
   - `postgres_admin_password` — 0600, root;
   - `app_db_password` и `ml_fingerprint_key` — 0400, uid 10001, пользователь API.
4. **`.env`** (0600): worker и LLM выключены, `AEGIS_EDGE_MODE=bootstrap`, `AEGIS_EDGE_HSTS_MAX_AGE=0`.
5. **Проверка конфигурации:** `docker compose config` — порты есть только у edge (80→8080, 443→8443); ровно 4 сервиса; ожидаемые образы и флаги.
6. **PostgreSQL** → healthy. Роль `aegis_app` создаётся, только если её нет; пароль передаётся через stdin. Существующая роль **никогда не изменяется**, но всегда проверяется:
   - атрибуты: только LOGIN — без SUPERUSER, CREATEDB, CREATEROLE, REPLICATION и BYPASSRLS;
   - нет членства ни в одной роли;
   - вход по TCP с паролем из `app_db_password`. Пароль передаётся через stdin во временный pgpass-файл внутри контейнера — не через argv, не через окружение Docker и не в логи.

   Любое отклонение — остановка с пояснением.
7. **Миграции** с `ON_ERROR_STOP=1`:
   - применяются только недостающие и только подряд;
   - `0002_ml_foundation` и `0003_risk_response` сами себя не регистрируют — их применение определяется по созданным таблицам;
   - после этого запускаются проверки `v14_6b1` / `v14_6b2` / `v14_6b` (worker — NOLOGIN).
8. **API и frontend:**
   - на свежей установке образы **всегда собираются** из проверенного checkout — существующим тегам установщик не доверяет. ID обоих образов и коммит атомарно записываются в `/var/lib/aegis-nexus/cloud-install/state`;
   - при повторном запуске сборка пропускается, только если записанные ID, текущие теги и образы запущенных контейнеров совпадают;
   - при расхождении — остановка: без пересборки, перетегирования и пересоздания.
9. **Edge:** bootstrap. С `--issue-certificate`: certbot `--webroot` и deploy hook (транзакционная пара `edge-tls/current`), затем режим https, HSTS остаётся 0.
10. **Продление:** `aegis-certbot-renew.timer` — дважды в сутки; `certbot renew` с тем же deploy hook.
11. **Firewall** управляет зоной **интерфейса IPv4-маршрута по умолчанию**, а не просто зоной по умолчанию:
    - **Определение зоны:** runtime- и permanent-зона интерфейса должны совпадать. Несколько интерфейсов с маршрутом по умолчанию — остановка.
    - **IPv6 пока не поддерживается:** глобальный IPv6-адрес или IPv6 default route — остановка. Решение по IPv6 принимается отдельно.
    - **Зона не должна ничего открывать сама:** target не ACCEPT; нет rich rules, source/forward ports, protocols и masquerade. Ни одна другая активная зона не привязана к sources.
    - **Итог:** в зоне остаются ровно `ssh http https`, без портов.
    - **Снимок и откат:** перед изменениями делается точная копия `/etc/firewalld` в `/var/lib/aegis-nexus/cloud-install/firewalld-before-<utc>`. Снимок восстанавливается, и снова выполняется reload, если:
      - не прошла любая операция;
      - не прошёл reload;
      - reload прошёл, но runtime-конфигурация зоны не совпала с ожидаемой (новая permanent-конфигурация не остаётся).

      Если и восстановление не удалось, выводится **CRITICAL** с командой ручного восстановления.
    - **Повторный запуск:** на установленном хосте любое расхождение только останавливает установщик.
12. **Verify** и **evidence:** `summary.txt`; лог проверяется на отсутствие значений секретов и приватных ключей.

## 6. Проверки после установки (`--verify`, только чтение)

- **Контейнеры:** 4 healthy, restarts 0; `aegis-ml-worker` и `aegis-ollama` отсутствуют.
- **Порты:** публикует только `aegis-edge` (8080, 8443); TCP-слушатели снаружи — только 22, 80, 443.
- **БД:** миграции ровно `0001,0002,0002-ml-foundation,0003-risk-response,0004,…,0014`.
- **API изнутри контейнера:** `/api/v1/health/ready` = 200; версия `0.16.2-working`; digest OpenAPI совпадает с `frontend/contract/openapi-0.17.0-working.json`.
- **Флаги API:** `AEGIS_COOKIE_SECURE=true`, worker и LLM — `false`.
- **Через edge (https):**
  - `/`, `/workspace`, `/workspace/infrastructure`, `/console` = 200; `/api/v1/health/ready` = 200;
  - `/api/docs` и `/api/openapi.json` = 404;
  - http → https;
  - HSTS: при 0 заголовка нет;
  - TLS 1.2 принимается, TLS 1.1 отклоняется;
  - отдаваемый сертификат совпадает с `edge-tls/current/fullchain.pem` (по fingerprint).
- **Прочее:** timer enabled и active; firewall — ровно `ssh http https`.

**Только вручную** и по отдельному разрешению:
- внешний `nmap -Pn -p 1-65535 <ip>` с другой машины;
- браузерная приёмка: флаги cookie `Secure; HttpOnly; SameSite=Strict` после входа;
- `certbot renew --dry-run`;
- HSTS: сначала 300, затем 31536000 — правкой `.env` и `docker compose … up -d --no-build --force-recreate edge`.

## 7. Администраторы

```bash
docker exec -it aegis-api python -m aegis_nexus.cli.bootstrap_admin
docker exec -it aegis-api python -m aegis_nexus.cli.create_admin --actor <первый> --username <второй>
docker exec -it aegis-api python -m aegis_nexus.cli.create_admin --actor <первый> --username <третий>
```
Пароли вводятся интерактивно и не логируются. Три администратора нужны для двухэтапного утверждения.

## 8. Повторный запуск, ошибки и восстановление

- **Повторный запуск на корректной установке** ничего не меняет:
  - секреты, `.env`, units и firewall остаются прежними;
  - миграции не применяются повторно, образы не пересобираются, контейнеры не пересоздаются;
  - действующий сертификат не перевыпускается.
- **Расхождения — остановка без исправления.** Установщик **останавливается и ничего не «чинит»**, если:
  - commit отличается или checkout изменён;
  - в реестре миграций есть неизвестная или пропущенная запись;
  - `.env` расходится с ожидаемым;
  - unit-файл отличается от релизного;
  - в firewall лишний сервис;
  - у секрета неверный режим доступа;
  - секрет отсутствует при уже существующей БД.
- **При сбое:**
  - останавливаются только контейнеры, которые запустил этот прогон;
  - данные, секреты, образы и применённые миграции сохраняются (миграции только вперёд и не откатываются);
  - путь к диагностическому логу выводится на экран.

  После устранения причины просто запустите установщик снова: он продолжит с места остановки (`resume`).
- **Полное удаление неудачной первой установки** — только для пустого стенда без данных, вручную и сознательно:
  ```bash
  docker compose --project-directory /opt/aegis-nexus --env-file /opt/aegis-nexus/.env -f /opt/aegis-nexus/compose.yaml -f /opt/aegis-nexus/compose.backend.yaml -f /opt/aegis-nexus/compose.cloud.yaml down
  ```
  Затем каталоги `/opt/aegis-nexus` и `/var/lib/aegis-nexus` удаляются вручную, после проверки путей.
- **Бэкап с владельцами и ACL и проверка восстановления** — PR 4. До него стенд не используется для данных, которые нельзя потерять.

## 9. Ограничения, проверяемые только на чистом Rocky 9

- SELinux Enforcing с `selinux-enabled` в Docker: метки `:Z` и `:z` на каталогах данных, edge-tls и шаблонах edge; контекст `container_t` у процессов.
- Пакеты Docker CE, compose-plugin, container-selinux и certbot из EPEL на Rocky 9: точные версии.
- firewalld в зоне провайдера; поведение `dhcpv6-client` и `cockpit` после их удаления — особенно сеть IPv6 у провайдера.
- firewalld policies (firewalld ≥ 1.0, `--list-all-policies`) установщик не анализирует: на чистом Rocky 9 их нет, но после установки их нужно проверить вручную.
- IPv6 не поддерживается: на сервере не должно быть глобального IPv6-адреса и IPv6 default route, либо поддержку IPv6 нужно добавить отдельным решением.
- Реальный выпуск и продление Let's Encrypt (staging, затем боевой); работа systemd-таймера.
- sshd: порядок drop-in-файлов образа провайдера (`50-cloud-init.conf`) и итоговое `passwordauthentication no`.
- Публикация портов Docker по IPv6; внешний скан портов.
- Сборка образов на сервере: доступ к npm, PyPI и Docker Hub, лимиты Docker Hub.

CI проверяет установщик дважды: на подменённых командах (`backend/tests/test_install_cloud_demo.py`) и сквозным прогоном на временном runner'е с настоящими Docker, PostgreSQL 17 и edge (`deploy/cloud/ci/install-check.sh`). В CI подменяются только SELinux, firewalld, systemd, sshd, DNS и certbot: запросов к ACME нет, firewall и systemd хоста не меняются.
