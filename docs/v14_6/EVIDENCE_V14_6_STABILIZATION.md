# V14.6 Stabilization — доказательная база (прогон 2026-11-20/21)

Статус: **NEEDS REVIEW** (решение за Project Lead). Все результаты ниже получены локальными прогонами
на Windows-ПК Project Lead в Docker (Linux-контейнеры), ветка `evidence/v14-6-csv-import` от `origin/main`
(`6313079`). Это не CI-результат; CI на этой ветке нужно смотреть отдельно.

## 1. Три реальных CSV-датасета (приоритет 1)

Файлы не хранятся в Git. На диске в `Downloads` их уже не было; нашлись в Корзине Windows
(скопированы, оригиналы не тронуты). Для каждого есть вариант с UTF-8 BOM и без BOM.

| Файл | Байт | Строк данных | SHA-256 |
|---|---:|---:|---|
| 01_empirical_financial_dataset_kz_UTF8.csv | 15 427 | 20 | e8bdf5b665fca128229bd349a5ba0ee5534f738e7e840bb5ec4f7dc7c02a20f8 |
| 01_empirical_financial_dataset_kz.csv (BOM) | 15 430 | 20 | 4ff56887786b08379c8e3e3c48ef1c592c4d4acca12d2fc26485656881eab7dd |
| 02_aegis_nexus_scenario_dataset_UTF8.csv | 265 917 | 384 | 70563af16cb85d39360c1b931471e7cd8d7e1b6b684a7e9c5dadc1e6300d045c |
| 02_aegis_nexus_scenario_dataset.csv (BOM) | 265 920 | 384 | 9247916d406d8d5e2f9b6d4a4f530ca790cb31398dec068143e9c198d1c031d0 |
| 03_financial_scenario_dataset_kz_UTF8.csv | 91 281 | 144 | 50e6263b995ffbfaff5c9de4266cc8a1284220bb02da3d23331a38330ae8986b |
| 03_financial_scenario_dataset_kz.csv (BOM) | 91 284 | 144 | 8f9e8e25a4bb06adffd7cb012314e3ec62cc42c95640a0dffdb810f8d4d78163 |

Новый тест `backend/tests/test_incident_datasets_evidence.py` (находит файлы по префиксу `01_/02_/03_`):
для каждого из 6 файлов — приём через `stage_upload` без изменения байт (SHA-256 и содержимое совпадают,
BOM сохранён), профилирование `profile_quarantined_file`, число строк = 20/384/144, BOM не попал в имена колонок.

Результат с `AEGIS_INCIDENT_DATASET_DIR` (Python 3.13, Linux): **7 passed** (`evidence/incident_datasets_pytest.txt`).
Без переменной: 2 skipped (поведение CI не изменилось).

**Находка F1.** Существующий `test_incident_research_files_are_accepted_unchanged` ищет имена
`01_aegis_nexus_scenario_dataset_UTF8.csv` и `03_aegis_nexus_scenario_dataset_UTF8.csv`, которых нет
(реальные: `01_empirical_financial_dataset_kz_…`, `03_financial_scenario_dataset_kz_…`). Из-за этого 2 из 3
параметров всегда пропускаются, даже когда переменная задана. Старый тест не менялся; новый покрывает все три.

## 2. Полный backend pytest (Python 3.13, PostgreSQL 17.x, git/bash/psql на месте)

`741 passed, 312 skipped` в контейнере без git/psql — **не** показатель; корректный прогон:
**1040 passed, 13 skipped** (`evidence/backend_pytest_full_linux_pg17.txt`), с `AEGIS_TEST_PG_DSN`,
`AEGIS_INCIDENT_DATASET_DIR`, `AEGIS_MIGRATION_BASE_SHA`. Оставшиеся пропуски: 2 (F1) + 11
`test_v14_6b_worker_activate.py` («docker compose is not available» внутри контейнера).
Этот прогон выполнен до добавления нового теста (+7 с реальными файлами / +2 skipped без них).
Миграции 0008/0009 применяются на PostgreSQL 17 (тесты миграций и upgrade-path не пропущены).

## 3. Playwright E2E на реальном бэкенде (приоритет 2)

`frontend/e2e-real/dataset-approval.spec.ts`, конфиг `frontend/playwright.real.config.ts`, стек
`scripts/run_e2e_real_stack.sh` (PostgreSQL 17 + uvicorn + production-сборка фронтенда + Playwright 1.64.1,
без `page.route`/mockApi). Сценарий: Analyst загружает синтетический CSV → проверка/профилирование →
provenance (цель `model_training`, срок хранения) → Admin закрывает находки (Analyst не видит кнопку «Решение») →
отправка на рассмотрение (у Analyst нет «Одобрить») → 1-е одобрение (Admin 1; повторный голос заблокирован) →
2-е одобрение (Admin 2) → версия `approved` → `GET …/training-eligibility`:
`eligible=true, blockers=[], training_enabled=false`; поле версии `training_eligible` совпадает с эндпоинтом.

Результат: **1 passed (13.2 s)**, PostgreSQL 17.11 (`evidence/e2e_real_stack_run.txt`).

Наблюдения реального прогона (не видны на mockApi):
- Синтетическая колонка, детерминированно определяющая target, даёт блокирующую находку `leakage.deterministic`;
  она блокирует отправку, пока Admin не примет решение.
- Без срока хранения при цели `model_training` backend возвращает `policy.retention_missing` (eligible=false) —
  это ожидаемое поведение политики, тест фиксирует оба исхода (сначала так наблюдалось, затем поле заполнено).
- Единственный запуск; повторяемость не проверялась многократными прогонами.

Добавлен CI-job `e2e-real` (`.github/workflows/ci.yml`); в GitHub Actions он ещё **не** выполнялся.

## 4. fetch-depth (приоритет 3)

В `origin/main` (`6313079`, PR #63) шаг checkout job `backend` уже содержит `fetch-depth: 0`, поэтому отдельная
правка не нужна. Проверено локально: `tests/test_v14_6a1_reprofiling.py` в окружении с git не пропускается
(в контейнере без git — 10 skipped, это артефакт моего первого прогона). Фактический CI-запуск после PR #63 не проверялся (нет доступа к Actions API).

## 5. Невыполнено / риски

- Опциональные issues #39 и #40 не брались (нет доступа к тексту issues из этой среды; `gh` не установлен).
- Ветку `ai/llm-draft-module` / PR #64 не трогал. Локальная ветка `claude/project-thread-5s062i` содержит чужие коммиты LLM-драфта и не использовалась.
- Загрузка реальных датасетов через UI/API с одобрением не выполнялась (E2E на синтетике, реальные файлы — только слой хранения и профилирования).
- Релизное решение и merge — за Project Lead.
