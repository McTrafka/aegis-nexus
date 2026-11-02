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
        with urllib.request.urlopen(request, timeout=30) as response:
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


def etag(headers):
    value = headers.get("ETag")
    if not value:
        raise SystemExit("FAIL: ETag response header is missing")
    return value


def wait_for_run(run_id, read_headers):
    for _ in range(40):
        status, _, run = call("GET", f"/api/v1/simulation-runs/{run_id}", headers=read_headers)
        expect("read Monte Carlo run", status, 200, run)
        if run["status"] in {"completed", "failed", "cancelled"}:
            return run
        time.sleep(0.5)
    raise SystemExit("FAIL: Monte Carlo run timed out")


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
if capabilities["active_modes"] != ["deterministic", "monte_carlo"]:
    raise SystemExit("FAIL: Monte Carlo execution capability is missing")
if capabilities["foundations"]["monte_carlo"]["executable"] is not True:
    raise SystemExit("FAIL: Monte Carlo is not marked executable")
if capabilities["foundations"]["controls"]["executable"] is not False:
    raise SystemExit("FAIL: controls incorrectly claim executable support")

stamp = int(time.time())
status, headers, model = call(
    "POST",
    "/api/v1/models",
    {"name": f"V08 Monte Carlo {stamp}", "description": "V08 smoke model"},
    write_headers,
)
expect("create model", status, 201, model)
model_id = model["id"]
model_etag = etag(headers)

components = []
for external_key, name, criticality in (
    ("v08-source", "V08 Source", "critical"),
    ("v08-target", "V08 Target", "high"),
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
        {**write_headers, "If-Match": model_etag},
    )
    expect(f"create component {external_key}", status, 201, component)
    model_etag = etag(headers)
    components.append(component)

status, headers, dependency = call(
    "POST",
    f"/api/v1/models/{model_id}/dependencies",
    {
        "provider_id": components[0]["id"],
        "dependent_id": components[1]["id"],
        "dependency_type": "hard",
        "weight": 1,
        "propagation_probability": "0.7",
        "delay_steps": 1,
    },
    {**write_headers, "If-Match": model_etag},
)
expect("create dependency", status, 201, dependency)
model_etag = etag(headers)

status, headers, report = call("POST", f"/api/v1/models/{model_id}/validate", {}, write_headers)
expect("validate model", status, 200, report)
model_etag = etag(headers)
status, headers, submitted = call(
    "POST",
    f"/api/v1/models/{model_id}/submit",
    {},
    {**write_headers, "If-Match": model_etag},
)
expect("submit model", status, 200, submitted)
model_etag = etag(headers)
status, _, published = call(
    "POST",
    f"/api/v1/models/{model_id}/publish",
    {},
    {**write_headers, "If-Match": model_etag},
)
expect("publish model", status, 200, published)

status, headers, scenario = call(
    "POST",
    "/api/v1/scenarios",
    {
        "name": f"V08 Probabilistic Outage {stamp}",
        "description": "Seed and common-cause sampling",
        "model_id": model_id,
        "seeds": [
            {
                "component_id": components[0]["id"],
                "initial_state": "failed",
                "start_step": 0,
                "initial_failure_probability": "0.35",
            }
        ],
        "recoveries": [
            {
                "component_id": components[0]["id"],
                "recovery_start_delay_steps": 2,
                "recovery_time_steps": 1,
            },
            {
                "component_id": components[1]["id"],
                "recovery_start_delay_steps": 2,
                "recovery_time_steps": 1,
            },
        ],
        "common_cause_events": [
            {
                "external_key": "v08-power-loss",
                "name": "V08 Power Loss",
                "start_step": 1,
                "conditional_probability": "0.4",
                "shock_strength": "1",
                "target_component_ids": [components[1]["id"]],
            }
        ],
    },
    write_headers,
)
expect("create probabilistic scenario", status, 201, scenario)
scenario_etag = etag(headers)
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
        "name": f"V08 Monte Carlo 200 {stamp}",
        "mode": "monte_carlo",
        "max_steps": 6,
        "step_duration_minutes": 5,
        "monte_carlo_iterations": 200,
        "parameters": {},
    },
    write_headers,
)
expect("create Monte Carlo parameter set", status, 201, parameter_set)
parameter_etag = etag(headers)
status, _, parameter_set = call(
    "POST",
    f"/api/v1/parameter-sets/{parameter_set['id']}/publish",
    {},
    {**write_headers, "If-Match": parameter_etag},
)
expect("publish Monte Carlo parameter set", status, 200, parameter_set)

run_payload = {
    "scenario_version_id": scenario["version_id"],
    "parameter_set_version_id": parameter_set["id"],
    "control_set_id": None,
    "master_seed": 8080,
    "include_trace": True,
}
idempotency = f"v08-monte-carlo-{stamp}"
run_headers = {**write_headers, "Idempotency-Key": idempotency}
status, _, accepted = call("POST", "/api/v1/simulation-runs", run_payload, run_headers)
expect("create Monte Carlo run", status, 202, accepted)
run_id = accepted["run_id"]
status, _, repeated = call("POST", "/api/v1/simulation-runs", run_payload, run_headers)
expect("repeat idempotent request", status, 202, repeated)
if repeated["run_id"] != run_id:
    raise SystemExit("FAIL: idempotent request created a second run")

run = wait_for_run(run_id, read_headers)
if run["status"] != "completed" or run["iterations_completed"] != 200:
    raise SystemExit(f"FAIL: Monte Carlo status is incorrect: {run}")

status, _, result = call("GET", f"/api/v1/simulation-runs/{run_id}/result", headers=read_headers)
expect("read Monte Carlo result", status, 200, result)
monte_carlo = result.get("monte_carlo") or {}
quantiles = monte_carlo.get("quantiles") or {}
interval = monte_carlo.get("confidence_interval_95") or {}
if monte_carlo.get("iterations") != 200:
    raise SystemExit("FAIL: Monte Carlo iteration count is missing")
if not float(quantiles["p50"]) <= float(quantiles["p90"]) <= float(quantiles["p95"]):
    raise SystemExit("FAIL: Monte Carlo quantiles are not ordered")
if not float(interval["lower"]) <= float(result["impact_score"]) <= float(interval["upper"]):
    raise SystemExit("FAIL: mean impact score is outside its confidence interval")

status, _, trace = call(
    "GET", f"/api/v1/simulation-runs/{run_id}/cascade-trace", headers=read_headers
)
expect("read representative trace", status, 200, trace)
if not trace["events"]:
    raise SystemExit("FAIL: representative Monte Carlo trace is empty")

second_headers = {**write_headers, "Idempotency-Key": f"v08-reproducible-{stamp}"}
status, _, second = call("POST", "/api/v1/simulation-runs", run_payload, second_headers)
expect("create reproducibility run", status, 202, second)
second_run = wait_for_run(second["run_id"], read_headers)
if second_run["status"] != "completed":
    raise SystemExit(f"FAIL: reproducibility run failed: {second_run}")
status, _, second_result = call(
    "GET", f"/api/v1/simulation-runs/{second['run_id']}/result", headers=read_headers
)
expect("read reproducibility result", status, 200, second_result)
if (
    second_result["impact_score"] != result["impact_score"]
    or second_result["monte_carlo"] != result["monte_carlo"]
):
    raise SystemExit("FAIL: identical master_seed did not reproduce the result")

status, _, approval = call(
    "POST",
    f"/api/v1/simulation-runs/{run_id}/publication/approve",
    {"decision_note": "V08 Monte Carlo smoke approval"},
    write_headers,
)
expect("approve result", status, 200, approval)

status, _, body = call("POST", "/api/v1/auth/logout", headers=write_headers)
expect("logout", status, 204, body)
print(
    {
        "model_id": model_id,
        "scenario_version_id": scenario["version_id"],
        "parameter_set_id": parameter_set["id"],
        "run_id": run_id,
        "iterations": monte_carlo["iterations"],
        "impact_score": result["impact_score"],
        "p95": quantiles["p95"],
        "trace_events": len(trace["events"]),
    }
)
print("V08 MONTE CARLO SMOKE TEST: PASS")
