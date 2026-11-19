# AEGIS NEXUS frontend 0.7.0-working — Workspace Stage 2

Status: **prepared, not deployed.** Installing it needs a separate Project Lead Approval.
No release tag is created by this change. The worker stays off; C2/C3/C4, V14.6c and moving the
ML block are not part of it.

## What changes

Frontend only, `0.6.1-working` → `0.7.0-working` (`frontend/package.json`,
`frontend/package-lock.json`, the image tag `aegis-nexus-frontend:0.7.0-working` in
`compose.backend.yaml`). Minor version: a new user scenario. Content: Workspace Stage 2
(PR #53, merge `4be5cc6c`) — «Новый запуск моделирования → понятный результат» in the Рабочая
панель:

- `/workspace/simulations/new` — a five-step wizard (model → scenario → parameters → protective
  measures without/with a published control set → review and launch) with the backend
  compatibility rules and an exact view of the request body;
- `/workspace/simulations/:runId` — run state (preparing / running / completed / failed /
  cancelled) and a readable result: summary, metrics present in the API, affected assets with
  honest unknown states, comparable-pair check, cascade chain, links to the Console.

Unchanged: API `0.16.2-working` (image, container and `/api/v1/version`), the OpenAPI document
`0.16.0-working` and generated types, the database and migrations 0001–0014, backend
permissions, nginx configuration and security headers, container hardening, the worker (flag
false or absent, `aegis_worker` NOLOGIN, no `aegis-ml-worker`). The published installers
`install_frontend_0_6_0.sh`, `install_frontend_0_6_1.sh` and their READMEs are unchanged.

## Installation (after a Project Lead Approval)

Installed baseline: the frontend 0.6.1 release `61ad353d71ca1078b703d69c163c31f15c219df3`
(API 0.16.2-working, frontend 0.6.1-working, migrations 0001–0014, worker disabled). The
installer does not trust this constant: it requires the server HEAD to equal
`AEGIS_BASELINE_COMMIT`, the baseline to be on the reviewed line `origin/main`, and the release to
be merged into `origin/main` and to descend from the baseline. Both values must be full 40-character
SHAs.

Release: the merge commit of the approved 0.7.0 PR on `main` (`<RELEASE_SHA>` below).

```bash
cd /opt/aegis-nexus
sudo git fetch --prune origin
RELEASE=<RELEASE_SHA>                   # full merge commit SHA of the approved 0.7.0 PR on main
BASELINE=$(git rev-parse HEAD)          # expected 61ad353d71ca1078b703d69c163c31f15c219df3
sudo sh -c "git show $RELEASE:install_frontend_0_7_0.sh > /root/install_frontend_0_7_0.sh"
sudo chmod 0700 /root/install_frontend_0_7_0.sh
sudo sha256sum /root/install_frontend_0_7_0.sh
git show $RELEASE:install_frontend_0_7_0.sh | sha256sum      # must match the line above

# 1. read-only checks
sudo AEGIS_RELEASE_COMMIT="$RELEASE" AEGIS_BASELINE_COMMIT="$BASELINE" bash /root/install_frontend_0_7_0.sh --preflight
# 2. read-only checks + the exact plan
sudo AEGIS_RELEASE_COMMIT="$RELEASE" AEGIS_BASELINE_COMMIT="$BASELINE" bash /root/install_frontend_0_7_0.sh --dry-run
# 3. installation, independent of the SSH session; the log is created by root with mode 0600
sudo sh -c "umask 077; AEGIS_RELEASE_COMMIT='$RELEASE' AEGIS_BASELINE_COMMIT='$BASELINE' \
  nohup setsid bash /root/install_frontend_0_7_0.sh > /root/install_frontend_0_7_0.log 2>&1 < /dev/null & \
  echo \$! > /root/install_frontend_0_7_0.pid"
sudo tail -f /root/install_frontend_0_7_0.log    # INSTALLATION COMPLETE or ERROR (Ctrl+C stops only tail)
```

Do not start a second instance (the installer holds a lock) and do not intervene on an error:
the installer rolls back by itself. The image build downloads npm packages (cached by BuildKit);
on the slow server link it can take a while. A re-run on an installed `0.7.0-working` is safe.

### Preconditions (read-only, `--preflight`)

Root; required tools (`git docker curl sha256sum awk flock python3 cmp df`); the installer lock;
full SHAs; release present and merged into `origin/main`; release descends from the baseline;
server HEAD equals the baseline; baseline on `origin/main`; clean worktree; the installer is
byte-identical to the release blob; the release contains the frontend and release files
(Dockerfile, nginx config, package files, Workspace Stage 2 pages, compose files, this README);
`frontend/package.json` in the release is `0.7.0-working`; `compose.backend.yaml` in the release
pins `aegis-nexus-api:0.16.2-working` and `aegis-nexus-frontend:0.7.0-working`; `.env` present
with the worker flag false or absent; `aegis-postgres`, `aegis-api` and `aegis-frontend` healthy;
API `0.16.2-working` (version and image); running frontend `0.6.1-working` (or `0.7.0-working`
on a re-run); migrations 0001–0014 registered; `aegis_worker` NOLOGIN without sessions; no
`aegis-ml-worker` container; at least 5 GiB free for backups and Docker. The published OpenAPI
digest is recorded before any change.

### Expected dry-run plan

```
DRY RUN: backup: docker tag sha256:<running frontend image id> aegis-nexus-frontend:rollback-pre-0-7-0-<stamp>
DRY RUN: backup: git archive <baseline> -> /var/backups/aegis-nexus/releases/pre_frontend_0_7_0_<stamp>_<baseline12>.tar.gz
DRY RUN: backup: no database backup (the database is not written by this release)
DRY RUN: checkout: git checkout --force --detach <RELEASE_SHA>
DRY RUN: build: docker compose -f compose.yaml -f compose.backend.yaml build --pull frontend -> aegis-nexus-frontend:0.7.0-working (unit tests + production build inside the image; API aegis-nexus-api:0.16.2-working kept)
DRY RUN: deploy: docker compose -f compose.yaml -f compose.backend.yaml up -d --no-build --force-recreate --no-deps frontend (API container not recreated)
DRY RUN: runtime checks: API container, version 0.16.2-working and OpenAPI <digest> unchanged; SPA routes / /workspace /workspace/simulations/new /workspace/simulations/test-run-id /console /console/infrastructure/models /console/simulation /console/simulation/runs /console/risks /console/settings /infrastructure /simulation/compare /risks /settings -> index.html with security headers; bundle markers …; 0.6.1 markers …; 0.7.0 markers …; absent: Обновите frontend; API via proxy; container hardening; no aegis-ml-worker, aegis_worker NOLOGIN
DRY RUN: keep: aegis-nexus-frontend:0.6.1-working is not rebuilt or retagged (the build writes aegis-nexus-frontend:0.7.0-working only)
DRY RUN: rollback on failure: baseline checkout, frontend image tag aegis-nexus-frontend:0.6.1-working, frontend container; API, database and worker untouched
```

### Backup and rollback artifacts

- `aegis-nexus-frontend:rollback-pre-0-7-0-<stamp>` — a second name for the image that actually
  ran before the installation (taken from the running container, not from a tag);
- `/var/backups/aegis-nexus/releases/pre_frontend_0_7_0_<stamp>_<baseline12>.tar.gz` — `git
  archive` of the baseline, mode 0600, its sha256 is printed in the log;
- no database backup: the installer sends only `SELECT` statements to the database (pre- and
  post-checks) and never writes to it.

The build writes only `aegis-nexus-frontend:0.7.0-working`; `0.6.1-working` is neither rebuilt
nor moved. A re-run creates a new time-stamped rollback tag and does not touch earlier ones.

### Sequence and runtime checks

prechecks → backups → checkout → build **frontend only** (the Dockerfile runs the frontend unit
tests and the production build) → recreate **frontend only** → runtime checks:

- HEAD is the release commit, detached, clean worktree;
- `aegis-frontend` runs `aegis-nexus-frontend:0.7.0-working` and is healthy;
- API container not recreated (same ID), healthy, `0.16.2-working`, OpenAPI digest unchanged;
- `/`, `/workspace`, `/workspace/simulations/new`, `/workspace/simulations/test-run-id` (only the
  SPA is checked, not the run), `/console`, `/console/infrastructure/models`, `/console/simulation`,
  `/console/simulation/runs`, `/console/risks`, `/console/settings` and the old `/infrastructure`,
  `/simulation/compare`, `/risks`, `/settings` answer 200 with the application page and exactly one
  set of security headers (CSP, X-Content-Type-Options, X-Frame-Options, Referrer-Policy,
  Permissions-Policy), no server version;
- API via the frontend proxy: `0.16.2-working`, the same headers, `Cache-Control: no-store`;
- the JS bundle contains the Workspace/Console routes and the V14.6b client, the 0.6.1 markers
  (`"available"`, `Сервер: `, `ok:"доступен"`, «Контракт API backend», «OpenAPI сборки frontend»)
  and the 0.7.0 Workspace Stage 2 markers (`/workspace/simulations/new`, `/workspace/simulations/`,
  «Новый запуск моделирования», «Краткий вывод», «Сопоставимый запуск», «Технические детали»);
  the stale «Обновите frontend» is absent. `\uXXXX` escapes and quote styles are normalised; the
  same lists are checked against the real production bundle in CI
  (`frontend/e2e/release-bundle.spec.ts`);
- `aegis-frontend` hardening: non-root user, read-only root filesystem, `no-new-privileges`, all
  capabilities dropped, not privileged, memory limit;
- no `aegis-ml-worker`, `aegis_worker` NOLOGIN; the migration registry is unchanged.

### Checks after the installation (shell)

```bash
cd /opt/aegis-nexus
git rev-parse HEAD; git status --porcelain                       # <RELEASE_SHA>; empty
sudo docker inspect aegis-frontend --format '{{.Config.Image}}'  # aegis-nexus-frontend:0.7.0-working
sudo docker inspect aegis-api --format '{{.Id}} {{.Config.Image}} {{.State.StartedAt}}'  # unchanged
curl -fsS http://192.168.1.192:8000/api/v1/version               # "version": "0.16.2-working"
curl -fsS http://192.168.1.192:8000/api/v1/health/ready          # {"status":"ready","database":"available"}
sudo docker image ls aegis-nexus-frontend                        # 0.6.1-working, 0.7.0-working, rollback-pre-0-7-0-<stamp>
sudo docker ps -a --filter name=aegis-ml-worker                  # empty
```

### Manual browser acceptance (http://192.168.1.192:8080/, hard reload Ctrl+F5)

1. `/workspace`: «Сервер: доступен» with a green dot; the Overview works; «Новый запуск» is shown
   to Администратор/Аналитик.
2. `/workspace/simulations/new`: a five-step wizard; choosing the model, scenario, parameters and
   «Без мер защиты (baseline)» / «С опубликованным набором мер (treated)»; the safety note; the
   review step shows the summary and «Что будет отправлено на сервер» with the correct body.
3. **Creating a test run requires a separate Project Lead Approval.** Until then check the wizard
   up to the review step without pressing «Запустить моделирование» (no POST).
4. An existing completed run (`/workspace/simulations/<id>`): readable state and result, honest
   asset states, the comparable-pair check, the Console links («Открыть в консоли»).
5. `/console/...` pages and old addresses (for example `/settings` → `/console/settings`) work.
6. Switching Рабочая панель ↔ Техническая консоль keeps the session.

## Rollback

1. Automatic on any installer failure: baseline checkout, frontend image tag and frontend
   container. The API, the database and the worker are never touched.
2. Manual back to `0.6.1-working` (the `0.6.1-working` tag stays on the installed image; the
   rollback tag is a second name; the source archive is in `/var/backups/aegis-nexus/releases/`):
   ```bash
   cd /opt/aegis-nexus
   sudo git checkout --force --detach 61ad353d71ca1078b703d69c163c31f15c219df3
   # only if the 0.6.1-working tag was removed or moved:
   sudo docker tag aegis-nexus-frontend:rollback-pre-0-7-0-<stamp> aegis-nexus-frontend:0.6.1-working
   sudo docker compose -f compose.yaml -f compose.backend.yaml up -d --no-build --force-recreate --no-deps frontend
   sudo docker inspect aegis-frontend --format '{{.Config.Image}}'   # aegis-nexus-frontend:0.6.1-working
   ```
   Frontend 0.6.1 works with API 0.16.2 unchanged (it is the combination installed now); the
   Workspace Stage 2 screens disappear with it.

## Not changed

API, OpenAPI and generated types, database, migrations, backend permissions,
`aegis_backup.sh`, nginx configuration, worker and its activation scripts,
`install_frontend_0_6_0.sh`, `install_frontend_0_6_1.sh` and their READMEs, release tags.
