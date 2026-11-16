# CHANGELOG V14.6b Stage 2B — API/contract 0.16.0-working, frontend 0.5.0-working

External dataset **preparation** worker (prepare only). No model is trained: `training_enabled` stays
`false`, external training, inference and publication stay absent, `synthetic_only` is unchanged and the
`ml_training_run` guard from 0009 is untouched. The worker is **off by default**
(`AEGIS_ML_WORKER_ENABLED=false`) and is not part of the default compose stack or of any installer.

## Database — migration `0012_external_training_prep_worker.sql` (forward-only)

- Queue table `ml_training_prep_job` (`queued → running → succeeded | failed | cancelled`): pinned
  checksums of mapping, profile, policy snapshot, quarantined file and config; `attempt ≤ max_attempts ≤ 3`;
  lease owner/token/expiry and heartbeat; result is aggregates + checksums only (≤ 16 KB) and must satisfy
  the accounting contract (parts + excluded = rows read = profiled row count, group overlap 0);
  failure codes restricted to a closed list of 19.
- At most one active (`queued`/`running`) job per dataset version + mapping (partial unique index).
- Terminal rows are immutable; DELETE is refused; inserts only through `ml_prep_job_enqueue`.
- Role `aegis_worker` (`NOLOGIN NOINHERIT`; activation is a separate approved step) has **no privilege on
  any table or sequence** — not even SELECT. It may only EXECUTE `ml_prep_job_claim`, `_heartbeat`,
  `_input`, `_complete`, `_fail` and `_reap` (design §1.2).
- `ml_prep_job_input(job_id, lease_token)` (SECURITY DEFINER) is the worker's only read path: it returns
  the inputs of that one job — pinned/current checksums, mapping document, profiled column names, row
  count, storage key, format, organization and mapping ids, plus the governance metadata the policy-snapshot
  checksum is recomputed from — and NULL unless the job is `running`, the token matches and the lease is
  still valid.
- `aegis_app`: SELECT on the queue, EXECUTE on enqueue/cancel/reap only.
- SECURITY DEFINER functions with `search_path = pg_catalog, public`, `REVOKE ... FROM PUBLIC`.
- Audit `ml.external_training.prep_job.{enqueue,cancel,claim,complete,fail,lease_expired}` with ids,
  status, attempt, code and checksums — no dataset values, column values or group values.

## Worker — `python -m aegis_nexus.ml_worker`

- Exit 0 without touching the database when the flag is off; exit 3 if the internet is reachable; exit 4
  without a split key (`AEGIS_ML_SPLIT_KEY_FILE`, ≥ 32 bytes, distinct from the fingerprint key).
- Claim with `FOR UPDATE SKIP LOCKED`, lease 120 s, heartbeat 30 s, reaper, at most 3 attempts; retryable
  codes `lease_expired`, `limits.memory`, `internal_error`. A lost lease discards the result.
- Job input only via `ml_prep_job_input`; a NULL answer (lease lost) discards the run.
- Fail-closed chain before reading the file: mapping status → pinned vs current checksums → recomputed
  mapping digest → config → eligibility blockers → SHA-256 of the quarantined file.
- Group split by HMAC-SHA256 order of `graph_instance_id`/group values (70/15/15 by row share before the
  group), overlap must be 0; preprocessing fitted on train only (numeric median/mean/zero + zscore/minmax,
  categorical with `__other__`, boolean).
- Limits: 50 000 rows, 600 s (SIGALRM), optional address-space cap; container limits below.

## API 0.16.0-working (additive only)

| Method | Path | Permission |
|---|---|---|
| POST | `/api/v1/ml/external-training/dataset-versions/{version_id}/preparations` | `ml_external_prep:run` (Admin) |
| GET | `/api/v1/ml/external-training/dataset-versions/{version_id}/preparations` | `ml_external_training:read` |
| GET | `/api/v1/ml/external-training/preparations/{job_id}` | `ml_external_training:read` |
| POST | `/api/v1/ml/external-training/preparations/{job_id}/cancel` | `ml_external_prep:run` (Admin) |

Problem codes: `ml.worker.disabled` (403), `ml.prep_job.mapping_not_approved`,
`ml.prep_job.mapping_unsupported`, `ml.prep_job.policy_snapshot_stale`, `ml.prep_job.active_exists`,
`ml.prep_job.not_cancellable`, `ml.prep_job.policy_violation` (409), `ml.prep_job.not_found` (404).
`ml-capabilities.approved_external.worker` reflects the flag. All 0.15.1 operations and schemas are
byte-identical (checked by `test_v14_6b_contract_is_additive_over_v1_6`), so frontend 0.4.1 keeps working.

## Compose — `compose.worker.yaml` (profile `worker`, not started by default)

Internal network only, no ports, quarantine read-only, read-only root FS, tmpfs `/tmp` 64 MiB,
`cap_drop: ALL`, `no-new-privileges`, user `10001:10001`, 1 CPU, 512 MiB without swap, `pids_limit: 64`,
secrets `worker_db_password` and `ml_split_key` only, `AEGIS_ML_WORKER_ENABLED: "false"`.

## Frontend 0.5.0-working

Card «Подготовка данных (не обучение)» on approved versions: list of prepare jobs with status, attempt,
row/group aggregates and failure reason; «Поставить задачу подготовки» and cancel only for Admin (disabled
while the worker is off); no training, inference or publication buttons.

## Not changed

Migrations 0001–0011, IMPACT-1.0, synthetic ML, Feature Mapping policy, installers, TLS, SELinux, firewall,
port 8000 publication, server runtime.

## Stage 2C, C0 — deployment tooling (no deploy)

Implements `docs/v14_6b/STAGE2C_DEPLOYMENT_PLAN.md` §2. Nothing was installed, activated or changed on
the server; Docker, SELinux, firewall and the worker flag are untouched.

| # | Change |
|---|---|
| C0.1 | `install_v14_6b.sh` (`--preflight`, `--dry-run`, install) and `README_RELEASE_V14_6B.md`: 0.15.1 → 0.16.0 with 0012; the worker is never installed (no `compose.worker.yaml`, flag must be false/absent, no worker container, role NOLOGIN) |
| C0.2 | `scripts/v14_6b_release_checks.sql`: read-only aggregate checks after 0012 |
| C0.3 | CI job *Release · 0.15.1 on the 0012 schema*: the `v0.15.1-working` image and its smokes on 0001–0012; `pg_dump` proves 0012 is additive |
| C0.4 | `scripts/v14_6b_worker_activate.sh --check/--prepare/--enable/--disable`; `--disable` cancels queued jobs by default (`--actor <admin>`) or keeps them with `--keep-queued`; graceful drain by SIGTERM (new worker handling: finish the running job, claim nothing more); explicit reaper; NOLOGIN only at `running = 0`. Helper `scripts/v14_6b_role_password.py` (SCRAM verifier) |
| C0.5 | `scripts/v14_6b_prepare_smoke.py --phase enqueue / verify` through `:8080` (D3) |
| C0.6 | quarantine mounted with the shared label `:z` (API `rw`, worker `ro`) |
| C0.7 | `split_key_id` (SHA-256 of a domain and the key) pinned in the job `config` by the API (`AEGIS_ML_SPLIT_KEY_ID`, fail-closed), recomputed by the worker at start (exit 4 before any database engine when the configured ID is missing, invalid or different) and per job (`checksum_drift.config`); helper `scripts/v14_6b_split_key_id.py` |
| C0.8 | one `.env` parameter `AEGIS_ML_WORKER_ENABLED` (and `AEGIS_ML_SPLIT_KEY_ID`) for the API and the worker |

API behaviour change: with the flag on but without a valid `AEGIS_ML_SPLIT_KEY_ID`, enqueue answers
403 `ml.worker.disabled` and `approved_external.worker` is `false`. The OpenAPI contract is unchanged
(job `config` is not exposed). The image tag stays `0.16.0-working` (never deployed); the release is pinned
by commit SHA.
