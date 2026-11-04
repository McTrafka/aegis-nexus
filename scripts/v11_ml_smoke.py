import getpass
import json
import sys
import time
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


status, _, body = call("GET", "/ui/")
expect("read web UI", status, 200, body)
if b"ML Registry" not in body:
    raise SystemExit("FAIL: V11 ML UI signature is missing")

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
write_headers = {"Cookie": cookie_header, "X-CSRF-Token": cookies["aegis_csrf"].value}

status, _, body = call("GET", "/api/v1/ml-capabilities", headers=read_headers)
expect("read ML capabilities", status, 200, body)
capabilities = decode(body)
if not capabilities["synthetic_only"] or not capabilities["local_execution"]:
    raise SystemExit("FAIL: local synthetic-only guard is not active")
if capabilities["cloud_services"]:
    raise SystemExit("FAIL: cloud service use must remain disabled")

status, _, body = call("GET", "/api/v1/simulation-runs?limit=200", headers=read_headers)
expect("list simulation runs", status, 200, body)
completed = [item for item in decode(body)["items"] if item["status"] == "completed"]
if len(completed) < 4:
    raise SystemExit("FAIL: at least four completed synthetic runs are required")

suffix = int(time.time())
status, _, body = call(
    "POST", "/api/v1/ml/datasets",
    {"name": f"V11 Synthetic Dataset {suffix}", "max_runs": 200}, write_headers,
)
expect("create synthetic dataset", status, 201, body)
dataset = decode(body)
if dataset["validation_status"] != "synthetic_only" or dataset["row_count"] < 4:
    raise SystemExit("FAIL: invalid dataset provenance")

status, _, body = call(
    "POST", "/api/v1/ml/models/train",
    {"dataset_id": dataset["id"], "name": f"V11 Local Risk Model {suffix}", "alpha": 1.0},
    write_headers,
)
expect("train local model", status, 201, body)
model = decode(body)
if model["status"] != "draft" or model["metrics"]["validation"] != "leave_one_out":
    raise SystemExit("FAIL: model validation metadata mismatch")

status, _, body = call(
    "POST", f"/api/v1/ml/models/{model['id']}/publish", headers=write_headers
)
expect("publish local model", status, 200, body)
published = decode(body)
if published["status"] != "published":
    raise SystemExit("FAIL: model was not published")

prediction_payload = {"run_id": completed[0]["id"]}
status, _, body = call(
    "POST", f"/api/v1/ml/models/{model['id']}/predictions", prediction_payload, write_headers,
)
expect("create synthetic prediction", status, 201, body)
prediction = decode(body)
if not 0 <= prediction["predicted_impact_score"] <= 100:
    raise SystemExit("FAIL: prediction is outside the supported range")
if prediction["validation_status"] != "synthetic_only":
    raise SystemExit("FAIL: prediction provenance mismatch")

status, _, repeated_body = call(
    "POST", f"/api/v1/ml/models/{model['id']}/predictions", prediction_payload, write_headers,
)
expect("repeat idempotent prediction", status, 201, repeated_body)
if decode(repeated_body)["id"] != prediction["id"]:
    raise SystemExit("FAIL: repeated prediction created a duplicate")

status, _, body = call("GET", "/api/v1/ml/models?limit=50", headers=read_headers)
expect("list ML models", status, 200, body)
if not any(item["id"] == model["id"] for item in decode(body)["items"]):
    raise SystemExit("FAIL: trained model is absent from registry")

status, _, body = call("POST", "/api/v1/auth/logout", headers=write_headers)
expect("logout", status, 204, body)
print({
    "dataset_id": dataset["id"], "dataset_rows": dataset["row_count"],
    "model_id": model["id"], "algorithm": model["algorithm"],
    "mae": model["metrics"]["mae"], "prediction_id": prediction["id"],
    "predicted_impact_score": prediction["predicted_impact_score"],
    "risk_band": prediction["risk_band"],
})
print("V11 LOCAL SYNTHETIC-ONLY ML SMOKE TEST: PASS")
