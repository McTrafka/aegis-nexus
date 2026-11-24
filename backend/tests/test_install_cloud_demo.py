"""install_cloud_demo.sh against test doubles (backend/tests/fixtures/cloud_install/bin).

Every host interaction goes through a double: docker (containers, images and a model of the
PostgreSQL schema state; `compose config` itself is the real docker CLI), curl, openssl
s_client, ss, getent, df, firewall-cmd, systemctl, sshd and certbot. Git is real, against a
throw-away repository built from this working tree. The real deploy hook runs. Nothing touches
the host: every path is a temporary directory, no ACME service is contacted, no firewall or
systemd state changes.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[2]
INSTALLER = ROOT / "install_cloud_demo.sh"
FAKEBIN = ROOT / "backend" / "tests" / "fixtures" / "cloud_install" / "bin"
HOST = "demo.aegis.test"
IP = "203.0.113.10"
IN_CI = os.environ.get("GITHUB_ACTIONS") == "true" or os.environ.get("CI", "").lower() in {"true", "1"}
EXPECTED_REGISTRY = ("0001,0002,0002-ml-foundation,0003-risk-response,0004,0005,0006,0007,0008,0009,0010,"
                     "0011,0012,0013,0014")
MIGRATION_ORDER = [
    "0001_foundation.up.sql", "0002_simulation.up.sql", "0002_ml_foundation.sql", "0003_risk_response.sql",
    "0004_migration_registry_repair.sql", "0005_external_ml_dataset_foundation.sql",
    "0006_external_dataset_validation_jobs.sql", "0007_dataset_privacy_quality_provenance.sql",
    "0008_external_dataset_approval.sql", "0009_external_training_mapping.sql",
    "0010_external_mapping_continuous_target.sql", "0011_external_dataset_reprofiling.sql",
    "0012_external_training_prep_worker.sql", "0013_security_definer_hardening.sql",
    "0014_security_definer_owner_hardening.sql",
]


def _require(tool: str) -> str:
    path = shutil.which(tool)
    if path is None:
        if IN_CI:
            pytest.fail(f"{tool} is required for the installer tests in CI")
        pytest.skip(f"{tool} is not installed")
    return path


@pytest.fixture(scope="module")
def real_docker() -> str:
    docker = _require("docker")
    if subprocess.run([docker, "compose", "version"], capture_output=True).returncode != 0:
        if IN_CI:
            pytest.fail("docker compose is required for the installer tests in CI")
        pytest.skip("docker compose is not available")
    _require("openssl")
    _require("flock")
    return docker


@pytest.fixture(scope="module")
def release_repo(tmp_path_factory, real_docker) -> tuple[str, str]:
    """A bare repository whose main holds this working tree as one commit."""
    base = tmp_path_factory.mktemp("release")
    src = base / "src"
    files = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z", "-co", "--exclude-standard"],
                           capture_output=True, check=True).stdout.split(b"\0")
    for name in filter(None, (f.decode() for f in files)):
        source = ROOT / name
        if source.is_file() and not source.is_symlink():
            target = src / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
    git = ["git", "-c", "user.name=ci", "-c", "user.email=ci@example.invalid", "-c", "commit.gpgsign=false",
           "-c", "core.hooksPath=/dev/null", "-C", str(src)]
    subprocess.run([*git, "init", "-q", "-b", "main"], check=True)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "release"], check=True)
    sha = subprocess.run([*git, "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    bare = base / "origin.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(src), str(bare)], check=True)
    return f"file://{bare}", sha


class Host:
    """One simulated server: temporary paths, doubles on PATH, helpers to run the installer."""

    def __init__(self, tmp: Path, repo: tuple[str, str], real_docker: str) -> None:
        self.tmp = tmp
        self.project = tmp / "opt" / "aegis-nexus"
        self.state = tmp / "var" / "lib" / "aegis-nexus"
        self.logs = tmp / "var" / "log" / "aegis-nexus"
        self.systemd = tmp / "etc" / "systemd" / "system"
        self.sshd = tmp / "etc" / "ssh" / "sshd_config.d"
        self.letsencrypt = tmp / "etc" / "letsencrypt"
        self.home = tmp / "home" / "operator"
        self.fake = tmp / "fake-state"
        (tmp / "var" / "lib" / "docker").mkdir(parents=True)
        (tmp / "run" / "lock").mkdir(parents=True)
        (tmp / "etc").mkdir(parents=True, exist_ok=True)
        (tmp / "etc" / "os-release").write_text('NAME="Rocky Linux"\nID="rocky"\nVERSION_ID="9.5"\n')
        self.fake.mkdir()
        self.url, self.sha = repo
        owner = f"{os.getuid()}:{os.getgid()}"
        self.env = {
            "PATH": f"{FAKEBIN}{os.pathsep}{os.environ.get('PATH', '/usr/bin:/bin')}",
            "HOME": str(self.home), "LANG": "C.UTF-8",
            "AEGIS_INSTALL_TEST_MODE": "1", "AEGIS_TEST_OWNER": owner,
            "AEGIS_EDGE_UID": str(os.getuid()), "AEGIS_EDGE_GID": str(os.getgid()),
            "AEGIS_RELEASE_COMMIT": self.sha, "AEGIS_PUBLIC_HOSTNAME": HOST, "AEGIS_EXPECTED_PUBLIC_IP": IP,
            "AEGIS_REPO_URL": self.url,
            "AEGIS_PROJECT_DIR": str(self.project), "AEGIS_STATE_DIR": str(self.state),
            "AEGIS_LOG_DIR": str(self.logs), "AEGIS_LOCK_FILE": str(tmp / "run" / "lock" / "aegis.lock"),
            "AEGIS_SYSTEMD_DIR": str(self.systemd), "AEGIS_SSHD_DROPIN_DIR": str(self.sshd),
            "AEGIS_OS_RELEASE": str(tmp / "etc" / "os-release"), "AEGIS_LETSENCRYPT_DIR": str(self.letsencrypt),
            "AEGIS_DOCKER_DATA_DIR": str(tmp / "var" / "lib" / "docker"),
            "FAKE_STATE": str(self.fake), "FAKE_PROJECT_DIR": str(self.project), "FAKE_HOME": str(self.home),
            "FAKE_SERVED_CERT": str(self.state / "edge-tls" / "current" / "fullchain.pem"),
            "REAL_DOCKER": real_docker,
        }

    def run(self, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        merged = {**self.env, **env}
        done = subprocess.run(["bash", str(INSTALLER), *args], capture_output=True, text=True, env=merged,
                              cwd=self.tmp, timeout=300)
        done.output = done.stdout + done.stderr  # type: ignore[attr-defined]
        return done

    def fake_state(self) -> dict:
        path = self.fake / "state.json"
        return json.loads(path.read_text()) if path.exists() else {}

    def calls(self, prefix: str = "") -> list[str]:
        path = self.fake / "calls.log"
        lines = path.read_text().splitlines() if path.exists() else []
        return [line for line in lines if line.startswith(prefix)]

    def secret(self, name: str) -> bytes:
        return (self.project / "secrets" / name).read_bytes()

    def secrets(self) -> dict[str, bytes]:
        return {name: self.secret(name) for name in ("postgres_admin_password", "app_db_password", "ml_fingerprint_key")}

    def snapshot(self) -> dict[str, tuple]:
        """Every file and directory under the simulated host except the doubles' own state."""
        result = {}
        for path in sorted(self.tmp.rglob("*")):
            if self.fake in path.parents or path == self.fake:
                continue
            st = path.lstat()
            digest = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() and not path.is_symlink() else ""
            result[str(path.relative_to(self.tmp))] = (stat.S_IMODE(st.st_mode), st.st_size, st.st_mtime_ns, digest)
        return result

    def logs_text(self) -> str:
        return "\n".join(p.read_text(errors="replace") for p in self.logs.rglob("*") if p.is_file())

    def mutating_docker_calls(self) -> list[str]:
        read_only = ("docker info", "docker compose version", "docker container inspect", "docker image inspect",
                     "docker inspect")
        return [c for c in self.calls("docker") if not c.startswith(read_only) and " config " not in f" {c} "]

    def install(self, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        done = self.run(*args, **env)
        assert done.returncode == 0, done.output[-4000:]
        return done


@pytest.fixture()
def host(tmp_path: Path, release_repo, real_docker) -> Host:
    return Host(tmp_path, release_repo, real_docker)


def _assert_no_secret_in(text: str, h: Host) -> None:
    for name, value in h.secrets().items():
        assert value.strip().decode() not in text, name
    assert "PRIVATE KEY" not in text


# ------------------------------------------------------------------------- parameters


@pytest.mark.parametrize(("variable", "value", "message"), [
    ("AEGIS_RELEASE_COMMIT", "3377018a", "full 40-character"),
    ("AEGIS_RELEASE_COMMIT", "3377018AD38F82D707A207EBF3E49000F76BFBC2", "full 40-character"),
    ("AEGIS_RELEASE_COMMIT", "$(touch /tmp/pwned)" + "0" * 22, "full 40-character"),
    ("AEGIS_PUBLIC_HOSTNAME", "demo.example.org;id", "fully qualified"),
    ("AEGIS_PUBLIC_HOSTNAME", "$(id).example.org", "fully qualified"),
    ("AEGIS_PUBLIC_HOSTNAME", "Demo.Example.org", "fully qualified"),
    ("AEGIS_PUBLIC_HOSTNAME", "localhost", "fully qualified"),
    ("AEGIS_PUBLIC_HOSTNAME", "demo.example.org\nAEGIS_EDGE_MODE=https", "fully qualified"),
    ("AEGIS_EXPECTED_PUBLIC_IP", "203.0.113.300", "IPv4"),
    ("AEGIS_EXPECTED_PUBLIC_IP", "203.0.113.10 ", "IPv4"),
    ("AEGIS_REPO_URL", "https://github.com/x/y.git;id", "https:// URL"),
    ("AEGIS_REPO_URL", "https://github.com/../../etc", "https:// URL"),
    ("AEGIS_REPO_URL", "ssh://git@github.com/x/y.git", "https:// URL"),
    ("AEGIS_PROJECT_DIR", "/tmp/../etc", "plain absolute path"),
    ("AEGIS_STATE_DIR", "relative/path", "plain absolute path"),
    ("AEGIS_LOG_DIR", "/var/log/$(id)", "plain absolute path"),
])
def test_unsafe_parameters_are_refused_before_anything_happens(host: Host, variable: str, value: str, message: str) -> None:
    before = host.snapshot()
    done = host.run("--preflight", **{variable: value})
    assert done.returncode != 0 and message in done.output
    assert host.snapshot() == before and host.calls() == []


@pytest.mark.parametrize("email", ["ops@example.org;id", "ops@example.org -d evil.org", "$(id)@example.org", "ops"])
def test_unsafe_acme_email_is_refused(host: Host, email: str) -> None:
    done = host.run("--dry-run", "--issue-certificate", AEGIS_ACME_EMAIL=email)
    assert done.returncode != 0 and "AEGIS_ACME_EMAIL" in done.output
    assert host.calls() == []


def test_production_paths_are_required_outside_test_mode(host: Host) -> None:
    done = host.run("--preflight", AEGIS_INSTALL_TEST_MODE="0")
    assert done.returncode != 0 and "fixed by the compose files" in done.output


def test_ci_never_requests_a_production_certificate(host: Host) -> None:
    done = host.run("--dry-run", "--issue-certificate", AEGIS_ACME_EMAIL="ops@example.org",
                    AEGIS_CERTBOT="/usr/bin/true", GITHUB_ACTIONS="true")
    assert done.returncode != 0 and "refusing to request a production certificate from CI" in done.output


# ------------------------------------------------------------------------- read-only modes


def test_preflight_passes_and_changes_nothing(host: Host) -> None:
    before = host.snapshot()
    done = host.run("--preflight")
    assert done.returncode == 0, done.output
    assert "PREFLIGHT: all checks passed (nothing was changed)" in done.output
    assert "installation state: fresh" in done.output
    assert host.snapshot() == before
    assert host.mutating_docker_calls() == []
    assert not [c for c in host.calls("firewall-cmd") if "--add" in c or "--remove" in c or "--reload" in c]
    assert host.calls("systemctl") == [] and host.calls("certbot") == []


@pytest.mark.parametrize(("env", "failed"), [
    ({"FAKE_SELINUX": "Permissive"}, "SELinux Enforcing"),
    ({"FAKE_FAIL": "docker-no-selinux"}, "Docker runs with SELinux support"),
    ({"FAKE_COMPOSE_VERSION": "2.23.3"}, "Docker Compose >= 2.24.0"),
    ({"FAKE_DNS": "198.51.100.7"}, "DNS: demo.aegis.test resolves only to 203.0.113.10"),
    ({"FAKE_DNS": "203.0.113.10 198.51.100.7"}, "DNS: demo.aegis.test resolves only to 203.0.113.10"),
    ({"FAKE_PORT80_BUSY": "1"}, "ports 80/443 free"),
    ({"FAKE_FREE_KB": "1048576"}, "free space"),
    ({"FAKE_NTP": "no"}, "clock synchronised"),
    ({"FAKE_ARCH": "aarch64"}, "architecture x86_64"),
    ({"FAKE_NOT_ROOT": "1"}, "running as root"),
    ({"FAKE_FAIL": "unreachable:acme-v02.api.letsencrypt.org"}, "acme-v02.api.letsencrypt.org"),
    ({"FAKE_FAIL": "firewalld-down"}, "firewalld running"),
])
def test_preflight_reports_each_problem_and_still_changes_nothing(host: Host, env: dict, failed: str) -> None:
    before = host.snapshot()
    done = host.run("--preflight", **env)
    assert done.returncode == 1
    assert re.search(r"FAIL: .*" + re.escape(failed), done.output), done.output
    assert host.snapshot() == before and host.mutating_docker_calls() == []


def test_preflight_rejects_a_non_rocky_host(host: Host) -> None:
    (host.tmp / "etc" / "os-release").write_text('ID="ubuntu"\nVERSION_ID="24.04"\n')
    done = host.run("--preflight")
    assert done.returncode == 1 and "FAIL: Rocky Linux 9" in done.output


def test_os_release_is_parsed_not_executed(host: Host) -> None:
    marker = host.tmp / "executed"
    (host.tmp / "etc" / "os-release").write_text(f'ID="rocky"\nVERSION_ID="9.5"\n$(touch {marker})\n`touch {marker}`\n')
    host.run("--preflight")
    assert not marker.exists()


def test_dry_run_prints_the_exact_plan_and_changes_nothing(host: Host) -> None:
    before = host.snapshot()
    done = host.run("--dry-run", "--issue-certificate", "--acme-staging", AEGIS_ACME_EMAIL="ops@example.org")
    assert done.returncode == 0, done.output
    out = done.output
    assert f"release: {host.sha}" in out
    for image in ("postgres:17-alpine", "aegis-nexus-api:0.16.2-working", "aegis-nexus-frontend:0.9.0-working",
                  "nginxinc/nginx-unprivileged:1.27.5-alpine@sha256:65e3e85d"):
        assert image in out
    order = [m for m in re.findall(r"plan: migration (\S+)", out)]
    assert [Path(m).name for m in order] == MIGRATION_ORDER
    assert f"expect schema_migrations = {EXPECTED_REGISTRY}" in out
    assert "--staging" in out and "<AEGIS_ACME_EMAIL>" in out and "ops@example.org" not in out
    assert "compose.worker.yaml" in out and "never" in out
    assert "DRY-RUN: plan complete (nothing was changed)" in out
    assert host.snapshot() == before
    assert host.mutating_docker_calls() == [] and host.calls("certbot") == [] and host.calls("systemctl") == []
    assert not (host.project / "secrets").exists() and not host.project.exists()


# ------------------------------------------------------------------------- full install


def test_fresh_install_without_certificate_stops_in_bootstrap(host: Host) -> None:
    done = host.install()
    out = done.output
    assert "install kind: fresh" in out
    assert "INSTALL COMPLETE (edge in bootstrap mode; certificate pending" in out
    st = host.fake_state()
    assert st["applied"] == MIGRATION_ORDER
    assert ",".join(st["registry"]) == EXPECTED_REGISTRY
    assert st["roles"] == ["aegis_app"]
    assert {n: c["running"] for n, c in st["containers"].items()} == {
        "aegis-postgres": True, "aegis-api": True, "aegis-frontend": True, "aegis-edge": True}
    assert "aegis-ml-worker" not in st["containers"] and "aegis-ollama" not in st["containers"]
    # secrets: generated once, hex, strict modes
    for name, mode in (("postgres_admin_password", 0o600), ("app_db_password", 0o400), ("ml_fingerprint_key", 0o400)):
        path = host.project / "secrets" / name
        assert re.fullmatch(rb"[0-9a-f]{64}\n", path.read_bytes()), name
        assert stat.S_IMODE(path.stat().st_mode) == mode, name
    assert stat.S_IMODE((host.project / "secrets").stat().st_mode) == 0o700
    env = (host.project / ".env").read_text()
    assert stat.S_IMODE((host.project / ".env").stat().st_mode) == 0o600
    for line in ("AEGIS_EDGE_MODE=bootstrap", "AEGIS_EDGE_HSTS_MAX_AGE=0", "AEGIS_ML_WORKER_ENABLED=false",
                 "AEGIS_LLM_DRAFT_ENABLED=false", f"AEGIS_PUBLIC_HOSTNAME={HOST}"):
        assert line in env.splitlines()
    # checkout: detached at the release
    head = subprocess.run(["git", "-C", str(host.project), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    assert head == host.sha
    # only the cloud stack, never the worker or LLM overlays
    compose_calls = host.calls("docker compose")
    assert compose_calls and all("compose.cloud.yaml" in c for c in compose_calls if " -f " in c)
    assert not any("compose.worker.yaml" in c or "compose.llm.yaml" in c for c in host.calls())
    # no certificate request without --issue-certificate
    assert host.calls("certbot") == []
    # systemd and firewall
    assert (host.systemd / "aegis-certbot-renew.timer").read_bytes() == (ROOT / "deploy/cloud/systemd/aegis-certbot-renew.timer").read_bytes()
    assert st["units"]["enabled"] == ["aegis-certbot-renew.timer"]
    assert sorted(st["firewall"]["services"]) == ["http", "https", "ssh"] and st["firewall"]["ports"] == []
    # evidence and logs: 0600 files in a 0700 directory, without secrets
    log_dirs = list(host.logs.glob("cloud-install-*"))
    assert len(log_dirs) == 1 and stat.S_IMODE(log_dirs[0].stat().st_mode) == 0o700
    for f in log_dirs[0].iterdir():
        assert stat.S_IMODE(f.stat().st_mode) == 0o600, f
    assert (log_dirs[0] / "summary.txt").exists()
    _assert_no_secret_in(host.logs_text() + out, host)
    assert "VERIFY: all checks passed" in out
    assert "bootstrap_admin" in out


def test_certificate_then_https_with_hsts_off(host: Host) -> None:
    host.install()
    done = host.install("--issue-certificate", "--acme-staging", AEGIS_ACME_EMAIL="ops@example.org")
    certbot = host.calls("certbot")
    assert len(certbot) == 1
    for part in ("certonly --webroot", f"-d {HOST}", "--cert-name aegis-cloud-demo", "--non-interactive",
                 "--agree-tos", "-m ops@example.org", "--staging", "deploy/cloud/certbot/deploy-hook.sh"):
        assert part in certbot[0]
    env = (host.project / ".env").read_text().splitlines()
    assert "AEGIS_EDGE_MODE=https" in env and "AEGIS_EDGE_HSTS_MAX_AGE=0" in env
    current = host.state / "edge-tls" / "current"
    assert current.is_symlink() and (current / "privkey.pem").exists()
    for check in ("edge https / = 200", "edge /api/docs = 404", "edge /api/openapi.json = 404", "http -> https redirect",
                  "HSTS as configured (max-age 0; 0 = no header)", "TLS 1.1 refused",
                  "served certificate = edge-tls/current/fullchain.pem"):
        assert f"ok: {check}" in done.output, check
    assert "INSTALL COMPLETE" in done.output and "certificate pending" not in done.output
    _assert_no_secret_in(host.logs_text() + done.output, host)


def test_staging_certificate_is_replaced_by_a_production_one(host: Host) -> None:
    host.install()
    host.install("--issue-certificate", "--acme-staging", AEGIS_ACME_EMAIL="ops@example.org")
    staging = (host.state / "edge-tls" / "current").resolve()
    # staging again: a valid certificate is kept
    again = host.install("--issue-certificate", "--acme-staging", AEGIS_ACME_EMAIL="ops@example.org")
    assert "not requested again" in again.output and len(host.calls("certbot")) == 1
    # production: the staging certificate is replaced, with --force-renewal and without --staging
    done = host.install("--issue-certificate", AEGIS_ACME_EMAIL="ops@example.org")
    assert "comes from the Let's Encrypt STAGING service" in done.output
    last = host.calls("certbot")[-1]
    assert "--force-renewal" in last and "--staging" not in last
    current = (host.state / "edge-tls" / "current").resolve()
    assert current != staging and (host.state / "edge-tls" / "previous").resolve() == staging
    issuer = subprocess.run(["openssl", "x509", "-noout", "-issuer", "-in", str(current / "fullchain.pem")],
                            capture_output=True, text=True).stdout
    assert "STAGING" not in issuer
    # and a further production run keeps it
    assert "not requested again" in host.install("--issue-certificate", AEGIS_ACME_EMAIL="ops@example.org").output


def test_rerun_on_a_correct_installation_changes_nothing(host: Host) -> None:
    host.install()
    host.install("--issue-certificate", AEGIS_ACME_EMAIL="ops@example.org", AEGIS_CERTBOT=str(FAKEBIN / "certbot"))
    secrets, env = host.secrets(), (host.project / ".env").read_bytes()
    units = {p.name: p.read_bytes() for p in host.systemd.iterdir()}
    pair = (host.state / "edge-tls" / "current").resolve()
    events_before = len(host.fake_state()["events"])
    applied_before = list(host.fake_state()["applied"])
    calls_before = len(host.calls())

    done = host.install("--issue-certificate", AEGIS_ACME_EMAIL="ops@example.org")
    assert "install kind: installed" in done.output
    assert host.secrets() == secrets and (host.project / ".env").read_bytes() == env
    assert {p.name: p.read_bytes() for p in host.systemd.iterdir()} == units
    assert (host.state / "edge-tls" / "current").resolve() == pair
    st = host.fake_state()
    assert st["applied"] == applied_before                       # no migration ran again
    new_events = st["events"][events_before:]
    assert not [e for e in new_events if e.startswith(("build", "create-role", "certbot", "daemon-reload",
                                                       "enable", "firewall", "up edge recreate"))], new_events
    new_calls = host.calls()[calls_before:]
    assert not [c for c in new_calls if c.startswith("certbot")]
    assert "the active certificate is valid for more than 30 days (not requested again)" in done.output


def test_resume_after_a_failed_migration(host: Host) -> None:
    failed = host.run(FAKE_FAIL="migration:0007")
    assert failed.returncode != 0
    assert "INSTALL FAILED at step [MIGRATIONS 0001-0014]" in failed.output
    assert "migration 0007_dataset_privacy_quality_provenance.sql failed" in failed.output
    st = host.fake_state()
    assert st["applied"] == MIGRATION_ORDER[:7]
    # containers this run started were stopped; data and secrets stay
    assert st["containers"]["aegis-postgres"]["running"] is False
    secrets = host.secrets()
    _assert_no_secret_in(host.logs_text() + failed.output, host)

    done = host.install()
    assert "install kind: resume" in done.output
    st = host.fake_state()
    assert st["applied"] == MIGRATION_ORDER                      # 0007..0014 applied once, in order
    assert "applied now: 8, already applied: 7" in done.output
    assert host.secrets() == secrets


@pytest.mark.parametrize(("fail", "step", "message"), [
    ("up:postgres", "POSTGRESQL", ""),
    ("unhealthy:aegis-postgres", "POSTGRESQL", "aegis-postgres is not healthy"),
    ("role", "ROLE aegis_app", ""),
    ("migration:0001", "MIGRATIONS 0001-0014", "migration 0001_foundation/0001_foundation.up.sql failed"),
    ("security", "MIGRATIONS 0001-0014", "v14_6b1 security checks failed"),
    ("build", "API AND FRONTEND", "image build failed"),
    ("unhealthy:aegis-api", "API AND FRONTEND", "aegis-api is not healthy"),
    ("up:edge", "EDGE", ""),
    ("daemon-reload", "CERTBOT RENEWAL TIMER", "daemon-reload failed"),
    ("enable", "CERTBOT RENEWAL TIMER", "enable --now"),
    ("firewall", "FIREWALL", "firewall-cmd"),
    ("config", "COMPOSE CONFIG", "only edge may publish ports"),
    ("config-ports", "COMPOSE CONFIG", "only edge may publish ports"),
    ("openapi", "start", "post-install verification failed"),
    ("cookie-insecure", "start", "post-install verification failed"),
])
def test_each_failure_stops_with_a_diagnostic_log_and_keeps_data(host: Host, fail: str, step: str, message: str) -> None:
    done = host.run(FAKE_FAIL=fail)
    assert done.returncode != 0
    if step != "start":
        assert f"INSTALL FAILED at step [{step}]" in done.output, done.output[-3000:]
    assert message in done.output
    assert "diagnostic log:" in done.output
    if (host.project / "secrets" / "app_db_password").exists():
        _assert_no_secret_in(host.logs_text() + done.output, host)
    # the failed run leaves nothing running that it started
    assert not any(c["running"] for c in host.fake_state().get("containers", {}).values())


def test_git_failure_stops_before_anything_else(host: Host) -> None:
    done = host.run(AEGIS_REPO_URL=f"file://{host.tmp}/missing.git")
    assert done.returncode != 0 and "INSTALL FAILED at step [CHECKOUT]" in done.output and "git clone failed" in done.output
    assert host.mutating_docker_calls() == []


def test_commit_outside_origin_main_is_refused(host: Host) -> None:
    done = host.run(AEGIS_RELEASE_COMMIT="0" * 40)
    assert done.returncode != 0 and "is not in" in done.output
    assert host.mutating_docker_calls() == []


@pytest.mark.parametrize(("fail", "message"), [
    ("certbot", "certbot failed; the edge stays in bootstrap mode"),
    ("nginx-t", "certbot failed; the edge stays in bootstrap mode"),
    ("nginx-reload", "certbot failed; the edge stays in bootstrap mode"),
])
def test_certificate_failures_keep_the_edge_in_bootstrap(host: Host, fail: str, message: str) -> None:
    host.install()
    done = host.run("--issue-certificate", AEGIS_ACME_EMAIL="ops@example.org", FAKE_FAIL=fail)
    assert done.returncode != 0 and message in done.output
    assert "AEGIS_EDGE_MODE=bootstrap" in (host.project / ".env").read_text().splitlines()
    assert not (host.state / "edge-tls" / "current").exists()
    # the stack that was already running before this run keeps running
    assert host.fake_state()["containers"]["aegis-edge"]["running"] is True


# ------------------------------------------------------------------------- drift is never "fixed"


def test_env_drift_stops(host: Host) -> None:
    host.install()
    env = host.project / ".env"
    env.write_text(env.read_text().replace("AEGIS_ML_WORKER_ENABLED=false", "AEGIS_ML_WORKER_ENABLED=true"))
    done = host.run()
    assert done.returncode != 0 and ".env: AEGIS_ML_WORKER_ENABLED is 'true', expected 'false'" in done.output
    assert "AEGIS_ML_WORKER_ENABLED=true" in env.read_text()  # not silently changed


def test_unit_drift_stops(host: Host) -> None:
    host.install()
    unit = host.systemd / "aegis-certbot-renew.service"
    unit.write_text(unit.read_text() + "\nExecStartPost=/bin/true\n")
    done = host.run()
    assert done.returncode != 0 and "differs from the release unit (not overwritten)" in done.output
    assert "ExecStartPost=/bin/true" in unit.read_text()


def test_firewall_drift_on_an_installed_host_stops(host: Host) -> None:
    host.install()
    state = host.fake_state()
    state["firewall"]["services"].append("cockpit")
    (host.fake / "state.json").write_text(json.dumps(state))
    done = host.run()
    assert done.returncode != 0 and "firewall drift in zone public (extra: cockpit" in done.output
    assert "cockpit" in host.fake_state()["firewall"]["services"]


def test_firewall_rich_rules_are_never_touched(host: Host) -> None:
    rule = 'rule family="ipv4" source address="198.51.100.0/24" accept'
    (host.fake / "state.json").write_text(json.dumps({"firewall": {"services": ["ssh"], "ports": [], "rich": [rule]}}))
    done = host.run("--preflight")
    assert done.returncode == 1 and "FAIL: firewalld: no rich rules" in done.output
    assert host.fake_state()["firewall"]["rich"] == [rule]


def test_unknown_migration_in_the_registry_stops(host: Host) -> None:
    host.install()
    state = host.fake_state()
    state["registry"].append("0015")
    (host.fake / "state.json").write_text(json.dumps(state))
    done = host.run()
    assert done.returncode != 0 and "unknown migration in the registry: 0015" in done.output


def test_checkout_drift_is_a_conflict(host: Host) -> None:
    host.install()
    (host.project / "README.md").write_text("changed\n")
    done = host.run("--preflight")
    assert done.returncode == 1 and "conflict: " in done.output and "has local changes" in done.output


def test_missing_secret_with_an_existing_database_is_not_regenerated(host: Host) -> None:
    host.install()
    (host.state / "postgres" / "data" / "PG_VERSION").write_text("17\n")  # the database exists
    (host.project / "secrets" / "app_db_password").unlink()
    done = host.run()
    assert done.returncode != 0 and "restore the file instead of generating a new one" in done.output
    assert not (host.project / "secrets" / "app_db_password").exists()


def test_secret_with_wrong_mode_is_kept_and_stops(host: Host) -> None:
    host.install()
    path = host.project / "secrets" / "postgres_admin_password"
    value = path.read_bytes()
    path.chmod(0o644)
    done = host.run()
    assert done.returncode != 0 and "secrets/postgres_admin_password has owner/mode" in done.output
    assert path.read_bytes() == value


def test_existing_data_without_a_checkout_is_a_conflict(host: Host) -> None:
    (host.state / "postgres" / "data").mkdir(parents=True)
    (host.state / "postgres" / "data" / "PG_VERSION").write_text("17\n")
    done = host.run("--preflight")
    assert done.returncode == 1 and "conflict: " in done.output and "has data but" in done.output


def test_parallel_runs_are_locked_out(host: Host) -> None:
    lock = Path(host.env["AEGIS_LOCK_FILE"])
    with lock.open("w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        done = host.run()
    assert done.returncode != 0 and "holds" in done.output
    assert host.mutating_docker_calls() == []


# ------------------------------------------------------------------------- ssh hardening


def test_ssh_hardening_requires_an_authorized_key(host: Host) -> None:
    host.install()
    done = host.run("--harden-ssh")
    assert done.returncode != 0 and "has no ~/.ssh/authorized_keys" in done.output
    assert not (host.sshd / "01-aegis-cloud-demo.conf").exists()


def test_ssh_hardening_reloads_never_restarts(host: Host) -> None:
    (host.home / ".ssh").mkdir(parents=True)
    (host.home / ".ssh" / "authorized_keys").write_text("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAItest operator\n")
    host.install("--harden-ssh")
    dropin = host.sshd / "01-aegis-cloud-demo.conf"
    assert dropin.read_bytes() == (ROOT / "deploy/cloud/ssh/01-aegis-cloud-demo.conf").read_bytes()
    assert stat.S_IMODE(dropin.stat().st_mode) == 0o600
    assert "systemctl reload sshd" in host.calls("systemctl")
    assert not [c for c in host.calls("systemctl") if "restart" in c]


def test_ssh_hardening_rolls_back_a_rejected_dropin(host: Host) -> None:
    (host.home / ".ssh").mkdir(parents=True)
    (host.home / ".ssh" / "authorized_keys").write_text("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAItest operator\n")
    done = host.run("--harden-ssh", FAKE_FAIL="sshd-t")
    assert done.returncode != 0 and "it was removed again, sshd is unchanged" in done.output
    assert not (host.sshd / "01-aegis-cloud-demo.conf").exists()
    assert "systemctl reload sshd" not in host.calls("systemctl")


# ------------------------------------------------------------------------- static properties


def test_installer_is_strict_and_never_removes_trees() -> None:
    text = INSTALLER.read_text(encoding="utf-8")
    assert "set -Eeuo pipefail" in text and "umask 077" in text
    assert not re.search(r"\brm -[a-zA-Z]*r", text), "no recursive removal in the installer"
    assert "set -x" not in text
    # secrets: generated into files, never on a command line
    assert 'openssl rand -hex 32 > "$tmp"' in text
    assert "PGPASSWORD" not in text and "-e AEGIS" not in text
    # sourcing /etc/os-release would execute it
    assert not re.search(r"^\s*(\.|source)\s", text, re.M)


def test_installer_pins_the_release_migrations() -> None:
    text = INSTALLER.read_text(encoding="utf-8")
    pins = re.findall(r'"([^"|]+\.sql)\|([vt]:[\w-]+)\|([0-9a-f]{64})"', text)
    assert [Path(f).name for f, _, _ in pins] == MIGRATION_ORDER
    for file, _, digest in pins:
        assert hashlib.sha256((ROOT / "migrations" / file).read_bytes()).hexdigest() == digest, file
    assert f'readonly EXPECTED_REGISTRY="{EXPECTED_REGISTRY}"' in text


def test_systemd_units() -> None:
    service = (ROOT / "deploy/cloud/systemd/aegis-certbot-renew.service").read_text()
    timer = (ROOT / "deploy/cloud/systemd/aegis-certbot-renew.timer").read_text()
    assert "Type=oneshot" in service
    assert "ExecStart=/usr/bin/certbot renew --quiet --no-random-sleep-on-renew --cert-name aegis-cloud-demo" in service
    assert "NoNewPrivileges=true" in service and "PrivateTmp=true" in service
    assert "OnCalendar=*-*-* 03,15:17:00" in timer and "Persistent=true" in timer
    assert "Unit=aegis-certbot-renew.service" in timer and "WantedBy=timers.target" in timer


def test_ssh_dropin_wins_and_keeps_keys() -> None:
    text = (ROOT / "deploy/cloud/ssh/01-aegis-cloud-demo.conf").read_text()
    directives = {line.split()[0]: line.split()[1] for line in text.splitlines() if line and not line.startswith("#")}
    assert directives == {"PasswordAuthentication": "no", "KbdInteractiveAuthentication": "no",
                          "PermitRootLogin": "prohibit-password", "PermitEmptyPasswords": "no"}


def test_shellcheck_installer() -> None:
    shellcheck = shutil.which("shellcheck")
    if shellcheck is None:
        if IN_CI:
            pytest.fail("shellcheck is required in CI")
        pytest.skip("shellcheck is not installed")
    done = subprocess.run([shellcheck, str(INSTALLER)], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout


def test_ci_end_to_end_check_is_confined_to_an_ephemeral_runner() -> None:
    text = (ROOT / "deploy" / "cloud" / "ci" / "install-check.sh").read_text(encoding="utf-8")
    assert '[[ "${GITHUB_ACTIONS:-}" == true ]] || { echo "refusing:' in text
    assert 'for path in /opt/aegis-nexus /var/lib/aegis-nexus; do' in text and "already exists" in text
    removals = re.findall(r"rm -[a-z]*r[a-z]*\b[^\n]*", text)
    assert removals == ['rm -rf -- "$WORK"'], removals
    assert '"$(stat -c \'%d:%i\' "$WORK")" == "$WORK_ID"' in text
    # OS-level doubles only: Docker, git, curl and openssl stay real
    linked = re.search(r"for name in ([^;]+); do\n    ln -s", text).group(1).split()
    assert sorted(linked) == sorted(["_fake.py", "getenforce", "timedatectl", "getent", "ss", "df", "firewall-cmd",
                                     "systemctl", "sshd", "certbot"])
    assert "--acme-staging" in text  # and the certbot double never contacts ACME anyway


def test_ci_jobs_run_the_installer_checks() -> None:
    import yaml

    jobs = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))["jobs"]
    steps = "\n".join(step.get("run", "") for step in jobs["cloud-install"]["steps"])
    assert "shellcheck install_cloud_demo.sh" in steps
    assert "sudo --preserve-env=GITHUB_ACTIONS bash deploy/cloud/ci/install-check.sh" in steps
    assert jobs["backend"]["timeout-minutes"] >= 20
