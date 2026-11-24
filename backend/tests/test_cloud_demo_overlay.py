"""Static checks of the cloud demo overlay (compose.cloud.yaml) and the edge proxy config.

The runtime behaviour (published ports, TLS, redirects, 404 for the API docs, rate limit,
container hardening) is checked by deploy/cloud/ci/edge-check.sh in the CI job
"Cloud demo · edge overlay"; these tests pin the files themselves.
"""

from __future__ import annotations

from pathlib import Path
import os
import re
import shutil
import stat
import subprocess

import pytest
import yaml


ROOT = Path(__file__).resolve().parents[2]
CLOUD = ROOT / "compose.cloud.yaml"
EDGE = ROOT / "deploy" / "cloud" / "edge"
HOOK = ROOT / "deploy" / "cloud" / "certbot" / "deploy-hook.sh"
REQUIRE = ROOT / "deploy" / "cloud" / "require-compose.sh"
EDGE_IMAGE = ("nginxinc/nginx-unprivileged:1.27.5-alpine@sha256:"
              "65e3e85dbaed8ba248841d9d58a899b6197106c23cb0ff1a132b7bfe0547e4c0")


class Reset:
    """Marker for the Compose `!reset` tag."""

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Reset)


class ComposeLoader(yaml.SafeLoader):
    pass


ComposeLoader.add_constructor("!reset", lambda loader, node: Reset())


def load(path: Path) -> dict:
    return yaml.load(path.read_text(encoding="utf-8"), Loader=ComposeLoader)  # noqa: S506 - SafeLoader subclass


@pytest.fixture(scope="module")
def cloud() -> dict:
    return load(CLOUD)


def template(mode: str) -> str:
    return (EDGE / mode / "edge.conf.template").read_text(encoding="utf-8")


# ----------------------------------------------------------------------- overlay


def test_api_and_frontend_ports_are_removed_only_by_reset(cloud) -> None:
    services = cloud["services"]
    assert services["api"]["ports"] == Reset()
    assert services["frontend"]["ports"] == Reset()
    # the base file keeps its LAN bindings: the overlay mechanism is the only change
    base = (ROOT / "compose.backend.yaml").read_text(encoding="utf-8")
    assert '"192.168.1.192:8000:8000"' in base and '"192.168.1.192:8080:8080"' in base


def test_only_edge_publishes_ports_and_maps_80_443_to_8080_8443(cloud) -> None:
    published = {name for name, svc in cloud["services"].items()
                 if isinstance(svc.get("ports"), list) and svc["ports"]}
    assert published == {"edge"}
    ports = cloud["services"]["edge"]["ports"]
    assert ports == ["${AEGIS_EDGE_BIND_IPV4:-0.0.0.0}:80:8080",
                     "${AEGIS_EDGE_BIND_IPV4:-0.0.0.0}:443:8443"]
    assert "expose" not in cloud["services"]["edge"]


def test_cookie_secure_and_worker_and_llm_off(cloud) -> None:
    env = cloud["services"]["api"]["environment"]
    assert env == {"AEGIS_COOKIE_SECURE": "true", "AEGIS_ML_WORKER_ENABLED": "false",
                   "AEGIS_LLM_DRAFT_ENABLED": "false"}
    assert set(cloud["services"]) == {"api", "frontend", "edge"}  # no ml-worker, no ollama
    assert "profiles" not in cloud["services"]["edge"]


def test_edge_is_pinned_and_hardened(cloud) -> None:
    edge = cloud["services"]["edge"]
    assert edge["image"] == EDGE_IMAGE
    assert edge["user"] == "101:101"
    assert edge["read_only"] is True
    assert edge["cap_drop"] == ["ALL"]
    assert edge["security_opt"] == ["no-new-privileges:true"]
    assert "privileged" not in edge and "cap_add" not in edge
    assert edge["mem_limit"] and edge["cpus"] and edge["pids_limit"] > 0
    assert edge["networks"] == ["aegis-edge"]  # never on aegis-internal (database network)
    assert {t.split(":")[0] for t in edge["tmpfs"]} == {"/tmp", "/var/cache/nginx", "/etc/nginx/conf.d"}
    assert edge["environment"]["NGINX_ENVSUBST_FILTER"] == "^AEGIS_"


def test_edge_mounts_are_read_only_and_never_letsencrypt(cloud) -> None:
    volumes = cloud["services"]["edge"]["volumes"]
    assert volumes == [
        "./deploy/cloud/edge/${AEGIS_EDGE_MODE:?set AEGIS_EDGE_MODE to bootstrap or https}:/etc/nginx/templates:ro,Z",
        # production defaults unchanged; the variables exist only for the CI check
        "${AEGIS_EDGE_ACME_DIR:-/var/lib/aegis-nexus/acme-webroot}:/var/www/acme:ro,Z",
        "${AEGIS_EDGE_TLS_DIR:-/var/lib/aegis-nexus/edge-tls}:/etc/aegis-edge/tls:ro,Z",
    ]
    assert "/etc/letsencrypt" not in CLOUD.read_text(encoding="utf-8").split("services:", 1)[1]


def test_required_settings_fail_fast(cloud) -> None:
    env = cloud["services"]["edge"]["environment"]
    assert env["AEGIS_PUBLIC_HOSTNAME"].startswith("${AEGIS_PUBLIC_HOSTNAME:?")
    assert env["AEGIS_EDGE_HSTS_MAX_AGE"] == "${AEGIS_EDGE_HSTS_MAX_AGE:-0}"


def test_base_files_do_not_know_about_the_cloud_overlay() -> None:
    for name in ("compose.yaml", "compose.backend.yaml", "compose.worker.yaml", "compose.llm.yaml"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "edge" not in load(ROOT / name).get("services", {}), name
        assert "compose.cloud.yaml" not in text, name


# ----------------------------------------------------------------------- edge config


def test_modes_are_exactly_bootstrap_and_https() -> None:
    assert sorted(p.name for p in EDGE.iterdir() if p.is_dir()) == ["bootstrap", "https"]
    for mode in ("bootstrap", "https"):
        assert [p.name for p in (EDGE / mode).iterdir()] == ["edge.conf.template"]


def test_bootstrap_serves_only_acme_and_no_tls() -> None:
    conf = template("bootstrap")
    assert "8443" not in conf and "ssl" not in conf and "proxy_pass" not in conf
    assert "location ^~ /.well-known/acme-challenge/" in conf and "root /var/www/acme;" in conf
    assert "return 503" in conf


def test_https_redirects_and_terminates_tls() -> None:
    conf = template("https")
    assert "return 301 https://${AEGIS_PUBLIC_HOSTNAME}$request_uri;" in conf
    assert "listen 8443 ssl;" in conf and "http2 on;" in conf
    assert "ssl_protocols TLSv1.2 TLSv1.3;" in conf
    assert "ssl_reject_handshake on;" in conf
    # both files from the one active version (current -> versions/<id>)
    assert "ssl_certificate     /etc/aegis-edge/tls/current/fullchain.pem;" in conf
    assert "ssl_certificate_key /etc/aegis-edge/tls/current/privkey.pem;" in conf
    assert "letsencrypt" not in conf
    assert "proxy_set_header X-Forwarded-Proto https;" in conf
    assert "set $aegis_frontend http://frontend:8080;" in conf
    assert "api:8000" not in conf  # the edge never talks to the API directly


def test_hsts_comes_from_env_and_is_absent_at_zero() -> None:
    conf = template("https")
    hsts = [line.strip() for line in conf.splitlines() if "add_header Strict-Transport-Security" in line]
    assert hsts == ["add_header Strict-Transport-Security $aegis_hsts always;"]
    # only a positive integer produces a header; 0 or anything else maps to "" (no header)
    assert re.search(r'map "\$\{AEGIS_EDGE_HSTS_MAX_AGE\}" \$aegis_hsts \{\s*'
                     r'"~\^\(\?<age>\[1-9\]\[0-9\]\{0,8\}\)\$" "max-age=\$age";\s*default "";\s*\}', conf)
    assert "includeSubDomains" not in "\n".join(hsts) and "preload" not in "\n".join(hsts)
    assert "Strict-Transport-Security" not in template("bootstrap")


def test_ocsp_stapling_is_documented_as_not_applicable() -> None:
    conf = template("https")
    directives = "\n".join(line for line in conf.splitlines() if not line.lstrip().startswith("#"))
    assert "ssl_stapling" not in directives
    assert "OCSP stapling is deliberately not configured" in conf


def test_api_docs_are_not_public() -> None:
    conf = template("https")
    assert re.search(r"location \^~ /api/docs \{\s*return 404;\s*\}", conf)
    assert re.search(r"location = /api/openapi\.json \{\s*return 404;\s*\}", conf)


def test_login_is_rate_limited() -> None:
    conf = template("https")
    assert "limit_req_zone $binary_remote_addr zone=aegis_login:10m rate=10r/m;" in conf
    assert re.search(r"location = /api/v1/auth/login \{\s*limit_req zone=aegis_login burst=5 nodelay;", conf)


def test_only_aegis_variables_are_templated() -> None:
    for mode in ("bootstrap", "https"):
        names = set(re.findall(r"\$\{([A-Za-z_]+)\}", template(mode)))
        assert names <= {"AEGIS_PUBLIC_HOSTNAME", "AEGIS_EDGE_HSTS_MAX_AGE"}, (mode, names)


# ----------------------------------------------------------------------- scripts


def test_scripts_are_executable_and_strict() -> None:
    for path in (HOOK, REQUIRE, ROOT / "deploy" / "cloud" / "ci" / "edge-check.sh"):
        assert path.stat().st_mode & stat.S_IXUSR, path
        assert "set -Eeuo pipefail" in path.read_text(encoding="utf-8"), path


def test_deploy_hook_is_transactional_by_construction() -> None:
    text = HOOK.read_text(encoding="utf-8")
    assert 'DEST="${AEGIS_EDGE_TLS_DIR:-/var/lib/aegis-nexus/edge-tls}"' in text  # production default
    assert 'EDGE_UID="${AEGIS_EDGE_UID:-101}"' in text
    assert 'install -m 0400 -o "$EDGE_UID" -g "$EDGE_GID" "$lineage/privkey.pem" "$staging/privkey.pem"' in text
    assert 'install -m 0444 -o "$EDGE_UID" -g "$EDGE_GID" "$lineage/fullchain.pem" "$staging/fullchain.pem"' in text
    # verification happens before the first switch of `current`
    verify, switch = text.index("does not match the certificate"), text.index('switch_link current "versions/$id"')
    assert verify < switch
    assert 'mv -Tf "$DEST/.$name.new" "$DEST/$name"' in text  # one rename(2) per switch
    assert 'rollback "nginx -t failed' in text and 'rollback "nginx reload failed' in text
    assert not re.search(r"\b(cat|head|tail|less|echo|printf)\b[^\n]*privkey", text)  # never prints the key


def test_deploy_hook_requires_certbot_context(tmp_path: Path) -> None:
    done = subprocess.run(["bash", str(HOOK)], capture_output=True, text=True, check=False,
                          env={"PATH": "/usr/bin:/bin", "AEGIS_EDGE_TLS_DIR": str(tmp_path / "tls")})
    assert done.returncode != 0 and "RENEWED_LINEAGE is not set" in done.stderr
    assert not (tmp_path / "tls").exists()


def test_require_compose_minimum_is_2_24() -> None:
    text = REQUIRE.read_text(encoding="utf-8")
    assert 'MIN_VERSION="2.24.0"' in text and "sort -V" in text


def test_env_example_defaults_are_safe() -> None:
    lines = dict(line.split("=", 1) for line in
                 (ROOT / "deploy" / "cloud" / "cloud.env.example").read_text(encoding="utf-8").splitlines()
                 if line and not line.startswith("#"))
    assert lines == {
        "AEGIS_PUBLIC_HOSTNAME": "demo.example.org",
        "AEGIS_EDGE_MODE": "bootstrap",
        "AEGIS_EDGE_HSTS_MAX_AGE": "0",
        "AEGIS_EDGE_BIND_IPV4": "0.0.0.0",
        "AEGIS_ML_WORKER_ENABLED": "false",
        "AEGIS_LLM_DRAFT_ENABLED": "false",
    }


# ------------------------------------------------- CI check never touches production paths

EDGE_CHECK = ROOT / "deploy" / "cloud" / "ci" / "edge-check.sh"


def test_edge_check_never_names_the_production_state_directory() -> None:
    for path in (EDGE_CHECK, ROOT / "deploy" / "cloud" / "ci" / "compose.edge-test.yaml"):
        assert "/var/lib/aegis-nexus" not in path.read_text(encoding="utf-8"), path


def test_edge_check_keeps_all_state_in_one_verified_mktemp_directory() -> None:
    text = EDGE_CHECK.read_text(encoding="utf-8")
    assert 'WORK="$(mktemp -d "${TMPDIR:-/tmp}/aegis-edge-ci.XXXXXXXX")"' in text
    assert 'ACME_DIR="$WORK/acme-webroot"' in text and 'TLS_DIR="$WORK/edge-tls"' in text
    # the overlay and the deploy hook get the temporary paths explicitly
    assert "AEGIS_EDGE_ACME_DIR=$ACME_DIR" in text and "AEGIS_EDGE_TLS_DIR=$TLS_DIR" in text
    assert 'export AEGIS_EDGE_TLS_DIR="$TLS_DIR"' in text
    # the only recursive removal is of $WORK, after checking pattern, type and inode
    removals = re.findall(r"rm -[a-z]*r[a-z]*\b[^\n]*", text)
    assert removals == ['rm -rf -- "$WORK"'], removals
    guard = text.split("cleanup() {", 1)[1].split("\n}", 1)[0]
    assert '"$WORK" == "${TMPDIR:-/tmp}"/aegis-edge-ci.*' in guard
    assert '! -L "$WORK"' in guard and '"$(stat -c \'%d:%i\' "$WORK")" == "$WORK_ID"' in guard
    # and it refuses to run next to an existing deployment
    assert "refusing to run: container $name belongs to another deployment" in text


# ------------------------------------------------- deploy hook behaviour (fake docker)

FAKE_DOCKER = """#!/usr/bin/env bash
echo "$*" >> "$FAKE_DOCKER_LOG"
case "$1" in
  container) if [[ "${FAKE_EDGE_RUNNING:-1}" == 1 ]]; then echo true; else echo false; fi ;;
  exec)
    shift 2
    if [[ "$*" == "nginx -t"* && "${FAKE_FAIL:-}" == t ]]; then echo "simulated nginx -t failure" >&2; exit 1; fi
    if [[ "$*" == "nginx -s reload" && "${FAKE_FAIL:-}" == reload ]]; then echo "simulated reload failure" >&2; exit 1; fi
    ;;
esac
exit 0
"""


def _require_openssl() -> None:
    if shutil.which("openssl") is None:
        if os.environ.get("GITHUB_ACTIONS") == "true" or os.environ.get("CI", "").lower() in {"true", "1"}:
            pytest.fail("openssl is required for the deploy hook tests in CI")
        pytest.skip("openssl is not installed")


def _pair(directory: Path, name: str) -> Path:
    """A self-signed throw-away certificate and key in a certbot-like lineage directory."""
    lineage = directory / name
    lineage.mkdir(parents=True)
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
                    "-subj", "/CN=demo.aegis.test", "-keyout", str(lineage / "privkey.pem"),
                    "-out", str(lineage / "fullchain.pem")], capture_output=True, check=True)
    return lineage


@pytest.fixture()
def hook_env(tmp_path: Path):
    _require_openssl()
    fake = tmp_path / "docker"
    fake.write_text(FAKE_DOCKER, encoding="utf-8")
    fake.chmod(0o755)
    tls = tmp_path / "edge-tls"

    def run(lineage: Path, fail: str = "", running: bool = True) -> subprocess.CompletedProcess[str]:
        log = tmp_path / "docker.log"
        log.write_text("", encoding="utf-8")
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "RENEWED_LINEAGE": str(lineage),
               "AEGIS_EDGE_TLS_DIR": str(tls), "AEGIS_EDGE_UID": str(os.getuid()),
               "AEGIS_EDGE_GID": str(os.getgid()), "AEGIS_DOCKER": str(fake),
               "FAKE_DOCKER_LOG": str(log), "FAKE_FAIL": fail, "FAKE_EDGE_RUNNING": "1" if running else "0"}
        done = subprocess.run(["bash", str(HOOK)], capture_output=True, text=True, env=env, check=False)
        done.docker_calls = log.read_text(encoding="utf-8").splitlines()  # type: ignore[attr-defined]
        assert "PRIVATE KEY" not in done.stdout + done.stderr  # the key never reaches the logs
        return done

    return tmp_path, tls, run


def _bytes(directory: Path) -> tuple[bytes, bytes]:
    return (directory / "fullchain.pem").read_bytes(), (directory / "privkey.pem").read_bytes()


def _versions(tls: Path) -> list[str]:
    return sorted(p.name for p in (tls / "versions").iterdir())


def test_hook_installs_a_versioned_pair_with_strict_permissions(hook_env) -> None:
    work, tls, run = hook_env
    a = _pair(work, "a")
    done = run(a)
    assert done.returncode == 0, done.stderr
    current = tls / "current"
    assert current.is_symlink() and os.readlink(current).startswith("versions/")
    assert _bytes(current) == _bytes(a)
    assert stat.S_IMODE(tls.stat().st_mode) == 0o700
    assert stat.S_IMODE(current.resolve().stat().st_mode) == 0o700
    assert stat.S_IMODE((current / "privkey.pem").stat().st_mode) == 0o400
    assert stat.S_IMODE((current / "fullchain.pem").stat().st_mode) == 0o444
    assert {(current / f).stat().st_uid for f in ("privkey.pem", "fullchain.pem")} == {os.getuid()}
    # nginx -t before reload, and nothing else is run in the container
    execs = [c for c in done.docker_calls if c.startswith("exec ")]
    assert execs == ["exec aegis-edge nginx -t -q", "exec aegis-edge nginx -s reload"]


def test_hook_rotation_keeps_the_previous_version_and_prunes_older(hook_env) -> None:
    work, tls, run = hook_env
    a, b, c = _pair(work, "a"), _pair(work, "b"), _pair(work, "c")
    assert run(a).returncode == 0
    assert run(b).returncode == 0
    assert _bytes(tls / "current") == _bytes(b) and _bytes(tls / "previous") == _bytes(a)
    assert len(_versions(tls)) == 2
    assert run(c).returncode == 0
    assert _bytes(tls / "current") == _bytes(c) and _bytes(tls / "previous") == _bytes(b)
    assert len(_versions(tls)) == 2  # a pruned, b kept as previous
    # one active version: both files resolve into the same directory
    assert (tls / "current" / "privkey.pem").resolve().parent == (tls / "current" / "fullchain.pem").resolve().parent


def test_hook_same_pair_again_is_a_no_op(hook_env) -> None:
    work, tls, run = hook_env
    a = _pair(work, "a")
    assert run(a).returncode == 0
    before = (os.readlink(tls / "current"), _versions(tls))
    again = run(a)
    assert again.returncode == 0 and "unchanged" in again.stdout
    assert (os.readlink(tls / "current"), _versions(tls)) == before
    assert not [c for c in again.docker_calls if c.startswith("exec ")]


@pytest.mark.parametrize("case", ["mismatched-key", "nginx-t", "reload"])
def test_hook_failure_keeps_the_old_pair_active_byte_for_byte(hook_env, case: str) -> None:
    work, tls, run = hook_env
    a, b, c = _pair(work, "a"), _pair(work, "b"), _pair(work, "c")
    assert run(a).returncode == 0 and run(b).returncode == 0
    state = (os.readlink(tls / "current"), os.readlink(tls / "previous"), _versions(tls),
             _bytes(tls / "current"), _bytes(tls / "previous"))
    if case == "mismatched-key":
        bad = work / "bad"
        bad.mkdir()
        (bad / "fullchain.pem").write_bytes((c / "fullchain.pem").read_bytes())
        (bad / "privkey.pem").write_bytes((a / "privkey.pem").read_bytes())
        done = run(bad)
        assert "does not match the certificate" in done.stderr
        assert not [x for x in done.docker_calls if x.startswith("exec ")]  # nothing reached nginx
    else:
        done = run(c, fail="t" if case == "nginx-t" else "reload")
        assert "the previous pair stays active" in done.stderr
        assert "rolled back to" in done.stdout
    assert done.returncode != 0
    assert (os.readlink(tls / "current"), os.readlink(tls / "previous"), _versions(tls),
            _bytes(tls / "current"), _bytes(tls / "previous")) == state
    assert not list(tls.glob(".*.new")) and not list((tls / "versions").glob(".incoming.*"))


def test_hook_first_install_failure_leaves_no_active_pair(hook_env) -> None:
    work, tls, run = hook_env
    done = run(_pair(work, "a"), fail="t")
    assert done.returncode != 0 and "no previous version; current removed" in done.stdout
    assert not (tls / "current").exists() and not (tls / "current").is_symlink()
    assert _versions(tls) == []


def test_hook_with_the_edge_stopped_switches_without_nginx(hook_env) -> None:
    work, tls, run = hook_env
    a = _pair(work, "a")
    done = run(a, running=False)
    assert done.returncode == 0 and "is not running" in done.stdout
    assert _bytes(tls / "current") == _bytes(a)
    assert not [c for c in done.docker_calls if c.startswith("exec ")]
