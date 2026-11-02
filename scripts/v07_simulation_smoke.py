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
    value = headers.get("ETag")
    if not value:
        raise SystemExit("FAIL: ETag response header is missing")
    return value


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

status, _, capabilities = call("GET", "/api/v1/simulation-capabilities", headers=read_headers)
expect("read capabilities", status, 200, capabilities)
if capabilities["active_modes"] != ["deterministic"]:
    raise SystemExit("FAIL: deterministic execution capability is missing")
for name in ("monte_carlo", "controls"):
    if capabilities["foundations"][name]["executable"] is not False:
        raise SystemExit(f"FAIL: {name} incorrectly claims executable support")
if capabilities["foundations"]["ml"]["inference"] is not False:
    raise SystemExit("FAIL: ML incorrectly claims inference support")

status, headers, model = call(
    "POST",
    "/api/v1/models",
    {"name": f"V07 Simulation {int(time.time())}", "description": "V07 smoke model"},
    write_headers,
)
expect("create model", status, 201, model)
model_id = model["id"]
etag = require_etag(headers)

components = []
for external_key, name, criticality in (
    ("v07-source", "V07 Source", "critical"),
    ("v07-target", "V07 Target", "high"),
):
    status, headers, component = call(
        "POST",
        f"/api/v1/models/{model_id}/components",
        {
            "external_key": external_key,
            "name": name,
            "component_type": "application",
            "criticality": criticality,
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
        "delay_steps": 1,
    },
    {**write_headers, "If-Match": etag},
)
expect("create dependency", status, 201, dependency)
etag = require_etag(headers)

status, headers, report = call(
    "POST", f"/api/v1/models/{model_id}/validate", {}, write_headers
)
expect("validate model", status, 200, report)
etag = require_etag(headers)
status, headers, submitted = call(
    "POST",
    f"/api/v1/models/{model_id}/submit",
    {},
    {**write_headers, "If-Match": etag},
)
expect("submit model", status, 200, submitted)
etag = require_etag(headers)
status, headers, published = call(
    "POST",
    f"/api/v1/models/{model_id}/publish",
    {},
    {**write_headers, "If-Match": etag},
)
expect("publish model", status, 200, published)

status, headers, scenario = call(
    "POST",
    "/api/v1/scenarios",
    {
        "name": f"V07 Outage {int(time.time())}",
        "description": "Synthetic deterministic cascade",
        "model_id": model_id,
        "seeds": [
            {"component_id": components[0]["id"], "initial_state": "failed", "start_step": 0}
        ],
        "recoveries": [
            {
                "component_id": components[0]["id"],
                "recovery_start_delay_steps": 2,
                "recovery_time_steps": 1,
            }
        ],
    },
    write_headers,
)
expect("create scenario", status, 201, scenario)
scenario_etag = require_etag(headers)
status, _, scenario = call(
    "POST",
    f"/api/v1/scenarios/{scenario['scenario_id']}/versions/{scenario['version_id']}/publish",
    {},
    {**write_headers, "If-Match": scenario_etag},
)
expect("publish scenario", status, 200, scenario)

status, headers, parameter_set = call(
    "POST",
    "/api/v1/parameter-sets",
    {
        "model_id": model_id,
        "name": f"V07 Deterministic {int(time.time())}",
        "mode": "deterministic",
        "max_steps": 6,
        "step_duration_minutes": 5,
        "parameters": {"propagation_threshold": "0.5"},
    },
    write_headers,
)
expect("create parameter set", status, 201, parameter_set)
parameter_etag = require_etag(headers)
status, _, parameter_set = call(
    "POST",
    f"/api/v1/parameter-sets/{parameter_set['id']}/publish",
    {},
    {**write_headers, "If-Match": parameter_etag},
)
expect("publish parameter set", status, 200, parameter_set)

run_payload = {
    "scenario_version_id": scenario["version_id"],
    "parameter_set_version_id": parameter_set["id"],
    "control_set_id": None,
    "master_seed": 7007,
    "include_trace": True,
}
run_headers = {**write_headers, "Idempotency-Key": f"v07-smoke-{int(time.time())}"}
status, _, accepted = call("POST", "/api/v1/simulation-runs", run_payload, run_headers)
expect("create simulation run", status, 202, accepted)
run_id = accepted["run_id"]
status, _, repeated = call("POST", "/api/v1/simulation-runs", run_payload, run_headers)
expect("repeat idempotent request", status, 202, repeated)
if repeated["run_id"] != run_id:
    raise SystemExit("FAIL: idempotent request created a second run")

run = None
for _ in range(20):
    status, _, run = call("GET", f"/api/v1/simulation-runs/{run_id}", headers=read_headers)
    expect("read simulation run", status, 200, run)
    if run["status"] in {"completed", "failed", "cancelled"}:
        break
    time.sleep(0.5)
if run["status"] != "completed":
    raise SystemExit(f"FAIL: simulation finished with status={run['status']} error={run.get('error')}")

status, _, result = call("GET", f"/api/v1/simulation-runs/{run_id}/result", headers=read_headers)
expect("read result", status, 200, result)
if result["schema_version"] != "1.1" or result["impact_method_version"] != "IMPACT-1.0":
    raise SystemExit("FAIL: result contract version is incorrect")
if result["monte_carlo"] is not None or not result["ml_features"]["synthetic_only"]:
    raise SystemExit("FAIL: foundation metadata is incorrect")
if result["aggregates"]["impacted_component_count"] != 2:
    raise SystemExit("FAIL: cascade did not impact both components")

status, _, trace = call(
    "GET", f"/api/v1/simulation-runs/{run_id}/cascade-trace", headers=read_headers
)
expect("read cascade trace", status, 200, trace)
if not trace["events"]:
    raise SystemExit("FAIL: cascade trace is empty")

status, _, approval = call(
    "POST",
    f"/api/v1/simulation-runs/{run_id}/publication/approve",
    {"decision_note": "V07 smoke approval"},
    write_headers,
)
expect("approve result", status, 200, approval)
if approval["status"] != "approved":
    raise SystemExit("FAIL: result publication was not approved")

status, _, body = call("POST", "/api/v1/auth/logout", headers=write_headers)
expect("logout", status, 204, body)
print(
    {
        "model_id": model_id,
        "scenario_version_id": scenario["version_id"],
        "parameter_set_id": parameter_set["id"],
        "run_id": run_id,
        "impact_score": result["impact_score"],
        "trace_events": len(trace["events"]),
    }
)
print("V07 DETERMINISTIC SIMULATION SMOKE TEST: PASS")
