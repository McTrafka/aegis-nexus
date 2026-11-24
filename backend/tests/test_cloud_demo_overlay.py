"""Static checks of the cloud demo overlay (compose.cloud.yaml) and the edge proxy config.

The runtime behaviour (published ports, TLS, redirects, 404 for the API docs, rate limit,
container hardening) is checked by deploy/cloud/ci/edge-check.sh in the CI job
"Cloud demo · edge overlay"; these tests pin the files themselves.
"""

from __future__ import annotations

from pathlib import Path
import re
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
        "/var/lib/aegis-nexus/acme-webroot:/var/www/acme:ro,Z",
        "/var/lib/aegis-nexus/edge-tls:/etc/aegis-edge/tls:ro,Z",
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
    assert "ssl_certificate     /etc/aegis-edge/tls/fullchain.pem;" in conf
    assert "ssl_certificate_key /etc/aegis-edge/tls/privkey.pem;" in conf
    assert "letsencrypt" not in conf
    assert "proxy_set_header X-Forwarded-Proto https;" in conf
    assert "set $aegis_frontend http://frontend:8080;" in conf
    assert "api:8000" not in conf  # the edge never talks to the API directly


def test_hsts_comes_from_env_without_subdomains_or_preload() -> None:
    conf = template("https")
    hsts = [line.strip() for line in conf.splitlines() if "add_header Strict-Transport-Security" in line]
    # exactly one header, max-age from .env only: no includeSubDomains, no preload
    assert hsts == ['add_header Strict-Transport-Security "max-age=${AEGIS_EDGE_HSTS_MAX_AGE}" always;']
    assert "Strict-Transport-Security" not in template("bootstrap")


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


def test_deploy_hook_copies_the_key_for_the_edge_user_only() -> None:
    text = HOOK.read_text(encoding="utf-8")
    assert 'EDGE_UID="${AEGIS_EDGE_UID:-101}"' in text
    assert 'install -m 0400 -o "$EDGE_UID" -g "$EDGE_GID" "$lineage/privkey.pem"' in text
    assert 'install -d -m 0700 -o "$EDGE_UID" -g "$EDGE_GID" "$DEST"' in text
    assert "does not match the certificate" in text
    assert 'nginx -t -q || fail' in text  # reload only after a successful config test
    assert not re.search(r"\b(cat|head|tail|less|echo)\b[^\n]*privkey", text)  # never prints the key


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
