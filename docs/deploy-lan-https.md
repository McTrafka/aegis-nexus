# HTTPS в локальной сети (стенд 192.168.1.192)

Применено 1 декабря 2026 года по итогам аудита. Вход в систему только через `https://aegis.lan`.
Прямые порты `:8080` (веб) и `:8000` (API) снаружи закрыты.

## Схема

- Набор compose-файлов: `compose.yaml` + `compose.backend.yaml` + `compose.cloud.yaml`.
  - Оверлей `compose.cloud.yaml` снимает опубликованные порты api и frontend.
  - Он включает `AEGIS_COOKIE_SECURE=true`.
  - Он добавляет контейнер `edge` на `192.168.1.192:80/443`.
- Режим edge: `AEGIS_EDGE_MODE=https`. certbot и ACME не используются. Каталог `acme-webroot` пустой, но должен существовать.
- Переменные в `.env`:

  ```
  AEGIS_PUBLIC_HOSTNAME=aegis.lan
  AEGIS_EDGE_MODE=https
  AEGIS_EDGE_BIND_IPV4=192.168.1.192
  AEGIS_EDGE_HSTS_MAX_AGE=0
  ```

  HSTS поднимать постепенно: сначала до 300, затем до 31536000. Для этого достаточно пересоздать только edge.
- Шаблон edge отклоняет TLS без имени сервера (`ssl_reject_handshake`). Поэтому `https://192.168.1.192` не работает, нужно открывать `https://aegis.lan`.
- Порты, опубликованные Docker, firewalld не фильтрует. Закрывать порты нужно в compose, а не в firewalld.

## Сертификаты

- **Локальный CA** (ECDSA P-256, срок 10 лет):
  - `nameConstraints` ограничивают его именем `aegis.lan` и адресом `192.168.1.192/32`;
  - ключ CA хранится вне ВМ, на компьютере администратора, плюс офлайн-копия;
  - на ВМ ключа CA нет.
- **Сертификат сервера** (ECDSA P-256, срок 397 дней):
  - SAN: `DNS:aegis.lan`, `IP:192.168.1.192`;
  - ключ создаётся на ВМ и не покидает её, наружу уходит только CSR.
- **Установка**: `deploy/cloud/certbot/deploy-hook.sh`. Сертификат кладётся в `/var/lib/aegis-nexus/edge-tls/versions/<id>/`, а ссылка `current` переключается на новую версию. Владелец uid 101, права на ключ 0400.

### Перевыпуск сертификата сервера (до истечения срока, первый раз до 2028-01-02)

1. На ВМ во временном каталоге с правами 0700 создать новый ключ и CSR.
2. Перенести CSR на компьютер с ключом CA, подписать с теми же SAN и `serverAuth`, срок 397 дней.
3. Вернуть сертификат на ВМ и установить через `deploy-hook.sh`.
4. Перезапустить edge, проверить сайт, удалить временный каталог.

## Клиенты

- **Имя `aegis.lan`.** Добавить DNS-запись на роутере или строку `192.168.1.192  aegis.lan` в файл hosts.
- **Доверие к CA на Windows** (только для текущего пользователя):

  ```
  certutil -user -addstore Root aegis-ca.crt
  ```

- **Firefox** использует своё хранилище сертификатов, туда CA импортируется отдельно.
- **curl на Windows** (schannel) требует проверки отзыва сертификата, а у локального CA точки отзыва нет. Поэтому для curl нужен флаг `--ssl-no-revoke`.

## Проверки после изменений

- `https://aegis.lan/` отвечает 200, браузер не показывает предупреждений.
- `http://aegis.lan/...` отвечает 301 на https, путь сохраняется.
- Порты `:8080` и `:8000` снаружи закрыты.
- `/api/docs` и `/api/openapi.json` отвечают 404.
- `/api/v1/health/ready` через edge отвечает `ready`.
- У cookie сессии стоит флаг `Secure`.
- Все контейнеры в состоянии healthy.

## Откат на HTTP без edge

Оверлей `compose.lan-hardening.yaml` оставляет API только на `127.0.0.1:8000`, а веб остаётся на `:8080`.

```
cp .env.bak-<дата> .env
docker compose --env-file .env -f compose.yaml -f compose.backend.yaml -f compose.lan-hardening.yaml up -d --no-build api frontend
docker stop aegis-edge
```

Для `up` всегда указывать `--no-build`: у api и frontend в compose есть секция `build:`, и без этого флага compose может молча пересобрать образы.
