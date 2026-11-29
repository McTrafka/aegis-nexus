# Экспериментальное обучение на внешнем наборе под управлением держателя права (issue #93)

Контракт `0.21.0-working` (аддитивен к `0.20.0-working`), миграция `0017_experimental_external_training.sql`
(forward-only; 0001–0016 не изменялись). Решение Project Lead от 2026-11-29: aegisadmin **единолично**
оформляет feature mapping, запускает подготовку данных и экспериментальное обучение. Второго одобряющего и
workflow заявок нет.

## Минимальный путь

```
проверенный синтетический набор ─► mapping держателя (sole_holder) ─► подготовка в worker ─► обучение в worker
                                                                                                  │
                                                     результат ml_training_run: experimental_external
```

1. **Набор.** Те же проверки данных, что и для обучения (0009 `ml_external_training_blockers`): валидация и
   профиль, sha256, provenance с целью `model_training`, срок хранения, открытые находки, целевая колонка.
   Для пути держателя двухадминное одобрение версии (`policy.version_not_approved`,
   `policy.approval_insufficient`) заменяется проверкой права (`ml_experimental_training_blockers`).
   Отклонённая или отозванная версия (`rejected`, `revoked`, `expired`, `failed`) блокируется.
2. **Mapping.** `POST /ml/external-training/dataset-versions/{id}/experimental-mappings` — держатель
   создаёт, отправляет и одобряет mapping в одной транзакции (`approval_mode = 'sole_holder'`,
   `holder_approved_by = created_by`). Триггеры 0009 заменены (`CREATE OR REPLACE`) так, что режим
   `two_person` работает как раньше (два независимых голоса), а режим `sole_holder` требует права держателя на
   каждом переходе и не принимает голосов. Режим неизменяем.
3. **Подготовка.** Существующий `POST /preparations` и worker V14.6b. Для mapping `sole_holder` задачу
   создаёт только держатель (API и `ml_prep_job_enqueue`); `ml_prep_job_claim` перед выдачей задачи worker'у
   повторно проверяет право и при отзыве завершает задачу `policy.blocked` (аудит `claim` / `denied`).
4. **Обучение.** `POST /ml/external-training/dataset-versions/{id}/training-runs` — только держатель,
   только при включённом флаге. Задача ставится в `ml_training_run` через SECURITY DEFINER
   `ml_train_job_enqueue`; worker получает её через `ml_train_job_claim` (аренда, heartbeat, повторы,
   reap — как у подготовки), повторяет детерминированный split и предобработку, сверяет их checksum с
   результатом подготовки, обучает ridge-регрессию (closed form, фиксированный seed в конфигурации) и
   сообщает метрики на validation/test и checksum артефакта.
5. **Результат.** `ml_training_run.validation_status = 'experimental_external'` (CHECK: другого значения
   нет). Модель не попадает в `ml_model_version` (там CHECK `synthetic_only`), не используется inference,
   моделированием или рисками. Интерфейс показывает «Эксперимент · внешние данные · не проверено».

## Право `experimental_ml`

Вторая цель `dataset_use_grant` (0015): запись привязана к id учётной записи, отдельна от
`infrastructure_model` — держатель одной цели не получает другую, у каждой цели не больше одного держателя в
организации. Выдаёт и отзывает только оператор БД:

```sql
SELECT id FROM app_user WHERE username = 'aegisadmin';
SELECT aegis_grant_dataset_use('<id>', 'experimental_ml', 'Project Lead decision 2026-11-29');
SELECT aegis_revoke_dataset_use('<id>', 'experimental_ml', '<причина>');
```

Право проверяется при создании mapping, отправке, одобрении, постановке подготовки, выдаче подготовки
worker'у, постановке обучения, выдаче обучения worker'у и при приёме результата обучения.

## Флаг: две независимые ступени

| Ступень | Где | По умолчанию | Кто меняет |
|---|---|---|---|
| `AEGIS_ML_EXTERNAL_TRAINING_ENABLED` | API и worker (env) | `false` | конфигурация стенда |
| `ml_external_training_switch.enabled` | БД, одна строка | `false` | только оператор: `aegis_set_external_training(enabled, note)` |

- При выключенном env-флаге API отвечает 503 `ml.external_training.disabled` и пишет аудит отказа;
  worker не берёт задачи обучения.
- Независимо от API запрет действует в БД. `ml_external_training_enabled()` читает **строку таблицы**, а не
  параметр сессии. Все пути записи в `ml_training_run` (`ml_train_job_enqueue`, `_claim`, `_complete`,
  триггеры 0009, заменённые в 0017) проверяют эту функцию. У `aegis_app` нет INSERT/UPDATE/DELETE на
  `ml_training_run` и на таблицу переключателя, функцию оператора она вызвать не может.
- Параметры сессии, доступные `aegis_app` (`SET aegis.…`, `SET ml.…`, любые пользовательские GUC),
  на решение не влияют: в функциях 0017 нет `current_setting`. `session_replication_role` (отключение
  триггеров) `aegis_app` установить не может — нужен суперпользователь. Это доказывает тест
  `test_flag_cannot_be_bypassed_by_session_parameters`.
- Граница: оператор БД (владелец) может всё; суперпользователь вне модели угроз. Общая роль `aegis_app` не
  удостоверяет человека — проверка пользователя в API (сессия, CSRF, право у вошедшей учётной записи)
  обязательна; БД проверяет записанные id и состояние.

## Guard обучения

`ml_training_run_eligibility_guard` и `ml_training_run_update_guard` (0009) заменены. Общего отключения
нет: вставка разрешена **только** если одновременно

- `validation_status = 'experimental_external'`, статус `queued`, пустые поля результата и аренды;
- включён переключатель БД;
- `dataset_use_allowed(created_by, org, 'experimental_ml')`;
- mapping той же версии в режиме `sole_holder`, `approved`, создан тем же держателем, с закреплёнными
  checksum mapping и policy snapshot;
- задача подготовки того же mapping в статусе `succeeded` с совпадающими checksum (mapping, policy, asset);
- нет блокеров `ml_experimental_training_blockers`.

Во всех остальных случаях — прежний отказ `external training is disabled` (check_violation). Изменения:
`queued → running → succeeded | failed`, `running → queued` (повтор), `queued → cancelled`; закреплённые поля
неизменны; завершённый прогон неизменяем; `succeeded` требует метрик, checksum артефакта и результата.

## Worker

Тот же процесс `python -m aegis_nexus.ml_worker` и роль `aegis_worker` без табличных прав. Новые SECURITY
DEFINER функции (владелец `aegis_function_owner`, search_path `pg_catalog, public, pg_temp`):

| Функция | EXECUTE |
|---|---|
| `ml_train_job_enqueue` | aegis_app |
| `ml_train_job_reap` | aegis_app, aegis_worker |
| `ml_train_job_claim`, `_heartbeat`, `_input`, `_complete`, `_fail` | aegis_worker |

Проверки безопасности `scripts/v14_6b2_security_checks.sql` и `scripts/v14_6b2_restore_verify.sh` знают оба
набора: без 0017 — прежние 10 функций, с 0017 — 17 и расширенную матрицу EXECUTE.

Потеря аренды: результат отбрасывается, `ml_train_job_reap` возвращает задачу в очередь (до 3 попыток) или
завершает `lease_expired`. Отзыв права или выключение переключателя между постановкой и выдачей —
`claim` завершает задачу `policy.blocked` с аудитом `denied`; между выдачей и приёмом — `complete`
отклоняет результат и завершает задачу `policy.blocked`.

## Воспроизводимость

Конфигурация обучения (`implementation`, `algorithm = ridge-closed-form-1`, `alpha`, `seed`, checksum
подготовки, `split_key_id`) закреплена при постановке (`config_checksum`). Split — HMAC-ключ и id mapping,
как у подготовки; предобработка — только по train. Повтор с тем же seed и теми же данными даёт тот же
`artifact_checksum` и `result_checksum`.

## Аудит

`ml.external_mapping.holder_approve`, `ml.external_training.prep_job.*` (0012),
`ml.external_training.run.enqueue | claim | complete | fail | lease_expired`, отказы API
`ml.external_training.run.create` / `ml.external_mapping.holder_approve` с `result = denied` и кодом причины.
Только идентификаторы, коды, checksum и агрегированные метрики; значений набора нет.

## Ограничения

- Держатель не может заменить уже одобренный mapping версии (supersede только в режиме `two_person`).
- Одна модель: ridge-регрессия; бинарная цель обучается как линейная вероятность (метрики: AUC, accuracy,
  Brier), непрерывная — RMSE, MAE, R².
- Коэффициенты не хранятся и не выдаются: только checksum и метрики. Публикации и использования нет.
