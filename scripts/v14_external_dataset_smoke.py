"""V14 external dataset release smoke test.

Flow: login -> upload a generated synthetic CSV -> quarantine -> validation job ->
profiling report -> provenance -> review submission -> first approval -> second,
independent approval -> approved/immutable checks -> denial checks -> logout.

Safety:
- the dataset is generated here from random synthetic infrastructure metrics; it
  contains no personal data and is not a production or regional (e.g. KZ) file;
- passwords are read with getpass or from 0600 files and are never printed;
- cookies, CSRF tokens, response bodies and dataset rows are never printed: only
  HTTP status codes, problem codes, identifiers and counts;
- the run leaves an approved, immutable synthetic dataset version and audit
  evidence named "aegis-smoke-v14-<timestamp>".

Accounts (three distinct users of the same organization):
  AEGIS_SMOKE_UPLOADER     uploads, validates, records provenance, submits (Analyst)
  AEGIS_SMOKE_REVIEWER_1   first approver (Admin)
  AEGIS_SMOKE_REVIEWER_2   second approver (Admin)
Optional password files: AEGIS_SMOKE_<ROLE>_PASSWORD_FILE (mode 0600 or stricter).
"""

from __future__ import annotations

from datetime import date, timedelta
import getpass
import http.cookiejar
import json
import os
from pathlib import Path
import random
import secrets
import stat
import sys
import time
import urllib.error
import urllib.request
import uuid


BASE = os.environ.get("AEGIS_SMOKE_BASE_URL", "http://192.168.1.192:8080").rstrip("/")
# Set to 0 only when BASE points directly at the API (CI); production runs go
# through the frontend proxy and check it.
FRONTEND_CHECK = os.environ.get("AEGIS_SMOKE_FRONTEND_CHECK", "1") != "0"
API = BASE + "/api/v1"
EXPECTED_VERSION = "0.16.2-working"
DATASETS = API + "/ml/external-datasets"
TIMEOUT = 60


class SmokeFailure(SystemExit):
    pass


def fail(label: str, status: int | None = None, code: str | None = None) -> None:
    details = []
    if status is not None:
        details.append(f"status={status}")
    if code:
        details.append(f"code={code}")
    print(f"FAIL {label} {' '.join(details)}".rstrip())
    raise SmokeFailure(1)


def ok(label: str, detail: str = "") -> None:
    print(f"PASS {label}{(': ' + detail) if detail else ''}")


def problem_code(body: bytes) -> str | None:
    try:
        document = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    return document.get("code") if isinstance(document, dict) else None


class Session:
    """One authenticated user; cookies stay in memory and are never printed."""

    def __init__(self, label: str) -> None:
        self.label = label
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.user_id: str | None = None
        self.roles: list[str] = []

    def csrf(self) -> str:
        for cookie in self.jar:
            if cookie.name == "aegis_csrf":
                return cookie.value
        return ""

    def call(self, method: str, url: str, payload=None, *, body: bytes | None = None,
             content_type: str | None = None):
        headers = {"Accept": "application/json"}
        data = body
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        elif content_type:
            headers["Content-Type"] = content_type
        if method not in {"GET", "HEAD"}:
            token = self.csrf()
            if token:
                headers["X-CSRF-Token"] = token
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with self.opener.open(request, timeout=TIMEOUT) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read()

    def expect(self, label: str, method: str, url: str, expected: int | set[int], payload=None, **kwargs):
        status, body = self.call(method, url, payload, **kwargs)
        allowed = {expected} if isinstance(expected, int) else expected
        if status not in allowed:
            fail(f"{self.label}: {label}", status, problem_code(body))
        return status, body

    def json(self, label: str, method: str, url: str, expected: int | set[int], payload=None, **kwargs):
        status, body = self.expect(label, method, url, expected, payload, **kwargs)
        return status, (json.loads(body.decode("utf-8")) if body else None)


def read_password(role: str, username: str) -> str:
    path = os.environ.get(f"AEGIS_SMOKE_{role}_PASSWORD_FILE")
    if path:
        file = Path(path)
        mode = file.stat().st_mode
        if mode & (stat.S_IRWXG | stat.S_IRWXO):
            fail(f"password file for {role} must not be group/world accessible")
        return file.read_text(encoding="utf-8").rstrip("\n")
    if not sys.stdin.isatty():
        fail(f"no terminal for the {role} password; set AEGIS_SMOKE_{role}_PASSWORD_FILE")
    return getpass.getpass(f"Password for {username} ({role.lower()}): ")


def login(role: str) -> Session:
    username = os.environ.get(f"AEGIS_SMOKE_{role}")
    if not username:
        fail(f"set AEGIS_SMOKE_{role} to the {role.lower()} username")
    session = Session(role.lower())
    password = read_password(role, username)
    status, body = session.call("POST", API + "/auth/login", {"username": username, "password": password})
    password = None  # noqa: F841 - drop the reference immediately
    if status != 204:
        fail(f"{session.label}: login", status, problem_code(body))
    if not session.csrf():
        fail(f"{session.label}: login did not issue a CSRF cookie")
    _, me = session.json("read current user", "GET", API + "/auth/me", 200)
    session.user_id = me["id"]
    session.roles = list(me.get("roles", []))
    ok(f"{session.label}: login", f"roles={','.join(session.roles)}")
    return session


def synthetic_csv() -> bytes:
    """Random synthetic infrastructure metrics; no personal data, no secrets."""
    rng = random.Random(secrets.randbits(64))
    zones = ["core", "edge", "dmz", "backup"]
    lines = ["component_ref,zone,load_ratio,latency_ms,patch_lag_days,incident"]
    for index in range(80):
        lines.append(
            ",".join(
                [
                    f"cmp-{rng.randrange(20):02d}",
                    rng.choice(zones),
                    f"{rng.uniform(0.05, 0.95):.4f}",
                    str(rng.randrange(1, 400)),
                    str(rng.randrange(0, 90)),
                    str(int(rng.random() < 0.3)),
                ]
            )
        )
    return ("\n".join(lines) + "\n").encode("utf-8")


def multipart(filename: str, content: bytes) -> tuple[bytes, str]:
    boundary = "aegis-smoke-" + uuid.uuid4().hex
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        "Content-Type: text/csv\r\n\r\n"
    ).encode("ascii") + content + f"\r\n--{boundary}--\r\n".encode("ascii")
    return body, f"multipart/form-data; boundary={boundary}"


def main() -> None:
    anonymous = Session("anonymous")
    if FRONTEND_CHECK:
        status, _ = anonymous.call("GET", BASE + "/")
        if status != 200:
            fail("frontend reachable", status)
    _, version = anonymous.json("read API version", "GET", API + "/version", 200)
    if version.get("version") != EXPECTED_VERSION:
        fail(f"API version is {version.get('version')}, expected {EXPECTED_VERSION}")
    ok("frontend and API", EXPECTED_VERSION)

    uploader = login("UPLOADER")
    reviewer_1 = login("REVIEWER_1")
    reviewer_2 = login("REVIEWER_2")
    if len({uploader.user_id, reviewer_1.user_id, reviewer_2.user_id}) != 3:
        fail("the three smoke accounts must be different users")
    for reviewer in (reviewer_1, reviewer_2):
        if "Admin" not in reviewer.roles:
            fail(f"{reviewer.label} must have the Admin role")
    ok("three independent accounts")

    stamp = time.strftime("%Y%m%d%H%M%S")
    name = f"aegis-smoke-v14-{stamp}"
    body, content_type = multipart(f"{name}.csv", synthetic_csv())
    _, asset = uploader.json("upload synthetic CSV", "POST", DATASETS + "/uploads", 201,
                             body=body, content_type=content_type)
    if asset["status"] != "quarantined":
        fail(f"uploaded asset status is {asset['status']}, expected quarantined")
    ok("upload -> quarantine", f"asset={asset['id']} bytes={asset['byte_size']}")

    status, job = uploader.json(
        "start validation job", "POST", f"{DATASETS}/uploads/{asset['id']}/validation-jobs", 202,
        {"dataset_name": name, "target_column": "incident"},
    )
    deadline = time.monotonic() + 300
    while True:
        _, detail = uploader.json("poll validation job", "GET", f"{DATASETS}/validation-jobs/{job['id']}", 200)
        if detail["status"] in {"completed", "error"}:
            break
        if time.monotonic() > deadline:
            fail("validation job did not finish within 300 s")
        time.sleep(2)
    if detail["status"] != "completed" or detail["outcome"] not in {"profiled", "review_required"}:
        fail(f"validation job status={detail['status']} outcome={detail['outcome']} failure={detail['failure_code']}")
    report = detail["report"]
    ok("validation and profiling",
       f"outcome={detail['outcome']} rows={report['row_count']} columns={report['column_count']} "
       f"profiler={report['profiler_version']} checksum={report['profile_checksum'][:12]}")
    severities: dict[str, int] = {}
    for finding in report["findings"]:
        severities[finding["severity"]] = severities.get(finding["severity"], 0) + 1
    blocking = sorted({f["code"] for f in report["findings"] if f["severity"] != "info"})
    if blocking:
        fail(f"synthetic dataset produced warning/critical findings: {','.join(blocking)}")
    ok("findings", json.dumps(severities, sort_keys=True) or "{}")

    version_id = report["id"]
    version_url = f"{DATASETS}/versions/{version_id}"
    _, provenance = uploader.json("record provenance", "POST", version_url + "/provenance", 201, {
        "source_owner": "AEGIS release smoke (synthetic)",
        "source_uri": None,
        "lawful_basis": "no_personal_data",
        "permitted_purposes": ["model_validation"],
        "license_or_terms": "Synthetic smoke data generated by run_v14_external_dataset_smoke.sh",
        "contains_personal_data": False,
        "retention_until": (date.today() + timedelta(days=30)).isoformat(),
    })
    ok("provenance", f"lawful_basis={provenance['lawful_basis']}")

    _, version = uploader.json("read version", "GET", version_url, 200)
    if not version["policy"]["approvable"]:
        reasons = sorted({b["reason"] for b in version["policy"]["blockers"]})
        fail(f"policy blocks approval: {','.join(reasons)}")
    ok("review readiness", "policy approvable")

    status, body = reviewer_1.call("POST", version_url + "/review-submission")
    if status != 403:
        fail("non-creator submission must be denied", status, problem_code(body))
    ok("cross-user submission denied", f"status=403 code={problem_code(body)}")

    _, history = uploader.json("submit for review", "POST", version_url + "/review-submission", 201)
    if history["submission"]["status"] != "pending":
        fail(f"submission status is {history['submission']['status']}")
    ok("review submission", "pending")

    status, body = uploader.call("POST", version_url + "/review-decisions",
                                 {"decision": "approved", "rationale": "Self approval attempt by smoke"})
    if status not in {403, 409}:
        fail("self-approval must be denied", status, problem_code(body))
    ok("self-approval denied", f"status={status} code={problem_code(body)}")

    _, history = reviewer_1.json("first approval", "POST", version_url + "/review-decisions", 201,
                                 {"decision": "approved", "rationale": "Smoke reviewer one: synthetic data verified"})
    _, version = uploader.json("read version after first approval", "GET", version_url, 200)
    if version["status"] == "approved" or history["submission"]["status"] != "pending":
        fail("one approval must not approve the dataset")
    ok("first approval", "still pending")

    status, body = reviewer_1.call("POST", version_url + "/review-decisions",
                                   {"decision": "approved", "rationale": "Duplicate vote attempt by smoke"})
    if status != 409:
        fail("duplicate vote must be rejected", status, problem_code(body))
    ok("duplicate vote denied", f"code={problem_code(body)}")

    _, history = reviewer_2.json("second independent approval", "POST", version_url + "/review-decisions", 201,
                                 {"decision": "approved", "rationale": "Smoke reviewer two: synthetic data verified"})
    if history["submission"]["status"] != "approved" or len(history["decisions"]) != 2:
        fail("two independent approvals must approve the submission")
    _, version = uploader.json("read approved version", "GET", version_url, 200)
    if version["status"] != "approved":
        fail(f"version status is {version['status']}, expected approved")
    # V14.6a (B1): provenance permits only model_validation, so the approved
    # version must not be eligible for external training.
    if version["training_eligible"] is not False:
        fail("a version without the model_training purpose must not be training eligible")
    ok("second approval", f"status=approved training_eligible={version['training_eligible']}")

    immutable_checks = [
        (uploader, "provenance change", version_url + "/provenance", {
            "source_owner": "changed", "lawful_basis": "no_personal_data",
            "permitted_purposes": ["research"], "license_or_terms": "changed",
            "contains_personal_data": False,
        }),
        (uploader, "re-submission", version_url + "/review-submission", None),
        (reviewer_2, "late vote", version_url + "/review-decisions",
         {"decision": "rejected", "rationale": "Late rejection attempt by smoke"}),
    ]
    open_findings = [f for f in version["findings"] if f["status"] == "open"]
    if open_findings:
        immutable_checks.append((reviewer_1, "finding resolution",
                                 f"{version_url}/findings/{open_findings[0]['id']}/resolution",
                                 {"decision": "accepted", "rationale": "Late change attempt by smoke"}))
    for session, label, url, payload in immutable_checks:
        status, body = session.call("POST", url, payload)
        if status not in {403, 409}:
            fail(f"approved version must be immutable ({label})", status, problem_code(body))
        ok(f"immutable: {label}", f"status={status}")
    _, final = uploader.json("re-read approved version", "GET", version_url, 200)
    if final["status"] != "approved" or final["profile_checksum"] != version["profile_checksum"]:
        fail("approved version changed")
    ok("approved version unchanged", f"checksum={final['profile_checksum'][:12]}")

    for session in (uploader, reviewer_1, reviewer_2):
        session.expect("logout", "POST", API + "/auth/logout", 204)
        status, _ = session.call("GET", API + "/auth/me")
        if status != 401:
            fail(f"{session.label}: session still valid after logout", status)
        ok(f"{session.label}: logout")

    print(f"V14 EXTERNAL DATASET SMOKE: PASS (dataset {name}, version {version_id})")


if __name__ == "__main__":
    try:
        main()
    except SmokeFailure:
        raise
    except Exception as exc:  # noqa: BLE001 - never print tracebacks with data
        print(f"FAIL unexpected {type(exc).__name__}")
        raise SystemExit(1) from None
