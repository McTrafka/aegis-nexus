# AEGIS NEXUS backend upgrade: OpenAPI contract 0.22.0-working, simulator 0.11.0, python-multipart 0.0.34

Status: **prepared, not deployed.** Installing it needs a separate Project Lead Approval.
The worker stays off. No release tag is created by this change.

`install_backend_0_22_0.sh` upgrades the API of a running stand that was built from main `95583ad`
(API image `aegis-nexus-api:0.16.2-working`, OpenAPI contract `0.21.0-working`) to the release commit:

| What | Before | After |
| --- | --- | --- |
| OpenAPI `info.version` | `0.21.0-working` | `0.22.0-working` (read-only endpoints added by `c06c03e`) |
| `/api/v1/version` (`app_version`) | `0.16.2-working` | `0.16.2-working` (**the label is not changed**) |
| Simulator (`aegis_nexus.simulation_engine.SIMULATOR_VERSION`) | `0.10.0` | `0.11.0` (engine fixes) |
| `python-multipart` in the API image | older | `0.0.34` |
| Database | migrations `0001`-`0017` | **unchanged**: this installer applies no migration |

Only the API container is rebuilt and recreated. PostgreSQL, the frontend and the HTTPS edge are not
touched (their container IDs are compared before and after). Because the label stays
`0.16.2-working`, the installer decides by the contract the running API really publishes.

## Layouts

- **HTTPS edge stand** (`aegis-edge` exists; `.env` has `AEGIS_PUBLIC_HOSTNAME`, `AEGIS_EDGE_MODE=https`,
  `AEGIS_EDGE_BIND_IPV4`; see `docs/deploy-lan-https.md`): compose set
  `-f compose.yaml -f compose.backend.yaml -f compose.cloud.yaml`. The API publishes no port.
- **LAN layout**: `-f compose.yaml -f compose.backend.yaml`; with `AEGIS_LAN_HARDENING=1` (exported or
  in `.env`) `-f compose.lan-hardening.yaml` is added (API on `127.0.0.1:8000`). The two overlays are
  never combined; the installer refuses that.

Example stand: host `192.168.1.192`, checkout `/opt/aegis-nexus` (detached HEAD), `.env` with
`AEGIS_PUBLIC_HOSTNAME=aegis.lan`, `AEGIS_EDGE_MODE=https`, `AEGIS_EDGE_BIND_IPV4=192.168.1.192`,
`AEGIS_EDGE_HSTS_MAX_AGE=0`; containers `aegis-postgres`, `aegis-api`, `aegis-frontend`, `aegis-edge`.

## Commands

```bash
cd /opt/aegis-nexus && git fetch --prune origin
git show <RELEASE_SHA>:install_backend_0_22_0.sh > /root/install_backend_0_22_0.sh
git rev-parse HEAD        # = <CURRENT_SHA>, e.g. 1516e72... (full 40-character SHA required)

AEGIS_RELEASE_COMMIT=<RELEASE_SHA> AEGIS_BASELINE_COMMIT=<CURRENT_SHA> \
    bash /root/install_backend_0_22_0.sh --preflight     # read-only checks
AEGIS_RELEASE_COMMIT=<RELEASE_SHA> AEGIS_BASELINE_COMMIT=<CURRENT_SHA> \
    bash /root/install_backend_0_22_0.sh --dry-run       # read-only checks + the exact plan
AEGIS_RELEASE_COMMIT=<RELEASE_SHA> AEGIS_BASELINE_COMMIT=<CURRENT_SHA> \
    nohup setsid bash /root/install_backend_0_22_0.sh > /root/install_backend_0_22_0.log 2>&1 &
```

Configurable: `AEGIS_PROJECT_DIR` (default `/opt/aegis-nexus`), `AEGIS_BACKUP_ROOT` (default
`/var/backups/aegis`), `AEGIS_INSTALL_LOCK`, `AEGIS_LAN_HARDENING`, `AEGIS_REQUIRE_SIGNED_COMMIT=1`.

## Preflight (read-only)

Root; tools; git checkout with a detached, clean HEAD equal to `AEGIS_BASELINE_COMMIT` (or to the release
on a re-run); full 40-character SHAs; the installer is byte-identical to `install_backend_0_22_0.sh` in the
release commit (`git show ... | cmp`); the release is merged into `origin/main` and descends from the
baseline; the release pins `aegis-nexus-api:0.16.2-working`, `SIMULATOR_VERSION = "0.11.0"`,
`python-multipart==0.0.34` and carries `frontend/contract/openapi-0.22.0-working.json`; the worker flag in
`.env` is false/absent and no `aegis-ml-worker` container exists; postgres, API and frontend (and the edge)
are healthy; the served version is `0.16.2-working`; the served contract is `0.21.0-working` (upgrade) or
already `0.22.0-working` with the digest of the release file (then **nothing is pending**, exit 0);
the running API image is `aegis-nexus-api:0.16.2-working` and the tag still points at it; the migration
registry equals **exactly** the set the release's `migrations/` directory defines (`0001`-`0017`): a release
with a new migration, a missing one or an unknown registered version is refused, because this installer
applies none; at least 5 GiB free for the backups and Docker.

## Expected plan (`--dry-run`)

1. backup directory `/var/backups/aegis/<timestamp>` (mode 0700): `pg_dump -Fc`, roles-only dump without
   passwords, SHA-256 manifest;
2. `docker tag <running image id> aegis-nexus-api:rollback-pre-0-22-0-<timestamp>`
   (**mandatory**: the new build reuses the tag `0.16.2-working`);
3. `git checkout --force --detach <RELEASE_SHA>`;
4. `docker compose <set> build --pull api`;
5. `docker compose <set> up -d --no-build --force-recreate --no-deps api`;
6. runtime checks; 7. next step.

## Runtime checks (inside the `aegis-api` container unless stated)

`/api/v1/health/ready` = 200; version `0.16.2-working`; OpenAPI `info.version` `0.22.0-working` and its
canonical sha256 (keys sorted) equal to `frontend/contract/openapi-0.22.0-working.json` of the release;
simulator `0.11.0` (`from aegis_nexus.simulation_engine import SIMULATOR_VERSION`; the same value is written
into every run as `simulator.version`); `python-multipart` `0.0.34` (`importlib.metadata`); the migration
registry is unchanged; the `aegis-api` container is healthy and was recreated; postgres, frontend and edge
container IDs are unchanged. On the edge stand additionally
`curl -k --resolve aegis.lan:443:192.168.1.192 https://aegis.lan/api/v1/health/ready` = 200.

## Automatic rollback

Any failure after the first change: the rollback tag is moved back to `aegis-nexus-api:0.16.2-working`,
the checkout returns to the baseline, `up -d --no-build --force-recreate --no-deps api` recreates the
previous API, and the installer verifies that the contract is `0.21.0-working` again. **The database is
untouched** (no migrations): no restore is needed. The output lists the backup directory and the next steps.

## Manual rollback

```bash
cd /opt/aegis-nexus
docker tag aegis-nexus-api:rollback-pre-0-22-0-<timestamp> aegis-nexus-api:0.16.2-working
git checkout --force --detach <CURRENT_SHA>
docker compose -f compose.yaml -f compose.backend.yaml -f compose.cloud.yaml \
    up -d --no-build --force-recreate --no-deps api
docker exec aegis-api python -c 'import json,urllib.request as u; print(json.load(u.urlopen("http://127.0.0.1:8000/api/openapi.json"))["info"]["version"])'   # 0.21.0-working
```

Drop `-f compose.cloud.yaml` on the LAN layout (use `-f compose.lan-hardening.yaml` if it was in use).
The database dump in the backup directory is only needed if something outside this installer changed the data.

## After the installation

- Results computed before the upgrade carry `simulator_version` `0.10.0` and stay explainable; new runs
  carry `0.11.0`.
- Install the frontend 0.10.0 with `install_frontend_0_10_0.sh` (it requires exactly this contract and
  refuses an API that publishes another one): `AEGIS_RELEASE_COMMIT=<SHA> AEGIS_BASELINE_COMMIT=<this release SHA>`.
- A re-run of this installer on an already upgraded API prints `NOTHING PENDING` and changes nothing.
