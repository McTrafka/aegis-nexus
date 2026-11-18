# AEGIS NEXUS frontend 0.6.1-working — acceptance hotfix

Status: **prepared, not deployed.** Installing it needs a separate Project Lead decision.
No release tag is created by this change. The worker stays off; C2/C3/C4 and V14.6c are not
part of it.

## What changes

Frontend only, `0.6.0-working` → `0.6.1-working` (`frontend/package.json`,
`frontend/package-lock.json`, the image tag `aegis-nexus-frontend:0.6.1-working` in
`compose.backend.yaml`). Content: the hotfix of PR #51 (merge `e025afe9`), which fixed the two
false warnings of the 0.6.0 Project Lead Acceptance:

- the sidebar status: the official `/api/v1/health/ready` answer
  `{"status": "ready", "database": "available"}` is shown as «Сервер: доступен» (401 stays a
  session warning, 503 and network errors stay «недоступен», unknown values «требует внимания»);
- Settings → Система: no false «Обновите frontend». The frozen API contract
  (`/api/v1/api-contract`, «Контракт API backend: 1.0 · frozen») and the OpenAPI version of the
  frontend build («OpenAPI сборки frontend: 0.16.0-working») are shown for information only.

Unchanged: API `0.16.2-working` (image, container and `/api/v1/version`), the OpenAPI document
and generated types, the database and migrations 0001–0014, backend permissions, nginx
configuration and security headers, container hardening, the worker (flag false,
`aegis_worker` NOLOGIN, no `aegis-ml-worker`). `install_frontend_0_6_0.sh` and its README are
published and unchanged.

Version policy: patch bump of the frontend for a bug fix; the API version does not change
because the API is not rebuilt. The running `0.6.0-working` image is not rebuilt under its tag.

## Installation (after a Project Lead decision)

Baseline: the installed frontend 0.6.0 release `45a3502e4c4fe0e91eae6bc14bd294a715ed4145`
(API 0.16.2-working, frontend 0.6.0-working, migrations 0001–0014, worker disabled).
Release: the merge commit of the approved 0.6.1 PR on `main` (`<RELEASE_SHA>` below).

```bash
cd /opt/aegis-nexus
sudo git fetch --prune origin
RELEASE=<RELEASE_SHA>                   # full merge commit SHA of the approved 0.6.1 PR on main
BASELINE=$(git rev-parse HEAD)          # expected 45a3502e4c4fe0e91eae6bc14bd294a715ed4145
sudo sh -c "git show $RELEASE:install_frontend_0_6_1.sh > /root/install_frontend_0_6_1.sh"
sudo AEGIS_RELEASE_COMMIT="$RELEASE" AEGIS_BASELINE_COMMIT="$BASELINE" bash /root/install_frontend_0_6_1.sh --preflight
sudo AEGIS_RELEASE_COMMIT="$RELEASE" AEGIS_BASELINE_COMMIT="$BASELINE" bash /root/install_frontend_0_6_1.sh --dry-run
sudo AEGIS_RELEASE_COMMIT="$RELEASE" AEGIS_BASELINE_COMMIT="$BASELINE" \
    nohup setsid bash /root/install_frontend_0_6_1.sh > /root/install_frontend_0_6_1.log 2>&1 &
tail -f /root/install_frontend_0_6_1.log
```

The image build downloads npm packages (cached by BuildKit between attempts); on the slow
server link it can take a while, hence `nohup setsid`. A re-run on an installed
`0.6.1-working` is safe (same checks, the frontend is rebuilt and recreated again).

Preconditions checked (read-only): release on `origin/main` and a descendant of the baseline,
installer identical to the release blob, `frontend/package.json` in the release is
0.6.1-working, clean worktree, `.env` present with the worker flag false or absent;
`aegis-postgres`, `aegis-api` and `aegis-frontend` healthy; API `0.16.2-working` (version and
image), frontend `0.6.0-working` (or `0.6.1-working` on a re-run); migrations 0001–0014
registered; `aegis_worker` NOLOGIN without sessions; no `aegis-ml-worker` container; at least
5 GiB free for backups and Docker. The published OpenAPI digest is recorded.

Sequence: prechecks → backups (frontend rollback tag
`aegis-nexus-frontend:rollback-pre-0-6-1-<stamp>` on the running image, `git archive` of the
baseline in `/var/backups/aegis-nexus/releases/pre_frontend_0_6_1_<stamp>_<baseline12>.tar.gz`;
no database backup — the database is not written) → checkout → build **frontend only**
(writes `aegis-nexus-frontend:0.6.1-working`; the Dockerfile runs the frontend unit tests and
the production build) → recreate **frontend only** → runtime checks:

- API container not recreated, healthy, `0.16.2-working`, OpenAPI digest unchanged;
- `/`, `/workspace`, `/console`, `/console/infrastructure/models`, `/console/simulation/runs`,
  `/console/risks`, `/console/settings` and the old `/infrastructure`, `/simulation/compare`,
  `/risks`, `/settings` answer 200 with the application page (`index.html`) and exactly one set
  of security headers (CSP, X-Content-Type-Options, X-Frame-Options, Referrer-Policy,
  Permissions-Policy), no server version;
- API via the frontend proxy: `0.16.2-working`, the same headers, `Cache-Control: no-store`;
- the JS bundle is served and contains the Workspace/Console routes, the V14.6b client and the
  0.6.1 markers: the health contract `"available"`, the sidebar label «Сервер: доступен»
  (`Сервер: ` + `ok:"доступен"`), «Контракт API backend», «OpenAPI сборки frontend»; the stale
  «Обновите frontend» is absent (the same markers are checked against the real production
  bundle in CI, `frontend/e2e/release-bundle.spec.ts`);
- `aegis-frontend` hardening: read-only root filesystem, `no-new-privileges`, all capabilities
  dropped, not privileged, memory limit, non-root user;
- no `aegis-ml-worker`, `aegis_worker` NOLOGIN; the migration registry is only read.

### Checks after the installation (shell)

```bash
cd /opt/aegis-nexus
git rev-parse HEAD                                            # <RELEASE_SHA>
sudo docker inspect aegis-frontend --format '{{.Config.Image}}'  # aegis-nexus-frontend:0.6.1-working
sudo docker inspect aegis-api --format '{{.Config.Image}} {{.State.StartedAt}}'  # 0.16.2-working, start time unchanged
curl -fsS http://192.168.1.192:8000/api/v1/version            # "version": "0.16.2-working"
curl -fsS http://192.168.1.192:8000/api/v1/health/ready       # {"status":"ready","database":"available"}
sudo docker image ls aegis-nexus-frontend                     # 0.6.0-working, 0.6.1-working, rollback-pre-0-6-1-<stamp>
sudo docker ps -a --filter name=aegis-ml-worker               # empty
```

### Manual browser acceptance (http://192.168.1.192:8080/, hard reload Ctrl+F5)

1. `/workspace`: the sidebar shows «Сервер: доступен» with a green dot (tooltip:
   `API: ready · database: available · backend 0.16.2-working`).
2. Техническая консоль → Система (`/console/settings`): no «Обновите frontend»; the card
   «Система» shows «Контракт API backend: 1.0 · frozen», «OpenAPI сборки frontend:
   0.16.0-working», «База данных: available» (green).
3. Log in as `aegisadmin`; switching «Рабочая панель / Техническая консоль» keeps the session.
4. An old bookmark (for example `/settings`) opens `/console/settings`.

## Rollback

1. Automatic on any installer failure: baseline checkout, frontend image tag and frontend
   container. The API, the database and the worker are never touched.
2. Manual back to `0.6.0-working` (the `0.6.0-working` tag stays on the installed image; the
   rollback tag is a second name; the source archive is in `/var/backups/aegis-nexus/releases/`):
   ```bash
   cd /opt/aegis-nexus
   sudo git checkout --force --detach 45a3502e4c4fe0e91eae6bc14bd294a715ed4145
   # only if the 0.6.0-working tag was removed or moved:
   sudo docker tag aegis-nexus-frontend:rollback-pre-0-6-1-<stamp> aegis-nexus-frontend:0.6.0-working
   sudo docker compose -f compose.yaml -f compose.backend.yaml up -d --no-build --force-recreate --no-deps frontend
   sudo docker inspect aegis-frontend --format '{{.Config.Image}}'   # aegis-nexus-frontend:0.6.0-working
   ```
   Frontend 0.6.0 works with API 0.16.2 unchanged (it is the combination installed now); the
   two false warnings return with it.

## Not changed

API, OpenAPI and generated types, database, migrations, backend permissions,
`aegis_backup.sh`, nginx configuration, worker and its activation scripts,
`install_frontend_0_6_0.sh`, release tags.
