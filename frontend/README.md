# AEGIS NEXUS — операторский frontend

**Версия:** 0.3.0 · **ТЗ:** «Aegis Nexus — техническое задание v2.0» (5 ноября 2026) ·
**Контракт:** AEGIS NEXUS API `0.13.0-working` (`contract/openapi-0.13.0-working.json`,
SHA-256 `a133cba2e65779d271396243510665fa0074d7d193d35f1cf2e0feb94bf57c49`)

## Интерфейс по ТЗ v2.0

Навигация: **Обзор · Инфраструктура · Стимуляция атак · Риски и реагирование · Настройки**. Визуальная система —
п. 3.2–3.3 ТЗ: Deep Ocean Ink `#041E2A`, поверхности `#082936`, Mineral Teal `#53E6C2`, Steel Blue `#8FC9E8`,
приглушённый янтарный, коралловый только для высокого риска и отказа; сетка 8 px, радиусы 12–16 px,
интерактивная область ≥ 40×40 px, не более четырёх KPI и одна основная кнопка на экран, статус всегда дублируется текстом.

| Страница | Работает на API 0.13.0 | Пустое состояние «нет в API» |
|---|---|---|
| Обзор | «Требуют решения»: запуски с ошибкой и модели на проверке (≤ 3, со ссылкой на объект) | индекс 0–100 и динамика, критические риски, инциденты, готовность, контур, сигналы, состояние защиты |
| Инфраструктура | активы = компоненты модели, KPI «всего/критические», карта зависимостей, паспорт, «зависит от / влияет на», последствия отказа, добавление актива в draft, реестр моделей | зоны, владелец, статус, уязвимости, дата проверки, меры защиты |
| Стимуляция атак | сценарии (опубликованные версии), безопасный запуск (parameter set, Control Set / Baseline, seed, итерации), цепочка по шагам из `cascade-trace`, последние запуски, результат, повторный запуск и сравнение, справочники | тип сценария и шаги, область, длительность, активы, подтверждение, % результата, пробелы защиты, этапы kill chain |
| Риски и реагирование | реестр рисков; Synthetic ML: датасеты, обучение, публикация, прогноз и risk band; **внешние датасеты (V14–V14.5)**: реестр загрузок с фильтром и пагинацией, карантин, проверка, находки, provenance, отправка на рассмотрение и двухэтапное утверждение | реестр рисков, ландшафт, варианты ответа, стимуляция рисков, план реагирования |
| Настройки | сеанс, роли, состояние API и БД, версии backend и контракта | компания, пользователи, интеграции, политика стимуляции, методика, уведомления и аудит |

Пустые состояния перечисляют, что нужно добавить в контракт; mock-данных в сборке нет. Старые адреса 0.2.0
(`/models`, `/runs`, `/compare`, `/ml` и др.) перенаправляются на новые.

Стек: React 19, TypeScript, Vite 6, React Router 7, TanStack Query 5, React Hook Form + Zod, Recharts,
Vitest, Playwright. Сборка — статика на том же origin, что и API.

## Команды

Проверка production-сборки на мок-данные: `npm run build && npm run check:dist`.

```bash
npm ci            # установка строго по package-lock.json
npm run test      # unit + contract-тесты (Vitest)
npm run build     # tsc -b + vite build → dist/
```

| Команда | Что делает |
|---|---|
| `npm run dev` | dev-сервер :5173, `/api` → `VITE_DEV_API_TARGET` |
| `npm run preview` | раздача `dist/` на :4173 с тем же прокси |
| `npm run typecheck` | только проверка типов |
| `npm run gen:api` | перегенерировать `src/api/schema.d.ts` из `contract/openapi-0.13.0-working.json` |
| `npm run e2e:install` / `npm run e2e` | Playwright smoke по чек-листу приёмки |

Деплой — без изменений: `docker build -t aegis-nexus-frontend:working .`, контейнер слушает 8080,
`AEGIS_API_UPSTREAM=http://aegis-api:8000`. Dockerfile (multi-stage, `npm ci` → `npm run test` →
`npm run build` → nginx-unprivileged) и `nginx.conf` (CSP без inline, проксирование `/api/`) приложены.

## Работа с контрактом (обязательный порядок)

1. **Единственный источник контрактов** — `contract/openapi-0.13.0-working.json`. Новый контракт кладётся рядом,
   путь меняется в `package.json` (`gen:api`) и в тестах.
2. **Типы генерируются** командой `npm run gen:api` (генератор `scripts/openapi-to-ts.mjs`, без внешних
   зависимостей; формат совместим с `openapi-typescript`: `components['schemas']['RunCreate']`).
   Версия контракта для рантайма пишется в `src/api/contractVersion.ts`. `src/api/types.ts` содержит только
   псевдонимы сгенерированных схем. Тест падает, если сгенерированные файлы не совпадают с контрактом.
3. **`any` для API-моделей запрещён.** Ответы, у которых в OpenAPI нет схемы (`result`, `cascade-trace`,
   `simulation-comparisons`, `ml-capabilities`, `publication/approve`), типизированы как
   `{ [key: string]: unknown }` и читаются только через нормализаторы в `src/lib/`.
4. **Неизвестные поля не отправляются.** Каждый метод клиента (`src/api/client.ts`) собирает тело через
   `pickFields(...)` по списку полей схемы.
5. **Contract-тест на каждый запрос** (`src/api/contract.test.ts`): точный метод, URL, payload, заголовки
   (`If-Match`, `Idempotency-Key`, `X-CSRF-Token`) + автоматическая валидация тела и query по OpenAPI
   (required, `extra=forbid`, типы, enum, min/max, длины, pattern, uuid). Отдельный тест требует, чтобы
   каждая операция из `USED_OPERATIONS` была покрыта.
6. Список используемых операций — `docs/API_ENDPOINTS.md` (42 из 61).

## Архитектура

```
contract/openapi-0.13.0-working.json   контракт (источник истины)
scripts/                      генератор типов
src/api/
  schema.d.ts                 АВТОГЕНЕРАЦИЯ из OpenAPI
  types.ts                    псевдонимы схем
  endpoints.ts                пути
  client.ts                   одна функция = одна операция; USED_OPERATIONS
  http.ts                     fetch: same-origin, CSRF, If-Match, Idempotency-Key, problem+json, 401
  openapiValidator.ts         валидатор запросов по OpenAPI (тесты и e2e)
  queries.ts                  хуки TanStack Query
  useLabels.ts                подписи «имя · vN» для id сценариев, parameter sets, control sets, моделей
src/lib/                      нормализация результата/каскада/сравнения, раскладка топологии, health, форматирование
src/pages/, src/components/   экраны и дизайн-система (Icon, Kpi, NotInApi, SubNav)
e2e/mockApi.ts                подмена API: каждый запрос и фикстура проверяются по OpenAPI
e2e/smoke.spec.ts             чек-лист приёмки по четырём страницам ТЗ v2.0
```

## Обработка ошибок

Состояние API определяется **только** `GET /api/v1/health/ready` (`status` + `database`). Ошибки отдельных
разделов показываются локально в разделе и на индикатор не влияют; 401 — «нет сессии», а не down.

| Статус | Поведение |
|---|---|
| 401 | очистка кэша → экран входа с `?next=` и «Сессия истекла» |
| 403 | «Недостаточно прав», без повтора |
| 404 | «Объект или маршрут не найден» + подсказка передать код и correlation ID |
| 405 | «Метод не поддерживается» — помечается как ошибка интеграции |
| 409 / 412 / 428 | конфликт состояния или ETag + «Обновить данные» |
| 422 | список ошибок по полям (`detail[].loc/msg` FastAPI) |
| 429 | учитывается `Retry-After` |
| 5xx | «Внутренняя ошибка сервера», correlation ID виден сразу и копируется |

В блоке «Технические сведения» — `status`, `code`, `type`, `correlation_id` с копированием. Stack trace,
HTML и traceback не показываются.

## Безопасность

Токены не хранятся в `localStorage`/`sessionStorage`; `credentials: "same-origin"`; `X-CSRF-Token` из cookie
`aegis_csrf`; нет `innerHTML`, `eval`, inline-скриптов, `console.*`; редирект после входа только на
внутренние пути; CSP в `nginx.conf`.

## RBAC

UI не держит собственную матрицу ролей. `contract/permissions.json` генерируется из backend командой
`python scripts/export_frontend_permissions.py` (корень репозитория): роли → права из `ROLE_PERMISSIONS`
и «METHOD /path» → права из `require_permission` каждого маршрута. Backend-тест
`test_frontend_permissions_sync` падает, если файл устарел, а frontend-тест сверяет список операций с OpenAPI.

Элементы UI проверяют право на ту операцию, которую вызовут: `can('POST /api/v1/simulation-runs')`.
Пустой список прав у операции означает, что backend проверяет доступ по объекту (например, draft/published),
поэтому UI показывает элемент и полагается на ответ сервера. Окончательная проверка — backend (403).

## Внешние датасеты и утверждение (V14.5)

`/console/risks/datasets` — только внешние данные (`dataset_mode: external`); Synthetic ML встроенных моделей — отдельный блок.
Реестр берёт параметры `status`, `sort`, `limit`, `offset` из контракта и хранит их в адресе. Версия проходит:
проверка → provenance → устранение блокеров → **отправка создателем** → **одобрение двумя разными Admin**
(или одно отклонение). Кнопки показываются по `can('METHOD /api/v1/…')` из `contract/permissions.json`;
логика доступности — `src/lib/datasetReview.ts` (self-approval, повторный голос, checksum, блокеры), окончательное
решение — за Backend. Uploader и причина отклонения в API отсутствуют — помечены «ожидает Backend».

## Открытые вопросы к контракту

1. **ETag для состава модели.** `POST/PATCH/DELETE …/components|dependencies` объявляют `If-Match`, но
   контракт не говорит, чей ETag ожидается. Frontend передаёт **ETag модели** (из `GET /models/{id}`) и
   перечитывает модель после каждого изменения. Если нужен ETag компонента/зависимости — нужно
   описать заголовок `ETag` в ответах `GET …/{component_id}` и `GET …/{dependency_id}`.
2. **Ответы без схемы:** `result`, `cascade-trace`, `simulation-comparisons`, `ml-capabilities`,
   `publication/approve` — `object` без полей. Нормализаторы ищут ключи: `impact_score`, `quantiles.p50/p90/p95`,
   `confidence_interval`, `components[]`, `business_services[]`, `samples`/`distribution`, `trace_event_count`,
   `warnings`, `assumptions`, `provenance`, `checksum`, `publication_status`; для сравнения —
   `baseline_impact_score`, `treated_impact_score`, `absolute_reduction`, `relative_reduction_percent`, `paired`.
   Нераспознанные скалярные поля ответа сравнения выводятся «как есть». Просьба описать схемы в OpenAPI —
   тогда нормализаторы заменятся типами.
3. **Нет фильтра по статусу** в `GET /models` и `GET /simulation-runs` — фильтр выполняется по загруженной
   странице (limit 200) с пагинацией `offset`.
4. **Нет GET-коллекции `protective-controls`** — раздел контролей показывает Control Sets.
5. Статус модели после submit — `validating` (enum контракта); в ТЗ был `submitted`.
6. `master_seed` допускает до 2^64−1, но JSON-число в браузере точно только до 2^53−1 — UI ограничивает ввод
   `Number.MAX_SAFE_INTEGER`.
7. В контракте описан только `422 HTTPValidationError`; `application/problem+json` для 401/403/404/409/5xx
   поддержан по ТЗ.
8. `parameter_set_version_id` берётся из `ParameterSetRead.id` (другого идентификатора версии в схеме нет);
   `scenario_version_id` — из `ScenarioVersionRead.version_id`.

## Реализовано / отложено

Реализовано: вход/выход, роли, Dashboard, health/ready, модели (список с пагинацией, draft, PATCH метаданных,
validate/submit/publish/archive/versions с If-Match), **состав модели: компоненты и зависимости (просмотр,
добавление, изменение, удаление)**, справочники сценариев/parameter sets/control sets, создание запуска по
`RunCreate`, статус/прогресс/отмена, результат + каскад из `cascade-trace`, **экспорт JSON/CSV через backend**,
утверждение публикации, **сравнение через `POST /simulation-comparisons` + серверный экспорт**, Synthetic ML
(capabilities, датасет `{name, max_runs}`, обучение `{dataset_id, name, alpha}`, publish, inference `{run_id}`).

Отложено: импорт (`/imports/*`), редакторы сценариев, parameter sets, protective controls и Control Sets
(POST-операции контракта), пагинация состава модели свыше 200 элементов, переключатель организации, поиск,
уведомления и новая модель ролей ТЗ v2.0 (нет в контракте).
