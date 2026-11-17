# V14.6b.2 — SECURITY DEFINER owner audit (migration 0014)

Read-only audit of the ten AEGIS SECURITY DEFINER functions and of the roles around them,
and the justification of every privilege that migration 0014 gives to the new owner
`aegis_function_owner`. All findings come from the PostgreSQL catalog of throw-away
databases built from migrations 0001–0013 (`pg_proc`, `pg_roles`/`pg_authid`,
`pg_auth_members`, `pg_class`, `pg_attribute`, `aclexplode`, `pg_shdepend`, `pg_trigger`)
and from the function bodies of 0007, 0009, 0010 and 0012. No installed server was touched.

Graphify: the repository has no `graphify-out/` on `main` (the graph lives only on the
unmerged `chore/graphify` branch) and the `graphify` tool cannot be installed in the
development session (no package network). The dependency graph below was therefore taken
from the catalog (`pg_depend`, `pg_trigger`, ACLs) and confirmed dynamically: every
statement listed here was executed by the test scenario, and revoking any single
privilege breaks it (see "Minimality").

## 1. Baseline facts (after 0013, before 0014)

| Fact | Result |
|---|---|
| `main` | `52f61b76fa8ebbe358cd7bde00dd75289cf15596` (merge of PR #46), tag `v0.16.1-security-definer-hardening` |
| Next free migration | `0014` (0001–0013 present, no open PR) |
| 0013 changed owners? | No — only `search_path`, `TEMPORARY`, `CREATE` (its own test forbids `OWNER TO`) |
| SECURITY DEFINER functions in all user schemas | exactly 10, all in `public` |
| Owner of all 10 | `aegis_db_owner` |
| `aegis_db_owner` | `POSTGRES_USER` of the `postgres:17` image → the **bootstrap superuser** created by `initdb` (OID 10; PostgreSQL refuses to remove SUPERUSER from it) |
| Other superusers in the server cluster | none expected (the image creates no `postgres` role when `POSTGRES_USER` is set) — recorded by the installer preflight |
| RLS on any table | none (`relrowsecurity` false everywhere) → `NOBYPASSRLS` costs nothing |
| Sequences | none in `public` (all keys are `uuid`) |
| Helper functions called by the bodies | `ml_external_training_blockers`, `ml_dataset_version_blockers`, `ml_finding_verified_false_positive`, `ml_finding_acceptable`, `gen_random_uuid` — all keep the default `PUBLIC` EXECUTE, nothing to grant |

`aegis_db_owner` is used as all of:

| Use | Evidence |
|---|---|
| bootstrap superuser | `POSTGRES_USER=aegis_db_owner` (`.env.example`), `compose.yaml` |
| owner of the database | `CREATE DATABASE` by the image entrypoint as `POSTGRES_USER` |
| schema `public` | owned by `pg_database_owner` (PostgreSQL 15+), i.e. by the database owner |
| owner of all 58 tables and 155 indexes | migrations run as `POSTGRES_USER` (installers: `psql -U "$POSTGRES_USER"`) |
| migration account | every `install_v14*.sh` |
| backup / restore account | `scripts/aegis_backup.sh`, `scripts/aegis_restore_verify.sh` |

Therefore `ALTER ROLE aegis_db_owner NOSUPERUSER` is **not** done: it is impossible for the
bootstrap superuser, no other superuser would remain for emergency maintenance, and
migrations (`CREATE ROLE`, `ALTER ... OWNER`), backup and restore depend on it. 0014 moves
only the execution identity of the ten functions.

## 2. Ownership and EXECUTE matrix — before / after 0014

| Function | Owner before | Owner after | search_path (both) | EXECUTE (both) |
|---|---|---|---|---|
| `ml_feature_mapping_revoke(uuid,uuid,text,text)` | `aegis_db_owner` (superuser) | `aegis_function_owner` | `pg_catalog, public, pg_temp` | `aegis_app` |
| `ml_prep_job_audit(ml_training_prep_job,uuid,text,text,text,text,text)` | `aegis_db_owner` | `aegis_function_owner` | same | — (internal only) |
| `ml_prep_job_enqueue(uuid,uuid,uuid,uuid,text,jsonb,text,text)` | `aegis_db_owner` | `aegis_function_owner` | same | `aegis_app` |
| `ml_prep_job_cancel(uuid,uuid,uuid,text)` | `aegis_db_owner` | `aegis_function_owner` | same | `aegis_app` |
| `ml_prep_job_reap()` | `aegis_db_owner` | `aegis_function_owner` | same | `aegis_app`, `aegis_worker` |
| `ml_prep_job_claim(text,integer)` | `aegis_db_owner` | `aegis_function_owner` | same | `aegis_worker` |
| `ml_prep_job_heartbeat(uuid,uuid,integer)` | `aegis_db_owner` | `aegis_function_owner` | same | `aegis_worker` |
| `ml_prep_job_input(uuid,uuid)` | `aegis_db_owner` | `aegis_function_owner` | same | `aegis_worker` |
| `ml_prep_job_complete(uuid,uuid,jsonb,text)` | `aegis_db_owner` | `aegis_function_owner` | same | `aegis_worker` |
| `ml_prep_job_fail(uuid,uuid,text)` | `aegis_db_owner` | `aegis_function_owner` | same | `aegis_worker` |

`PUBLIC` has EXECUTE on none of them (explicit ACL, never the default). `ALTER ... OWNER TO`
rewrites the grantor of the existing EXECUTE entries to the new owner; grantee, privilege
and grant option are unchanged (test: `test_0014_keeps_every_privilege_of_app_and_worker_and_the_execute_acl`).
The table, column, sequence and function privileges of `aegis_app` and `aegis_worker` are
identical before and after (>1000 entries compared); `aegis_worker` still has no table or
sequence privilege.

## 3. Roles after 0014

| Role | SUPERUSER | LOGIN | INHERIT | CREATEDB | CREATEROLE | REPLICATION | BYPASSRLS | Memberships | TEMP | CREATE on public |
|---|---|---|---|---|---|---|---|---|---|---|
| `aegis_db_owner` | **yes** (unchanged) | yes | yes | — | — | — | — | — | yes (owner) | yes (owner) |
| `aegis_app` | no | yes | yes | no | no | no | no | none | no (0013) | no |
| `aegis_worker` | no | **no** (until C4) | no | no | no | no | no | none | no (0013) | no |
| `aegis_function_owner` (new) | no | no | no | no | no | no | no | none in either direction | no | no |

`aegis_app` and `aegis_worker` cannot `SET ROLE aegis_function_owner` (not members); it has
no password and cannot log in. It owns nothing but the ten functions (no table, sequence,
type, schema or database), has no default privileges and no per-role settings.

## 4. Privileges of `aegis_function_owner` and why each is needed

Bodies run as the owner; so do the row triggers they fire (`trg_ml_training_prep_job_insert`,
`..._update`, `trg_ml_feature_mapping_update`) and the non-definer helpers they call.
Foreign-key checks run as the table owner and need nothing. `SELECT ... FOR UPDATE/SHARE`
needs UPDATE on at least one column of the locked table.

| Table | Privilege | Columns | Needed by |
|---|---|---|---|
| `ml_training_prep_job` | SELECT | all (whole row) | every prep function: `SELECT * INTO job`, `RETURNING * INTO job`, `%ROWTYPE` argument of `ml_prep_job_audit` |
| `ml_training_prep_job` | INSERT | id, organization_id, dataset_version_id, mapping_id, mapping_checksum, profile_checksum, policy_snapshot_checksum, asset_sha256, config, config_checksum, requested_by | `ml_prep_job_enqueue` |
| `ml_training_prep_job` | UPDATE | status, attempt, lease_owner, lease_token, lease_expires_at, heartbeat_at, result, result_checksum, failure_code, started_at, finished_at, updated_at | claim, heartbeat, complete, fail, reap, cancel; `FOR UPDATE [SKIP LOCKED]` in claim/fail/reap. Identity and pinned checksums are **not** updatable |
| `ml_feature_mapping` | SELECT | id, organization_id, dataset_version_id, version_no, status, mapping_document, mapping_checksum, profile_checksum, policy_snapshot_checksum | enqueue (`FOR SHARE`, checksums), prep-job insert trigger, input, revoke (`FOR UPDATE`) |
| `ml_feature_mapping` | UPDATE | status, revoked_at, revoked_by, revoke_reason, updated_at | `ml_feature_mapping_revoke`; the row locks of enqueue/revoke |
| `ml_feature_mapping_decision` | SELECT | mapping_id, voter_id, decision, mapping_checksum, policy_snapshot_checksum | mapping update trigger fired by revoke (approval/rejection counts) |
| `app_user` | SELECT | id, organization_id, status | administrator check of enqueue, cancel, revoke — **no** `password_hash` |
| `user_role` | SELECT | user_id, role | same administrator check |
| `audit_event` | INSERT | id, organization_id, actor_user_id, actor_role, action, object_type, object_id, result, correlation_id, after_hash, details | `ml_prep_job_audit` (enqueue, cancel, claim, complete, fail, reap) and revoke |
| `audit_event` | SELECT | organization_id, object_id, action, result, before_hash, after_hash | `ml_external_training_blockers` (validation-complete attestation) and `ml_finding_verified_false_positive` — **no** `details`, no UPDATE/DELETE |
| `ml_external_dataset_version` | SELECT | id, organization_id, asset_id, status, target_column, row_count, normalized_checksum, created_by | enqueue, complete (row count), input, blockers |
| `ml_dataset_asset` | SELECT | id, organization_id, storage_key, asset_format, sha256, uploaded_by | enqueue (sha256), input, blockers |
| `ml_dataset_profile` | SELECT | dataset_version_id, summary, checksum | input, blockers, version blockers |
| `ml_dataset_column` | SELECT | dataset_version_id, ordinal_no, source_name, normalized_name | input (profile columns), blockers (target profiled) |
| `ml_data_finding` | SELECT | id, dataset_version_id, finding_type, severity, column_name, location_document, status | input (false-positive overrides), blockers, version blockers |
| `ml_data_finding_resolution` | SELECT | organization_id, finding_id, decision, rationale, decided_by | `ml_finding_verified_false_positive` |
| `ml_dataset_validation_job` | SELECT | id, organization_id, status, dataset_version_id, outcome | blockers |
| `ml_dataset_review_submission` | SELECT | id, organization_id, dataset_version_id, profile_checksum, status | blockers, input |
| `ml_dataset_approval` | SELECT | id, decision, decided_by, profile_checksum, review_submission_id | blockers, input (approvals) |
| `ml_dataset_provenance` | SELECT | all (whole row) | blockers (`SELECT * INTO v_prov`), version blockers (`SELECT *`), input |

114 privileges in total (2 whole-table SELECT + 112 column privileges). Nothing else:
no DELETE, TRUNCATE, REFERENCES, TRIGGER, no privilege on `ml_training_run`, sequences,
schemas, the database or other functions, no TEMPORARY, no CREATE.

### Minimality

`test_every_privilege_of_the_owner_is_needed` (CI, PostgreSQL 17) and the same loop run on
PostgreSQL 16 during development revoke each of the 114 privileges in turn on a copy of a
seeded database and run the full scenario: **every single revocation fails a happy path
with `permission denied for table …`**. A first draft with whole-table SELECT on 13 tables
was narrowed this way to the columns above (a whole-table grant remains only where the
bodies read whole rows).

Coverage: PostgreSQL checks the privileges of all relations and columns of a statement
when it starts, whatever branch the data takes inside it. The scenario executes every
statement of the ten bodies, of the triggers they fire and of the blocker helpers except
the guard branches that cannot be reached from a definer function (e.g. mapping
`superseded`), so no reachable statement needs a privilege outside the set.

## 5. Behaviour

`test_every_function_behaves_exactly_as_with_the_superuser_owner`: the same synthetic,
eligible dataset and the same sequence of calls (as `aegis_app` / `aegis_worker`) on a
0013 schema (superuser owner) and on a 0014 schema produce byte-identical transcripts —
happy paths of all ten functions (incl. retry and terminal fail, reap by app and worker,
revoke) and all refusals (duplicate job, non-admin, cross-tenant enqueue/cancel/revoke,
invalid parameters, stale and forged leases, direct table access, direct calls without
EXECUTE). The mapping-update guard that blocks a revoke by `aegis_app` (`current_user =
'aegis_app'`) still lets the definer function through, now as `aegis_function_owner`.
