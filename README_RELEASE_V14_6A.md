# AEGIS NEXUS V14.6a release — API 0.15.0-working, frontend 0.4.0-working

V14.6a adds training eligibility and governed feature mapping for approved external datasets (two-person approval, continuous and binary targets, Feature Mapping UI). **External training, external inference and publication stay disabled.** The synthetic-only ML engine and IMPACT-1.0 are unchanged.

Status: **IN REVIEW / not production-certified.** Merge and deployment require a separate Project Lead acceptance. Cookies are not `Secure` and there is no TLS termination yet; deploy only on the trusted internal network.

This document covers the upgrade of the running server from the V14 hotfix line (`origin/release/v14.x`, API `0.14.1-working`) to a release commit on `origin/main`. Installer: `install_v14_6a.sh` (the older `install_v14.sh` is not used for this upgrade).

## What changes

### API (contract `0.14.1-working` → `0.15.0-working`)

Added operations (no operation removed or changed, no existing schema changed):

| Method | Path | Permission |
|---|---|---|
| GET | `/api/v1/ml/external-training/dataset-versions/{version_id}/training-eligibility` | `ml_external_training:read` |
| GET | `/api/v1/ml/external-training/dataset-versions/{version_id}/mappings` | `ml_external_training:read` |
| POST | `/api/v1/ml/external-training/dataset-versions/{version_id}/mappings` | `ml_external_mapping:edit` |
| GET | `/api/v1/ml/external-training/mappings/{mapping_id}` | `ml_external_training:read` |
| PUT | `/api/v1/ml/external-training/mappings/{mapping_id}` (If-Match, 428/412) | `ml_external_mapping:edit` |
| POST | `/api/v1/ml/external-training/mappings/{mapping_id}/submission` (If-Match) | `ml_external_mapping:edit` |
| POST | `/api/v1/ml/external-training/mappings/{mapping_id}/decisions` | `ml_external_mapping:approve` |

Added schemas: `ApprovedMappingSummary`, `BooleanTransform`, `CategoricalTransform`, `ExternalTrainingEligibilityRead`, `FeatureMappingColumn`, `FeatureMappingCreate`, `FeatureMappingDecisionCreate`, `FeatureMappingDecisionRead`, `FeatureMappingPage`, `FeatureMappingRead`, `FeatureMappingSplit`, `FeatureMappingSummary`, `FeatureMappingTarget`, `FeatureMappingUpdate`, `NumericTransform`, `SplitFractions`, `SplitMinimums`, `TrainingBlockerRead`.

`GET /api/v1/ml-capabilities` (untyped object) gains `approved_external = {eligibility: true, mapping: true, training: false, inference: false, publication: false}`; `synthetic_only` stays `true`.

New permissions: `ml_external_training:read` (Admin, Analyst, Viewer), `ml_external_mapping:edit` (Admin, Analyst), `ml_external_mapping:approve` and `ml_external_mapping:revoke` (Admin; revoke only through the CLI `aegis_nexus.cli.revoke_feature_mapping`). Modeler gets none of them.

### Database (forward-only, applied in this order)

| File | Registry | Content |
|---|---|---|
| `0009_external_training_mapping.sql` | `0009` | `ml_feature_mapping`, `ml_feature_mapping_decision` (+ guard triggers); functions `ml_external_training_blockers`, `ml_column_training_class`, `ml_finding_verified_false_positive`, `ml_feature_mapping_violations`, `ml_feature_mapping_revoke` (SECURITY DEFINER); asset identity trigger `trg_ml_dataset_asset_identity`; `ml_training_run`: INSERT/UPDATE/DELETE revoked from `aegis_app`, eligibility guard refuses every row, new `trg_ml_training_run_update_disabled` |
| `0010_external_mapping_continuous_target.sql` | `0010` | `ml_feature_mapping.target_kind` ∈ {`binary`, `continuous`}, `positive_label` nullable (`ml_feature_mapping_target_label_check`); `ml_feature_mapping_violations` adds `mapping.target_kind_invalid`, `mapping.target_type_incompatible` |

Both are additive: no existing table, column, row or approved dataset version is changed. The 0.14.x runtime keeps working on the migrated schema (it does not use the new objects and never wrote `ml_training_run`). Neither migration is re-runnable by design; the installer skips a version that is already registered and never applies `0010` without `0009`.

### Build

`frontend/Dockerfile` installs dependencies with a persistent BuildKit npm cache and npm fetch retries (the fix of PR #33 on the hotfix line, ported to `main`). The installer builds with `COMPOSE_BAKE=false`.

## Preconditions

1. The release commit (merge commit of the release PR) is in `origin/main`.
2. Server checkout `/opt/aegis-nexus` is clean and detached at the installed commit — currently `b8ccd062cdf4c27592821338857eacce3b28181c` (`origin/release/v14.x`, 0.14.1-working). The installer accepts a baseline from `origin/main` or `origin/release/v14.x`.
3. Healthy `aegis-postgres`, `aegis-api`, `aegis-frontend`; migrations `0001`–`0008` registered.
4. ≥ 2 GiB free in `/var/backups/aegis-nexus` and in the Docker root. Outbound access to the registries, npm and PyPI (slow link: run the installer detached, see below).
5. A maintenance window: the API and frontend are recreated once.

## Deployment

Do **not** run before the Project Lead accepts the release.

```bash
cd /opt/aegis-nexus
sudo git fetch --prune origin
RELEASE=<full 40-character merge commit SHA on main>
BASELINE=$(git rev-parse HEAD)            # expected b8ccd062cdf4c27592821338857eacce3b28181c
sudo sh -c "git show $RELEASE:install_v14_6a.sh > /root/install_v14_6a.sh"

# 1. read-only preflight (no changes): prints the registered migrations, the pending
#    ones (0009 0010) and the approved dataset versions that must survive the upgrade
sudo AEGIS_RELEASE_COMMIT="$RELEASE" AEGIS_BASELINE_COMMIT="$BASELINE" \
    bash /root/install_v14_6a.sh --preflight

# 2. installation, detached from the SSH session (the build takes long on the slow link)
sudo AEGIS_RELEASE_COMMIT="$RELEASE" AEGIS_BASELINE_COMMIT="$BASELINE" \
    nohup setsid bash /root/install_v14_6a.sh > /root/install_v14_6a.log 2>&1 &

# 3. follow it; "[1]+ Done" only means the setsid wrapper returned
pgrep -af install_v14_6a.sh
tail -f /root/install_v14_6a.log         # ends with INSTALLATION COMPLETE or ERROR ...
```

Installer sequence:

1. **Prechecks** — root, tools, lock, release in `origin/main`, installer identical to the release copy, migration and release-smoke files present in the release, baseline = HEAD on a reviewed line, clean worktree, configuration, container health, registry (`0001`–`0008` present; `0010` never without `0009`), approved-version identities, disk, SELinux, numeric API user. `--preflight` stops here.
2. **Backups** — approved-version snapshot (`/var/backups/aegis-nexus/releases/pre_v14_6a_<stamp>_approved_versions.txt`: ids, status, checksums, target column name, approval count — no dataset values), PostgreSQL custom dump + Git bundle + manifest (`scripts/aegis_backup.sh`), `git archive` of the baseline, rollback image tags `rollback-pre-v14-6a-<stamp>`.
3. **Checkout** of the release, HMAC key check, **build** `compose build --pull api frontend` (frontend unit tests run in the build), image tags/users.
4. **Server tests** — backend pytest, OpenAPI compatibility, permission export, in the built API image (read-only, no capabilities).
5. **Migrations** — `0009`, then `0010`: registry re-read before each file, registered versions skipped, each file one transaction with `ON_ERROR_STOP`, registration verified after each file.
6. **Data checks** — approved versions identical to the snapshot; `scripts/v14_6a_release_checks.sql` (read-only transaction): `0001`–`0010` registered, `ml_training_run` not writable by `aegis_app`, guard triggers enabled, 0 rows, eligibility codes per approved version, and a dry policy check that a `impact_score` target is admissible as `continuous`.
7. **Deploy** API (health, version `0.15.0-working`), then frontend (health).
8. **Runtime checks** — security headers (API and through the proxy), exact set of the 5 external-training paths (no training endpoint), capabilities (`training/inference/publication = false`), HMAC key, quarantine; frontend bundle contains the Feature Mapping client; container hardening.
9. **Restore verification** of the fresh dump.

The installer never creates a feature mapping and never starts training.

## Release smoke (after INSTALLATION COMPLETE)

Use an Admin or Analyst account. The installer prints the exact command with the approved count and ids; on the current server:

```bash
sudo AEGIS_SMOKE_USER=<admin-or-analyst> \
     AEGIS_SMOKE_EXPECT_APPROVED=3 \
     AEGIS_SMOKE_EXPECT_VERSION_IDS=<ids printed by the installer> \
     AEGIS_SMOKE_REQUIRE_SCORE=1 \
     bash /opt/aegis-nexus/scripts/run_v14_6a_release_smoke.sh
```

1. Read-only database checks (`v14_6a_release_checks.sql`, as above, with the minimum approved count and the mandatory `impact_score` dataset).
2. HTTP smoke (`v14_6a_release_smoke.py`) through the frontend proxy: version and health; the SPA serves `/risks/datasets` and its bundle contains the Feature Mapping client; capabilities (`synthetic_only`, external training/inference/publication disabled); V14/V14.5 read paths (detector rules, risks, risk dashboard, simulation runs, synthetic ML registry); every approved version is still approved and returns an eligibility decision with `training_enabled=false` (prints `eligible`, blocker codes, number of mappings — no values); the `impact_score` version has a numeric target; synthetic ML: creates a synthetic dataset from completed simulation runs and trains a **draft** model (not published; `AEGIS_SMOKE_ML_TRAIN=0` skips it, `=1` makes it mandatory, default `auto` skips with a warning when fewer than 4 completed runs exist).

The smoke creates no feature mapping, submits/decides nothing and does not train on external data. Passwords: prompted without echo, or `AEGIS_SMOKE_USER_PASSWORD_FILE` (mode `0600`).

Optional full V14/V14.5 flow: `scripts/run_v14_external_dataset_smoke.sh` (three accounts) uploads and approves one more **synthetic** dataset version (`aegis-smoke-v14-<timestamp>`). Run it only after the release smoke, or raise `AEGIS_SMOKE_EXPECT_APPROVED` accordingly.

Manual UI check: *Risks → Datasets*, open dataset №2 (approved version) → card «Feature mapping и допуск к обучению» shows the eligibility decision; «Создать mapping» proposes target `impact_score` as `continuous`, `split_group_id` as group, `run_id` as identifier, technical and `*_ru` columns ignored. **Close the dialog without saving** unless the Project Lead explicitly asks for a mapping to be created.

## Rollback

Order (stop at the first step that is sufficient):

1. **Automatic runtime rollback** (installer failure at any step): source back to the baseline commit; image tags restored from `rollback-pre-v14-6a-<stamp>` as soon as the build started; if containers were already replaced, API then frontend are recreated without rebuild and health-checked. Applied migrations are listed and **not** reverted.
2. **Manual runtime rollback after a successful install** (e.g. a smoke failure):

   ```bash
   cd /opt/aegis-nexus
   sudo git checkout --force --detach b8ccd062cdf4c27592821338857eacce3b28181c
   sudo docker tag aegis-nexus-api:rollback-pre-v14-6a-<stamp> aegis-nexus-api:0.14.1-working
   sudo docker tag aegis-nexus-frontend:rollback-pre-v14-6a-<stamp> aegis-nexus-frontend:0.4.0-working
   sudo docker compose -f compose.yaml -f compose.backend.yaml up -d --no-build --force-recreate --no-deps api
   sudo docker compose -f compose.yaml -f compose.backend.yaml up -d --no-build --force-recreate --no-deps frontend
   curl -fsS http://192.168.1.192:8000/api/v1/version     # 0.14.1-working
   ```

   The frontend tag is the same (`0.4.0-working`) in both releases: always re-tag it from the rollback image.
3. **Leave the schema in place.** `0009`/`0010` are additive and compatible with 0.14.1; mappings created in the meantime stay in the database and are ignored by 0.14.1.
4. **Database restore — only on a separate Project Lead decision** (it discards everything written after the backup, including mappings, approvals and audit events):

   ```bash
   sudo bash /opt/aegis-nexus/scripts/aegis_restore_verify.sh /var/backups/aegis-nexus/postgres/aegis_nexus_<stamp>.dump
   sudo docker compose -f compose.yaml -f compose.backend.yaml stop api frontend
   sudo docker exec -i aegis-postgres sh -c \
     'pg_restore --clean --if-exists --exit-on-error --no-owner --no-acl -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
     < /var/backups/aegis-nexus/postgres/aegis_nexus_<stamp>.dump
   sudo docker compose -f compose.yaml -f compose.backend.yaml up -d --no-build api frontend
   ```

   Do this with the 0.14.1 runtime (step 2) — the 0.15.0 API requires `0009`/`0010`.

## Known limitations

- **Eligibility of versions approved under 0.14.x.** The eligibility policy requires `model_training` among the permitted purposes and a `retention_until` date. Versions approved before V14.6a may report `policy.purpose_not_permitted`, `policy.retention_missing` or `policy.validation_incomplete` (approvals without the completed validation job attestation). Provenance is immutable after approval, so such a version needs a new dataset version; the decision how to handle the three server datasets is pending with the Project Lead. The smoke reports the codes, it does not require `eligible=true`.
- **No date/datetime inference from CSV.** Columns such as `created_at` are profiled as `string`, so `time`/`group_time` splits are not available; dataset №2 uses the `group` split on `split_group_id`.
- Mapping suggestions in the UI are heuristics (names, findings, types) and must be reviewed; thresholds (missing ratio 0.5, minimum rows/positives, 32 features) are provisional.
- External training, inference and publication are not implemented (V14.6b/c pending review); an approved mapping trains nothing.
- The database is never rolled back automatically; restore is a manual, approved step.
- Host SELinux is enforcing but Docker runs without SELinux support (B8): the installer warns, `:Z` labels are not applied.
- Slow outbound link (≈ 40 KB/s to npm): the build can take long; the npm cache makes retries cheaper. Always run the installer detached.
- The frontend image tag stays `0.4.0-working` (content changed); rollback must re-tag it from the rollback image.
- Cookies are not `Secure`, no TLS (internal network only).

## After deployment

1. Release smoke (above) and, if wanted, the full V14 smoke.
2. Fresh backup and restore verification: `scripts/aegis_backup.sh`, `scripts/aegis_restore_verify.sh <dump>`.
3. After acceptance: `git tag -a v0.15.0-working <RELEASE>`.
