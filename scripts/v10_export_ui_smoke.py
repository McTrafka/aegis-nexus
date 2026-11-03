import getpass
from hashlib import sha256
import json
import sys
import urllib.error
import urllib.request
from http.cookies import SimpleCookie


BASE = "http://127.0.0.1:8000"
USERNAME = "aegisadmin"


def call(method, path, payload=None, headers=None):
    request_headers = {"Accept": "application/json", **(headers or {})}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
        request_headers["Content-Type"] = "application/json"
    request = urllib.request.Request(BASE + path, data=data, headers=request_headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, response.headers, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers, exc.read()


def expect(label, actual, expected, body=b""):
    if actual != expected:
        print(f"FAIL {label}: expected={expected} actual={actual}")
        print(body.decode(errors="replace"))
        sys.exit(1)
    print(f"PASS {label}: {actual}")


def decode_json(body):
    return json.loads(body.decode()) if body else None


def verify_digest(label, headers, body):
    expected = headers.get("X-Content-SHA256")
    actual = sha256(body).hexdigest()
    if not expected or expected != actual:
        raise SystemExit(f"FAIL {label}: export checksum mismatch")


status, _, ui = call("GET", "/ui/")
expect("read web UI", status, 200, ui)
if b"AEGIS NEXUS" not in ui:
    raise SystemExit("FAIL: web UI signature is missing")

status, _, contract_body = call("GET", "/api/v1/api-contract")
expect("read API contract", status, 200, contract_body)
contract = decode_json(contract_body)
if contract != {"version": "1.0", "status": "frozen", "openapi_url": "/api/openapi.json"}:
    raise SystemExit(f"FAIL: unexpected API contract: {contract}")

password = getpass.getpass("Admin password: ")
status, headers, body = call(
    "POST", "/api/v1/auth/login", {"username": USERNAME, "password": password}
)
password = None
expect("login", status, 204, body)

cookies = {}
for header in headers.get_all("Set-Cookie", []):
    parsed = SimpleCookie()
    parsed.load(header)
    cookies.update(parsed)
if "aegis_session" not in cookies or "aegis_csrf" not in cookies:
    raise SystemExit("FAIL: authentication cookies missing")

cookie_header = "; ".join(f"{name}={value.value}" for name, value in cookies.items())
read_headers = {"Cookie": cookie_header}
write_headers = {
    "Cookie": cookie_header,
    "X-CSRF-Token": cookies["aegis_csrf"].value,
}

status, _, body = call("GET", "/api/v1/simulation-runs?limit=200", headers=read_headers)
expect("list simulation runs", status, 200, body)
runs = decode_json(body)["items"]
completed = [item for item in runs if item["status"] == "completed"]
pair = None
for baseline in completed:
    if baseline["control_set_id"] is not None:
        continue
    identity = tuple(
        baseline[key]
        for key in (
            "model_id",
            "scenario_version_id",
            "parameter_set_version_id",
            "master_seed",
            "iteration_count",
        )
    )
    for treated in completed:
        treated_identity = tuple(
            treated[key]
            for key in (
                "model_id",
                "scenario_version_id",
                "parameter_set_version_id",
                "master_seed",
                "iteration_count",
            )
        )
        if treated["control_set_id"] is not None and treated_identity == identity:
            pair = (baseline, treated)
            break
    if pair:
        break
if pair is None:
    raise SystemExit("FAIL: no completed V09 baseline/treated pair; run the V09 smoke test first")

baseline, treated = pair
for export_format in ("json", "csv"):
    status, export_headers, export_body = call(
        "GET",
        f"/api/v1/simulation-runs/{treated['id']}/export?format={export_format}",
        headers=read_headers,
    )
    expect(f"export result {export_format.upper()}", status, 200, export_body)
    verify_digest(f"result {export_format}", export_headers, export_body)
    if export_format == "json":
        if decode_json(export_body)["document"]["run_id"] != treated["id"]:
            raise SystemExit("FAIL: JSON export contains the wrong run")
    elif not export_body.startswith(b"record_type,entity_id,metric,value\n"):
        raise SystemExit("FAIL: CSV export schema mismatch")

comparison_payload = {
    "baseline_run_id": baseline["id"],
    "treated_run_id": treated["id"],
}
status, _, comparison_body = call(
    "POST", "/api/v1/simulation-comparisons", comparison_payload, write_headers
)
expect("compare baseline and treated", status, 200, comparison_body)
comparison = decode_json(comparison_body)
if not comparison["paired"]:
    raise SystemExit("FAIL: comparison is not paired")

for export_format in ("json", "csv"):
    status, export_headers, export_body = call(
        "POST",
        f"/api/v1/simulation-comparisons/export?format={export_format}",
        comparison_payload,
        write_headers,
    )
    expect(f"export comparison {export_format.upper()}", status, 200, export_body)
    verify_digest(f"comparison {export_format}", export_headers, export_body)

status, _, body = call("POST", "/api/v1/auth/logout", headers=write_headers)
expect("logout", status, 204, body)
print(
    {
        "api_contract": contract["version"],
        "baseline_run_id": baseline["id"],
        "treated_run_id": treated["id"],
        "absolute_reduction": comparison["impact_score"]["absolute_reduction"],
        "exports": ["result.json", "result.csv", "comparison.json", "comparison.csv"],
    }
)
print("V10 EXPORT, API CONTRACT AND UI SMOKE TEST: PASS")
