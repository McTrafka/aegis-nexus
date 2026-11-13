# CHANGELOG V14.6a.1 — API/contract 0.15.1-working, frontend 0.4.1-working

**Root cause** of `policy.target_not_profiled` on the three approved server datasets: every validation job
was created without a target column (audit `ml.external_datasets.validation_job.create` →
`target_column_set=false`; `ml_dataset_validation_job.target_column` is NULL). The API, the database and
the profiler stored exactly what was requested; the optional free-text field was empty when the check was
started, and nothing warned that such a version can never become training-eligible.

- New operation `POST /api/v1/ml/external-datasets/versions/{version_id}/reprofiling-jobs`
  (`ml_external_dataset:validate`, CSRF): re-profiles the already quarantined file of a version into a
  **new** version with an explicit target column. Body `{dataset_name, target_column}` (both required,
  unknown fields rejected); the target must be a profiled column of the base version and differ from its
  current target. 202 creates, 200 returns the same job on repeat, 404/409/422/429 problem codes
  `ml.dataset.version_not_found`, `ml.dataset.reprofile_base_invalid`,
  `ml.dataset.reprofile_target_unknown`, `ml.dataset.reprofile_target_unchanged`,
  `ml.dataset.validation_job_exists`, `ml.dataset.validation_job_active`, `ml.dataset.validation_capacity`.
- The base version is only read: an approved version stays approved and immutable. The new version gets its
  own profile, checksum, findings and review history; provenance, finding resolutions, submission and
  approvals are **never copied** — provenance is recorded anew, two independent approvals are required again.
- `ExternalDatasetValidationJobRead.based_on_version_id` (null for an initial validation).
- Audit `ml.external_datasets.validation_job.reprofile` (asset, base version, profiler, `target_column_set`;
  no column names or values). Completion uses the existing `validation_job.complete` event, so the
  eligibility policy attests the file checksum of the new version as before.
- Migration `0011_external_dataset_reprofiling.sql` (needed: 0006 allowed only one completed job per file):
  `based_on_version_id` with an organization-scoped FK, initial-validation uniqueness unchanged, one
  effective re-profiling job per base version/profiler/target, at most one active job per file, a guard
  that the base belongs to the same file and the target is one of its profiled columns.
- Frontend: button «Новая версия с другой target-колонкой» on profiled/review-required/approved/rejected
  versions (dialog with an explicit target choice); a warning on versions without a target; the initial
  check requires an explicit confirmation to run without a target; the job list marks re-profiling jobs.
- Contract `0.15.1-working` (`openapi-v1.6.json`, `frontend/contract/openapi-0.15.1-working.json`,
  regenerated types and `permissions.json`), images `aegis-nexus-api:0.15.1-working`,
  `aegis-nexus-frontend:0.4.1-working`; installer `install_v14_6a1.sh`.
- Unchanged: migrations 0001–0010, Feature Mapping policy, external training (disabled), inference and
  publication (absent), synthetic-only ML, IMPACT-1.0.
