# Модель инфраструктуры из одобренного внешнего набора (issue #83)

Контракт `0.20.0-working` (аддитивен к `0.19.0-working`), миграция `0015_infrastructure_dataset_approval.sql`
(forward-only; применённые миграции не изменялись). Среда выполнения остаётся `0.16.2-working`.

## Цель одобрения `infrastructure_model`

Отдельная цель, независимая от рассмотрения для ML (V14.5, миграция 0008):

| | ML (V14.5) | `infrastructure_model` (#83) |
|---|---|---|
| Таблицы | `ml_dataset_review_submission`, `ml_dataset_review_decision` | `ml_dataset_infrastructure_review`, `ml_dataset_infrastructure_decision` |
| Статус версии | `ml_external_dataset_version.status = approved` | не меняет статус версии |
| Разрешает | feature mapping, подготовку данных | импорт модели инфраструктуры |
| Отзыв | нет | да (`revoked`) |

Прежнее поведение ML-одобрений не изменилось: таблицы, триггеры и эндпоинты 0008 не тронуты. ML-одобрение
**никогда** не разрешает импорт инфраструктуры — функция `ml_dataset_infrastructure_approval()` смотрит
только на таблицы 0015.

## Проверки на сервере

Отправка (`POST …/infrastructure-approval/submission`, только создатель версии):

- файл — сохранённый файл карантина (sha256 совпадает с записью актива), формат CSV, ≤ 25 МиБ;
- схема `infrastructure-records-1.0`: заголовок ровно
  `record_type,external_key,name,component_type,criticality,capacity,provider_id,dependent_id,dependency_type,weight,propagation_probability,delay_steps,rto_target_minutes,rpo_target_minutes,service_id,component_id,mandatory`;
  записи `component`, `dependency`, `business_service`, `service_component`; посторонние поля пустые;
- записи образуют пакет импорта, который проходит обычный валидатор импорта без ошибок;
- в ответах об ошибке — только номера строк и имена полей, никаких значений из файла;
- provenance записан и разрешает цель `cyber_risk_modelling`;
- нет блокирующих условий (`ml_dataset_version_blockers`: открытые находки приватности и качества,
  отсутствие provenance, истёкший срок хранения и т.д.).

Решение (`…/decisions`, право `ml_external_dataset:approve`): рецензент — не загрузчик файла, не создатель
версии и не отправитель; активен в организации версии; один голос на рецензента; одобрение требует отсутствия
блокеров; отклонение — с обоснованием ≥ 10 символов. Два одобрения разных людей → `approved`.

Действующее одобрение (`active`) = `approved`, не отозвано, профиль и файл не изменились после отправки,
блокеров нет. Отзыв (`…/revocation`, Admin) переводит `approved → revoked`.

Всё повторено триггерами БД (0015): API не может обойти правила. Записи заявок и решений неизменяемы
(append-only), кроме перехода статуса.

## Импорт

`POST /imports/from-dataset-version` (право `import:upload`) создаёт обычный JSON-импорт: дальше
`validate → preview → commit` без изменений. Действующее одобрение именно для `infrastructure_model`
проверяется при каждом новом импорте и ещё раз при commit (триггер `import_job_dataset_source_guard`):
отзыв блокирует и новые импорты, и commit уже созданных. `import_job` хранит
`source_dataset_version_id`, `source_infrastructure_review_id`, `source_sha256`.

Каждая запись provenance компонента, сервиса и связи: `source_type = csv`,
`source_ref = external-dataset-version:<uuid>;sha256:<hex>`, `verification_status = reviewed`.
`GET /models/{model_id}/components/{component_id}/provenance` возвращает её с разобранными
`source_dataset_version_id` и `source_sha256`; паспорт актива в Рабочей панели показывает «Источник».

Чужая организация получает 404 на чтение, решение, отзыв и импорт. Аудит хранит идентификаторы, решения,
счётчики и sha256 — без значений из набора.

## Проверки

- `backend/tests/test_infrastructure_dataset.py` — схема CSV, без БД;
- `backend/tests/test_infrastructure_dataset_api.py` — PostgreSQL: два одобряющих, validate/preview/commit,
  provenance, ML-only, отзыв (новый импорт и commit), открытая находка, цель provenance, правила рецензентов,
  чужая организация;
- `scripts/pilot_dataset_chain_e2e.py` в job «E2E · pilot chain on real backend» (PostgreSQL 17, настоящий API):
  синтетический CSV → два одобрения → модель → Monte Carlo и те же отказы; браузер —
  `frontend/e2e-real/pilot-dataset-source.spec.ts`;
- `backend/tests/test_openapi_contract.py::test_0_20_0_contract_is_additive_over_v1_10`, контрактные тесты frontend.

## Ограничения

- Одна схема записей (`infrastructure-records-1.0`, один CSV); группы резервирования не поддерживаются.
- Импорт из набора создаёт новую draft-модель; обновление существующей модели из набора не реализовано.
- Только синтетические данные в тестах и на стенде; загрузка реальных данных — отдельное решение.
