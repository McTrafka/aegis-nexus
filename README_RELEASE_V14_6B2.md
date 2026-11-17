# AEGIS NEXUS V14.6b.2 security hardening — API 0.16.2-working, migration 0014

Status: **prepared, not deployed.** Installing it needs a separate Project Lead decision.
C2/C3/C4 stay paused. V14.6c is not part of it. No release tag is created by this change.

## Finding (residual risk of V14.6b.1)

After 0013 the ten SECURITY DEFINER functions are safe against search_path shadowing, but
they run with the rights of their owner `aegis_db_owner` — the bootstrap superuser of the
cluster (`POSTGRES_USER`). A bug in any function body would execute as superuser
(file access, `COPY ... PROGRAM`, role changes).

## Fix — `0014_security_definer_owner_hardening.sql` (forward-only, one transaction, idempotent)

- creates (or strictly checks) **`aegis_function_owner`**: `NOLOGIN NOSUPERUSER NOCREATEDB
  NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT`, no password, no membership in either
  direction, no `TEMPORARY`, no `CREATE` on `public`, owns no table, schema or database;
- grants it only what the bodies need: whole-row `SELECT` on `ml_training_prep_job` and
  `ml_dataset_provenance`, and column-level `SELECT`/`INSERT`/`UPDATE` on 14 more tables —
  114 privileges, each justified and each proven necessary in
  [`V14_6B2_PRIVILEGE_AUDIT.md`](V14_6B2_PRIVILEGE_AUDIT.md) (no password hash, no audit
  details, no DELETE/TRUNCATE, nothing on `ml_training_run`);
- `ALTER FUNCTION ... OWNER TO aegis_function_owner` for exactly the ten functions;
- verifies the catalog and aborts the transaction if: a SECURITY DEFINER function is owned
  by a superuser or by a role with LOGIN/CREATEDB/CREATEROLE/REPLICATION/BYPASSRLS; a
  `search_path` is not `pg_catalog, public, pg_temp`; the EXECUTE matrix differs (incl. a
  default/PUBLIC ACL); the role has any other attribute, membership, ownership or privilege;
  the number of SECURITY DEFINER functions in all user schemas is not 10; `aegis_worker`
  gained a table privilege; TEMP/CREATE came back;
- registers 0014. Requires 0013 and a superuser migration account.

Unchanged: function bodies, `SECURITY DEFINER`, `search_path`, EXECUTE grantees, every
table, row, job status, mapping, policy, IMPACT formula and training guard, and
**`aegis_db_owner` itself** (it stays the bootstrap superuser used for migrations, backup
and restore — see *Residual risk*).

| | Before (0013) | After (0014) |
|---|---|---|
| Owner of the 10 functions | `aegis_db_owner` (superuser, LOGIN) | `aegis_function_owner` (NOLOGIN, no attribute) |
| EXECUTE | app: enqueue, cancel, reap, revoke; worker: claim, heartbeat, input, complete, fail, reap | identical |
| `search_path` | `pg_catalog, public, pg_temp` | identical |
| Privileges of `aegis_app` / `aegis_worker` | — | byte-identical (tested) |

## API 0.16.2-working

Only `/api/v1/version` changes (`0.16.2-working`, compose image and `AEGIS_APP_VERSION`,
worker image reference, release smokes). The OpenAPI document is byte-identical to 0.16.1
and 0.16.0 (`info.version` stays the contract version `0.16.0-working`); no operation or
schema changes. Frontend `0.5.0-working` is unchanged and is not rebuilt or recreated.
Version policy: same as 0.16.1 (patch `app_version` for a database-only security release).

## Read-only checks — `scripts/v14_6b2_security_checks.sql`

Dynamic over the catalog: every SECURITY DEFINER function in every user schema with owner,
owner attributes, `search_path` and EXECUTE grantees; role attributes and memberships;
TEMP/CREATE for `PUBLIC`, `aegis_app`, `aegis_worker`, `aegis_function_owner`; the owner's
table/column privileges; worker sessions, `ml_training_run` and prepare-job counts. Then it
asserts: 0014 registered; 10 functions, none owned by a superuser or a LOGIN/administrative
role, all by `aegis_function_owner`; safe `search_path`; exact EXECUTE matrix without
PUBLIC; owner NOLOGIN NOINHERIT without membership, owning only the 10 functions, with no
privilege outside the 0014 set; no TEMP/CREATE; worker without table privileges and
NOLOGIN without sessions; `ml_training_run = 0`; prepare jobs `= expect_prep_jobs`
(default 0). `-v report_only=1` prints the report on an unpatched server.
`scripts/v14_6b1_security_checks.sql` stays valid and is run as well.

```bash
docker exec -i aegis-postgres sh -c 'psql -X -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
    < scripts/v14_6b2_security_checks.sql
```

## Backup and restore (roles before objects)

`scripts/aegis_backup.sh` writes `pg_dump --no-owner --no-acl`: such a dump restores data,
but **no owner and no GRANT/REVOKE** — after a restore all functions belong to the
restoring superuser and have the default ACL (EXECUTE for PUBLIC), and `aegis_app` has no
table privileges. 0014 refuses to run on such a database (default ACL detected). It
remains the format of the plain restore verification only.

0.16.2 therefore adds a dump **with owners and privileges** (`pg_dump --format=custom`
without `--no-owner`/`--no-acl`), made by the installer before and after 0014. `pg_dump`
never creates cluster roles, so a restore must create or check them first:

```bash
# 1. roles (cluster objects) — check, or create aegis_function_owner on a new cluster
docker exec -i aegis-postgres sh -c 'psql -X -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres \
    -v create_function_owner=1' < scripts/v14_6b2_cluster_roles.sql
#    (aegis_app with its password and aegis_worker NOLOGIN NOINHERIT must exist as well; the
#     script checks them and never alters a role)
# 2. objects, keeping owners and privileges
docker exec -i aegis-postgres sh -c 'pg_restore --exit-on-error --no-tablespaces -U "$POSTGRES_USER" -d <db>' \
    < aegis_nexus_<stamp>_post_v14_6b2_owner_acl.dump
# 3. database-level privileges are not in a pg_dump: re-apply the 0013 step
#    REVOKE TEMPORARY ON DATABASE <db> FROM PUBLIC, aegis_app, aegis_worker;
# 4. checks
scripts/v14_6b2_security_checks.sql, scripts/v14_6b1_security_checks.sql
```

`scripts/v14_6b2_restore_verify.sh <owner_acl.dump> [expected_prep_jobs]` performs steps
1–4 on a temporary database, also proves that the owners/ACLs of functions, tables and
columns are identical to the live database, and drops it. A `--no-owner --no-acl` dump is
refused. Tested on PostgreSQL 16 (development) and 17 (CI), including a restore into a
fresh cluster where `aegis_function_owner` did not exist (`pg_restore` stops at the first
`OWNER TO aegis_function_owner` until step 1 creates it).

## Installation (after a Project Lead decision)

Baseline: the installed V14.6b.1 release `52f61b76fa8ebbe358cd7bde00dd75289cf15596`
(tag `v0.16.1-security-definer-hardening`; API 0.16.1-working, frontend 0.5.0-working,
migrations 0001–0013, worker disabled, 0 prepare jobs).

```bash
cd /opt/aegis-nexus
sudo git fetch --prune origin
RELEASE=<full merge commit SHA of the approved PR on main>
BASELINE=$(git rev-parse HEAD)          # expected 52f61b76fa8ebbe358cd7bde00dd75289cf15596
sudo sh -c "git show $RELEASE:install_v14_6b2.sh > /root/install_v14_6b2.sh"
sudo AEGIS_RELEASE_COMMIT="$RELEASE" AEGIS_BASELINE_COMMIT="$BASELINE" bash /root/install_v14_6b2.sh --preflight
sudo AEGIS_RELEASE_COMMIT="$RELEASE" AEGIS_BASELINE_COMMIT="$BASELINE" bash /root/install_v14_6b2.sh --dry-run
sudo AEGIS_RELEASE_COMMIT="$RELEASE" AEGIS_BASELINE_COMMIT="$BASELINE" \
    nohup setsid bash /root/install_v14_6b2.sh > /root/install_v14_6b2.log 2>&1 &
```

Preconditions checked (read-only): release on `origin/main` and a descendant of the
baseline, installer identical to the release blob, clean worktree, migrations 0001–0013
registered, API 0.16.1 and frontend 0.5.0 healthy, no worker container, flag false/absent,
`aegis_worker` NOLOGIN without sessions, `ml_training_run = 0`, **0 prepare jobs**, disk
space; migration account is a superuser (recorded with the list of superusers); exactly 10
SECURITY DEFINER functions owned either by the migration account (before) or by
`aegis_function_owner` (re-run); `aegis_function_owner` absent or with exactly the 0014
attributes.

Sequence: prechecks → backups (snapshots, plain dump, **owner/ACL dump**, Git bundle,
source archive, API rollback tag `aegis-nexus-api:rollback-pre-v14-6b2-<stamp>`) →
checkout → build **API only** → server tests → 0014 (skipped if registered) → data checks
(snapshots unchanged; v14_6a, v14_6b release checks; v14_6b1 and **v14_6b2** security
checks) → **0.16.1 on the 0014 schema** (the still-running 0.16.1 API healthy and ready;
SECURITY DEFINER probe as `aegis_app`/`aegis_worker` in one rolled-back transaction) →
recreate **API only** → runtime checks (0.16.2, OpenAPI identical, worker disabled, enqueue
→ 403, no split key, frontend container not recreated, headers, bundle, hardening) →
restore verification (plain dump; owner/ACL dump after 0014 with
`v14_6b2_restore_verify.sh`).

Afterwards:

```bash
AEGIS_SMOKE_USER=aegisadmin AEGIS_SMOKE_EXPECT_APPROVED=<n> AEGIS_SMOKE_EXPECT_VERSION_IDS=<ids> \
    bash scripts/run_v14_6a_release_smoke.sh
sudo bash scripts/v14_6b_worker_activate.sh --check      # expects STATE: disabled
```

## Rollback

1. Automatic on any installer failure: checkout, API image tag and API container. `0014`
   stays; `aegis_db_owner` is never touched.
2. Manual:
   ```bash
   sudo git checkout --force --detach 52f61b76fa8ebbe358cd7bde00dd75289cf15596
   sudo docker tag aegis-nexus-api:rollback-pre-v14-6b2-<stamp> aegis-nexus-api:0.16.1-working
   sudo docker compose -f compose.yaml -f compose.backend.yaml up -d --no-build --force-recreate --no-deps api
   ```
3. **0.16.1 on the 0014 schema** (CI job *Release · 0.16.1 on the 0014 schema*): the 0.16.1
   image (tag `v0.16.1-security-definer-hardening`) runs on 0001–0014; its PostgreSQL
   suites (API, governance, mapping, preparation incl. the in-process worker calling all
   ten functions), external dataset smoke, V14.6a release checks/smoke and the v14_6b1 and
   v14_6b2 security checks pass. 0014 must not be reverted.
4. Database restore only on a separate Project Lead decision, from the **owner/ACL dump**
   made before 0014 (`..._pre_v14_6b2_owner_acl.dump`), following *Backup and restore*.

## Residual risk

- `aegis_db_owner` remains the bootstrap superuser and the migration/backup account. It is
  no longer the execution identity of any SECURITY DEFINER function. Separating a
  non-superuser migration/owner role from the bootstrap superuser is a separate task
  (it touches every table owner, backups and the installers).
- The existing `aegis_backup.sh` dumps (`--no-owner --no-acl`) are not sufficient for a
  disaster restore of privileges; use the owner/ACL dumps. Changing `aegis_backup.sh`
  itself is left to a separate decision.
- The function owner can read the listed governance columns and write prepare jobs and
  audit events — exactly what the functions do; this is the remaining blast radius of a
  function-body bug (previously: the whole cluster).

## Not changed

Docker, SELinux, firewall, TLS, worker secrets, the worker flag, `aegis_worker` (stays
NOLOGIN), prepare jobs (none), `aegis_db_owner`, the frontend, OpenAPI, V14.6c (not
started), tags (none created).
