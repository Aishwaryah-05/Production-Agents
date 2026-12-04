export const fmt = (v, d = 0) =>
  v === null || v === undefined || Number.isNaN(v) ? "–" : Number(v).toLocaleString(undefined, { maximumFractionDigits: d, minimumFractionDigits: d });
export const pct = (v, d = 1) => (v === null || v === undefined ? "–" : `${Number(v).toFixed(d)}%`);
export const day = s => (s ? String(s).slice(0, 10) : "–");
export const dt = s => (s ? String(s).replace("T", " ").slice(0, 16) : "–");
export const shortDay = s => {
  if (!s) return "";
  const d = new Date(String(s).slice(0, 10) + "T00:00:00");
  return d.toLocaleDateString(undefined, { day: "numeric", month: "short" });
};
export const sevClass = s => ({ high: "bad", medium: "warn", low: "info" }[s] || "");
export const statusClass = s =>
  ({ SCHEDULED: "ok", OK: "ok", ON_TRACK: "ok", COMPLETE: "ok", WORLD_CLASS: "ok", READY: "ok", DONE: "ok",
     ON_TARGET: "info", RUNNING: "info", OPTIONAL_MISSING: "info", PUBLISHED: "purple",
     DELAYED: "warn", BEHIND: "warn", WARNING: "warn", BELOW_TARGET: "warn", PARTIAL: "warn", WAITING_MATERIAL: "warn",
     STALE: "warn", AWAITING_APPROVAL: "warn",
     SHORT: "bad", LATE: "bad", ON_TIME: "ok", OVERDUE: "bad", CRITICAL: "bad", UNSCHEDULED: "bad", NO_LINE: "bad",
     MISSING: "bad", FAILED: "bad", REJECTED: "bad", BEYOND_HORIZON: "info" }[s] || "");
export const label = s => (s ? String(s).replace(/_/g, " ").toLowerCase().replace(/^\w/, c => c.toUpperCase()) : "–");
export const relAge = hours => {
  if (hours === null || hours === undefined || Number.isNaN(hours)) return "–";
  if (hours < 1) return `${Math.max(1, Math.round(hours * 60))}m ago`;
  if (hours < 48) return `${Math.round(hours)}h ago`;
  return `${Math.round(hours / 24)}d ago`;
};
