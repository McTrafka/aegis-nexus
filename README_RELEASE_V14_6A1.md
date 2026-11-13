# AEGIS NEXUS V14.6a.1 release — API 0.15.1-working, frontend 0.4.1-working

V14.6a.1 lets an operator create a **new version of an already uploaded external dataset file with a target column**, without uploading the bytes again and without touching the existing (approved) version. External training, inference and publication stay disabled; Feature Mapping policy, synthetic-only ML and IMPACT-1.0 are unchanged.

Status: **IN REVIEW** — merge and deployment only after Project Lead acceptance.

## Root cause

On the server all three approved versions report `policy.target_not_profiled`. Read-only checks on 2026-11-13:

- every one of the 8 validation jobs has `target_column = NULL`;
- the audit event of each job creation (`ml.external_datasets.validation_job.create`) records `target_column_set = false`, so the request `POST …/uploads/{asset_id}/validation-jobs` arrived **without** `target_column`;
- the code path is correct end to end: the frontend sends `target_column` when the field is filled (contract test), the OpenAPI schema accepts it, the backend stores it in the job and copies it to the version (new regression test: CSV → validation with `impact_score` → profile → approval → eligibility without `policy.target_not_profiled`).

The field «Целевая колонка (необязательно)» was optional free text, empty at the moment the check was started, and nothing warned that a version without a target can never be training-eligible (the blocker became visible only with V14.6a). Approved versions are immutable, a repeated validation of the same file was blocked by the database (one completed job per file, migration 0006) and a re-upload of the same bytes is refused (same SHA-256).

## What changes

### API (contract 0.15.0 → 0.15.1, additive)

| Method | Path | Permission |
|---|---|---|
| POST | `/api/v1/ml/external-datasets/versions/{version_id}/reprofiling-jobs` | `ml_external_dataset:validate` (Admin, Analyst), CSRF |

- Request `ExternalDatasetReprofileCreate {dataset_name, target_column}` — both required, unknown fields → 422.
- Response `ExternalDatasetValidationJobRead`: 202 created, 200 the same job on an identical repeat, `Location` of the job.
- `ExternalDatasetValidationJobRead` gains `based_on_version_id` (null for an initial validation).
- Problem codes:
  - 404 `ml.dataset.version_not_found`;
  - 409 `ml.dataset.reprofile_base_invalid`, `ml.dataset.reprofile_target_unchanged`, `ml.dataset.validation_job_exists`, `ml.dataset.validation_job_active`, `ml.dataset.asset_state_invalid`;
  - 422 `ml.dataset.reprofile_target_unknown`, `ml.dataset.format_not_ready`;
  - 429 `ml.dataset.validation_capacity`.
- No other operation or schema changes.

**Rules:**
- Base status must be `profiled`, `review_required`, `approved` or `rejected`.
- The target must be a profiled column of the base version (source or normalized name; the source name is stored) and must differ from the base target.
- The new version is created by the normal profiler from the quarantined file, whose SHA-256 is verified. It gets the next `version_no` under the given name, its own profile, checksum (the profile includes the target), findings and empty review history.
- **Nothing is copied:** finding resolutions, provenance, review submission and approvals are done again. Provenance is recorded anew with the existing operation.
- The requester becomes the creator of the new version. Reviewers must differ from the requester, from the original uploader of the file and from the submitter.

**Audit:** `ml.external_datasets.validation_job.reprofile` with asset id, base version id, profiler, `target_column_set`. No column names or values are recorded.

### Database — `0011_external_dataset_reprofiling.sql` (forward-only)

- `ml_dataset_validation_job.based_on_version_id` with FK `(based_on_version_id, organization_id)` → `ml_external_dataset_version (id, organization_id)`; CHECK: a re-profiling job always names a target.
- Index `ux_ml_validation_job_effective` (0006) replaced by:
  - `ux_ml_validation_job_initial (asset_id, profiler_version)` for initial validations — unchanged semantics;
  - `ux_ml_validation_job_reprofile (based_on_version_id, profiler_version, target_column)`;
  - `ux_ml_validation_job_one_active_per_asset (asset_id) WHERE status IN ('queued','running')`.
- Trigger `trg_ml_validation_job_reprofile`: the base belongs to the same file and organization, has a re-profilable status, and the target is one of its profiled columns.
- No change to dataset versions, approvals, provenance, findings, mappings or `ml_training_run`; existing rows are untouched.

Why a migration was necessary: without it the database refuses any second completed job for the same file.

### Frontend 0.4.1-working

- **Version page:** button «Новая версия с другой target-колонкой» (dialog with explicit column choice and an explanation that nothing is copied), plus a warning on versions without a target.
- **Initial check:** without a target it runs only after an explicit confirmation; for an already checked file, the user is directed to the new-version button.
- **Job list:** re-profiling jobs are marked.

## Deployment (after acceptance)

Baseline: the installed V14.6a release `1fd92ac2e8b43863e4a8f4aef5bfba425b1c90c0` (0.15.0-working, migrations 0001–0010).

```bash
cd /opt/aegis-nexus
sudo git fetch --prune origin
RELEASE=<full merge commit SHA of the V14.6a.1 PR on main>
BASELINE=$(git rev-parse HEAD)          # expected 1fd92ac2e8b43863e4a8f4aef5bfba425b1c90c0
sudo sh -c "git show $RELEASE:install_v14_6a1.sh > /root/install_v14_6a1.sh"

# 1. read-only preflight
sudo AEGIS_RELEASE_COMMIT="$RELEASE" AEGIS_BASELINE_COMMIT="$BASELINE" bash /root/install_v14_6a1.sh --preflight

# 2. installation, detached
sudo AEGIS_RELEASE_COMMIT="$RELEASE" AEGIS_BASELINE_COMMIT="$BASELINE" \
    nohup setsid bash /root/install_v14_6a1.sh > /root/install_v14_6a1.log 2>&1 &
pgrep -af install_v14_6a1.sh; tail -f /root/install_v14_6a1.log

# 3. release smoke (read-only for governed data; ids printed by the installer)
AEGIS_SMOKE_USER=<admin> AEGIS_SMOKE_EXPECT_APPROVED=4 AEGIS_SMOKE_EXPECT_VERSION_IDS=<ids> \
    bash scripts/run_v14_6a_release_smoke.sh

# 4. post-deployment backup and restore verification
bash scripts/aegis_backup.sh
bash scripts/aegis_restore_verify.sh "$(ls -t /var/backups/aegis-nexus/postgres/*.dump | head -1)"   # Schema migrations: 12
```

**Installer sequence:** the same as `install_v14_6a.sh`, with these differences:
- the release must be on `origin/main` and the baseline must be the installed `main` release;
- migrations `0001`–`0010` must already be registered; only `0011` is applied, and it is skipped if already registered;
- after the migration it checks that the three new job indexes exist and the old one is gone;
- the approved versions must be unchanged after the migration;
- runtime checks: API `0.15.1-working`, the re-profiling path, the exact five external-training paths, frontend bundle markers;
- restore verification at the end.

## Dataset №2 after deployment (operator procedure, nothing automatic)

1. Open *Риски → Внешние датасеты*. Select `02_aegis_nexus_scenario_dataset_UTF8`, approved version `1cf4d591…`.
2. Click «Новая версия с другой target-колонкой» and choose `impact_score` (the profile shows `number`/`integer`). The name may stay the same: this creates v2.
3. When the check of v2 completes:
   - resolve its findings; resolutions from v1 are not carried over;
   - record provenance including the purpose «Обучение моделей» (`model_training`) and a retention date.
4. The requester submits v2. Two other Admins approve it; neither may be the requester or the original uploader of the file.
5. Training eligibility of v2 should show **eligible = true** with no mapping yet. External training stays disabled. v1 remains approved and unchanged.

Creating a feature mapping is a separate, later step and is not done by this release.

## Rollback

1. **Automatic runtime rollback** on any installer failure: checkout, image tags (from the build onward) and containers are restored. Migration `0011` is not reverted.
2. **Manual runtime rollback:**
   ```bash
   sudo git checkout --force --detach 1fd92ac2e8b43863e4a8f4aef5bfba425b1c90c0
   sudo docker tag aegis-nexus-api:rollback-pre-v14-6a1-<stamp> aegis-nexus-api:0.15.0-working
   sudo docker tag aegis-nexus-frontend:rollback-pre-v14-6a1-<stamp> aegis-nexus-frontend:0.4.0-working
   sudo docker compose -f compose.yaml -f compose.backend.yaml up -d --no-build --force-recreate --no-deps api
   sudo docker compose -f compose.yaml -f compose.backend.yaml up -d --no-build --force-recreate --no-deps frontend
   ```
3. **Schema compatibility:** 0.15.0 runs on the 0011 schema. Re-profiling jobs and versions created meanwhile stay in the database and appear as ordinary jobs and versions. One limitation: 0.15.0 answers a *new initial* validation request with an error for a file that already has re-profiling jobs.
4. **Database restore** from the pre-install dump — only on a separate Project Lead decision (it discards everything written after the backup), with the 0.15.0 runtime, as described in `README_RELEASE_V14_6A.md`.

## Known limitations

- The approved v1 versions keep `policy.target_not_profiled` forever, by design (immutable); the eligible version is v2.
- A re-profiling run reads the whole quarantined file again (same limits as the initial validation); one job per file at a time.
- Findings of v2 may include new target-leakage findings, because the target enables leakage checks; they must be reviewed like any finding.
- The other approved datasets (№1, №3) also lack a target; whether and with which target to re-profile them is a separate decision.
- The non-UTF-8 duplicate `bd75bc08…` remains as is.
- Date/datetime columns are still profiled as strings (no `time` split).
- B8 (Docker without SELinux), slow server network, no TLS — unchanged.
