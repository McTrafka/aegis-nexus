"""V14.6b Stage 2C, C0.5: scripts/v14_6b_prepare_smoke.py without a database.

The script runs as a subprocess (``python -I``) against a small fake HTTP API in a
thread, so that both phases, every refusal and decision D3 (frontend :8080 only,
never :8000) are checked without PostgreSQL. The end-to-end run against the real
API, database and worker is in test_v14_6b_prep_worker_pg.py.
"""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading

import pytest

ROOT = Path(__file__).resolve().parents[2]
SMOKE = ROOT / "scripts" / "v14_6b_prepare_smoke.py"
VERSION = "11111111-1111-4111-8111-111111111111"
MAPPING = "22222222-2222-4222-8222-222222222222"
JOB = "33333333-3333-4333-8333-333333333333"
CONFIG = "c" * 64


def mapping_document() -> dict:
    return {
        "split": {"strategy": "group", "fractions_percent": {"train": 70, "validation": 15, "test": 15},
                  "min_rows": {"train": 200, "validation": 40, "test": 40}, "dedup": "none"},
        "columns": [
            {"column": "graph_instance_id", "role": "group"},
            {"column": "zone", "role": "feature", "feature_type": "categorical", "transform": {"kind": "categorical"}},
            {"column": "load", "role": "feature", "feature_type": "numeric",
             "transform": {"kind": "numeric", "outliers": "none"}},
            {"column": "impact_score", "role": "target"},
        ],
    }


def result(train=288, validation=48, test=48, config=CONFIG) -> dict:
    return {"rows_read": train + validation + test, "rows": {"train": train, "validation": validation, "test": test},
            "excluded": {}, "groups": {"total": 16, "train": 12, "validation": 2, "test": 2}, "group_overlap": 0,
            "design_width": 9, "levels_per_categorical": {"zone": 4}, "split_checksum": "a" * 64,
            "preprocessing_checksum": "b" * 64, "config_checksum": config, "result_checksum": "d" * 64}


class FakeApi:
    def __init__(self) -> None:
        self.state = {
            "roles": ["Admin"], "worker": True, "mapping_status": "approved", "document": mapping_document(),
            "jobs": {}, "claims_after_enqueue": False, "final": {"status": "succeeded", "result": result()},
            "posts": [],
        }

    def job(self, status="queued", attempt=0, **extra) -> dict:
        return {"id": JOB, "kind": "prepare", "dataset_version_id": VERSION, "mapping_id": MAPPING, "status": status,
                "attempt": attempt, "config_checksum": CONFIG, "result": None, "failure_code": None, **extra}


def handler_for(api: FakeApi):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):  # keep test output quiet
            pass

        def send(self, status: int, body=None, headers=None):
            data = b"" if body is None else json.dumps(body).encode()
            self.send_response(status)
            for key, value in (headers or {}).items():
                self.send_header(key, value)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):  # noqa: N802
            path = self.path.split("?")[0]
            state = api.state
            if path == "/api/v1/version":
                return self.send(200, {"version": "0.16.2-working"})
            if path == "/api/v1/auth/me":
                return self.send(200, {"roles": state["roles"]})
            if path == "/api/v1/ml-capabilities":
                return self.send(200, {"synthetic_only": True, "approved_external": {
                    "eligibility": True, "mapping": True, "worker": state["worker"], "training": False,
                    "inference": False, "publication": False}})
            if path == f"/api/v1/ml/external-training/mappings/{MAPPING}":
                return self.send(200, {"id": MAPPING, "dataset_version_id": VERSION, "status": state["mapping_status"],
                                       "mapping_document": state["document"]})
            if path.endswith("/training-eligibility"):
                return self.send(200, {"eligible": True, "training_enabled": False, "blockers": []})
            if path.endswith("/preparations"):
                status = self.path.split("status=")[1].split("&")[0]
                items = [job for job in state["jobs"].values() if job["status"] == status]
                return self.send(200, {"items": items, "total": len(items), "limit": 100, "offset": 0})
            if path == f"/api/v1/ml/external-training/preparations/{JOB}":
                job = state["jobs"].get(JOB)
                if job and state["claims_after_enqueue"]:
                    job.update(status="running", attempt=1)
                if job and state.get("finish"):
                    job.update(attempt=1, **state["final"])
                return self.send(200, job) if job else self.send(404, {"code": "ml.prep_job.not_found"})
            return self.send(404, {"code": "not_found"})

        def do_POST(self):  # noqa: N802
            length = int(self.headers.get("Content-Length", 0))
            payload = json.loads(self.rfile.read(length) or b"null")
            path = self.path
            api.state["posts"].append(path)
            if path == "/api/v1/auth/login":
                assert set(payload) == {"username", "password"}
                return self.send(204, None, {"Set-Cookie": "aegis_csrf=csrf-token; Path=/"})
            if path == "/api/v1/auth/logout":
                return self.send(204)
            if path.endswith("/preparations"):
                assert self.headers.get("X-CSRF-Token") == "csrf-token"
                assert payload == {"mapping_id": MAPPING}
                if JOB in api.state["jobs"]:
                    return self.send(409, {"code": "ml.prep_job.active_exists"})
                api.state["jobs"][JOB] = api.job()
                return self.send(201, api.state["jobs"][JOB])
            return self.send(404, {"code": "not_found"})

    return Handler


@pytest.fixture
def fake_api():
    api = FakeApi()
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_for(api))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    api.base = f"http://127.0.0.1:{server.server_address[1]}"
    yield api
    server.shutdown()


def smoke(base: str, tmp_path: Path, *args: str, **env_overrides: str) -> subprocess.CompletedProcess:
    password = tmp_path / "password"
    password.write_text("synthetic-password-" + "x" * 8, encoding="utf-8")
    password.chmod(0o600)
    env = {
        "PATH": os.environ["PATH"], "AEGIS_SMOKE_BASE_URL": base, "AEGIS_SMOKE_ALLOW_DIRECT_API": "1",
        "AEGIS_SMOKE_USER": "aegisadmin", "AEGIS_SMOKE_USER_PASSWORD_FILE": str(password),
        "AEGIS_SMOKE_VERSION_ID": VERSION, "AEGIS_SMOKE_MAPPING_ID": MAPPING,
        "AEGIS_SMOKE_HOLD_SECONDS": "0", "AEGIS_SMOKE_TIMEOUT_SECONDS": "5", **env_overrides,
    }
    return subprocess.run([sys.executable, "-I", str(SMOKE), *args], capture_output=True, text=True, env=env,
                          check=False, timeout=60)


# -------------------------------------------------------------- decision D3


@pytest.mark.parametrize("base,allow,message", [
    ("http://192.168.1.192:8000", "1", "direct API port :8000 is not used for C4"),
    ("http://192.168.1.192:8000", "0", "direct API port :8000 is not used for C4"),
    ("http://127.0.0.1:9000", "0", "go through the frontend :8080"),
    ("ftp://192.168.1.192:8080", "0", "http(s) URL"),
])
def test_base_url_follows_decision_d3(tmp_path, base, allow, message) -> None:
    done = smoke(base, tmp_path, "--phase", "enqueue", AEGIS_SMOKE_ALLOW_DIRECT_API=allow)
    assert done.returncode == 1 and message in done.stdout, done.stdout


def test_default_base_url_is_the_frontend() -> None:
    text = SMOKE.read_text(encoding="utf-8")
    assert 'os.environ.get("AEGIS_SMOKE_BASE_URL", "http://192.168.1.192:8080")' in text


@pytest.mark.parametrize("args,message", [
    (["--phase", "verify"], "needs --job"),
    (["--phase", "enqueue", "--job", JOB], "--job belongs to --phase verify"),
])
def test_argument_validation(tmp_path, args, message) -> None:
    done = smoke("http://127.0.0.1:8080", tmp_path, *args)
    assert done.returncode == 1 and message in done.stdout


# ------------------------------------------------------------- phases


def test_enqueue_phase_proves_the_worker_is_stopped_and_duplicates_are_refused(fake_api, tmp_path) -> None:
    done = smoke(fake_api.base, tmp_path, "--phase", "enqueue")
    assert done.returncode == 0, done.stdout
    out = done.stdout
    assert f"PASS enqueue: 201 job {JOB} kind=prepare status=queued" in out
    assert "PASS worker stopped: after 0 s the job is still queued, attempt 0" in out
    assert "PASS duplicate enqueue: 409 ml.prep_job.active_exists" in out
    assert "group column graph_instance_id" in out and f"JOB_ID={JOB}" in out
    assert "--enable --start-worker" in out
    posts = fake_api.state["posts"]
    assert posts.count(f"/api/v1/ml/external-training/dataset-versions/{VERSION}/preparations") == 2
    assert posts[0] == "/api/v1/auth/login" and posts[-1] == "/api/v1/auth/logout"
    assert "synthetic-password" not in out and "csrf-token" not in out


def test_enqueue_phase_fails_when_a_worker_claims_the_job(fake_api, tmp_path) -> None:
    fake_api.state["claims_after_enqueue"] = True
    done = smoke(fake_api.base, tmp_path, "--phase", "enqueue")
    assert done.returncode == 1 and "is a worker running?" in done.stdout


@pytest.mark.parametrize("change,message", [
    ({"worker": False}, "the API is not enabled"),
    ({"roles": ["Analyst"]}, "must be an Admin"),
    ({"mapping_status": "submitted"}, "expected approved"),
    ({"document": {**mapping_document(), "split": {**mapping_document()["split"], "strategy": "random_stratified"}}},
     "split.strategy != group"),
])
def test_enqueue_phase_preconditions(fake_api, tmp_path, change, message) -> None:
    fake_api.state.update(change)
    done = smoke(fake_api.base, tmp_path, "--phase", "enqueue")
    assert done.returncode == 1 and message in done.stdout, done.stdout
    assert f"/api/v1/ml/external-training/dataset-versions/{VERSION}/preparations" not in fake_api.state["posts"]


def test_enqueue_phase_refuses_when_a_job_is_already_active(fake_api, tmp_path) -> None:
    fake_api.state["jobs"][JOB] = fake_api.job("running", 1)
    done = smoke(fake_api.base, tmp_path, "--phase", "enqueue")
    assert done.returncode == 1 and "already exists for the control mapping" in done.stdout


def test_verify_phase_accepts_the_expected_aggregates(fake_api, tmp_path) -> None:
    fake_api.state["jobs"][JOB] = fake_api.job("running", 1)
    fake_api.state["finish"] = True
    done = smoke(fake_api.base, tmp_path, "--phase", "verify", "--job", JOB)
    assert done.returncode == 0, done.stdout
    assert "rows_read 384, split 288/48/48, excluded 0, groups 16 (12/2/2), overlap 0" in done.stdout
    assert "the worker's split key ID equals the ID pinned at enqueue" in done.stdout
    assert "--check --job " + JOB in done.stdout


@pytest.mark.parametrize("final,message", [
    ({"status": "succeeded", "result": result(289, 47, 48)}, "split 289/47/48, expected 288/48/48"),
    ({"status": "succeeded", "result": result(config="e" * 64)}, "config_checksum differs"),
    ({"status": "failed", "result": None, "failure_code": "checksum_drift.config"}, "code=checksum_drift.config"),
    ({"status": "succeeded", "result": {**result(), "group_values": ["gi-1"]}}, "unexpected result field group_values"),
    ({"status": "succeeded", "result": {**result(), "split_checksum": "gi-0001"}}, "not a checksum"),
])
def test_verify_phase_stops_on_any_deviation(fake_api, tmp_path, final, message) -> None:
    fake_api.state["jobs"][JOB] = fake_api.job("running", 1)
    fake_api.state.update(finish=True, final=final)
    done = smoke(fake_api.base, tmp_path, "--phase", "verify", "--job", JOB)
    assert done.returncode == 1 and message in done.stdout, done.stdout
    assert "gi-0001" not in done.stdout and "gi-1" not in done.stdout


def test_verify_phase_times_out_without_a_worker(fake_api, tmp_path) -> None:
    fake_api.state["jobs"][JOB] = fake_api.job("queued", 0)
    done = smoke(fake_api.base, tmp_path, "--phase", "verify", "--job", JOB, AEGIS_SMOKE_TIMEOUT_SECONDS="1")
    assert done.returncode == 1 and "still queued after 1 s" in done.stdout


def test_smoke_never_prints_bodies_or_secrets() -> None:
    text = SMOKE.read_text(encoding="utf-8")
    for forbidden in ("print(body", "print(response", "print(job)", "print(result", "print(mapping", "password)"):
        assert forbidden not in text.replace("read_password(username)", ""), forbidden
    posts = re.findall(r'"POST", ([^,)]+)[,)]', text)
    assert sorted(posts) == sorted(['API + "/auth/login"', "url", "url", 'API + "/auth/logout"'])
    for forbidden in ("/cancel", "/models/train", "/publish", "/decisions", "/submission", '"PUT"', '"DELETE"'):
        assert forbidden not in text, forbidden
