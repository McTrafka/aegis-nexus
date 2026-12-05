"use strict";

const state = {
  runs: [], models: [], datasets: [], mlModels: [], selectedRunId: null, comparison: null,
  result: null, user: null, apiVersion: null, mlCloud: null,
};
const byId = (id) => document.getElementById(id);
const t = (key, params) => window.AegisI18n.t(key, params);

function csrfToken() {
  const pair = document.cookie.split("; ").find((item) => item.startsWith("aegis_csrf="));
  return pair ? decodeURIComponent(pair.split("=").slice(1).join("=")) : "";
}

async function api(path, options = {}) {
  const request = { credentials: "same-origin", ...options };
  request.headers = { Accept: "application/json", ...(options.headers || {}) };
  if (request.body && typeof request.body !== "string") {
    request.body = JSON.stringify(request.body);
    request.headers["Content-Type"] = "application/json";
  }
  if (request.method && request.method !== "GET") request.headers["X-CSRF-Token"] = csrfToken();
  const response = await fetch(path, request);
  if (!response.ok) {
    let problem = {};
    try { problem = await response.json(); } catch (_) { problem = {}; }
    const error = new Error(problem.detail || `HTTP ${response.status}`);
    error.status = response.status;
    throw error;
  }
  if (response.status === 204) return null;
  return response.json();
}

function showToast(message) {
  const toast = byId("toast");
  toast.textContent = message;
  toast.classList.remove("hidden");
  window.setTimeout(() => toast.classList.add("hidden"), 3200);
}

function showLogin() {
  byId("appView").classList.add("hidden");
  byId("loginView").classList.remove("hidden");
}

function showApp(user) {
  byId("loginView").classList.add("hidden");
  byId("appView").classList.remove("hidden");
  state.user = user;
  byId("currentUser").textContent = `${user.username} · ${user.roles.join(", ")}`;
}

function clear(node) { while (node.firstChild) node.removeChild(node.firstChild); }

function cell(value, className = "") {
  const node = document.createElement("td");
  node.textContent = value ?? "—";
  if (className) node.className = className;
  return node;
}

function statusCell(value) {
  const td = document.createElement("td");
  const badge = document.createElement("span");
  badge.className = `status ${value}`;
  badge.textContent = value;
  td.appendChild(badge);
  return td;
}

function shortId(value) { return value ? `${value.slice(0, 8)}…${value.slice(-4)}` : "—"; }
function dateTime(value) { return value ? new Intl.DateTimeFormat(window.AegisI18n.locale(),{ dateStyle: "short", timeStyle: "short" }).format(new Date(value)) : "—"; }

function renderModels() {
  const body = byId("modelsBody");
  clear(body);
  state.models.forEach((model) => {
    const row = document.createElement("tr");
    row.append(cell(model.name));
    row.append(cell(model.version_no));
    row.append(statusCell(model.status));
    row.append(cell(model.id, "mono"));
    body.appendChild(row);
  });
}

function renderRuns() {
  const body = byId("runsBody");
  clear(body);
  state.runs.forEach((run) => {
    const row = document.createElement("tr");
    row.append(cell(dateTime(run.created_at)));
    row.append(statusCell(run.status));
    row.append(cell(run.iteration_count ? `Monte Carlo · ${run.iteration_count}` : t("runs.deterministic")));
    row.append(cell(run.control_set_id ? "Treated" : "Baseline"));
    row.append(cell(shortId(run.id), "mono"));
    const action = document.createElement("td");
    if (run.status === "completed") {
      const button = document.createElement("button");
      button.className = "ghost view-result";
      button.dataset.runId = run.id;
      button.textContent = t("runs.viewResult");
      action.appendChild(button);
    }
    row.appendChild(action);
    body.appendChild(row);
  });

  const baseline = byId("baselineRun");
  const treated = byId("treatedRun");
  const baselineValue = baseline.value;
  const treatedValue = treated.value;
  baseline.length = 1;
  treated.length = 1;
  state.runs.filter((run) => run.status === "completed").forEach((run) => {
    const option = document.createElement("option");
    option.value = run.id;
    option.textContent = `${dateTime(run.created_at)} · ${shortId(run.id)}`;
    (run.control_set_id ? treated : baseline).appendChild(option);
  });
  baseline.value = baselineValue;
  treated.value = treatedValue;
}

function renderMeta() {
  if (state.apiVersion) byId("apiVersion").textContent = `API ${state.apiVersion}`;
  if (state.mlCloud !== null) byId("mlCapability").textContent = t(state.mlCloud ? "ml.capCloud" : "ml.capLocal");
}

function renderResult() {
  const result = state.result;
  if (!result) return;
  summaryCards("resultSummary", [
    ["Impact score", result.impact_score],
    [t("result.mode"), result.parameter_set?.mode],
    [t("result.publication"), result.publication?.status],
    [t("result.control"), result.control_set ? result.control_set.name : "Baseline"],
  ]);
}

function renderComparison() {
  const result = state.comparison;
  if (!result) return;
  summaryCards("comparisonSummary", [
    ["Baseline impact", result.impact_score.baseline],
    ["Treated impact", result.impact_score.treated],
    [t("comparison.reduction"), result.impact_score.absolute_reduction],
    [t("comparison.effectiveness"), `${result.impact_score.relative_reduction_percent}%`],
  ]);
}

function renderMl() {
  const datasetsBody = byId("datasetsBody");
  const modelsBody = byId("mlModelsBody");
  clear(datasetsBody);
  clear(modelsBody);
  state.datasets.forEach((dataset) => {
    const row = document.createElement("tr");
    row.append(cell(dataset.name), cell(dataset.version_no), cell(dataset.row_count), cell(dataset.feature_schema_version, "mono"));
    datasetsBody.appendChild(row);
  });
  state.mlModels.forEach((model) => {
    const row = document.createElement("tr");
    row.append(cell(model.name), cell(model.version_no), statusCell(model.status), cell(model.metrics?.mae ?? "—"));
    modelsBody.appendChild(row);
  });
}

function summaryCards(target, values) {
  const root = byId(target);
  clear(root);
  values.forEach(([label, value]) => {
    const article = document.createElement("article");
    const caption = document.createElement("span");
    const strong = document.createElement("strong");
    caption.textContent = label;
    strong.textContent = value ?? "—";
    article.append(caption, strong);
    root.appendChild(article);
  });
}

async function loadDashboard() {
  const [models, runs, version, datasets, mlModels, mlCapabilities] = await Promise.all([
    api("/api/v1/models?limit=100"),
    api("/api/v1/simulation-runs?limit=50"),
    api("/api/v1/version"),
    api("/api/v1/ml/datasets?limit=50"),
    api("/api/v1/ml/models?limit=50"),
    api("/api/v1/ml-capabilities"),
  ]);
  state.models = models.items;
  state.runs = runs.items;
  state.datasets = datasets.items;
  state.mlModels = mlModels.items;
  byId("modelCount").textContent = models.total;
  byId("runCount").textContent = runs.total;
  byId("completedCount").textContent = state.runs.filter((run) => run.status === "completed").length;
  byId("treatedCount").textContent = state.runs.filter((run) => run.control_set_id).length;
  byId("mlModelCount").textContent = mlModels.total;
  state.mlCloud = Boolean(mlCapabilities.cloud_services);
  state.apiVersion = version.version;
  renderMeta();
  renderModels();
  renderRuns();
  renderMl();
}

async function showResult(runId) {
  const result = await api(`/api/v1/simulation-runs/${runId}/result`);
  state.selectedRunId = runId;
  state.result = result;
  renderResult();
  byId("resultDocument").textContent = JSON.stringify(result, null, 2);
  byId("resultPanel").classList.remove("hidden");
  byId("resultPanel").scrollIntoView({ behavior: "smooth", block: "start" });
}

function exportResult(format) {
  if (!state.selectedRunId) return;
  window.location.assign(`/api/v1/simulation-runs/${state.selectedRunId}/export?format=${format}`);
}

async function downloadComparison(format) {
  if (!state.comparison) return;
  const payload = {
    baseline_run_id: state.comparison.baseline_run_id,
    treated_run_id: state.comparison.treated_run_id,
  };
  const response = await fetch(`/api/v1/simulation-comparisons/export?format=${format}`, {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken() },
    body: JSON.stringify(payload),
  });
  if (!response.ok) throw new Error(t("comparison.exportFailed", { status: response.status }));
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `aegis-comparison-${payload.treated_run_id}.${format}`;
  link.click();
  URL.revokeObjectURL(url);
}

byId("loginForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  byId("loginError").classList.add("hidden");
  try {
    await api("/api/v1/auth/login", { method: "POST", body: { username: byId("username").value, password: byId("password").value } });
    byId("password").value = "";
    const user = await api("/api/v1/auth/me");
    showApp(user);
    await loadDashboard();
  } catch (error) {
    byId("loginError").textContent = error.message;
    byId("loginError").classList.remove("hidden");
  }
});

byId("logoutButton").addEventListener("click", async () => { await api("/api/v1/auth/logout", { method: "POST" }); showLogin(); });
byId("refreshButton").addEventListener("click", async () => { await loadDashboard(); showToast(t("toast.refreshed")); });
byId("runsBody").addEventListener("click", (event) => { const button = event.target.closest(".view-result"); if (button) showResult(button.dataset.runId).catch((error) => showToast(error.message)); });
byId("exportResultJson").addEventListener("click", () => exportResult("json"));
byId("exportResultCsv").addEventListener("click", () => exportResult("csv"));
byId("exportComparisonJson").addEventListener("click", () => downloadComparison("json").catch((error) => showToast(error.message)));
byId("exportComparisonCsv").addEventListener("click", () => downloadComparison("csv").catch((error) => showToast(error.message)));

byId("comparisonForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  byId("comparisonError").classList.add("hidden");
  try {
    const result = await api("/api/v1/simulation-comparisons", {
      method: "POST",
      body: { baseline_run_id: byId("baselineRun").value, treated_run_id: byId("treatedRun").value },
    });
    state.comparison = result;
    renderComparison();
    byId("comparisonDocument").textContent = JSON.stringify(result, null, 2);
    byId("comparisonResult").classList.remove("hidden");
  } catch (error) {
    byId("comparisonError").textContent = error.message;
    byId("comparisonError").classList.remove("hidden");
  }
});

document.addEventListener("aegis:langchange", () => {
  renderMeta();
  renderModels();
  renderRuns();
  renderMl();
  renderResult();
  renderComparison();
});

(async function bootstrap() {
  try {
    const user = await api("/api/v1/auth/me");
    showApp(user);
    await loadDashboard();
  } catch (error) {
    if (error.status === 401) showLogin(); else { showLogin(); showToast(error.message); }
  }
})();
