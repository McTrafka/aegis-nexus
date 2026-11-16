"""V14.6b Stage 2C, C0.4: scripts/v14_6b_worker_activate.sh.

The script runs for real against a fake project directory, with test doubles for
docker (a stateful fake of the database, the API and the worker container),
selinuxenabled, chown, chcon and stat (tests/fixtures/v14_6b_stubs). Nothing
reaches Docker, PostgreSQL or the network. The doubles record events, so the tests
check the order of the deactivation steps, that queued jobs cannot be taken by a
draining worker, and that secrets never appear in output or on a command line.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "v14_6b_worker_activate.sh"
STUBS = Path(__file__).resolve().parent / "fixtures" / "v14_6b_stubs"
KEY_ID_RE = re.compile(r"AEGIS_ML_SPLIT_KEY_ID=([0-9a-f]{64})")

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="bash is not installed")


def rendered_worker_config() -> dict | None:
    """The real `docker compose config` of api + worker (no daemon needed), or None."""
    docker = shutil.which("docker")
    if docker is None:
        return None
    import tempfile

    with tempfile.TemporaryDirectory() as work:
        work_path = Path(work)
        for name in ("compose.yaml", "compose.backend.yaml", "compose.worker.yaml"):
            shutil.copy(ROOT / name, work_path / name)
        (work_path / "secrets").mkdir()
        for secret in ("postgres_admin_password", "app_db_password", "ml_fingerprint_key", "worker_db_password",
                       "ml_split_key"):
            (work_path / "secrets" / secret).write_text("x", encoding="utf-8")
        (work_path / ".env").write_text("POSTGRES_DB=a\nPOSTGRES_USER=b\n", encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if not k.startswith("AEGIS_")}
        done = subprocess.run(
            [docker, "compose", "-f", "compose.yaml", "-f", "compose.backend.yaml", "-f", "compose.worker.yaml",
             "--profile", "worker", "config", "--format", "json"],
            cwd=work_path, capture_output=True, text=True, env=env, check=False)
        return json.loads(done.stdout) if done.returncode == 0 else None


CONFIG = rendered_worker_config()
needs_compose = pytest.mark.skipif(CONFIG is None, reason="docker compose is not available")


@pytest.fixture
def site(tmp_path):
    project = tmp_path / "aegis-nexus"
    scripts = project / "scripts"
    scripts.mkdir(parents=True)
    for name in ("v14_6b_worker_activate.sh", "v14_6b_split_key_id.py", "v14_6b_role_password.py"):
        shutil.copy(ROOT / "scripts" / name, scripts / name)
    (scripts / "aegis_backup.sh").write_text(
        "#!/usr/bin/env bash\necho PASS: database backup\necho DB_BACKUP=/backups/test.dump\n"
        "echo MANIFEST=/backups/test.manifest\n", encoding="utf-8")
    for name in ("compose.yaml", "compose.backend.yaml", "compose.worker.yaml"):
        shutil.copy(ROOT / name, project / name)
    (project / ".env").write_text("POSTGRES_DB=aegis_nexus\nPOSTGRES_USER=aegis_db_owner\n", encoding="utf-8")
    (project / ".env").chmod(0o600)
    secrets_dir = project / "secrets"
    secrets_dir.mkdir()
    (secrets_dir / "app_db_password").write_text("app-" + "a" * 40, encoding="utf-8")
    (secrets_dir / "ml_fingerprint_key").write_text("f" * 64, encoding="utf-8")
    state = {
        "worker_login": False, "worker_sessions": 0, "training_runs": 0, "jobs": [],
        "admins": {"aegisadmin": "33333333-3333-4333-8333-333333333333"},
        "security_options": ["name=seccomp,profile=builtin"], "host_selinux": False,
        "api_enabled": False, "api_ready": False, "api_key_id": "",
        "compose_config": CONFIG or {},
    }
    paths = {"project": project, "script": scripts / "v14_6b_worker_activate.sh", "state": tmp_path / "state.json",
             "log": tmp_path / "calls.jsonl", "backups": tmp_path / "backups", "secrets": secrets_dir}
    paths["state"].write_text(json.dumps(state), encoding="utf-8")
    paths["log"].write_text("", encoding="utf-8")
    return paths


def state_of(site) -> dict:
    return json.loads(site["state"].read_text(encoding="utf-8"))


def update(site, **changes) -> None:
    state = state_of(site)
    state.update(changes)
    site["state"].write_text(json.dumps(state), encoding="utf-8")


def run(site, *args: str, **extra_env: str) -> subprocess.CompletedProcess:
    env = {
        "PATH": f"{STUBS}:{os.environ['PATH']}",
        "HOME": str(site["project"].parent),
        "STUB_STATE": str(site["state"]),
        "STUB_LOG": str(site["log"]),
        "AEGIS_PROJECT_DIR": str(site["project"]),
        "AEGIS_BACKUP_ROOT": str(site["backups"]),
        "AEGIS_ACTIVATE_POLL_SECONDS": "0",
        # An exported flag in the operator's shell must not reach compose.
        "AEGIS_ML_WORKER_ENABLED": "true",
        **extra_env,
    }
    return subprocess.run(["bash", str(site["script"]), *args], capture_output=True, text=True, env=env,
                          check=False, timeout=60)


def env_values(site) -> dict[str, str]:
    lines = (site["project"] / ".env").read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines if "=" in line)


def events(site) -> list:
    return state_of(site).get("events", [])


def calls(site) -> list[dict]:
    return [json.loads(line) for line in site["log"].read_text(encoding="utf-8").splitlines() if line]


def job(status: str, key_id: str = "a" * 64) -> dict:
    return {"status": status, "split_key_id": key_id}


def enabled_site(site, *, jobs: list[dict], worker: str = "running") -> str:
    key = site["secrets"] / "ml_split_key"
    key.write_text("1" * 64, encoding="utf-8")
    key.chmod(0o400)
    password = site["secrets"] / "worker_db_password"
    password.write_text("p" * 44, encoding="utf-8")
    password.chmod(0o400)
    key_id = subprocess.run(["python3", "-I", str(ROOT / "scripts" / "v14_6b_split_key_id.py"), str(key)],
                            capture_output=True, text=True, check=True).stdout.strip()
    with open(site["project"] / ".env", "a", encoding="utf-8") as env:
        env.write(f"AEGIS_ML_WORKER_ENABLED=true\nAEGIS_ML_SPLIT_KEY_ID={key_id}\n")
    update(site, worker_login=True, worker_container=worker, jobs=jobs, api_enabled=True, api_ready=True,
           api_key_id=key_id, security_options=["name=selinux", "name=seccomp"], host_selinux=True)
    return key_id


# --------------------------------------------------------------------- static


def test_script_parses_and_documents_every_mode() -> None:
    assert subprocess.run(["bash", "-n", str(SCRIPT)], capture_output=True, check=False).returncode == 0
    text = SCRIPT.read_text(encoding="utf-8")
    for mode in ("--check", "--prepare", "--rotate-split-key", "--enable", "--start-worker", "--disable",
                 "--keep-queued", "--actor"):
        assert mode in text.split("\n\n", 2)[1] or mode in text[:2000], mode


def test_script_never_exposes_secrets() -> None:
    text = SCRIPT.read_text(encoding="utf-8")
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    for forbidden in ("set -x", 'cat "$PASSWORD_FILE"', 'cat "$SPLIT_KEY_FILE"', "PGPASSWORD", "LOGIN PASSWORD '",
                      "echo \"$PASSWORD", "--password"):
        assert forbidden not in code, forbidden
    # The role password is turned into a SCRAM verifier and piped into psql (never argv).
    assert 'python3 -I "$SCRIPT_DIR/v14_6b_role_password.py" "$PASSWORD_FILE" | db_stdin' in code
    assert "docker exec -i aegis-postgres" in code
    # Plain usernames only, before any SQL is built.
    assert "^[A-Za-z0-9._@-]{1,64}$" in code


def test_role_password_helper_emits_only_a_scram_verifier(tmp_path) -> None:
    import base64
    import hashlib
    import hmac

    secret = tmp_path / "worker_db_password"
    password = base64.b64encode(os.urandom(32))
    secret.write_bytes(password + b"\n")
    done = subprocess.run(["python3", "-I", str(ROOT / "scripts" / "v14_6b_role_password.py"), str(secret)],
                          capture_output=True, check=True)
    statement = done.stdout.decode().strip()
    assert password.decode() not in statement
    match = re.fullmatch(r"/\* q:set_login \*/ ALTER ROLE aegis_worker LOGIN CONNECTION LIMIT 3 PASSWORD "
                         r"'SCRAM-SHA-256\$4096:([A-Za-z0-9+/=]+)\$([A-Za-z0-9+/=]+):([A-Za-z0-9+/=]+)';", statement)
    assert match
    salt, stored, server = (base64.b64decode(group) for group in match.groups())
    salted = hashlib.pbkdf2_hmac("sha256", password, salt, 4096)
    assert stored == hashlib.sha256(hmac.new(salted, b"Client Key", hashlib.sha256).digest()).digest()
    assert server == hmac.new(salted, b"Server Key", hashlib.sha256).digest()
    secret.write_text("short", encoding="utf-8")
    refused = subprocess.run(["python3", "-I", str(ROOT / "scripts" / "v14_6b_role_password.py"), str(secret)],
                             capture_output=True, check=False)
    assert refused.returncode == 1 and b"short" not in refused.stdout + refused.stderr


@pytest.mark.parametrize("args,message", [
    ([], "usage"),
    (["--check", "--disable"], "choose one of"),
    (["--prepare", "--keep-queued"], "--keep-queued belongs to --disable"),
    (["--disable", "--keep-queued", "--actor", "aegisadmin"], "--actor is only needed to cancel"),
    (["--disable", "--actor", "x'; DROP TABLE app_user; --"], "plain username"),
    (["--check", "--job", "not-a-uuid"], "job UUID"),
    (["--enable", "--rotate-split-key"], "--rotate-split-key belongs to --prepare"),
])
def test_argument_validation(site, args, message) -> None:
    done = run(site, *args)
    assert done.returncode != 0
    assert message in done.stderr.lower() or message in done.stderr, done.stderr
    assert not events(site)


# ------------------------------------------------------------------- --disable


def test_disable_requires_an_explicit_choice_for_queued_jobs(site) -> None:
    enabled_site(site, jobs=[job("queued"), job("queued"), job("running")])
    done = run(site, "--disable")
    assert done.returncode != 0
    assert "pass --actor <admin username> to cancel queued jobs, or --keep-queued" in done.stderr
    assert not events(site)  # nothing changed: the flag is still on, the worker still runs
    assert env_values(site)["AEGIS_ML_WORKER_ENABLED"] == "true"


def test_disable_rejects_an_actor_who_is_not_an_active_admin(site) -> None:
    enabled_site(site, jobs=[job("queued")])
    done = run(site, "--disable", "--actor", "analyst1")
    assert done.returncode != 0 and "is not an active Admin" in done.stderr
    assert not events(site)


def test_disable_default_cancels_queued_before_the_drain(site) -> None:
    enabled_site(site, jobs=[job("queued"), job("queued"), job("running")])
    done = run(site, "--disable", "--actor", "aegisadmin")
    assert done.returncode == 0, done.stdout + done.stderr
    names = [event[0] for event in events(site)]
    # Flag off (no new jobs) -> queued cancelled -> SIGTERM drain -> NOLOGIN, in this order.
    assert names.index("api_recreate") < names.index("cancel") < names.index("worker_kill") < names.index("nologin")
    assert ["api_recreate", False] in events(site)
    assert ["cancel", 2] in events(site)
    kill = next(event for event in events(site) if event[0] == "worker_kill")
    assert kill[1] == ["--signal", "TERM", "aegis-ml-worker"]
    assert "restart_no" in names and names.index("restart_no") < names.index("worker_kill")
    final = state_of(site)
    assert [j["status"] for j in final["jobs"]] == ["cancelled", "cancelled", "succeeded"]
    assert final["worker_login"] is False and final["worker_container"] == "exited"
    assert env_values(site)["AEGIS_ML_WORKER_ENABLED"] == "false"
    assert "DISABLED" in done.stdout and "running 0, queued 0" in done.stdout


def test_disable_keep_queued_keeps_the_queue_and_the_worker_claims_nothing(site) -> None:
    enabled_site(site, jobs=[job("queued"), job("running")])
    done = run(site, "--disable", "--keep-queued")
    assert done.returncode == 0, done.stdout + done.stderr
    names = [event[0] for event in events(site)]
    assert "cancel" not in names
    assert names.index("api_recreate") < names.index("worker_kill") < names.index("nologin")
    final = state_of(site)
    assert [j["status"] for j in final["jobs"]] == ["queued", "succeeded"]
    assert final["worker_login"] is False
    assert "1 queued jobs stay queued; the draining worker claims none of them" in done.stdout


@pytest.mark.parametrize("keep", [False, True])
def test_disable_hanging_worker_is_stopped_and_its_job_reaped(site, keep) -> None:
    enabled_site(site, jobs=[job("queued"), job("running")])
    update(site, worker_hangs=True)
    args = ["--disable", "--keep-queued"] if keep else ["--disable", "--actor", "aegisadmin"]
    done = run(site, *args, AEGIS_ACTIVATE_DRAIN_SECONDS="0")
    assert done.returncode == 0, done.stdout + done.stderr
    names = [event[0] for event in events(site)]
    assert "drain timed out; emergency stop" in done.stdout
    assert names.index("worker_kill") < names.index("worker_stop") < names.index("reap") < names.index("nologin")
    final = state_of(site)
    if keep:
        assert [j["status"] for j in final["jobs"]] == ["queued", "queued"]  # reaped job back in the queue
    else:
        assert [j["status"] for j in final["jobs"]] == ["cancelled", "cancelled"]  # cancelled before and after the reap
        assert ["cancel", 1] in events(site) and events(site).count(["cancel", 1]) == 2
    assert final["worker_login"] is False


def test_disable_never_sets_nologin_while_a_job_still_runs(site) -> None:
    enabled_site(site, jobs=[{"status": "running", "split_key_id": "a" * 64, "lease_expired": False}])
    update(site, worker_hangs=True)
    done = run(site, "--disable", "--keep-queued", AEGIS_ACTIVATE_DRAIN_SECONDS="0")
    assert done.returncode != 0 and "still running; aegis_worker stays LOGIN" in done.stderr
    assert "nologin" not in [event[0] for event in events(site)]
    assert env_values(site)["AEGIS_ML_WORKER_ENABLED"] == "false"  # no new jobs in any case


def test_disable_is_idempotent(site) -> None:
    done = run(site, "--disable")
    assert done.returncode == 0, done.stderr
    assert "worker_kill" not in [event[0] for event in events(site)]
    assert state_of(site)["worker_login"] is False


# ------------------------------------------------------------------- --prepare


@needs_compose
def test_prepare_creates_secrets_and_the_key_id_without_printing_them(site) -> None:
    done = run(site, "--prepare")
    assert done.returncode == 0, done.stdout + done.stderr
    key = site["secrets"] / "ml_split_key"
    password = site["secrets"] / "worker_db_password"
    assert oct(key.stat().st_mode & 0o777) == "0o400" and oct(password.stat().st_mode & 0o777) == "0o400"
    assert re.fullmatch(r"[0-9a-f]{64}", key.read_text()) and len(password.read_text()) == 44
    assert key.read_text() != (site["secrets"] / "ml_fingerprint_key").read_text()
    from_file = subprocess.run(["python3", "-I", str(ROOT / "scripts" / "v14_6b_split_key_id.py"), str(key)],
                               capture_output=True, text=True, check=True).stdout.strip()
    values = env_values(site)
    assert values["AEGIS_ML_SPLIT_KEY_ID"] == from_file and values["AEGIS_ML_WORKER_ENABLED"] == "false"
    output = done.stdout + done.stderr
    assert key.read_text() not in output and password.read_text() not in output
    for argv in calls(site):
        assert key.read_text() not in json.dumps(argv) and password.read_text() not in json.dumps(argv)
    assert "trial_run" in [event[0] for event in events(site)]
    assert "PASS: rendered worker isolation" in done.stdout and "C3 PREPARED" in done.stdout
    assert state_of(site)["worker_login"] is False
    # Idempotent: a second run keeps the secrets and the ID.
    again = run(site, "--prepare")
    assert again.returncode == 0 and env_values(site)["AEGIS_ML_SPLIT_KEY_ID"] == from_file


def test_prepare_refuses_with_the_flag_on(site) -> None:
    enabled_site(site, jobs=[])
    done = run(site, "--prepare")
    assert done.returncode != 0 and "runs with the worker off" in done.stderr


@needs_compose
def test_rotation_is_refused_with_active_jobs_and_keeps_the_old_key(site) -> None:
    assert run(site, "--prepare").returncode == 0
    old_id = env_values(site)["AEGIS_ML_SPLIT_KEY_ID"]
    update(site, jobs=[job("queued", old_id)])
    refused = run(site, "--prepare", "--rotate-split-key")
    assert refused.returncode != 0 and "rotation refused: 1 queued/running" in refused.stderr
    assert env_values(site)["AEGIS_ML_SPLIT_KEY_ID"] == old_id
    update(site, jobs=[job("succeeded", old_id)])
    rotated = run(site, "--prepare", "--rotate-split-key")
    assert rotated.returncode == 0, rotated.stderr
    new_id = env_values(site)["AEGIS_ML_SPLIT_KEY_ID"]
    assert new_id != old_id and f"AEGIS_ML_SPLIT_KEY_ID changes: {old_id} -> {new_id}" in rotated.stdout
    kept = list((site["backups"] / "secrets").glob("ml_split_key.*"))
    assert len(kept) == 1 and oct(kept[0].stat().st_mode & 0o777) == "0o400"


# -------------------------------------------------------------------- --enable


@needs_compose
def test_enable_requires_docker_selinux(site) -> None:
    assert run(site, "--prepare").returncode == 0
    update(site, host_selinux=True)
    done = run(site, "--enable")
    assert done.returncode != 0 and "requires C2 (decision D2)" in done.stderr
    assert state_of(site)["worker_login"] is False and env_values(site)["AEGIS_ML_WORKER_ENABLED"] == "false"


@needs_compose
def test_enable_turns_on_the_api_only_with_a_scram_verifier(site) -> None:
    assert run(site, "--prepare").returncode == 0
    update(site, host_selinux=True, security_options=["name=selinux", "name=seccomp"])
    done = run(site, "--enable")
    assert done.returncode == 0, done.stdout + done.stderr
    key_id = env_values(site)["AEGIS_ML_SPLIT_KEY_ID"]
    final = state_of(site)
    assert final["worker_login"] is True
    assert final["api_enabled"] is True and final["api_ready"] is True and final["api_key_id"] == key_id
    assert final.get("worker_container") is None  # the worker is NOT started by --enable
    assert env_values(site)["AEGIS_ML_WORKER_ENABLED"] == "true"
    login = [c for c in calls(site) if "q:set_login" in c.get("stdin", "")]
    assert len(login) == 1 and "SCRAM-SHA-256$4096:" in login[0]["stdin"]
    password = (site["secrets"] / "worker_db_password").read_text()
    assert password not in json.dumps(calls(site)) and password not in done.stdout + done.stderr
    assert "worker NOT started" in done.stdout and "--enable --start-worker" in done.stdout


@needs_compose
def test_enable_failure_restores_the_disabled_state(site) -> None:
    assert run(site, "--prepare").returncode == 0
    update(site, host_selinux=True, security_options=["name=selinux"], api_health_after_recreate="unhealthy")
    done = run(site, "--enable")
    assert done.returncode != 0 and "restoring the disabled state" in done.stderr
    assert state_of(site)["worker_login"] is False
    assert env_values(site)["AEGIS_ML_WORKER_ENABLED"] == "false"


@needs_compose
@pytest.mark.parametrize("label,limits,ok", [
    ("system_u:system_r:container_t:s0:c1,c2", None, True),
    ("", None, False),  # spc_t / unconfined: Docker without SELinux
    ("system_u:system_r:container_t:s0:c1,c2", '1073741824|-1|1000000000|64|true|["ALL"]|{}', False),
])
def test_start_worker_checks_confinement_and_limits(site, label, limits, ok) -> None:
    key_id = enabled_site(site, jobs=[], worker=None)
    update(site, jobs=[job("queued", key_id)], worker_container=None, worker_process_label=label,
           worker_log=f"INFO split key id {key_id}",
           **({"worker_limits": limits} if limits else {}))
    done = run(site, "--enable", "--start-worker")
    assert (done.returncode == 0) is ok, done.stdout + done.stderr
    names = [event[0] for event in events(site)]
    assert "worker_up" in names
    if ok:
        assert "PASS: aegis-ml-worker running" in done.stdout and state_of(site)["worker_container"] == "running"
    else:
        assert "worker_stop" in names and state_of(site)["worker_container"] == "exited"


@needs_compose
def test_start_worker_refuses_jobs_pinned_with_another_key(site) -> None:
    enabled_site(site, jobs=[job("queued", "b" * 64)], worker=None)
    update(site, worker_container=None)
    done = run(site, "--enable", "--start-worker")
    assert done.returncode != 0 and "pinned with another split key ID" in done.stderr
    assert "worker_up" not in [event[0] for event in events(site)]


@needs_compose
def test_start_worker_requires_the_api_to_be_enabled_first(site) -> None:
    assert run(site, "--prepare").returncode == 0
    update(site, host_selinux=True, security_options=["name=selinux"])
    done = run(site, "--enable", "--start-worker")
    assert done.returncode != 0 and "run --enable first" in done.stderr
    assert "worker_up" not in [event[0] for event in events(site)]


# --------------------------------------------------------------------- --check


def test_check_reports_disabled_and_changes_nothing(site) -> None:
    done = run(site, "--check")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "STATE: disabled" in done.stdout
    assert not events(site)
    for entry in calls(site):
        argv = entry["argv"]
        assert argv[0] in {"inspect", "exec", "info", "compose", "ps"}, argv
        if argv[0] == "compose":
            assert "config" in argv, argv
        if argv[0] == "exec" and "aegis-postgres" in argv:
            sql = argv[-1]
            assert not re.search(r"\b(ALTER|UPDATE|INSERT|DELETE|ml_prep_job_cancel|ml_prep_job_reap)\b", sql), sql


def test_check_flags_an_inconsistent_state(site) -> None:
    with open(site["project"] / ".env", "a", encoding="utf-8") as env:
        env.write("AEGIS_ML_WORKER_ENABLED=true\n")
    done = run(site, "--check")
    assert done.returncode == 1 and "STATE: INCONSISTENT" in done.stdout


@needs_compose
def test_check_reports_enabled_with_matching_key_ids(site) -> None:
    key_id = enabled_site(site, jobs=[job("succeeded")])
    update(site, worker_process_label="system_u:system_r:container_t:s0:c1,c2", job_key_id=key_id,
           job_audit="ml.external_training.prep_job.enqueue,ml.external_training.prep_job.claim,"
                     "ml.external_training.prep_job.complete", job_status="succeeded attempt=1 failure=-")
    done = run(site, "--check", "--job", "44444444-4444-4444-8444-444444444444")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "STATE: enabled" in done.stdout and f"pinned split key ID: {key_id} (matches .env)" in done.stdout
    assert "PASS: rendered worker isolation" in done.stdout
    assert (site["secrets"] / "ml_split_key").read_text() not in done.stdout


# ------------------------------------------------- container_state (0.16.1 PR)


@pytest.mark.parametrize("container,expected", [(None, "absent"), ("running", "running"), ("exited", "exited")])
def test_check_reports_the_worker_container_state_on_one_line(site, container, expected) -> None:
    update(site, worker_container=container, worker_process_label="system_u:system_r:container_t:s0:c1,c2")
    done = run(site, "--check")
    lines = done.stdout.splitlines()
    line = next(i for i, text in enumerate(lines) if text.startswith("worker container aegis-ml-worker:"))
    assert lines[line] == f"worker container aegis-ml-worker: {expected}"
    assert lines[line + 1].strip() != "" and lines[line + 1] != expected  # no stray empty line / split value
    label_lines = [text for text in lines if text.startswith("worker process label:")]
    if container is None:
        assert label_lines == []  # an absent container has no label to read
    else:
        assert label_lines == ["worker process label: system_u:system_r:container_t:s0:c1,c2"]
    if container != "running":
        assert "STATE: disabled" in done.stdout


def test_container_state_function_is_one_line_absent_when_inspect_fails(tmp_path) -> None:
    """The function alone, with a docker double that prints an empty line and fails (like docker)."""
    text = SCRIPT.read_text(encoding="utf-8")
    function = text[text.index("container_state() {"):text.index("\n}\n", text.index("container_state() {")) + 3]
    fake = tmp_path / "docker"
    fake.write_text("#!/bin/sh\nif [ \"$FAKE\" = absent ]; then echo; echo 'Error: No such object' >&2; exit 1; fi\n"
                    "echo \"$FAKE\"\n", encoding="utf-8")
    fake.chmod(0o755)
    for state, expected in (("absent", "absent"), ("running", "running"), ("exited", "exited")):
        done = subprocess.run(["bash", "-c", f'WORKER_CONTAINER=aegis-ml-worker\n{function}\ncontainer_state'],
                              capture_output=True, text=True, check=True,
                              env={"PATH": f"{tmp_path}:{os.environ['PATH']}", "FAKE": state})
        assert done.stdout == f"{expected}\n", (state, done.stdout)
