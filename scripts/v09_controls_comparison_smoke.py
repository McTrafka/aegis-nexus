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


def require_etag(headers):
    value = headers.get("ETag")
    if not value:
        raise SystemExit("FAIL: ETag response header is missing")
    return value


def wait_for_run(run_id, read_headers):
    for _ in range(40):
        status, _, run = call("GET", f"/api/v1/simulation-runs/{run_id}", headers=read_headers)
        expect("read simulation run", status, 200, run)
        if run["status"] in {"completed", "failed", "cancelled"}:
            return run
        time.sleep(0.5)
    raise SystemExit("FAIL: simulation run timed out")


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
if capabilities["foundations"]["controls"]["executable"] is not True:
    raise SystemExit("FAIL: control execution capability is missing")
if capabilities["foundations"]["comparison"]["executable"] is not True:
    raise SystemExit("FAIL: comparison capability is missing")

stamp = int(time.time())
status, headers, model = call(
    "POST",
    "/api/v1/models",
    {"name": f"V09 Controls {stamp}", "description": "V09 comparison smoke model"},
    write_headers,
)
expect("create model", status, 201, model)
model_id = model["id"]
model_etag = require_etag(headers)

components = []
for external_key, name, criticality in (
    ("v09-source", "V09 Source", "critical"),
    ("v09-target", "V09 Target", "high"),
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
    model_etag = require_etag(headers)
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
    {**write_headers, "If-Match": model_etag},
)
expect("create dependency", status, 201, dependency)

status, headers, report = call("POST", f"/api/v1/models/{model_id}/validate", {}, write_headers)
expect("validate model", status, 200, report)
model_etag = require_etag(headers)
status, headers, submitted = call(
    "POST", f"/api/v1/models/{model_id}/submit", {}, {**write_headers, "If-Match": model_etag}
)
expect("submit model", status, 200, submitted)
model_etag = require_etag(headers)
status, _, published = call(
    "POST", f"/api/v1/models/{model_id}/publish", {}, {**write_headers, "If-Match": model_etag}
)
expect("publish model", status, 200, published)

status, headers, scenario = call(
    "POST",
    "/api/v1/scenarios",
    {
        "name": f"V09 Controlled Outage {stamp}",
        "description": "High-probability source outage",
        "model_id": model_id,
        "seeds": [
            {
                "component_id": components[0]["id"],
                "initial_state": "failed",
                "start_step": 0,
                "initial_failure_probability": "0.8",
            }
        ],
        "recoveries": [
            {
                "component_id": components[0]["id"],
                "recovery_start_delay_steps": 3,
                "recovery_time_steps": 2,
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
        "name": f"V09 Monte Carlo {stamp}",
        "mode": "monte_carlo",
        "max_steps": 8,
        "step_duration_minutes": 5,
        "monte_carlo_iterations": 200,
        "parameters": {},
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

status, headers, control = call(
    "POST",
    "/api/v1/protective-controls",
    {
        "name": f"V09 Preventive Control {stamp}",
        "control_type": "preventive",
        "description": "Reduce source failure probability",
    },
    write_headers,
)
expect("create protective control", status, 201, control)
control_etag = require_etag(headers)
status, _, control = call(
    "POST",
    f"/api/v1/protective-controls/{control['id']}/publish",
    {},
    {**write_headers, "If-Match": control_etag},
)
expect("publish protective control", status, 200, control)

status, headers, control_set = call(
    "POST",
    "/api/v1/control-sets",
    {
        "model_id": model_id,
        "name": f"V09 Treated Set {stamp}",
        "effects": [
            {
                "protective_control_id": control["id"],
                "target_type": "component",
                "target_id": components[0]["id"],
                "parameter_name": "failure_probability_multiplier",
                "multiplier": "0.25",
            }
        ],
    },
    write_headers,
)
expect("create control set", status, 201, control_set)
control_set_etag = require_etag(headers)
status, _, control_set = call(
    "POST",
    f"/api/v1/control-sets/{control_set['id']}/publish",
    {},
    {**write_headers, "If-Match": control_set_etag},
)
expect("publish control set", status, 200, control_set)

base_payload = {
    "scenario_version_id": scenario["version_id"],
    "parameter_set_version_id": parameter_set["id"],
    "master_seed": 9090,
    "include_trace": True,
}
status, _, baseline = call(
    "POST",
    "/api/v1/simulation-runs",
    {**base_payload, "control_set_id": None},
    {**write_headers, "Idempotency-Key": f"v09-baseline-{stamp}"},
)
expect("create baseline run", status, 202, baseline)
baseline_run = wait_for_run(baseline["run_id"], read_headers)
if baseline_run["status"] != "completed":
    raise SystemExit(f"FAIL: baseline run failed: {baseline_run}")

status, _, treated = call(
    "POST",
    "/api/v1/simulation-runs",
    {**base_payload, "control_set_id": control_set["id"]},
    {**write_headers, "Idempotency-Key": f"v09-treated-{stamp}"},
)
expect("create treated run", status, 202, treated)
treated_run = wait_for_run(treated["run_id"], read_headers)
if treated_run["status"] != "completed":
    raise SystemExit(f"FAIL: treated run failed: {treated_run}")

status, _, baseline_result = call(
    "GET", f"/api/v1/simulation-runs/{baseline['run_id']}/result", headers=read_headers
)
expect("read baseline result", status, 200, baseline_result)
status, _, treated_result = call(
    "GET", f"/api/v1/simulation-runs/{treated['run_id']}/result", headers=read_headers
)
expect("read treated result", status, 200, treated_result)
if treated_result["control_set"]["id"] != control_set["id"]:
    raise SystemExit("FAIL: treated result does not identify the control set")
if not treated_result["parameter_provenance"][0]["matched"]:
    raise SystemExit("FAIL: control effect did not match the scenario parameter")

status, _, comparison = call(
    "POST",
    "/api/v1/simulation-comparisons",
    {"baseline_run_id": baseline["run_id"], "treated_run_id": treated["run_id"]},
    write_headers,
)
expect("compare baseline and treated", status, 200, comparison)
if comparison["method_version"] != "PAIRED-SEED-1.0" or not comparison["paired"]:
    raise SystemExit("FAIL: comparison is not paired")
if not comparison["impact_score"]["improved"]:
    raise SystemExit("FAIL: protective control did not reduce simulated impact")

status, _, approval = call(
    "POST",
    f"/api/v1/simulation-runs/{treated['run_id']}/publication/approve",
    {"decision_note": "V09 treated result smoke approval"},
    write_headers,
)
expect("approve treated result", status, 200, approval)

status, _, body = call("POST", "/api/v1/auth/logout", headers=write_headers)
expect("logout", status, 204, body)
print(
    {
        "baseline_run_id": baseline["run_id"],
        "treated_run_id": treated["run_id"],
        "control_set_id": control_set["id"],
        "baseline_impact": comparison["impact_score"]["baseline"],
        "treated_impact": comparison["impact_score"]["treated"],
        "absolute_reduction": comparison["impact_score"]["absolute_reduction"],
        "relative_reduction_percent": comparison["impact_score"][
            "relative_reduction_percent"
        ],
    }
)
print("V09 CONTROLS AND PAIRED COMPARISON SMOKE TEST: PASS")
