"""Pilot chain E2E against a REAL API and PostgreSQL 17 (scripts/run_pilot_chain_real_stack.sh).

One end-to-end path of the first pilot, with synthetic data only:
  import of an infrastructure package (upload -> validate -> preview -> commit)
  -> model validate -> submit (Modeler) -> publish (Admin)
  -> scenario and parameter sets (Analyst), published by Admin
  -> deterministic run
  -> Monte Carlo with a fixed master_seed, repeated: identical result
  -> protective control and control set, treated Monte Carlo run with the same seed
  -> paired comparison (baseline vs treated): the control reduces the simulated impact
  -> result publication approval (Admin), result and comparison exports (JSON/CSV, sha256)
  -> risk linked to the model, the treated run and the affected asset; 5x5 assessment,
     response action, risk dashboard.

Only operations of the frozen runtime OpenAPI are used: every call goes through ``api()``,
which refuses an operation that is not in OPERATIONS, and backend/tests/test_pilot_chain_contract.py
checks that OPERATIONS is a subset of backend/src/aegis_nexus/openapi-v1.8.json.
No worker, no external-dataset training, no LLM, no ML call.

Env: AEGIS_PILOT_API (base URL), AEGIS_E2E_WORK (passwords from the bootstrap, evidence output).
Exit code 0 = PASS. Evidence: $AEGIS_E2E_WORK/pilot-chain-evidence.json (no passwords, no cookies).
"""

from __future__ import annotations

import csv
from hashlib import sha256
from http.cookies import SimpleCookie
import io
import json
import os
from pathlib import Path
import secrets
import sys
import time
import urllib.error
import urllib.request

BASE = os.environ.get("AEGIS_PILOT_API", "http://127.0.0.1:8000").rstrip("/")
WORK = Path(os.environ.get("AEGIS_E2E_WORK", ".e2e-work"))
FIXTURE = Path(__file__).resolve().parent.parent / "examples" / "pilot" / "pilot_infrastructure.json"
SEED = 20261127
ITERATIONS = 300

# (method, OpenAPI path template): the only operations this test may call.
OPERATIONS = frozenset({
    ("GET", "/api/v1/health/ready"),
    ("GET", "/api/v1/version"),
    ("POST", "/api/v1/auth/login"),
    ("POST", "/api/v1/auth/logout"),
    ("GET", "/api/v1/auth/me"),
    ("GET", "/api/v1/simulation-capabilities"),
    ("POST", "/api/v1/imports"),
    ("POST", "/api/v1/imports/{import_id}/validate"),
    ("GET", "/api/v1/imports/{import_id}/preview"),
    ("POST", "/api/v1/imports/{import_id}/commit"),
    ("GET", "/api/v1/models/{model_id}"),
    ("GET", "/api/v1/models/{model_id}/components"),
    ("GET", "/api/v1/models/{model_id}/dependencies"),
    ("POST", "/api/v1/models/{model_id}/validate"),
    ("POST", "/api/v1/models/{model_id}/submit"),
    ("POST", "/api/v1/models/{model_id}/publish"),
    ("POST", "/api/v1/scenarios"),
    ("POST", "/api/v1/scenarios/{scenario_id}/versions/{version_id}/publish"),
    ("POST", "/api/v1/parameter-sets"),
    ("POST", "/api/v1/parameter-sets/{parameter_id}/publish"),
    ("POST", "/api/v1/protective-controls"),
    ("POST", "/api/v1/protective-controls/{control_id}/publish"),
    ("POST", "/api/v1/control-sets"),
    ("POST", "/api/v1/control-sets/{control_set_id}/publish"),
    ("POST", "/api/v1/simulation-runs"),
    ("GET", "/api/v1/simulation-runs/{run_id}"),
    ("GET", "/api/v1/simulation-runs/{run_id}/result"),
    ("GET", "/api/v1/simulation-runs/{run_id}/cascade-trace"),
    ("GET", "/api/v1/simulation-runs/{run_id}/export"),
    ("POST", "/api/v1/simulation-runs/{run_id}/publication/approve"),
    ("POST", "/api/v1/simulation-comparisons"),
    ("POST", "/api/v1/simulation-comparisons/export"),
    ("POST", "/api/v1/risks"),
    ("GET", "/api/v1/risks/{risk_id}"),
    ("POST", "/api/v1/risks/{risk_id}/assessments"),
    ("POST", "/api/v1/risks/{risk_id}/actions"),
    ("GET", "/api/v1/risk-dashboard"),
})

CHECKS: list[str] = []
EVIDENCE: dict = {"format": "aegis-pilot-chain-e2e/1", "result": "FAIL", "seed": SEED,
                  "iterations": ITERATIONS, "checks": CHECKS}


class Failure(Exception):
    pass


def ok(label: str) -> None:
    CHECKS.append(label)
    print(f"PASS: {label}", flush=True)


def require(condition: bool, label: str, detail: object = None) -> None:
    if not condition:
        raise Failure(f"{label}" + (f": {json.dumps(detail, ensure_ascii=False, default=str)[:1500]}" if detail is not None else ""))
    ok(label)


class Response:
    def __init__(self, status: int, headers, raw: bytes):
        self.status, self.headers, self.raw = status, headers, raw

    @property
    def json(self):
        return json.loads(self.raw.decode()) if self.raw else None

    def etag(self) -> str:
        value = self.headers.get("ETag")
        if not value:
            raise Failure("ETag response header is missing")
        return value


class Session:
    def __init__(self, username: str):
        self.username = username
        self.cookie = ""
        self.csrf = ""

    def login(self) -> None:
        password = (WORK / f"{self.username}.password").read_text(encoding="utf-8").strip()
        response = api(None, "POST", "/api/v1/auth/login", body={"username": self.username, "password": password})
        password = ""
        require(response.status == 204, f"login {self.username}", response.json)
        cookies = SimpleCookie()
        for header in response.headers.get_all("Set-Cookie") or []:
            cookies.load(header)
        if "aegis_session" not in cookies or "aegis_csrf" not in cookies:
            raise Failure("authentication cookies missing")
        self.cookie = "; ".join(f"{name}={morsel.value}" for name, morsel in cookies.items())
        self.csrf = cookies["aegis_csrf"].value

    def logout(self) -> None:
        response = api(self, "POST", "/api/v1/auth/logout")
        require(response.status == 204, f"logout {self.username}")


def api(session: Session | None, method: str, template: str, *, body=None, raw: bytes | None = None,
        content_type: str | None = None, headers: dict | None = None, query: str = "", **params) -> Response:
    if (method, template) not in OPERATIONS:
        raise Failure(f"operation {method} {template} is not in the frozen OpenAPI list of this test")
    path = template.format(**params)
    request_headers = {"Accept": "application/json", **(headers or {})}
    data = raw
    if body is not None:
        data = json.dumps(body).encode()
        request_headers["Content-Type"] = "application/json"
    elif content_type:
        request_headers["Content-Type"] = content_type
    if session is not None:
        request_headers["Cookie"] = session.cookie
        if method != "GET":
            request_headers["X-CSRF-Token"] = session.csrf
    request = urllib.request.Request(BASE + path + query, data=data, headers=request_headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return Response(response.status, response.headers, response.read())
    except urllib.error.HTTPError as exc:
        return Response(exc.code, exc.headers, exc.read())


def expect(response: Response, status: int, label: str) -> dict:
    require(response.status == status, f"{label} ({status})", {"status": response.status, "body": response.raw.decode(errors="replace")[:1500]})
    return response.json


def wait_for_run(session: Session, run_id: str, label: str) -> dict:
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        run = expect_quiet(api(session, "GET", "/api/v1/simulation-runs/{run_id}", run_id=run_id), 200, label)
        if run["status"] in {"completed", "failed", "cancelled"}:
            require(run["status"] == "completed", f"{label}: run completed", run)
            return run
        time.sleep(0.5)
    raise Failure(f"{label}: run did not finish within 180 s")


def expect_quiet(response: Response, status: int, label: str) -> dict:
    if response.status != status:
        raise Failure(f"{label}: expected {status}, got {response.status}: {response.raw.decode(errors='replace')[:1500]}")
    return response.json


def start_run(session: Session, payload: dict, key: str) -> str:
    accepted = expect(api(session, "POST", "/api/v1/simulation-runs", body=payload,
                          headers={"Idempotency-Key": f"pilot-{key}-{secrets.token_hex(6)}"}), 202, f"start run {key}")
    return accepted["run_id"]


def result_of(session: Session, run_id: str, label: str) -> dict:
    return expect(api(session, "GET", "/api/v1/simulation-runs/{run_id}/result", run_id=run_id), 200, f"read result {label}")


def zero_impact(mc: dict, label: str) -> float:
    """Issue #81: share and count of the iterations whose impact_score is 0.000000."""
    share, count = mc.get("zero_impact_share"), mc.get("zero_impact_iterations")
    require(isinstance(share, str) and isinstance(count, int), f"{label}: zero_impact_share and zero_impact_iterations present",
            {"share": share, "count": count})
    value = float(share)
    require(0.0 <= value <= 1.0, f"{label}: zero-impact share in [0, 1]", value)
    exact = f"{count / mc['iterations']:.6f}"
    require(exact == share, f"{label}: share = zero-impact iterations / iterations",
            {"count": count, "iterations": mc["iterations"], "share": share})
    return value


def within_binomial(share: float, probability: float, n: int) -> bool:
    return abs(share - probability) <= 4 * (probability * (1 - probability) / n) ** 0.5


def csv_metrics(raw: bytes) -> dict:
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8")))
    keep = ("metadata", "summary", "quantile", "monte_carlo")
    return {(row["record_type"], row["metric"]): row["value"] for row in reader if row["record_type"] in keep}


def chain() -> None:
    ready = expect(api(None, "GET", "/api/v1/health/ready"), 200, "API ready")
    version = expect(api(None, "GET", "/api/v1/version"), 200, "API version")
    EVIDENCE["api_version"] = version.get("version")
    EVIDENCE["database"] = ready.get("database")

    modeler, analyst, admin = Session("pilot-modeler"), Session("pilot-analyst"), Session("pilot-admin")
    for session in (modeler, analyst, admin):
        session.login()

    capabilities = expect(api(analyst, "GET", "/api/v1/simulation-capabilities"), 200, "simulation capabilities")
    require("monte_carlo" in capabilities.get("active_modes", []), "Monte Carlo is an active mode", capabilities)

    # ------------------------------------------------------------------ 1. import -> draft model
    fixture = FIXTURE.read_bytes()
    boundary = "----AegisPilot" + secrets.token_hex(12)
    multipart = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"files\"; filename=\"{FIXTURE.name}\"\r\n"
                 "Content-Type: application/json\r\n\r\n").encode() + fixture + f"\r\n--{boundary}--\r\n".encode()
    uploaded = expect(api(modeler, "POST", "/api/v1/imports", raw=multipart,
                          content_type=f"multipart/form-data; boundary={boundary}"), 201, "upload synthetic import package")
    import_id = uploaded["import_id"]
    validated = expect(api(modeler, "POST", "/api/v1/imports/{import_id}/validate", import_id=import_id), 202, "validate import")
    require(validated.get("validation_status") == "valid" and validated.get("issue_count") == 0, "import is valid, no issues", validated)
    preview = expect(api(modeler, "GET", "/api/v1/imports/{import_id}/preview", import_id=import_id), 200, "preview import")
    summary = preview["validation_report"]["summary"]
    require((summary["components"], summary["dependencies"], summary["business_services"]) == (4, 3, 1),
            "preview: 4 components, 3 dependencies, 1 business service", summary)
    committed = expect(api(modeler, "POST", "/api/v1/imports/{import_id}/commit", import_id=import_id), 201, "commit import")
    model_id = committed["model_id"]
    require(committed.get("model_status") == "draft", "import created a draft model", committed)

    components = expect(api(modeler, "GET", "/api/v1/models/{model_id}/components", model_id=model_id, query="?limit=200"),
                        200, "read imported components")["items"]
    by_key = {item["external_key"]: item for item in components}
    require(set(by_key) == {"pilot-db-primary", "pilot-db-reserve", "pilot-api", "pilot-gateway"},
            "imported components carry their external keys", sorted(by_key))
    dependencies = expect(api(modeler, "GET", "/api/v1/models/{model_id}/dependencies", model_id=model_id, query="?limit=200"),
                          200, "read imported dependencies")["items"]
    require(len(dependencies) == 3, "3 imported dependencies", len(dependencies))

    # ------------------------------------------------------------------ 2. validate, submit (Modeler), publish (Admin)
    report = api(modeler, "POST", "/api/v1/models/{model_id}/validate", body={}, model_id=model_id)
    expect(report, 200, "validate model")
    submitted = api(modeler, "POST", "/api/v1/models/{model_id}/submit", body={}, model_id=model_id,
                    headers={"If-Match": report.etag()})
    expect(submitted, 200, "submit model (Modeler)")
    denied = api(analyst, "POST", "/api/v1/models/{model_id}/publish", body={}, model_id=model_id,
                 headers={"If-Match": submitted.etag()})
    require(denied.status == 403, "Analyst cannot publish a model (403)", denied.status)
    published = expect(api(admin, "POST", "/api/v1/models/{model_id}/publish", body={}, model_id=model_id,
                           headers={"If-Match": submitted.etag()}), 200, "publish model (Admin)")
    require(published.get("status") == "published", "model status published", published.get("status"))

    # ------------------------------------------------------------------ 3. scenario and parameter sets
    seed_component = by_key["pilot-api"]["id"]
    scenario = api(analyst, "POST", "/api/v1/scenarios", body={
        "name": "Pilot: payment API outage", "description": "Synthetic pilot scenario", "model_id": model_id,
        "seeds": [{"component_id": seed_component, "initial_state": "failed", "start_step": 0,
                   "initial_failure_probability": "0.8"}],
        "recoveries": [{"component_id": seed_component, "recovery_start_delay_steps": 3, "recovery_time_steps": 2}],
    })
    scenario_body = expect(scenario, 201, "create scenario (Analyst)")
    scenario_body = expect(api(admin, "POST", "/api/v1/scenarios/{scenario_id}/versions/{version_id}/publish", body={},
                               scenario_id=scenario_body["scenario_id"], version_id=scenario_body["version_id"],
                               headers={"If-Match": scenario.etag()}), 200, "publish scenario (Admin)")
    scenario_version = scenario_body["version_id"]

    def parameter_set(name: str, mode: str, iterations: int | None) -> str:
        payload = {"model_id": model_id, "name": name, "mode": mode, "max_steps": 8, "step_duration_minutes": 5,
                   "parameters": {}}
        if iterations is not None:
            payload["monte_carlo_iterations"] = iterations
        created = api(analyst, "POST", "/api/v1/parameter-sets", body=payload)
        body = expect(created, 201, f"create {mode} parameter set")
        body = expect(api(admin, "POST", "/api/v1/parameter-sets/{parameter_id}/publish", body={}, parameter_id=body["id"],
                          headers={"If-Match": created.etag()}), 200, f"publish {mode} parameter set")
        return body["id"]

    deterministic_ps = parameter_set("Pilot deterministic", "deterministic", None)
    monte_carlo_ps = parameter_set(f"Pilot Monte Carlo {ITERATIONS}", "monte_carlo", ITERATIONS)

    # ------------------------------------------------------------------ 4. deterministic run
    deterministic_run = start_run(analyst, {"scenario_version_id": scenario_version, "parameter_set_version_id": deterministic_ps,
                                            "control_set_id": None, "master_seed": SEED, "include_trace": True}, "deterministic")
    wait_for_run(analyst, deterministic_run, "deterministic run")
    deterministic = result_of(analyst, deterministic_run, "deterministic")
    require(float(deterministic["impact_score"]) > 0, "deterministic run: impact score > 0", deterministic["impact_score"])
    require(deterministic.get("validation_status") == "synthetic_only", "result is marked synthetic_only", deterministic.get("validation_status"))
    semantics = deterministic.get("execution_semantics") or {}
    require(semantics.get("mode") == "deterministic" and semantics.get("kind") == "conditional_on_initial_failures",
            "deterministic result: labelled as conditional on the initial failures (#81)", semantics)
    require(deterministic.get("monte_carlo") is None, "deterministic result has no Monte Carlo block", deterministic.get("monte_carlo"))
    trace = expect(api(analyst, "GET", "/api/v1/simulation-runs/{run_id}/cascade-trace", run_id=deterministic_run), 200, "read cascade trace")
    require(len(trace.get("events", [])) > 0, "cascade trace has events", len(trace.get("events", [])))
    gateway = next((item for item in deterministic["component_results"] if item["component_id"] == by_key["pilot-gateway"]["id"]), None)
    require(gateway is not None and gateway.get("first_impact_step") is not None,
            "cascade reached the dependent gateway (API -> gateway, hard)", gateway)

    # ------------------------------------------------------------------ 5. Monte Carlo, fixed seed, reproduced
    base_payload = {"scenario_version_id": scenario_version, "parameter_set_version_id": monte_carlo_ps,
                    "master_seed": SEED, "include_trace": True}
    baseline_run = start_run(analyst, {**base_payload, "control_set_id": None}, "mc-baseline")
    run = wait_for_run(analyst, baseline_run, "Monte Carlo baseline")
    require(run.get("iterations_completed") == ITERATIONS, f"Monte Carlo: {ITERATIONS} iterations completed", run.get("iterations_completed"))
    baseline = result_of(analyst, baseline_run, "Monte Carlo baseline")
    mc = baseline.get("monte_carlo") or {}
    q, ci = mc.get("quantiles") or {}, mc.get("confidence_interval_95") or {}
    require(mc.get("iterations") == ITERATIONS, "Monte Carlo result: iteration count", mc.get("iterations"))
    require(float(q["p50"]) <= float(q["p90"]) <= float(q["p95"]), "Monte Carlo quantiles ordered p50 <= p90 <= p95", q)
    require("p05" in q and "p10" in q and float(q["p05"]) <= float(q["p10"]) <= float(q["p50"]),
            "new quantiles: p05 <= p10 <= p50 (#81)", q)
    require((baseline.get("execution_semantics") or {}).get("kind") == "sampled_iterations",
            "Monte Carlo result: labelled as sampled iterations", baseline.get("execution_semantics"))
    baseline_share = zero_impact(mc, "baseline")
    # The scenario's only initial failure (the payment API) has probability 0.8, and nothing else can
    # impact the model: an iteration has zero impact exactly when that seed is not sampled, so the
    # share estimates 1 - 0.8 = 0.2 (binomial, n = ITERATIONS; band = 4 standard deviations).
    require(within_binomial(baseline_share, 0.2, ITERATIONS), "baseline zero-impact share consistent with P(no seed failure) = 0.2",
            {"share": baseline_share})
    require(q["p05"] == q["p10"] == "0.000000", "share above 10 %: p05 and p10 are exactly 0 (same value as the quantiles)", q)
    require(float(ci["lower"]) <= float(baseline["impact_score"]) <= float(ci["upper"]), "mean impact inside its 95% interval", ci)
    repeat_run = start_run(analyst, {**base_payload, "control_set_id": None}, "mc-repeat")
    wait_for_run(analyst, repeat_run, "Monte Carlo repeat")
    repeat = result_of(analyst, repeat_run, "Monte Carlo repeat")
    require(repeat["impact_score"] == baseline["impact_score"] and repeat["monte_carlo"] == baseline["monte_carlo"],
            f"same master_seed {SEED}: identical Monte Carlo result", {"a": baseline["impact_score"], "b": repeat["impact_score"]})

    # ------------------------------------------------------------------ 6. protective control, treated run, comparison
    control = api(analyst, "POST", "/api/v1/protective-controls", body={
        "name": "Pilot: API hardening", "control_type": "preventive", "description": "Synthetic: lowers the API failure probability"})
    control_body = expect(control, 201, "create protective control")
    control_body = expect(api(admin, "POST", "/api/v1/protective-controls/{control_id}/publish", body={}, control_id=control_body["id"],
                              headers={"If-Match": control.etag()}), 200, "publish protective control (Admin)")
    control_set = api(analyst, "POST", "/api/v1/control-sets", body={
        "model_id": model_id, "name": "Pilot treated set",
        "effects": [{"protective_control_id": control_body["id"], "target_type": "component", "target_id": seed_component,
                     "parameter_name": "failure_probability_multiplier", "multiplier": "0.25"}]})
    control_set_body = expect(control_set, 201, "create control set")
    control_set_body = expect(api(admin, "POST", "/api/v1/control-sets/{control_set_id}/publish", body={},
                                  control_set_id=control_set_body["id"], headers={"If-Match": control_set.etag()}),
                              200, "publish control set (Admin)")
    treated_run = start_run(analyst, {**base_payload, "control_set_id": control_set_body["id"]}, "mc-treated")
    wait_for_run(analyst, treated_run, "Monte Carlo treated")
    treated = result_of(analyst, treated_run, "Monte Carlo treated")
    require((treated.get("control_set") or {}).get("id") == control_set_body["id"], "treated result names its control set", treated.get("control_set"))
    require(bool(treated.get("parameter_provenance")) and treated["parameter_provenance"][0].get("matched") is True,
            "control effect matched the scenario parameter", treated.get("parameter_provenance"))
    treated_share = zero_impact(treated.get("monte_carlo") or {}, "treated")
    # The control multiplies the seed's failure probability by 0.25: 0.8 x 0.25 = 0.2, so the share
    # estimates 1 - 0.2 = 0.8.
    require(within_binomial(treated_share, 0.8, ITERATIONS), "treated zero-impact share consistent with P(no seed failure) = 0.8",
            {"share": treated_share})
    require(treated_share > baseline_share, "the control raises the share of iterations without impact",
            {"baseline": baseline_share, "treated": treated_share})
    pair = {"baseline_run_id": baseline_run, "treated_run_id": treated_run}
    comparison = expect(api(analyst, "POST", "/api/v1/simulation-comparisons", body=pair), 200, "paired comparison")
    require(comparison.get("paired") is True and comparison.get("method_version") == "PAIRED-SEED-1.0",
            "comparison is paired (PAIRED-SEED-1.0)", comparison.get("method_version"))
    impact = comparison["impact_score"]
    require(impact.get("improved") is True and float(impact["treated"]) < float(impact["baseline"]),
            "the control reduces the simulated impact", impact)

    # ------------------------------------------------------------------ 7. publication, exports
    approval = api(analyst, "POST", "/api/v1/simulation-runs/{run_id}/publication/approve",
                   body={"decision_note": "pilot"}, run_id=treated_run)
    require(approval.status == 403, "Analyst cannot approve publication (403)", approval.status)
    expect(api(admin, "POST", "/api/v1/simulation-runs/{run_id}/publication/approve",
               body={"decision_note": "Pilot chain E2E: synthetic result approved"}, run_id=treated_run), 200,
           "approve treated result publication (Admin)")
    exports = {}
    for fmt in ("json", "csv"):
        exported = api(analyst, "GET", "/api/v1/simulation-runs/{run_id}/export", run_id=treated_run, query=f"?format={fmt}")
        require(exported.status == 200, f"export result {fmt}", exported.status)
        require(exported.headers.get("X-Content-SHA256") == sha256(exported.raw).hexdigest(), f"result {fmt}: X-Content-SHA256 matches")
        exports[f"result.{fmt}"] = sha256(exported.raw).hexdigest()
        if fmt == "json":
            document = json.loads(exported.raw)["document"]
            require(document["run_id"] == treated_run, "JSON export carries the treated run")
            require(document["monte_carlo"].get("zero_impact_share") == treated["monte_carlo"]["zero_impact_share"]
                    and document["monte_carlo"]["quantiles"].get("p05") == treated["monte_carlo"]["quantiles"]["p05"],
                    "JSON export: zero-impact share and p05 as in the result")
            require((document.get("execution_semantics") or {}).get("kind") == "sampled_iterations", "JSON export: execution semantics")
        else:
            require(exported.raw.startswith(b"record_type,entity_id,metric,value\n"), "CSV export header")
            rows = csv_metrics(exported.raw)
            require(rows.get(("metadata", "export_schema_version")) == "1.1", "CSV export schema 1.1", rows.get(("metadata", "export_schema_version")))
            require(rows.get(("monte_carlo", "zero_impact_share")) == treated["monte_carlo"]["zero_impact_share"]
                    and rows.get(("monte_carlo", "zero_impact_iterations")) == str(treated["monte_carlo"]["zero_impact_iterations"]),
                    "CSV export: zero-impact share and iterations")
            require(rows.get(("quantile", "p05")) == treated["monte_carlo"]["quantiles"]["p05"]
                    and rows.get(("quantile", "p10")) == treated["monte_carlo"]["quantiles"]["p10"], "CSV export: p05 and p10")
            require(rows.get(("summary", "execution_semantics")) == "sampled_iterations", "CSV export: execution semantics")
        exported = api(analyst, "POST", "/api/v1/simulation-comparisons/export", body=pair, query=f"?format={fmt}")
        require(exported.status == 200, f"export comparison {fmt}", exported.status)
        require(exported.headers.get("X-Content-SHA256") == sha256(exported.raw).hexdigest(), f"comparison {fmt}: X-Content-SHA256 matches")
        exports[f"comparison.{fmt}"] = sha256(exported.raw).hexdigest()

    exported = api(analyst, "GET", "/api/v1/simulation-runs/{run_id}/export", run_id=deterministic_run, query="?format=csv")
    require(exported.status == 200, "export deterministic result csv", exported.status)
    rows = csv_metrics(exported.raw)
    require(rows.get(("summary", "execution_mode")) == "deterministic"
            and rows.get(("summary", "execution_semantics")) == "conditional_on_initial_failures",
            "deterministic CSV export: labelled as conditional on the initial failures")
    require(("monte_carlo", "zero_impact_share") not in rows and ("quantile", "p05") not in rows,
            "deterministic CSV export: no Monte Carlo rows")

    # ------------------------------------------------------------------ 8. risk linked to the model, run and asset
    risk = expect(api(analyst, "POST", "/api/v1/risks", body={
        "code": f"PILOT-{secrets.token_hex(3).upper()}", "title": "Pilot: payment API outage stops card payments",
        "description": "Synthetic pilot risk derived from the treated Monte Carlo run", "category": "availability",
        "model_id": model_id, "source_run_id": treated_run, "asset_ids": [seed_component]}), 201, "create risk linked to model, run and asset")
    risk_id = risk["id"]
    assessment = expect(api(analyst, "POST", "/api/v1/risks/{risk_id}/assessments", risk_id=risk_id, body={
        "likelihood": 4, "impact": 5, "residual_likelihood": 2, "residual_impact": 5,
        "rationale": "Synthetic: baseline vs treated Monte Carlo (paired seed)"}), 201, "assess risk (5x5)")
    require((assessment["inherent_score"], assessment["residual_score"]) == (20, 10), "inherent 20, residual 10",
            (assessment["inherent_score"], assessment["residual_score"]))
    expect(api(analyst, "POST", "/api/v1/risks/{risk_id}/actions", risk_id=risk_id, body={
        "action_type": "mitigate", "title": "Apply the API hardening control",
        "description": "Synthetic response action from the pilot chain"}), 201, "create response action")
    stored = expect(api(analyst, "GET", "/api/v1/risks/{risk_id}", risk_id=risk_id), 200, "read risk")
    require(stored["model_id"] == model_id and stored["source_run_id"] == treated_run and stored["asset_ids"] == [seed_component],
            "risk keeps its model, run and asset links", stored)
    require(stored["latest_residual_score"] == 10 and stored["action_count"] == 1, "risk aggregates", stored)
    expect(api(analyst, "GET", "/api/v1/risk-dashboard"), 200, "read risk dashboard")

    for session in (modeler, analyst, admin):
        session.logout()

    # Run ids for the browser check (frontend/e2e-real/pilot-result.spec.ts); ids only, no secret.
    (WORK / "pilot-runs.json").write_text(json.dumps({
        "model_id": model_id, "scenario_version_id": scenario_version, "deterministic_parameter_set_id": deterministic_ps,
        "deterministic_run": deterministic_run, "monte_carlo_run": baseline_run, "legacy_run": repeat_run,
        "treated_run": treated_run, "baseline_zero_impact_share": mc["zero_impact_share"],
        "baseline_zero_impact_iterations": mc["zero_impact_iterations"], "iterations": ITERATIONS,
    }, indent=1) + "\n", encoding="utf-8")

    EVIDENCE.update({
        "model": {"components": 4, "dependencies": 3, "business_services": 1, "status": "published"},
        "deterministic": {"impact_score": deterministic["impact_score"], "trace_events": len(trace.get("events", []))},
        "monte_carlo": {"baseline_impact": baseline["impact_score"], "p05": q["p05"], "p10": q["p10"], "p50": q["p50"],
                        "p90": q["p90"], "p95": q["p95"], "ci95": [ci["lower"], ci["upper"]], "reproduced": True,
                        "zero_impact_share": {"baseline": mc["zero_impact_share"], "treated": treated["monte_carlo"]["zero_impact_share"]},
                        "zero_impact_iterations": {"baseline": mc["zero_impact_iterations"],
                                                   "treated": treated["monte_carlo"]["zero_impact_iterations"]}},
        "comparison": {k: impact.get(k) for k in ("baseline", "treated", "absolute_reduction", "relative_reduction_percent", "improved")},
        "exports_sha256": exports,
        "risk": {"inherent_score": 20, "residual_score": 10, "linked": ["model", "run", "asset"]},
    })


def main() -> int:
    started = time.monotonic()
    try:
        chain()
        EVIDENCE["result"] = "PASS"
    except Failure as exc:
        EVIDENCE["failed_at"] = str(exc)[:2000]
        print(f"FAIL: {exc}", file=sys.stderr)
    except Exception as exc:  # unexpected: still write evidence
        EVIDENCE["failed_at"] = f"{type(exc).__name__}: {exc}"[:2000]
        print(f"FAIL: {type(exc).__name__}: {exc}", file=sys.stderr)
    EVIDENCE["duration_seconds"] = round(time.monotonic() - started, 1)
    WORK.mkdir(parents=True, exist_ok=True)
    out = WORK / "pilot-chain-evidence.json"
    text = json.dumps(EVIDENCE, indent=1, sort_keys=True, ensure_ascii=False) + "\n"
    secret_files = [*WORK.glob("*.password"), WORK / "db_password", WORK / "fingerprint_key"]
    leaked = [p.name for p in secret_files if p.is_file() and (value := p.read_text(encoding="utf-8").strip()) and value in text]
    if leaked:
        EVIDENCE["result"] = "FAIL"
        print(f"FAIL: secret values of {leaked} would be written to the evidence", file=sys.stderr)
        text = json.dumps({"format": EVIDENCE["format"], "result": "FAIL", "failed_at": "secret in evidence"}) + "\n"
    else:
        ok(f"evidence holds no password or secret value ({len(secret_files)} files checked)")
        text = json.dumps(EVIDENCE, indent=1, sort_keys=True, ensure_ascii=False) + "\n"
    out.write_text(text, encoding="utf-8")
    print(json.dumps({k: v for k, v in EVIDENCE.items() if k != "checks"}, indent=1, ensure_ascii=False, default=str))
    print(f"PILOT CHAIN E2E: {EVIDENCE['result']} ({len(CHECKS)} checks)")
    return 0 if EVIDENCE["result"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
