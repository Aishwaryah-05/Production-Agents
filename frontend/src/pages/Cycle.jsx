import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import {
  Activity, BotMessageSquare, CalendarRange, CheckCircle2, Circle, FileSpreadsheet, FileText, Gauge, Inbox,
  Loader2, Play, Repeat, XCircle,
} from "lucide-react";
import { api } from "../api/client";
import DataTable from "../components/DataTable";
import Markdown from "../components/Markdown";
import MachineFloor from "../components/MachineFloor";
import { ErrorNote, Status, useToast } from "../components/ui";
import { useChartColors } from "../hooks/useChartColors";
import { useInterval } from "../hooks/useInterval";
import { day, dt, fmt, label, pct } from "../utils/format";

const STEP_UI = {
  inputs: { icon: Inbox, tone: "orange", who: "Other teams' agents" },
  plan: { icon: CalendarRange, tone: "purple", who: "Planning agent" },
  monitor: { icon: Activity, tone: "blue", who: "Monitoring agent" },
  oee: { icon: Gauge, tone: "teal", who: "OEE agent" },
  replan: { icon: Repeat, tone: "purple", who: "Planning agent" },
  briefing: { icon: BotMessageSquare, tone: "navy", who: "Agent" },
};

const METRIC_FMT = {
  pct: v => pct(v), num: v => fmt(v), text: v => (v === null || v === undefined ? "–" : String(v)),
};
const metricFmt = k => (/_pct|pts$/.test(k) ? METRIC_FMT.pct : /(line|class|date|horizon|mode|plan_id)/.test(k) ? METRIC_FMT.text : METRIC_FMT.num);

function StatusIcon({ status }) {
  if (status === "DONE") return <CheckCircle2 size={14} className="up" />;
  if (status === "FAILED") return <XCircle size={14} className="down" />;
  if (status === "RUNNING") return <Loader2 size={14} className="spin" />;
  return <Circle size={14} className="muted" />;
}

export default function Cycle() {
  const toast = useToast();
  const [runs, setRuns] = useState([]);
  const [run, setRun] = useState(null);
  const [sel, setSel] = useState("plan");
  const [err, setErr] = useState(null);
  const [starting, setStarting] = useState(false);

  const loadRuns = useCallback(() => api.cycles().then(setRuns).catch(() => {}), []);
  const open = useCallback(id => api.cycle(id).then(setRun).catch(e => setErr(e.message)), []);
  useEffect(() => {
    api.cycles().then(rs => { setRuns(rs); if (rs[0]) open(rs[0].id); }).catch(e => setErr(e.message));
  }, [open]);

  const running = run?.status === "RUNNING";
  useInterval(() => { if (run) open(run.id); }, running ? 2000 : 0);
  useEffect(() => { if (run && !running) loadRuns(); }, [run?.status]); // eslint-disable-line react-hooks/exhaustive-deps

  // follow the step that is running
  useEffect(() => {
    const r = run?.steps?.find(s => s.status === "RUNNING");
    if (r) setSel(r.key);
  }, [run]);

  async function start() {
    setStarting(true); setErr(null);
    try {
      const r = await api.runCycle();
      setRun(r); setSel("inputs"); loadRuns();
      toast("Agents started");
    } catch (e) { setErr(e.message); } finally { setStarting(false); }
  }

  const step = run?.steps?.find(s => s.key === sel);
  const done = run && !running;

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Closed-loop agent run</h1>
          <p>One run of the whole loop: inputs from other teams, the production and delivery plan, monitoring of every line and
            machine, OEE, and a re-plan using the performance actually measured. Engines calculate every figure; the re-plan
            waits for a planner to approve it.</p>
        </div>
        <div className="actions">
          {runs.length > 0 && (
            <select value={run?.id || ""} onChange={e => open(e.target.value)} aria-label="Previous runs">
              {runs.map(r => <option key={r.id} value={r.id}>{dt(r.created_at)} · {label(r.status)}</option>)}
            </select>
          )}
          <button className="primary" onClick={start} disabled={starting || running}>
            {starting || running ? <Loader2 size={15} className="spin" /> : <Play size={15} />}{running ? "Agents running…" : "Run agents"}
          </button>
        </div>
      </div>

      <ErrorNote error={err} onRetry={() => (run ? open(run.id) : start())} />

      {!run ? (
        <div className="panel empty">
          <b>No runs yet</b>
          Press <b>Run agents</b> to plan, monitor, measure OEE and re-plan in one go.
        </div>
      ) : (
        <>
          <div className="cycle-flow">
            {run.steps.map((s, i) => {
              const u = STEP_UI[s.key];
              const Icon = u.icon;
              return (
                <button key={s.key} className={`cycle-step t-${u.tone} st-${s.status.toLowerCase()}` + (sel === s.key ? " sel" : "")}
                  onClick={() => setSel(s.key)} aria-pressed={sel === s.key}>
                  <span className="cs-num">{i + 1}</span>
                  <span className="cs-ico"><Icon size={18} /></span>
                  <b>{s.title}</b>
                  <small>{u.who}</small>
                  <span className="cs-status"><StatusIcon status={s.status} />{label(s.status)}{s.duration_ms != null && <em>{(s.duration_ms / 1000).toFixed(1)} s</em>}</span>
                </button>
              );
            })}
            <div className="cycle-loop" aria-hidden="true"><span><Repeat size={12} /> The re-plan feeds the next cycle</span></div>
          </div>

          <div className="report-bar">
            <div>
              <b>Report</b>
              <span className="small muted">{done ? `Run ${run.id.slice(0, 8)} · ${label(run.status)}${run.finished_at ? ` · finished ${dt(run.finished_at)}` : ""}` : "Available when the run finishes"}</span>
            </div>
            <a className={"ghost btn" + (done ? "" : " disabled")} href={done ? api.cycleReportUrl(run.id, "xlsx") : undefined} aria-disabled={!done}>
              <FileSpreadsheet size={15} />Excel
            </a>
            <a className={"ghost btn" + (done ? "" : " disabled")} href={done ? api.cycleReportUrl(run.id, "html") : undefined}
              target="_blank" rel="noreferrer" aria-disabled={!done}>
              <FileText size={15} />PDF
            </a>
            {run.replan_plan_id && done && <Link to={`/planning?plan=${run.replan_plan_id}`} className="primary btn"><CalendarRange size={15} />Review re-plan</Link>}
          </div>

          {step && <StepDetail step={step} />}
        </>
      )}
    </>
  );
}

function Metrics({ m }) {
  const entries = Object.entries(m || {}).filter(([k, v]) => v !== null && typeof v !== "object" && k !== "draft_plan_id");
  if (!entries.length) return null;
  return (
    <div className="metric-row">
      {entries.map(([k, v]) => <div key={k} className="metric-chip"><b>{metricFmt(k)(v)}</b><span>{label(k.replace(/_pct$/, ""))}</span></div>)}
    </div>
  );
}

function StepDetail({ step }) {
  const c = useChartColors();
  const d = step.data || {};
  const u = STEP_UI[step.key];
  const tip = { contentStyle: { background: c.chartSurface, border: 0, borderRadius: 10, fontSize: 12, color: c.chartLabel } };

  return (
    <section className="panel">
      <div className="panel-head">
        <h3>{step.title}</h3><p>{u.who}</p>
        <div className="actions"><Status value={step.status} /></div>
      </div>
      {step.status === "WAITING" ? <div className="empty small">Waiting for the previous steps.</div>
        : step.status === "RUNNING" ? <div className="empty small"><Loader2 size={18} className="spin" /> Working on it…</div> : (
          <>
            <p className="step-summary">{step.summary}</p>
            <Metrics m={step.metrics} />
            {(step.warnings || []).slice(0, 3).map(w => <div key={w} className="notice warn small">{w}</div>)}

            {step.key === "inputs" && <DataTable rows={d.inputs || []} columns={[
              { key: "label", label: "Input" }, { key: "provider_hint", label: "From team" },
              { key: "required", label: "Required", fmt: v => (v ? "Yes" : "No") }, { key: "row_count", label: "Rows", num: true, fmt: v => fmt(v) },
              { key: "latest_date", label: "Latest data", fmt: day }, { key: "status", label: "Status", status: true },
            ]} />}

            {step.key === "plan" && (
              <div className="grid" style={{ marginBottom: 0 }}>
                <div className="span-8">
                  <h4 className="sub">How each order will be delivered</h4>
                  <DataTable rows={d.deliveries || []} maxRows={150} columns={[
                    { key: "order_id", label: "Order" }, { key: "product_id", label: "Product" },
                    { key: "quantity", label: "Qty", num: true, fmt: v => fmt(v) }, { key: "due_date", label: "Due", fmt: day },
                    { key: "planned_finish", label: "Planned finish", fmt: v => (v ? v.replace("T", " ").slice(0, 16) : "–") },
                    { key: "status", label: "Status", status: true },
                    { key: "late_days", label: "Late days", num: true, render: r => <span className={r.late_days > 0 ? "down" : ""}>{r.late_days || 0}</span> },
                    { key: "late_reason", label: "Cause" },
                  ]} />
                </div>
                <div className="span-4">
                  <h4 className="sub">Line load</h4>
                  <div style={{ height: 200 }}>
                    <ResponsiveContainer>
                      <BarChart data={d.line_utilization || []} margin={{ top: 6, right: 4, left: -18, bottom: 0 }}>
                        <CartesianGrid stroke={c.chartAxis} strokeOpacity={0.15} vertical={false} />
                        <XAxis dataKey="line_id" tick={{ fill: c.chartAxis, fontSize: 11 }} interval={0} />
                        <YAxis unit="%" tick={{ fill: c.chartAxis, fontSize: 11 }} />
                        <Tooltip {...tip} formatter={v => [pct(v), "Utilisation"]} />
                        <Bar dataKey="utilization_pct" fill={c.chartC3} radius={[4, 4, 0, 0]} maxBarSize={30} isAnimationActive={false} />
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                  <h4 className="sub">What to do</h4>
                  <Recs rows={d.recommendations} />
                </div>
              </div>
            )}

            {step.key === "monitor" && (
              <>
                <h4 className="sub">Machines and lines {d.range ? `· ${day(d.range.from)} to ${day(d.range.to)}` : ""}</h4>
                <MachineFloor data={{ machines: d.machines || [], lines: d.lines || [] }} compact />
                <div className="grid" style={{ marginTop: 14, marginBottom: 0 }}>
                  <div className="span-6">
                    <h4 className="sub">Output by line</h4>
                    <DataTable rows={d.by_line || []} columns={[
                      { key: "line_id", label: "Line" }, { key: "target_qty", label: "Target", num: true, fmt: v => fmt(v) },
                      { key: "actual_qty", label: "Actual", num: true, fmt: v => fmt(v) },
                      { key: "attainment_pct", label: "Attainment", num: true, fmt: v => pct(v) },
                      { key: "downtime_min", label: "Downtime min", num: true, fmt: v => fmt(v) },
                    ]} />
                  </div>
                  <div className="span-6">
                    <h4 className="sub">Open alerts</h4>
                    <div className="list">
                      {(d.alerts || []).slice(0, 8).map(a => (
                        <div key={a.id} className={"item " + a.severity}><div className="bar" /><div><b>{a.message}</b><p>{label(a.type)}, {a.date}</p></div><div /></div>
                      ))}
                      {!d.alerts?.length && <div className="empty small">No open alerts.</div>}
                    </div>
                  </div>
                </div>
              </>
            )}

            {step.key === "oee" && (
              <div className="grid" style={{ marginBottom: 0 }}>
                <div className="span-6">
                  <h4 className="sub">OEE by line</h4>
                  <div style={{ height: 220 }}>
                    <ResponsiveContainer>
                      <BarChart data={d.by_line || []} margin={{ top: 6, right: 4, left: -18, bottom: 0 }}>
                        <CartesianGrid stroke={c.chartAxis} strokeOpacity={0.15} vertical={false} />
                        <XAxis dataKey="line_id" tick={{ fill: c.chartAxis, fontSize: 11 }} interval={0} />
                        <YAxis unit="%" domain={[0, 100]} tick={{ fill: c.chartAxis, fontSize: 11 }} />
                        <Tooltip {...tip} formatter={v => [pct(v), "OEE"]} />
                        <Bar dataKey="oee_pct" fill={c.chartC4} radius={[4, 4, 0, 0]} maxBarSize={34} isAnimationActive={false} />
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                  <ul className="insights">{(d.insights || []).map(t => <li key={t}>{t}</li>)}</ul>
                </div>
                <div className="span-6">
                  <h4 className="sub">The six big losses</h4>
                  <div style={{ height: 220 }}>
                    <ResponsiveContainer>
                      <BarChart data={d.six_big_losses || []} layout="vertical" margin={{ top: 4, right: 30, left: 0, bottom: 0 }}>
                        <XAxis type="number" hide />
                        <YAxis type="category" dataKey="category" width={130} tick={{ fill: c.chartAxis, fontSize: 11 }} axisLine={false} tickLine={false} />
                        <Tooltip {...tip} formatter={v => [`${fmt(v)} min`, "Lost"]} />
                        <Bar dataKey="minutes" radius={[0, 4, 4, 0]} isAnimationActive={false}
                          label={{ position: "right", fill: c.chartLabel, fontSize: 11, formatter: v => fmt(v) }}>
                          {(d.six_big_losses || []).map((s, i) => <Cell key={i} fill={s.group === "Availability" ? c.chartC1 : s.group === "Performance" ? c.chartC2 : c.chartC4} />)}
                        </Bar>
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                  <h4 className="sub">Machine reliability</h4>
                  <DataTable rows={d.reliability || []} columns={[
                    { key: "machine_id", label: "Machine" }, { key: "line_id", label: "Line" }, { key: "stops", label: "Stops", num: true },
                    { key: "downtime_min", label: "Down min", num: true, fmt: v => fmt(v) }, { key: "mttr_min", label: "MTTR min", num: true },
                    { key: "mtbf_hours", label: "MTBF h", num: true },
                  ]} />
                </div>
              </div>
            )}

            {step.key === "replan" && (
              <div className="grid" style={{ marginBottom: 0 }}>
                <div className="span-5">
                  <h4 className="sub">Initial plan vs re-plan</h4>
                  <DataTable rows={d.compare || []} columns={[
                    { key: "kpi", label: "Measure", fmt: v => label(String(v).replace(/_pct$/, " %")) },
                    { key: "initial_plan", label: "Initial plan", num: true },
                    { key: "replan", label: "Re-plan", num: true },
                  ]} />
                  <h4 className="sub">Line efficiency used</h4>
                  <div className="metric-row">
                    {Object.entries(d.line_efficiency_pct || {}).map(([l, v]) => <div key={l} className="metric-chip"><b>{pct(v)}</b><span>{l}</span></div>)}
                  </div>
                </div>
                <div className="span-7">
                  <h4 className="sub">Deliveries that change</h4>
                  <DataTable rows={d.changed || []} maxRows={100} empty="No delivery dates change." columns={[
                    { key: "order_id", label: "Order" }, { key: "due_date", label: "Due", fmt: day },
                    { key: "initial_finish", label: "Was", fmt: v => (v ? v.replace("T", " ").slice(0, 16) : "–") },
                    { key: "replan_finish", label: "Now", fmt: v => (v ? v.replace("T", " ").slice(0, 16) : "–") },
                    { key: "replan_status", label: "Status", status: true },
                    { key: "late_days", label: "Late days", num: true },
                  ]} />
                </div>
              </div>
            )}

            {step.key === "briefing" && <div className="insight-box"><Markdown text={d.text || ""} /></div>}
          </>
        )}
    </section>
  );
}

function Recs({ rows }) {
  if (!rows?.length) return <div className="empty small">No recommendations.</div>;
  return (
    <div className="list">
      {rows.slice(0, 5).map((r, i) => (
        <div key={i} className={"item " + (r.severity || "low")}><div className="bar" /><div><b>{r.title}</b><p>{r.detail}</p></div><div /></div>
      ))}
    </div>
  );
}
