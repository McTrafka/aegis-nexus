# Модель инфраструктуры из внешнего набора под управлением aegisadmin (issue #83)

Контракт `0.20.0-working` (аддитивен к `0.19.0-working`, три операции), миграция
`0015_dataset_use_infrastructure_import.sql` (forward-only; 0001–0014 не изменялись). Среда выполнения
остаётся `0.16.2-working`; код этой версии требует миграции 0015 (установщик применяет её до запуска API).

## Решение Project Lead (2026-11-29)

Для первого пилота использованием внешнего датасета для модели инфраструктуры **единолично управляет
учётная запись aegisadmin**. Workflow с двумя одобряющими не нужен (PR #91 закрыт как заменённый).

## Право `dataset_use_grant`

- Отдельное серверное право, **привязано к id пользователя** — не к строке username и не к роли. Код нигде
  не сравнивает имя пользователя; переименование учётной записи право не переносит и не теряет.
- Действует, пока держатель — активный Admin активной организации. Другие администраторы его не получают.
- В организации не больше **одного** действующего держателя на цель (`dataset_use_grant_single_holder_uq`).
- Выдаёт и отзывает только оператор (владелец БД) функциями `aegis_grant_dataset_use` /
  `aegis_revoke_dataset_use`; у `aegis_app` есть только SELECT, вызвать эти функции он не может. Записи
  неизменяемы, кроме однократного отзыва.

Выдача на стенде (оператор, один раз; id находится по учётной записи, дальше право живёт по id):

```sql
SELECT id FROM app_user WHERE username = 'aegisadmin';          -- проверить, что это нужная запись
SELECT aegis_grant_dataset_use('<id>', 'infrastructure_model', 'Project Lead decision 2026-11-29');
-- отзыв:
SELECT aegis_revoke_dataset_use('<id>', 'infrastructure_model', '<причина, 10-500 символов>');
```

## Проверки на сервере

`GET /ml/external-datasets/versions/{version_id}/infrastructure-readiness` показывает их всем, кто может
читать набор (коды, без значений): `schema`, `file_sha256`, `provenance`, `usage_rights`,
`privacy_findings`, `organization`, а также `granted` и `can_import` для текущей учётной записи.

- **Схема:** CSV `infrastructure-records-1.0` (заголовок ровно
  `record_type,external_key,name,component_type,criticality,capacity,provider_id,dependent_id,dependency_type,weight,propagation_probability,delay_steps,rto_target_minutes,rpo_target_minutes,service_id,component_id,mandatory`);
  записи проходят обычный валидатор импорта. Ошибки называют строки и поля, не значения.
- **sha256:** файл карантина совпадает с записью актива.
- **Происхождение и права на использование:** provenance записан, разрешает `cyber_risk_modelling`, есть
  срок хранения, и он не истёк.
- **Находки:** нет открытых находок приватности и качества (`ml_dataset_version_blockers`).
- **Организация:** версия своей организации, иначе 404.

## Импорт и commit

`POST /imports/from-dataset-version` (право `import:upload` **и** `dataset_use_grant`) создаёт обычный
JSON-импорт: дальше `validate → preview → commit` без изменений. Отказы: 403
`infrastructure_dataset.not_granted`, 409 `infrastructure_dataset.not_ready`, 422
`infrastructure_dataset.schema_invalid`, 404.

Commit такого импорта API разрешает только держателю права и только при прежнем состоянии данных; триггер
`import_job_dataset_source_guard` повторяет обе проверки при вставке (`requested_by`) и при переходе в
`committing` (`committed_by`). Источник импорта (`source_dataset_version_id`, `source_sha256`) неизменяем.

Миграция `0016_import_dataset_commit_guard.sql` (forward-only, 0015 не изменена) закрывает прямой SQL от роли
приложения. Для импорта из набора триггер `import_job_dataset_commit_guard`:

- допускает только переходы, которые выполняет API: `uploaded → validating`, `valid|invalid → validating`,
  `validating → valid|invalid`, `valid → committing`, `committing → committed`. Остальные, в том числе прямой
  `valid → committed`, отклоняются;
- при каждом входе в `committed` повторно проверяет право `committed_by` и состояние набора;
- уже `committed` импорт из набора не обновляется вовсе;
- при каждом обновлении меняться могут только поля, которые меняет API: `status` и `updated_at`, плюс
  `validation_report` при `validating → valid|invalid`, `committed_by` (один раз) при `valid → committing`,
  `committed_model_id` и `committed_at` при `committing → committed`. Остальные поля (`stored_object_ref`,
  `original_filename`, `content_sha256`, `size_bytes` и т. д.) неизменны;
- импорт из набора создаётся только в статусе `uploaded`.

Импорты без источника-набора работают как раньше.

**Граница защиты.** Триггер проверяет состояние строки и записанные в ней id (`committed_by`) по праву и
данным. Общая роль БД `aegis_app` сама по себе не удостоверяет, какой человек действует: тот, кто выполняет SQL
от этой роли, может записать в строку id держателя права. Проверка пользователя через API (сессия, CSRF,
право `dataset_use_grant` у вошедшей учётной записи) остаётся обязательной; триггер — защита в глубину, а не её
замена.

Provenance каждого компонента, сервиса и связи: `source_type = csv`,
`source_ref = external-dataset-version:<uuid>;sha256:<hex>`; читается через
`GET /models/{model_id}/components/{component_id}/provenance` и показывается в паспорте актива («Источник»).

Аудит: `imports.from_dataset_version` и `imports.commit` — success / denied с кодом причины,
идентификаторами, счётчиками и sha256, без содержимого файла.

ML-рассмотрение (V14.5) не используется и не изменено; ML-одобрение доступа к импорту не даёт.

## Проверки

- `backend/tests/test_infrastructure_dataset.py` — схема CSV без БД;
- `backend/tests/test_infrastructure_dataset_api.py` — PostgreSQL: держатель права (validate/preview/commit,
  provenance, аудит), обычный Admin и Modeler (403 на импорт и commit), проверки данных, повторная проверка
  при commit (срок хранения, отзыв права, триггер напрямую), единственность и неизменяемость права,
  привязка к id, чужая организация, отсутствие значений CSV в ответах, аудите и логе;
- `backend/tests/test_infrastructure_dataset_upgrade.py` — 0015 поверх 0001–0014 с ML-одобрением;
- `backend/tests/test_import_dataset_commit_guard_upgrade.py` — 0016 поверх 0001–0015 с импортами во всех состояниях;
- `scripts/pilot_dataset_chain_e2e.py` в job «E2E · pilot chain on real backend» (PostgreSQL 17, настоящий API),
  браузер — `frontend/e2e-real/pilot-dataset-source.spec.ts`.

## Ограничения

- Модели, уже созданные или опубликованные из набора, после отзыва права автоматически не удаляются.
- Архив «Инфраструктура KZ» имеет другой формат и напрямую не импортируется; путь преобразования — отдельный PR
  на синтетической копии структуры.
- Одна схема записей (один CSV, без групп резервирования); импорт создаёт новую draft-модель.
- Внешнее ML — отдельный PR; существующие модели `synthetic_only` и их маркировка не изменяются.
