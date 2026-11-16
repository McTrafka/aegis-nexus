# V14.6b Stage 2B — `prepare` worker: план реализации

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** реализовать в отдельной ветке и PR worker V14.6b. Он выполняет только задачу `prepare` для утверждённого mapping:
- проверку цепочки checksum;
- group split без пересечения групп;
- предобработку, обученную на train;
- учёт строк;
- результат — только агрегаты и checksum.

Флаг `AEGIS_ML_WORKER_ENABLED` по умолчанию `false`. На сервер worker не разворачивается.

**Architecture:**
- Чистое ядро `aegis_nexus/ml_prepare/`: split, предобработка, загрузка и конвейер. Без БД и сети, полностью покрыто unit-тестами.
- Аддитивная миграция `0012`: очередь задач с lease/heartbeat/reaper и роль `aegis_worker`. DML — только через `SECURITY DEFINER`-функции.
- Процесс `aegis_nexus.ml_worker` — тот же образ API, другая точка входа.
- Аддитивные API-эндпоинты (OpenAPI `0.16.0-working`), право `ml_external_prep:run`, контракт и типы frontend.
- Compose-файл worker подготовлен, но **не подключается** к установке.

**Tech Stack:**
- backend: Python 3.13, FastAPI, SQLAlchemy Core (`text()`), PostgreSQL 17, pytest; на PG тесты запускаются при `AEGIS_TEST_PG_DSN`;
- frontend: React/TS, `npm run gen:api`, Vitest;
- **без NumPy и без новых зависимостей**.

**Spec:**
- `docs/v14_6b/V14_6B_DESIGN.md` (далее «дизайн», ссылки вида §N);
- `docs/v14_6b/TEST_PLAN.md` (ID тестов U*/D*/I*/S*/C*);
- `docs/v14_6b/BENCHMARK.md` §5 (лимиты);
- решения PL от 2026-11-16 по PR #41.

## Global Constraints

Значения скопированы из спецификации дословно.

- `AEGIS_ML_WORKER_ENABLED` по умолчанию **`false`**. При `false` постановка задачи отвечает 403 `ml.worker.disabled`, а worker завершается с кодом 0.
- Guard `ml_training_run` из 0009 **не меняется**. В `ml_training_run` ничего не пишется. `training`, `inference`, `publication` = `false`; `training_enabled` = `false`.
- Миграции только forward-only и аддитивные: `0012`; файлы 0001–0011 не меняются. В `0012` запрещены `DROP TABLE|DROP TYPE|DROP COLUMN|TRUNCATE|DELETE FROM` и любые `ALTER TABLE` существующих таблиц.
- OpenAPI только расширяется: `0.15.1-working` → `0.16.0-working`. Порядок: OpenAPI → TS-типы → contract tests.
- Лимиты worker (`BENCHMARK.md` §5):
  - `cpus 1.0`, `mem_limit 512m`, `memswap_limit 512m`, `pids_limit 64`, tmpfs `/tmp:size=64m`;
  - не больше **50 000** строк, **600 с** на задачу, **1** параллельная задача.
- Lease **120 с**, heartbeat каждые **30 с**, `max_attempts` = **3**. Повторяются только инфраструктурные сбои: `lease_expired`, `limits.memory`, `internal_error`. Остальные коды финальны.
- Split: группы целиком; порядок задаёт `HMAC-SHA256(ml_split_key, organization_id ‖ mapping_id ‖ group_value)`; выборка определяется по кумулятивной доле строк **до** группы; границы = `fractions_percent` mapping (70 → 0.70, 70+15 → 0.85). Fallback на `random_stratified` нет.
- Предобработка обучается только на train:
  - numeric — median / zscore (дисперсия ≤ 1e-12 → scale 1.0) / outliers none;
  - categorical — уровни с `min_frequency`, первые `max_categories − 1` по сортировке, плюс корзина `__other__`.
- `result` и аудит содержат **только** числа, checksum и коды. Значений, токенов групп и путей quarantine там нет.
- Закрытый список кодов отказа (дизайн §4.5): `checksum_drift.mapping|profile|policy_snapshot|asset|config`, `policy.blocked`, `mapping.not_approved`, `accounting.row_count_mismatch`, `accounting.sum_mismatch`, `schema.header_mismatch`, `split.group_overlap`, `split.min_rows`, `limits.rows_exceeded`, `limits.timeout`, `limits.memory`, `lease_expired`, `internal_error`.
- Только синтетические данные в тестах и CI. Реальных банковских и KZ-данных нет.
- Запрещено в этом PR:
  - деплой на сервер;
  - изменения SELinux, TLS, firewall и публикации :8000;
  - включение флага;
  - V14.6c, inference, publication.

## Review Focus

1. **Mapping отозван или перевыпущен между постановкой и захватом задачи.** Ожидание: `failed` с кодом `checksum_drift.mapping` или `mapping.not_approved`, без повторов и без результата. Тест — Task 5 `test_revoked_mapping_fails_closed`, Task 7 `test_drift_between_enqueue_and_claim`.
2. **Файл в quarantine подменён** (размер тот же, содержимое другое). Ожидание: `checksum_drift.asset` до разбора строк. Тест — Task 5 `test_asset_bytes_changed_fail_before_parse`.
3. **Значение group пустое или отсутствует в строке.** Ожидание: `schema.header_mismatch` для отсутствующей колонки; пустая строка — обычное значение группы, без исключения и без потери строки в учёте. Тест — Task 4 `test_empty_group_value_is_a_group`.
4. **Worker убит между `complete` и коммитом, или reaper сработал на живой задаче.** Ожидание: ровно одно терминальное состояние; поздний `complete` со старым `lease_token` отклоняется. Тест — Task 6 `test_stale_token_complete_rejected`, Task 7 `test_kill_and_reclaim_single_terminal_state`.
5. **Категория появилась только в validation/test.** Ожидание: она уходит в `__other__`, ошибки нет, checksum предобработки не зависит от неё. Тест — Task 3 `test_unseen_category_goes_to_other`.

---

## Файловая структура

| Файл | Ответственность |
|---|---|
| `backend/src/aegis_nexus/settings.py` (modify) | флаг, лимиты, путь к `ml_split_key` |
| `backend/src/aegis_nexus/ml_prepare/__init__.py` | экспорт `PrepareFailure`, `FAILURE_CODES` |
| `backend/src/aegis_nexus/ml_prepare/errors.py` | `PrepareFailure(code)`, `FAILURE_CODES`, `RETRYABLE_CODES` |
| `backend/src/aegis_nexus/ml_prepare/split.py` | HMAC-токены и распределение групп |
| `backend/src/aegis_nexus/ml_prepare/preprocess.py` | fit на train и `preprocessing_checksum` |
| `backend/src/aegis_nexus/ml_prepare/load.py` | потоковое чтение в колонки, сверка заголовка, лимит строк |
| `backend/src/aegis_nexus/ml_prepare/pipeline.py` | цепочка проверок, `run_prepare` → `PrepareResult` |
| `backend/src/aegis_nexus/canonical.py` (modify) | домены `PREP_CONFIG_DOMAIN`, `PREP_SPLIT_DOMAIN`, `PREP_PREPROCESSING_DOMAIN`, `PREP_RESULT_DOMAIN` |
| `migrations/0012_external_training_prep_worker.sql` | таблица, enum, функции, представление, роль |
| `backend/src/aegis_nexus/ml_worker.py` | цикл worker: claim → heartbeat → run → complete/fail |
| `backend/src/aegis_nexus/ml_prep_jobs.py` | серверная часть API: enqueue, list, get, cancel, аудит |
| `backend/src/aegis_nexus/routers/external_training.py` (modify) | 4 эндпоинта |
| `backend/src/aegis_nexus/routers/ml.py` (modify) | `approved_external.worker` |
| `backend/src/aegis_nexus/permissions.py` (modify) | `ML_EXTERNAL_PREP_RUN` (только Admin) |
| `backend/src/aegis_nexus/openapi-v1.7.json` | снимок 0.16.0-working |
| `frontend/contract/openapi-0.16.0-working.json`, `frontend/contract/permissions.json` | контракт |
| `frontend/src/api/schema.d.ts`, `endpoints.ts`, `contract.test.ts` | типы и contract tests |
| `compose.worker.yaml` | сервис `ml-worker` (не включается установщиком) |
| `backend/tests/test_ml_prepare_*.py`, `test_v14_6b_prep_migration.py`, `test_v14_6b_prep_worker_pg.py`, `test_v14_6b_prep_api.py`, `test_v14_6b_worker_config.py` | тесты |

---

### Task 1: Флаг, настройки и capability `worker`

**Files:**
- Modify: `backend/src/aegis_nexus/settings.py`, `backend/src/aegis_nexus/routers/ml.py:165-185`
- Test: `backend/tests/test_v14_6b_worker_config.py`

**Interfaces:**
- Produces:
  - `Settings.ml_worker_enabled: bool = False`;
  - `Settings.ml_worker_max_rows: int = 50_000` (1..50 000);
  - `Settings.ml_worker_timeout_seconds: int = 600` (1..600);
  - `Settings.ml_worker_lease_seconds: int = 120`;
  - `Settings.ml_worker_heartbeat_seconds: int = 30`;
  - `Settings.ml_worker_max_attempts: int = 3` (1..3);
  - `Settings.ml_split_key_file: Path | None = None`;
  - `Settings.ml_split_key() -> bytes` — ≥ 32 байт, иначе `ValueError`; файл задан, но отсутствует → `ValueError`;
  - `/ml-capabilities` → `approved_external.worker: bool` (= `settings.ml_worker_enabled`).

- [ ] **Step 1: Write failing tests**
```python
def test_worker_flag_defaults_to_false(): assert Settings().ml_worker_enabled is False
def test_worker_limits_defaults(): s = Settings(); assert (s.ml_worker_max_rows, s.ml_worker_timeout_seconds, s.ml_worker_lease_seconds, s.ml_worker_heartbeat_seconds, s.ml_worker_max_attempts) == (50_000, 600, 120, 30, 3)
def test_worker_limits_cannot_exceed_benchmark(): with pytest.raises(ValidationError): Settings(ml_worker_max_rows=50_001)
def test_split_key_must_be_32_bytes(tmp_path): (tmp_path/"k").write_bytes(b"x"*31); with pytest.raises(ValueError): Settings(ml_split_key_file=tmp_path/"k").ml_split_key()
def test_capabilities_expose_worker_flag_and_keep_training_off(client_as_viewer):
    body = client_as_viewer.get("/api/v1/ml-capabilities").json()["approved_external"]
    assert body == {"eligibility": True, "mapping": True, "worker": False, "training": False, "inference": False, "publication": False}
```
- [ ] **Step 2: Run** `cd backend && python -m pytest -q tests/test_v14_6b_worker_config.py`. Expected: FAIL (атрибутов нет).
- [ ] **Step 3: Implement** поля `Field(...)` с границами, `ml_split_key()` по образцу `ml_fingerprint_key()`, ключ `worker` в `ml_capabilities`.
- [ ] **Step 4: Run** тот же тест плюс `tests/test_ml_engine.py`. Expected: PASS; synthetic ML не затронут.
- [ ] **Step 5: Commit** `feat(v14.6b): worker flag (default off), limits and capability field`

### Task 2: Group split (`ml_prepare/split.py`, `errors.py`)

**Files:**
- Create: `backend/src/aegis_nexus/ml_prepare/__init__.py`, `errors.py`, `split.py`
- Test: `backend/tests/test_ml_prepare_split.py`

**Interfaces:**
- Produces:
  - `class PrepareFailure(Exception): code: str` — конструктор допускает только коды из `FAILURE_CODES`;
  - `FAILURE_CODES: frozenset[str]` — список из Global Constraints;
  - `RETRYABLE_CODES = frozenset({"lease_expired", "limits.memory", "internal_error"})`;
  - `group_token(key: bytes, organization_id: UUID, mapping_id: UUID, value: str) -> str`;
  - `part_for_share(share_before: float, train: float, validation: float) -> int` — 0, если `share_before < train`; 1, если `< validation`; иначе 2;
  - `assign_groups(groups: Sequence[str], *, key: bytes, organization_id: UUID, mapping_id: UUID, train: float, validation: float) -> SplitOutcome`;
  - `@dataclass(frozen=True) SplitOutcome`:
    - `part: array` — `array('b')` со значениями 0/1/2 по строкам;
    - `rows: tuple[int, int, int]`, `groups: tuple[int, int, int]`;
    - `overlap: int`;
    - `checksum: str` — `digest(PREP_SPLIT_DOMAIN, sorted (token, part))`;
  - `check_split(outcome: SplitOutcome, min_rows: tuple[int, int, int]) -> None` — бросает `PrepareFailure("split.group_overlap" | "split.min_rows")`.

- [ ] **Step 1: Write failing tests** (данные — генератор из `benchmarks/v14_6b/worker_benchmark.py`, `generate(n)["group"]`):
```python
@pytest.mark.parametrize("n", [384, 1_000, 10_000, 50_000])
def test_no_group_overlap_and_rows_add_up(n): o = assign_groups(gen(n), **K); assert o.overlap == 0 and sum(o.rows) == n
def test_384_rows_16_groups_matches_stage_1_2_expectation(): o = assign_groups(["g%02d" % (i // 24) for i in range(384)], **K); assert o.rows[1] == 48 and o.rows[0] in (264, 288) and sum(o.rows) == 384
@pytest.mark.parametrize("share,part", [(0.0, 0), (0.6999, 0), (0.70, 1), (0.8499, 1), (0.85, 2), (0.99, 2)])
def test_boundary_uses_share_before_group(share, part): assert part_for_share(share, 0.70, 0.85) == part
def test_order_depends_only_on_hmac(): assert assign_groups(g, **K).checksum == assign_groups(list(reversed(g)), **K).checksum
def test_different_key_changes_assignment(): assert assign_groups(g, **K).checksum != assign_groups(g, **{**K, "key": b"y"*32}).checksum
def test_eight_groups_of_24_fail_min_rows(): with pytest.raises(PrepareFailure) as e: check_split(assign_groups(["g%d" % (i // 24) for i in range(192)], **K), (200, 40, 40)); assert e.value.code == "split.min_rows"
def test_unknown_failure_code_rejected(): with pytest.raises(ValueError): PrepareFailure("whatever")
```
- [ ] **Step 2: Run** `python -m pytest -q tests/test_ml_prepare_split.py`. Expected: FAIL (ImportError).
- [ ] **Step 3: Implement.** Добавить в `canonical.py` четыре домена `aegis.ml.prep.{config,split,preprocessing,result}.v1`. Токен — `hmac.new(key, f"{organization_id}\x1f{mapping_id}\x1f{value}".encode(), sha256).hexdigest()`. Группы сортируются по токену; выборка — по `acc / total` с `<` против границ (как `worker_benchmark.group_split`).
- [ ] **Step 4: Run**. Expected: PASS.
- [ ] **Step 5: Commit** `feat(v14.6b): deterministic HMAC group split with overlap/min-rows invariants`

### Task 3: Предобработка (`ml_prepare/preprocess.py`)

**Files:**
- Create: `backend/src/aegis_nexus/ml_prepare/preprocess.py`
- Test: `backend/tests/test_ml_prepare_preprocess.py`

**Interfaces:**
- Consumes: `SplitOutcome.part` (Task 2); `ColumnData` (Task 4, ниже — тип объявлен здесь, чтобы задачи были независимы).
- Produces:
  - `@dataclass(frozen=True) ColumnData`:
    - `numeric: dict[str, array]` — `array('d')`, пропуск = `nan`;
    - `categorical: dict[str, list[str | None]]`;
    - `target: array`, `group: list[str]`;
  - `fit_preprocessing(data: ColumnData, part: array, transforms: Mapping[str, Mapping[str, Any]]) -> PreprocessingSummary`;
  - `@dataclass(frozen=True) PreprocessingSummary`:
    - `checksum: str`;
    - `design_width: int` = число numeric + Σ (уровни + 1 корзина `__other__`);
    - `levels_per_categorical: dict[str, int]`.

  Параметры (медианы, средние, уровни) существуют только внутри функции; наружу уходит только checksum.

- [ ] **Step 1: Write failing tests**
```python
def test_fit_uses_train_rows_only(): s1 = fit(data, part, T); data2 = mutate_rows(data, part, {1, 2}); assert fit(data2, part, T).checksum == s1.checksum
def test_nan_in_train_and_constant_column_do_not_fail(): s = fit(with_nan_and_constant_column(data), part, T); assert s.design_width == fit(data, part, T).design_width and len(s.checksum) == 64
def test_min_frequency_and_max_categories(): s = fit(cat_data(counts={"a": 10, "b": 5, "c": 4}), part_all_train, {"k": {"kind": "categorical", "missing": "category", "max_categories": 20, "min_frequency": 5}}); assert s.levels_per_categorical["k"] == 2
def test_unseen_category_goes_to_other(): assert fit(with_val_only_category(data), part, T).checksum == fit(data, part, T).checksum
def test_design_width_for_dataset2_shape(): assert fit(shape_27_numeric_plus_4_and_8_cats(), part, T).design_width == 27 + (4 + 1) + (8 + 1)
def test_checksum_is_deterministic_and_order_sensitive(): assert fit(data, part, T).checksum == fit(data, part, T).checksum != fit(data, part, reorder(T)).checksum
```
- [ ] **Step 2: Run** `python -m pytest -q tests/test_ml_prepare_preprocess.py`. Expected: FAIL.
- [ ] **Step 3: Implement.** `statistics.median`, `math.fsum`; `digest(PREP_PREPROCESSING_DOMAIN, {...})` с округлением float до 9 значащих цифр (как `canonical` в benchmark). Порядок колонок — порядок mapping.
- [ ] **Step 4: Run**. Expected: PASS.
- [ ] **Step 5: Commit** `feat(v14.6b): train-only preprocessing fit with checksum (no values persisted)`

### Task 4: Потоковая загрузка (`ml_prepare/load.py`)

**Files:**
- Create: `backend/src/aegis_nexus/ml_prepare/load.py`
- Test: `backend/tests/test_ml_prepare_load.py` (fixtures — синтетические CSV/NDJSON в `tmp_path`)

**Interfaces:**
- Consumes: `records_for_asset(path, asset_format)`, `typed_csv_records(records)` (`external_dataset_readers.py:183`, `external_dataset_profiling.py:174`); `normalize_column_names` (`external_dataset_profiling.py:116`); `ColumnData` (Task 3).
- Produces: `load_columns(path: Path, asset_format: str, *, profile_columns: Sequence[str], roles: Mapping[str, str], feature_types: Mapping[str, str], target: str, group: str, max_rows: int) -> tuple[ColumnData, int]`, где второе значение — `rows_read`. Бросает:
  - `PrepareFailure("schema.header_mismatch")`, если нормализованные имена ≠ `profile_columns` по набору и порядку;
  - `PrepareFailure("limits.rows_exceeded")` на строке `max_rows + 1` — без частичного результата.

  Материализуются только колонки ролей feature/target/group.

- [ ] **Step 1: Write failing tests**
```python
def test_reads_only_feature_target_group_columns(): data, n = load(...); assert set(data.numeric) | set(data.categorical) == FEATURES and n == 384
def test_header_mismatch_extra_missing_reordered(): for variant in (extra, missing, reordered): with pytest.raises(PrepareFailure, match="schema.header_mismatch"): load(variant)
def test_bom_and_crlf_accepted(): assert load(bom_crlf_csv)[1] == 384
def test_rows_exceeded_is_all_or_nothing(): with pytest.raises(PrepareFailure) as e: load(csv_with(50_001), max_rows=50_000); assert e.value.code == "limits.rows_exceeded"
def test_empty_group_value_is_a_group(): data, n = load(csv_with_empty_group_rows); assert n == 384 and "" in set(data.group)
def test_streaming_memory_50k(): assert peak_rss_delta_mib(lambda: load(csv_50k)) < 64   # resource.getrusage в подпроцессе
```
- [ ] **Step 2: Run**. Expected: FAIL.
- [ ] **Step 3: Implement.** Для CSV — `typed_csv_records(records_for_asset(...))`. Заголовок берётся из первого record через `normalize_column_names(list(record))`. Числа — `float(v)` или `nan` для `None`/`""`; категории — `str(v)` или `None`; target `None` → `PrepareFailure("accounting.row_count_mismatch")` (профиль гарантирует 0 пропусков в target).
- [ ] **Step 4: Run**. Expected: PASS.
- [ ] **Step 5: Commit** `feat(v14.6b): streaming columnar loader with header check and row cap`

### Task 5: Конвейер и цепочка проверок (`ml_prepare/pipeline.py`)

**Files:**
- Create: `backend/src/aegis_nexus/ml_prepare/pipeline.py`
- Test: `backend/tests/test_ml_prepare_pipeline.py`

**Interfaces:**
- Consumes: Tasks 2–4; `digest`/`FEATURE_MAPPING_DOMAIN` (`canonical.py`); `verify_quarantined_file` (`external_dataset_profiling.py:104`).
- Produces:
  - `@dataclass(frozen=True) PrepJobInput` — `job_id, organization_id, mapping_id, row_count, asset_format, path, mapping_document: dict, pinned: PinnedChecksums, current: PinnedChecksums, config: dict, config_checksum: str`;
  - `@dataclass(frozen=True) PinnedChecksums` — `mapping, profile, policy_snapshot, asset: str`;
  - `build_config(*, settings: Settings, mapping_document: dict) -> tuple[dict, str]`. Config: `{"implementation": "prep-python-1", "python": "3.13", "split": {...из mapping}, "limits": {"max_rows": ..., "timeout_s": ...}}`; checksum — `digest(PREP_CONFIG_DOMAIN, config)`;
  - `run_prepare(job: PrepJobInput, *, split_key: bytes, max_rows: int) -> dict`. Возвращает `result` строго формы:
    `{"rows_read", "rows": {"train","validation","test"}, "excluded": {}, "groups": {"total","train","validation","test"}, "group_overlap": 0, "design_width", "levels_per_categorical", "split_checksum", "preprocessing_checksum", "config_checksum", "result_checksum"}`;
  - порядок проверок по дизайну §4.1:
    1. `pinned == current` поэлементно, иначе `checksum_drift.<поле>`;
    2. пересчёт `mapping_checksum` из документа, иначе `checksum_drift.mapping`;
    3. пересчёт `config_checksum`, иначе `checksum_drift.config`;
    4. SHA-256 файла, иначе `checksum_drift.asset`;

    затем загрузка; затем `rows_read == row_count`, иначе `accounting.row_count_mismatch`; split; `check_split`; предобработка; `sum(rows) + sum(excluded) == rows_read`, иначе `accounting.sum_mismatch`.

- [ ] **Step 1: Write failing tests**
```python
def test_happy_path_dataset2_shape(): r = run(job_384); assert r["rows_read"] == 384 and sum(r["rows"].values()) == 384 and r["group_overlap"] == 0 and r["rows"]["validation"] == 48
@pytest.mark.parametrize("field", ["mapping", "profile", "policy_snapshot", "asset"])
def test_pinned_vs_current_drift(field): with pytest.raises(PrepareFailure) as e: run(drift(job_384, field)); assert e.value.code == f"checksum_drift.{field}"
def test_revoked_mapping_fails_closed(): with pytest.raises(PrepareFailure, match="checksum_drift.mapping"): run(replace(job_384, current=replace(job_384.current, mapping="0" * 64)))
def test_tampered_mapping_document(): with pytest.raises(PrepareFailure, match="checksum_drift.mapping"): run(edit_doc(job_384))
def test_asset_bytes_changed_fail_before_parse(monkeypatch): spy = spy_on(load_columns); with pytest.raises(PrepareFailure, match="checksum_drift.asset"): run(swap_bytes(job_384)); assert spy.calls == 0
def test_row_count_mismatch(): with pytest.raises(PrepareFailure, match="accounting.row_count_mismatch"): run(replace(job_384, row_count=383))
def test_deterministic_across_hashseed(): assert {subprocess_result(seed)["result_checksum"] for seed in ("0", "1", "random")} == {one}
def test_result_contains_no_dataset_values(): assert all_leaves_are_numbers_or_hex_or_known_keys(run(job_384))   # TEST_PLAN U10
def test_config_checksum_changes_with_implementation_or_limits(): base = build_config(settings=S, mapping_document=D)[1]; assert base != build_config(settings=S.model_copy(update={"ml_worker_max_rows": 10_000}), mapping_document=D)[1]
```
- [ ] **Step 2: Run**. Expected: FAIL.
- [ ] **Step 3: Implement** `run_prepare`, `build_config` по интерфейсу выше. `result_checksum = digest(PREP_RESULT_DOMAIN, result without result_checksum)`.
- [ ] **Step 4: Run** `python -m pytest -q tests/test_ml_prepare_*.py`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(v14.6b): fail-closed prepare pipeline with checksum chain and row accounting`

### Task 6: Миграция `0012` — очередь, функции, роль

**Files:**
- Create: `migrations/0012_external_training_prep_worker.sql`
- Test: `backend/tests/test_v14_6b_prep_migration.py` (статика), `backend/tests/test_v14_6b_prep_worker_pg.py` (PG, `AEGIS_TEST_PG_DSN`; список `MIGRATIONS` как в `test_external_training_api.py:24` плюс `0012`)

**Interfaces:**
- Produces (SQL):
  - `CREATE TYPE ml_prep_job_status AS ENUM ('queued','running','succeeded','failed','cancelled')`;
  - таблица `ml_training_prep_job` — колонки по дизайну §2. `CHECK`: `succeeded ⇒ result, result_checksum NOT NULL`; `failed ⇒ failure_code NOT NULL`; `max_attempts BETWEEN 1 AND 3`. Частичный уникальный индекс `(dataset_version_id, mapping_id) WHERE status IN ('queued','running')`;
  - функции — все `SECURITY DEFINER SET search_path = pg_catalog, public`:
    - `ml_prep_job_enqueue(p_org uuid, p_version uuid, p_mapping uuid, p_user uuid, p_config jsonb, p_config_checksum text) RETURNS uuid` — проверяет `ml_external_training_blockers` = ∅, mapping `approved`, `policy_snapshot` действителен; закрепляет 4 checksum;
    - `ml_prep_job_claim(p_worker text, p_lease_seconds int) RETURNS TABLE(job_id uuid, lease_token uuid)` — `FOR UPDATE SKIP LOCKED`, `attempt += 1`;
    - `ml_prep_job_heartbeat(p_job uuid, p_token uuid, p_lease_seconds int) RETURNS boolean`;
    - `ml_prep_job_complete(p_job uuid, p_token uuid, p_result jsonb, p_result_checksum text) RETURNS boolean`;
    - `ml_prep_job_fail(p_job uuid, p_token uuid, p_code text) RETURNS boolean` — код из закрытого списка, иначе исключение; повторяемый код при `attempt < max_attempts` → `queued`;
    - `ml_prep_job_reap() RETURNS int`;
    - claim, complete, fail и reap пишут `audit_event` (actor NULL, `correlation_id = 'worker:' || job_id`) — см. Task 8;
    - `ml_prep_job_cancel(p_job uuid, p_org uuid, p_user uuid) RETURNS boolean` — только `queued`;
  - триггер запрета недопустимых переходов и изменения терминальных строк;
  - представление `ml_worker_job_input_v` — только колонки дизайна §1.2, только `status='running'`;
  - роль: `DO $$ … CREATE ROLE aegis_worker NOLOGIN NOINHERIT` (если отсутствует); пароль и LOGIN выдаются установщиком в Stage 2C, не здесь;
  - гранты:
    - `aegis_worker`: только `EXECUTE` на claim/heartbeat/complete/fail/reap и `SELECT` на представление; `REVOKE ALL` на всё остальное в `public`;
    - `aegis_app`: `EXECUTE` на enqueue/cancel/reap, `SELECT` на `ml_training_prep_job`.
  - `INSERT INTO schema_migrations … ('0012', 'V14.6b external training prepare worker')`.

- [ ] **Step 1: Write failing static tests** — по образцу `test_v14_6a_mapping_migration.py`:
  - `test_0012_is_transactional_forward_only_and_registered`;
  - `test_0012_follows_0011_and_earlier_untouched`;
  - `test_0012_creates_only_prep_objects` — новые таблицы = `{"ml_training_prep_job"}`; нет `ALTER TABLE` и нет упоминания `ml_training_run` вне комментариев;
  - `test_0012_guard_of_ml_training_run_is_not_redefined` — нет `ml_training_run_eligibility_guard` и `ml_training_run_update_guard`.
- [ ] **Step 2: Write failing PG tests** (TEST_PLAN D1–D9):
  - `test_migration_idempotent_registry`;
  - `test_worker_role_has_no_table_dml` — `has_table_privilege('aegis_worker', t, 'INSERT,UPDATE,DELETE')` false для всех таблиц `public`;
  - `test_worker_cannot_read_users_audit_sessions`;
  - `test_app_cannot_claim`;
  - `test_enqueue_requires_approved_mapping_and_no_blockers`;
  - `test_invalid_transition_and_terminal_immutable`;
  - `test_concurrent_claim_skip_locked_single_winner` — два соединения;
  - `test_stale_token_complete_rejected`;
  - `test_reaper_requeues_then_fails_lease_expired`;
  - `test_nonretryable_code_is_terminal_on_first_attempt`;
  - `test_ml_training_run_insert_still_rejected_for_every_role`.
- [ ] **Step 3: Run** `python -m pytest -q tests/test_v14_6b_prep_migration.py tests/test_v14_6b_prep_worker_pg.py` (с `AEGIS_TEST_PG_DSN`). Expected: FAIL.
- [ ] **Step 4: Implement** `0012` по интерфейсу; блок `BEGIN; … COMMIT;` как в 0009.
- [ ] **Step 5: Run** все тесты миграций и `test_external_training_api.py`. Expected: PASS; 0009/0010/0011 не затронуты.
- [ ] **Step 6: Commit** `feat(v14.6b): migration 0012 — prep job queue, lease functions, aegis_worker role (no DML)`

### Task 7: Процесс worker (`ml_worker.py`)

**Files:**
- Create: `backend/src/aegis_nexus/ml_worker.py`
- Test: `backend/tests/test_v14_6b_prep_worker_pg.py` (дополнение), `backend/tests/test_v14_6b_worker_config.py` (дополнение)

**Interfaces:**
- Consumes: функции `0012`; `run_prepare`, `build_config`, `PrepareFailure`, `RETRYABLE_CODES`; `Settings`.
- Produces:
  - `main(argv: list[str] | None = None) -> int` — `python -m aegis_nexus.ml_worker`;
  - `run_once(engine, settings, *, worker_id: str) -> str | None` — выполняет одну задачу, возвращает итоговый статус или `None`, если очередь пуста;
  - `network_isolated() -> bool` — `socket.getaddrinfo("github.com", 443)` должен падать, а TCP к `1.1.1.1:443` за 1 с — не устанавливаться;
  - файл здоровья `/tmp/aegis-worker.alive`, mtime ≤ 2 × heartbeat.

  При `ml_worker_enabled = False` → `return 0` без подключения к БД. При `not network_isolated()` → `return 3`. Таймаут задачи — `signal.alarm(ml_worker_timeout_seconds)` → `limits.timeout`. `MemoryError` → `limits.memory`. Heartbeat — поток каждые 30 с; если продление не удалось, ставится флаг остановки и результат отбрасывается.

- [ ] **Step 1: Write failing tests**
  - `test_disabled_flag_exits_zero_without_db` — монкипатч engine, который бросает при обращении;
  - `test_refuses_to_start_with_network` — монкипатч `network_isolated` → False ⇒ код 3;
  - PG:
    - `test_end_to_end_prepare_synthetic` (I1): синтетический CSV → профиль → два approver версии → mapping → два approver mapping → enqueue → `run_once` → `succeeded`, сумма строк = `row_count`, `group_overlap = 0`;
    - `test_drift_between_enqueue_and_claim` (I2): отзыв mapping через `ml_feature_mapping_revoke` между enqueue и `run_once` → `failed`, `checksum_drift.mapping`, `attempt == 1`;
    - `test_kill_and_reclaim_single_terminal_state` (I3): claim без complete, сдвиг `lease_expires_at` в прошлое, `ml_prep_job_reap()`, повторный `run_once` → одна строка, `succeeded`, `attempt == 2`;
    - `test_ml_training_run_stays_empty` — `count(*) = 0` после всех сценариев.
- [ ] **Step 2: Run**. Expected: FAIL.
- [ ] **Step 3: Implement** `main`, `run_once`, `network_isolated`. Соединение — от имени роли из `AEGIS_DB_USER` (в тестах — `aegis_worker` с LOGIN, выданным фикстурой).
- [ ] **Step 4: Run**. Expected: PASS.
- [ ] **Step 5: Commit** `feat(v14.6b): prepare worker process — lease, heartbeat, timeout, fail-closed; disabled by default`

### Task 8: API, RBAC, аудит, OpenAPI `0.16.0-working`

**Files:**
- Create: `backend/src/aegis_nexus/ml_prep_jobs.py`, `backend/src/aegis_nexus/openapi-v1.7.json`
- Modify: `backend/src/aegis_nexus/permissions.py` (новое `ML_EXTERNAL_PREP_RUN = "ml_external_prep:run"`, только в `_ADMIN_PERMISSIONS` — через `frozenset(Permission)` автоматически; в остальные роли не добавлять), `backend/src/aegis_nexus/routers/external_training.py`, `compose.backend.yaml` (только `AEGIS_APP_VERSION: 0.16.0-working`), `backend/tests/test_openapi_contract.py`
- Test: `backend/tests/test_v14_6b_prep_api.py`

**Interfaces:**
- Consumes: `ml_prep_job_enqueue/cancel` (Task 6), `build_config` (Task 5), `append_audit(...)` (`audit.py:18`).
- Produces (точные пути из дизайна §5):
  - `POST /api/v1/ml/external-training/dataset-versions/{version_id}/preparations` — тело `{"mapping_id": uuid}`, 201 → `PrepJobRead`; 403 `ml.worker.disabled`, если флаг выключен; 409 `ml.prep.active_exists`; 422 при блокерах или не-approved mapping;
  - `GET …/dataset-versions/{version_id}/preparations` → `PrepJobPage` (`items, total, limit, offset`);
  - `GET /api/v1/ml/external-training/preparations/{job_id}` → `PrepJobRead`;
  - `POST /api/v1/ml/external-training/preparations/{job_id}/cancel` → `PrepJobRead`; 409, если статус не `queued`;
  - `PrepJobRead` (`extra="forbid"`): `id, dataset_version_id, mapping_id, status, attempt, max_attempts, mapping_checksum, profile_checksum, policy_snapshot_checksum, asset_sha256, config_checksum, result (PrepResult | null), result_checksum, failure_code, requested_by, created_at, started_at, finished_at`. В ответах нет `lease_token`, `lease_owner`, путей и `storage_key`;
  - аудит: `ml.external_training.prep_job.{enqueue,cancel}` — из API через `append_audit`. `{claim,complete,fail,lease_expired}` пишут SQL-функции Task 6 в `audit_event` с `actor_user_id = NULL`, `actor_role = NULL`, `correlation_id = 'worker:' || job_id`, `details` — только `{job_id, attempt, code, checksum}` (по образцу 0009:569).
- [ ] **Step 1: Write failing tests**
  - `test_enqueue_forbidden_when_flag_off` (403 `ml.worker.disabled`);
  - `test_enqueue_requires_admin_permission` — Analyst/Viewer → 403 (S5);
  - `test_author_of_mapping_may_enqueue`;
  - `test_second_active_job_conflicts`;
  - `test_read_models_hide_lease_and_paths` — ключей `lease_token`, `lease_owner`, `storage_key` в JSON нет;
  - `test_audit_has_no_values` (S6);
  - `test_v14_6b_contract_is_additive` — все пути и схемы 0.15.1 присутствуют без изменений; 4 новых пути; `info.version == "0.16.0-working"`;
  - обновить `test_v14_6a1_runtime_snapshot_matches_application` на `openapi-v1.7.json`.
- [ ] **Step 2: Run**. Expected: FAIL.
- [ ] **Step 3: Implement** роутер и сервис; сгенерировать `openapi-v1.7.json` из `app.openapi()`; повысить `app_version` до `0.16.0-working`; выполнить `python scripts/check_openapi_contract.py` и `python scripts/export_frontend_permissions.py`.
- [ ] **Step 4: Run** `python -m pytest -q tests`. Expected: PASS, включая `test_frontend_permissions_sync` после Task 9.
- [ ] **Step 5: Commit** `feat(v14.6b): additive prepare-job API (0.16.0-working), ml_external_prep:run, audit`

### Task 9: Контракт и типы frontend

**Files:**
- Create: `frontend/contract/openapi-0.16.0-working.json` (копия `openapi-v1.7.json`)
- Modify:
  - `frontend/package.json` (`gen:api` → `contract/openapi-0.16.0-working.json`; `version` не трогать — UI не меняется);
  - `frontend/src/api/schema.d.ts` (сгенерировать);
  - `frontend/src/api/contractVersion.ts`;
  - `frontend/src/api/endpoints.ts` — 4 записи с методом, путём и заголовками, без вызовов из UI;
  - `frontend/src/api/contract.test.ts`;
  - `frontend/contract/permissions.json`.
- Test: `frontend/src/api/contract.test.ts`, `backend/tests/test_frontend_contract_sync.py`

**Interfaces:**
- Consumes: OpenAPI из Task 8.
- Produces: TS-типы `PrepJobRead`, `PrepJobPage`, `PrepJobCreate`. UI не меняется: экраны появятся в отдельном PR после развёртывания.

- [ ] **Step 1: Write failing contract test** — по одному на каждый новый запрос: метод, URL, payload `{"mapping_id": ...}`; неизвестные поля запрещены.
- [ ] **Step 2: Run** `cd frontend && npm ci && npm run gen:api && npm run test`. Expected: FAIL до добавления endpoints.
- [ ] **Step 3: Implement** записи в `endpoints.ts`; обновить версию контракта.
- [ ] **Step 4: Run** `npm run test && npm run build`, затем `cd ../backend && python -m pytest -q tests/test_frontend_contract_sync.py tests/test_frontend_permissions_sync.py`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(v14.6b): frontend contract 0.16.0-working types and contract tests (no UI change)`

### Task 10: Compose-конфигурация worker (не подключается) и проверка конфигурации

**Files:**
- Create: `compose.worker.yaml`
- Test: `backend/tests/test_v14_6b_worker_config.py` (дополнение)

**Interfaces:**
- Produces: сервис `ml-worker`, `container_name: aegis-ml-worker`, `image: aegis-nexus-api:0.16.0-working`, `command: ["python", "-m", "aegis_nexus.ml_worker"]`, `profiles: ["worker"]` — не стартует без `--profile worker`.

- [ ] **Step 1: Write failing tests** — разбирают YAML через `yaml.safe_load` и проверяют (S1–S3):
  - `networks == ["aegis-internal"]`, `ports` отсутствуют, `aegis-edge` отсутствует;
  - `read_only: true`, `cap_drop: [ALL]`, `security_opt` содержит `no-new-privileges:true`, `user: "10001:10001"`, `init: true`;
  - `cpus: 1.0`, `mem_limit: 512m`, `memswap_limit: 512m`, `pids_limit: 64`, tmpfs `/tmp:size=64m`;
  - quarantine смонтирован `:ro`; `/opt/aegis-nexus/import` не смонтирован;
  - secrets ⊆ `{worker_db_password, ml_split_key}`, без `app_db_password` и `ml_fingerprint_key`;
  - `AEGIS_ML_WORKER_ENABLED: "false"`, `OMP_NUM_THREADS: "1"`;
  - `profiles == ["worker"]`;
  - установщики `install_v14*.sh` не упоминают `compose.worker.yaml`.
- [ ] **Step 2: Run**. Expected: FAIL.
- [ ] **Step 3: Implement** `compose.worker.yaml`. Метку quarantine (`:ro` против `:ro,z`) выбрать по решению SELinux в Stage 2C: в этом PR `:ro`, с комментарием-ссылкой на `STAGE2A_REPORT.md` SE3.
- [ ] **Step 4: Run** полный backend pytest, frontend test+build. Expected: PASS; CI — 7 jobs зелёные.
- [ ] **Step 5: Commit** `chore(v14.6b): worker compose definition behind 'worker' profile (not installed)`

---

## Завершение (после Task 10)

- [ ] `python -m pytest -q tests` в `backend` (с `AEGIS_TEST_PG_DSN`), `npm ci && npm run test && npm run build` в `frontend`. Все тесты проходят.
- [ ] `docs/v14_6b/RELEASE_NOTES_V14_6B.md`: изменения, флаг выключен, миграция 0012, план Stage 2C (SELinux → деплой worker с флагом `false` → включение по отдельному решению PL).
- [ ] PR в `main` из ветки `feat/v14-6b-prepare-worker`. В описании: таблица соответствия TEST_PLAN ID ↔ тесты; подтверждение, что guard `ml_training_run` не тронут. **Без merge и deploy** до решения PL.
