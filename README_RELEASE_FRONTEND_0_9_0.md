# AEGIS NEXUS frontend 0.9.0-working — Workspace Infrastructure

Status: **prepared, not deployed.** Installing it needs a separate Project Lead Approval.
No release tag is created by this change. The worker stays off; C2/C3/C4, V14.6c and moving the
ML block are not part of it.

## What changes

Frontend only, `0.8.0-working` → `0.9.0-working` (`frontend/package.json`,
`frontend/package-lock.json`, the image tag `aegis-nexus-frontend:0.9.0-working` in
`compose.backend.yaml`). Minor version: a new user scenario. Content:

- Workspace Infrastructure (PR #59, merge `f8e178f1`) — the digital infrastructure model as the
  main screen of the Рабочая панель:
  - `/workspace/infrastructure` — read-only: a published model, asset / critical asset / link
    counts, the dependency map, the asset passport («Паспорт актива»: type, criticality, what it
    depends on, what depends on it, «При отказе пострадают …»), «Запустить моделирование» for the
    selected model and, for roles with import rights, «Загрузить инфраструктуру» (the existing
    console import);
  - navigation Обзор → Инфраструктура → Новый запуск → Риски; the Overview primary action is
    «Открыть цифровую модель»; at 390 px all navigation items are visible (2×2 grid).
- Asset names instead of UUIDs in simulation results (PR #58, merge `328a1ce8`):
  `/workspace/simulations/:runId` names affected assets from the model components, never shows a
  UUID as a name («Название актива недоступно» for unknown assets) and shows the states in Russian
  (отказ, восстановлен, восстанавливается, работает с ограничениями).

Unchanged: API `0.16.2-working` (image, container and `/api/v1/version`), the OpenAPI document
`0.16.0-working` (`frontend/contract/openapi-0.16.0-working.json`) and generated types, the
database and migrations 0001–0014, backend permissions, nginx configuration and security headers,
container hardening, the worker (flag false or absent, `aegis_worker` NOLOGIN, no
`aegis-ml-worker`). The published installers `install_frontend_0_6_0.sh`,
`install_frontend_0_6_1.sh`, `install_frontend_0_7_0.sh`, `install_frontend_0_9_0.sh` and their
READMEs are unchanged.

## Installation (after a Project Lead Approval)

Installed baseline: the frontend 0.8.0 release `0bb4bc9f9e51a506084f7061fb83ab67ad3dae29`
(tag `frontend-v0.8.0-workspace-stage3`; API 0.16.2-working, frontend 0.8.0-working, migrations
0001–0014, worker disabled). The
installer does not trust this constant: it requires the server HEAD to equal
`AEGIS_BASELINE_COMMIT` (detached, clean worktree), the baseline to be on the reviewed line
`origin/main`, and the release to be merged into `origin/main` and to descend from the baseline.
Both values must be full 40-character SHAs.

Release: the merge commit of the approved 0.9.0 PR on `main` (`<RELEASE_SHA>` below).

```bash
cd /opt/aegis-nexus
sudo git fetch --prune origin
RELEASE=<RELEASE_SHA>                   # full merge commit SHA of the approved 0.9.0 PR on main
BASELINE=$(git rev-parse HEAD)          # expected 0bb4bc9f9e51a506084f7061fb83ab67ad3dae29
sudo sh -c "git show $RELEASE:install_frontend_0_9_0.sh > /root/install_frontend_0_9_0.sh"
sudo chmod 0700 /root/install_frontend_0_9_0.sh
sudo sha256sum /root/install_frontend_0_9_0.sh
git show $RELEASE:install_frontend_0_9_0.sh | sha256sum      # must match the line above

# 1. read-only checks
sudo AEGIS_RELEASE_COMMIT="$RELEASE" AEGIS_BASELINE_COMMIT="$BASELINE" bash /root/install_frontend_0_9_0.sh --preflight
# 2. read-only checks + the exact plan
sudo AEGIS_RELEASE_COMMIT="$RELEASE" AEGIS_BASELINE_COMMIT="$BASELINE" bash /root/install_frontend_0_9_0.sh --dry-run
# 3. installation, independent of the SSH session; the log is created by root with umask 077 (mode 0600)
sudo sh -c "umask 077; AEGIS_RELEASE_COMMIT='$RELEASE' AEGIS_BASELINE_COMMIT='$BASELINE' \
  nohup setsid bash /root/install_frontend_0_9_0.sh > /root/install_frontend_0_9_0.log 2>&1 < /dev/null & \
  echo \$! > /root/install_frontend_0_9_0.pid"
sudo tail -f /root/install_frontend_0_9_0.log    # INSTALLATION COMPLETE or ERROR (Ctrl+C stops only tail)
```

Do not start a second instance (the installer holds a lock) and do not intervene on an error:
the installer rolls back by itself. The image build downloads npm packages (cached by BuildKit);
on the slow server link it can take a while. A re-run on an installed `0.9.0-working` is safe.

### Preconditions (read-only, `--preflight`)

Root; required tools (`git docker curl sha256sum awk flock python3 cmp df`); the installer lock;
full SHAs; release present and merged into `origin/main`; release descends from the baseline;
server HEAD equals the baseline, is detached and the worktree is clean; baseline on `origin/main`;
the installer is byte-identical to the release blob; the release tree contains the Dockerfile,
nginx config, package files, the OpenAPI contract, the Workspace Stage 2 pages, the Workspace
Stage 3 files (`WorkspaceRisksPage.tsx`, `WorkspaceRiskPage.tsx`, `lib/riskCard.ts`), the Workspace
Infrastructure files (`WorkspaceInfrastructurePage.tsx`, `lib/infrastructureView.ts`,
`lib/runOutcome.ts`), the compose files and this README; `frontend/package.json` in the release is
`0.9.0-working`;
`compose.backend.yaml` in the release pins `aegis-nexus-api:0.16.2-working` and
`aegis-nexus-frontend:0.9.0-working`; `.env` present with the worker flag false or absent;
`aegis-postgres`, `aegis-api` and `aegis-frontend` healthy; API `0.16.2-working` (version and
image); the published OpenAPI is `0.16.0-working` and its canonical sha256 (OpenAPI digest) equals
the digest of `frontend/contract/openapi-0.16.0-working.json` in the release (today
`6c6ad001434e3f5f7d3f9876743ad82de260b63be1de8820b87dd86b048bf106`); running frontend
`0.8.0-working` (or `0.9.0-working` on a re-run) and its tag points at the running image;
migrations 0001–0014 registered; `aegis_worker` NOLOGIN without sessions; no `aegis-ml-worker`
container; at least 5 GiB free for backups and Docker.

### Expected dry-run plan

```
DRY RUN: backup: docker tag sha256:<running frontend image id> aegis-nexus-frontend:rollback-pre-0-9-0-<stamp>
DRY RUN: backup: git archive <baseline> -> /var/backups/aegis-nexus/releases/pre_frontend_0_9_0_<stamp>_<baseline12>.tar.gz (mode 0600, sha256 printed)
DRY RUN: backup: no database backup (the database is not written by this release; only SELECT statements are sent)
DRY RUN: checkout: git checkout --force --detach <RELEASE_SHA>
DRY RUN: build: docker compose -f compose.yaml -f compose.backend.yaml build --pull frontend -> aegis-nexus-frontend:0.9.0-working (unit tests + production build inside the image; API aegis-nexus-api:0.16.2-working kept)
DRY RUN: deploy: docker compose -f compose.yaml -f compose.backend.yaml up -d --no-build --force-recreate --no-deps frontend (API and postgres containers not recreated)
DRY RUN: runtime checks: API container, version 0.16.2-working and OpenAPI <digest> unchanged; postgres not recreated; SPA routes / /workspace /workspace/infrastructure /workspace/simulations/new /workspace/simulations/test-run-id /workspace/risks /workspace/risks/test-risk-id /console /console/infrastructure/models /console/simulation /console/simulation/runs /console/risks /console/settings /infrastructure /simulation/compare /risks /settings -> index.html with security headers; bundle markers …; 0.6.1 markers …; 0.7.0 markers …; 0.8.0 markers …; 0.9.0 markers …; absent: Обновите frontend уровень риска высокий.; API via proxy; container hardening; no aegis-ml-worker, aegis_worker NOLOGIN; migration registry unchanged
DRY RUN: keep: aegis-nexus-frontend:0.8.0-working is not rebuilt or retagged (the build writes aegis-nexus-frontend:0.9.0-working only; aegis-nexus-frontend:0.8.0-working -> sha256:<id>)
DRY RUN: rollback on failure: baseline checkout, frontend image tag aegis-nexus-frontend:0.8.0-working, frontend container; API, postgres and worker untouched
```

### Backup and rollback artifacts

- `aegis-nexus-frontend:rollback-pre-0-9-0-<stamp>` — a second name for the image that actually
  ran before the installation (taken from the running container, not from a tag; the prechecks
  require the `0.8.0-working` tag to point at that same image);
- `/var/backups/aegis-nexus/releases/pre_frontend_0_9_0_<stamp>_<baseline12>.tar.gz` — `git
  archive` of the baseline, mode 0600, its sha256 is printed in the log;
- no database backup: the installer sends only `SELECT` statements to the database (pre- and
  post-checks) and never writes to it.

The build writes only `aegis-nexus-frontend:0.9.0-working`; `0.8.0-working` is neither rebuilt
nor moved (checked after the build and after the deploy). A re-run creates a new time-stamped
rollback tag and does not touch earlier ones.

### Sequence and runtime checks

prechecks → backups → checkout → build **frontend only** (the Dockerfile runs the frontend unit
tests and the production build) → recreate **frontend only** → runtime checks:

- HEAD is the release commit, detached, clean worktree;
- `aegis-frontend` runs `aegis-nexus-frontend:0.9.0-working` and is healthy;
- API container not recreated (same ID), healthy, `0.16.2-working`, OpenAPI digest unchanged;
  postgres container not recreated and healthy; `0.8.0-working` still points at the same image;
- `/`, `/workspace`, `/workspace/infrastructure`, `/workspace/simulations/new`, `/workspace/simulations/test-run-id`,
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
  checked; one label on the risk card button is covered by the unit and e2e tests. The 0.9.0
  markers: `/workspace/infrastructure`, «Цифровая модель и связи», «Открыть цифровую модель»,
  «Паспорт актива», «При отказе пострадают », «Загрузить инфраструктуру», «Название актива
  недоступно», `recovering:"восстанавливается"`, `degraded:"работает с ограничениями"`. `\uXXXX`
  escapes and quote styles are normalised; the same lists are checked against the real production
  bundle in CI (`frontend/e2e/release-bundle.spec.ts`);
- `aegis-frontend` hardening: non-root user, read-only root filesystem, `no-new-privileges`, all
  capabilities dropped, not privileged, memory limit;
- no `aegis-ml-worker`, `aegis_worker` NOLOGIN; the migration registry is unchanged.

### Checks after the installation (shell)

```bash
cd /opt/aegis-nexus
git rev-parse HEAD; git status --porcelain                       # <RELEASE_SHA>; empty
sudo docker inspect aegis-frontend --format '{{.Config.Image}}'  # aegis-nexus-frontend:0.9.0-working
sudo docker inspect aegis-api --format '{{.Id}} {{.Config.Image}} {{.State.StartedAt}}'       # unchanged
sudo docker inspect aegis-postgres --format '{{.Id}} {{.State.StartedAt}}'                     # unchanged
curl -fsS http://192.168.1.192:8000/api/v1/version               # "version": "0.16.2-working"
curl -fsS http://192.168.1.192:8000/api/v1/health/ready          # {"status":"ready","database":"available"}
sudo docker image ls aegis-nexus-frontend                        # 0.8.0-working, 0.9.0-working, rollback-pre-0-9-0-<stamp>
sudo docker ps -a --filter name=aegis-ml-worker                  # empty
```

### Manual browser acceptance (http://192.168.1.192:8080/, hard reload Ctrl+F5)

**Do not create test data (runs, risks, assessments, measures) without a separate Project Lead
Approval.** Everything below is checked on existing data.

1. Workspace `/workspace`: «Сервер: доступен» with a green dot; the navigation Обзор →
   Инфраструктура → Новый запуск → Риски; the primary action «Открыть цифровую модель».
2. Infrastructure `/workspace/infrastructure`: a published model, asset / critical / link counts,
   the dependency map; clicking an asset opens its passport with «При отказе пострадают …»; no
   UUIDs, no editing; «Запустить моделирование» opens the wizard with the model selected (do not
   launch); «Загрузить инфраструктуру» (Администратор, Моделирование) opens the console import —
   do not upload anything.
3. Simulation wizard `/workspace/simulations/new`: up to the review step; do not press
   «Запустить моделирование» (no POST).
4. Run result: an existing completed run `/workspace/simulations/<id>` names the affected assets
   (no UUIDs) and shows the states in Russian.
5. Risks `/workspace/risks` and a risk card, unchanged from 0.8.0: on a critical risk without
   measures the next step reads «…уровень риска критический.», on a high one «…уровень риска
   высокий.»; one label «Открыть в Технической консоли»; Наблюдатель read-only.
6. Mobile 390 px (browser device mode): all four navigation items visible in one line each, no
   horizontal scroll on Workspace, Infrastructure, Risks and the risk card.
7. `/console/...` pages and old addresses work; switching Рабочая панель ↔ Техническая консоль
   keeps the session.

## Rollback

1. Automatic on any installer failure: baseline checkout, frontend image tag and frontend
   container. The API, postgres, the database and the worker are never touched.
2. Manual back to `0.8.0-working` (the `0.8.0-working` tag stays on the installed image; the
   rollback tag is a second name; the source archive is in `/var/backups/aegis-nexus/releases/`):
   ```bash
   cd /opt/aegis-nexus
   sudo git checkout --force --detach 0bb4bc9f9e51a506084f7061fb83ab67ad3dae29
   # only if the 0.8.0-working tag was removed or moved:
   sudo docker tag aegis-nexus-frontend:rollback-pre-0-9-0-<stamp> aegis-nexus-frontend:0.8.0-working
   sudo docker compose -f compose.yaml -f compose.backend.yaml up -d --no-build --force-recreate --no-deps frontend
   sudo docker inspect aegis-frontend --format '{{.Config.Image}}'   # aegis-nexus-frontend:0.8.0-working
   ```
   Frontend 0.8.0 works with API 0.16.2 unchanged (it is the combination installed now); the
   infrastructure screen and the asset names in run results disappear with it.

## Not changed

API, OpenAPI and generated types, database, migrations, backend permissions,
`aegis_backup.sh`, nginx configuration, worker and its activation scripts, `frontend/src`,
`install_frontend_0_6_0.sh`, `install_frontend_0_6_1.sh`, `install_frontend_0_7_0.sh`,
`install_frontend_0_8_0.sh` and their READMEs, release tags.
