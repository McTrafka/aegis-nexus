import getpass
import json
import sys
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


status, frontend_headers, body = call("GET", "/")
expect("read integrated frontend", status, 200, body)
if b"AEGIS NEXUS" not in body:
    raise SystemExit("FAIL: frontend signature is missing")
for header in (
    "Content-Security-Policy",
    "X-Content-Type-Options",
    "X-Frame-Options",
    "Referrer-Policy",
):
    if not frontend_headers.get(header):
        raise SystemExit(f"FAIL: frontend security header missing: {header}")
print("PASS frontend security headers")

status, api_headers, body = call("GET", "/api/v1/version")
expect("read API version", status, 200, body)
version = decode(body)
if version["version"] != "0.12.0-working":
    raise SystemExit(f"FAIL: unexpected API version: {version}")
for header in (
    "Content-Security-Policy",
    "Permissions-Policy",
    "X-Content-Type-Options",
    "X-Frame-Options",
    "Referrer-Policy",
    "X-Correlation-ID",
):
    if not api_headers.get(header):
        raise SystemExit(f"FAIL: API security header missing: {header}")
print("PASS API security headers")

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

checks = (
    ("health ready", "/api/v1/health/ready"),
    ("list infrastructure models", "/api/v1/models"),
    ("list scenarios", "/api/v1/scenarios"),
    ("list parameter sets", "/api/v1/parameter-sets"),
    ("list control sets", "/api/v1/control-sets"),
    ("list simulation runs", "/api/v1/simulation-runs?limit=200"),
    ("read ML capabilities", "/api/v1/ml-capabilities"),
    ("list ML datasets", "/api/v1/ml/datasets"),
    ("list ML models", "/api/v1/ml/models"),
)
responses = {}
for label, path in checks:
    status, _, body = call("GET", path, headers=read_headers)
    expect(label, status, 200, body)
    responses[path] = decode(body)

runs = [item for item in responses["/api/v1/simulation-runs?limit=200"]["items"] if item["status"] == "completed"]
models = [item for item in responses["/api/v1/ml/models"]["items"] if item["status"] == "published"]
if not runs or not models:
    raise SystemExit("FAIL: a completed run and published ML model are required")
if not runs[0].get("mode"):
    raise SystemExit("FAIL: run mode is missing")

status, _, body = call(
    "POST",
    f"/api/v1/ml/models/{models[0]['id']}/predictions",
    {"run_id": runs[0]["id"]},
    write_headers,
)
expect("ML inference through frontend proxy", status, 201, body)
prediction = decode(body)

status, _, body = call("POST", "/api/v1/auth/logout", headers=write_headers)
expect("logout", status, 204, body)

print({
    "api": version["version"],
    "catalogs": ["models", "scenarios", "parameter_sets", "control_sets"],
    "prediction_id": prediction["id"],
    "risk_band": prediction["risk_band"],
    "status": "PASS",
})
print("V12 RELEASE HARDENING SMOKE TEST: PASS")

