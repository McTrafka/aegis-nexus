# AEGIS NEXUS frontend 0.11.2-working — synthetic demo data in English and Kazakh

Status: **prepared, not deployed.** Installing it needs a separate Project Lead Approval.
No release tag is created by this change. The worker stays off; C2/C3/C4, V14.6c and moving the
ML block are not part of it.

## Read first: three limits of this release

1. **The built-in backend UI is still NOT translated by this release.** The built-in interface of the
   backend (`/ui`, the sources in `backend/src/aegis_nexus/web`, its `i18n.js`) is part of the **API
   image** (`aegis-nexus-api`). `install_frontend_0_11_2.sh` builds and recreates the frontend
   container only, it never builds, recreates or touches the API. The translation of `/ui` itself
   reaches the stand only with the **next backend release**.
2. **The Kazakh translation was not reviewed by a native speaker**, the demo data included. It is a
   working translation of the dictionaries (`frontend/src/i18n/messages`, `frontend/src/i18n/demoData.ts`)
   and may contain inaccurate terms or wording. Before it is shown to users it needs a read-through by a
   Kazakh speaker. Russian stays the default, so nobody sees Kazakh without choosing it.
3. **Only the synthetic demo data is translated, and only on the screen.** The data in the database is
   not changed: it is still stored in Russian. A text a user typed himself is shown as typed, **except
   when it is identical to a demo string**: such a text is shown translated too (documented in
   `docs/i18n.md`, section «Демо-данные»). The forms (create / edit) keep the Russian source text, so
   what is saved is what was typed or loaded.
4. **The backend with contract 0.22.0 must still be installed BEFORE this frontend** (see the next
   section). This release does not change the contract.

## Read first: the backend with contract 0.22.0 must be installed BEFORE this frontend

This frontend is built against the OpenAPI contract **`0.22.0-working`**
(`frontend/contract/openapi-0.22.0-working.json`, generated types, `frontend/src/api/contractVersion.ts`),
the same one as frontend `0.11.1-working`. The contract is **not changed** by 0.11.2.

- The version label **does not show it**: `/api/v1/version` (`app_version`) is still
  `0.16.2-working`; only the OpenAPI `info.version` moved. So the installer does not trust the label:
  `--preflight` reads `/api/openapi.json` **inside the `aegis-api` container**, requires
  `info.version == 0.22.0-working` and its canonical sha256 (OpenAPI digest) to equal that of
  `frontend/contract/openapi-0.22.0-working.json` in the release, and **refuses to install** otherwise
  («published OpenAPI is … ; frontend 0.11.2 is built against 0.22.0-working (install the backend release
  that serves the contract 0.22.0-working first)»).
- A stand that runs frontend `0.11.1-working` already satisfies this (0.11.1 had the same
  requirement). The backend release is described in `README_RELEASE_BACKEND_0_22_0.md`.
- This installer never builds, recreates or touches the API, postgres or the database.
- The required migrations check of this installer is a lower bound (`0001`–`0014` registered);
  a backend with `0015`–`0017` passes it. The migration registry is only read, before and after.

## What changes

Frontend `0.11.2-working` → `0.11.2-working` (`frontend/package.json`, `frontend/package-lock.json`,
the image tag `aegis-nexus-frontend:0.11.2-working` in `compose.backend.yaml`). Content
(see `frontend/CHANGELOG.md`, `docs/i18n.md`):

- The synthetic demo data is shown in the interface language, Russian / English / Kazakh (PR #114):
  the model name and description, the assets, the controls (and their action names), the risks
  `DEMO-R01`..`DEMO-R04` and the scenarios. The dictionary is `frontend/src/i18n/demoData.ts`
  (`localizeData`): the key is the exact Russian text (trimmed, repeated spaces collapsed), a text
  that is not in the dictionary is shown as it came from the API.
- Russian is unchanged. The forms keep the Russian source text; the data in the database is not changed.
- A text typed by a user that is identical to a demo string is shown translated too (see
  `docs/i18n.md`, «Демо-данные»).
- Unchanged from 0.11.1: translated server error messages (PR #112), the RU / EN / KK interface and the
  language switch (`localStorage['aegis.lang']`, Russian by default). The Russian wording is the same (the
  release markers of 0.6.1–0.11.1 still hold).

Unchanged: API image and container (`aegis-nexus-api:0.16.2-working`), the built-in backend UI
(`/ui`), the database and migrations `0001`–`0014` (nothing is written), the OpenAPI contract
(`0.22.0-working`), backend permissions, nginx configuration and security headers, container
hardening, the edge, the worker (flag false or absent, `aegis_worker` NOLOGIN, no `aegis-ml-worker`).
The published installers `install_frontend_0_6_0.sh` … `install_frontend_0_11_1.sh` and their READMEs
are unchanged.

## Layouts: LAN and HTTPS edge (`https://aegis.lan`)

The stand is served through the edge proxy (`compose.cloud.yaml` overlay, see
`docs/deploy-lan-https.md`): `api` and `frontend` publish **no** ports, only `aegis-edge` listens on
80/443. The installer detects the layout by the presence of the `aegis-edge` container:

| | LAN layout (no edge) | HTTPS edge layout |
|---|---|---|
| compose files | `compose.yaml` + `compose.backend.yaml` | the same + `compose.cloud.yaml` (appended automatically, so the recreated frontend does not get its published port back) |
| API version, OpenAPI | `docker exec aegis-api python …` (inside the container, no port needed) | the same |
| frontend routes, headers, bundle, API via the frontend proxy | `http://${AEGIS_FRONTEND_BIND}` (default `192.168.1.192:8080`) | `http://<frontend container IP>:8080` on the internal Docker network (read with `docker inspect`) |
| through the edge | not applicable | `https://<AEGIS_PUBLIC_HOSTNAME>/` and `/api/v1/version` via `curl -k --resolve host:443:<AEGIS_EDGE_BIND_IPV4>` (the local CA is not trusted by root's curl, so the certificate is not verified by this check) must serve the new `index.html` and API `0.16.2-working` |

Edge layout preconditions: `AEGIS_PUBLIC_HOSTNAME` set and `AEGIS_EDGE_MODE=https` in `.env`;
`aegis-edge` healthy; its container ID is recorded and must be the same after the installation
(`--no-deps`: the edge is never recreated or stopped; nginx re-resolves the recreated frontend, the
check retries for up to 30 s). If `AEGIS_EDGE_MODE` is not `https` the installer refuses.
Limits: the edge check does not verify the certificate chain, HSTS or the redirect from HTTP; use the
checks of `docs/deploy-lan-https.md` for those.

## Installation (after a Project Lead Approval)

Baseline: the frontend `0.11.1-working` release (merge commit `f4d659b`, PR #113, API `0.16.2-working`, migrations
`0001`–`0014`, worker disabled), as it runs on the server **plus whatever the later rollouts committed
on the server's checkout** (the stand may be on a later `main` commit than `f4d659b`). The installer
does not trust any constant: it requires the server HEAD to equal `AEGIS_BASELINE_COMMIT` (detached,
clean worktree), the baseline to be on the reviewed line `origin/main`, and the release to be merged
into `origin/main` and to descend from the baseline. Both values must be full 40-character SHAs. The
running frontend must be `aegis-nexus-frontend:0.11.1-working` (or `0.11.2-working` on a re-run).

Release: the merge commit of the approved 0.11.2 PR on `main` (`<RELEASE_SHA>` below).

```bash
cd /opt/aegis-nexus
sudo git fetch --prune origin
RELEASE=<RELEASE_SHA>                   # full merge commit SHA of the approved 0.11.2 PR on main
BASELINE=$(git rev-parse HEAD)          # the commit the stand runs now (detached, clean)
sudo sh -c "git show $RELEASE:install_frontend_0_11_2.sh > /root/install_frontend_0_11_2.sh"
sudo chmod 0700 /root/install_frontend_0_11_2.sh
sudo sha256sum /root/install_frontend_0_11_2.sh
git show $RELEASE:install_frontend_0_11_2.sh | sha256sum      # must match the line above

# 1. read-only checks
sudo AEGIS_RELEASE_COMMIT="$RELEASE" AEGIS_BASELINE_COMMIT="$BASELINE" bash /root/install_frontend_0_11_2.sh --preflight
# 2. read-only checks + the exact plan
sudo AEGIS_RELEASE_COMMIT="$RELEASE" AEGIS_BASELINE_COMMIT="$BASELINE" bash /root/install_frontend_0_11_2.sh --dry-run
# 3. installation, independent of the SSH session; the log is created by root with umask 077 (mode 0600)
sudo sh -c "umask 077; AEGIS_RELEASE_COMMIT='$RELEASE' AEGIS_BASELINE_COMMIT='$BASELINE' \
  nohup setsid bash /root/install_frontend_0_11_2.sh > /root/install_frontend_0_11_2.log 2>&1 < /dev/null & \
  echo \$! > /root/install_frontend_0_11_2.pid"
sudo tail -f /root/install_frontend_0_11_2.log    # INSTALLATION COMPLETE or ERROR (Ctrl+C stops only tail)
```

Do not start a second instance (the installer holds a lock) and do not intervene on an error:
the installer rolls back by itself. The image build downloads npm packages (cached by BuildKit);
on the slow server link it can take a while. A re-run on an installed `0.11.2-working` is safe.
**If `--preflight` stops on the OpenAPI check, do not work around it: the backend is not the one this
frontend needs (see the first sections).**

### Preconditions (read-only, `--preflight`)

Root; required tools (`git docker curl sha256sum awk flock python3 cmp df`); the installer lock;
full SHAs; release present and merged into `origin/main`; release descends from the baseline;
server HEAD equals the baseline, is detached and the worktree is clean; baseline on `origin/main`;
the installer is byte-identical to the release blob; the release tree contains the Dockerfile,
nginx config, package files, the OpenAPI contract, the Workspace pages of Stage 2, 3 and
Infrastructure, `components/InfrastructureView.tsx`, `lib/launchDraftStorage.ts`,
`lib/executionSemantics.ts`, the i18n files `i18n/core.ts`, `i18n/messages/index.ts` and
`components/LangSwitch.tsx`, the server-message files `i18n/messages/problems.ts`,
`i18n/problemCatalog.json` and `api/problem.ts`, the demo data dictionary `i18n/demoData.ts`, the compose files (including `compose.cloud.yaml`) and this README;
`frontend/package.json` in the release is `0.11.2-working`; `compose.backend.yaml` in the release pins
`aegis-nexus-api:0.16.2-working` and `aegis-nexus-frontend:0.11.2-working`; `.env` present with the
worker flag false or absent; the layout line (`layout: LAN …` or `layout: HTTPS edge …`);
`aegis-postgres`, `aegis-api` and `aegis-frontend` (and `aegis-edge` on the edge layout) healthy;
API `0.16.2-working` (version via `docker exec`, image from the container); the published OpenAPI is
`0.22.0-working` and its canonical sha256 (OpenAPI digest) equals the digest of
`frontend/contract/openapi-0.22.0-working.json` in the release; running frontend `0.11.1-working` (or
`0.11.2-working` on a re-run) and its tag points at the running image; migrations 0001–0014 registered;
`aegis_worker` NOLOGIN without sessions; no `aegis-ml-worker` container; at least 5 GiB free for
backups and Docker.

### Expected dry-run plan

```
DRY RUN: backup: docker tag sha256:<running frontend image id> aegis-nexus-frontend:rollback-pre-0-11-2-<stamp>
DRY RUN: backup: git archive <baseline> -> /var/backups/aegis-nexus/releases/pre_frontend_0_11_2_<stamp>_<baseline12>.tar.gz (mode 0600, sha256 printed)
DRY RUN: backup: no database backup (the database is not written by this release; only SELECT statements are sent)
DRY RUN: checkout: git checkout --force --detach <RELEASE_SHA>
DRY RUN: build: docker compose -f compose.yaml -f compose.backend.yaml [-f compose.cloud.yaml] build --pull frontend -> aegis-nexus-frontend:0.11.2-working (unit tests + production build inside the image; API aegis-nexus-api:0.16.2-working kept)
DRY RUN: deploy: docker compose -f compose.yaml -f compose.backend.yaml [-f compose.cloud.yaml] up -d --no-build --force-recreate --no-deps frontend (API and postgres containers not recreated)
DRY RUN: runtime checks: API container, version 0.16.2-working and OpenAPI <digest> unchanged; postgres not recreated; SPA routes … -> index.html with security headers; bundle markers …; 0.6.1 markers …; 0.7.0 markers …; 0.8.0 markers …; 0.9.0 markers …; 0.10.0 markers Потенциально затрагиваемых активов Целевое RTO не рассчитывается; 0.11.0 markers aegis.lang Қазақша English Язык интерфейса Interface language Интерфейс тілі; 0.11.1 markers Текст сервера Сервер мәтіні Не удалось войти Кіру мүмкін болмады Обязательное поле Міндетті өріс; 0.11.2 markers Төлем сервисі Data centre power failure halts most of the environment ДОД электр қоректенуінің істен шығуы контурдың көп бөлігін тоқтатады; absent: Обновите frontend уровень риска высокий. При отказе пострадают ; API via proxy; container hardening; no aegis-ml-worker, aegis_worker NOLOGIN; migration registry unchanged
DRY RUN: keep: aegis-nexus-frontend:0.11.1-working is not rebuilt or retagged (the build writes aegis-nexus-frontend:0.11.2-working only; aegis-nexus-frontend:0.11.1-working -> sha256:<id>)
DRY RUN: rollback on failure: baseline checkout, frontend image tag aegis-nexus-frontend:0.11.1-working, frontend container; API, postgres and worker untouched
```

(`[-f compose.cloud.yaml]` appears on the edge layout only.)

### Backup and rollback artifacts

- `aegis-nexus-frontend:rollback-pre-0-11-2-<stamp>` — a second name for the image that actually
  ran before the installation (taken from the running container, not from a tag; the prechecks
  require the `0.11.1-working` tag to point at that same image);
- `/var/backups/aegis-nexus/releases/pre_frontend_0_11_2_<stamp>_<baseline12>.tar.gz` — `git
  archive` of the baseline, mode 0600, its sha256 is printed in the log;
- no database backup: the installer sends only `SELECT` statements to the database (pre- and
  post-checks) and never writes to it.

The build writes only `aegis-nexus-frontend:0.11.2-working`; `0.11.1-working` is neither rebuilt
nor moved (checked after the build and after the deploy). A re-run creates a new time-stamped
rollback tag and does not touch earlier ones.

### Sequence and runtime checks

prechecks → backups → checkout → build **frontend only** (the Dockerfile runs the frontend unit
tests and the production build) → recreate **frontend only** → runtime checks:

- HEAD is the release commit, detached, clean worktree;
- `aegis-frontend` runs `aegis-nexus-frontend:0.11.2-working` and is healthy;
- API container not recreated (same ID), healthy, `0.16.2-working`, OpenAPI digest unchanged;
  postgres container not recreated and healthy; on the edge layout the edge container not recreated and
  healthy; `0.11.1-working` still points at the same image;
- the 17 SPA routes (`/`, `/workspace`, `/workspace/infrastructure`, `/workspace/simulations/new`,
  `/workspace/simulations/test-run-id`, `/workspace/risks`, `/workspace/risks/test-risk-id`
  (dynamic IDs: only the SPA is checked), `/console`, `/console/infrastructure/models`,
  `/console/simulation`, `/console/simulation/runs`, `/console/risks`, `/console/settings` and the old
  `/infrastructure`, `/simulation/compare`, `/risks`, `/settings`) answer HTTP 200 with `index.html` and
  exactly one set of security headers (CSP, X-Content-Type-Options, X-Frame-Options, Referrer-Policy,
  Permissions-Policy), no nginx version;
- API via the frontend proxy: `0.16.2-working`, the same headers, `Cache-Control: no-store`;
- the JS bundle contains the markers of all earlier releases (0.6.1 health labels, 0.7.0 Stage 2,
  0.8.0 Stage 3, 0.9.0: `/workspace/infrastructure`, «Цифровая модель и связи»,
  «Открыть цифровую модель», «Паспорт актива», «Загрузить инфраструктуру», «Название актива недоступно»,
  `recovering:"восстанавливается"`, `degraded:"работает с ограничениями"`, 0.10.0:
  «Потенциально затрагиваемых активов», «Целевое RTO», «не рассчитывается»; 0.11.0: the storage key
  `aegis.lang`, the language names «Қазақша» and «English», and the accessible names of the switch
  «Язык интерфейса», «Interface language» and «Интерфейс тілі» (one per dictionary, so all three
  dictionaries are in the bundle)) and the 0.11.1 markers of the translated server messages: the label
  «Текст сервера» (and its Kazakh «Сервер мәтіні»), the title of `auth.invalid_credentials`
  «Не удалось войти» / «Кіру мүмкін болмады» and the field error «Обязательное поле» / «Міндетті өріс»
  (Russian and Kazakh dictionaries of `problems.ts` and `common.ts` are in the bundle) and the 0.11.2 markers
  of the demo data dictionary: the Kazakh name of the asset «Платёжный сервис», «Төлем сервисі», and the
  English and Kazakh text of the scenario «Отказ электропитания ЦОД останавливает большую часть контура»:
  «Data centre power failure halts most of the environment» and «ДОД электр қоректенуінің істен шығуы
  контурдың көп бөлігін тоқтатады» (`demoData.ts` is in the bundle). The stale strings «Обновите frontend», «уровень риска высокий.»
  (hard-coded pre-fix text; the real text «уровень риска критический» is assembled from a template and
  a label) and «При отказе пострадают » (the 0.9.0 map text reworded by the audit) must be absent.
  Since 0.11.0 the Russian text lives in the dictionaries and is still in the bundle as string
  literals, so the earlier markers keep working. `\uXXXX` escapes and quote styles are normalised; the
  same lists are checked against the real production bundle in CI
  (`frontend/e2e/release-bundle.spec.ts`);
- on the edge layout: `https://<AEGIS_PUBLIC_HOSTNAME>/` serves the same `index.html` and the API
  version through the edge is `0.16.2-working`;
- `aegis-frontend` hardening: non-root user, read-only root filesystem, `no-new-privileges`, all
  capabilities dropped, not privileged, memory limit;
- no `aegis-ml-worker`, `aegis_worker` NOLOGIN; the migration registry is unchanged.

### Checks after the installation (shell)

```bash
cd /opt/aegis-nexus
git rev-parse HEAD; git status --porcelain                       # <RELEASE_SHA>; empty
sudo docker inspect aegis-frontend --format '{{.Config.Image}}'  # aegis-nexus-frontend:0.11.2-working
sudo docker inspect aegis-api --format '{{.Id}} {{.Config.Image}} {{.State.StartedAt}}'       # unchanged
sudo docker inspect aegis-postgres --format '{{.Id}} {{.State.StartedAt}}'                     # unchanged
sudo docker inspect aegis-edge --format '{{.Id}} {{.State.StartedAt}}'                         # unchanged (edge layout)
sudo docker exec aegis-api python -c 'import json,urllib.request as u; print(json.load(u.urlopen("http://127.0.0.1:8000/api/v1/version"))["version"], json.load(u.urlopen("http://127.0.0.1:8000/api/openapi.json"))["info"]["version"])'
                                                                  # 0.16.2-working 0.22.0-working
curl -fsS --ssl-no-revoke https://aegis.lan/api/v1/health/ready  # {"status":"ready","database":"available"} (edge layout)
sudo docker image ls aegis-nexus-frontend                        # 0.11.1-working, 0.11.2-working, rollback-pre-0-11-2-<stamp>
sudo docker ps -a --filter name=aegis-ml-worker                  # empty
```

LAN layout: `curl -fsS http://192.168.1.192:8000/api/v1/health/ready` instead of the edge URL.

### Manual browser acceptance (https://aegis.lan/ on the edge layout, http://192.168.1.192:8080/ on the LAN layout; hard reload Ctrl+F5)

**Do not create test data (runs, risks, assessments, measures) and do not upload datasets without a
separate Project Lead Approval.** Everything below is checked on existing data.

1. Demo data in English and Kazakh: switch the language to EN and then to KK (the switch on the login
   screen or in the top bar of `/workspace`). The Risks page shows the titles of `DEMO-R01`..`DEMO-R04`
   in English / Kazakh, the risk card shows the translated scenario, assets and controls. The infrastructure
   page shows the translated model name and asset names. In the run wizard the model selector shows
   «Demo environment: regional service provider (synthetic)» in English (the Kazakh variant in KK).
2. Forms keep the Russian source text: open an edit form of an existing demo object (or any form
   prefilled with demo data) in EN / KK: the field values stay Russian, as they are stored in the database.
3. The switch **RU / EN / KK** is still on the login screen and in the top bar of `/workspace`; the
   default is Russian (a fresh browser profile or `localStorage.removeItem('aegis.lang')`); after a
   reload the choice is kept; `localStorage.getItem('aegis.lang')` is `ru`, `en` or `kk`.
4. Switching the language does not log out and does not change any data or numbers.
5. Russian is unchanged from 0.11.1: the infrastructure page and the map text «Потенциально
   затрагиваемых активов: N», «Целевое RTO», «не рассчитывается», the risk card «…уровень риска
   критический.», the label «Открыть в Технической консоли».
6. Kazakh: pages open and no raw dictionary keys (`section.key`) are shown; remember that the Kazakh
   text was **not reviewed by a native speaker**; report wording problems, they are not release blockers.
   Server error messages (a wrong password on the login screen) are still translated, the original text is
   under «Текст сервера» / «Server message» / «Сервер мәтіні» (0.11.1).
7. The built-in backend UI `/ui` is **not** translated and looks as before (it is in the API image).
8. Mobile 390 px and 320 px: the translated demo texts (risk titles, model selector) and the language
   switch fit on the screen, no horizontal scroll.

## Rollback

1. Automatic on any installer failure: baseline checkout, frontend image tag and frontend
   container (with the same compose file set, the edge overlay included). The API, postgres, the edge,
   the database and the worker are never touched.
2. Manual back to `0.11.1-working` (the `0.11.1-working` tag stays on the installed image; the
   rollback tag is a second name; the source archive is in `/var/backups/aegis-nexus/releases/`):
   ```bash
   cd /opt/aegis-nexus
   sudo git checkout --force --detach <BASELINE>      # the commit printed as "Baseline commit" in the install log
   # only if the 0.11.1-working tag was removed or moved:
   sudo docker tag aegis-nexus-frontend:rollback-pre-0-11-2-<stamp> aegis-nexus-frontend:0.11.1-working
   sudo docker compose -f compose.yaml -f compose.backend.yaml -f compose.cloud.yaml up -d --no-build --force-recreate --no-deps frontend
   sudo docker inspect aegis-frontend --format '{{.Config.Image}}'   # aegis-nexus-frontend:0.11.1-working
   ```
   (LAN layout: drop `-f compose.cloud.yaml`.) Frontend 0.11.1 works with the same backend and contract
   `0.22.0-working`; the demo data is shown in Russian again in EN / KK (the translated server
   messages, the language switch and the RU / EN / KK interface stay). Rolling the **backend** back is not part of
   this release.

## Not changed

API, the built-in backend UI (`/ui`, `backend/src/aegis_nexus/web`, `i18n.js`: they are in the API
image), database, migrations, the OpenAPI contract, backend permissions, `aegis_backup.sh`, nginx
configuration, the edge, worker and its activation scripts, `install_frontend_0_6_0.sh` …
`install_frontend_0_11_1.sh` and their READMEs, release tags.
