#!/usr/bin/env bash
# AEGIS NEXUS cloud demo — the manual recovery of README §10.5 on a NEW, EMPTY stand (CI only).
#
#   sudo deploy/cloud/ci/restore-stand-check.sh prepare     after install-check.sh (stack kept) and backup-check.sh
#   sudo env AEGIS_CI_KEEP_STACK=1 AEGIS_CI_AFTER_INSTALL="deploy/cloud/ci/restore-stand-check.sh restore" \
#        deploy/cloud/ci/install-check.sh                    a second fresh install, then the restore, then --verify
#
# prepare: synthetic data on the source stand (an organization and a user; CI data only), a backup,
#   the source facts (row counts per table, owners/ACLs, migrations, roles, database privileges, API
#   version, OpenAPI digest), an "off-site" copy re-checked with sha256sum, then the source stand is
#   taken down and moved aside, and its PostgreSQL image is REMOVED: the new stand is "another host".
#   The image is then obtained exactly as README §10.5 says (docker pull <repo>@<digest>, image ID
#   compared, tagged for the installer); before that restore-verify.sh must refuse.
# Stored files: a dataset file in the quarantine and an import package; a backup with a missing file
#   is refused; on the new stand a copy without a referenced file, no key and a wrong key are refused
#   before anything is stopped; the restored stand holds the same files (owner, mode, sha256).
# restore (run by install-check.sh on the second, fresh stand, with its OS doubles in PATH): failures
#   first (pg_restore fails after the rename; the API fails to start after the key was replaced): both
#   must roll back to the empty stand. Then restore-stand.sh must exit 0 and the restored stand must
#   equal the source: rows, owners/ACLs, migrations, roles, database privileges, the ML key, the API
#   version and OpenAPI digest; the synthetic user logs in through the API (aegis_app on the restored
#   database). A second run must be refused. install-check.sh then runs install_cloud_demo.sh --verify.
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
STATE=/var/tmp/aegis-restore-stand-ci
OFFSITE=/srv/aegis-offsite-ci
PHASE="${1:-}"
FAILED=0

[[ "$(id -u)" == 0 ]] || { echo "run as root (sudo)" >&2; exit 1; }
[[ "${GITHUB_ACTIONS:-}" == true ]] || { echo "refusing: GitHub Actions runners only" >&2; exit 1; }

ok() { echo "PASS: $*"; }
bad() { echo "FAIL: $*"; FAILED=1; }
expect() {
    local name="$1" want="$2" got="$3"
    if [[ "$got" == "$want" ]]; then ok "$name"; else bad "$name: expected '$want', got '$got'"; fi
}
contains() {
    local name="$1" needle="$2" file="$3"
    if grep -qF -- "$needle" "$file"; then ok "$name"; else bad "$name: '$needle' not found"; tail -30 "$file"; fi
}
run() {  # run <log name> <0|fail> <command...>
    local name="$1" want="$2" code=0
    shift 2
    "$@" > "$STATE/$name.out" 2>&1 || code=$?
    if [[ "$want" == 0 && "$code" == 0 ]] || [[ "$want" == fail && "$code" != 0 ]]; then
        ok "$name: exit $code"
    else
        bad "$name: exit $code (expected $want)"; tail -40 "$STATE/$name.out"
    fi
}
sql() {  # sql <database>: SQL on stdin as the database owner of the stand
    docker exec -i aegis-postgres sh -c 'exec psql -X -q -At -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$1"' sh "$1"
}
# shellcheck source=deploy/cloud/backup-common.sh
source "$ROOT/deploy/cloud/backup-common.sh"
facts() {  # everything the restored stand must reproduce
    echo "rows $(sql aegis_nexus <<<"SELECT string_agg(table_name || '=' || (xpath('/row/c/text()', query_to_xml(format('SELECT count(*) AS c FROM public.%I', table_name), false, true, '')))[1]::text, ',' ORDER BY table_name) FROM information_schema.tables WHERE table_schema = 'public' AND table_type = 'BASE TABLE'" | sha256sum | cut -c1-64)"
    echo "fingerprint $(fingerprint_sql "$ROOT" | sql aegis_nexus)"
    echo "migrations $(sql aegis_nexus <<<"SELECT string_agg(version, ',' ORDER BY version) FROM schema_migrations")"
    echo "roles $(sql postgres <<<"$ROLE_SUMMARY_SQL")"
    echo "memberships $(sql postgres <<<"$MEMBERSHIP_SQL")"
    echo "database $(sql postgres <<<"$(database_acl_sql aegis_nexus)")"
    echo "org $(sql aegis_nexus <<<"SELECT count(*) FROM organization WHERE name = 'CI restore org'")"
    echo "api $(docker exec aegis-api python -c 'import json, urllib.request as u; print(json.load(u.urlopen("http://127.0.0.1:8000/api/v1/version", timeout=5))["version"])')"
    echo "storage $(storage_listing | sha256sum | cut -c1-64)"
    echo "openapi $(docker exec aegis-api python -c 'import hashlib, json, urllib.request as u; print(hashlib.sha256(json.dumps(json.load(u.urlopen("http://127.0.0.1:8000/api/openapi.json", timeout=5)), sort_keys=True).encode()).hexdigest())')"
}
storage_listing() {  # every stored file: path, owner, mode, sha256 (quarantine and import)
    local dir
    for dir in /var/lib/aegis-nexus/ml-quarantine /opt/aegis-nexus/import; do
        (cd "$dir" && find . -mindepth 1 -printf '%P %u:%g %m\n' | LC_ALL=C sort && find . -type f -exec sha256sum {} + | LC_ALL=C sort -k2)
    done
}
login() {  # the synthetic user logs in through the API (password on stdin) and reads /auth/me
    docker exec -i aegis-api python -c '
import json, sys, urllib.request as u
password = sys.stdin.read().strip()
request = u.Request("http://127.0.0.1:8000/api/v1/auth/login", method="POST", headers={"Content-Type": "application/json"},
                    data=json.dumps({"username": "ci-restore-user", "password": password}).encode())
response = u.urlopen(request, timeout=10)
assert response.status == 204
# the cookies are Secure (cookie_secure=true): send them back by hand over the in-container HTTP
cookies = "; ".join(h.split(";", 1)[0] for h in response.headers.get_all("Set-Cookie"))
me = json.load(u.urlopen(u.Request("http://127.0.0.1:8000/api/v1/auth/me", headers={"Cookie": cookies}), timeout=10))
print(me.get("username"))' < "$STATE/user.password"
}
stand_state() {  # what a refused or rolled-back restore must leave exactly as it was
    sql postgres <<<"SELECT string_agg(datname, ',' ORDER BY datname) FROM pg_database WHERE NOT datistemplate"
    sql aegis_nexus <<<"SELECT string_agg(version, ',' ORDER BY version) FROM schema_migrations"
    fingerprint_sql "$ROOT" | sql aegis_nexus
    sha256sum /opt/aegis-nexus/secrets/ml_fingerprint_key | cut -c1-64
    storage_listing | sha256sum | cut -c1-64
    docker container inspect -f '{{.Name}} {{.Id}} {{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{end}}' \
        aegis-postgres aegis-api aegis-frontend aegis-edge
}
wait_all_healthy() {
    local name
    for name in aegis-api aegis-frontend aegis-edge; do
        for _ in $(seq 1 120); do
            [[ "$(docker container inspect -f '{{.State.Health.Status}}' "$name" 2>/dev/null)" == healthy ]] && break
            sleep 1
        done
    done
}

case "$PHASE" in
# ====================================================================== source stand
prepare)
    [[ ! -e "$STATE" && ! -e "$OFFSITE" ]] || { echo "refusing: $STATE or $OFFSITE exists" >&2; exit 1; }
    install -d -m 0700 "$STATE" "$OFFSITE"
    # synthetic CI data: one organization and one user with a random password
    python3 -c 'import secrets; print(secrets.token_urlsafe(18))' > "$STATE/user.password"
    hash="$(docker exec -i aegis-api python -c 'import sys; from aegis_nexus.security import hash_password; print(hash_password(sys.stdin.read().strip()))' < "$STATE/user.password")"
    sql aegis_nexus <<SQL >/dev/null
INSERT INTO organization (id, name, organization_type, timezone, status) VALUES ('5e1f2c4a-0000-4000-8000-00000000c1a0', 'CI restore org', 'bank', 'UTC', 'active');
INSERT INTO app_user (id, organization_id, username, password_hash, status) VALUES ('5e1f2c4a-0000-4000-8000-00000000c1a1', '5e1f2c4a-0000-4000-8000-00000000c1a0', 'ci-restore-user', '$hash', 'active');
INSERT INTO user_role (user_id, role) VALUES ('5e1f2c4a-0000-4000-8000-00000000c1a1', 'Admin');
SQL
    unset hash
    # a non-empty quarantine and import area: one external dataset file and one two-file import
    # package (synthetic CI content), written as the API writes them (owner 10001, 0600 / 0750+0640)
    # and registered with the sha256 the API would record
    ASSET=5e1f2c4a-0000-4000-8000-0000000a55e1; PACKAGE=5e1f2c4a-0000-4000-8000-0000000a1b01
    Q=/var/lib/aegis-nexus/ml-quarantine; I=/opt/aegis-nexus/import
    printf 'id,value\n1,10\n2,20\n' > "$Q/$ASSET"; chown 10001:10001 "$Q/$ASSET"; chmod 0600 "$Q/$ASSET"
    install -d -m 0750 -o 10001 -g 10001 "$I/$PACKAGE"
    printf '{"ci": true}\n' > "$I/$PACKAGE/services.json"; printf 'a,b\n' > "$I/$PACKAGE/extra.csv"
    chown 10001:10001 "$I/$PACKAGE"/*; chmod 0640 "$I/$PACKAGE"/*
    ASHA="$(sha256sum < "$Q/$ASSET" | cut -c1-64)"; ASIZE="$(stat -c %s "$Q/$ASSET")"
    PSHA="$(docker exec -i aegis-api python -c 'import sys; from pathlib import Path; from aegis_nexus.import_validation import package_sha256; print(package_sha256(Path(sys.argv[1])))' "/var/lib/aegis-nexus/import/$PACKAGE")"
    PSIZE="$(cat "$I/$PACKAGE"/* | wc -c)"
    sql aegis_nexus <<SQL >/dev/null
INSERT INTO ml_dataset_asset (id, organization_id, original_filename, storage_key, asset_format, detected_media_type, byte_size, sha256, status, uploaded_by)
  VALUES ('$ASSET', '5e1f2c4a-0000-4000-8000-00000000c1a0', 'ci.csv', '$ASSET', 'csv', 'text/csv', $ASIZE, '$ASHA', 'quarantined', '5e1f2c4a-0000-4000-8000-00000000c1a1');
INSERT INTO import_job (id, organization_id, requested_by, format, original_filename, stored_object_ref, content_sha256, size_bytes)
  VALUES ('$PACKAGE', '5e1f2c4a-0000-4000-8000-00000000c1a0', '5e1f2c4a-0000-4000-8000-00000000c1a1', 'json', 'services.json', '$PACKAGE', '$PSHA', $PSIZE);
SQL
    # a row whose file is missing stops the backup: no copy is made
    mv "$Q/$ASSET" "$STATE/held-asset"
    run backup-missing-file fail bash "$ROOT/deploy/cloud/backup.sh"
    contains "backup refused: a row refers to a missing file" "ml_dataset_asset $ASSET: missing" "$STATE/backup-missing-file.out"
    mv "$STATE/held-asset" "$Q/$ASSET"
    expect "source: the synthetic user logs in" ci-restore-user "$(login)"
    run source-backup 0 bash "$ROOT/deploy/cloud/backup.sh"
    BACKUP="$(sed -n 's/^backup: OK //p' "$STATE/source-backup.out")"
    [[ -d "$BACKUP" ]] || { bad "no backup directory reported"; exit 1; }
    contains "backup: stored files included" "stored files: 1 quarantined dataset file(s), 1 import package(s)" "$STATE/source-backup.out"
    expect "files.tar: the dataset file and the import package" \
        "import/$PACKAGE/ import/$PACKAGE/extra.csv import/$PACKAGE/services.json ml-quarantine/$ASSET" \
        "$(tar -tf "$BACKUP/files.tar" | LC_ALL=C sort | xargs)"
    facts > "$STATE/source.facts"
    sed 's/^/  source /' "$STATE/source.facts"
    # off-site copy, re-checked there; the key of the source stand travels separately
    cp -a "$BACKUP" "$OFFSITE/"
    COPY="$OFFSITE/$(basename "$BACKUP")"
    if ( cd "$COPY" && sha256sum --check --strict SHA256SUMS ) > "$STATE/offsite-sha.out" 2>&1; then ok "off-site copy: sha256sum --check --strict"; else bad "off-site copy sha256"; fi
    install -m 0600 /opt/aegis-nexus/secrets/ml_fingerprint_key "$STATE/source_ml_fingerprint_key"
    echo "$COPY" > "$STATE/backup.path"
    # a self-consistent copy whose files.tar and inventory lack the dataset file its row refers to
    NOFILE="$OFFSITE/aegis_cloud_20000101T000009Z_${COPY##*_}"
    cp -a "$COPY" "$NOFILE"
    python3 -I - "$NOFILE" <<'PY'
import hashlib, io, json, os, sys, tarfile
d = sys.argv[1]
m = json.load(open(f"{d}/manifest.json"))
m["name"] = os.path.basename(d)
m["storage"]["ml_quarantine"] = []
source, out = tarfile.open(f"{d}/files.tar"), io.BytesIO()
with tarfile.open(fileobj=out, mode="w", format=tarfile.PAX_FORMAT) as tar:
    for member in source.getmembers():
        if not member.name.startswith("ml-quarantine/"):
            tar.addfile(member, source.extractfile(member) if member.isreg() else None)
open(f"{d}/files.tar", "wb").write(out.getvalue())
for name in ("aegis_nexus.dump", "roles.sql", "files.tar"):
    data = open(f"{d}/{name}", "rb").read()
    m["files"][name] = {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
open(f"{d}/manifest.json", "w").write(json.dumps(m, indent=1, sort_keys=True) + "\n")
PY
    ( cd "$NOFILE" && sha256sum aegis_nexus.dump roles.sql files.tar manifest.json > SHA256SUMS )
    echo "$NOFILE" > "$STATE/nofile.path"
    # the source stand goes away: containers down, directories moved aside
    docker compose --project-directory /opt/aegis-nexus --env-file /opt/aegis-nexus/.env -f /opt/aegis-nexus/compose.yaml \
        -f /opt/aegis-nexus/compose.backend.yaml -f /opt/aegis-nexus/compose.cloud.yaml down --timeout 20 > "$STATE/down.out" 2>&1 \
        || { bad "source stand: compose down"; exit 1; }
    if ! { mv /opt/aegis-nexus "$STATE/source-opt" && mv /var/lib/aegis-nexus "$STATE/source-var"; }; then bad "move aside"; exit 1; fi
    ok "source stand: compose down, /opt/aegis-nexus and /var/lib/aegis-nexus moved aside"
    expect "no aegis container left" "" "$(docker ps -aq --filter name=aegis- | xargs)"
    # "another host": the PostgreSQL image of the backup is not there
    IMAGE_ID="$(python3 -I -c 'import json, sys; print(json.load(open(sys.argv[1]))["containers"]["aegis-postgres"]["image_id"])' "$COPY/manifest.json")"
    IMAGE_REF="$(python3 -I -c 'import json, sys; print(json.load(open(sys.argv[1]))["containers"]["aegis-postgres"]["repo_digests"][0])' "$COPY/manifest.json")"
    docker image rm postgres:17-alpine > "$STATE/rmi.out" 2>&1 || true
    docker image rm "$IMAGE_ID" >> "$STATE/rmi.out" 2>&1 || true
    if docker image inspect "$IMAGE_ID" >/dev/null 2>&1; then bad "the PostgreSQL image is still present"; else ok "PostgreSQL image $IMAGE_ID removed (another host)"; fi
    run missing-image fail env AEGIS_BACKUP_ROOT="$STATE/evidence-root" bash "$ROOT/deploy/cloud/restore-verify.sh" "$COPY"
    contains "missing image: explicit refusal naming the digest to pull" "get exactly this image with: docker pull $IMAGE_REF" "$STATE/missing-image.out"
    expect "missing image: no temporary server started" 0 "$(docker ps -aq --filter label=aegis.restore-verify | wc -l)"
    # README §10.5: the same image by registry digest, checked by image ID, tagged for the installer
    run pull-by-digest 0 docker pull "$IMAGE_REF"
    expect "pulled image ID = image ID of the backup" "$IMAGE_ID" "$(docker image inspect -f '{{.Id}}' "$IMAGE_REF")"
    run tag-for-installer 0 docker tag "$IMAGE_REF" postgres:17-alpine
    expect "postgres:17-alpine = image of the backup" "$IMAGE_ID" "$(docker image inspect -f '{{.Id}}' postgres:17-alpine)"
    if [[ "$FAILED" == 0 ]]; then echo "RESTORE STAND PREPARE: ALL PASSED"; else echo "RESTORE STAND PREPARE: FAILED"; exit 1; fi
    ;;

# ====================================================================== the new, empty stand
restore)
    COPY="$(cat "$STATE/backup.path")"
    KEY="$STATE/source_ml_fingerprint_key"
    RESTORE=(bash /opt/aegis-nexus/deploy/cloud/restore-stand.sh "$COPY" --new-stand --ml-fingerprint-key "$KEY")
    expect "the new stand runs the image of the backup" \
        "$(python3 -I -c 'import json, sys; print(json.load(open(sys.argv[1]))["containers"]["aegis-postgres"]["image_id"])' "$COPY/manifest.json")" \
        "$(docker container inspect -f '{{.Image}}' aegis-postgres)"
    expect "the new stand is empty" 0 "$(sql aegis_nexus <<<"SELECT count(*) FROM organization")"
    run no-confirmation fail bash /opt/aegis-nexus/deploy/cloud/restore-stand.sh "$COPY"
    contains "no confirmation: refused" "--new-stand is required" "$STATE/no-confirmation.out"

    # refusals before any change: no key, a key that is not the source key, a copy without a file
    before="$(stand_state)"
    run no-key fail bash /opt/aegis-nexus/deploy/cloud/restore-stand.sh "$COPY" --new-stand
    contains "no key: refused" "--ml-fingerprint-key FILE is required" "$STATE/no-key.out"
    install -m 0600 /opt/aegis-nexus/secrets/ml_fingerprint_key "$STATE/stand_key"
    run wrong-key fail bash /opt/aegis-nexus/deploy/cloud/restore-stand.sh "$COPY" --new-stand --ml-fingerprint-key "$STATE/stand_key"
    contains "the stand's own key: refused" "is not the ml_fingerprint_key of the source stand" "$STATE/wrong-key.out"
    run missing-file fail bash /opt/aegis-nexus/deploy/cloud/restore-stand.sh "$(cat "$STATE/nofile.path")" --new-stand --ml-fingerprint-key "$KEY"
    contains "row refers to a file not in the backup: refused" "the backup does not contain every file its rows refer to" "$STATE/missing-file.out"
    for name in no-key wrong-key missing-file; do
        if grep -q 'PASS: stopped' "$STATE/$name.out"; then bad "$name: the application was stopped"; fi
    done
    expect "refusals: stand unchanged (no container stopped, nothing restored)" "$before" "$(stand_state)"

    REAL_DOCKER="$(command -v docker)"
    mkdir -p "$STATE/bin"
    # failure 1: pg_restore --create on the stand fails after the empty database was renamed
    cat > "$STATE/bin/docker" <<SH
#!/usr/bin/env bash
args=(); stand=0
[[ " \$* " == *" aegis-postgres pg_restore "* ]] && stand=1
for a in "\$@"; do [[ \$stand == 1 && "\$a" == --create ]] && a=--aegis-injected-failure; args+=("\$a"); done
exec "$REAL_DOCKER" "\${args[@]}"
SH
    chmod 0755 "$STATE/bin/docker"
    before="$(stand_state)"
    run fail-restore fail env PATH="$STATE/bin:$PATH" "${RESTORE[@]}"
    contains "fail-restore: pg_restore failed after the rename" "ERROR [restore]: pg_restore --create failed" "$STATE/fail-restore.out"
    contains "fail-restore: rolled back" "rolled back: the stored files, the empty stand database, its key and its containers are as before" "$STATE/fail-restore.out"
    wait_all_healthy
    expect "fail-restore: stand exactly as before" "$before" "$(stand_state)"

    # failure 2: the API does not start after the key was replaced (first docker start aegis-api only)
    cat > "$STATE/bin/docker" <<SH
#!/usr/bin/env bash
if [[ "\$*" == "start aegis-api" && ! -e "$STATE/api-start-failed" ]]; then touch "$STATE/api-start-failed"; echo "injected: start aegis-api" >&2; exit 1; fi
exec "$REAL_DOCKER" "\$@"
SH
    before="$(stand_state)"
    run fail-start fail env PATH="$STATE/bin:$PATH" "${RESTORE[@]}"
    contains "fail-start: the key had been replaced" "PASS: secrets/ml_fingerprint_key replaced" "$STATE/fail-start.out"
    contains "fail-start: API start failure" "ERROR [start application]: could not start aegis-api" "$STATE/fail-start.out"
    contains "fail-start: rolled back" "rolled back: the stored files, the empty stand database, its key and its containers are as before" "$STATE/fail-start.out"
    wait_all_healthy
    expect "fail-start: stand (database, key, containers) exactly as before" "$before" "$(stand_state)"

    # the procedure itself: every command exit 0
    run restore-stand 0 "${RESTORE[@]}"
    contains "restore-stand PASS" "RESTORE STAND: PASS" "$STATE/restore-stand.out"
    contains "trial restore ran first" "PASS: restore-verify.sh: RESTORE VERIFY: PASS in a temporary PostgreSQL 17" "$STATE/restore-stand.out"
    contains "roles verified, roles.sql not applied" "roles and memberships = backup" "$STATE/restore-stand.out"
    contains "stored files restored and every row resolved" "PASS: stored files: 1 dataset file(s) and 1 import package(s) present with matching sha256" "$STATE/restore-stand.out"
    contains "aegis_app password from its secret, TCP login" "aegis_app password set from secrets/app_db_password (stdin) and verified by a TCP login" "$STATE/restore-stand.out"
    facts > "$STATE/restored.facts"
    while read -r key value; do
        expect "restored = source: $key" "$value" "$(sed -n "s/^$key //p" "$STATE/restored.facts")"
    done < "$STATE/source.facts"
    expect "ML key = key of the source stand" "$(sha256sum < "$KEY" | cut -c1-64)" "$(sha256sum < /opt/aegis-nexus/secrets/ml_fingerprint_key | cut -c1-64)"
    expect "ML key owner and mode kept" "10001:10001 400" "$(stat -c '%u:%g %a' /opt/aegis-nexus/secrets/ml_fingerprint_key)"
    expect "secrets directory: the three secrets only" "app_db_password ml_fingerprint_key postgres_admin_password" "$(find /opt/aegis-nexus/secrets -mindepth 1 -printf '%f\n' | sort | paste -sd' ')"
    expect "the empty database is kept under its own name" 1 "$(sql postgres <<<"SELECT count(*) FROM pg_database WHERE datname LIKE 'aegis\_nexus\_preinstall\_%'")"
    for name in aegis-api aegis-frontend aegis-edge; do
        expect "$name healthy after the restore" healthy "$(docker container inspect -f '{{.State.Health.Status}}' "$name")"
    done
    expect "the user of the backup logs in through the API (aegis_app on the restored database)" ci-restore-user "$(login)"
    EVIDENCE="$(find /var/backups/aegis-nexus/cloud/evidence -name '*.restore-stand-*.json' -newer "$STATE/fail-start.out" | head -1)"
    expect "evidence PASS" PASS "$(python3 -I -c 'import json, sys; print(json.load(open(sys.argv[1]))["result"])' "$EVIDENCE")"
    echo "---- restore-stand evidence"; cat "$EVIDENCE"

    # a second run on the now used stand is refused and changes nothing
    before="$(stand_state)"
    run second-run fail "${RESTORE[@]}"
    contains "second run: refused (not a new stand)" "not a new stand, nothing was changed" "$STATE/second-run.out"
    expect "second run: nothing changed" "$before" "$(stand_state)"

    for secret in /opt/aegis-nexus/secrets/* "$KEY" "$STATE/user.password"; do
        if grep -rqF -- "$(cat "$secret")" "$STATE"/*.out /var/backups/aegis-nexus/cloud/evidence; then bad "secret ${secret##*/} found in logs or evidence"; fi
    done
    ok "logs and evidence checked for secret values"
    if [[ "$FAILED" == 0 ]]; then echo "RESTORE STAND: ALL PASSED"; else echo "RESTORE STAND: FAILED"; exit 1; fi
    ;;
*)
    echo "usage: $0 prepare|restore" >&2; exit 2 ;;
esac
