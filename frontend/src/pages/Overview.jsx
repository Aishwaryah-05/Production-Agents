import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Activity, CalendarDays, CalendarRange, Clock3, Factory, Gauge, Loader2, RotateCcw } from "lucide-react";
import { useInterval } from "../hooks/useInterval";
import { api } from "../api/client";
import { Panel, Status } from "../components/ui";
import { day, fmt, pct, shortDay } from "../utils/format";
import { Bar, BarChart, CartesianGrid, Cell, Legend, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useChartColors } from "../hooks/useChartColors";

/** Small chart card: title, note, and a fixed-height plot or an empty message. */
function ChartCard({ title, note, to, empty, children }) {
  return (
    <section className="panel span-4 chart-card">
      <div className="panel-head">
        <h3>{title}</h3>
        {note && <p>{note}</p>}
        {to && <Link to={to} className="actions small">Open</Link>}
      </div>
      {empty ? <div className="chart-empty">{empty}</div> : <div className="chart-box">{children}</div>}
    </section>
  );
}

function OverviewCharts({ plan, mon, oee }) {
  const c = useChartColors();
  const axis = { fill: c.chartAxis, fontSize: 11 };
  const grid = <CartesianGrid stroke={c.chartAxis} strokeOpacity={0.15} vertical={false} />;
  const tip = { contentStyle: { background: c.chartSurface, border: 0, borderRadius: 10, fontSize: 12, color: c.chartLabel },
    cursor: { fill: c.chartAxis, fillOpacity: 0.08 } };
  const k = plan?.kpis?.orders_total ? plan.kpis : null;

  const flow = k ? [
    { step: "Open orders", n: k.orders_total, fill: c.chartO3 },
    { step: "Scheduled", n: k.orders_scheduled, fill: c.chartC1 },
    { step: "On time", n: k.orders_on_time, fill: c.ok },
    { step: "Late", n: k.orders_late, fill: c.bad },
    { step: "Not scheduled", n: k.orders_unscheduled, fill: c.warn },
  ] : null;
  const util = (plan?.line_utilization || []).slice(0, 10);
  const trend = (mon?.trend || []).slice(-14);
  const pareto = (mon?.downtime?.pareto || []).slice(0, 6);
  const oeeTrend = oee?.trend || [];
  const oeeLines = oee?.by_line || [];

  return (
    <div className="grid">
      <ChartCard title="Order flow through planning" note={plan?.filtered ? "Latest plan, matching orders" : "Latest plan"} to="/planning" empty={!flow && (plan?.filtered ? "No planned orders match these filters" : "Run a plan to see the order flow")}>
        <ResponsiveContainer>
          <BarChart data={flow} layout="vertical" margin={{ top: 4, right: 28, left: 0, bottom: 0 }} barCategoryGap={6}>
            <XAxis type="number" hide />
            <YAxis type="category" dataKey="step" width={96} tick={axis} axisLine={false} tickLine={false} />
            <Tooltip {...tip} formatter={v => [fmt(v), "Orders"]} />
            <Bar isAnimationActive={false} dataKey="n" radius={[0, 4, 4, 0]} label={{ position: "right", fill: c.chartLabel, fontSize: 11 }}>
              {flow?.map(f => <Cell key={f.step} fill={f.fill} />)}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </ChartCard>

      <ChartCard title="Line utilisation" note="Planned load vs capacity" to="/planning" empty={!util.length && "Run a plan to see line load"}>
        <ResponsiveContainer>
          <BarChart data={util} margin={{ top: 8, right: 4, left: -18, bottom: 0 }}>
            {grid}
            <XAxis dataKey="line_id" tick={axis} interval={0} tickLine={false} />
            <YAxis tick={axis} unit="%" axisLine={false} tickLine={false} />
            <ReferenceLine y={100} stroke={c.bad} strokeDasharray="4 3" />
            <Tooltip {...tip} formatter={v => [pct(v), "Utilisation"]} />
            <Bar isAnimationActive={false} dataKey="utilization_pct" radius={[4, 4, 0, 0]} maxBarSize={34}>
              {util.map(u => <Cell key={u.line_id} fill={u.line_id === k?.bottleneck_line ? c.chartC2 : c.chartC3} />)}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </ChartCard>

      <ChartCard title="Output vs target" note={trend.length ? `Last ${trend.length} days` : null} to="/monitoring"
        empty={!trend.length && "Map production actuals to see output"}>
        <ResponsiveContainer>
          <BarChart data={trend} margin={{ top: 8, right: 4, left: -10, bottom: 0 }} barGap={2}>
            {grid}
            <XAxis dataKey="date" tickFormatter={shortDay} tick={axis} tickLine={false} minTickGap={12} />
            <YAxis tick={axis} axisLine={false} tickLine={false} tickFormatter={v => fmt(v)} />
            <Tooltip {...tip} labelFormatter={day} formatter={(v, n) => [fmt(v), n]} />
            <Legend iconType="circle" iconSize={8} wrapperStyle={{ fontSize: 11 }} />
            <Bar isAnimationActive={false} dataKey="target_qty" name="Target" fill={c.chartO1} radius={[3, 3, 0, 0]} />
            <Bar isAnimationActive={false} dataKey="actual_qty" name="Actual" fill={c.chartC1} radius={[3, 3, 0, 0]} />
          </BarChart>
        </ResponsiveContainer>
      </ChartCard>

      <ChartCard title="Downtime by reason" note={mon?.range ? "Minutes in window" : null} to="/monitoring"
        empty={!pareto.length && "No downtime recorded in this window"}>
        <ResponsiveContainer>
          <BarChart data={pareto} layout="vertical" margin={{ top: 4, right: 30, left: 0, bottom: 0 }} barCategoryGap={6}>
            <XAxis type="number" hide />
            <YAxis type="category" dataKey="reason" width={110} tick={axis} axisLine={false} tickLine={false}
              tickFormatter={v => { const s = String(v).replace(/_/g, " ").toLowerCase(); return s.length > 16 ? s.slice(0, 15) + "…" : s; }} />
            <Tooltip {...tip} labelFormatter={v => String(v).replace(/_/g, " ").toLowerCase()} formatter={v => [`${fmt(v)} min`, "Downtime"]} />
            <Bar isAnimationActive={false} dataKey="minutes" radius={[0, 4, 4, 0]} label={{ position: "right", fill: c.chartLabel, fontSize: 11, formatter: v => fmt(v) }}>
              {pareto.map((_, i) => <Cell key={i} fill={i === 0 ? c.chartC2 : c.chartO2} />)}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </ChartCard>

      <ChartCard title="OEE trend" note={oee?.range ? `${day(oee.range.from)} to ${day(oee.range.to)}` : null} to="/oee"
        empty={!oeeTrend.length && "Map production actuals to see OEE"}>
        <ResponsiveContainer>
          <LineChart data={oeeTrend} margin={{ top: 8, right: 8, left: -18, bottom: 0 }}>
            {grid}
            <XAxis dataKey="date" tickFormatter={shortDay} tick={axis} tickLine={false} minTickGap={16} />
            <YAxis tick={axis} unit="%" axisLine={false} tickLine={false} domain={[0, 100]} />
            <Tooltip {...tip} labelFormatter={day} formatter={v => [pct(v), "OEE"]} cursor={{ stroke: c.chartAxis, strokeDasharray: "3 3" }} />
            <Line isAnimationActive={false} dataKey="oee_pct" name="OEE" stroke={c.brandPurple} strokeWidth={2} dot={false} activeDot={{ r: 4 }} />
          </LineChart>
        </ResponsiveContainer>
      </ChartCard>

      <ChartCard title="OEE by line" note="Selected range" to="/oee" empty={!oeeLines.length && "Map production actuals to see OEE by line"}>
        <ResponsiveContainer>
          <BarChart data={oeeLines} margin={{ top: 8, right: 4, left: -18, bottom: 0 }}>
            {grid}
            <XAxis dataKey="line_id" tick={axis} interval={0} tickLine={false} />
            <YAxis tick={axis} unit="%" axisLine={false} tickLine={false} domain={[0, 100]} />
            <Tooltip {...tip} formatter={v => [pct(v), "OEE"]} />
            <Bar isAnimationActive={false} dataKey="oee_pct" fill={c.chartC4} radius={[4, 4, 0, 0]} maxBarSize={34} />
          </BarChart>
        </ResponsiveContainer>
      </ChartCard>
    </div>
  );
}

function AgentCard({ to, icon: Icon, tone, title, sub, status, metrics, empty }) {
  return (
    <Link to={to} className={`agent-card t-${tone}`}>
      <div className="ac-head">
        <span className="ac-ico"><Icon size={17} /></span>
        <div><b>{title}</b><small>{sub || " "}</small></div>
        {status && <Status value={status} />}
      </div>
      {empty ? <div className="ac-empty">{empty}</div> : !metrics ? <div className="ac-empty">Loading…</div> : (
        <div className="ac-metrics">
          {metrics.map(([l, v, cls], i) => (
            <div key={l} className={i === 0 ? "lead" : ""}>
              <span className={cls ? "v " + (cls === "ok" ? "up" : cls === "bad" ? "down" : "warnc") : "v"}>{v}</span>
              <small>{l}</small>
            </div>
          ))}
        </div>
      )}
    </Link>
  );
}

const AGENTS = [
  { key: "planning", name: "Production planning", to: "/planning", icon: CalendarRange,
    does: "Turns released orders into a line-by-line schedule, checks material and labour." },
  { key: "monitoring", name: "Production monitoring", to: "/monitoring", icon: Activity,
    does: "Compares shop-floor output with target, watches machines and raises alerts." },
  { key: "oee", name: "OEE performance", to: "/oee", icon: Gauge,
    does: "Measures availability, performance and quality, and ranks the losses." },
];

const addDays = (iso, n) => {
  const d = new Date(iso + "T00:00:00Z");
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
};

/** One row of filters above the page: dates (with quick ranges), shift and line. */
function FilterBar({ opts, value, onChange, busy }) {
  const set = (k, v) => onChange({ ...value, [k]: v });
  const presets = opts?.actuals_to ? [
    ["Last 7 days", addDays(opts.actuals_to, -6), opts.actuals_to],
    ["Last 30 days", addDays(opts.actuals_to, -29), opts.actuals_to],
    ["All data", opts.actuals_from, opts.actuals_to],
  ] : [];
  const changed = value.date_from !== opts?.default_from || value.date_to !== opts?.default_to || value.shift_id || value.line_id;
  return (
    <div className="filter-bar" role="group" aria-label="Filters">
      <div className="fb-presets">
        {presets.map(([l, f, t]) => (
          <button key={l} className={value.date_from === f && value.date_to === t ? "on" : ""} onClick={() => onChange({ ...value, date_from: f, date_to: t })}>{l}</button>
        ))}
      </div>
      <label className="fb-field"><CalendarDays size={14} /><span>From</span>
        <input type="date" value={value.date_from || ""} min={opts?.actuals_from || undefined} max={value.date_to || undefined} onChange={e => set("date_from", e.target.value)} />
      </label>
      <label className="fb-field"><span>To</span>
        <input type="date" value={value.date_to || ""} min={value.date_from || undefined} onChange={e => set("date_to", e.target.value)} />
      </label>
      <label className="fb-field"><Clock3 size={14} /><span>Shift</span>
        <select value={value.shift_id || ""} onChange={e => set("shift_id", e.target.value)}>
          <option value="">All shifts</option>{(opts?.shifts || []).map(s => <option key={s} value={s}>Shift {s}</option>)}
        </select>
      </label>
      <label className="fb-field"><Factory size={14} /><span>Line</span>
        <select value={value.line_id || ""} onChange={e => set("line_id", e.target.value)}>
          <option value="">All lines</option>{(opts?.lines || []).map(l => <option key={l} value={l}>{l}</option>)}
        </select>
      </label>
      <div className="fb-end">
        {busy && <span className="fb-busy"><Loader2 size={14} className="spin" />Updating</span>}
        {changed && <button className="ghost fb-reset" onClick={() => onChange({ date_from: opts?.default_from, date_to: opts?.default_to, shift_id: "", line_id: "" })}><RotateCcw size={13} />Reset</button>}
      </div>
    </div>
  );
}

/** Heatmap as a plain grid: one hue, darker = higher. Hover a cell for its figures. */
function Heatmap({ rows, cols, cell, colLabel = c => c, unit = "%", empty, note }) {
  const vals = rows.flatMap(r => cols.map(c => cell(r, c)?.v)).filter(v => v !== null && v !== undefined);
  if (!rows.length || !cols.length || !vals.length) return <div className="chart-empty">{empty}</div>;
  const lo = Math.min(...vals), hi = Math.max(...vals);
  const level = v => (hi === lo ? 0.6 : (v - lo) / (hi - lo));
  return (
    <div className="heat">
      <div className="heat-grid" style={{ gridTemplateColumns: `minmax(64px, auto) repeat(${cols.length}, minmax(34px, 1fr))` }}>
        <span />
        {cols.map(c => <span key={c} className="heat-col">{colLabel(c)}</span>)}
        {rows.map(r => (
          <div key={r} className="heat-row">
            <span className="heat-rowlab">{r}</span>
            {cols.map(c => {
              const x = cell(r, c);
              if (!x || x.v === null || x.v === undefined) return <span key={c} className="heat-cell none" title={`${r}, ${colLabel(c)}: no data`}>–</span>;
              const l = level(x.v);
              return (
                <span key={c} className={"heat-cell" + (l > 0.55 ? " dark" : "")} style={{ "--mix": `${Math.round(14 + l * 76)}%` }}
                  title={`${r}, ${colLabel(c)}: ${x.tip}`}>{fmt(x.v, 0)}</span>
              );
            })}
          </div>
        ))}
      </div>
      <div className="heat-legend">
        <span>{fmt(lo, 0)}{unit}</span><i /><span>{fmt(hi, 0)}{unit}</span>
        {note && <em>{note}</em>}
      </div>
    </div>
  );
}

function Heatmaps({ mon, oee }) {
  const hm = oee?.heatmap_line_shift || [];
  const hLines = [...new Set(hm.map(r => r.line_id))].sort();
  const hShifts = [...new Set(hm.map(r => String(r.shift_id)))].sort();
  const hIdx = Object.fromEntries(hm.map(r => [`${r.line_id}|${r.shift_id}`, r]));

  const tl = mon?.trend_by_line || [];
  const days = [...new Set(tl.map(r => String(r.date).slice(0, 10)))].sort().slice(-14);
  const tLines = [...new Set(tl.map(r => r.line_id))].sort();
  const tIdx = Object.fromEntries(tl.map(r => [`${r.line_id}|${String(r.date).slice(0, 10)}`, r]));

  return (
    <div className="grid">
      <section className="panel span-5 chart-card">
        <div className="panel-head"><h3>OEE by line and shift</h3><p>Darker means higher OEE</p><Link to="/oee" className="actions small">Open</Link></div>
        <Heatmap rows={hLines} cols={hShifts} colLabel={s => `Shift ${s}`} empty="Map production actuals to see OEE by shift"
          cell={(r, c) => { const x = hIdx[`${r}|${c}`]; return x && { v: x.oee_pct, tip: `OEE ${pct(x.oee_pct)}, availability ${pct(x.availability_pct)}, performance ${pct(x.performance_pct)}, quality ${pct(x.quality_pct)}` }; }} />
      </section>
      <section className="panel span-7 chart-card">
        <div className="panel-head"><h3>Output vs target by line and day</h3><p>Attainment, darker means closer to target</p><Link to="/monitoring" className="actions small">Open</Link></div>
        <Heatmap rows={tLines} cols={days} colLabel={shortDay} empty="Map production actuals with a target to see attainment"
          note={days.length === 14 ? "Last 14 days of the range" : null}
          cell={(r, c) => { const x = tIdx[`${r}|${c}`]; return x && { v: x.attainment_pct, tip: `${pct(x.attainment_pct)} of target, ${fmt(x.actual_qty)} of ${fmt(x.target_qty)} units` }; }} />
      </section>
    </div>
  );
}

export default function Overview() {
  const [ent, setEnt] = useState(null);
  const [opts, setOpts] = useState(null);
  const [f, setF] = useState(null);
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.entities().then(setEnt).catch(() => setEnt({ entities: [], readiness: {} }));
    api.overviewFilters()
      .then(o => { setOpts(o); setF({ date_from: o.default_from || "", date_to: o.default_to || "", shift_id: "", line_id: "" }); })
      .catch(() => { setOpts({}); setF({ date_from: "", date_to: "", shift_id: "", line_id: "" }); });
  }, []);

  const load = () => {
    if (!f) return;
    setBusy(true);
    api.overview(f).then(setData).catch(() => setData({ plan: false, monitoring: false, oee: false })).finally(() => setBusy(false));
  };
  useEffect(load, [f]); // eslint-disable-line react-hooks/exhaustive-deps
  useInterval(load, 120000);

  const plan = data ? data.plan || false : null;
  const mon = data ? data.monitoring || false : null;
  const oee = data ? data.oee || false : null;
  const r = ent?.readiness || {};
  const k = plan?.kpis?.orders_total ? plan.kpis : null;
  const mk = mon?.kpis && Object.keys(mon.kpis).length ? mon.kpis : null;
  const ov = oee?.overall && Object.keys(oee.overall).length ? oee.overall : null;
  const highAlerts = (mon?.alerts || []).filter(a => a.severity === "high" && !a.acknowledged).length;
  const planSub = !k ? null : plan.filtered ? `${fmt(k.orders_total)} orders match the filters` : `Horizon ${day(k.horizon_start)} to ${day(k.horizon_end)}`;
  const warn = [...(mon?.warnings || []), ...(oee?.warnings || [])].filter((w, i, a) => a.indexOf(w) === i);

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Overview</h1>
          <p>Planning, monitoring and OEE for the dates, shift and line you choose. Figures refresh every two minutes.</p>
        </div>
      </div>

      <FilterBar opts={opts} value={f || {}} onChange={setF} busy={busy} />
      {warn.length > 0 && <div className="notice warn" style={{ marginBottom: 14 }}>{warn.slice(0, 2).join(" ")}</div>}

      <div className={"agent-cards" + (busy ? " is-busy" : "")}>
        <AgentCard to="/planning" icon={CalendarRange} tone="purple" title="Production planning"
          status={plan?.status} empty={plan === false || (plan && !k) ? (plan?.filtered ? "No planned orders match these filters" : "Run a plan to see figures") : null}
          sub={planSub}
          metrics={k && [
            ["On-time orders", pct(k.on_time_pct)],
            ["Scheduled", `${fmt(k.orders_scheduled)}/${fmt(k.orders_total)}`],
            ["Late orders", fmt(k.orders_late), k.orders_late > 0 ? "bad" : "ok"],
            ["Waiting material", fmt(k.orders_waiting_material), k.orders_waiting_material > 0 ? "warn" : "ok"],
            ["Avg line utilisation", pct(k.avg_utilization_pct)],
            [k.bottleneck_utilization_pct != null ? `Bottleneck, ${pct(k.bottleneck_utilization_pct, 0)} load` : "Bottleneck", k.bottleneck_line || "–"],
          ]} />
        <AgentCard to="/monitoring" icon={Activity} tone="blue" title="Production monitoring"
          empty={mon === false || (mon && !mk) ? "Map production actuals to see figures" : null}
          sub={mon?.range ? `${day(mon.range.from)} to ${day(mon.range.to)}` : null}
          metrics={mk && [
            ["Attainment", pct(mk.attainment_pct)],
            ["Actual output", fmt(mk.actual_qty)],
            ["Yield", pct(mk.yield_pct)],
            ["Scrap", pct(mk.scrap_pct, 2), mk.scrap_pct > 0 ? "warn" : null],
            ["Downtime, min", fmt(mk.downtime_min)],
            ["High alerts", fmt(highAlerts), highAlerts > 0 ? "bad" : "ok"],
          ]} />
        <AgentCard to="/oee" icon={Gauge} tone="teal" title="OEE performance"
          status={ov?.class} empty={oee === false || (oee && !ov?.oee_pct && ov?.oee_pct !== 0) ? "Map production actuals to see OEE" : null}
          sub={oee?.range ? `${day(oee.range.from)} to ${day(oee.range.to)}` : null}
          metrics={ov && [
            ["OEE", pct(ov.oee_pct)],
            ["Availability", pct(ov.availability_pct)],
            ["Performance", pct(ov.performance_pct)],
            ["Quality", pct(ov.quality_pct)],
            ["Downtime, min", fmt(ov.downtime_min)],
            ["Rejects", fmt(ov.reject_qty)],
          ]} />
      </div>

      <div className={busy ? "is-busy" : ""}>
        <OverviewCharts plan={plan} mon={mon} oee={oee} />
        <Heatmaps mon={mon} oee={oee} />
      </div>

      <div className="grid">
        <Panel span={7} title="Data readiness" note="What each agent can use right now">
          <table>
            <thead><tr><th>Agent</th><th>Status</th><th>Missing (required)</th><th>Optional data in use</th></tr></thead>
            <tbody>
              {AGENTS.map(a => (
                <tr key={a.key}>
                  <td><b>{a.name}</b></td>
                  <td>{r[a.key] ? <Status value={r[a.key].ready ? "OK" : "SHORT"} /> : "…"}</td>
                  <td>{r[a.key]?.missing_required?.join(", ") || "None"}</td>
                  <td style={{ whiteSpace: "normal" }}>{r[a.key]?.optional_mapped?.length ?? 0} of {(r[a.key]?.optional_mapped?.length ?? 0) + (r[a.key]?.optional_missing?.length ?? 0)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="small muted" style={{ marginTop: 12 }}>
            Missing something? Open the <Link to="/data">Data hub</Link>, pick the entity and point it at any table in Neon, or upload a CSV.
          </p>
        </Panel>
        <Panel span={5} title="Needs attention">
          <div className="list">
            {(plan?.recommendations || []).slice(0, 2).map((x, i) => (
              <div key={"p" + i} className={"item " + x.severity}><div className="bar" /><div><b>{x.title}</b><p>Planning</p></div><div /></div>
            ))}
            {(mon?.alerts || []).filter(a => a.severity === "high").slice(0, 3).map(a => (
              <div key={a.id} className="item high"><div className="bar" /><div><b>{a.message}</b><p>Monitoring, {a.date}</p></div><div /></div>
            ))}
            {(oee?.insights || []).slice(0, 2).map((t, i) => (
              <div key={"o" + i} className="item low"><div className="bar" /><div><b>{t}</b><p>OEE</p></div><div /></div>
            ))}
            {plan === false && mon === false && oee === false && <div className="empty small">Map data to see what needs attention.</div>}
          </div>
        </Panel>
      </div>
    </>
  );
}
