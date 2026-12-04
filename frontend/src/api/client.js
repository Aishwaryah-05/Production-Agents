// Thin wrapper around the FastAPI backend. In dev, /api is proxied by Vite.
const BASE = import.meta.env.VITE_API_BASE || "";

async function req(path, { method = "GET", body, form } = {}) {
  const opts = { method, headers: {} };
  if (form) opts.body = form;
  else if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const r = await fetch(BASE + path, opts);
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`;
    try { const j = await r.json(); msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch { /* ignore */ }
    throw new Error(msg);
  }
  const ct = r.headers.get("content-type") || "";
  return ct.includes("json") ? r.json() : r.text();
}

const qs = (o = {}) => {
  const p = Object.entries(o).filter(([, v]) => v !== undefined && v !== null && v !== "");
  return p.length ? "?" + new URLSearchParams(p).toString() : "";
};

export const api = {
  health: () => req("/api/health"),
  llmPing: () => req("/api/llm/ping"),
  connectors: () => req("/api/connectors"),
  cache: () => req("/api/cache"),
  activity: (agent, limit) => req(`/api/activity${qs({ agent, limit })}`),

  // closed-loop agent run
  runCycle: () => req("/api/cycle/run", { method: "POST" }),
  cycles: () => req("/api/cycle/runs"),
  cycle: id => req(`/api/cycle/runs/${id}`),
  cycleReportUrl: (id, kind) => `${BASE}/api/cycle/runs/${id}/report.${kind}${kind === "html" ? "?print=true" : ""}`,
  settings: () => req("/api/settings"),
  saveSettings: (section, values) => req(`/api/settings/${section}`, { method: "PUT", body: values }),
  resetSettings: section => req(`/api/settings/${section}/reset`, { method: "POST" }),

  // data hub
  entities: () => req("/api/data/entities"),
  tables: () => req("/api/data/tables"),
  tableColumns: t => req(`/api/data/tables/${encodeURIComponent(t)}/columns`),
  tablePreview: t => req(`/api/data/tables/${encodeURIComponent(t)}/preview`),
  suggest: (entity, table) => req(`/api/data/suggest/${entity}${qs({ table })}`),
  saveMapping: (entity, body) => req(`/api/data/mappings/${entity}`, { method: "PUT", body }),
  deleteMapping: entity => req(`/api/data/mappings/${entity}`, { method: "DELETE" }),
  entityPreview: entity => req(`/api/data/entities/${entity}/preview`),
  upload: (file, table_name, mode, entity) => {
    const f = new FormData();
    f.append("file", file); f.append("table_name", table_name || ""); f.append("mode", mode || "replace"); f.append("entity", entity || "");
    return req("/api/data/upload", { method: "POST", form: f });
  },

  // planning
  runPlan: params => req("/api/planning/run", { method: "POST", body: params }),
  plans: () => req("/api/planning/plans"),
  plan: id => req(`/api/planning/plans/${id}`),
  publishPlan: id => req(`/api/planning/plans/${id}/publish`, { method: "POST" }),
  deletePlan: id => req(`/api/planning/plans/${id}`, { method: "DELETE" }),
  planInsight: id => req(`/api/planning/plans/${id}/insight`, { method: "POST" }),
  exportUrl: (id, kind) => `${BASE}/api/planning/plans/${id}/export/${kind}`,
  orders: () => req("/api/planning/orders"),
  addOrder: o => req("/api/planning/orders", { method: "POST", body: o }),
  deleteOrder: id => req(`/api/planning/orders/${encodeURIComponent(id)}`, { method: "DELETE" }),

  // planning pipeline
  pipelineReadiness: () => req("/api/planning/pipeline/readiness"),
  runPipeline: params => req("/api/planning/pipeline/run", { method: "POST", body: params || {} }),
  pipelineRuns: () => req("/api/planning/pipeline/runs"),
  pipelineRun: id => req(`/api/planning/pipeline/runs/${id}`),
  approvePipelineRun: (id, body) => req(`/api/planning/pipeline/runs/${id}/approve`, { method: "POST", body }),
  rejectPipelineRun: (id, body) => req(`/api/planning/pipeline/runs/${id}/reject`, { method: "POST", body }),
  explainPipelineStep: (id, key) => req(`/api/planning/pipeline/runs/${id}/steps/${key}/explain`, { method: "POST" }),

  // overview (filtered by date range, shift and line)
  overviewFilters: () => req("/api/overview/filters"),
  overview: p => req(`/api/overview/summary${qs(p)}`),

  // monitoring & oee
  monitoring: p => req(`/api/monitoring/summary${qs(p)}`),
  monitoringLive: p => req(`/api/monitoring/live${qs(p)}`),
  ackAlert: id => req(`/api/monitoring/alerts/${id}/ack`, { method: "POST", body: {} }),
  monitoringInsight: p => req(`/api/monitoring/insight${qs(p)}`, { method: "POST" }),
  oee: p => req(`/api/oee/summary${qs(p)}`),
  oeeInsight: p => req(`/api/oee/insight${qs(p)}`, { method: "POST" }),
  oeePublish: p => req(`/api/oee/publish${qs(p)}`, { method: "POST" }),

  // chat
  agents: () => req("/api/chat/agents"),
  conversations: agent => req(`/api/chat/conversations${qs({ agent })}`),
  messages: id => req(`/api/chat/conversations/${id}/messages`),
  deleteConversation: id => req(`/api/chat/conversations/${id}`, { method: "DELETE" }),
  chat: (agent, conversation_id, message) => req("/api/chat", { method: "POST", body: { agent, conversation_id, message } }),
};
