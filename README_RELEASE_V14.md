# AEGIS NEXUS V14 release — API 0.14.1-working, frontend 0.4.0-working

> **Hotfix 0.14.1 (V14.0.1).** Streaming UTF-8 validation of text uploads: a valid multi-byte character
> crossing the former 8192-byte prefix no longer fails with `ml.dataset.encoding_invalid` (incident
> V14.6a.2). No API, OpenAPI path/schema, migration or RBAC change; only the version string changes.
> Maintained on `release/v14.x` (from the deployed V14 commit `4f6c92e`); see
> [Hotfix 0.14.1](#hotfix-0141) and `CHANGELOG_V14_0_1.md`.

V14 adds governed external datasets to the on-premises platform: quarantined upload, validation and profiling jobs, privacy/secret/quality/leakage findings, immutable provenance and two-person approval (V14.1–V14.5). The synthetic-only ML engine is unchanged; external datasets are not used for training.

Status: **IN REVIEW / not production-certified**. Cookies are not `Secure` and there is no TLS termination yet (`AEGIS_COOKIE_SECURE=false`); deploy only on the trusted internal network.

Deployment is Git-based. No release archive is produced; integrity is established by the exact release commit SHA (merged into `origin/main`) and by the installer comparing itself with the copy stored in that commit.

## Server requirements

| Item | Requirement |
|---|---|
| OS | Linux with SELinux enforcing or disabled (RHEL/Rocky/Alma family tested by previous releases) |
| Tools | `git`, `docker` with the Compose v2 plugin, `curl`, `python3`, `flock`, `sha256sum`, `tar` |
| Access | root (installer and smoke wrapper); outbound access to the image registries and PyPI during build/tests |
| Project | Git checkout at `/opt/aegis-nexus` with `origin` → `github.com/McTrafka/aegis-nexus` |
| Running stack | healthy `aegis-postgres`, `aegis-api`, `aegis-frontend` (V13: API `0.13.0-working`) |
| Configuration | `.env` (`POSTGRES_DB`, `POSTGRES_USER`), `secrets/postgres_admin_password`, `secrets/app_db_password` |
| Database | migrations `0001`, `0002`, `0002-ml-foundation`, `0003-risk-response`, `0004` registered |
| Disk | ≥ 2 GiB free in the backup root (`/var/backups/aegis-nexus`) and in the Docker root |
| Memory | API container limit 512 MiB (profiling limits are sized for it), frontend 128 MiB, PostgreSQL 1.5 GiB |
| Network | API `192.168.1.192:8000`, frontend `192.168.1.192:8080` (override with `AEGIS_API_BIND` / `AEGIS_FRONTEND_BIND` for checks) |

Created by the installer if missing:

- `/var/lib/aegis-nexus/ml-quarantine` — owner = API image user (`10001:10001`), mode `0700`, mounted with `:Z` (private SELinux label `container_file_t`);
- `secrets/ml_fingerprint_key` — 48 random bytes (base64), owner `10001:10001`, mode `0400`, SELinux context copied from `secrets/app_db_password`. It is never printed. Keep it in your secret backup: without it new fingerprints cannot be correlated with old ones (report checksums do not depend on it).

## SELinux

The `:Z` option on the quarantine mount only takes effect when the Docker daemon runs with SELinux support (`docker info` lists `name=selinux` under Security Options). The installer checks this:

- Docker with SELinux: the quarantine directory must be labelled `container_file_t` and `aegis-api` must run as `container_t`, otherwise the installation fails and rolls back.
- Host SELinux enforcing, Docker without SELinux support: the installer prints a warning and continues. Containers are then not confined by SELinux (this applies to the whole stack, not only V14); the remaining isolation is the non-root user, read-only root filesystem, dropped capabilities and `no-new-privileges`.

Enabling SELinux in Docker (`"selinux-enabled": true` in `/etc/docker/daemon.json`, daemon restart) is a separate, planned change: every bind mount (PostgreSQL data, secrets, imports, quarantine) must carry `:z`/`:Z` or a matching label first, otherwise the containers lose access. Test it in a maintenance window.

## Migrations

| File | Registry | Content |
|---|---|---|
| `0001_foundation/0001_foundation.up.sql` | `0001` | foundation (already applied) |
| `0002_simulation/0002_simulation.up.sql` | `0002` | simulation (already applied) |
| `0002_ml_foundation.sql` | `0002-ml-foundation` | synthetic ML (already applied) |
| `0003_risk_response.sql` | `0003-risk-response` | risk & response (already applied) |
| `0004_migration_registry_repair.sql` | `0004` | registry repair (already applied) |
| `0005_external_ml_dataset_foundation.sql` | `0005` | external dataset assets, versions, profiles, findings, provenance, approvals |
| `0006_external_dataset_validation_jobs.sql` | `0006` | validation jobs, state guards, training guard |
| `0007_dataset_privacy_quality_provenance.sql` | `0007` | resolutions, provenance validation, approval policy |
| `0008_external_dataset_approval.sql` | `0008` | review submissions, four-eyes approval, immutability |

The installer applies **only** the pending files among `0005`–`0008`, each exactly once (registry check). They are forward-only and transactional. `0008` is not re-runnable by design — never apply migration files by hand.

## Preconditions

1. The server worktree must be clean: no staged changes, no untracked files, no content changes. Line-ending-only differences of CRLF blobs are tolerated and listed.
   - V13 was installed as an uncommitted overlay. Before V14, bring the checkout to the commit that matches the running V13 code (e.g. compare `git diff --stat` with the V13 commit in `main`), keep a copy of anything that is not in Git, and only then reset. Do not discard unknown changes.
2. Note the exact current commit: `git -C /opt/aegis-nexus rev-parse HEAD` → `BASELINE`.
3. The release commit must be merged into `main`, or for a V14 hotfix into `release/v14.x` through a reviewed pull request (the installer refuses unmerged commits).

## Installation

```bash
cd /opt/aegis-nexus
git fetch --prune origin
RELEASE=<full 40-character release commit SHA from main>
BASELINE=$(git rev-parse HEAD)

git show "$RELEASE:install_v14.sh" > /root/install_v14.sh

# 1. read-only preflight (no changes)
sudo AEGIS_RELEASE_COMMIT="$RELEASE" AEGIS_BASELINE_COMMIT="$BASELINE" \
    bash /root/install_v14.sh --preflight

# 2. installation
sudo AEGIS_RELEASE_COMMIT="$RELEASE" AEGIS_BASELINE_COMMIT="$BASELINE" \
    bash /root/install_v14.sh 2>&1 | tee /root/install_v14_$(date +%Y%m%d_%H%M%S).log
```

Optional: `AEGIS_REQUIRE_SIGNED_COMMIT=1` additionally requires `git verify-commit` to succeed.

Installer sequence: prechecks (root, tools, lock, release SHA in `origin/main`, installer integrity, baseline = HEAD, clean worktree, configuration, container health, migration registry, disk) → database dump + Git bundle (`scripts/aegis_backup.sh`) → source backup (`git archive` of the baseline) → rollback image tags → checkout of the release → HMAC key → `compose build --pull api frontend` (frontend unit tests run in the build) → quarantine storage → server tests (backend pytest, OpenAPI v1.0 compatibility, frontend permission export check) on an exported release tree in a read-only, capability-free container → pending `0005`–`0008` → API deploy + health + version → frontend deploy + health → runtime checks (security headers on API and through the frontend proxy, single header values, no server version, V14 OpenAPI paths, HMAC key readable, quarantine writable and private) → container hardening (read-only root, `no-new-privileges`, all capabilities dropped, not privileged, memory limit, non-root user, SELinux label) → restore verification of the fresh dump.

On success the checkout stays detached at the release commit with a clean worktree.

## Hotfix 0.14.1

Baseline is the installed V14 commit `4f6c92e1a93381eeeda9f4332a843d0c1040658e`; the release is the merge
commit of the hotfix pull request on `release/v14.x`. No migrations are pending (0005–0008 are already
registered); the installer rebuilds both images, runs the server tests, recreates API and frontend and keeps
`rollback-pre-v14-<stamp>` image tags plus the database dump for rollback.

```bash
cd /opt/aegis-nexus
git fetch --prune origin
RELEASE=$(git rev-parse origin/release/v14.x)   # merge commit of the approved hotfix PR
BASELINE=$(git rev-parse HEAD)                   # expected 4f6c92e1a93381eeeda9f4332a843d0c1040658e
git show "$RELEASE:install_v14.sh" > /root/install_v14.sh
sudo AEGIS_RELEASE_COMMIT="$RELEASE" AEGIS_BASELINE_COMMIT="$BASELINE" bash /root/install_v14.sh --preflight
sudo AEGIS_RELEASE_COMMIT="$RELEASE" AEGIS_BASELINE_COMMIT="$BASELINE" \
    bash /root/install_v14.sh 2>&1 | tee /root/install_v14_0_1_$(date +%Y%m%d_%H%M%S).log
```

Acceptance: `/api/v1/version` reports `0.14.1-working`; uploading `02_aegis_nexus_scenario_dataset_UTF8.csv`
through the web UI returns 201 and the stored `sha256` equals the source file; files 01 and 03 still upload.

## Smoke test

Requires three distinct accounts of the active organization: an uploader (Analyst) and two Admin reviewers. The smoke generates its own random synthetic infrastructure CSV — do **not** use the preliminary KZ file or any production dataset.

```bash
sudo AEGIS_SMOKE_UPLOADER=<analyst> \
     AEGIS_SMOKE_REVIEWER_1=<admin-1> \
     AEGIS_SMOKE_REVIEWER_2=<admin-2> \
     /opt/aegis-nexus/scripts/run_v14_external_dataset_smoke.sh
```

Passwords are prompted without echo. For non-interactive runs set `AEGIS_SMOKE_UPLOADER_PASSWORD_FILE`, `AEGIS_SMOKE_REVIEWER_1_PASSWORD_FILE`, `AEGIS_SMOKE_REVIEWER_2_PASSWORD_FILE` (files with mode `0600`). The smoke prints only statuses, problem codes, identifiers and counts — never passwords, cookies, CSRF tokens, response bodies or rows.

Steps: frontend and API version → login ×3 → upload → quarantine → validation job (target `incident`) → profiling report (no warning/critical findings expected) → provenance (`no_personal_data`) → policy approvable → non-creator submission denied → submission → self-approval denied → first approval (still pending) → duplicate vote denied → second independent approval → approved → immutability (provenance, re-submission, late vote, finding resolution) → checksum unchanged → logout ×3 (sessions invalid).

The run leaves an approved, immutable synthetic dataset version `aegis-smoke-v14-<timestamp>` and its audit trail. CI runs the same smoke against a fresh PostgreSQL 17 database (job `Release · V14 external dataset smoke`).

## Rollback

**Automatic runtime rollback.** Any failure after checkout returns the source to the baseline commit (`git checkout --force --detach $BASELINE`). If containers were already replaced, the saved images (`aegis-nexus-api:rollback-pre-v14-<stamp>`, `aegis-nexus-frontend:rollback-pre-v14-<stamp>`) are re-tagged to the baseline image names and the API and frontend are recreated without rebuilding, followed by health checks.

**Database.** Migrations are not reverted automatically. `0005`–`0008` only add V14 objects (tables, functions, triggers on V14 tables), so the V13 runtime works with the migrated schema. Restore the database only if it is actually required, e.g. after data damage:

```bash
# stop writers
docker compose -f compose.yaml -f compose.backend.yaml stop api frontend
# restore the verified pre-install dump (path printed by the installer)
docker exec -i aegis-postgres sh -c \
  'pg_restore --clean --if-exists --exit-on-error --no-owner --no-acl -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
  < /var/backups/aegis-nexus/postgres/aegis_nexus_<stamp>.dump
docker compose -f compose.yaml -f compose.backend.yaml up -d --no-build api frontend
```

This discards every change made after the backup, including V14 data. Run `scripts/aegis_restore_verify.sh <dump>` first if the dump has not been verified on this host.

**Manual runtime rollback after a successful install** (e.g. a problem found by the smoke):

```bash
cd /opt/aegis-nexus
git checkout --force --detach <BASELINE>
docker tag aegis-nexus-api:rollback-pre-v14-<stamp> aegis-nexus-api:0.13.0-working
docker tag aegis-nexus-frontend:rollback-pre-v14-<stamp> aegis-nexus-frontend:0.3.1-risk
docker compose -f compose.yaml -f compose.backend.yaml up -d --no-build --force-recreate --no-deps api
docker compose -f compose.yaml -f compose.backend.yaml up -d --no-build --force-recreate --no-deps frontend
```

`secrets/ml_fingerprint_key` and `/var/lib/aegis-nexus/ml-quarantine` can stay in place; V13 does not use them.

Backups: `/var/backups/aegis-nexus/{postgres,git,manifests,releases}` (mode `0700`/`0600`).

## After deployment

1. Run the smoke test.
2. Create a fresh backup (`scripts/aegis_backup.sh`) and verify it (`scripts/aegis_restore_verify.sh`).
3. Tag the deployed commit, e.g. `git tag -a v0.14.0-working <RELEASE>`, when the release is accepted.
