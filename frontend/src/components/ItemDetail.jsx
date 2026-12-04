import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowDownToLine, ArrowUpFromLine, Check, Loader2, X } from "lucide-react";
import { api } from "../api/client";
import { useAgentDrawer } from "../App";
import DataTable from "./DataTable";
import { Status, useToast } from "./ui";
import { day, dt, fmt, label, pct } from "../utils/format";

/* Live data behind each architecture card on the home page. */

const ENTITY_GROUPS = {
  erp: ["demand_orders", "products", "bom", "inventory", "material_supply"],
  mes: ["production_actuals", "downtime_events", "machine_telemetry", "machines", "lines", "routing", "stations"],
  quality: ["quality_inspections", "shift_calendar", "workforce_availability", "maintenance_windows"],
};
const AGENT_PAGE = { planning: "/planning", monitoring: "/monitoring", oee: "/oee" };
const INTRO = {
  erp: "Orders, products, bills of material, stock and incoming purchase orders from ERP and supply chain.",
  mes: "What the shop floor reports: output, stoppages, machine sensors, and the line and routing master data.",
  quality: "Inspection results, shift patterns, available people and planned maintenance.",
  gateway: "Every page and every other team talks to the app through this REST API.",
  repository: "Mapped team tables are kept in memory and refreshed in the background, so pages never wait on the database.",
  engines: "Deterministic calculations. These are the headline figures each engine produces right now.",
  "agent-planning": "Schedules every open order, checks material and labour, and explains lateness.",
  "agent-monitoring": "Compares output with target, watches every machine and raises alerts.",
  "agent-oee": "Measures availability, performance and quality, and ranks the losses.",
  approval: "Every planning run stops for a planner's decision before anything is published.",
  acks: "Alerts stay open until a supervisor confirms the action taken.",
  published: "The plan other teams currently work from.",
  alerts: "Alerts raised from production, scrap, downtime and machine health, newest first.",
  integration: "What this app shares with other teams, and how they read it.",
};

/** What each card takes in and gives out: the hand-offs between teams, engines and agents. */
const IO = {
  erp: ["Order, product, BOM, stock and PO tables from ERP and supply chain", "Demand and material inputs to the planning agent"],
  mes: ["Output, stoppage and sensor records from the shop floor", "Actuals to the monitoring and OEE agents; line master data to planning"],
  quality: ["Inspection results, shift calendars, headcount and maintenance windows", "Yield to monitoring, planned time to OEE, shifts and people to planning"],
  gateway: ["Requests from these pages and from other teams' systems", "JSON from the engines; shared tables to other teams"],
  repository: ["Mapped team tables in Neon", "Cached rows with standard column names to every engine"],
  engines: ["Cached rows and the thresholds in Settings", "Every figure in the app: schedules, attainment, OEE, losses"],
  "agent-planning": ["Orders, lines, routing, BOM, stock, POs, shifts, people, maintenance, and OEE per line from the OEE agent",
    "A schedule per line and shift, material and labour needs, late-order reasons; the published plan goes to monitoring"],
  "agent-monitoring": ["The published plan from planning, shop-floor actuals, downtime events, machine telemetry, inspections",
    "Attainment, downtime causes, machine health and alerts; actuals go on to OEE"],
  "agent-oee": ["Shop-floor actuals, downtime events, shift calendar, line rates",
    "OEE by line and shift, six big losses, ranked fixes; measured efficiency goes back to planning"],
  approval: ["Draft plans from the planning agent", "Approved plans to publishing, or a re-run with new options"],
  acks: ["Alerts from the monitoring agent", "Confirmed actions, kept for audit"],
  published: ["The approved plan", "Schedule, material and labour tables for other teams"],
  alerts: ["Monitoring thresholds applied to actuals and machines", "Open alerts for supervisors to act on"],
  integration: ["Published plans and daily OEE", "pa_out_* tables and /api/integration endpoints for other teams"],
};

/** Live data behind a home-page card, shown inline below the architecture. */
export default function ItemDetail({ item, onClose }) {
  const Icon = item.icon;
  const io = IO[item.id];
  return (
    <section className={`item-panel t-${item.tone}`} style={{ "--ic": `var(${item.ic})` }} aria-label={item.name}>
      <div className="dm-head">
        <span className="tile big"><Icon size={20} /></span>
        <div><small>{item.stage}</small><h2>{item.name}</h2></div>
        <button className="icon-btn" onClick={onClose} aria-label="Close details"><X size={18} /></button>
      </div>
      <p className="dm-intro">{INTRO[item.id]}</p>
      {io && (
        <div className="io-row">
          <div><span><ArrowDownToLine size={13} />Takes in</span><p>{io[0]}</p></div>
          <div><span><ArrowUpFromLine size={13} />Gives out</span><p>{io[1]}</p></div>
        </div>
      )}
      <Body id={item.id} />
    </section>
  );
}

function useLoad(fn, deps = []) {
  const [state, setState] = useState({ data: null, error: null });
  useEffect(() => {
    let live = true;
    fn().then(d => live && setState({ data: d, error: null })).catch(e => live && setState({ data: null, error: e.message }));
    return () => { live = false; };
  }, deps); // eslint-disable-line react-hooks/exhaustive-deps
  return state;
}

const Wait = () => <div className="empty small"><Loader2 size={18} className="spin" /> Loading live data…</div>;
const Err = ({ e }) => <div className="notice bad">{e}</div>;

function Chips({ items }) {
  return <div className="metric-row">{items.map(([l, v]) => <div key={l} className="metric-chip"><b>{v}</b><span>{l}</span></div>)}</div>;
}

function Body({ id }) {
  if (ENTITY_GROUPS[id]) return <Entities names={ENTITY_GROUPS[id]} />;
  if (id.startsWith("agent-")) return <AgentInfo agent={id.slice(6)} />;
  const C = { gateway: Gateway, repository: Repository, engines: Engines, approval: Approvals, acks: Alerts,
    alerts: Alerts, published: Published, integration: Integration }[id];
  return C ? <C id={id} /> : null;
}

// ---------------------------------------------------------------- source systems
function Entities({ names }) {
  const ents = useLoad(() => api.entities());
  const cache = useLoad(() => api.cache());
  const [sel, setSel] = useState(null);
  const [prev, setPrev] = useState(null);
  useEffect(() => {
    if (!sel) return;
    setPrev({ loading: true });
    api.entityPreview(sel).then(setPrev).catch(e => setPrev({ error: e.message }));
  }, [sel]);
  if (ents.error) return <Err e={ents.error} />;
  if (!ents.data) return <Wait />;
  const rows = ents.data.entities.filter(e => names.includes(e.name)).map(e => ({
    name: e.name, label: e.label, team: e.provider_hint, table: e.mapping?.table_name || "Not mapped",
    feeds: (e.used_by || []).map(u => label(u)).join(", "),
    rows: cache.data?.entities?.[e.name]?.rows ?? null, status: e.mapping ? (e.status === "mapped" ? "OK" : "PARTIAL") : (e.required_for?.length ? "MISSING" : "OPTIONAL_MISSING"),
  }));
  return (
    <>
      <DataTable rows={rows} onRowClick={r => setSel(r.name)} rowKey="name" columns={[
        { key: "label", label: "Data" }, { key: "team", label: "From team" },
        { key: "table", label: "Source table", render: r => <code>{r.table}</code> },
        { key: "feeds", label: "Feeds agent" },
        { key: "rows", label: "Rows", num: true, fmt: v => (v === null ? "–" : fmt(v)) },
        { key: "status", label: "Status", status: true },
      ]} />
      <p className="small muted">Click a row to see sample records.</p>
      {sel && (
        <div className="dm-section">
          <h4>Sample records: {rows.find(r => r.name === sel)?.label}</h4>
          {prev?.loading ? <Wait /> : prev?.error ? <Err e={prev.error} /> : <DataTable rows={(prev?.rows || []).slice(0, 8)} empty="No records." />}
        </div>
      )}
      <div className="dm-actions"><Link to="/data" className="ghost btn">Open Data hub</Link><Link to="/connectors" className="ghost btn">Connectors</Link></div>
    </>
  );
}

// ---------------------------------------------------------------- API and engines
function Gateway() {
  const h = useLoad(() => api.health());
  const c = useLoad(() => api.connectors());
  if (h.error) return <Err e={h.error} />;
  if (!h.data) return <Wait />;
  const db = c.data?.connectors?.[0];
  const routes = [
    ["/api/overview", "Planning, monitoring and OEE filtered by date, shift and line"],
    ["/api/planning", "Plans, orders, pipeline runs, approvals, CSV exports"],
    ["/api/monitoring", "Summary, live machine floor, alerts and acknowledgements"],
    ["/api/oee", "OEE summary, daily OEE publishing"],
    ["/api/cycle", "Closed-loop agent runs and reports"],
    ["/api/data", "Entity mappings, uploads, previews"],
    ["/api/integration", "Inbound orders and events, outbound plan and OEE"],
    ["/api/chat", "Conversations with the three agents"],
  ];
  return (
    <>
      <Chips items={[["API", h.data.ok ? "Up" : "Down"], ["Database", h.data.database ? "Connected" : "Not reachable"],
        ["AI", h.data.llm_mode === "domo" ? "Domo AI" : "Offline"], ["DB response", db?.latency_ms != null ? `${fmt(db.latency_ms)} ms` : "…"]]} />
      <DataTable rows={routes.map(([p, d]) => ({ p, d }))} columns={[{ key: "p", label: "Area", render: r => <code>{r.p}</code> }, { key: "d", label: "What it serves" }]} />
      <div className="dm-actions"><a className="ghost btn" href="/docs" target="_blank" rel="noreferrer">Open API docs</a></div>
    </>
  );
}

function Repository() {
  const c = useLoad(() => api.cache());
  if (c.error) return <Err e={c.error} />;
  if (!c.data) return <Wait />;
  const rows = Object.entries(c.data.entities || {}).map(([name, v]) => ({ name, ...v })).sort((a, b) => b.rows - a.rows);
  return (
    <>
      <Chips items={[["Entities cached", fmt(rows.length)], ["Rows in memory", fmt(rows.reduce((s, r) => s + r.rows, 0))],
        ["Last refresh", c.data.last_refresh ? dt(c.data.last_refresh) : "–"], ["Refresh took", c.data.last_duration_s != null ? `${c.data.last_duration_s} s` : "–"],
        ["Kept for", `${c.data.ttl_s} s`]]} />
      <DataTable rows={rows} columns={[{ key: "name", label: "Entity", fmt: v => label(v) }, { key: "rows", label: "Rows", num: true, fmt: v => fmt(v) },
        { key: "age_s", label: "Age, s", num: true }]} />
    </>
  );
}

function Engines() {
  const p = useLoad(() => api.plan("latest").catch(() => null));
  const m = useLoad(() => api.monitoring());
  const o = useLoad(() => api.oee());
  const k = p.data?.kpis || {}; const mk = m.data?.kpis || {}; const ov = o.data?.overall || {};
  return (
    <div className="engine-grid">
      <div><h4>Planning engine</h4>{p.data === null && !p.error ? <Wait /> : <Chips items={[["On time", pct(k.on_time_pct)], ["Orders", fmt(k.orders_total)], ["Late", fmt(k.orders_late)], ["Bottleneck", k.bottleneck_line || "–"]]} />}
        <p className="small muted">Finite-capacity scheduling, material availability (ATP), labour check.</p></div>
      <div><h4>Monitoring engine</h4>{!m.data && !m.error ? <Wait /> : <Chips items={[["Attainment", pct(mk.attainment_pct)], ["Output", fmt(mk.actual_qty)], ["Yield", pct(mk.yield_pct)], ["Downtime min", fmt(mk.downtime_min)]]} />}
        <p className="small muted">Plan vs actual, downtime pareto, machine health, alerts.</p></div>
      <div><h4>OEE engine</h4>{!o.data && !o.error ? <Wait /> : <Chips items={[["OEE", pct(ov.oee_pct)], ["Availability", pct(ov.availability_pct)], ["Performance", pct(ov.performance_pct)], ["Quality", pct(ov.quality_pct)]]} />}
        <p className="small muted">Availability × performance × quality, weighted by time; six big losses.</p></div>
    </div>
  );
}

// ---------------------------------------------------------------- agents
function AgentInfo({ agent }) {
  const drawer = useAgentDrawer();
  const a = useLoad(() => api.agents());
  const act = useLoad(() => api.activity(agent, 8), [agent]);
  const ents = useLoad(() => api.entities());
  const cache = useLoad(() => api.cache());
  const info = a.data?.find(x => x.key === agent);
  const inputs = (ents.data?.entities || []).filter(e => (e.used_by || []).includes(agent)).map(e => ({
    name: e.name, label: e.label, team: e.provider_hint, need: (e.required_for || []).includes(agent) ? "Required" : "Optional",
    rows: cache.data?.entities?.[e.name]?.rows ?? null,
    status: e.mapping ? (e.status === "mapped" ? "OK" : "PARTIAL") : ((e.required_for || []).includes(agent) ? "MISSING" : "OPTIONAL_MISSING"),
  })).sort((x, y) => (y.need === "Required") - (x.need === "Required") || x.label.localeCompare(y.label));
  return (
    <>
      <h4 className="sub">Inputs it uses, by team</h4>
      {ents.error ? <Err e={ents.error} /> : !ents.data ? <Wait /> : (
        <DataTable rows={inputs} rowKey="name" columns={[
          { key: "label", label: "Input" }, { key: "team", label: "From team" }, { key: "need", label: "Need" },
          { key: "rows", label: "Rows", num: true, fmt: v => (v === null ? "–" : fmt(v)) },
          { key: "status", label: "Status", status: true },
        ]} />
      )}
      {a.error && <Err e={a.error} />}
      {!a.data ? <Wait /> : info && (
        <>
          <h4 className="sub">Tools it can call</h4>
          <div className="tool-chips">{info.tools.map(t => <code key={t}>{t}</code>)}</div>
          <h4 className="sub">Try asking</h4>
          <ul className="insights">{(info.suggestions || []).slice(0, 3).map(s => <li key={s}>{s}</li>)}</ul>
        </>
      )}
      <h4 className="sub">Recent activity</h4>
      {!act.data ? <Wait /> : !act.data.length ? <div className="empty small">No activity yet.</div> : (
        <DataTable rows={act.data} columns={[{ key: "at", label: "When", fmt: dt }, { key: "title", label: "What" }, { key: "status", label: "Status", status: true }]} />
      )}
      <div className="dm-actions">
        <Link to={AGENT_PAGE[agent]} className="ghost btn">Open {label(agent)} page</Link>
        <button className="primary" onClick={() => drawer.open(agent)}>Ask the {label(agent)} agent</button>
      </div>
    </>
  );
}

// ---------------------------------------------------------------- governance
function Approvals() {
  const r = useLoad(() => api.pipelineRuns());
  if (r.error) return <Err e={r.error} />;
  if (!r.data) return <Wait />;
  const waiting = r.data.filter(x => x.status === "AWAITING_APPROVAL").length;
  return (
    <>
      <Chips items={[["Runs", fmt(r.data.length)], ["Waiting for approval", fmt(waiting)],
        ["Published", fmt(r.data.filter(x => x.status === "PUBLISHED").length)], ["Rejected", fmt(r.data.filter(x => x.status === "REJECTED").length)]]} />
      <DataTable rows={r.data} columns={[{ key: "created_at", label: "Started", fmt: dt }, { key: "trigger", label: "Trigger", fmt: v => label(v) },
        { key: "status", label: "Status", status: true }, { key: "approved_by", label: "Decided by" }, { key: "note", label: "Note" }]} />
      <div className="dm-actions"><Link to="/planning" className="primary btn">Review in Planning</Link></div>
    </>
  );
}

function Alerts({ id }) {
  const toast = useToast();
  const m = useLoad(() => api.monitoring());
  const [acked, setAcked] = useState({});
  if (m.error) return <Err e={m.error} />;
  if (!m.data) return <Wait />;
  const all = (m.data.alerts || []).map(a => ({ ...a, acknowledged: a.acknowledged || acked[a.id] }));
  const open = all.filter(a => !a.acknowledged);
  const byType = Object.entries(all.reduce((s, a) => ({ ...s, [a.type]: (s[a.type] || 0) + 1 }), {}));
  async function ack(aid) {
    await api.ackAlert(aid); setAcked(x => ({ ...x, [aid]: true })); toast("Alert acknowledged");
  }
  const rows = id === "acks" ? all : open;
  return (
    <>
      <Chips items={[["Open", fmt(open.length)], ["Acknowledged", fmt(all.length - open.length)], ["High, open", fmt(open.filter(a => a.severity === "high").length)],
        ...byType.slice(0, 3).map(([t, n]) => [label(t), fmt(n)])]} />
      <div className="list dm-list">
        {rows.slice(0, 25).map(a => (
          <div key={a.id} className={"item " + a.severity + (a.acknowledged ? " acked" : "")}>
            <div className="bar" /><div><b>{a.message}</b><p>{label(a.type)}, {a.date}</p></div>
            <div>{!a.acknowledged ? <button className="icon-btn" title="Acknowledge" aria-label="Acknowledge alert" onClick={() => ack(a.id)}><Check size={15} /></button> : <span className="small muted">Done</span>}</div>
          </div>
        ))}
        {!rows.length && <div className="empty small">No alerts.</div>}
      </div>
      <div className="dm-actions"><Link to="/monitoring" className="primary btn">Open Monitoring</Link></div>
    </>
  );
}

// ---------------------------------------------------------------- closed loop
function Published() {
  const p = useLoad(() => api.plan("latest"));
  if (p.error) return <Err e={p.error} />;
  if (!p.data) return <Wait />;
  const k = p.data.kpis || {};
  return (
    <>
      <div className="row" style={{ alignItems: "center", marginBottom: 10 }}><Status value={p.data.status} /><span className="small muted">Created {dt(p.data.created_at)} · horizon {day(k.horizon_start)} to {day(k.horizon_end)}</span></div>
      <Chips items={[["On time", pct(k.on_time_pct)], ["Scheduled", `${fmt(k.orders_scheduled)}/${fmt(k.orders_total)}`], ["Late", fmt(k.orders_late)],
        ["Units", fmt(k.total_qty)], ["Bottleneck", k.bottleneck_line || "–"]]} />
      <h4 className="sub">First deliveries</h4>
      <DataTable rows={(p.data.orders || []).slice().sort((a, b) => String(a.due_date).localeCompare(String(b.due_date))).slice(0, 10)} columns={[
        { key: "order_id", label: "Order" }, { key: "product_id", label: "Product" }, { key: "quantity", label: "Qty", num: true, fmt: v => fmt(v) },
        { key: "due_date", label: "Due", fmt: day }, { key: "planned_finish", label: "Planned finish", fmt: v => (v ? v.replace("T", " ").slice(0, 16) : "–") },
        { key: "status", label: "Status", status: true }]} />
      <div className="dm-actions"><Link to={`/planning?plan=${p.data.id}`} className="primary btn">Open plan</Link></div>
    </>
  );
}

function Integration() {
  const p = useLoad(() => api.plan("latest"));
  if (p.error) return <Err e={p.error} />;
  if (!p.data) return <Wait />;
  const r = p.data;
  const outs = [
    ["pa_out_production_schedule", "Workforce, shop floor", r.schedule?.length, "GET /api/integration/plan/schedule"],
    ["pa_out_order_plan", "Customer service, supply chain", r.orders?.length, "GET /api/integration/plan/schedule"],
    ["pa_out_material_requirements", "Inventory, procurement", r.material_summary?.length, "GET /api/integration/plan/material-requirements"],
    ["pa_out_material_shortages", "Procurement", r.material_shortages?.length, "GET /api/integration/plan/material-requirements"],
    ["pa_out_labour_requirements", "Workforce", r.labour?.by_shift?.length, "GET /api/integration/plan/labour"],
    ["pa_out_oee_daily", "Maintenance, leadership", null, "GET /api/integration/oee/daily"],
  ].map(([t, team, rows, ep]) => ({ t, team, rows, ep }));
  return (
    <>
      <div className="row" style={{ alignItems: "center", marginBottom: 10 }}>
        <span className="small">Shared plan:</span><Status value={r.status} /><span className="small muted">{dt(r.created_at)}</span>
      </div>
      <DataTable rows={outs} columns={[{ key: "t", label: "Shared table", render: x => <code>{x.t}</code> }, { key: "team", label: "Read by" },
        { key: "rows", label: "Rows", num: true, fmt: v => (v == null ? "–" : fmt(v)) }, { key: "ep", label: "API", render: x => <code>{x.ep}</code> }]} />
      <p className="small muted">Other teams send orders in with <code>POST /api/integration/demand-orders</code> and data-change events with <code>POST /api/integration/events</code>.</p>
      <div className="dm-actions"><Link to="/connectors" className="ghost btn">Connectors</Link></div>
    </>
  );
}
