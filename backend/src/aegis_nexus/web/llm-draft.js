"use strict";

const byId = (id) => document.getElementById(id);
const EXAMPLE = "Платёжный шлюз зависит от процессинга. Процессинг использует основную базу данных процессинга. " +
  "Без HSM процессинг работать не может. Межсетевой экран обеспечивает работу платёжного шлюза. " +
  "Антифрод-система использует очередь сообщений. Процессинг использует антифрод-систему.";
let lastDraft = null;

function csrfToken() {
  const pair = document.cookie.split("; ").find((item) => item.startsWith("aegis_csrf="));
  return pair ? decodeURIComponent(pair.split("=").slice(1).join("=")) : "";
}

function cell(text) {
  const td = document.createElement("td");
  td.textContent = text == null ? "" : String(text);
  return td;
}

function fill(tbody, rows) {
  tbody.replaceChildren(...rows.map((values) => {
    const tr = document.createElement("tr");
    values.forEach((value) => tr.appendChild(cell(value)));
    return tr;
  }));
}

function fillList(list, items, emptyText) {
  const values = items.length ? items : [emptyText];
  list.replaceChildren(...values.map((text) => {
    const li = document.createElement("li");
    li.textContent = text;
    return li;
  }));
}

function showError(message) {
  const node = byId("draftError");
  node.textContent = message || "";
  node.classList.toggle("hidden", !message);
}

function render(data) {
  lastDraft = data.draft;
  const names = {};
  data.draft.components.forEach((item) => { names[item.external_key] = item.name; });
  const summary = byId("draftSummary");
  const entries = [
    ["Проверка", data.validation && data.validation.status],
    ["Компонентов", data.counts && data.counts.components],
    ["Зависимостей", data.counts && data.counts.dependencies],
    ["Модель", data.llm_model],
  ];
  summary.replaceChildren(...entries.map(([label, value]) => {
    const article = document.createElement("article");
    const span = document.createElement("span");
    span.textContent = label;
    const strong = document.createElement("strong");
    strong.textContent = value == null ? "—" : String(value);
    article.append(span, strong);
    return article;
  }));
  fill(byId("componentRows"), data.draft.components.map((c) => [c.name, c.type, c.criticality]));
  fill(byId("dependencyRows"), data.draft.dependencies.map((d) => [
    names[d.provider_id] || d.provider_id, names[d.dependent_id] || d.dependent_id, d.dependency_type || d.type || "",
  ]));
  fillList(byId("warningList"), data.warnings || [], "Нет");
  fillList(byId("defaultsList"), data.defaults_applied || [], "Нет");
  byId("draftResult").classList.remove("hidden");
}

async function submit(event) {
  event.preventDefault();
  showError("");
  byId("draftResult").classList.add("hidden");
  byId("draftBusy").classList.remove("hidden");
  byId("draftSubmit").disabled = true;
  const name = byId("draftName").value.trim();
  const body = { text: byId("draftText").value };
  if (name) body.name = name;
  try {
    const response = await fetch("/api/v1/imports/llm-draft", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", Accept: "application/json", "X-CSRF-Token": csrfToken() },
      body: JSON.stringify(body),
    });
    if (!response.ok) {
      let problem = {};
      try { problem = await response.json(); } catch (_) { problem = {}; }
      if (response.status === 401) throw new Error("Нужен вход: откройте /ui/, войдите и вернитесь на эту страницу.");
      throw new Error(problem.detail || `Ошибка HTTP ${response.status}`);
    }
    render(await response.json());
  } catch (error) {
    showError(error.message);
  } finally {
    byId("draftBusy").classList.add("hidden");
    byId("draftSubmit").disabled = false;
  }
}

function download() {
  if (!lastDraft) return;
  const blob = new Blob([JSON.stringify(lastDraft, null, 2)], { type: "application/json" });
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = "ai-draft-import.json";
  link.click();
  URL.revokeObjectURL(link.href);
}

byId("draftForm").addEventListener("submit", submit);
byId("draftExample").addEventListener("click", () => { byId("draftText").value = EXAMPLE; });
byId("draftDownload").addEventListener("click", download);
