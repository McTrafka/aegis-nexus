# Changelog

## 0.7.0-working — Workspace Stage 2: «Новый запуск моделирования → понятный результат» (контракт без изменений; установка: `install_frontend_0_7_0.sh`)

- Рабочая панель: `/workspace/simulations/new` — пошаговый мастер запуска (модель → сценарий → параметры →
  меры защиты → проверка) и `/workspace/simulations/:runId` — понятное состояние и результат запуска.
- Общие правила совместимости входов и тела `POST /simulation-runs` — `src/lib/simulationLaunch.ts`
  (повторяют backend `create_run`); используются и мастером, и технической формой консоли.
- Обзор: «Новый запуск» ведёт в мастер Рабочей панели; технические ссылки по-прежнему «Открыть в консоли».
- Backend, OpenAPI, БД, миграции, права и worker не менялись.
- Версия 0.7.0-working (minor: новый пользовательский сценарий); образ `aegis-nexus-frontend:0.7.0-working`.
  Установка только frontend поверх 0.6.1 (установленный baseline `61ad353d`) — `install_frontend_0_7_0.sh`
  (`README_RELEASE_FRONTEND_0_7_0.md`); API 0.16.2-working, OpenAPI 0.16.0-working, БД и worker не меняются;
  образ `0.6.1-working` сохраняется для отката.

## 0.6.1-working — hotfix после приёмки 0.6.0 (контракт без изменений; установка: `install_frontend_0_6_1.sh`)

- Статус сервера: официальный ответ `/api/v1/health/ready` `{status: ready, database: available}` теперь
  даёт «Сервер: доступен». Успешной считается только эта пара; 401 — предупреждение о сессии, 503 и сетевые
  ошибки — «недоступен», любые другие значения — «требует внимания».
- Настройки → Система: убрано ложное «Обновите frontend». Версия замороженного API-контракта
  (`/api/v1/api-contract`, `1.0 · frozen`) и версия OpenAPI сборки frontend (`0.16.0-working`) — разные
  величины и показываются информационно; текущий API не отдаёт проверяемого сигнала несовместимости.
- e2e-моки системных эндпоинтов приведены к ответам реального backend (`available`, `1.0 · frozen`,
  API `0.16.2-working`).
- Версия 0.6.1-working; образ `aegis-nexus-frontend:0.6.1-working`. Установка только frontend поверх
  0.6.0 (baseline `45a3502e`) — `install_frontend_0_6_1.sh` (`README_RELEASE_FRONTEND_0_6_1.md`);
  API 0.16.2-working, OpenAPI, БД и worker не меняются; образ `0.6.0-working` сохраняется для отката.

## 0.6.0-working — Рабочая панель и Техническая консоль (контракт без изменений; установка: `install_frontend_0_6_0.sh`)

- Два контура в одном приложении: Рабочая панель (`/workspace`, обзор) и Техническая консоль (`/console/*`,
  существующие технические страницы). `/` → `/workspace`. Отдельные `WorkspaceLayout` и `ConsoleLayout`,
  независимые `WORKSPACE_NAV` и `CONSOLE_NAV`, общий RBAC-фильтр по `can(...)`.
- Переключатель контуров в обоих layout (клиентский переход, сессия и кэш сохраняются): «Рабочая панель»
  видна всегда; ссылка «Техническая консоль» — только при доступном разделе консоли; если пользователь без
  доступа уже в консоли, текущий контур показан без ссылки, а выход в Рабочую панель остаётся.
  Хлебные крошки: контур → раздел → подраздел.
- Главная консоли — каталог модулей по правам роли: инфраструктура и модели, моделирование, риски и
  реагирование, данные и ML, система.
- Старые адреса (`/infrastructure/*`, `/simulation/*`, `/risks/*`, `/settings`, `/models`, `/runs`, `/compare`,
  `/scenarios`, `/parameters`, `/controls`, `/ml`) перенаправляются в `/console/...` с ID, вложенным путём,
  query string и hash.
- Переходы обзора на технические страницы ведут в `/console/...` и подписаны «Открыть в консоли».
- Схема — `docs/ux/WORKSPACE_CONSOLE_ARCHITECTURE.md`.
- UX Readiness, этап 1 (PR #48): навигация с назначением разделов и фильтром по правам роли; Обзор только на
  подтверждённых серверных данных (KPI, «Требует внимания», рабочий путь из пяти шагов, риски по уровню,
  последние запуски), без блоков «нет в API» и расчётных индексов. Аудит — `docs/ux/UX_AUDIT_STAGE1.md`.
- Версия 0.6.0-working; образ `aegis-nexus-frontend:0.6.0-working`. Установка только frontend —
  `install_frontend_0_6_0.sh` (`README_RELEASE_FRONTEND_0_6_0.md`); API 0.16.2-working не меняется.

## 0.4.1-working — V14.6a.1 (контракт 0.15.1-working)

- Кнопка «Новая версия с другой target-колонкой» на версии датасета (profiled, review_required, approved,
  rejected): новая версия того же файла без повторной загрузки, target выбирается явно из профилированных
  колонок. Исходная версия не меняется; находки, provenance и одобрения новой версии оформляются заново.
- Предупреждение на версиях без target (policy.target_not_profiled); первичная проверка без target
  запускается только после явного подтверждения; повторная первичная проверка файла не предлагается.
- `POST /ml/external-datasets/versions/{version_id}/reprofiling-jobs` в клиенте, контракт-тест, e2e-тест.

## V14.6a — Feature mapping (контракт 0.15.0-working)

- Карточка «Feature mapping и допуск к обучению» на утверждённой версии внешнего датасета: допуск к обучению с кодами
  блокеров, версии mapping, редактор с предложенным черновиком (target из профиля; group/identifier по именам; *_ru и
  технические поля — ignored), правка черновика (PUT + If-Match), отправка (If-Match), approve/reject с обоснованием,
  привязанным к checksum mapping и снимку политики. Обучение на внешних данных не запускается.
- HTTP-клиент поддерживает PUT; contract-тесты всех семи операций /ml/external-training.

## Контракт 0.15.0-working — V14.6a (без изменений UI)

Обновлены только контракт и сгенерированные типы: `contract/openapi-0.15.0-working.json`,
`src/api/schema.d.ts`, `src/api/contractVersion.ts`, `contract/permissions.json` (новые пути
`/api/v1/ml/external-training/*` и права `ml_external_training:read`, `ml_external_mapping:*`).
Экраны для eligibility и mapping в этом этапе не реализуются.

## 0.4.0-working — 2026-11-10 — релиз V14

Контракт `0.14.0-working` (меняется только `info.version`; пути и схемы как в 0.13.0-working после V14.5).
nginx: `server_tokens off`, `Permissions-Policy`, `Cross-Origin-Opener-Policy`; для `/api/` один набор
заголовков безопасности без дублей (заголовки API скрываются, `Cache-Control: no-store` сохраняется).

## 0.4.0 — 2026-11-10 — V14.5: реестр и утверждение внешних датасетов

Контракт `0.13.0-working` после Backend V14.5 (PR #21); типы `src/api/schema.d.ts` совпадают с генератором.

- **Реестр загрузок** (`GET /ml/external-datasets/uploads`): файл, формат, размер, статус, дата, последняя версия,
  число блокеров политики, состояние approval; фильтр по статусу, порядок newest/oldest, размер страницы 20–200,
  пагинация `limit/offset`; параметры в адресе. Ручной ввод asset ID удалён — строка реестра открывает датасет.
- **Рассмотрение версии**: этап, контрольная сумма профиля и checksum заявки, policy blockers, история
  (отправка и голоса), первый и второй approver, ожидание второго независимого решения, итог rejected/approved.
- **Действия** submit for review / approve / reject — только при праве из `permissions.json`
  (`ml_external_dataset:validate` / `:approve`); перед каждым — confirm-диалог, для решений обязательное
  обоснование 10–2000 символов.
- **Self-approval** блокируется в UI с объяснением; повторный голос, смена checksum, завершённое рассмотрение и
  блокеры (для approve) тоже блокируют кнопку с причиной. Backend остаётся окончательным арбитром.
- Ошибки 403 / 404 / 409 / 412 / 428 / 422 и коды `ml.dataset.review.submit_forbidden`,
  `ml.dataset.review.duplicate_vote`, `ml.dataset.policy_violation` показываются с пояснением.
- Значения датасета, персональные данные, секреты и rationale не отображаются (API их не возвращает).
- External и synthetic разделены: страница внешних датасетов помечена `dataset_mode: external`, Synthetic ML
  остаётся отдельным блоком.
- **Ожидает Backend:** uploader в `ExternalDatasetAssetRead`, текст причины отклонения.
- Тесты: contract (list с query, submit без тела, history, decisions с отсечением лишних полей), unit lifecycle
  (`lib/datasetReview.test.ts`), Playwright smoke реестра и двухэтапного approval тремя пользователями,
  `npm run check:dist` — поиск фикстур `e2e/mockApi.ts` в production-сборке (заменяет grep в CI).

## 0.3.1 — 2026-11-08 — Risk & Response на контракте 0.13.0-working

- Подключены живые KPI риска: критические риски, открытые и просроченные меры, общее число рисков.
- Добавлен реестр с inherent/residual score, категориями, статусами и счётчиками мер.
- Добавлены строго типизированные методы risks, assessments, actions и dashboard.
- Контрактные тесты покрывают все десять новых операций V13.

## 0.3.0 — 2026-11-07 — интерфейс по ТЗ v2.0 на контракте 0.12.0-working

- Контракт: `contract/openapi-0.12.0-working.json` из V12 (схемы и операции совпадают с 0.11.1, меняется версия);
  типы перегенерированы, зависимости и `package-lock.json` не менялись (кроме поля `version`).
- Навигация ТЗ v2.0: Обзор, Инфраструктура, Стимуляция атак, Риски и реагирование, Настройки; подразделы;
  перенаправления со старых адресов.
- Новая визуальная система (п. 3.2–3.3): палитра, сетка 8 px, радиусы 12–16 px, области ≥ 40 px, KPI ≤ 4,
  одна основная кнопка на экран, иконки без внешних зависимостей.
- Новые страницы: Обзор компании, Инфраструктура (карта зависимостей, паспорт актива, «зависит от / влияет на»,
  последствия отказа), Стимуляция атак (сценарии, безопасный запуск, цепочка по шагам, последние запуски),
  Риски и реагирование (Synthetic ML), Настройки (состояние системы).
- Блоки ТЗ без API — пустые состояния `NotInApi` со списком недостающих сущностей; mock-данных нет.
- Исправлено: версия контракта импортировалась из `schema.d.ts` (в рантайме такого модуля нет) — теперь
  генерируется `src/api/contractVersion.ts`.
- e2e: подмена API вынесена в `e2e/mockApi.ts`, сценарий проходит четыре страницы; тест перенаправлений.

## 0.2.0 — 2026-11-04 — приведение к OpenAPI v11.1 (`0.11.1-working`)

База — исправленная заказчиком сборка `AEGIS_NEXUS_FRONTEND_FIXED_20261104` (без `keepPreviousData`,
с `package-lock.json`). Зависимости не менялись: `package-lock.json` совместим с `npm ci`
(изменено только поле `version`).

Соответствие пунктам разбора ошибок:

| # | Замечание | Исправление |
|---|---|---|
| 1 | Неверные маршруты | Все пути по контракту: `/health/ready`, `/models`, `/scenarios`, `/parameter-sets`, `/control-sets` и др. (`src/api/endpoints.ts`); contract-тест отклоняет любой путь вне OpenAPI |
| 2 | Payload inference | `{ "run_id" }` |
| 3 | Payload датасета | `{ "name", "max_runs" }` (4…1000) |
| 4 | Payload обучения | `{ "dataset_id", "name", "alpha" }`; выбор алгоритма убран |
| 5 | ML capabilities | читается `algorithm` (строка) |
| 6 | Payload запуска | `{ scenario_version_id, parameter_set_version_id, control_set_id?, master_seed, iterations? (≤5000), include_trace }`; baseline — без `control_set_id`; treated — только опубликованные Control Sets той же модели |
| 7 | Метод обновления модели | `PATCH /models/{id}` + `If-Match` |
| 8 | Создание модели | только `{ name, description }`; состав — отдельными запросами |
| 9 | Имена полей | типы сгенерированы из OpenAPI; `version_no`, `run_id`, `scenario_version_id`, `parameter_set_version_id`, `phase`, `progress_percent`, `iteration_count` используются напрямую; подписи «имя · vN» вместо UUID и «?» |
| 10 | Модель без состава | `GET …/components`, `GET …/dependencies` + редактор состава (POST/PATCH/DELETE с If-Match) |
| 11 | Статус API | только `/health/ready`; ошибки разделов — локально; 401 ≠ down |
| 12 | Общие ошибки | отдельные тексты для 401/403/404/405/409/422/5xx; correlation ID для 5xx виден сразу |

Также:
- генератор типов `scripts/openapi-to-ts.mjs` + `npm run gen:api`; тест актуальности `schema.d.ts`;
- `src/api/client.ts` — одна функция на операцию, `pickFields` против лишних полей, `USED_OPERATIONS`;
- `src/api/openapiValidator.ts` — валидатор запросов по OpenAPI (contract-тесты и e2e);
- экспорт результатов и сравнений — через `GET /simulation-runs/{id}/export` и `POST /simulation-comparisons/export`;
- сравнение — через `POST /simulation-comparisons`; paired-проверка по `RunRead`;
- каскад — из `GET /simulation-runs/{id}/cascade-trace`; утверждение публикации результата;
- пагинация `limit/offset` (≤200) для моделей и запусков;
- удалены невалидные по контракту фильтры `?status=` и метод `PUT`.
