# V14.6a — External Training Eligibility & Feature Mapping

Status: **APPROVED FOR DEVELOPMENT** (Project Lead, 2026-11-11). V14.6b/V14.6c: **PENDING REVIEW**.
API/contract `0.15.0-working`, migration `0009_external_training_mapping.sql`.
Design: issue #24 (V14.6 plan and V14.6a design addendum).

V14.6a decides **whether** an approved external dataset version may be used for training and records
**how** it would be used (a governed feature mapping). Nothing is trained: external training, workers,
models, inference and publication do not exist in this stage. The synthetic-only ML engine and the
IMPACT-1.0 formulas are unchanged.

## API (prefix `/api/v1/ml/external-training`)

| Method and path | Permission | Notes |
|---|---|---|
| `GET /dataset-versions/{version_id}/training-eligibility` | `ml_external_training:read` | `eligible`, blocker codes, approved mapping summary, `training_enabled: false` |
| `POST /dataset-versions/{version_id}/mappings` | `ml_external_mapping:edit` | CSRF; creates a `draft` with the next `version_no`; `ETag`, `Location` |
| `GET /dataset-versions/{version_id}/mappings` | `ml_external_training:read` | `status`, `limit` ≤ 100, `offset` |
| `GET /mappings/{mapping_id}` | `ml_external_training:read` | `ETag` |
| `PUT /mappings/{mapping_id}` | `ml_external_mapping:edit` | CSRF, author only, draft only; `If-Match` required (428), stale → 412 |
| `POST /mappings/{mapping_id}/submission` | `ml_external_mapping:edit` | CSRF, author only; `If-Match`; freezes the mapping and records the policy snapshot |
| `POST /mappings/{mapping_id}/decisions` | `ml_external_mapping:approve` | CSRF; `approve`/`reject` with rationale and both checksums |

All request models forbid unknown fields. Objects of another organization answer 404. Problem codes:
`ml.dataset.version_not_found`, `ml.external_mapping.not_found` (404); `auth.forbidden`,
`auth.csrf_invalid`, `ml.external_mapping.not_author`, `.self_review`, `.creator_review` (403);
`ml.external_training.not_eligible` (409, `blockers[]`), `ml.external_mapping.invalid_state`,
`.submission_pending`, `.duplicate_decision`, `.checksum_mismatch`, `.policy_snapshot_mismatch`,
`.version_conflict`, `.policy_violation` (409); `resource.precondition_failed` (412);
`ml.external_mapping.invalid` (422, `violations[]` of `{pointer, code}`, never values);
`resource.precondition_required` (428).

`GET /api/v1/ml-capabilities` gains `approved_external: {eligibility: true, mapping: true, training: false,
inference: false, publication: false}`; existing fields, including `synthetic_only: true`, are unchanged.
`training_eligible` of `GET /api/v1/ml/external-datasets/versions/{id}` now comes from the same database
policy (field and type unchanged).

RBAC: Admin — all four new permissions; Analyst — `ml_external_training:read`, `ml_external_mapping:edit`;
Viewer — `ml_external_training:read`; Modeler — none. `ml_external_mapping:revoke` (Admin) is used by the
administrative procedure only.

## Database (`0009`)

- `ml_external_training_blockers(version, organization)`: the single training policy. Codes:
  `policy.version_not_found`, `policy.validation_incomplete`, `policy.asset_checksum_mismatch`
  (completed validation job attested a different file checksum), `policy.version_not_approved`,
  `policy.approval_insufficient` (fewer than two independent approvers), `policy.review_checksum_mismatch`,
  `policy.review_rejected_or_revoked`, `policy.provenance_missing`, `policy.purpose_not_permitted`
  (no `model_training`), `policy.retention_missing`, `policy.retention_expired`, every V14.4 approval
  blocker (open findings etc.), `policy.target_not_profiled`.
- `ml_column_training_class` / `ml_finding_verified_false_positive`: training class
  `secret > restricted > personal > leakage > none` from findings; only a false positive with recorded
  reviewer, rationale and audit event lowers it; `accepted` never does.
- `ml_feature_mapping_violations`: coverage (each profile column exactly once, no unknown columns), role
  counts (1 target, 1–32 features, ≤ 1 group, ≤ 1 time), target = profiled target, sensitive roles.
- `ml_feature_mapping` / `ml_feature_mapping_decision`: composite organization FKs, one approved and one
  submitted mapping per dataset version (partial unique indexes), `UNIQUE (mapping_id, voter_id)`,
  append-only decisions, guarded transitions `draft → submitted → approved (2 approvals) | rejected
  (first reject)`, `approved → superseded` (by a newly approved mapping), `submitted | approved → revoked`
  (procedure only). Content is immutable after submission; a new edit is a new `version_no`.
- `ml_feature_mapping_revoke(...)`: `SECURITY DEFINER`, Admin actor, writes `ml.external_mapping.revoke`.
  Operators use `python -m aegis_nexus.cli.revoke_feature_mapping --mapping-id <id> --actor <username>`
  (reason on standard input).
- `ml_training_run`: `INSERT/UPDATE/DELETE` revoked from `aegis_app`; insert and update triggers refuse
  every row (“external training is disabled until V14.6b”).
- `ml_dataset_asset`: identity columns (`sha256`, `storage_key`, `byte_size`, `organization_id`) immutable.

Rollback: forward-only; restore the pre-deployment database dump and rollback images. Mappings created
after 0009 are lost on such a restore.

## V14.6a continuation — continuous targets and mapping UI

- Migration `0010_external_mapping_continuous_target.sql` (forward-only; 0009 unchanged):
  - `target_kind` is now `binary | continuous`; a continuous (numeric score) target has `positive_label = NULL`, a binary target keeps `1 | true` (CHECK constraint);
  - `ml_feature_mapping_violations` adds `mapping.target_kind_invalid` and `mapping.target_type_incompatible` (continuous: integer/number; binary: integer/boolean/string).
- API (contract 0.15.0-working, additive):
  - `FeatureMappingTarget.kind` accepts `continuous`; `positive_label` is optional (required for binary, forbidden for continuous);
  - `FeatureMappingSplit.min_positive` is optional (required for binary, forbidden for continuous);
  - new codes `mapping.target_not_continuous`, `mapping.target_type_incompatible`, `mapping.split_min_positive_required|not_allowed`, `mapping.missing_ratio_excessive`. The last one is an experimental threshold: features and target may have at most 50 % missing values.
- Frontend: card «Feature mapping и допуск к обучению» on an approved dataset version (External datasets → version):
  - eligibility with blocker codes;
  - mapping versions;
  - editor with a suggested draft:
    - target — the profiled target column (continuous for a numeric score);
    - group — `*group`, `*group_id`;
    - identifier — `*_id`, `*_uuid`;
    - ignored — `*_ru` and technical fields (`created_at`, `source_file`, hashes, row numbers …), secret/personal/leakage columns that cannot be features, unusable quality, > 50 % missing, high-cardinality text;
  - draft edit (PUT + If-Match), submission (If-Match), approve/reject with rationale bound to both checksums.
  The API role `ignore` is shown as «ignored». No training, model, inference or publication UI.
- For dataset №2 (scenario dataset) the suggestion gives:
  - target `impact_score` (continuous);
  - group `split_group_id`;
  - identifier `run_id`;
  - `*_ru` and technical fields ignored.
  The reviewer can change any role before submission.

## Mapping policy

Mapping validation reads profile metadata and findings only; the quarantined file is never opened.
Normalized column names are used. Types: `numeric` ← integer/number, `categorical` ← string/integer/boolean,
`boolean` ← boolean, `datetime` ← date/datetime (time role). Classes: `secret` → ignore only;
`personal`/`restricted`/`leakage` → ignore, identifier or group only; target class must be `none` and
binary (`positive_label` `1` or `true`). HMAC tokens of identifier/group values are pseudonymous, not
anonymous, and are never features. Quality: `missing_all`, `constant_column`, `mixed_types` make a column
unusable as feature/target; `out_of_range` numeric features need `outliers` ≠ `none`; `duplicate_rows`
needs an identifier or `dedup: exact`. Split: `group_time`, `group`, `time`; `random_stratified` only
without identifier/group/time columns, without open leakage findings and duplicates, with a written
justification. Thresholds are experimental (Project Lead decision 6).

Known limitation: the V14 profiler does not infer `date`/`datetime` from CSV/JSON text, so `time` and
`group_time` are available only once profiling infers temporal types (V14.6b input).

## Checksums (AEGIS-CANON-1, `canonical.py`)

`H(domain, v) = SHA-256("AEGIS-CANON-1\0" + domain + "\0" + canonical(v))`; NFC, sorted keys, no
whitespace, integers and Decimals only (no NaN/Infinity/float), lowercase UUIDs, UTC RFC 3339 timestamps
with microseconds, ordered arrays, sorted sets. Domains: `aegis.ml.provenance.v1`,
`aegis.ml.policy_snapshot.v1`, `aegis.ml.feature_mapping.v1`, `aegis.http.etag.feature_mapping.v1`.
`asset_sha256` and the profiler's `profile_checksum` are unchanged. Golden vectors: `tests/test_canonical.py`.

## Audit

`ml.external_mapping.create|update|submit|approve|reject|supersede|revoke` on `ml_feature_mapping`.
Details: identifiers, status, version numbers, row version, checksums, counts and codes only — no column
names or values, category labels, rationales, provenance text or exception messages.

## Blockers

| | Status in V14.6a |
|---|---|
| B1 purpose/retention/checksums | **Closed** — `ml_external_training_blockers`, used by API, guards and `training_eligible` |
| B3 sensitive findings | **Closed** — training classes; `accepted` never unlocks; verified false positive only |
| B4 target | **Closed** — `policy.target_not_profiled`, `mapping.target_mismatch` |
| B5 approved immutability | **Closed** — separate versioned `ml_feature_mapping` |
| B6 `ml_training_run` | **Closed for V14.6a** — app grants revoked, insert/update refused; no worker/job added |
| B2 worker, B7 VM resources, B8 container SELinux | **Deferred** (V14.6b / infrastructure) |

## V14.6b — design and test plan only (NOT APPROVED FOR IMPLEMENTATION)

1. Measure the VM (CPU, RAM, disk, background load) and benchmark pure-Python training on synthetic data
   of the expected size; decide on NumPy and worker limits from the numbers.
2. Decide Docker SELinux (`selinux-enabled` + `container_file_t` for quarantine) or a documented risk
   acceptance with compensating controls.
3. Worker container and DB role (`aegis_worker`), job table with lease/heartbeat/attempts, idempotent
   creation; `ml_training_run` replaced or rebuilt for the worker only.
4. Split execution per design addendum §4 (counters, invariant, no silent removal or fallback),
   preprocessing and training-config checksums; profiler temporal type inference.
5. Tests: lease expiry and retry, accounting invariant, group/time leakage, checksum drift fail-closed,
   resource limits, no network in the worker, quarantine read only in the worker.

## V14.6a.1 — re-profiling an existing file into a new version (contract 0.15.1-working)

Root cause, API/DB diff, deployment and the dataset №2 procedure: `README_RELEASE_V14_6A1.md`,
`CHANGELOG_V14_6A1.md`. Summary:

- `POST /api/v1/ml/external-datasets/versions/{version_id}/reprofiling-jobs` re-reads the quarantined bytes of a version's
  file with an explicit target column and creates a new version (next `version_no`).
- The base version is only read. Provenance, finding resolutions, submission and approvals are never copied.
- Migration 0011 adds job lineage (`based_on_version_id`), keeps the initial-validation uniqueness, allows one effective
  re-profiling job per base/profiler/target and one active job per file.
- Training eligibility, the mapping policy and the disabled external training are unchanged.
