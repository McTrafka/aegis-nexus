import getpass
import json
from pathlib import Path
import secrets
import sys
import urllib.error
import urllib.request
from http.cookies import SimpleCookie


BASE = "http://127.0.0.1:8000"
USERNAME = "aegisadmin"
SAMPLE = Path("/tmp/v05_valid_infrastructure.json")


def call(method, path, payload=None, headers=None, raw_body=None):
    request_headers = {"Accept": "application/json"}
    request_headers.update(headers or {})
    data = raw_body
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

boundary = "----AegisNexus" + secrets.token_hex(12)
filename = SAMPLE.name
content = SAMPLE.read_bytes()
multipart = (
    f"--{boundary}\r\n"
    f'Content-Disposition: form-data; name="files"; filename="{filename}"\r\n'
    "Content-Type: application/json\r\n\r\n"
).encode() + content + f"\r\n--{boundary}--\r\n".encode()

upload_headers = {
    **write_headers,
    "Content-Type": f"multipart/form-data; boundary={boundary}",
}
status, _, uploaded = call(
    "POST",
    "/api/v1/imports",
    headers=upload_headers,
    raw_body=multipart,
)
expect("upload JSON", status, 201, uploaded)
import_id = uploaded["import_id"]

status, _, validated = call(
    "POST",
    f"/api/v1/imports/{import_id}/validate",
    headers=write_headers,
)
expect("validate import", status, 202, validated)
if validated["validation_status"] != "valid" or validated["issue_count"] != 0:
    print(json.dumps(validated, indent=2, ensure_ascii=False))
    raise SystemExit("FAIL: expected valid import")

status, _, preview = call(
    "GET",
    f"/api/v1/imports/{import_id}/preview",
    headers=read_headers,
)
expect("preview import", status, 200, preview)
summary = preview["validation_report"]["summary"]
print({
    "components": summary["components"],
    "dependencies": summary["dependencies"],
    "business_services": summary["business_services"],
})

status, _, committed = call(
    "POST",
    f"/api/v1/imports/{import_id}/commit",
    headers=write_headers,
)
expect("commit import", status, 201, committed)
print({
    "import_id": import_id,
    "model_id": committed["model_id"],
    "model_status": committed["model_status"],
})

status, _, body = call(
    "POST",
    "/api/v1/auth/logout",
    headers=write_headers,
)
expect("logout", status, 204, body)
print("V05 IMPORT SMOKE TEST: PASS")
