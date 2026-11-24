#!/usr/bin/env bash
# AEGIS NEXUS cloud edge — certbot deploy hook (runs as root after every issue or renewal):
#   certbot ... --deploy-hook /opt/aegis-nexus/deploy/cloud/certbot/deploy-hook.sh
#
# Why a copy: certbot keeps the private key root-only (/etc/letsencrypt/archive is 0700), while
# the edge proxy runs as the unprivileged nginx user (uid/gid 101) with a read-only root FS.
# The edge therefore never mounts /etc/letsencrypt; it reads a copy in
#   /var/lib/aegis-nexus/edge-tls   dir 0700, fullchain.pem 0444, privkey.pem 0400, owner 101:101
# The key and certificate are checked to belong together before they replace the old pair, and
# the running edge is reloaded only after `nginx -t` passes. Nothing secret is printed: only the
# certificate fingerprint, subject and expiry.
set -Eeuo pipefail
umask 077

DEST="${AEGIS_EDGE_TLS_DIR:-/var/lib/aegis-nexus/edge-tls}"
EDGE_UID="${AEGIS_EDGE_UID:-101}"
EDGE_GID="${AEGIS_EDGE_GID:-101}"
EDGE_CONTAINER="${AEGIS_EDGE_CONTAINER:-aegis-edge}"
DOCKER="${AEGIS_DOCKER:-docker}"

log() { echo "deploy-hook: $*"; }
fail() { echo "deploy-hook: ERROR: $*" >&2; exit 1; }

lineage="${RENEWED_LINEAGE:-}"
[[ -n "$lineage" && -d "$lineage" ]] || fail "RENEWED_LINEAGE is not set or not a directory (run from certbot --deploy-hook)"
[[ -s "$lineage/fullchain.pem" && -s "$lineage/privkey.pem" ]] || fail "fullchain.pem or privkey.pem missing in $lineage"
command -v openssl >/dev/null || fail "openssl is required"

install -d -m 0700 -o "$EDGE_UID" -g "$EDGE_GID" "$DEST"
staging="$(mktemp -d "$DEST/.incoming.XXXXXX")"
trap 'rm -rf "$staging"' EXIT

install -m 0444 -o "$EDGE_UID" -g "$EDGE_GID" "$lineage/fullchain.pem" "$staging/fullchain.pem"
install -m 0400 -o "$EDGE_UID" -g "$EDGE_GID" "$lineage/privkey.pem" "$staging/privkey.pem"

cert_pub="$(openssl x509 -noout -pubkey -in "$staging/fullchain.pem" | openssl sha256)"
key_pub="$(openssl pkey -pubout -in "$staging/privkey.pem" 2>/dev/null | openssl sha256)" \
    || fail "the private key cannot be read"
[[ "$cert_pub" == "$key_pub" ]] || fail "the private key does not match the certificate; the installed pair is unchanged"

# Same filesystem: rename(2) replaces each file atomically.
mv -f "$staging/fullchain.pem" "$DEST/fullchain.pem"
mv -f "$staging/privkey.pem" "$DEST/privkey.pem"
log "installed $(openssl x509 -noout -subject -enddate -fingerprint -sha256 -in "$DEST/fullchain.pem" | tr '\n' ' ')"

if [[ "$("$DOCKER" container inspect -f '{{.State.Running}}' "$EDGE_CONTAINER" 2>/dev/null || true)" == "true" ]]; then
    "$DOCKER" exec "$EDGE_CONTAINER" nginx -t -q || fail "nginx -t failed in $EDGE_CONTAINER; not reloaded"
    "$DOCKER" exec "$EDGE_CONTAINER" nginx -s reload
    log "reloaded $EDGE_CONTAINER"
else
    log "$EDGE_CONTAINER is not running; it will read the new pair on start"
fi
