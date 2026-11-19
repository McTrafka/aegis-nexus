# AEGIS NEXUS frontend 0.8.0-working — Workspace Stage 3

Status: **prepared, not deployed.** Installing it needs a separate Project Lead Approval.
No release tag is created by this change. The worker stays off; C2/C3/C4, V14.6c and moving the
ML block are not part of it.

## What changes

Frontend only, `0.7.0-working` → `0.8.0-working` (`frontend/package.json`,
`frontend/package-lock.json`, the image tag `aegis-nexus-frontend:0.8.0-working` in
`compose.backend.yaml`). Minor version: a new user scenario. Content:

- Workspace Stage 3 (PR #55, merge `09ca4f7a`) — the risk owner's screens in the Рабочая панель:
  - `/workspace/risks` — the list of risks to work on (priority order, filters «Активные»,
    «Требуют внимания», «Принятые и закрытые», «Все доступные»);
  - `/workspace/risks/:riskId` — the read-only risk card: «Следующее действие», owner, «До мер» /
    «После мер» with the assessment history, «Меры реагирования» (overdue first), «Затронутые
    активы» by name, origin, collapsed «Технические детали»; independent local errors with «Повторить»;
  - the navigation item «Риски — Оценки и меры реагирования».
- Wording fix (PR #56, merge `02ea8e10`): «Следующее действие» names the actual level
  («уровень риска критический» / «уровень риска высокий»); the console button has one label,
  «Открыть в Технической консоли».

Unchanged: API `0.16.2-working` (image, container and `/api/v1/version`), the OpenAPI document
`0.16.0-working` (`frontend/contract/openapi-0.16.0-working.json`) and generated types, the
database and migrations 0001–0014, backend permissions, nginx configuration and security headers,
container hardening, the worker (flag false or absent, `aegis_worker` NOLOGIN, no
`aegis-ml-worker`). The published installers `install_frontend_0_6_0.sh`,
`install_frontend_0_6_1.sh`, `install_frontend_0_7_0.sh` and their READMEs are unchanged.

## Installation (after a Project Lead Approval)

Installed baseline: the frontend 0.7.0 line at `7e0f7155a9ac1f187466d5be0282f44fbb7e92c2`
(API 0.16.2-working, frontend 0.7.0-working, migrations 0001–0014, worker disabled). The
installer does not trust this constant: it requires the server HEAD to equal
`AEGIS_BASELINE_COMMIT` (detached, clean worktree), the baseline to be on the reviewed line
`origin/main`, and the release to be merged into `origin/main` and to descend from the baseline.
Both values must be full 40-character SHAs.

Release: the merge commit of the approved 0.8.0 PR on `main` (`<RELEASE_SHA>` below).

```bash
cd /opt/aegis-nexus
sudo git fetch --prune origin
RELEASE=<RELEASE_SHA>                   # full merge commit SHA of the approved 0.8.0 PR on main
BASELINE=$(git rev-parse HEAD)          # expected 7e0f7155a9ac1f187466d5be0282f44fbb7e92c2
sudo sh -c "git show $RELEASE:install_frontend_0_8_0.sh > /root/install_frontend_0_8_0.sh"
sudo chmod 0700 /root/install_frontend_0_8_0.sh
sudo sha256sum /root/install_frontend_0_8_0.sh
git show $RELEASE:install_frontend_0_8_0.sh | sha256sum      # must match the line above

# 1. read-only checks
sudo AEGIS_RELEASE_COMMIT="$RELEASE" AEGIS_BASELINE_COMMIT="$BASELINE" bash /root/install_frontend_0_8_0.sh --preflight
# 2. read-only checks + the exact plan
sudo AEGIS_RELEASE_COMMIT="$RELEASE" AEGIS_BASELINE_COMMIT="$BASELINE" bash /root/install_frontend_0_8_0.sh --dry-run
# 3. installation, independent of the SSH session; the log is created by root with umask 077 (mode 0600)
sudo sh -c "umask 077; AEGIS_RELEASE_COMMIT='$RELEASE' AEGIS_BASELINE_COMMIT='$BASELINE' \
  nohup setsid bash /root/install_frontend_0_8_0.sh > /root/install_frontend_0_8_0.log 2>&1 < /dev/null & \
  echo \$! > /root/install_frontend_0_8_0.pid"
sudo tail -f /root/install_frontend_0_8_0.log    # INSTALLATION COMPLETE or ERROR (Ctrl+C stops only tail)
```

Do not start a second instance (the installer holds a lock) and do not intervene on an error:
the installer rolls back by itself. The image build downloads npm packages (cached by BuildKit);
on the slow server link it can take a while. A re-run on an installed `0.8.0-working` is safe.

### Preconditions (read-only, `--preflight`)

Root; required tools (`git docker curl sha256sum awk flock python3 cmp df`); the installer lock;
full SHAs; release present and merged into `origin/main`; release descends from the baseline;
server HEAD equals the baseline, is detached and the worktree is clean; baseline on `origin/main`;
the installer is byte-identical to the release blob; the release tree contains the Dockerfile,
nginx config, package files, the OpenAPI contract, the Workspace Stage 2 pages, the Workspace
Stage 3 files (`WorkspaceRisksPage.tsx`, `WorkspaceRiskPage.tsx`, `lib/riskCard.ts`), the compose
files and this README; `frontend/package.json` in the release is `0.8.0-working`;
`compose.backend.yaml` in the release pins `aegis-nexus-api:0.16.2-working` and
`aegis-nexus-frontend:0.8.0-working`; `.env` present with the worker flag false or absent;
`aegis-postgres`, `aegis-api` and `aegis-frontend` healthy; API `0.16.2-working` (version and
image); the published OpenAPI is `0.16.0-working` and its canonical sha256 (OpenAPI digest) equals
the digest of `frontend/contract/openapi-0.16.0-working.json` in the release (today
`6c6ad001434e3f5f7d3f9876743ad82de260b63be1de8820b87dd86b048bf106`); running frontend
`0.7.0-working` (or `0.8.0-working` on a re-run) and its tag points at the running image;
migrations 0001–0014 registered; `aegis_worker` NOLOGIN without sessions; no `aegis-ml-worker`
container; at least 5 GiB free for backups and Docker.

### Expected dry-run plan

```
DRY RUN: backup: docker tag sha256:<running frontend image id> aegis-nexus-frontend:rollback-pre-0-8-0-<stamp>
DRY RUN: backup: git archive <baseline> -> /var/backups/aegis-nexus/releases/pre_frontend_0_8_0_<stamp>_<baseline12>.tar.gz (mode 0600, sha256 printed)
DRY RUN: backup: no database backup (the database is not written by this release; only SELECT statements are sent)
DRY RUN: checkout: git checkout --force --detach <RELEASE_SHA>
DRY RUN: build: docker compose -f compose.yaml -f compose.backend.yaml build --pull frontend -> aegis-nexus-frontend:0.8.0-working (unit tests + production build inside the image; API aegis-nexus-api:0.16.2-working kept)
DRY RUN: deploy: docker compose -f compose.yaml -f compose.backend.yaml up -d --no-build --force-recreate --no-deps frontend (API and postgres containers not recreated)
DRY RUN: runtime checks: API container, version 0.16.2-working and OpenAPI <digest> unchanged; postgres not recreated; SPA routes / /workspace /workspace/simulations/new /workspace/simulations/test-run-id /workspace/risks /workspace/risks/test-risk-id /console /console/infrastructure/models /console/simulation /console/simulation/runs /console/risks /console/settings /infrastructure /simulation/compare /risks /settings -> index.html with security headers; bundle markers …; 0.6.1 markers …; 0.7.0 markers …; 0.8.0 markers …; absent: Обновите frontend уровень риска высокий.; API via proxy; container hardening; no aegis-ml-worker, aegis_worker NOLOGIN; migration registry unchanged
DRY RUN: keep: aegis-nexus-frontend:0.7.0-working is not rebuilt or retagged (the build writes aegis-nexus-frontend:0.8.0-working only; aegis-nexus-frontend:0.7.0-working -> sha256:<id>)
DRY RUN: rollback on failure: baseline checkout, frontend image tag aegis-nexus-frontend:0.7.0-working, frontend container; API, postgres and worker untouched
```

### Backup and rollback artifacts

- `aegis-nexus-frontend:rollback-pre-0-8-0-<stamp>` — a second name for the image that actually
  ran before the installation (taken from the running container, not from a tag; the prechecks
  require the `0.7.0-working` tag to point at that same image);
- `/var/backups/aegis-nexus/releases/pre_frontend_0_8_0_<stamp>_<baseline12>.tar.gz` — `git
  archive` of the baseline, mode 0600, its sha256 is printed in the log;
- no database backup: the installer sends only `SELECT` statements to the database (pre- and
  post-checks) and never writes to it.

The build writes only `aegis-nexus-frontend:0.8.0-working`; `0.7.0-working` is neither rebuilt
nor moved (checked after the build and after the deploy). A re-run creates a new time-stamped
rollback tag and does not touch earlier ones.

### Sequence and runtime checks

prechecks → backups → checkout → build **frontend only** (the Dockerfile runs the frontend unit
tests and the production build) → recreate **frontend only** → runtime checks:

- HEAD is the release commit, detached, clean worktree;
- `aegis-frontend` runs `aegis-nexus-frontend:0.8.0-working` and is healthy;
- API container not recreated (same ID), healthy, `0.16.2-working`, OpenAPI digest unchanged;
  postgres container not recreated and healthy; `0.7.0-working` still points at the same image;
- `/`, `/workspace`, `/workspace/simulations/new`, `/workspace/simulations/test-run-id`,
  `/workspace/risks`, `/workspace/risks/test-risk-id` (dynamic IDs: only the SPA is checked, not
  the run or the risk), `/console`, `/console/infrastructure/models`, `/console/simulation`,
  `/console/simulation/runs`, `/console/risks`, `/console/settings` and the old `/infrastructure`,
  `/simulation/compare`, `/risks`, `/settings` answer HTTP 200 with `index.html` and exactly one
  set of security headers (CSP, X-Content-Type-Options, X-Frame-Options, Referrer-Policy,
  Permissions-Policy), no nginx version;
- API via the frontend proxy: `0.16.2-working`, the same headers, `Cache-Control: no-store`;
- the JS bundle contains the Workspace/Console routes and the V14.6b client, the 0.6.1 markers,
  the 0.7.0 Workspace Stage 2 markers and the 0.8.0 Workspace Stage 3 markers:
  `/workspace/risks`, `/workspace/risks/`, «Риски», «Оценки и меры реагирования», «Следующее
  действие», «До мер», «После мер», «Меры реагирования», «Затронутые активы», «Технические
  детали», «Открыть в Технической консоли», the next-step template «Назначить меры реагирования:
  уровень риска » and the level label `critical:"критический"`. The text «уровень риска
  критический» is assembled at runtime from that template and label, so it is checked as these two
  parts; the hard-coded pre-fix text «уровень риска высокий.» and the stale «Обновите frontend» must
  be absent. The generic «Открыть в консоли» is legitimately used on other screens and is not
  checked; one label on the risk card button is covered by the unit and e2e tests. `\uXXXX`
  escapes and quote styles are normalised; the same lists are checked against the real production
  bundle in CI (`frontend/e2e/release-bundle.spec.ts`);
- `aegis-frontend` hardening: non-root user, read-only root filesystem, `no-new-privileges`, all
  capabilities dropped, not privileged, memory limit;
- no `aegis-ml-worker`, `aegis_worker` NOLOGIN; the migration registry is unchanged.

### Checks after the installation (shell)

```bash
cd /opt/aegis-nexus
git rev-parse HEAD; git status --porcelain                       # <RELEASE_SHA>; empty
sudo docker inspect aegis-frontend --format '{{.Config.Image}}'  # aegis-nexus-frontend:0.8.0-working
sudo docker inspect aegis-api --format '{{.Id}} {{.Config.Image}} {{.State.StartedAt}}'       # unchanged
sudo docker inspect aegis-postgres --format '{{.Id}} {{.State.StartedAt}}'                     # unchanged
curl -fsS http://192.168.1.192:8000/api/v1/version               # "version": "0.16.2-working"
curl -fsS http://192.168.1.192:8000/api/v1/health/ready          # {"status":"ready","database":"available"}
sudo docker image ls aegis-nexus-frontend                        # 0.7.0-working, 0.8.0-working, rollback-pre-0-8-0-<stamp>
sudo docker ps -a --filter name=aegis-ml-worker                  # empty
```

### Manual browser acceptance (http://192.168.1.192:8080/, hard reload Ctrl+F5)

**Do not create test data (runs, risks, assessments, measures) without a separate Project Lead
Approval.** Everything below is checked on existing data.

1. Workspace `/workspace`: «Сервер: доступен» with a green dot; the Overview works; the navigation
   shows «Риски — Оценки и меры реагирования» to roles with risk read access.
2. Simulation wizard `/workspace/simulations/new`: five steps up to the review step and «Что будет
   отправлено на сервер»; do not press «Запустить моделирование» (no POST).
3. Run result: an existing completed run `/workspace/simulations/<id>` shows a readable result.
4. Risk list `/workspace/risks`: priority order, filters, «Требует внимания» notes; long names wrap.
5. Risk card `/workspace/risks/<id>`: «Следующее действие», owner without UUID, «До мер» / «После
   мер», «Меры реагирования», «Затронутые активы» by name, «Технические детали» collapsed;
   read-only (no forms, no saving).
6. Critical/high wording: on a critical risk without open measures the next step reads
   «Назначить меры реагирования: уровень риска критический.»; on a high one — «…уровень риска
   высокий.».
7. One label on the console button: as Администратор/Аналитик the card shows one «Открыть в
   Технической консоли» without an extra «Открыть в консоли» badge; Наблюдатель sees no button and
   a read-only note.
8. Mobile 390 px (browser device mode): the risk list and the card have no horizontal scroll or
   overlaps; long names wrap.
9. `/console/...` pages and old addresses (for example `/settings` → `/console/settings`) work;
   switching Рабочая панель ↔ Техническая консоль keeps the session.

## Rollback

1. Automatic on any installer failure: baseline checkout, frontend image tag and frontend
   container. The API, postgres, the database and the worker are never touched.
2. Manual back to `0.7.0-working` (the `0.7.0-working` tag stays on the installed image; the
   rollback tag is a second name; the source archive is in `/var/backups/aegis-nexus/releases/`):
   ```bash
   cd /opt/aegis-nexus
   sudo git checkout --force --detach 7e0f7155a9ac1f187466d5be0282f44fbb7e92c2
   # only if the 0.7.0-working tag was removed or moved:
   sudo docker tag aegis-nexus-frontend:rollback-pre-0-8-0-<stamp> aegis-nexus-frontend:0.7.0-working
   sudo docker compose -f compose.yaml -f compose.backend.yaml up -d --no-build --force-recreate --no-deps frontend
   sudo docker inspect aegis-frontend --format '{{.Config.Image}}'   # aegis-nexus-frontend:0.7.0-working
   ```
   Frontend 0.7.0 works with API 0.16.2 unchanged (it is the combination installed now); the
   Workspace Stage 3 screens disappear with it.

## Not changed

API, OpenAPI and generated types, database, migrations, backend permissions,
`aegis_backup.sh`, nginx configuration, worker and its activation scripts, `frontend/src`,
`install_frontend_0_6_0.sh`, `install_frontend_0_6_1.sh`, `install_frontend_0_7_0.sh` and their
READMEs, release tags.
