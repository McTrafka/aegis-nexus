# AEGIS NEXUS V14.6b.1 security hotfix — API 0.16.1-working, migration 0013

Status: **prepared, not deployed.** Installing it needs a separate Project Lead decision.
C2/C3/C4 stay paused; C4 is NO-GO until this hotfix is installed. V14.6c is not part of it.

## Finding

The ten SECURITY DEFINER functions of migrations 0009 and 0012 set
`search_path = pg_catalog, public`. Without an explicit `pg_temp`, PostgreSQL searches the
session's temporary schema **first** for tables, views and types, and `PUBLIC` holds
`TEMPORARY` on a database by default. A role that may create temporary objects
(`aegis_app`, `aegis_worker`, or any role through `PUBLIC`) could shadow an unqualified table
such as `ml_training_prep_job` and make the function — running with the owner's rights — use
the shadow. Reproduced on throw-away CI databases only:

- `aegis_worker`: a forged lease for a non-existent job is accepted by `ml_prep_job_heartbeat`;
- `aegis_app`: `ml_prep_job_reap()` iterates over and rewrites a shadow row.

## Fix — `0013_security_definer_hardening.sql` (forward-only, one transaction, idempotent)

| Function | Before | After |
|---|---|---|
| `ml_feature_mapping_revoke(uuid, uuid, text, text)` (0009) | `pg_catalog, public` | `pg_catalog, public, pg_temp` |
| `ml_prep_job_audit(ml_training_prep_job, uuid, text, text, text, text, text)` | `pg_catalog, public` | `pg_catalog, public, pg_temp` |
| `ml_prep_job_enqueue(uuid, uuid, uuid, uuid, text, jsonb, text, text)` | `pg_catalog, public` | `pg_catalog, public, pg_temp` |
| `ml_prep_job_cancel(uuid, uuid, uuid, text)` | `pg_catalog, public` | `pg_catalog, public, pg_temp` |
| `ml_prep_job_claim(text, integer)` | `pg_catalog, public` | `pg_catalog, public, pg_temp` |
| `ml_prep_job_heartbeat(uuid, uuid, integer)` | `pg_catalog, public` | `pg_catalog, public, pg_temp` |
| `ml_prep_job_complete(uuid, uuid, jsonb, text)` | `pg_catalog, public` | `pg_catalog, public, pg_temp` |
| `ml_prep_job_fail(uuid, uuid, text)` | `pg_catalog, public` | `pg_catalog, public, pg_temp` |
| `ml_prep_job_reap()` | `pg_catalog, public` | `pg_catalog, public, pg_temp` |
| `ml_prep_job_input(uuid, uuid)` | `pg_catalog, public` | `pg_catalog, public, pg_temp` |

Bodies, owners, `SECURITY DEFINER` and EXECUTE grants are unchanged. In addition:

- `REVOKE TEMPORARY ON DATABASE <current> FROM PUBLIC, aegis_app, aegis_worker` (`CONNECT` stays);
- `REVOKE CREATE ON SCHEMA public FROM PUBLIC, aegis_app, aegis_worker` (already absent on PostgreSQL 15+);
- catalog-wide verification inside the migration; `0013` registered in `schema_migrations`.

No table, row, job status, mapping, policy, IMPACT formula or training guard changes.

## API 0.16.1-working

Only `/api/v1/version` changes (`0.16.1-working`). The OpenAPI document is byte-identical to
0.16.0 (`info.version` is the contract version `0.16.0-working`); no operation or schema
changes. Frontend `0.5.0-working` is unchanged and is not rebuilt or recreated.

## Read-only checks — `scripts/v14_6b1_security_checks.sql`

Lists every SECURITY DEFINER function in every non-system schema with owner and
`search_path`, `TEMPORARY`/`CONNECT`/`CREATE` for `PUBLIC`, `aegis_app`, `aegis_worker`, worker
sessions, `ml_training_run` and prepare-job counts; then asserts: 0013 registered, `pg_temp`
last everywhere (a new unsafe function in any schema fails), no `TEMPORARY`/`CREATE`,
`aegis_app` keeps `CONNECT`, `ml_training_run = 0`, `aegis_worker` NOLOGIN without sessions
(`-v worker_login=1` after C4). `-v report_only=1` prints the report on an unpatched server.

```bash
docker exec -i aegis-postgres sh -c 'psql -X -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
    < scripts/v14_6b1_security_checks.sql
```

## Installation (after a Project Lead decision)

Baseline: the installed C1 release `ba530507fb41d5bcca1a749b31fbdc5c9ce06b9a`
(API 0.16.0-working, frontend 0.5.0-working, migrations 0001–0012, worker disabled).

```bash
cd /opt/aegis-nexus
sudo git fetch --prune origin
RELEASE=<full merge commit SHA of the approved hotfix on main>
BASELINE=$(git rev-parse HEAD)          # expected ba530507fb41d5bcca1a749b31fbdc5c9ce06b9a
sudo sh -c "git show $RELEASE:install_v14_6b1.sh > /root/install_v14_6b1.sh"
sudo AEGIS_RELEASE_COMMIT="$RELEASE" AEGIS_BASELINE_COMMIT="$BASELINE" bash /root/install_v14_6b1.sh --preflight
sudo AEGIS_RELEASE_COMMIT="$RELEASE" AEGIS_BASELINE_COMMIT="$BASELINE" bash /root/install_v14_6b1.sh --dry-run
sudo AEGIS_RELEASE_COMMIT="$RELEASE" AEGIS_BASELINE_COMMIT="$BASELINE" \
    nohup setsid bash /root/install_v14_6b1.sh > /root/install_v14_6b1.log 2>&1 &
```

Preconditions checked: release on `origin/main` and a descendant of the baseline, installer identical
to the release blob, clean worktree, migrations 0001–0012 registered, API 0.16.0 and frontend 0.5.0
healthy, **no worker container, flag false/absent, `aegis_worker` NOLOGIN without sessions**,
`ml_training_run = 0`, disk space.

Sequence: prechecks (published OpenAPI hashed) → backups (snapshots, dump, Git bundle, source archive,
API rollback tag `aegis-nexus-api:rollback-pre-v14-6b1-<stamp>`) → checkout → rendered config (flag
false, no split key, no worker service) → build **API only** → server tests → 0013 (skipped if
registered) → data checks (snapshots unchanged, v14_6a and v14_6b release checks, v14_6b1 security
checks) → recreate **API only** → runtime checks (0.16.1, OpenAPI identical, worker disabled,
enqueue → 403, no split key in the API, frontend container not recreated, proxied version 0.16.1,
headers, bundle, hardening) → restore verification.

Afterwards:

```bash
AEGIS_SMOKE_USER=aegisadmin AEGIS_SMOKE_EXPECT_APPROVED=<n> AEGIS_SMOKE_EXPECT_VERSION_IDS=<ids> \
    bash scripts/run_v14_6a_release_smoke.sh
sudo bash scripts/v14_6b_worker_activate.sh --check      # expects STATE: disabled
```

## Rollback

1. Automatic on any installer failure: checkout, API image tag and API container. `0013` stays.
2. Manual:
   ```bash
   sudo git checkout --force --detach ba530507fb41d5bcca1a749b31fbdc5c9ce06b9a
   sudo docker tag aegis-nexus-api:rollback-pre-v14-6b1-<stamp> aegis-nexus-api:0.16.0-working
   sudo docker compose -f compose.yaml -f compose.backend.yaml up -d --no-build --force-recreate --no-deps api
   ```
3. **0.16.0 on the 0013 schema** (CI job *Release · 0.16.0 on the 0013 schema*): the image of the
   C1 release `ba530507` runs on 0001–0013 with its smokes, release checks and security checks. The
   hardening stays in place after a runtime rollback — 0013 must not be reverted.
4. Database restore from the pre-install dump only on a separate Project Lead decision. Note: a
   `pg_dump` does not carry database-level privileges; after a restore into a new database, re-apply
   the `REVOKE TEMPORARY` of 0013 (re-running 0013 is idempotent) and run the security checks.

## Not changed

Docker, SELinux, firewall, TLS, worker secrets, the worker flag, `aegis_worker` (stays NOLOGIN),
prepare jobs (none), V14.6c (not started), tags (none created).
