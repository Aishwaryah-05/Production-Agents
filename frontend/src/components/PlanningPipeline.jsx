import { useState } from "react";
import {
  AlertTriangle, CheckCircle2, ChevronDown, ChevronRight, Clock, Loader2, Send, Sparkles, UserCheck, XCircle,
} from "lucide-react";
import {
  Bar, BarChart, CartesianGrid, ComposedChart, Legend, Line, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import DataTable from "./DataTable";
import Gantt from "./Gantt";
import Markdown from "./Markdown";
import { ErrorNote, Loading, Modal, Status } from "./ui";
import { useChartColors } from "../hooks/useChartColors";
import { dt, fmt, pct } from "../utils/format";

function StepIcon({ status }) {
  if (status === "RUNNING") return <Loader2 size={17} className="spin" color="var(--brand-purple)" />;
  if (status === "DONE" || status === "PUBLISHED") return <CheckCircle2 size={17} color="var(--ok)" />;
  if (status === "WARNING") return <AlertTriangle size={17} color="var(--warn)" />;
  if (status === "FAILED" || status === "REJECTED") return <XCircle size={17} color="var(--bad)" />;
  if (status === "AWAITING_APPROVAL") return <UserCheck size={17} color="var(--warn)" />;
  return <Clock size={16} color="var(--text-muted)" />;
}

function fmtDur(ms) {
  if (ms === null || ms === undefined) return "";
  return ms >= 1000 ? `${(ms / 1000).toFixed(1)}s` : `${Math.round(ms)}ms`;
}

function MetricChips({ metrics }) {
  if (!metrics) return null;
  const entries = Object.entries(metrics).filter(([, v]) => v !== null && v !== undefined && typeof v !== "object");
  if (!entries.length) return null;
  return (
    <div className="metric-row">
      {entries.map(([k, v]) => (
        <div key={k} className="metric-chip">
          <b>{typeof v === "number" ? fmt(v, Number.isInteger(v) ? 0 : 1) : String(v)}</b>
          <span>{k.replace(/_/g, " ")}</span>
        </div>
      ))}
    </div>
  );
}

export default function PlanningPipeline({ run, plan, onDecision }) {
  const c = useChartColors();
  const [open, setOpen] = useState({});
  const [explain, setExplain] = useState({});
  const [modal, setModal] = useState(null); // "approve" | "reject" | null

  if (!run) {
    return (
      <div className="panel empty" style={{ marginBottom: 18 }}>
        <b>No pipeline run yet</b>
        Check input readiness above and click "Run planning agent" to trace all 9 steps.
      </div>
    );
  }

  const toggle = key => setOpen(o => ({ ...o, [key]: !o[key] }));
  const palette = [c.chartC1, c.chartC2, c.chartC3, c.chartC4, c.chartO2, c.chartO4];

  async function askExplain(key) {
    setExplain(e => ({ ...e, [key]: { loading: true } }));
    try {
      const res = await onDecision("explain", key);
      setExplain(e => ({ ...e, [key]: res }));
    } catch (err) {
      setExplain(e => ({ ...e, [key]: { text: err.message, mode: "offline" } }));
    }
  }

  return (
    <div className="panel" style={{ marginBottom: 18 }}>
      <div className="panel-head">
        <h3>Planning pipeline</h3>
        <p>Run {run.id.slice(0, 8)} · {dt(run.created_at)}</p>
        <div className="actions">
          <Status value={run.status} />
        </div>
      </div>

      <div className="pipeline-list">
        {(run.steps || []).map((s, idx) => {
          const isOpen = open[s.key] ?? (s.status === "AWAITING_APPROVAL" || s.status === "FAILED");
          const canExpand = s.status !== "WAITING" && s.status !== "SKIPPED";
          const cls = s.status === "RUNNING" ? "running" : s.status === "FAILED" ? "failed" : s.status === "AWAITING_APPROVAL" ? "awaiting" : "";
          const exp = explain[s.key];

          return (
            <div key={s.key} className={`pstep ${cls}`}>
              <button
                type="button"
                className="pstep-head"
                aria-expanded={isOpen}
                onClick={() => canExpand && toggle(s.key)}
                disabled={!canExpand}
              >
                <span className="pstep-icon"><StepIcon status={s.status} /></span>
                <span className="pstep-num">{idx + 1}.</span>
                <span className="pstep-title">{s.title}</span>
                <span className="pstep-sum">{s.summary || (s.status === "WAITING" ? "Waiting" : "")}</span>
                <span className="pstep-meta">
                  {s.duration_ms !== null && s.duration_ms !== undefined && <span>{fmtDur(s.duration_ms)}</span>}
                  <Status value={s.status} />
                  {canExpand && (isOpen ? <ChevronDown size={15} /> : <ChevronRight size={15} />)}
                </span>
              </button>

              {isOpen && canExpand && (
                <div className="pstep-body">
                  <div className="row" style={{ justifyContent: "space-between", alignItems: "flex-start", marginBottom: 10 }}>
                    <MetricChips metrics={s.metrics} />
                    <button className="ghost" onClick={() => askExplain(s.key)} disabled={exp?.loading}>
                      <Sparkles size={14} />{exp?.loading ? "Explaining…" : "Explain step"}
                    </button>
                  </div>

                  {(s.warnings || []).length > 0 && (
                    <div className="notice warn" style={{ marginBottom: 12 }}>
                      <AlertTriangle size={15} />
                      <div>{s.warnings.join(" ")}</div>
                    </div>
                  )}

                  {exp && !exp.loading && (
                    <div className="panel" style={{ marginBottom: 12, padding: 12 }}>
                      <div className="small muted" style={{ marginBottom: 4 }}>
                        Step summary ({exp.mode === "domo" ? "Domo AI" : "Offline summary"})
                      </div>
                      <Markdown text={exp.text} />
                    </div>
                  )}

                  <StepBody step={s} plan={plan} palette={palette} c={c} onOpenModal={setModal} />
                </div>
              )}
            </div>
          );
        })}
      </div>

      {modal && (
        <DecisionModal
          kind={modal}
          exceptionsCount={run.steps?.find(x => x.key === "approval")?.metrics?.exceptions ?? 0}
          onClose={() => setModal(null)}
          onSubmit={async (by, note) => {
            await onDecision(modal, { by, note });
            setModal(null);
          }}
        />
      )}
    </div>
  );
}

function StepBody({ step, plan, palette, c, onOpenModal }) {
  const k = step.key;
  const rows = step.details || [];

  if (k === "inputs") {
    return (
      <DataTable rows={rows} rowKey="entity" columns={[
        { key: "label", label: "Input" },
        { key: "provider_hint", label: "Source team" },
        { key: "status", label: "Status", status: true },
        { key: "row_count", label: "Rows", num: true, fmt: v => fmt(v) },
        { key: "latest_date", label: "Latest date", fmt: v => (v ? String(v).slice(0, 16) : "–") },
        { key: "age_hours", label: "Age (h)", num: true, fmt: v => (v === null || v === undefined ? "–" : fmt(v, 1)) },
      ]} />
    );
  }

  if (k === "demand") {
    return (
      <DataTable rows={rows} rowKey="order_id" columns={[
        { key: "order_id", label: "Order" },
        { key: "product_id", label: "Product" },
        { key: "quantity", label: "Qty", num: true, fmt: v => fmt(v) },
        { key: "priority", label: "Priority" },
        { key: "plant_id", label: "Plant" },
        { key: "due_date", label: "Due", fmt: v => (v ? String(v).slice(0, 10) : "–") },
        { key: "source", label: "Source" },
      ]} />
    );
  }

  if (k === "rough_cut") {
    const byWeek = {};
    rows.forEach(r => { (byWeek[r.week] ||= { week: r.week })[r.line_id] = r.load_pct; });
    const chartRows = Object.values(byWeek);
    const lines = [...new Set(rows.map(r => r.line_id))];
    return (
      <>
        {chartRows.length > 0 && (
          <div style={{ height: 220, marginBottom: 12 }}>
            <ResponsiveContainer>
              <BarChart data={chartRows} margin={{ top: 8, right: 12, left: -12 }}>
                <CartesianGrid stroke={c.chartAxis} strokeOpacity={0.15} vertical={false} />
                <XAxis dataKey="week" tick={{ fill: c.chartAxis, fontSize: 11 }} />
                <YAxis unit="%" tick={{ fill: c.chartAxis, fontSize: 11 }} />
                <Tooltip contentStyle={{ background: c.chartSurface, border: 0, borderRadius: 10 }} formatter={v => pct(v)} />
                <Legend />
                <ReferenceLine y={100} stroke={c.bad || c.chartC2} strokeDasharray="4 4" />
                {lines.map((l, i) => <Bar key={l} dataKey={l} fill={palette[i % palette.length]} radius={[3, 3, 0, 0]} />)}
              </BarChart>
            </ResponsiveContainer>
          </div>
        )}
        <DataTable rows={rows} columns={[
          { key: "week", label: "ISO week" },
          { key: "line_id", label: "Line" },
          { key: "stage", label: "Stage" },
          { key: "required_hours", label: "Required (h)", num: true, fmt: v => fmt(v, 1) },
          { key: "available_hours", label: "Available (h)", num: true, fmt: v => fmt(v, 1) },
          { key: "load_pct", label: "Load", num: true, fmt: v => pct(v) },
          { key: "overloaded", label: "Flag", render: r => <Status value={r.overloaded ? "CRITICAL" : "OK"} /> },
        ]} />
      </>
    );
  }

  if (k === "materials") {
    const actions = step.purchase_actions || [];
    return (
      <>
        <DataTable rows={rows} columns={[
          { key: "material_id", label: "Material" },
          { key: "plant_id", label: "Plant" },
          { key: "required_qty", label: "Required", num: true, fmt: v => fmt(v) },
          { key: "available_at_start", label: "Stock at start", num: true, fmt: v => fmt(v) },
          { key: "incoming_qty", label: "Incoming", num: true, fmt: v => fmt(v) },
          { key: "net_qty", label: "Net", num: true, fmt: v => fmt(v) },
          { key: "short_qty", label: "Short", num: true, fmt: v => fmt(v) },
          { key: "first_short_date", label: "First short date" },
          { key: "gating_order_count", label: "Gating orders", num: true, fmt: v => fmt(v) },
        ]} />
        {actions.length > 0 && (
          <>
            <h4 style={{ fontSize: 13.5, margin: "14px 0 8px" }}>Suggested purchase actions</h4>
            <DataTable rows={actions} columns={[
              { key: "material_id", label: "Material" },
              { key: "plant_id", label: "Plant" },
              { key: "action", label: "Action" },
              { key: "qty_to_expedite", label: "Qty to expedite / order", num: true, fmt: v => fmt(v) },
              { key: "need_by_date", label: "Need by" },
              { key: "gating_orders", label: "Gating orders", num: true, fmt: v => fmt(v) },
            ]} />
          </>
        )}
      </>
    );
  }

  if (k === "schedule") {
    return (
      <>
        {plan?.schedule?.length > 0 && (
          <div style={{ marginBottom: 14 }}>
            <Gantt schedule={plan.schedule} orders={plan.orders} lines={plan.line_utilization} />
          </div>
        )}
        <DataTable rows={rows} rowKey="line_id" columns={[
          { key: "line_id", label: "Line" },
          { key: "stage", label: "Stage" },
          { key: "plant_id", label: "Plant" },
          { key: "used_min", label: "Loaded (min)", num: true, fmt: v => fmt(v) },
          { key: "capacity_min", label: "Capacity (min)", num: true, fmt: v => fmt(v) },
          { key: "utilization_pct", label: "Load", num: true, fmt: v => pct(v) },
        ]} />
      </>
    );
  }

  if (k === "labour") {
    return (
      <>
        {rows.length > 0 && (
          <div style={{ height: 220, marginBottom: 12 }}>
            <ResponsiveContainer>
              <ComposedChart data={rows.map(r => ({ ...r, slot: `${String(r.date).slice(5)} ${r.shift_id}` }))} margin={{ top: 8, right: 8, left: -12 }}>
                <CartesianGrid stroke={c.chartAxis} strokeOpacity={0.15} vertical={false} />
                <XAxis dataKey="slot" tick={{ fill: c.chartAxis, fontSize: 10 }} minTickGap={24} />
                <YAxis tick={{ fill: c.chartAxis, fontSize: 11 }} />
                <Tooltip contentStyle={{ background: c.chartSurface, border: 0, borderRadius: 10 }} />
                <Bar dataKey="headcount_required" name="People needed" fill={c.chartC3} />
                {rows.some(r => r.headcount_available !== undefined) && (
                  <Line dataKey="headcount_available" name="People available" stroke={c.chartC2} dot={false} />
                )}
              </ComposedChart>
            </ResponsiveContainer>
          </div>
        )}
        <DataTable rows={rows} />
      </>
    );
  }

  if (k === "exceptions") {
    return (
      <DataTable rows={rows} columns={[
        { key: "severity", label: "Severity", status: true },
        { key: "category", label: "Category" },
        { key: "entity", label: "Item" },
        { key: "detail", label: "Detail" },
        { key: "recommended_action", label: "Recommended action" },
        { key: "owner_team", label: "Owner team" },
      ]} />
    );
  }

  if (k === "approval") {
    const excCount = step.metrics?.exceptions ?? rows.length;
    return (
      <div className="row" style={{ alignItems: "center", justifyContent: "space-between" }}>
        <div>
          <b>{excCount} exception(s) flagged</b>
          <div className="small muted">{step.summary}</div>
        </div>
        {step.status === "AWAITING_APPROVAL" && (
          <div className="row">
            <button className="ghost" onClick={() => onOpenModal("reject")}>Reject</button>
            <button className="primary" onClick={() => onOpenModal("approve")}><Send size={14} />Approve and publish</button>
          </div>
        )}
      </div>
    );
  }

  if (k === "feedback") {
    if (!rows.length) {
      return <div className="notice" style={{ marginBottom: 0 }}>{step.metrics?.message || step.summary || "Waiting for production data"}</div>;
    }
    return (
      <DataTable rows={rows} columns={[
        { key: "date", label: "Date" },
        { key: "line_id", label: "Line" },
        { key: "planned_qty", label: "Planned qty", num: true, fmt: v => fmt(v) },
        { key: "actual_qty", label: "Actual qty", num: true, fmt: v => fmt(v) },
        { key: "variance_qty", label: "Variance", num: true, fmt: v => fmt(v) },
        { key: "adherence_pct", label: "Adherence", num: true, fmt: v => pct(v) },
      ]} />
    );
  }

  return null;
}

function DecisionModal({ kind, exceptionsCount, onClose, onSubmit }) {
  const [by, setBy] = useState("Production Planner");
  const [note, setNote] = useState("");
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState(null);
  const isApprove = kind === "approve";

  async function submit() {
    setSaving(true);
    setErr(null);
    try {
      await onSubmit(by, note);
    } catch (e) {
      setErr(e.message);
      setSaving(false);
    }
  }

  return (
    <Modal title={isApprove ? "Approve and publish plan" : "Reject production plan"} onClose={onClose}>
      <p className="small muted">
        {isApprove
          ? `This publishes the schedule, material requirements and labour plan to the shared pa_out_* tables (${exceptionsCount} exceptions noted).`
          : "Record why this plan is rejected so the team can adjust inputs or constraints."}
      </p>
      <ErrorNote error={err} />
      <div className="row" style={{ marginBottom: 14 }}>
        <label className="field" style={{ flex: 1 }}>
          Your name
          <input value={by} onChange={e => setBy(e.target.value)} />
        </label>
      </div>
      <label className="field" style={{ marginBottom: 14 }}>
        Note {isApprove ? "(optional)" : ""}
        <textarea rows={3} value={note} onChange={e => setNote(e.target.value)} placeholder="Add review comments…" />
      </label>
      <div className="row" style={{ justifyContent: "flex-end" }}>
        <button className="ghost" onClick={onClose}>Cancel</button>
        <button className="primary" disabled={saving || (!isApprove && !note.trim())} onClick={submit}>
          {saving ? "Saving…" : isApprove ? "Approve and publish" : "Reject plan"}
        </button>
      </div>
    </Modal>
  );
}
