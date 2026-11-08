# Changelog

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
