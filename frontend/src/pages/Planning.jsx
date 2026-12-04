import { useEffect, useMemo, useState } from "react";
import { Bar, BarChart, CartesianGrid, Legend, Line, ComposedChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Link, useSearchParams } from "react-router-dom";
import { Play, Plus, Repeat, Send, Trash2 } from "lucide-react";
import { api } from "../api/client";
import { useAgentDrawer } from "../App";
import ActivityFeed from "../components/ActivityFeed";
import DataTable from "../components/DataTable";
import Gantt from "../components/Gantt";
import InputDetail from "../components/InputDetail";
import PlanningPipeline from "../components/PlanningPipeline";
import { Band, ErrorNote, Fig, Loading, Modal, Panel, Status, Tabs, useToast } from "../components/ui";
import { useChartColors } from "../hooks/useChartColors";
import { dt, fmt, label, pct, relAge, shortDay } from "../utils/format";

export default function Planning() {
  const toast = useToast();
  const agent = useAgentDrawer();
  const c = useChartColors();
  const [search] = useSearchParams();
  const [plan, setPlan] = useState(null);
  const [plans, setPlans] = useState([]);
  const [readiness, setReadiness] = useState(null);
  const [openInput, setOpenInput] = useState(null);
  const [runs, setRuns] = useState([]);
  const [activeRun, setActiveRun] = useState(null);
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState(null);
  const [params, setParams] = useState({ start_date: "", horizon_days: "", efficiency_source: "fixed", efficiency_pct: "", plant_id: "", material_constrained: true });
  const [tab, setTab] = useState("orders");
  const [selected, setSelected] = useState(null);
  const [showAdd, setShowAdd] = useState(false);
  const [inbox, setInbox] = useState([]);

  const loadPlans = () => api.plans().then(setPlans).catch(() => {});
  const loadInbox = () => api.orders().then(setInbox).catch(() => setInbox([]));
  const loadReadiness = () => api.pipelineReadiness().then(setReadiness).catch(() => {});
  const loadRuns = async (pickLatest = false) => {
    try {
      const rs = await api.pipelineRuns();
      setRuns(rs);
      if (pickLatest && rs.length) {
        const full = await api.pipelineRun(rs[0].id);
        setActiveRun(full);
        if (full.plan_id) api.plan(full.plan_id).then(setPlan).catch(() => {});
      }
    } catch { /* ignore */ }
  };

  useEffect(() => {
    // ?plan=<id> opens a specific plan, e.g. the draft re-plan from a closed-loop run
    api.plan(search.get("plan") || "latest").then(setPlan).catch(() => setPlan(null)).finally(() => setLoading(false));
    loadPlans(); loadInbox(); loadReadiness(); loadRuns(true);
    const t = setInterval(loadReadiness, 30000);
    return () => clearInterval(t);
  }, []);

  useEffect(() => {
    if (activeRun?.status !== "RUNNING") return undefined;
    const t = setInterval(async () => {
      try {
        const updated = await api.pipelineRun(activeRun.id);
        setActiveRun(updated);
        if (updated.status !== "RUNNING") {
          loadRuns(false);
          loadPlans();
          if (updated.plan_id) api.plan(updated.plan_id).then(setPlan).catch(() => {});
        }
      } catch { /* ignore */ }
    }, 1000);
    return () => clearInterval(t);
  }, [activeRun?.id, activeRun?.status]);

  function buildParams() {
    const p = Object.fromEntries(Object.entries(params).filter(([, v]) => v !== "" && v !== null));
    ["horizon_days", "efficiency_pct"].forEach(k => p[k] !== undefined && (p[k] = Number(p[k])));
    return p;
  }

  async function runPipeline() {
    setRunning(true); setError(null); 
    try {
      const r = await api.runPipeline(buildParams());
      setActiveRun(r);
      loadRuns(false);
      toast("Planning pipeline started");
    } catch (e) { setError(e.message); } finally { setRunning(false); }
  }

  async function handlePipelineDecision(action, payload) {
    if (!activeRun) return null;
    if (action === "explain") {
      return api.explainPipelineStep(activeRun.id, payload);
    }
    const updated = action === "approve"
      ? await api.approvePipelineRun(activeRun.id, payload)
      : await api.rejectPipelineRun(activeRun.id, payload);
    setActiveRun(updated);
    loadRuns(false);
    loadPlans();
    if (updated.plan_id) api.plan(updated.plan_id).then(setPlan).catch(() => {});
    toast(action === "approve" ? "Plan approved and published to pa_out_* tables" : "Plan rejected");
    return updated;
  }

  async function selectRun(id) {
    
    const full = await api.pipelineRun(id);
    setActiveRun(full);
    if (full.plan_id) setPlan(await api.plan(full.plan_id));
  }

  async function publish() {
    try {
      await api.publishPlan(plan.id);
      setPlan(p => ({ ...p, status: "PUBLISHED" })); loadPlans();
      toast("Plan published to the shared tables");
    } catch (e) { setError(e.message); }
  }

  const k = plan?.kpis || {};
  const lines = useMemo(() => plan?.line_utilization || [], [plan]);
  const selOrder = plan?.orders?.find(o => o.order_id === selected);
  const utilByDate = useMemo(() => {
    const m = {};
    (plan?.daily_utilization || []).forEach(u => { (m[u.date] ||= { date: u.date })[u.line_id] = u.utilization_pct; });
    return Object.values(m).filter(r => Object.keys(r).some(k2 => k2 !== "date" && r[k2] > 0));
  }, [plan]);
  const lineIds = lines.map(l => l.line_id);
  const palette = [c.chartC1, c.chartC2, c.chartC3, c.chartC4, c.chartO2, c.chartO4];

  const isPipeRunning = activeRun?.status === "RUNNING";
  const missingReq = readiness?.missing_required || [];
  const runDisabledReason = missingReq.length
    ? `Missing required inputs: ${missingReq.join(", ")}`
    : isPipeRunning ? "A pipeline run is already in progress" : "";
  const autoSource = activeRun?.trigger?.startsWith("auto:") ? activeRun.trigger.slice(5) : null;

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Production planning</h1>
          <p>Schedules every open order on the lines that can make it, shift by shift, and holds an order back only until its
            components are in stock.</p>
        </div>
        <div className="actions">
          <button className="ghost" onClick={() => setShowAdd(true)}><Plus size={15} />Add order</button>
          <Link className="ghost btn" to="/cycle" title="Plan, monitor, measure OEE and re-plan in one run"><Repeat size={15} />Run full loop</Link>
          <button className="primary" onClick={runPipeline} disabled={running || Boolean(runDisabledReason)} title={runDisabledReason || "Run the 9-step planning pipeline"}>
            <Play size={15} />{isPipeRunning ? "Pipeline running…" : running ? "Starting…" : "Run planning agent"}
          </button>
        </div>
      </div>

      <Panel title="Inputs from other teams" note={readiness ? `${readiness.summary || ""} Click an input to see what it gives.` : "Checking readiness…"} style={{ marginBottom: 18 }}>
        {!readiness ? <Loading text="Checking upstream inputs" /> : (
          <>
            <div className="inputs-grid">
              {(readiness.details || []).map(inp => (
                <button key={inp.entity} className={"input-row" + (openInput === inp.entity ? " on" : "")} aria-expanded={openInput === inp.entity}
                  onClick={() => setOpenInput(cur => (cur === inp.entity ? null : inp.entity))}>
                  <span className="meta">
                    <b>{inp.label}</b>
                    <small>{inp.provider_hint}{inp.required ? " · required" : ""}</small>
                  </span>
                  <span className="right">
                    <Status value={inp.status} />
                    <small>{fmt(inp.row_count)} rows · {inp.age_hours !== null && inp.age_hours !== undefined ? relAge(inp.age_hours) : "no date"}</small>
                  </span>
                </button>
              ))}
            </div>
            {openInput && readiness.details?.find(i => i.entity === openInput) && (
              <InputDetail input={readiness.details.find(i => i.entity === openInput)} onClose={() => setOpenInput(null)} />
            )}
          </>
        )}
      </Panel>

      <div className="panel" style={{ marginBottom: 18 }}>
        <div className="row" style={{ alignItems: "center", justifyContent: "space-between" }}>
          <div className="small muted">
            {runDisabledReason ? runDisabledReason : "All required inputs ready. Run the planning agent or review previous runs."}
          </div>
          <div className="row">
            {runs.length > 0 && (
              <label className="field">Pipeline runs
                <select value={activeRun?.id || ""} onChange={e => selectRun(e.target.value)}>
                  {runs.map(r => (
                    <option key={r.id} value={r.id}>
                      {dt(r.created_at)} · {r.trigger.startsWith("auto:") ? `Auto (${r.trigger.slice(5)})` : "Manual"} · {label(r.status)}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {plans.length > 0 && (
              <label className="field">Saved plans
                <select value={plan?.id || ""} onChange={async e => { setPlan(await api.plan(e.target.value)); }}>
                  {plans.map(p => <option key={p.id} value={p.id}>{dt(p.created_at)} ({p.status.toLowerCase()}, {pct(p.kpis?.on_time_pct)} on time)</option>)}
                </select>
              </label>
            )}
          </div>
        </div>
        <details className="options-box">
          <summary>Plan options</summary>
          <div className="row">
            <label className="field">Start date<input type="date" value={params.start_date} onChange={e => setParams({ ...params, start_date: e.target.value })} /></label>
            <label className="field">Horizon (days)<input type="number" min="1" placeholder="Auto" style={{ width: 110 }} value={params.horizon_days} onChange={e => setParams({ ...params, horizon_days: e.target.value })} /></label>
            <label className="field">Efficiency source
              <select value={params.efficiency_source} onChange={e => setParams({ ...params, efficiency_source: e.target.value })}>
                <option value="fixed">Fixed %</option>
                <option value="oee">OEE per line (40–95%)</option>
              </select>
            </label>
            <label className="field">Efficiency %<input type="number" min="10" max="100" placeholder="From settings" style={{ width: 130 }} value={params.efficiency_pct} onChange={e => setParams({ ...params, efficiency_pct: e.target.value })} /></label>
            <label className="field">Plant<input placeholder="All plants" style={{ width: 130 }} value={params.plant_id} onChange={e => setParams({ ...params, plant_id: e.target.value })} /></label>
            <label className="field" style={{ flexDirection: "row", alignItems: "center", gap: 8, paddingBottom: 8 }}>
              <input type="checkbox" checked={params.material_constrained} onChange={e => setParams({ ...params, material_constrained: e.target.checked })} />
              Wait for material before starting
            </label>
          </div>
          <p className="small muted" style={{ margin: "10px 0 0" }}>
            Leave fields empty to use defaults: start today (or the earliest release date for historic data) and a horizon that covers the latest due date.
          </p>
        </details>
      </div>

      {autoSource && (
        <div className="notice" style={{ marginBottom: 18 }}>
          Started automatically after <b>{autoSource}</b> sent new inputs ({dt(activeRun.created_at)}).
        </div>
      )}

      <ErrorNote error={error} />

      <PlanningPipeline run={activeRun} plan={plan} onDecision={handlePipelineDecision} />

      <div style={{ margin: "18px 0" }}><ActivityFeed agent="planning" title="Planning actions" maxHeight={300} /></div>

      {loading ? <Loading /> : !plan ? (
        <div className="panel empty"><b>No plan yet</b>Map your orders and lines in the Data hub, then run the planning agent.</div>
      ) : (
        <>
          {(plan.warnings || []).length > 0 && <div className="notice warn">{plan.warnings.slice(0, 3).join(" ")}</div>}
          <div className="row" style={{ marginBottom: 12, alignItems: "center" }}>
            <Status value={plan.status} />
            <span className="small muted">Created {dt(plan.created_at)}. Horizon {k.horizon_start} to {k.horizon_end} ({k.horizon_start_reason?.toLowerCase()}).</span>
            <div style={{ marginLeft: "auto" }} className="row">
              <select aria-label="Download CSV" defaultValue="" onChange={e => { if (e.target.value) window.open(api.exportUrl(plan.id, e.target.value)); e.target.value = ""; }}>
                <option value="" disabled>Download CSV</option>
                <option value="schedule">Schedule</option><option value="orders">Orders</option>
                <option value="materials">Material requirements</option><option value="labour">Labour</option>
              </select>
              <button className="primary" onClick={publish} disabled={plan.status === "PUBLISHED"}><Send size={15} />{plan.status === "PUBLISHED" ? "Published" : "Publish plan"}</button>
            </div>
          </div>

          <Band>
            <Fig lead value={pct(k.on_time_pct)} label={`on time (${k.orders_on_time} of ${k.orders_total} orders)`} />
            <Fig value={fmt(k.orders_late)} label={`late: ${k.orders_late_material ?? 0} material, ${k.orders_late_capacity ?? 0} capacity`} />
            <Fig value={fmt(k.orders_unscheduled)} label="not scheduled in horizon" />
            <Fig value={fmt(k.total_qty)} label="units planned" />
            <Fig value={pct(k.bottleneck_utilization_pct)} label={`bottleneck load, ${k.bottleneck_line ?? "–"}`} />
            <Fig value={fmt(plan.labour?.summary?.labour_hours)} label="labour hours needed" />
          </Band>

          <div className="grid">
            <Panel span={12} title="What to do" note="Generated from the plan">
              <div className="list">
                {plan.recommendations.map((r, i) => (
                  <div key={i} className={"item " + r.severity}><div className="bar" /><div><b>{r.title}</b><p>{r.detail}</p></div>
                    <div><button className="link" onClick={() => agent.open("planning")}>Ask why</button></div></div>
                ))}
              </div>
            </Panel>
          </div>

          <div className="grid">
            <Panel title="Schedule by line" note="Click a bar to see the order">
              <Gantt schedule={plan.schedule} orders={plan.orders} lines={lines} selected={selected} onSelect={setSelected} />
              {selOrder && (
                <div className="notice" style={{ marginTop: 14 }}>
                  <div style={{ flex: 1 }}>
                    <b>{selOrder.order_id}</b>: {fmt(selOrder.quantity)} × {selOrder.product_id}, due {selOrder.due_date}, planned {dt(selOrder.planned_start)} to {dt(selOrder.planned_finish)}.{" "}
                    {selOrder.late_days ? `Late by ${selOrder.late_days} days (${selOrder.late_reason?.toLowerCase()}).` : "On time."}{" "}
                    {selOrder.gating_materials?.length ? `Waited for ${selOrder.gating_materials.join(", ")} until ${selOrder.material_ready_date}.` : ""}
                  </div>
                  <button className="link" onClick={() => setSelected(null)}>Clear</button>
                </div>
              )}
            </Panel>
          </div>

          <div className="panel">
            <Tabs value={tab} onChange={setTab} tabs={[
              { key: "orders", label: "Orders", count: plan.orders.length },
              { key: "materials", label: "Material", count: plan.material_summary.filter(m => m.status === "SHORT").length || undefined },
              { key: "load", label: "Line load" },
              { key: "labour", label: "Labour" },
              { key: "inbox", label: "Order inbox", count: inbox.length },
            ]} />
            {tab === "orders" && (
              <DataTable rows={plan.orders} rowKey="order_id" onRowClick={r => setSelected(r.order_id)} columns={[
                { key: "order_id", label: "Order" }, { key: "product_id", label: "Product" },
                { key: "quantity", label: "Qty", num: true, fmt: v => fmt(v) }, { key: "priority", label: "Priority" },
                { key: "plant_id", label: "Plant" }, { key: "due_date", label: "Due" },
                { key: "planned_start", label: "Start", fmt: dt }, { key: "planned_finish", label: "Finish", fmt: dt },
                { key: "status", label: "Status", render: r => <Status value={r.status === "SCHEDULED" ? (r.late_days > 0 ? "LATE" : "ON_TIME") : r.status} /> },
                { key: "late_days", label: "Days late", num: true, fmt: v => (v ? v : "–") },
                { key: "late_reason", label: "Cause" }, { key: "material_status", label: "Material", status: true },
              ]} />
            )}
            {tab === "materials" && (
              <>
                <p className="small muted" style={{ marginTop: 0 }}>
                  Stock at start comes from the inventory snapshot, incoming from open purchase orders. "Delayed" orders started only once their components arrived.
                </p>
                <DataTable rows={plan.material_summary} columns={[
                  { key: "material_id", label: "Material" }, { key: "plant_id", label: "Plant" },
                  { key: "required_qty", label: "Required", num: true, fmt: v => fmt(v) },
                  { key: "available_at_start", label: "Stock at start", num: true, fmt: v => fmt(v) },
                  { key: "incoming_qty", label: "Incoming", num: true, fmt: v => fmt(v) },
                  { key: "short_qty", label: "Short", num: true, fmt: v => fmt(v) }, { key: "status", label: "Status", status: true },
                ]} />
                {plan.material_shortages.length > 0 && (<><h3 style={{ fontSize: 14, margin: "18px 0 8px" }}>Shortages by order</h3><DataTable rows={plan.material_shortages} /></>)}
              </>
            )}
            {tab === "load" && (
              <>
                <DataTable rows={lines} columns={[
                  { key: "line_id", label: "Line" }, { key: "stage", label: "Stage" }, { key: "plant_id", label: "Plant" },
                  { key: "used_min", label: "Loaded minutes", num: true, fmt: v => fmt(v) },
                  { key: "capacity_min", label: "Capacity minutes", num: true, fmt: v => fmt(v) },
                  { key: "utilization_pct", label: "Load", num: true, fmt: v => pct(v) },
                ]} />
                <div style={{ height: 280, marginTop: 16 }}>
                  <ResponsiveContainer>
                    <BarChart data={utilByDate} margin={{ top: 8, right: 8, left: -12, bottom: 0 }}>
                      <CartesianGrid stroke={c.chartAxis} strokeOpacity={0.15} vertical={false} />
                      <XAxis dataKey="date" tickFormatter={shortDay} tick={{ fill: c.chartAxis, fontSize: 11 }} />
                      <YAxis unit="%" tick={{ fill: c.chartAxis, fontSize: 11 }} />
                      <Tooltip contentStyle={{ background: c.chartSurface, border: 0, borderRadius: 10 }} formatter={v => pct(v)} />
                      <Legend />
                      {lineIds.map((l, i) => <Bar key={l} dataKey={l} fill={palette[i % palette.length]} radius={[3, 3, 0, 0]} />)}
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </>
            )}
            {tab === "labour" && (
              <>
                <p className="small muted" style={{ marginTop: 0 }}>
                  Peak {fmt(plan.labour?.summary?.peak_headcount)} people per shift. Map "Workforce availability" from the workforce team to see gaps.
                </p>
                <div style={{ height: 240, marginBottom: 12 }}>
                  <ResponsiveContainer>
                    <ComposedChart data={plan.labour?.by_shift?.map(r => ({ ...r, key: `${r.date.slice(5)} ${r.shift_id}` }))} margin={{ top: 8, right: 8, left: -12 }}>
                      <CartesianGrid stroke={c.chartAxis} strokeOpacity={0.15} vertical={false} />
                      <XAxis dataKey="key" tick={{ fill: c.chartAxis, fontSize: 10 }} minTickGap={24} />
                      <YAxis tick={{ fill: c.chartAxis, fontSize: 11 }} />
                      <Tooltip contentStyle={{ background: c.chartSurface, border: 0, borderRadius: 10 }} />
                      <Bar dataKey="headcount_required" name="People needed" fill={c.chartC3} />
                      {plan.labour?.by_shift?.some(r => r.headcount_available !== undefined) &&
                        <Line dataKey="headcount_available" name="People available" stroke={c.chartC2} dot={false} />}
                    </ComposedChart>
                  </ResponsiveContainer>
                </div>
                <DataTable rows={plan.labour?.by_shift || []} />
              </>
            )}
            {tab === "inbox" && (
              <>
                <p className="small muted" style={{ marginTop: 0 }}>
                  Open orders from the mapped orders table plus any pushed by supply chain (POST /api/integration/demand-orders) or added here. Create a new plan to include changes.
                </p>
                <DataTable rows={inbox} columns={[
                  { key: "order_id", label: "Order" }, { key: "product_id", label: "Product" },
                  { key: "quantity", label: "Qty", num: true, fmt: v => fmt(v) }, { key: "due_date", label: "Due", fmt: v => (v ? v.slice(0, 10) : "–") },
                  { key: "priority", label: "Priority" }, { key: "plant_id", label: "Plant" }, { key: "status", label: "Status" },
                  { key: "source", label: "Source" },
                  { key: "x", label: "", render: r => r.source !== "mapped table" &&
                    <button className="icon-btn" aria-label={`Remove ${r.order_id}`} onClick={async e => { e.stopPropagation(); await api.deleteOrder(r.order_id); loadInbox(); }}><Trash2 size={14} /></button> },
                ]} />
              </>
            )}
          </div>
        </>
      )}
      {showAdd && <AddOrder onClose={() => setShowAdd(false)} onSaved={() => { setShowAdd(false); loadInbox(); toast("Order added. Create a plan to schedule it."); }} />}
    </>
  );
}

function AddOrder({ onClose, onSaved }) {
  const [f, setF] = useState({ order_id: "", product_id: "", quantity: "", due_date: "", priority: "MEDIUM", plant_id: "" });
  const [err, setErr] = useState(null);
  const set = k => e => setF({ ...f, [k]: e.target.value });
  async function save() {
    try {
      await api.addOrder({ ...f, quantity: Number(f.quantity), plant_id: f.plant_id || null });
      onSaved();
    } catch (e) { setErr(e.message); }
  }
  const ok = f.order_id && f.product_id && Number(f.quantity) > 0 && f.due_date;
  return (
    <Modal title="Add an order" onClose={onClose}>
      <p className="small muted">Use this for a purchase order that has not reached the orders table yet. Supply chain can also send orders through the API.</p>
      <ErrorNote error={err} />
      <div className="row" style={{ marginBottom: 14 }}>
        <label className="field">Order number<input value={f.order_id} onChange={set("order_id")} /></label>
        <label className="field">Product<input value={f.product_id} onChange={set("product_id")} /></label>
        <label className="field">Quantity<input type="number" value={f.quantity} onChange={set("quantity")} style={{ width: 110 }} /></label>
        <label className="field">Due date<input type="date" value={f.due_date} onChange={set("due_date")} /></label>
        <label className="field">Priority<select value={f.priority} onChange={set("priority")}><option>HIGH</option><option>MEDIUM</option><option>LOW</option></select></label>
        <label className="field">Plant (optional)<input value={f.plant_id} onChange={set("plant_id")} style={{ width: 130 }} /></label>
      </div>
      <div className="row" style={{ justifyContent: "flex-end" }}>
        <button className="ghost" onClick={onClose}>Cancel</button>
        <button className="primary" disabled={!ok} onClick={save}>Add order</button>
      </div>
    </Modal>
  );
}
