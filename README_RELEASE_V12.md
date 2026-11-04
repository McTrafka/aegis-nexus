# AEGIS NEXUS V12 release-hardening package

V12 prepares the current MVP+ for release-candidate promotion without changing analytical behavior.

## Install

```bash
cd /opt/aegis-nexus
unzip -q -o /root/AEGIS_NEXUS_V12_RELEASE_HARDENING_WORKING.zip -d staging
nohup bash staging/backend_v12/install_v12.sh \
  > /var/log/aegis-v12-install.log 2>&1 < /dev/null &
```

## Acceptance

```bash
/opt/aegis-nexus/scripts/run_v12_release_smoke.sh
```

## Backup

```bash
/opt/aegis-nexus/scripts/aegis_backup.sh
```

## Restore verification

This never replaces the live database. It restores into a temporary database and removes it after verification.

```bash
/opt/aegis-nexus/scripts/aegis_restore_verify.sh /path/to/aegis_nexus_TIMESTAMP.dump
```

## Release boundary

The deployment remains a LAN demo while HTTP is used and `AEGIS_COOKIE_SECURE=false`. TLS termination and secure cookies are required before production promotion.
