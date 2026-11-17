#!/usr/bin/env python3
"""V14.6b control prepare job (Stage 2C, C0.5; docs/v14_6b/STAGE2C_DEPLOYMENT_PLAN.md 6.2).

Runs only through the frontend :8080 from the trusted LAN (decision D3); the direct
API port :8000 is always refused. Data preparation only: no model is trained.

  --phase enqueue   API enabled, worker STOPPED:
                    capabilities (worker on, training off), the control mapping is
                    approved and supported, eligibility without training, no active
                    job for it; POST -> 201 kind=prepare status=queued; after the
                    hold time the job is still queued with attempt 0 (nothing claims
                    it); a second POST -> 409 ml.prep_job.active_exists.
                    Then start the worker: v14_6b_worker_activate.sh --enable --start-worker
  --phase verify --job <id>
                    waits (default 600 s) for a terminal status; requires succeeded and
                    checks the aggregates: rows_read = expected rows (384),
                    train + validation + test + excluded = rows_read, split 288/48/48,
                    16 groups, group_overlap 0, result config_checksum = the job's
                    config_checksum (the worker's split key ID equals the pinned one),
                    only counts and checksums in the result; training stays disabled.

It never prints passwords, cookies, CSRF tokens, response bodies, group values or
dataset values: only statuses, problem codes, identifiers, counts and checksums.
Audit, ml_training_run and the quarantine file are checked on the server with
v14_6b_worker_activate.sh --check --job <id> (read-only SQL).

Environment:
  AEGIS_SMOKE_BASE_URL            default http://192.168.1.192:8080 (frontend)
  AEGIS_SMOKE_USER                Admin account (e.g. aegisadmin)
  AEGIS_SMOKE_USER_PASSWORD_FILE  optional 0600 password file; otherwise getpass
  AEGIS_SMOKE_VERSION_ID          control dataset version (dataset No. 2, v2)
  AEGIS_SMOKE_MAPPING_ID          its approved feature mapping
  AEGIS_SMOKE_EXPECT_VERSION      default 0.16.2-working
  AEGIS_SMOKE_EXPECT_ROWS         default 384
  AEGIS_SMOKE_EXPECT_GROUPS       default 16
  AEGIS_SMOKE_EXPECT_SPLIT        default 288/48/48
  AEGIS_SMOKE_HOLD_SECONDS        default 10 (enqueue: job must stay queued)
  AEGIS_SMOKE_TIMEOUT_SECONDS     default 600 (verify)
  AEGIS_SMOKE_ALLOW_DIRECT_API    1 = allow a base URL other than :8080 (CI and tests only;
                                  :8000 stays refused)
"""

from __future__ import annotations

import argparse
import getpass
import http.cookiejar
import json
import os
from pathlib import Path
import re
import stat
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = os.environ.get("AEGIS_SMOKE_BASE_URL", "http://192.168.1.192:8080").rstrip("/")
API = BASE + "/api/v1"
TRAINING = API + "/ml/external-training"
TIMEOUT = 60
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")
TERMINAL = {"succeeded", "failed", "cancelled"}
SUPPORTED_FEATURES = {"numeric", "categorical", "boolean"}
# Keys a prepare result may contain (design 4.4): counts, widths and checksums only.
RESULT_KEYS = {"rows_read", "rows", "train", "validation", "test", "excluded", "groups", "total", "group_overlap",
               "design_width", "levels_per_categorical", "split_checksum", "preprocessing_checksum",
               "config_checksum", "result_checksum"}


class SmokeFailure(SystemExit):
    pass


def fail(label: str, status: int | None = None, code: str | None = None) -> None:
    details = [f"status={status}"] if status is not None else []
    if code:
        details.append(f"code={code}")
    print(f"FAIL {label} {' '.join(details)}".rstrip())
    raise SmokeFailure(1)


def ok(label: str, detail: str = "") -> None:
    print(f"PASS {label}{(': ' + detail) if detail else ''}")


def env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except ValueError:
        fail(f"{name} must be an integer")
        raise


def problem_code(body: bytes) -> str | None:
    try:
        document = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    return document.get("code") if isinstance(document, dict) else None


def check_base_url() -> None:
    """Decision D3: activation actions go through the frontend :8080, never the API :8000."""
    parsed = urllib.parse.urlsplit(BASE)
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        fail("AEGIS_SMOKE_BASE_URL must be an http(s) URL")
    if port == 8000:
        fail("the direct API port :8000 is not used for C4 (decision D3); use the frontend :8080")
    if port != 8080:
        if os.environ.get("AEGIS_SMOKE_ALLOW_DIRECT_API") != "1":
            fail("C4 actions go through the frontend :8080 from the trusted LAN (decision D3)")
        print(f"WARN base URL port {port} is not the frontend :8080 (allowed for CI/tests only)")


class Session:
    """One authenticated user; cookies stay in memory and are never printed."""

    def __init__(self) -> None:
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def csrf(self) -> str:
        return next((cookie.value for cookie in self.jar if cookie.name == "aegis_csrf"), "")

    def call(self, method: str, url: str, payload=None):
        headers = {"Accept": "application/json"}
        data = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if method not in {"GET", "HEAD"} and self.csrf():
            headers["X-CSRF-Token"] = self.csrf()
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with self.opener.open(request, timeout=TIMEOUT) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read()
        except urllib.error.URLError:
            fail(f"{method} {urllib.parse.urlsplit(url).path}: service unreachable")
            raise

    def json(self, label: str, method: str, url: str, expected: int | set[int] = 200, payload=None):
        status, body = self.call(method, url, payload)
        allowed = {expected} if isinstance(expected, int) else expected
        if status not in allowed:
            fail(label, status, problem_code(body))
        return status, (json.loads(body.decode("utf-8")) if body else None)


def read_password(username: str) -> str:
    path = os.environ.get("AEGIS_SMOKE_USER_PASSWORD_FILE")
    if path:
        file = Path(path)
        if file.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO):
            fail("password file must not be group/world accessible")
        return file.read_text(encoding="utf-8").rstrip("\n")
    if not sys.stdin.isatty():
        fail("no terminal for the password; set AEGIS_SMOKE_USER_PASSWORD_FILE")
    return getpass.getpass(f"Password for {username}: ")


def login() -> Session:
    username = os.environ.get("AEGIS_SMOKE_USER")
    if not username:
        fail("set AEGIS_SMOKE_USER (Admin account)")
    session = Session()
    status, body = session.call("POST", API + "/auth/login",
                                {"username": username, "password": read_password(username)})
    if status != 204:
        fail("login", status, problem_code(body))
    if not session.csrf():
        fail("login did not issue a CSRF cookie")
    _, me = session.json("read current user", "GET", API + "/auth/me")
    if "Admin" not in me.get("roles", []):
        fail("the smoke account must be an Admin (only Admins enqueue prepare jobs)")
    ok("login", "role Admin")
    return session


def ids() -> tuple[str, str]:
    version_id = os.environ.get("AEGIS_SMOKE_VERSION_ID", "")
    mapping_id = os.environ.get("AEGIS_SMOKE_MAPPING_ID", "")
    if not UUID.match(version_id) or not UUID.match(mapping_id):
        fail("set AEGIS_SMOKE_VERSION_ID and AEGIS_SMOKE_MAPPING_ID (control version and its approved mapping)")
    return version_id, mapping_id


def check_platform(session: Session) -> None:
    expected = os.environ.get("AEGIS_SMOKE_EXPECT_VERSION", "0.16.2-working")
    _, version = session.json("read API version", "GET", API + "/version")
    if version.get("version") != expected:
        fail(f"API version is {version.get('version')}, expected {expected}")
    _, caps = session.json("ML capabilities", "GET", API + "/ml-capabilities")
    external = caps.get("approved_external") or {}
    if caps.get("synthetic_only") is not True:
        fail("synthetic_only is not true")
    if external.get("worker") is not True:
        fail("approved_external.worker is not true: the API is not enabled (v14_6b_worker_activate.sh --enable)")
    if any(external.get(name) is not False for name in ("training", "inference", "publication")):
        fail("external training, inference or publication is not disabled")
    ok("platform", f"{expected}, prepare worker enabled in the API, training/inference/publication disabled")


def check_eligibility(session: Session, version_id: str) -> None:
    _, eligibility = session.json("training eligibility", "GET",
                                  f"{TRAINING}/dataset-versions/{version_id}/training-eligibility")
    if eligibility.get("eligible") is not True:
        codes = ",".join(sorted(item.get("code", "?") for item in eligibility.get("blockers", [])))
        fail(f"control version is not eligible ({codes or 'no blocker codes'})")
    if eligibility.get("training_enabled") is not False:
        fail("training_enabled is not false")
    ok("eligibility", "eligible, training_enabled=false")


def check_mapping(session: Session, version_id: str, mapping_id: str) -> None:
    _, mapping = session.json("read control mapping", "GET", f"{TRAINING}/mappings/{mapping_id}")
    if mapping.get("status") != "approved":
        fail(f"control mapping status is {mapping.get('status')}, expected approved")
    if mapping.get("dataset_version_id") != version_id:
        fail("control mapping belongs to another dataset version")
    document = mapping.get("mapping_document") or mapping.get("document") or {}
    split = document.get("split") or {}
    columns = document.get("columns") or []
    roles = [column.get("role") for column in columns]
    problems = []
    if split.get("strategy") != "group":
        problems.append("split.strategy != group")
    if roles.count("group") != 1 or "time" in roles:
        problems.append("exactly one group column and no time column")
    if split.get("dedup", "none") != "none":
        problems.append("dedup != none")
    for column in columns:
        if column.get("role") != "feature":
            continue
        if column.get("feature_type") not in SUPPORTED_FEATURES:
            problems.append("unsupported feature type")
        if (column.get("transform") or {}).get("outliers", "none") != "none":
            problems.append("outliers != none")
    if problems:
        fail("control mapping is not supported by V14.6b: " + "; ".join(sorted(set(problems))))
    group = next(column.get("column") for column in columns if column.get("role") == "group")
    fractions = split.get("fractions_percent") or {}
    ok("control mapping", f"approved, group column {group}, {roles.count('feature')} features, split "
       f"{fractions.get('train')}/{fractions.get('validation')}/{fractions.get('test')}, minimums "
       f"{'/'.join(str((split.get('min_rows') or {}).get(p)) for p in ('train', 'validation', 'test'))}")


def active_jobs(session: Session, version_id: str, mapping_id: str) -> list[dict]:
    found = []
    for status in ("queued", "running"):
        _, page = session.json(f"list {status} prepare jobs", "GET",
                               f"{TRAINING}/dataset-versions/{version_id}/preparations?status={status}&limit=100")
        found += [item for item in page.get("items", []) if item.get("mapping_id") == mapping_id]
    return found


def phase_enqueue(session: Session) -> None:
    version_id, mapping_id = ids()
    check_platform(session)
    check_mapping(session, version_id, mapping_id)
    check_eligibility(session, version_id)
    if active_jobs(session, version_id, mapping_id):
        fail("a queued or running prepare job already exists for the control mapping")
    url = f"{TRAINING}/dataset-versions/{version_id}/preparations"
    _, job = session.json("enqueue control job", "POST", url, 201, {"mapping_id": mapping_id})
    if job.get("kind") != "prepare" or job.get("status") != "queued" or not UUID.match(str(job.get("id"))):
        fail(f"enqueued job is kind={job.get('kind')} status={job.get('status')}, expected prepare/queued")
    if not HEX64.match(str(job.get("config_checksum"))):
        fail("enqueued job has no config checksum")
    ok("enqueue", f"201 job {job['id']} kind=prepare status=queued config_checksum={job['config_checksum']}")
    hold = env_int("AEGIS_SMOKE_HOLD_SECONDS", 10)
    time.sleep(hold)
    _, again = session.json("re-read control job", "GET", f"{TRAINING}/preparations/{job['id']}")
    if again.get("status") != "queued" or again.get("attempt") != 0:
        fail(f"after {hold} s the job is {again.get('status')} attempt={again.get('attempt')}; "
             "expected queued attempt=0 (is a worker running?)")
    ok("worker stopped", f"after {hold} s the job is still queued, attempt 0")
    status, body = session.call("POST", url, {"mapping_id": mapping_id})
    if status != 409 or problem_code(body) != "ml.prep_job.active_exists":
        fail("duplicate enqueue", status, problem_code(body))
    ok("duplicate enqueue", "409 ml.prep_job.active_exists")
    print(f"JOB_ID={job['id']}")
    print("NEXT: sudo bash scripts/v14_6b_worker_activate.sh --enable --start-worker")
    print(f"NEXT: python3 -I scripts/v14_6b_prepare_smoke.py --phase verify --job {job['id']}")


def _leaves(value):
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from _leaves(item)
    elif isinstance(value, list):
        for item in value:
            yield from _leaves(item)
    else:
        yield value


def check_result_shape(result: dict) -> None:
    """Counts and checksums only (levels_per_categorical is keyed by feature column names)."""
    for key in result:
        if key not in RESULT_KEYS:
            fail(f"unexpected result field {key}")
    for name, value in result.items():
        for leaf in _leaves(value):
            if isinstance(leaf, bool) or not isinstance(leaf, (int, str)):
                fail(f"result field {name} holds a value that is neither a count nor a checksum")
            if isinstance(leaf, str) and name not in ("rows", "groups", "excluded", "levels_per_categorical") \
                    and not HEX64.match(leaf):
                fail(f"result field {name} holds text that is not a checksum")


def phase_verify(session: Session, job_id: str) -> None:
    version_id, mapping_id = ids()
    timeout = env_int("AEGIS_SMOKE_TIMEOUT_SECONDS", 600)
    deadline = time.monotonic() + timeout
    while True:
        _, job = session.json("read control job", "GET", f"{TRAINING}/preparations/{job_id}")
        if job.get("status") in TERMINAL:
            break
        if time.monotonic() >= deadline:
            fail(f"control job is still {job.get('status')} after {timeout} s")
        time.sleep(min(5, max(deadline - time.monotonic(), 0)))
    if job.get("dataset_version_id") != version_id or job.get("mapping_id") != mapping_id:
        fail("the job does not belong to the control version and mapping")
    if job.get("status") != "succeeded":
        fail(f"control job ended {job.get('status')} attempt={job.get('attempt')}", code=job.get("failure_code"))
    ok("control job", f"succeeded, attempt {job.get('attempt')}")
    result = job.get("result") or {}
    check_result_shape(result)
    rows = result.get("rows") or {}
    excluded = sum((result.get("excluded") or {}).values())
    parts = (rows.get("train"), rows.get("validation"), rows.get("test"))
    expected_rows = env_int("AEGIS_SMOKE_EXPECT_ROWS", 384)
    expected_groups = env_int("AEGIS_SMOKE_EXPECT_GROUPS", 16)
    expected_split = tuple(int(part) for part in os.environ.get("AEGIS_SMOKE_EXPECT_SPLIT", "288/48/48").split("/"))
    if result.get("rows_read") != expected_rows:
        fail(f"rows_read {result.get('rows_read')}, expected {expected_rows}")
    if sum(part or 0 for part in parts) + excluded != result.get("rows_read"):
        fail("train + validation + test + excluded != rows_read")
    if parts != expected_split:
        fail(f"split {'/'.join(map(str, parts))}, expected {'/'.join(map(str, expected_split))} (stop: plan 6.3)")
    groups = result.get("groups") or {}
    if groups.get("total") != expected_groups or result.get("group_overlap") != 0:
        fail(f"groups {groups.get('total')} overlap {result.get('group_overlap')}, expected {expected_groups} and 0")
    if result.get("config_checksum") != job.get("config_checksum"):
        fail("result config_checksum differs from the pinned one (split key ID or limits changed)")
    for name in ("split_checksum", "preprocessing_checksum", "result_checksum"):
        if not HEX64.match(str(result.get(name))):
            fail(f"result lacks {name}")
    ok("aggregates", f"rows_read {result['rows_read']}, split {'/'.join(map(str, parts))}, excluded {excluded}, "
       f"groups {groups['total']} ({groups.get('train')}/{groups.get('validation')}/{groups.get('test')}), overlap 0")
    ok("split key", "the worker's split key ID equals the ID pinned at enqueue (config_checksum)")
    ok("checksums", f"split {result['split_checksum']} result {result['result_checksum']}")
    check_eligibility(session, version_id)
    _, caps = session.json("ML capabilities", "GET", API + "/ml-capabilities")
    external = caps.get("approved_external") or {}
    if caps.get("synthetic_only") is not True or external.get("training") is not False:
        fail("training is not disabled after the control job")
    ok("training", "still disabled; synthetic_only=true")
    print(f"NEXT: sudo bash scripts/v14_6b_worker_activate.sh --check --job {job_id}   "
          "(audit, pinned key ID, quarantine sha256, ml_training_run = 0)")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="V14.6b control prepare job (Stage 2C, C4)")
    parser.add_argument("--phase", choices=("enqueue", "verify"), required=True)
    parser.add_argument("--job", help="job id printed by --phase enqueue (verify only)")
    args = parser.parse_args(argv)
    if args.phase == "verify" and not (args.job and UUID.match(args.job)):
        fail("--phase verify needs --job <job id>")
    if args.phase == "enqueue" and args.job:
        fail("--job belongs to --phase verify")
    check_base_url()
    session = login()
    try:
        if args.phase == "enqueue":
            phase_enqueue(session)
        else:
            phase_verify(session, args.job)
    finally:
        session.call("POST", API + "/auth/logout")
    print(f"V14.6b prepare smoke ({args.phase}): PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
