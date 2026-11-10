# API endpoints, используемые frontend

**Контракт:** AEGIS NEXUS API `0.13.0-working` (OpenAPI 3.1.0), файл `contract/openapi-0.13.0-working.json` (= `backend/src/aegis_nexus/openapi-v1.3.json` из V13)

## External datasets V14–V14.5 (UI: Риски → Внешние датасеты, `/risks/datasets`)

| Метод | Путь | Назначение |
|---|---|---|
| GET | `/api/v1/ml/external-datasets/uploads` | **V14.5.** Реестр загрузок организации; query `status`, `sort` (`newest`/`oldest`), `limit` 1–200, `offset` |
| POST | `/api/v1/ml/external-datasets/uploads` | Загрузка файла в карантин (multipart, поле `file`) |
| GET | `/api/v1/ml/external-datasets/uploads/{asset_id}` | Актив в карантине и его статус |
| POST | `/api/v1/ml/external-datasets/uploads/{asset_id}/validation-jobs` | Запуск проверки (202 новое / 200 существующее задание), тело `{dataset_name, target_column?}` |
| GET | `/api/v1/ml/external-datasets/uploads/{asset_id}/validation-jobs` | Задания проверки актива |
| GET | `/api/v1/ml/external-datasets/validation-jobs/{job_id}` | Статус задания и сохранённый отчёт |
| GET | `/api/v1/ml/external-datasets/uploads/{asset_id}/profiles` | Версии профиля |
| GET | `/api/v1/ml/external-datasets/versions/{version_id}` | Отчёт версии |
| POST | `/api/v1/ml/external-datasets/versions/{version_id}/findings/{finding_id}/resolution` | Решение по находке (Admin) |
| POST, GET | `/api/v1/ml/external-datasets/versions/{version_id}/provenance` | Provenance (однократная запись) |
| GET | `/api/v1/ml/external-datasets/detector-rules` | Каталог эвристических правил |
| POST | `/api/v1/ml/external-datasets/versions/{version_id}/review-submission` | **V14.5.** Отправка на рассмотрение, без тела; только создатель версии (`ml_external_dataset:validate`) |
| GET | `/api/v1/ml/external-datasets/versions/{version_id}/review-history` | **V14.5.** Заявка и голоса: кто, когда, checksum — без rationale и значений датасета |
| POST | `/api/v1/ml/external-datasets/versions/{version_id}/review-decisions` | **V14.5.** `{decision: approved\|rejected, rationale}`; Admin (`ml_external_dataset:approve`) |

Правила рассмотрения (Backend, migration 0008): отправитель, загрузивший и создатель версии не голосуют;
одобряют два разных администратора за неизменный `profile_checksum`; одно отклонение сразу переводит версию в
`rejected`; повторный голос — `409 ml.dataset.review.duplicate_vote`; нарушения политики — `409 ml.dataset.policy_violation`
с текстом причины; чужая организация — `404`. UI заранее блокирует заведомо отклоняемые действия и объясняет причину.

**Ожидает Backend:** поле uploader в `ExternalDatasetAssetRead` (колонка «Загрузил» реестра) и текст причины
отклонения — `review-history` намеренно не возвращает rationale. Последняя версия, число блокеров и состояние
approval в реестре вычисляются по `profiles` и `review-history` для строки.

`training_eligible` у заданий проверки — константа `false`; у версии — `true` только после утверждения.
Отчёт версии содержит `policy` (`approvable`, `blockers`) — результат той же SQL-политики, что блокирует утверждение в БД.

## Risk & Response V13

| Метод | Путь | Назначение |
|---|---|---|
| GET, POST | `/api/v1/risks` | Реестр и создание риска |
| GET, PATCH | `/api/v1/risks/{risk_id}` | Карточка и optimistic update |
| GET, POST | `/api/v1/risks/{risk_id}/assessments` | История и 5×5 оценка |
| GET, POST | `/api/v1/risks/{risk_id}/actions` | План и новая мера |
| PATCH | `/api/v1/risk-actions/{action_id}` | Статус, срок и доказательство |
| GET | `/api/v1/risk-dashboard` | KPI реестра и мер |
**SHA-256 контракта:** `a133cba2e65779d271396243510665fa0074d7d193d35f1cf2e0feb94bf57c49`
**Используется операций:** 42 из 61

Все пути — с префиксом `/api/v1` на том же origin. Запросы выполняются с `credentials: "same-origin"`;
для всех изменяющих запросов (кроме входа) передаётся `X-CSRF-Token` = значение cookie `aegis_csrf`.
Каждая строка таблицы покрыта contract-тестом (`src/api/contract.test.ts`): точный метод, URL,
payload и заголовки, плюс автоматическая проверка тела и query по схеме OpenAPI (required,
extra=forbid, типы, enum, границы). Тест падает, если операция есть в списке, но не проверена.

| # | Метод | Путь | Назначение во frontend | Заголовки | Тело запроса |
|---|---|---|---|---|---|
| 1 | POST | `/api/v1/auth/login` | Вход | — | `LoginRequest` |
| 2 | GET | `/api/v1/auth/me` | Текущий пользователь и роли | — | — |
| 3 | POST | `/api/v1/auth/logout` | Выход | —, X-CSRF-Token | — |
| 4 | GET | `/api/v1/health/ready` | Состояние API (единственный источник) | — | — |
| 5 | GET | `/api/v1/version` | Версия backend в подвале меню | — | — |
| 6 | GET | `/api/v1/models` | Список моделей | — | — |
| 7 | POST | `/api/v1/models` | Создание draft (только метаданные) | —, X-CSRF-Token | `ModelCreate` |
| 8 | GET | `/api/v1/models/{model_id}` | Модель + ETag | — | — |
| 9 | PATCH | `/api/v1/models/{model_id}` | Изменение метаданных draft | If-Match, X-CSRF-Token | `ModelUpdate` |
| 10 | POST | `/api/v1/models/{model_id}/validate` | Валидация | —, X-CSRF-Token | — |
| 11 | POST | `/api/v1/models/{model_id}/submit` | Submit | If-Match, X-CSRF-Token | — |
| 12 | POST | `/api/v1/models/{model_id}/publish` | Publish | If-Match, X-CSRF-Token | — |
| 13 | POST | `/api/v1/models/{model_id}/archive` | Archive | If-Match, X-CSRF-Token | — |
| 14 | POST | `/api/v1/models/{model_id}/versions` | Следующая версия | If-Match, X-CSRF-Token | `ModelVersionCreate` |
| 15 | GET | `/api/v1/models/{model_id}/components` | Компоненты модели | — | — |
| 16 | POST | `/api/v1/models/{model_id}/components` | Добавление компонента | If-Match, X-CSRF-Token | `ComponentCreate` |
| 17 | PATCH | `/api/v1/models/{model_id}/components/{component_id}` | Изменение компонента | If-Match, X-CSRF-Token | `ComponentUpdate` |
| 18 | DELETE | `/api/v1/models/{model_id}/components/{component_id}` | Удаление компонента | If-Match, X-CSRF-Token | — |
| 19 | GET | `/api/v1/models/{model_id}/dependencies` | Зависимости модели | — | — |
| 20 | POST | `/api/v1/models/{model_id}/dependencies` | Добавление зависимости | If-Match, X-CSRF-Token | `DependencyCreate` |
| 21 | PATCH | `/api/v1/models/{model_id}/dependencies/{dependency_id}` | Изменение зависимости | If-Match, X-CSRF-Token | `DependencyUpdate` |
| 22 | DELETE | `/api/v1/models/{model_id}/dependencies/{dependency_id}` | Удаление зависимости | If-Match, X-CSRF-Token | — |
| 23 | GET | `/api/v1/scenarios` | Версии сценариев | — | — |
| 24 | GET | `/api/v1/parameter-sets` | Parameter sets | — | — |
| 25 | GET | `/api/v1/control-sets` | Control Sets | — | — |
| 26 | GET | `/api/v1/simulation-runs` | Список запусков | — | — |
| 27 | POST | `/api/v1/simulation-runs` | Создание запуска | Idempotency-Key, X-CSRF-Token | `RunCreate` |
| 28 | GET | `/api/v1/simulation-runs/{run_id}` | Статус и прогресс запуска | — | — |
| 29 | POST | `/api/v1/simulation-runs/{run_id}/cancel` | Отмена запуска | —, X-CSRF-Token | — |
| 30 | GET | `/api/v1/simulation-runs/{run_id}/result` | Результат | — | — |
| 31 | GET | `/api/v1/simulation-runs/{run_id}/cascade-trace` | Каскад событий | — | — |
| 32 | GET | `/api/v1/simulation-runs/{run_id}/export` | Экспорт JSON/CSV | — | — |
| 33 | POST | `/api/v1/simulation-runs/{run_id}/publication/approve` | Утверждение публикации результата | —, X-CSRF-Token | `PublicationDecision` |
| 34 | POST | `/api/v1/simulation-comparisons` | Сравнение Baseline/Treated | —, X-CSRF-Token | `ComparisonCreate` |
| 35 | POST | `/api/v1/simulation-comparisons/export` | Экспорт сравнения JSON/CSV | —, X-CSRF-Token | `ComparisonCreate` |
| 36 | GET | `/api/v1/ml-capabilities` | ML capabilities | — | — |
| 37 | GET | `/api/v1/ml/datasets` | ML-датасеты | — | — |
| 38 | POST | `/api/v1/ml/datasets` | Создание датасета | —, X-CSRF-Token | `DatasetCreate` |
| 39 | GET | `/api/v1/ml/models` | ML-модели | — | — |
| 40 | POST | `/api/v1/ml/models/train` | Локальное обучение | —, X-CSRF-Token | `TrainCreate` |
| 41 | POST | `/api/v1/ml/models/{model_id}/publish` | Публикация ML-модели | —, X-CSRF-Token | — |
| 42 | POST | `/api/v1/ml/models/{model_id}/predictions` | Inference | —, X-CSRF-Token | `PredictionCreate` |

## Операции контракта, которые frontend пока не использует

Это POST-операции для редакторов и импорта (следующий спринт) и служебные эндпоинты.

| Метод | Путь |
|---|---|
| GET | `/api/v1/models/{model_id}/components/{component_id}` |
| GET | `/api/v1/models/{model_id}/dependencies/{dependency_id}` |
| POST | `/api/v1/imports` |
| POST | `/api/v1/imports/{import_id}/validate` |
| GET | `/api/v1/imports/{import_id}/preview` |
| POST | `/api/v1/imports/{import_id}/commit` |
| GET | `/api/v1/health/live` |
| GET | `/api/v1/api-contract` |
| GET | `/api/v1/simulation-capabilities` |
| POST | `/api/v1/scenarios` |
| POST | `/api/v1/scenarios/{scenario_id}/versions/{version_id}/publish` |
| POST | `/api/v1/parameter-sets` |
| POST | `/api/v1/parameter-sets/{parameter_id}/publish` |
| POST | `/api/v1/protective-controls` |
| GET | `/api/v1/protective-controls/{control_id}` |
| POST | `/api/v1/protective-controls/{control_id}/publish` |
| POST | `/api/v1/control-sets` |
| GET | `/api/v1/control-sets/{control_set_id}` |
| POST | `/api/v1/control-sets/{control_set_id}/publish` |
