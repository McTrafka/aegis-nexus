import getpass
import json
import sys
import urllib.error
import urllib.request
from http.cookies import SimpleCookie


BASE = "http://127.0.0.1:8000"
USERNAME = "aegisadmin"


def call(method, path, payload=None, headers=None):
    request_headers = {"Accept": "application/json"}
    request_headers.update(headers or {})
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
        request_headers["Content-Type"] = "application/json"
    request = urllib.request.Request(
        BASE + path,
        data=data,
        headers=request_headers,
        method=method,
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            raw = response.read().decode()
            return response.status, response.headers, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode()
        return exc.code, exc.headers, json.loads(raw) if raw else None


def expect(label, actual, expected, body):
    if actual != expected:
        print(f"FAIL {label}: expected={expected} actual={actual}")
        print(json.dumps(body, indent=2, ensure_ascii=False))
        sys.exit(1)
    print(f"PASS {label}: {actual}")


def require_etag(headers):
    etag = headers.get("ETag")
    if not etag:
        raise SystemExit("FAIL: ETag response header is missing")
    return etag


password = getpass.getpass("Admin password: ")
status, headers, body = call(
    "POST",
    "/api/v1/auth/login",
    {"username": USERNAME, "password": password},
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

status, headers, model = call(
    "POST",
    "/api/v1/models",
    {"name": "V06 Synthetic Lifecycle", "description": "Lifecycle smoke model"},
    write_headers,
)
expect("create draft", status, 201, model)
model_id = model["id"]
etag = require_etag(headers)

status, _, conflict = call(
    "PATCH",
    f"/api/v1/models/{model_id}",
    {"description": "stale write must fail"},
    {**write_headers, "If-Match": '"stale"'},
)
expect("reject stale ETag", status, 409, conflict)
if conflict.get("code") != "resource.version_conflict":
    raise SystemExit("FAIL: stale write returned the wrong problem code")

components = []
for external_key, name in (
    ("v06-source", "V06 Source"),
    ("v06-target", "V06 Target"),
):
    status, headers, component = call(
        "POST",
        f"/api/v1/models/{model_id}/components",
        {
            "external_key": external_key,
            "name": name,
            "component_type": "application",
            "criticality": "high",
            "capacity": 100,
        },
        {**write_headers, "If-Match": etag},
    )
    expect(f"create component {external_key}", status, 201, component)
    etag = require_etag(headers)
    components.append(component)

status, headers, dependency = call(
    "POST",
    f"/api/v1/models/{model_id}/dependencies",
    {
        "provider_id": components[0]["id"],
        "dependent_id": components[1]["id"],
        "dependency_type": "hard",
        "weight": 1,
        "propagation_probability": 1,
        "delay_steps": 0,
    },
    {**write_headers, "If-Match": etag},
)
expect("create dependency", status, 201, dependency)
etag = require_etag(headers)

status, headers, report = call(
    "POST",
    f"/api/v1/models/{model_id}/validate",
    {},
    write_headers,
)
expect("validate draft", status, 200, report)
if report["status"] != "valid" or report["counts"]["components"] != 2:
    raise SystemExit("FAIL: draft validation report is incorrect")
etag = require_etag(headers)

status, headers, submitted = call(
    "POST",
    f"/api/v1/models/{model_id}/submit",
    {},
    {**write_headers, "If-Match": etag},
)
expect("submit draft", status, 200, submitted)
if submitted["status"] != "validating":
    raise SystemExit("FAIL: submitted model is not validating")
etag = require_etag(headers)

status, _, immutable = call(
    "PATCH",
    f"/api/v1/models/{model_id}",
    {"description": "submitted mutation must fail"},
    {**write_headers, "If-Match": etag},
)
expect("reject submitted mutation", status, 409, immutable)

status, headers, published = call(
    "POST",
    f"/api/v1/models/{model_id}/publish",
    {},
    {**write_headers, "If-Match": etag},
)
expect("publish submitted model", status, 200, published)
if published["status"] != "published" or len(published["checksum"] or "") != 64:
    raise SystemExit("FAIL: published model metadata is incorrect")
published_etag = require_etag(headers)

status, _, immutable = call(
    "POST",
    f"/api/v1/models/{model_id}/components",
    {
        "external_key": "forbidden",
        "name": "Forbidden",
        "component_type": "application",
        "criticality": "low",
    },
    {**write_headers, "If-Match": published_etag},
)
expect("reject published mutation", status, 409, immutable)

status, headers, version = call(
    "POST",
    f"/api/v1/models/{model_id}/versions",
    {},
    {**write_headers, "If-Match": published_etag},
)
expect("create next draft version", status, 201, version)
if version["status"] != "draft" or version["version_no"] <= published["version_no"]:
    raise SystemExit("FAIL: cloned model version metadata is incorrect")
version_id = version["id"]

status, _, cloned_components = call(
    "GET",
    f"/api/v1/models/{version_id}/components",
    headers=read_headers,
)
expect("read cloned components", status, 200, cloned_components)
status, _, cloned_dependencies = call(
    "GET",
    f"/api/v1/models/{version_id}/dependencies",
    headers=read_headers,
)
expect("read cloned dependencies", status, 200, cloned_dependencies)
if cloned_components["total"] != 2 or cloned_dependencies["total"] != 1:
    raise SystemExit("FAIL: cloned version content counts are incorrect")

status, headers, archived = call(
    "POST",
    f"/api/v1/models/{model_id}/archive",
    {},
    {**write_headers, "If-Match": published_etag},
)
expect("archive published model", status, 200, archived)
if archived["status"] != "archived":
    raise SystemExit("FAIL: model was not archived")
require_etag(headers)

status, _, body = call(
    "POST",
    "/api/v1/auth/logout",
    headers=write_headers,
)
expect("logout", status, 204, body)
print({
    "published_model_id": model_id,
    "new_draft_model_id": version_id,
    "published_version": published["version_no"],
    "new_draft_version": version["version_no"],
})
print("V06 MODEL LIFECYCLE SMOKE TEST: PASS")
