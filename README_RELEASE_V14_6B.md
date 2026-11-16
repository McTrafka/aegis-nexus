# AEGIS NEXUS V14.6b release — API 0.16.0-working, frontend 0.5.0-working (Stage 2C, C1)

Status: **tooling only (C0)**. Deploying this release is stage **C1** of
`docs/v14_6b/STAGE2C_DEPLOYMENT_PLAN.md` and needs a separate Project Lead decision.
Activating the prepare worker (C3/C4) is a further, separate decision and needs Docker
SELinux support (C2) first. V14.6c (training on external data) is not part of this release.

## What changes

### API 0.16.0-working (V14.6b Stage 2B, PR #43, plus Stage 2C C0)
- Prepare jobs for approved, supported feature mappings (group split, train-only
  preprocessing, row accounting). **Data preparation only: no model is trained**;
  `ml_training_run` keeps its 0009 guard and stays empty.
- Endpoints: `POST/GET /api/v1/ml/external-training/dataset-versions/{version_id}/preparations`,
  `GET /api/v1/ml/external-training/preparations/{job_id}`, `POST …/preparations/{job_id}/cancel`.
- Off by default. Enqueue answers **403 `ml.worker.disabled`** unless
  `AEGIS_ML_WORKER_ENABLED=true` **and** a valid `AEGIS_ML_SPLIT_KEY_ID` are set (C0.7, C0.8).
  `approved_external.worker` in `/api/v1/ml-capabilities` reports exactly that.
- C0.7 split key ID: `split_key_id = SHA-256("aegis.ml.prep.split-key-id.v1" ‖ 0x1F ‖ key)`.
  The API pins it in every job `config` (so it is part of `config_checksum`) and never sees
  the key. The worker recomputes it from `secrets/ml_split_key` at start and fails closed
  (exit 4, before any database connection) when `AEGIS_ML_SPLIT_KEY_ID` is missing, invalid or
  different; and again in every job (`checksum_drift.config`, no retry).
- C0.8: the API (`compose.backend.yaml`) and the worker (`compose.worker.yaml`) read the same
  `.env` parameters `AEGIS_ML_WORKER_ENABLED` and `AEGIS_ML_SPLIT_KEY_ID`.
- C0.6: the quarantine is mounted with the shared SELinux label `:z` (API `rw`, worker `ro`).
  It has no effect until Docker SELinux support is enabled (C2).

### Database — `0012_external_training_prep_worker.sql` (forward-only)
Queue table `ml_training_prep_job` with guards, SECURITY DEFINER lease functions, audit, and the
role `aegis_worker` created **NOLOGIN** with no table privileges and EXECUTE on exactly six
functions. Nothing is backfilled; approved versions and approved mappings are not touched.

### Frontend 0.5.0-working
Card «Подготовка данных (не обучение)» with a "worker disabled" state; the enqueue button is
inactive while `approved_external.worker = false`.

## Deployment (C1, after a Project Lead decision)

Baseline: the installed V14.6a.1 release, tag `v0.15.1-working`
(`80f23981ddd5fe2f5df15f8f43407a3a7d12e962`; API 0.15.1-working, migrations 0001–0011).

```bash
cd /opt/aegis-nexus
sudo git fetch --prune origin
RELEASE=<full merge commit SHA of the approved release on main>
BASELINE=$(git rev-parse HEAD)          # expected 80f23981ddd5fe2f5df15f8f43407a3a7d12e962
sudo sh -c "git show $RELEASE:install_v14_6b.sh > /root/install_v14_6b.sh"

# 1. read-only preflight
sudo AEGIS_RELEASE_COMMIT="$RELEASE" AEGIS_BASELINE_COMMIT="$BASELINE" bash /root/install_v14_6b.sh --preflight

# 2. read-only dry run: preflight + the exact list of actions (backup paths, rollback tags,
#    migration sha256, compose files), nothing is changed
sudo AEGIS_RELEASE_COMMIT="$RELEASE" AEGIS_BASELINE_COMMIT="$BASELINE" bash /root/install_v14_6b.sh --dry-run

# 3. installation, detached
sudo AEGIS_RELEASE_COMMIT="$RELEASE" AEGIS_BASELINE_COMMIT="$BASELINE" \
    nohup setsid bash /root/install_v14_6b.sh > /root/install_v14_6b.log 2>&1 &
pgrep -af install_v14_6b.sh; tail -f /root/install_v14_6b.log

# 4. release smoke (read-only for governed data; ids printed by the installer)
AEGIS_SMOKE_USER=<admin> AEGIS_SMOKE_EXPECT_APPROVED=<n> AEGIS_SMOKE_EXPECT_VERSION_IDS=<ids> \
    bash scripts/run_v14_6a_release_smoke.sh

# 5. worker state (read-only): expects "disabled"
sudo bash scripts/v14_6b_worker_activate.sh --check
```

**Preconditions checked by the installer:** release on `origin/main`, installer identical to
the release blob, baseline = `HEAD` on `origin/main`, clean worktree, migrations 0001–0011
registered, API 0.15.1-working healthy, **no `aegis-ml-worker` container**,
**`AEGIS_ML_WORKER_ENABLED` false or absent in `.env`**, secrets `postgres_admin_password`,
`app_db_password`, `ml_fingerprint_key`, `ml_training_run = 0`, ≥ 10 GiB free for backups and
Docker. Docker without SELinux support is a warning only (C1 before C2, decision D1).

**Installer sequence:** prechecks → backups (approved-version and approved-mapping snapshots,
PostgreSQL dump, Git bundle, source archive, rollback image tags) → checkout → rendered compose
check (flag `false`, no split key, no worker service) → build → server tests → migration 0012
(skipped if registered) → data checks (snapshots unchanged, `v14_6a_release_checks.sql`,
`v14_6b_release_checks.sql`: worker NOLOGIN, 0 table privileges, 6 functions, prepare jobs
unchanged, `ml_training_run = 0`) → deploy API, frontend (`compose.yaml` + `compose.backend.yaml`
only) → runtime checks (0.16.0, 8 external-training paths, `worker = false`, enqueue → 403,
no split key in the API, bundle markers, hardening, no worker container) → restore verification.

The worker is never installed by `install_v14_6b.sh`. `compose.worker.yaml` is not used.

## Read-only database checks

```bash
docker exec -i aegis-postgres sh -c 'psql -X -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
    -v min_approved=<n> -v worker_login=0 -v expect_prep_jobs=0' < scripts/v14_6b_release_checks.sql
```

`worker_login=1` after activation (LOGIN, CONNECTION LIMIT 3); `expect_prep_jobs=any` once jobs exist.

## Worker preparation, activation and deactivation (C3/C4, separate decisions)

`scripts/v14_6b_worker_activate.sh` — see the header of the script and the plan (§5, §6):

| Mode | What it does | Changes runtime |
|---|---|---|
| `--check [--job <id>]` | flag, split key ID (file vs `.env`), secrets (mode/owner, never content), role, sessions, job counts, SELinux, worker container, isolation of the rendered worker config; `--job`: audit actions and pinned key ID of one job | no |
| `--prepare [--rotate-split-key]` | creates `secrets/worker_db_password` and `secrets/ml_split_key` (0400, uid 10001, never printed), writes `AEGIS_ML_SPLIT_KEY_ID` to `.env`, isolation checks, trial run with the flag `false`; rotation only without queued/running jobs | secrets and `.env` only |
| `--enable` | requires C2 (Docker SELinux) and the flag off; backup; `aegis_worker LOGIN CONNECTION LIMIT 3` with a SCRAM verifier (no clear-text password in SQL or logs); flag `true`; recreates **only the API** — the worker is not started | yes |
| `--enable --start-worker` | after the control job was enqueued and the duplicate POST returned 409 (§6.2): starts `aegis-ml-worker` | yes |
| `--disable [--keep-queued]` | flag `false` (API only) → queued jobs cancelled (default; needs `--actor <admin>`) or kept (`--keep-queued`) → graceful drain: SIGTERM, the worker finishes its running job and claims nothing more → explicit `ml_prep_job_reap()` after the lease → `running = 0` → `NOLOGIN` | yes |

Control job (C4, §6.2), only through the frontend `:8080` from the trusted LAN (decision D3):

```bash
AEGIS_SMOKE_USER=aegisadmin AEGIS_SMOKE_VERSION_ID=<v2 id> AEGIS_SMOKE_MAPPING_ID=<mapping id> \
    python3 -I scripts/v14_6b_prepare_smoke.py --phase enqueue
sudo bash scripts/v14_6b_worker_activate.sh --enable --start-worker
AEGIS_SMOKE_USER=aegisadmin AEGIS_SMOKE_VERSION_ID=<v2 id> AEGIS_SMOKE_MAPPING_ID=<mapping id> \
    python3 -I scripts/v14_6b_prepare_smoke.py --phase verify --job <job id>
sudo bash scripts/v14_6b_worker_activate.sh --check --job <job id>
```

## Rollback

1. **Automatic runtime rollback** on any installer failure: checkout, image tags (from the build
   onward) and containers are restored. Migration `0012` is not reverted.
2. **Manual runtime rollback:**
   ```bash
   sudo git checkout --force --detach 80f23981ddd5fe2f5df15f8f43407a3a7d12e962
   sudo docker tag aegis-nexus-api:rollback-pre-v14-6b-<stamp> aegis-nexus-api:0.15.1-working
   sudo docker tag aegis-nexus-frontend:rollback-pre-v14-6b-<stamp> aegis-nexus-frontend:0.4.1-working
   sudo docker compose -f compose.yaml -f compose.backend.yaml up -d --no-build --force-recreate --no-deps api
   sudo docker compose -f compose.yaml -f compose.backend.yaml up -d --no-build --force-recreate --no-deps frontend
   ```
   If the worker was ever activated, run `v14_6b_worker_activate.sh --disable` **before** the
   runtime rollback (the 0.15.1 API knows nothing about prepare jobs).
3. **Schema compatibility (C0.3):** 0.15.1 runs on the 0012 schema. 0012 only adds objects
   (enum, queue table, functions, a NOLOGIN role, audit actions); it changes no table or function
   0.15.1 uses. CI job *Release · 0.15.1 on the 0012 schema* builds the `v0.15.1-working` image,
   applies 0001–0012 of the release, and runs the 0.15.1 smokes (external dataset upload,
   profiling, governance, two-person approval; V14.6a release smoke) and both release checks
   against it. Prepare jobs and their audit stay in the database; 0.15.1 ignores them.
4. **Database restore** from the pre-install dump — only on a separate Project Lead decision
   (it discards everything written after the backup), with the 0.15.1 runtime.

## Known limitations

- The image tag stays `0.16.0-working` (never deployed before); the release is pinned by commit SHA.
- No TLS yet: activation and every C4 action go through `:8080` from the trusted LAN only (D3).
- Docker runs without SELinux support until C2; the worker must not be activated before C2 (D2).
- B8 (Docker without SELinux), slow server network — unchanged.
