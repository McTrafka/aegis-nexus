#!/usr/bin/env bash
# AEGIS NEXUS V14.6b Stage 2A — READ-ONLY resource, SELinux and TLS inventory (Project Lead decision, 2026-11-16).
# Changes nothing: no Docker daemon, SELinux, compose, firewall or file-context changes; no dataset rows are read.
# Prints no secrets: container environment and secret files are never printed.
set -uo pipefail
C="aegis-postgres aegis-api aegis-frontend"
h() { echo; echo "=== $* ==="; }
q() { docker exec -i aegis-postgres sh -c 'psql -X -q -tA -U "$POSTGRES_USER" -d "$POSTGRES_DB"'; }

h "1.1 OS / kernel"
grep -E '^(PRETTY_NAME|VERSION_ID)=' /etc/os-release; uname -r; uptime
h "1.2 CPU"
lscpu | grep -E '^(Architecture|CPU\(s\)|On-line CPU|Thread|Core|Socket|Model name|Hypervisor vendor|Virtualization type|L2 cache|L3 cache|NUMA node\(s\))'
echo "nproc=$(nproc)"
echo -n "ISA flags of interest: "; for f in sse4_2 avx avx2 fma avx512f avx512_vnni aes; do grep -qw "$f" /proc/cpuinfo && echo -n "$f "; done; echo
h "1.3 RAM / swap"
free -m; swapon --show; grep -E '^(MemTotal|MemAvailable|SwapTotal|SwapFree|Committed_AS|CommitLimit)' /proc/meminfo
echo "vm.swappiness=$(cat /proc/sys/vm/swappiness) vm.overcommit_memory=$(cat /proc/sys/vm/overcommit_memory)"
h "1.4 Disk"
df -hT / /var/lib/docker /var/backups /var/lib/aegis-nexus /opt/aegis-nexus 2>/dev/null | awk '!seen[$0]++'
lsblk -o NAME,SIZE,TYPE,FSTYPE,MOUNTPOINT 2>/dev/null
h "1.5 cgroup"
echo "fs=$(stat -fc %T /sys/fs/cgroup)"; docker info --format 'docker {{.ServerVersion}} cgroup={{.CgroupVersion}} driver={{.CgroupDriver}} runtime={{.DefaultRuntime}} storage={{.Driver}} logging={{.LoggingDriver}}'
h "1.6 Docker resource limits per container"
for c in $C; do
  docker inspect "$c" --format '{{.Name}} image={{.Config.Image}} cpus(nano)={{.HostConfig.NanoCpus}} cpu_quota={{.HostConfig.CpuQuota}} cpu_shares={{.HostConfig.CpuShares}} mem={{.HostConfig.Memory}} memswap={{.HostConfig.MemorySwap}} pids={{.HostConfig.PidsLimit}} shm={{.HostConfig.ShmSize}} ro_rootfs={{.HostConfig.ReadonlyRootfs}} user={{.Config.User}} privileged={{.HostConfig.Privileged}} capdrop={{.HostConfig.CapDrop}} capadd={{.HostConfig.CapAdd}} secopt={{.HostConfig.SecurityOpt}} restart={{.HostConfig.RestartPolicy.Name}} health={{.State.Health.Status}}'
done
h "1.7 docker stats --no-stream"
docker stats --no-stream --format 'table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}\t{{.MemPerc}}\t{{.PIDs}}\t{{.NetIO}}\t{{.BlockIO}}'
h "1.8 Sizes"
echo "postgres database size: $(q <<< 'SELECT pg_size_pretty(pg_database_size(current_database()));')"
q <<< "SELECT relname, pg_size_pretty(pg_total_relation_size(c.oid)) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relkind='r' ORDER BY pg_total_relation_size(c.oid) DESC LIMIT 8;"
du -sh /var/lib/aegis-nexus/postgres/data /var/lib/aegis-nexus/ml-quarantine /opt/aegis-nexus/import /var/backups/aegis-nexus /var/backups/aegis-nexus/* 2>/dev/null
echo "quarantine files: $(find /var/lib/aegis-nexus/ml-quarantine -type f 2>/dev/null | wc -l)"
docker system df

h "2.1 SELinux"
getenforce; sestatus 2>/dev/null | grep -E 'status|mode|policy name|MLS'
echo "docker SecurityOptions: $(docker info --format '{{json .SecurityOptions}}')"
echo "--- /etc/docker/daemon.json ---"; cat /etc/docker/daemon.json 2>/dev/null || echo "(absent)"
echo "--- dockerd selinux flag in unit/sysconfig ---"; systemctl cat docker 2>/dev/null | grep -E 'ExecStart|selinux' ; grep -s selinux /etc/sysconfig/docker
h "2.2 Container labels and mounts"
for c in $C; do
  echo "$c ProcessLabel='$(docker inspect "$c" --format '{{.ProcessLabel}}')' MountLabel='$(docker inspect "$c" --format '{{.MountLabel}}')'"
  docker inspect "$c" --format '{{range .Mounts}}  {{.Type}} {{.Source}} -> {{.Destination}} mode={{.Mode}} rw={{.RW}}{{println}}{{end}}'
  echo "  tmpfs: $(docker inspect "$c" --format '{{json .HostConfig.Tmpfs}}')"
done
h "2.3 SELinux contexts of bind-mount sources (names only)"
for c in $C; do docker inspect "$c" --format '{{range .Mounts}}{{if eq .Type "bind"}}{{.Source}}{{println}}{{end}}{{end}}'; done | sort -u | while read -r s; do [[ -n "$s" ]] && ls -Zd "$s"; done
ps -eZ 2>/dev/null | grep -E 'postgres|uvicorn|nginx' | awk '{print $1, $NF}' | sort | uniq -c

h "3.1 Listening ports"
ss -tlnH | awk '{print $4}' | sort -u   # all listening TCP sockets (addresses only, no process names)
h "3.2 Firewall"
firewall-cmd --get-active-zones 2>/dev/null; firewall-cmd --list-all 2>/dev/null
h "3.3 HTTP endpoints (headers only)"
for u in http://192.168.1.192:8080/ http://192.168.1.192:8080/api/v1/version http://192.168.1.192:8000/api/v1/version; do
  echo "--- $u"; curl -sS -o /dev/null -D - --max-time 5 "$u" | grep -iE '^(HTTP|server|strict-transport|content-security|x-frame|x-content-type|referrer-policy|permissions-policy|set-cookie|cache-control)'
done
echo "--- https://192.168.1.192/ (expected to fail: no TLS)"; curl -sS -o /dev/null -w '%{http_code}\n' --max-time 5 -k https://192.168.1.192/ 2>&1 | tail -1
h "3.4 Cookie settings (non-secret variables only)"
docker inspect aegis-api --format '{{range .Config.Env}}{{println .}}{{end}}' | grep -E '^AEGIS_(COOKIE_SECURE|SESSION_TTL_MINUTES|ENVIRONMENT|APP_VERSION)='
h "3.5 Frontend nginx configuration"
docker exec aegis-frontend sh -c 'nginx -v 2>&1; for f in /etc/nginx/nginx.conf /etc/nginx/conf.d/*.conf; do echo "--- $f"; cat "$f"; done'
echo; echo "=== INVENTORY DONE (nothing was changed) ==="
