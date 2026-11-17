"""V14.6a release smoke test (read-mostly).

Checks a deployed 0.16.2-working release without changing governed data:

- API version, health and security-relevant capabilities;
- frontend reachable, the SPA serves the dataset page and the bundle contains the
  V14.6a Feature Mapping and V14.6a.1 re-profiling client (ASCII markers only);
- the published OpenAPI contains the re-profiling operation (it is never called);
- existing V14/V14.5 read paths (uploads, versions, review history, provenance,
  detector rules, risks, simulation runs, synthetic ML registry);
- every approved external dataset version is still approved and returns a
  training eligibility decision (eligible + blocker codes), with training disabled;
- optional expectations: a minimum number of approved versions and/or an exact set
  of version ids (from the installer snapshot) must be present;
- a version whose profiled target is the score column (default impact_score) has a
  numeric target, i.e. admits a continuous mapping target (the database-side dry
  check is scripts/v14_6a_release_checks.sql);
- synthetic-only ML: capabilities, and optionally a synthetic dataset + draft model
  trained from completed simulation runs (no publication, no prediction).

It never creates or edits a feature mapping, never submits or decides anything,
never starts external training and never prints passwords, cookies, CSRF tokens,
response bodies or dataset values: only statuses, problem codes, ids and counts.

Environment:
  AEGIS_SMOKE_BASE_URL            default http://192.168.1.192:8080 (frontend proxy)
  AEGIS_SMOKE_FRONTEND_CHECK      0 when BASE is the API itself (CI)
  AEGIS_SMOKE_USER                account with ml_external_training:read (Admin/Analyst)
  AEGIS_SMOKE_USER_PASSWORD_FILE  optional 0600 password file; otherwise getpass
  AEGIS_SMOKE_EXPECT_APPROVED     minimum number of approved versions (default 0)
  AEGIS_SMOKE_EXPECT_VERSION_IDS  comma-separated version ids that must be approved
  AEGIS_SMOKE_SCORE_TARGET        default impact_score
  AEGIS_SMOKE_REQUIRE_SCORE       1 = a version with the score target must exist
  AEGIS_SMOKE_ML_TRAIN            auto (default) | 1 (required) | 0 (skip)
"""

from __future__ import annotations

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
FRONTEND_CHECK = os.environ.get("AEGIS_SMOKE_FRONTEND_CHECK", "1") != "0"
API = BASE + "/api/v1"
EXPECTED_VERSION = "0.16.2-working"
DATASETS = API + "/ml/external-datasets"
TRAINING = API + "/ml/external-training"
TIMEOUT = 60
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
# Markers that only the V14.6a frontend bundle contains (ASCII: bundlers may escape
# non-ASCII UI text).
BUNDLE_MARKERS = ("/training-eligibility", "/ml/external-training/", "/reprofiling-jobs")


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


def warn(label: str) -> None:
    print(f"WARN {label}")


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

    def csrf(self) -> str:
        for cookie in self.jar:
            if cookie.name == "aegis_csrf":
                return cookie.value
        return ""

    def call(self, method: str, url: str, payload=None, *, accept: str = "application/json"):
        headers = {"Accept": accept}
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

    def json(self, label: str, method: str, url: str, expected: int | set[int] = 200, payload=None):
        status, body = self.call(method, url, payload)
        allowed = {expected} if isinstance(expected, int) else expected
        if status not in allowed:
            fail(f"{self.label}: {label}", status, problem_code(body))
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
        fail("set AEGIS_SMOKE_USER (Admin or Analyst account)")
    session = Session("user")
    password = read_password(username)
    status, body = session.call("POST", API + "/auth/login", {"username": username, "password": password})
    password = None  # noqa: F841 - drop the reference immediately
    if status != 204:
        fail("login", status, problem_code(body))
    if not session.csrf():
        fail("login did not issue a CSRF cookie")
    _, me = session.json("read current user", "GET", API + "/auth/me")
    ok("login", f"roles={','.join(me.get('roles', []))}")
    return session


# ------------------------------------------------------------------- checks


def check_platform(anonymous: Session) -> None:
    _, version = anonymous.json("read API version", "GET", API + "/version")
    if version.get("version") != EXPECTED_VERSION:
        fail(f"API version is {version.get('version')}, expected {EXPECTED_VERSION}")
    anonymous.json("health live", "GET", API + "/health/live")
    anonymous.json("health ready", "GET", API + "/health/ready")
    _, document = anonymous.json("OpenAPI document", "GET", BASE + "/api/openapi.json")
    reprofile = document["paths"].get("/api/v1/ml/external-datasets/versions/{version_id}/reprofiling-jobs", {})
    if set(reprofile) != {"post"}:
        fail("OpenAPI lacks the V14.6a.1 re-profiling operation")
    ok("API version and health", f"{EXPECTED_VERSION}, re-profiling operation published")


def check_frontend(anonymous: Session) -> None:
    status, index = anonymous.call("GET", BASE + "/", accept="text/html")
    if status != 200:
        fail("frontend index", status)
    status, page = anonymous.call("GET", BASE + "/risks/datasets", accept="text/html")
    if status != 200 or b'id="root"' not in page:
        fail("frontend serves the dataset page (SPA route /risks/datasets)", status)
    scripts = re.findall(rb'<script[^>]+src="([^"]+\.js)"', index)
    if not scripts:
        fail("frontend index references no script bundle")
    bundle = b""
    for src in scripts:
        status, body = anonymous.call("GET", urllib.parse.urljoin(BASE + "/", src.decode("ascii")),
                                      accept="application/javascript")
        if status != 200:
            fail("frontend bundle", status)
        bundle += body
    # Lazy chunks: follow ES module imports of the entry once.
    for chunk in set(re.findall(rb'["\'](\./|/assets/)([\w.-]+\.js)["\']', bundle)):
        path = "/assets/" + chunk[1].decode("ascii")
        status, body = anonymous.call("GET", BASE + path, accept="application/javascript")
        if status == 200:
            bundle += body
    missing = [marker for marker in BUNDLE_MARKERS if marker.encode("ascii") not in bundle]
    if missing:
        fail(f"frontend bundle lacks the V14.6a Feature Mapping client ({', '.join(missing)})")
    ok("frontend", "dataset page served, Feature Mapping client present")


def check_capabilities(user: Session) -> None:
    _, caps = user.json("read ML capabilities", "GET", API + "/ml-capabilities")
    if caps.get("synthetic_only") is not True or caps.get("local_execution") is not True:
        fail("synthetic-only/local ML guard is not active")
    if caps.get("cloud_services") is not False:
        fail("cloud services must stay disabled")
    external = caps.get("approved_external") or {}
    # V14.6b: the prepare worker is off by default (AEGIS_ML_WORKER_ENABLED=false).
    expected = {"eligibility": True, "mapping": True, "worker": False,
                "training": False, "inference": False, "publication": False}
    if external != expected:
        fail(f"approved_external capabilities differ: {sorted(k for k in expected.keys() | external.keys() if external.get(k) != expected.get(k))}")
    ok("ML capabilities", "synthetic_only, prepare worker off, external training/inference/publication disabled")


def check_v14_reads(user: Session) -> None:
    user.json("detector rules", "GET", DATASETS + "/detector-rules")
    user.json("risks", "GET", API + "/risks?limit=5")
    user.json("risk dashboard", "GET", API + "/risk-dashboard")
    user.json("simulation runs", "GET", API + "/simulation-runs?limit=5")
    user.json("synthetic ML datasets", "GET", API + "/ml/datasets?limit=5")
    user.json("synthetic ML models", "GET", API + "/ml/models?limit=5")
    ok("V14/V14.5 read paths", "detector rules, risks, dashboard, runs, ML registry")


def approved_versions(user: Session) -> list[dict]:
    assets: list[dict] = []
    offset = 0
    while True:
        # The asset status does not follow the version status: list every upload
        # and select the approved versions.
        _, page = user.json("list uploads", "GET", f"{DATASETS}/uploads?limit=200&offset={offset}")
        assets.extend(page["items"])
        offset += len(page["items"])
        if not page["items"] or offset >= page["total"]:
            break
    versions = []
    for asset in assets:
        _, profiles = user.json("asset versions", "GET", f"{DATASETS}/uploads/{asset['id']}/profiles")
        versions.extend(v for v in profiles if v["status"] == "approved")
    return versions


def check_versions(user: Session) -> None:
    versions = approved_versions(user)
    minimum = int(os.environ.get("AEGIS_SMOKE_EXPECT_APPROVED", "0"))
    expected_ids = {i.strip() for i in os.environ.get("AEGIS_SMOKE_EXPECT_VERSION_IDS", "").split(",") if i.strip()}
    for value in expected_ids:
        if not UUID.match(value):
            fail("AEGIS_SMOKE_EXPECT_VERSION_IDS must contain version UUIDs")
    present = {v["id"] for v in versions}
    if len(versions) < minimum:
        fail(f"{len(versions)} approved versions, expected at least {minimum}")
    if expected_ids - present:
        fail(f"approved versions missing after upgrade: {','.join(sorted(expected_ids - present))}")
    ok("approved external dataset versions", f"{len(versions)} (minimum {minimum}, expected ids {len(expected_ids)})")

    score = os.environ.get("AEGIS_SMOKE_SCORE_TARGET", "impact_score")
    score_versions = 0
    for summary in versions:
        vid = summary["id"]
        _, version = user.json("version detail", "GET", f"{DATASETS}/versions/{vid}")
        if version["status"] != "approved":
            fail(f"version {vid} is no longer approved")
        _, history = user.json("review history", "GET", f"{DATASETS}/versions/{vid}/review-history")
        approvals = sum(1 for d in history.get("decisions", []) if d.get("decision") == "approved")
        user.json("provenance", "GET", f"{DATASETS}/versions/{vid}/provenance", {200, 404})
        _, decision = user.json("training eligibility", "GET",
                                f"{TRAINING}/dataset-versions/{vid}/training-eligibility")
        if decision.get("training_enabled") is not False:
            fail(f"version {vid}: training_enabled must be false")
        if not isinstance(decision.get("eligible"), bool):
            fail(f"version {vid}: eligibility decision missing")
        codes = sorted(b["code"] for b in decision.get("blockers", []))
        if decision["eligible"] and codes:
            fail(f"version {vid}: eligible with blockers")
        _, mappings = user.json("feature mappings", "GET", f"{TRAINING}/dataset-versions/{vid}/mappings")
        print(f"INFO version {vid} v{version['version_no']}: approvals={approvals} "
              f"eligible={str(decision['eligible']).lower()} blockers={','.join(codes) or '-'} "
              f"mappings={mappings['total']}")
        target = version.get("target_column")
        if target == score:
            column = next((c for c in version["columns"] if target in (c["normalized_name"], c["source_name"])), None)
            if column is None or column["inferred_type"] not in ("integer", "number"):
                fail(f"version {vid}: target {score} is not numeric, a continuous target is impossible")
            score_versions += 1
            ok(f"version {vid}", f"target {score} is {column['inferred_type']}: continuous target admissible")
    if os.environ.get("AEGIS_SMOKE_REQUIRE_SCORE") == "1" and score_versions == 0:
        fail(f"no approved version with target {score}")
    ok("eligibility returned for every approved version", "training disabled, no mapping created")


def check_synthetic_ml(user: Session) -> None:
    mode = os.environ.get("AEGIS_SMOKE_ML_TRAIN", "auto")
    if mode == "0":
        warn("synthetic ML training skipped (AEGIS_SMOKE_ML_TRAIN=0)")
        return
    _, runs = user.json("simulation runs", "GET", API + "/simulation-runs?limit=200")
    completed = [r for r in runs["items"] if r["status"] == "completed"]
    if len(completed) < 4:
        if mode == "1":
            fail(f"{len(completed)} completed synthetic runs, at least 4 required for training")
        warn(f"synthetic ML training skipped: {len(completed)} completed runs (< 4)")
        return
    suffix = time.strftime("%Y%m%d%H%M%S")
    _, dataset = user.json("create synthetic ML dataset", "POST", API + "/ml/datasets", 201,
                           {"name": f"aegis-smoke-v14-6a-{suffix}", "max_runs": 200})
    if dataset.get("validation_status") != "synthetic_only" or dataset.get("row_count", 0) < 4:
        fail("synthetic ML dataset provenance mismatch")
    _, model = user.json("train synthetic model", "POST", API + "/ml/models/train", 201,
                         {"dataset_id": dataset["id"], "name": f"aegis-smoke-v14-6a-{suffix}", "alpha": 1.0})
    if model.get("status") != "draft":
        fail("synthetic model is not a draft")
    ok("synthetic ML smoke", f"dataset {dataset['id']} rows={dataset['row_count']}, draft model {model['id']} (not published)")


def main() -> None:
    anonymous = Session("anonymous")
    check_platform(anonymous)
    if FRONTEND_CHECK:
        check_frontend(anonymous)
    user = login()
    check_capabilities(user)
    check_v14_reads(user)
    check_versions(user)
    check_synthetic_ml(user)
    status, _ = user.call("POST", API + "/auth/logout")
    if status != 204:
        fail("logout", status)
    print("V14.6a RELEASE SMOKE: PASS")


if __name__ == "__main__":
    main()
