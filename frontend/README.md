# AEGIS NEXUS — операторский frontend (спринт 1)

Отдельное SPA-приложение для работы с моделями инфраструктуры, запусками симуляций,
результатами Monte Carlo, сравнением Baseline/Treated и локальным Synthetic-only ML.

**Стек:** React 19, TypeScript, Vite 6, React Router 7, TanStack Query 5, React Hook Form + Zod, Recharts, Vitest, Playwright.
Сборка — статические файлы, работающие на том же origin, что и API.

## Быстрый старт

```bash
cp .env.example .env            # укажите адрес backend в VITE_DEV_API_TARGET
npm install
npm run dev                     # http://localhost:5173, /api проксируется на backend
```

| Команда | Что делает |
|---|---|
| `npm run dev` | dev-сервер с прокси `/api → VITE_DEV_API_TARGET` |
| `npm run build` | проверка типов (`tsc -b`) + production-сборка в `dist/` |
| `npm run preview` | раздача `dist/` на :4173 (с тем же прокси) |
| `npm run typecheck` | только проверка типов |
| `npm test` | unit-тесты (Vitest) |
| `npm run e2e:install` | однократно: установка Chromium для Playwright |
| `npm run e2e` | smoke-тест на production-сборке (API подменяется в тесте) |

### Docker

```bash
docker build -t aegis-nexus-frontend .
docker run -p 8080:8080 -e AEGIS_API_UPSTREAM=http://api:8000 aegis-nexus-frontend
```

Multi-stage: `deps → test + build → nginx-unprivileged`. Nginx раздаёт статику и проксирует `/api/`
на `AEGIS_API_UPSTREAM`, поэтому браузер видит один origin. Заголовки безопасности (CSP без
`unsafe-inline`, `frame-ancestors 'none'`, `nosniff`) заданы в `nginx.conf`.
Если статику раздаёт сам backend, скопируйте `dist/` в его static-каталог и перенесите CSP-заголовки.

### Переменные окружения

| Переменная | По умолчанию | Назначение |
|---|---|---|
| `VITE_DEV_API_TARGET` | `http://localhost:8000` | backend для `dev`/`preview` (в production не используется) |
| `VITE_API_BASE` | `/api/v1` | префикс API |
| `VITE_RUN_POLL_INTERVAL_MS` | `2000` | интервал опроса статуса запуска |
| `AEGIS_API_UPSTREAM` (Docker) | `http://api:8000` | upstream для nginx |

## Архитектура

```
src/
  api/
    http.ts        fetch-клиент: credentials same-origin, X-CSRF-Token из cookie aegis_csrf,
                   If-Match, Idempotency-Key, problem+json → ApiError, глобальный 401
    problem.ts     разбор application/problem+json, тексты по статусам, ошибки полей
    endpoints.ts   ВСЕ пути API в одном месте
    types.ts       доменные типы (по ТЗ; заменить на сгенерированные из OpenAPI)
    queries.ts     хуки TanStack Query: ключи, опрос запусков, мутации
  auth/            AuthProvider (/auth/me, login, logout), клиентский RBAC
  lib/             нормализация результата, сравнение, CSV, форматирование, скачивание
  components/      дизайн-система: таблицы с состояниями, ErrorPanel, диалоги, графики
  pages/           экраны
e2e/smoke.spec.ts  Playwright smoke
```

### Безопасность
- Токены не хранятся в `localStorage`/`sessionStorage`: только cookie-сессия, `credentials: "same-origin"`.
- Для `POST/PUT/PATCH/DELETE` значение cookie `aegis_csrf` передаётся в `X-CSRF-Token`.
- Пароли и значения cookie не логируются (в коде нет `console.*`).
- Данные API выводятся только как текст JSX: нет `innerHTML`/`dangerouslySetInnerHTML`, `eval`, inline-скриптов.
- CSV-экспорт защищён от formula injection (`= + - @` в начале строковой ячейки экранируются).
- Параметр `next` на экране входа принимает только внутренние пути (защита от open redirect).
- Из problem-ответов удаляются поля `stack`/`trace`/`traceback`; HTML и traceback в текстовом теле не показываются.

### Обработка ошибок
`ErrorPanel` показывает `title`, `detail`, подсказку по статусу и ошибки полей (422); в блоке
«Технические сведения» — `status`, `code`, `type`, `correlation_id` с кнопками копирования.

| Статус | Поведение |
|---|---|
| 401 | очистка кэша, переход на вход с `?next=` и сообщением «Сессия истекла» |
| 403 | «Недостаточно прав», без кнопки повтора |
| 404 | «Объект не найден» |
| 409 / 412 | «Объект был изменён или статус не допускает операцию» + «Обновить данные» |
| 422 | список ошибок по полям |
| 428 | «Требуется актуальная версия (ETag)» |
| 429 | учитывается `Retry-After` (и при авто-повторе запросов) |
| 503 | «Сервис временно недоступен», авто-повтор с backoff |

### RBAC (клиентский, для скрытия/отключения UI)
Сервер остаётся окончательной точкой проверки. Матрица — в `src/auth/rbac.ts`:

| Операция | Admin | Modeler | Analyst | Viewer |
|---|:-:|:-:|:-:|:-:|
| Модели: create / edit / validate / submit / next version / import | ✓ | ✓ | | |
| Модели: publish / archive | ✓ | | | |
| Сценарии, параметры, контроли | ✓ | ✓ | | |
| Запуск / отмена симуляции | ✓ | ✓ | ✓ | |
| Экспорт результатов | ✓ | ✓ | ✓ | ✓ |
| ML: датасет, обучение, inference | ✓ | ✓ | ✓ | |
| ML: publish модели | ✓ | | | |

Если `/auth/me` возвращает массив `permissions` с теми же именами, он дополняет матрицу.

## ⚠️ Сверка с OpenAPI перед приёмкой

OpenAPI (`/api/openapi.json`) при разработке был недоступен. Маршруты из ТЗ (`/auth/*`, `/ml*`)
использованы как есть; остальные выведены по REST-конвенциям и помечены `ASSUMED`.
**Все пути собраны в `src/api/endpoints.ts`**, формы тел запросов — в `src/api/queries.ts`,
разбор результата — в `src/lib/result.ts`. При расхождении правьте эти три файла — экраны менять не нужно.

| Назначение | Принятый маршрут |
|---|---|
| Состояние API | `GET /api/v1/health` |
| Модели | `GET/POST /infrastructure-models`, `GET/PUT /infrastructure-models/{id}` (If-Match) |
| Жизненный цикл модели | `POST /infrastructure-models/{id}/validate | submit | publish | archive | versions` |
| Справочники | `GET /scenarios`, `GET /parameter-sets`, `GET /control-sets` |
| Запуски | `GET/POST /simulation-runs` (Idempotency-Key), `GET /simulation-runs/{id}`, `POST …/{id}/cancel`, `GET …/{id}/result` |
| Логин | тело `{ "username", "password" }` |
| Создание запуска | `{ model_id, scenario_id, parameter_set_id, control_set_id \| null, mode, master_seed, iterations }` |
| ML-датасет | `{ name, simulation_run_ids[], feature_schema_version }` |
| Обучение | `{ dataset_id, algorithm, name? }` |
| Prediction | `{ simulation_run_id }` |

Списочные ответы принимаются как массив или `{ items | data | results, total }`.
Нормализатор результата понимает несколько форм (явные квантили или `samples`, гистограмма
`bins[]` или `counts/edges`, каскад из `cascade[]` или `trace_events[]`) — см. `src/lib/result.test.ts`.

Рекомендуется сгенерировать типы: `npx openapi-typescript http://<host>/api/openapi.json -o src/api/schema.d.ts`.

## Экспорт

- **Результат запуска:** JSON — исходный ответ API без изменений; CSV — колонки
  `section,key,name,v1..v4`. Значения `v1..v4` по секциям: `summary` — значение;
  `component` — state, contribution, failure_probability, downtime; `business_service` —
  availability, impact, rto, rpo; `distribution` — from, to, count; `warning`/`assumption`/`provenance` — значение.
- **Сравнение:** JSON — полный расчёт (дельты, pairing, issues); CSV — `section,id,name,baseline,treated,absolute_reduction,relative_reduction_pct`.

Экспорт формируется на клиенте. Если backend предоставляет канонический экспорт с подписью/checksum,
его можно подключить в `endpoints.ts` и `ResultView.tsx`.

## Реализовано и отложено

### Спринт 1 — реализовано
- [x] Вход / выход, загрузка текущего пользователя и ролей, редирект при 401
- [x] CSRF, `credentials: same-origin`, `If-Match`, `Idempotency-Key`
- [x] Dashboard: счётчики моделей, запусков, завершённых, с контролями, ML-датасетов и моделей; последние запуски; последние опубликованные модели; состояние API
- [x] Модели: список, фильтр по статусу, создание draft, просмотр компонентов и зависимостей, JSON-редактор draft с ETag, validate / submit / publish / archive / next version, обработка 409/428
- [x] Запуски: список с фильтром и прогрессом, создание (модель, сценарий, parameter set, Control Set / Baseline, seed, итерации), опрос статуса, отмена с подтверждением
- [x] Результат: impact score, p50/p90/p95, доверительный интервал, RTO/RPO, trace events, предупреждения, допущения, provenance, checksum, статус публикации, маркировка SYNTHETIC; графики распределения, вклада компонентов, доступности сервисов, каскада
- [x] Baseline/Treated: выбор, проверка совместимости и paired (seed, модель, версии, сценарий, parameter set, итерации), абсолютное и относительное снижение, по компонентам и сервисам, график reduction, экспорт JSON/CSV
- [x] Synthetic ML: capabilities, датасеты, модели с MAE/RMSE/R², создание датасета, локальное обучение, публикация, inference с risk band; маркировка SYNTHETIC ONLY / LOCAL EXECUTION / NOT FOR PRODUCTION DECISIONS
- [x] Ошибки problem+json, копирование кода ошибки и correlation ID
- [x] Тёмная тема, адаптивность от 1280 px, базовая поддержка планшета, клавиатурная доступность форм (нативные `<dialog>`, skip-link, focus-visible)
- [x] Unit-тесты критической логики, Playwright smoke, Dockerfile, CSP

### Отложено (спринт 2+)
- [ ] Импорт JSON / CSV-пакета с preview, ошибками, commit и отчётом (5.3)
- [ ] Редактор сценариев: начальные отказы, восстановление, common-cause, публикация (5.4) — сейчас только просмотр
- [ ] Редактор parameter set с ограничениями нагрузки (5.5) — сейчас seed/итерации задаются при запуске
- [ ] Редактор защитных контролей и Control Set с multiplier-эффектами (5.6) — сейчас только просмотр
- [ ] Визуальный редактор графа модели (сейчас — JSON-редактор draft)
- [ ] Серверная пагинация списков (сейчас — первая страница ответа)
- [ ] Генерация типов из OpenAPI и сверка ASSUMED-маршрутов

## Статус проверки

В среде разработки не было доступа к npm-реестру, поэтому `npm install`, `vite build` и прогон
Playwright **не выполнялись** — их нужно запустить при первой установке. Проверено:
- 51 unit-тест (`src/**/*.test.ts`) — проходят;
- строгая проверка типов (`strict`, `noUnusedLocals`) для `api/`, `lib/`, `auth/rbac.ts` — без ошибок;
- проверка типов экранов против упрощённых деклараций библиотек — без ошибок;
- сборка всего дерева модулей через esbuild — без ошибок;
- проверка типов e2e-теста и `playwright.config.ts` — без ошибок.

Возможные мелкие расхождения с точными типами библиотек проявятся на `npm run typecheck`.
