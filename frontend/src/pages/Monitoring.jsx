import { useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, ComposedChart, Legend, Line, ResponsiveContainer, Tooltip, XAxis, YAxis, Cell } from "recharts";
import { Check, Loader2, RefreshCw } from "lucide-react";
import { api } from "../api/client";
import ActivityFeed from "../components/ActivityFeed";
import DataTable from "../components/DataTable";
import MachineFloor from "../components/MachineFloor";
import { useInterval } from "../hooks/useInterval";
import { Band, ErrorNote, Fig, Loading, Panel, Tabs, useToast } from "../components/ui";
import { useApi } from "../hooks/useApi";
import { useChartColors } from "../hooks/useChartColors";
import { fmt, pct, shortDay } from "../utils/format";

export default function Monitoring() {
  const c = useChartColors();
  const toast = useToast();
  const [f, setF] = useState({ date_from: "", date_to: "", line_id: "" });
  const [applied, setApplied] = useState({});
  const { data: d, error, loading, reload, setData } = useApi(() => api.monitoring(applied), [JSON.stringify(applied)]);
  const live = useApi(() => api.monitoringLive({ line_id: applied.line_id }), [applied.line_id]);
  const [auto, setAuto] = useState(true);
  const [checkedAt, setCheckedAt] = useState(null);
  useEffect(() => { if (live.data) setCheckedAt(new Date()); }, [live.data]);
  // Continuous monitoring: the machine floor every 30 s, the full summary every 2 minutes.
  useInterval(() => live.reload(), auto ? 30000 : 0);
  useInterval(() => reload(), auto ? 120000 : 0);
  const [tab, setTab] = useState("lines");
  const [alertFilter, setAlertFilter] = useState("open");
  const tip = { contentStyle: { background: c.chartSurface, border: 0, borderRadius: 10 } };

  async function ack(id) {
    await api.ackAlert(id);
    setData(x => ({ ...x, alerts: x.alerts.map(a => (a.id === id ? { ...a, acknowledged: true } : a)) }));
    toast("Alert acknowledged");
  }

  const k = d?.kpis || {};
  const dl = d?.deltas || {};
  const alerts = (d?.alerts || []).filter(a => alertFilter === "all" || !a.acknowledged);
  const lineOptions = d?.by_line?.map(l => l.line_id) || [];

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Production monitoring</h1>
          <p>Output against target, losses and machine health for the period you choose. With no dates, it shows the last
            {" "}7 days of data available.</p>
        </div>
      </div>

      <div className="panel" style={{ marginBottom: 18 }}>
        <div className="row">
          <label className="field">From<input type="date" value={f.date_from} onChange={e => setF({ ...f, date_from: e.target.value })} /></label>
          <label className="field">To<input type="date" value={f.date_to} onChange={e => setF({ ...f, date_to: e.target.value })} /></label>
          <label className="field">Line
            <select value={f.line_id} onChange={e => setF({ ...f, line_id: e.target.value })}>
              <option value="">All lines</option>{lineOptions.map(l => <option key={l}>{l}</option>)}
            </select>
          </label>
          <button className="primary" onClick={() => setApplied({ ...f })}><RefreshCw size={15} />Update</button>
          {d?.range && <span className="small muted" style={{ paddingBottom: 9 }}>Showing {d.range.from} to {d.range.to}</span>}
        </div>
      </div>

      <ErrorNote error={error} onRetry={reload} />
      {loading && !d ? <Loading /> : d && (
        <>
          {(d.warnings || []).map(w => <div key={w} className="notice warn">{w}</div>)}
          <Band>
            <Fig lead value={pct(k.attainment_pct)} label="attainment to target" delta={dl.attainment_pct} />
            <Fig value={fmt(k.actual_qty)} label={`units made of ${fmt(k.target_qty)} target`} delta={dl.actual_qty} />
            <Fig value={pct(k.yield_pct)} label="first-pass yield" delta={dl.yield_pct} />
            <Fig value={pct(k.scrap_pct, 2)} label="scrap rate" delta={dl.scrap_pct} goodWhenUp={false} />
            <Fig value={fmt(k.downtime_min)} label="downtime minutes" delta={dl.downtime_min} goodWhenUp={false} />
            <Fig value={fmt(d.alert_counts?.high)} label="open high alerts" />
          </Band>

          <section className="panel" style={{ marginBottom: 18 }}>
            <div className="panel-head">
              <h3>Machine floor</h3>
              <p>{live.data?.as_of ? `Latest readings ${live.data.as_of.replace("T", " ").slice(0, 16)}` : "Every line's speed and every machine's state"}</p>
              <div className="actions live-ctl">
                {live.data && (
                  <span className="small muted">
                    {live.data.counts?.CRITICAL || 0} critical · {live.data.counts?.WARNING || 0} warning · {live.data.counts?.OK || 0} OK
                  </span>
                )}
                <button className={"live-btn" + (auto ? " on" : "")} onClick={() => setAuto(a => !a)} aria-pressed={auto}
                  title={auto ? "Checking every 30 seconds. Click to pause." : "Paused. Click to check continuously."}>
                  <i />{auto ? "Live" : "Paused"}
                </button>
                <button className="icon-btn" onClick={() => live.reload()} aria-label="Check machines now">
                  {live.loading ? <Loader2 size={15} className="spin" /> : <RefreshCw size={15} />}
                </button>
              </div>
            </div>
            {checkedAt && <div className="small muted" style={{ marginTop: -6, marginBottom: 10 }}>Last checked {checkedAt.toLocaleTimeString()}</div>}
            {live.error ? <div className="notice bad">{live.error}</div>
              : !live.data ? <Loading text="Checking machines" /> : <MachineFloor data={live.data} />}
          </section>

          <div className="grid">
            <Panel span={8} title="Output against target" note="Daily, all selected lines">
              <div style={{ height: 300 }}>
                <ResponsiveContainer>
                  <ComposedChart data={d.trend} margin={{ top: 8, right: 4, left: -6, bottom: 0 }}>
                    <CartesianGrid stroke={c.chartAxis} strokeOpacity={0.15} vertical={false} />
                    <XAxis dataKey="date" tickFormatter={shortDay} tick={{ fill: c.chartAxis, fontSize: 11 }} />
                    <YAxis yAxisId="q" tick={{ fill: c.chartAxis, fontSize: 11 }} tickFormatter={v => fmt(v / 1000) + "k"} />
                    <YAxis yAxisId="p" orientation="right" unit="%" domain={[60, 110]} tick={{ fill: c.chartAxis, fontSize: 11 }} />
                    <Tooltip {...tip} labelFormatter={shortDay} formatter={(v, n) => (n === "Attainment" ? pct(v) : fmt(v))} />
                    <Legend />
                    <Bar yAxisId="q" dataKey="target_qty" name="Target" fill={c.chartO1} radius={[3, 3, 0, 0]} />
                    <Bar yAxisId="q" dataKey="actual_qty" name="Actual" fill={c.chartC3} radius={[3, 3, 0, 0]} />
                    <Line yAxisId="p" dataKey="attainment_pct" name="Attainment" stroke={c.chartC2} strokeWidth={2} dot={false} />
                  </ComposedChart>
                </ResponsiveContainer>
              </div>
            </Panel>
            <Panel span={4} title="Alerts" actions={
              <select value={alertFilter} onChange={e => setAlertFilter(e.target.value)} aria-label="Alert filter">
                <option value="open">Open</option><option value="all">All</option>
              </select>}>
              <div className="list" style={{ maxHeight: 300, overflowY: "auto" }}>
                {!alerts.length && <div className="empty small">No open alerts.</div>}
                {alerts.map(a => (
                  <div key={a.id} className={"item " + a.severity + (a.acknowledged ? " acked" : "")}>
                    <div className="bar" />
                    <div><b>{a.message}</b><p>{a.type.replace(/_/g, " ").toLowerCase()}, {a.date}</p></div>
                    <div>{!a.acknowledged && <button className="icon-btn" title="Acknowledge" aria-label="Acknowledge alert" onClick={() => ack(a.id)}><Check size={15} /></button>}</div>
                  </div>
                ))}
              </div>
            </Panel>
          </div>

          <div className="grid">
            <Panel span={6} title="Where time was lost" note={d.downtime?.source ? `from ${d.downtime.source.replace(/_/g, " ")}` : ""}>
              {d.downtime?.pareto?.length ? (
                <div style={{ height: 260 }}>
                  <ResponsiveContainer>
                    <BarChart data={d.downtime.pareto} layout="vertical" margin={{ left: 30, right: 16 }}>
                      <CartesianGrid stroke={c.chartAxis} strokeOpacity={0.15} horizontal={false} />
                      <XAxis type="number" tick={{ fill: c.chartAxis, fontSize: 11 }} unit=" min" />
                      <YAxis type="category" dataKey="reason" width={130} tick={{ fill: c.chartAxis, fontSize: 11 }} tickFormatter={v => v.replace(/_/g, " ").toLowerCase()} />
                      <Tooltip {...tip} formatter={v => fmt(v) + " min"} />
                      <Bar dataKey="minutes" radius={[0, 4, 4, 0]}>
                        {d.downtime.pareto.map((_, i) => <Cell key={i} fill={i === 0 ? c.chartC2 : c.chartO2} />)}
                      </Bar>
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              ) : <div className="empty small">No downtime reasons in the data.</div>}
            </Panel>
            <Panel span={6} title={`Hour by hour, ${d.range?.last_day ?? ""}`} note="Latest day in the window">
              {d.hourly_last_day?.length ? (
                <div style={{ height: 260 }}>
                  <ResponsiveContainer>
                    <BarChart data={d.hourly_last_day} margin={{ top: 8, right: 4, left: -6 }}>
                      <CartesianGrid stroke={c.chartAxis} strokeOpacity={0.15} vertical={false} />
                      <XAxis dataKey="hour" tick={{ fill: c.chartAxis, fontSize: 11 }} tickFormatter={h => `${h}:00`} />
                      <YAxis tick={{ fill: c.chartAxis, fontSize: 11 }} />
                      <Tooltip {...tip} labelFormatter={h => `${h}:00`} formatter={v => fmt(v)} />
                      <Legend />
                      <Bar dataKey="target_qty" name="Target" fill={c.chartO1} />
                      <Bar dataKey="actual_qty" name="Actual" fill={c.chartC1} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              ) : <div className="empty small">Map a timestamp column on production actuals to see hourly output.</div>}
            </Panel>
          </div>

          <div className="panel">
            <Tabs value={tab} onChange={setTab} tabs={[
              { key: "lines", label: "Lines and shifts" },
              { key: "machines", label: "Machine health", count: d.machines?.filter(m => m.health !== "OK").length || undefined },
              { key: "orders", label: "Order progress", count: d.orders?.filter(o => ["OVERDUE", "BEHIND"].includes(o.progress_status)).length || undefined },
              { key: "quality", label: "Quality" },
              { key: "events", label: "Open stoppages", count: d.downtime?.open_count },
            ]} />
            {tab === "lines" && <DataTable rows={d.by_line_shift?.length ? d.by_line_shift : d.by_line} columns={[
              { key: "line_id", label: "Line" }, { key: "shift_id", label: "Shift" },
              { key: "target_qty", label: "Target", num: true, fmt: v => fmt(v) }, { key: "actual_qty", label: "Actual", num: true, fmt: v => fmt(v) },
              { key: "attainment_pct", label: "Attainment", num: true, render: r => <span className={r.attainment_pct < 90 ? "down" : ""}>{pct(r.attainment_pct)}</span> },
              { key: "yield_pct", label: "Yield", num: true, fmt: v => pct(v) }, { key: "scrap_pct", label: "Scrap", num: true, fmt: v => pct(v, 2) },
              { key: "downtime_min", label: "Downtime min", num: true, fmt: v => fmt(v) },
            ]} />}
            {tab === "machines" && (d.machines?.length ? <DataTable rows={d.machines} columns={[
              { key: "machine_id", label: "Machine" }, { key: "line_id", label: "Line" }, { key: "health", label: "Health", status: true },
              { key: "last_state", label: "Last state" }, { key: "anomalies_24h", label: "Anomalies 24h", num: true },
              { key: "anomalies", label: "Anomalies (period)", num: true }, { key: "running_pct", label: "Running", num: true, fmt: v => pct(v) },
              { key: "down_pct", label: "Down", num: true, fmt: v => pct(v) }, { key: "avg_temperature", label: "Avg temp", num: true },
              { key: "max_vibration", label: "Max vibration", num: true }, { key: "alarms", label: "Alarms", num: true },
            ]} /> : <div className="empty small">Map machine telemetry to see machine health.</div>)}
            {tab === "orders" && (d.orders?.length ? <DataTable rows={d.orders} columns={[
              { key: "order_id", label: "Order" }, { key: "product_id", label: "Product" },
              { key: "quantity", label: "Ordered", num: true, fmt: v => fmt(v) }, { key: "produced_qty", label: "Produced", num: true, fmt: v => fmt(v) },
              { key: "complete_pct", label: "Done", num: true, fmt: v => pct(v) }, { key: "expected_pct", label: "Expected by now", num: true, fmt: v => pct(v) },
              { key: "due_date", label: "Due", fmt: v => (v ? v.slice(0, 10) : "–") }, { key: "progress_status", label: "Status", status: true },
            ]} /> : <div className="empty small">Map an order id on production actuals to follow order progress.</div>)}
            {tab === "quality" && (d.quality?.inspections ? (
              <div className="grid" style={{ marginBottom: 0 }}>
                <div className="span-6">
                  <p>Pass rate <b>{pct(d.quality.pass_rate_pct)}</b> over {fmt(d.quality.inspections)} inspections.</p>
                  <DataTable rows={d.quality.by_line || []} />
                </div>
                <div className="span-6"><DataTable rows={d.quality.top_defects || []} empty="No defects recorded" /></div>
              </div>
            ) : <div className="empty small">Map quality inspections to see pass rates and defects.</div>)}
            {tab === "events" && <DataTable rows={d.downtime?.open_events || []} empty="No open stoppages (or no downtime events mapped)." />}
          </div>
          <div style={{ marginTop: 18 }}><ActivityFeed agent="monitoring" title="Monitoring activity" /></div>
        </>
      )}
    </>
  );
}
