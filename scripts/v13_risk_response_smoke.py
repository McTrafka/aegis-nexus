import getpass
import json
import sys
import time
import urllib.error
import urllib.request
from http.cookies import SimpleCookie


BASE = "http://192.168.1.192:8080"
USERNAME = "aegisadmin"


def call(method, path, payload=None, headers=None):
    request_headers = {"Accept": "application/json", **(headers or {})}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
        request_headers["Content-Type"] = "application/json"
    request = urllib.request.Request(BASE + path, data=data, headers=request_headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.status, response.headers, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers, exc.read()


def expect(label, actual, expected, body=b""):
    if actual != expected:
        print(f"FAIL {label}: expected={expected} actual={actual}")
        print(body.decode(errors="replace"))
        sys.exit(1)
    print(f"PASS {label}: {actual}")


def decode(body):
    return json.loads(body.decode()) if body else None


status, _, body = call("GET", "/")
expect("read integrated frontend", status, 200, body)
status, _, body = call("GET", "/api/v1/version")
expect("read API version", status, 200, body)
version = decode(body)
if version["version"] != "0.13.0-working":
    raise SystemExit(f"FAIL: unexpected API version: {version}")

password = getpass.getpass("Admin password: ")
status, headers, body = call(
    "POST", "/api/v1/auth/login", {"username": USERNAME, "password": password}
)
password = None
expect("login through frontend proxy", status, 204, body)

cookies = {}
for header in headers.get_all("Set-Cookie", []):
    parsed = SimpleCookie()
    parsed.load(header)
    cookies.update(parsed)
if "aegis_session" not in cookies or "aegis_csrf" not in cookies:
    raise SystemExit("FAIL: authentication cookies missing")
cookie_header = "; ".join(f"{name}={value.value}" for name, value in cookies.items())
read_headers = {"Cookie": cookie_header}
write_headers = {"Cookie": cookie_header, "X-CSRF-Token": cookies["aegis_csrf"].value}

stamp = int(time.time())
risk_payload = {
    "code": f"V13-{stamp}",
    "title": f"V13 synthetic availability risk {stamp}",
    "description": "Synthetic smoke-test risk; safe to retain as audit evidence.",
    "category": "availability",
}
status, headers, body = call("POST", "/api/v1/risks", risk_payload, write_headers)
expect("create risk", status, 201, body)
risk = decode(body)
risk_id = risk["id"]

status, _, body = call(
    "POST",
    f"/api/v1/risks/{risk_id}/assessments",
    {
        "likelihood": 5,
        "impact": 4,
        "residual_likelihood": 2,
        "residual_impact": 3,
        "rationale": "Synthetic 5x5 assessment for V13 verification.",
    },
    write_headers,
)
expect("assess inherent and residual risk", status, 201, body)
assessment = decode(body)
if assessment["inherent_score"] != 20 or assessment["residual_score"] != 6:
    raise SystemExit(f"FAIL: unexpected assessment: {assessment}")

status, action_headers, body = call(
    "POST",
    f"/api/v1/risks/{risk_id}/actions",
    {
        "action_type": "mitigate",
        "title": "Verify synthetic failover evidence",
        "description": "Synthetic response action created by V13 smoke test.",
    },
    write_headers,
)
expect("create response action", status, 201, body)
action = decode(body)
action_id = action["id"]
action_etag = action_headers.get("ETag")
if not action_etag:
    raise SystemExit("FAIL: response action ETag missing")

status, _, body = call(
    "PATCH",
    f"/api/v1/risk-actions/{action_id}",
    {"status": "completed", "evidence": "V13-SMOKE-PASS"},
    {**write_headers, "If-Match": action_etag},
)
expect("complete response action", status, 200, body)

status, risk_headers, body = call("GET", f"/api/v1/risks/{risk_id}", headers=read_headers)
expect("read assessed risk", status, 200, body)
risk = decode(body)
if risk["latest_residual_score"] != 6 or risk["action_count"] != 1:
    raise SystemExit(f"FAIL: risk aggregates are inconsistent: {risk}")

status, _, body = call(
    "PATCH",
    f"/api/v1/risks/{risk_id}",
    {"status": "closed"},
    {**write_headers, "If-Match": risk_headers.get("ETag", "")},
)
expect("close risk", status, 200, body)

for label, path in (
    ("list risks", "/api/v1/risks?limit=200"),
    ("read risk dashboard", "/api/v1/risk-dashboard"),
    ("read assessment history", f"/api/v1/risks/{risk_id}/assessments"),
    ("read response plan", f"/api/v1/risks/{risk_id}/actions"),
):
    status, _, body = call("GET", path, headers=read_headers)
    expect(label, status, 200, body)

status, _, body = call("POST", "/api/v1/auth/logout", headers=write_headers)
expect("logout", status, 204, body)

print({
    "api": version["version"],
    "risk_id": risk_id,
    "action_id": action_id,
    "inherent_score": assessment["inherent_score"],
    "residual_score": assessment["residual_score"],
    "method_version": assessment["method_version"],
    "status": "PASS",
})
print("V13 RISK AND RESPONSE SMOKE TEST: PASS")
