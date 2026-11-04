#!/usr/bin/env bash
set -Eeuo pipefail

PROJECT_DIR="${AEGIS_PROJECT_DIR:-/opt/aegis-nexus}"
BACKUP_ROOT="${AEGIS_BACKUP_ROOT:-/var/backups/aegis-nexus}"
STAMP="$(date +%Y%m%d_%H%M%S)"
DB_FILE="$BACKUP_ROOT/postgres/aegis_nexus_${STAMP}.dump"
GIT_FILE="$BACKUP_ROOT/git/aegis-nexus_${STAMP}.bundle"
MANIFEST_FILE="$BACKUP_ROOT/manifests/aegis_nexus_${STAMP}.manifest"

fail() {
    echo "ERROR: $*" >&2
    exit 1
}

[[ "$(id -u)" == "0" ]] || fail "run as root"
[[ -d "$PROJECT_DIR/.git" ]] || fail "Git repository not found at $PROJECT_DIR"
docker inspect aegis-postgres --format '{{.State.Health.Status}}' | grep -qx healthy \
    || fail "PostgreSQL is not healthy"

install -d -m 0700 \
    "$BACKUP_ROOT/postgres" "$BACKUP_ROOT/git" "$BACKUP_ROOT/manifests"

cd "$PROJECT_DIR"

docker exec aegis-postgres sh -c '
  pg_dump --format=custom --no-owner --no-acl \
    --username="$POSTGRES_USER" --dbname="$POSTGRES_DB"
' > "$DB_FILE"
chmod 0600 "$DB_FILE"
docker exec -i aegis-postgres pg_restore --list < "$DB_FILE" >/dev/null

git bundle create "$GIT_FILE" --all
chmod 0600 "$GIT_FILE"
git bundle verify "$GIT_FILE" >/dev/null

DB_SHA="$(sha256sum "$DB_FILE" | awk '{print $1}')"
GIT_SHA="$(sha256sum "$GIT_FILE" | awk '{print $1}')"
OPENAPI_SHA="$(curl -fsS http://192.168.1.192:8000/api/openapi.json | sha256sum | awk '{print $1}')"
HEAD_COMMIT="$(git rev-parse HEAD)"
HEAD_DESCRIBE="$(git describe --tags --always --dirty)"
API_IMAGE="$(docker inspect aegis-api --format '{{.Image}}')"
FRONTEND_IMAGE="$(docker inspect aegis-frontend --format '{{.Image}}')"

umask 077
cat > "$MANIFEST_FILE" <<EOF
created_at=$(date --iso-8601=seconds)
project_dir=$PROJECT_DIR
git_commit=$HEAD_COMMIT
git_describe=$HEAD_DESCRIBE
database_file=$DB_FILE
database_sha256=$DB_SHA
git_bundle_file=$GIT_FILE
git_bundle_sha256=$GIT_SHA
runtime_openapi_sha256=$OPENAPI_SHA
api_image=$API_IMAGE
frontend_image=$FRONTEND_IMAGE
EOF

echo "PASS: database backup"
echo "PASS: Git bundle"
echo "DB_BACKUP=$DB_FILE"
echo "GIT_BACKUP=$GIT_FILE"
echo "MANIFEST=$MANIFEST_FILE"
sha256sum "$DB_FILE" "$GIT_FILE" "$MANIFEST_FILE"
