# AEGIS NEXUS frontend 0.6.0-working — Workspace and Console

Status: **prepared, not deployed.** Installing it needs a separate Project Lead decision.
No release tag is created by this change. The worker stays off; C2/C3/C4 and V14.6c are not
part of it.

## What changes

Frontend only, `0.5.0-working` → `0.6.0-working` (`frontend/package.json`, the image tag
`aegis-nexus-frontend:0.6.0-working` in `compose.backend.yaml`):

- UX Readiness stage 1 (PR #48): navigation that explains the sections, an Overview built only
  on confirmed server data, `docs/ux/UX_AUDIT_STAGE1.md`;
- Workspace/Console split (PR #49): `/workspace` (Рабочая панель, the Overview) and
  `/console/*` (Техническая консоль, the existing technical pages), `/` → `/workspace`, all old
  addresses redirected in the browser with ID, nested path, query and hash preserved
  (`docs/ux/WORKSPACE_CONSOLE_ARCHITECTURE.md`).

Unchanged: API `0.16.2-working` (image, container and `/api/v1/version`), the OpenAPI document,
the database and migrations 0001–0014, backend permissions, nginx configuration and security
headers, container hardening, the worker (flag false, `aegis_worker` NOLOGIN, no
`aegis-ml-worker`). The frontend still uses the OpenAPI contract `0.16.0-working`.

Version policy: minor bump of the frontend for user-visible navigation and routing changes;
the API version does not change because the API is not rebuilt.

## Installation (after a Project Lead decision)

Baseline: the installed V14.6b.2 release `08ede5ab10395ce04f891140f084cdd666f8d5ac`
(tag `v0.16.2-security-definer-owner-hardening`; API 0.16.2-working, frontend 0.5.0-working,
migrations 0001–0014, worker disabled).

```bash
cd /opt/aegis-nexus
sudo git fetch --prune origin
RELEASE=<full merge commit SHA of the approved PR on main>
BASELINE=$(git rev-parse HEAD)          # expected 08ede5ab10395ce04f891140f084cdd666f8d5ac
sudo sh -c "git show $RELEASE:install_frontend_0_6_0.sh > /root/install_frontend_0_6_0.sh"
sudo AEGIS_RELEASE_COMMIT="$RELEASE" AEGIS_BASELINE_COMMIT="$BASELINE" bash /root/install_frontend_0_6_0.sh --preflight
sudo AEGIS_RELEASE_COMMIT="$RELEASE" AEGIS_BASELINE_COMMIT="$BASELINE" bash /root/install_frontend_0_6_0.sh --dry-run
sudo AEGIS_RELEASE_COMMIT="$RELEASE" AEGIS_BASELINE_COMMIT="$BASELINE" \
    nohup setsid bash /root/install_frontend_0_6_0.sh > /root/install_frontend_0_6_0.log 2>&1 &
tail -f /root/install_frontend_0_6_0.log
```

The image build downloads npm packages (cached by BuildKit between attempts); on the slow
server link it can take a while, hence `nohup setsid`.

Preconditions checked (read-only): release on `origin/main` and a descendant of the baseline,
installer identical to the release blob, `frontend/package.json` in the release is
0.6.0-working, clean worktree, `.env` present with the worker flag false or absent;
`aegis-postgres`, `aegis-api` and `aegis-frontend` healthy; API `0.16.2-working` (version and
image), frontend `0.5.0-working` (or `0.6.0-working` on a re-run); migrations 0001–0014
registered; `aegis_worker` NOLOGIN without sessions; no `aegis-ml-worker` container; at least
5 GiB free for backups and Docker. The published OpenAPI digest is recorded.

Sequence: prechecks → backups (frontend rollback tag
`aegis-nexus-frontend:rollback-pre-0-6-0-<stamp>`, `git archive` of the baseline; no database
backup — the database is not written) → checkout → build **frontend only** (the Dockerfile runs
the frontend unit tests and the production build; a failing test fails the build) → recreate
**frontend only** → runtime checks:

- API container not recreated, healthy, `0.16.2-working`, OpenAPI digest unchanged;
- `/`, `/workspace`, `/console`, `/console/infrastructure/models`, `/console/simulation/runs`,
  `/console/risks`, `/console/settings` and the old `/infrastructure`, `/simulation/compare`,
  `/risks`, `/settings` answer 200 with the application page (`index.html`) and exactly one set
  of security headers (CSP, X-Content-Type-Options, X-Frame-Options, Referrer-Policy,
  Permissions-Policy), no server version;
- API via the frontend proxy: `0.16.2-working`, the same headers, `Cache-Control: no-store`;
- the bundle contains the Workspace/Console routes and the V14.6b client;
- `aegis-frontend` hardening: read-only root filesystem, `no-new-privileges`, all capabilities
  dropped, not privileged, memory limit, non-root user;
- no `aegis-ml-worker`, `aegis_worker` NOLOGIN.

### Manual checks afterwards (browser, http://192.168.1.192:8080/)

1. `/` opens the Рабочая панель with the Overview; the server status in the sidebar is
   «Сервер: доступен».
2. Log in as `aegisadmin`; the switch «Рабочая панель / Техническая консоль» changes the
   contour without a new login.
3. An old bookmark (for example `/simulation/runs`) opens `/console/simulation/runs`.
4. A Viewer or Modeler account sees only its sections (if such accounts exist).

## Rollback

1. Automatic on any installer failure: baseline checkout, frontend image tag and frontend
   container. The API, the database and the worker are never touched.
2. Manual (the `0.5.0-working` tag stays on the old image; the rollback tag is a second name):
   ```bash
   cd /opt/aegis-nexus
   sudo git checkout --force --detach 08ede5ab10395ce04f891140f084cdd666f8d5ac
   # only if the 0.5.0-working tag was removed or moved:
   sudo docker tag aegis-nexus-frontend:rollback-pre-0-6-0-<stamp> aegis-nexus-frontend:0.5.0-working
   sudo docker compose -f compose.yaml -f compose.backend.yaml up -d --no-build --force-recreate --no-deps frontend
   ```
   Frontend 0.5.0 works with API 0.16.2 unchanged (it is the combination installed now).

## Not changed

API, OpenAPI, database, migrations, backend permissions, `aegis_backup.sh`, nginx
configuration, worker and its activation scripts, release tags.
