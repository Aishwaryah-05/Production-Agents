import { useMemo, useState } from "react";
import { Bar, BarChart, CartesianGrid, Cell, Legend, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Loader2, RefreshCw, Send } from "lucide-react";
import { api } from "../api/client";
import ActivityFeed from "../components/ActivityFeed";
import DataTable from "../components/DataTable";
import MachineFloor from "../components/MachineFloor";
import { useInterval } from "../hooks/useInterval";
import { Band, ErrorNote, Fig, Loading, Panel, Status, useToast } from "../components/ui";
import { useApi } from "../hooks/useApi";
import { useChartColors } from "../hooks/useChartColors";
import { fmt, pct, shortDay } from "../utils/format";

export default function Oee() {
  const c = useChartColors();
  const toast = useToast();
  const [f, setF] = useState({ date_from: "", date_to: "", line_id: "" });
  const [applied, setApplied] = useState({});
  const { data: d, error, loading, reload } = useApi(() => api.oee(applied), [JSON.stringify(applied)]);
  const live = useApi(() => api.monitoringLive({ line_id: applied.line_id }), [applied.line_id]);
  const [auto, setAuto] = useState(true);
  useInterval(() => { live.reload(); reload(); }, auto ? 60000 : 0);
  const tip = { contentStyle: { background: c.chartSurface, border: 0, borderRadius: 10 } };
  const o = d?.overall || {};
  const b = d?.benchmarks || { world_class_pct: 85, target_pct: 75, low_pct: 60 };

  // floating waterfall: each loss hangs from the running total
  const waterfall = useMemo(() => {
    let run = 0;
    return (d?.waterfall || []).map((s, i, arr) => {
      if (i === 0 || i === arr.length - 1) { run = i === 0 ? s.minutes : run; return { ...s, base: 0, val: s.minutes, kind: i === 0 ? "total" : "good" }; }
      run += s.minutes;
      return { ...s, base: run, val: -s.minutes, kind: "loss" };
    });
  }, [d]);

  const shifts = [...new Set((d?.heatmap_line_shift || []).map(r => r.shift_id))].sort();
  const lines = [...new Set((d?.heatmap_line_shift || []).map(r => r.line_id))].sort();
  const cell = (l, s) => d.heatmap_line_shift.find(r => r.line_id === l && r.shift_id === s);
  const heat = v => (v === null || v === undefined ? "var(--muted-fill)" : v >= b.world_class_pct ? "rgba(14,156,134,.22)" : v >= b.target_pct ? "var(--brand-blue-soft)" : v >= b.low_pct ? "var(--brand-peach-soft)" : "rgba(228,92,114,.18)");

  return (
    <>
      <div className="page-head">
        <div>
          <h1>OEE performance</h1>
          <p>Overall equipment effectiveness is availability × performance × quality, computed from raw production data and
            weighted by time. With no dates, it covers the last 30 days of data.</p>
        </div>
        <div className="actions">
          <button className="ghost" onClick={async () => { const r = await api.oeePublish(applied); toast(`Published ${r.rows} daily OEE rows for other teams`); }}>
            <Send size={15} />Publish daily OEE
          </button>
        </div>
      </div>

      <div className="panel" style={{ marginBottom: 18 }}>
        <div className="row">
          <label className="field">From<input type="date" value={f.date_from} onChange={e => setF({ ...f, date_from: e.target.value })} /></label>
          <label className="field">To<input type="date" value={f.date_to} onChange={e => setF({ ...f, date_to: e.target.value })} /></label>
          <label className="field">Line
            <select value={f.line_id} onChange={e => setF({ ...f, line_id: e.target.value })}>
              <option value="">All lines</option>{(d?.by_line || []).map(l => <option key={l.line_id}>{l.line_id}</option>)}
            </select>
          </label>
          <button className="primary" onClick={() => setApplied({ ...f })}><RefreshCw size={15} />Update</button>
          {d?.range && <span className="small muted" style={{ paddingBottom: 9 }}>Showing {d.range.from} to {d.range.to}</span>}
        </div>
      </div>

      <ErrorNote error={error} onRetry={reload} />
      {loading && !d ? <Loading /> : d?.overall && (
        <>
          {(d.warnings || []).map(w => <div key={w} className="notice warn">{w}</div>)}
          <Band>
            <Fig lead value={pct(o.oee_pct)} label={<>OEE, <Status value={o.class} /></>} />
            <Fig value={pct(o.availability_pct)} label="availability (run time ÷ planned time)" />
            <Fig value={pct(o.performance_pct)} label="performance (ideal ÷ actual speed)" />
            <Fig value={pct(o.quality_pct)} label="quality (good ÷ total units)" />
            <Fig value={fmt(o.good_qty)} label="good units" />
            <Fig value={o.oee_pct ? (o.oee_pct >= b.target_pct ? `+${(o.oee_pct - b.target_pct).toFixed(1)}` : (o.oee_pct - b.target_pct).toFixed(1)) : "–"} label={`points vs ${b.target_pct}% target`} />
          </Band>


          <section className="panel" style={{ marginBottom: 18 }}>
            <div className="panel-head">
              <h3>Latest day, line by line</h3>
              <p>{live.data?.lines?.[0]?.date ? `Production on ${live.data.lines[0].date}` : "Speed, availability and OEE of each line"}</p>
              <div className="actions live-ctl">
                <button className={"live-btn" + (auto ? " on" : "")} onClick={() => setAuto(a => !a)} aria-pressed={auto}
                  title={auto ? "Recalculating every minute. Click to pause." : "Paused. Click to recalculate continuously."}>
                  <i />{auto ? "Live" : "Paused"}
                </button>
                <button className="icon-btn" onClick={() => { live.reload(); reload(); }} aria-label="Recalculate now">
                  {live.loading ? <Loader2 size={15} className="spin" /> : <RefreshCw size={15} />}
                </button>
              </div>
            </div>
            {!live.data ? <Loading text="Calculating" /> : <MachineFloor data={{ lines: live.data.lines || [], machines: [] }} />}
          </section>

          <div className="grid">
            <Panel span={8} title="OEE over time" note={`World class ${b.world_class_pct}%, target ${b.target_pct}%`}>
              <div style={{ height: 290 }}>
                <ResponsiveContainer>
                  <LineChart data={d.trend} margin={{ top: 8, right: 8, left: -10 }}>
                    <CartesianGrid stroke={c.chartAxis} strokeOpacity={0.15} vertical={false} />
                    <XAxis dataKey="date" tickFormatter={shortDay} tick={{ fill: c.chartAxis, fontSize: 11 }} />
                    <YAxis unit="%" domain={[50, 100]} tick={{ fill: c.chartAxis, fontSize: 11 }} />
                    <Tooltip {...tip} labelFormatter={shortDay} formatter={v => pct(v)} />
                    <Legend />
                    <ReferenceLine y={b.world_class_pct} stroke={c.ok} strokeDasharray="4 4" />
                    <ReferenceLine y={b.target_pct} stroke={c.chartAxis} strokeDasharray="4 4" />
                    <Line dataKey="oee_pct" name="OEE" stroke={c.brandPurple} strokeWidth={2.5} dot={false} />
                    <Line dataKey="availability_pct" name="Availability" stroke={c.chartC1} dot={false} strokeWidth={1.4} />
                    <Line dataKey="performance_pct" name="Performance" stroke={c.chartC2} dot={false} strokeWidth={1.4} />
                    <Line dataKey="quality_pct" name="Quality" stroke={c.chartC4} dot={false} strokeWidth={1.4} />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </Panel>
            <Panel span={4} title="Where planned time goes" note="Minutes">
              <div style={{ height: 290 }}>
                <ResponsiveContainer>
                  <BarChart data={waterfall} margin={{ top: 8, right: 4, left: 6 }}>
                    <CartesianGrid stroke={c.chartAxis} strokeOpacity={0.15} vertical={false} />
                    <XAxis dataKey="step" tick={{ fill: c.chartAxis, fontSize: 10 }} interval={0} tickFormatter={s => ({ "Planned time": "Planned", "Availability loss": "Stops", "Performance loss": "Speed", "Quality loss": "Defects", "Fully productive": "Good" }[s] || s)} />
                    <YAxis tick={{ fill: c.chartAxis, fontSize: 11 }} tickFormatter={v => fmt(v / 1000) + "k"} />
                    <Tooltip {...tip} formatter={(v, n, p) => (n === "base" ? null : fmt(p.payload.minutes) + " min")} />
                    <Bar dataKey="base" stackId="w" fill="transparent" />
                    <Bar dataKey="val" stackId="w" radius={[4, 4, 0, 0]}>
                      {waterfall.map((w, i) => <Cell key={i} fill={w.kind === "total" ? c.chartO3 : w.kind === "good" ? c.brandPurple : c.chartC2} />)}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </Panel>
          </div>

          <div className="grid">
            <Panel span={6} title="Lines compared">
              <div style={{ height: 260 }}>
                <ResponsiveContainer>
                  <BarChart data={d.by_line} margin={{ top: 8, right: 4, left: -10 }}>
                    <CartesianGrid stroke={c.chartAxis} strokeOpacity={0.15} vertical={false} />
                    <XAxis dataKey="line_id" tick={{ fill: c.chartAxis, fontSize: 11 }} />
                    <YAxis unit="%" domain={[0, 100]} tick={{ fill: c.chartAxis, fontSize: 11 }} />
                    <Tooltip {...tip} formatter={v => pct(v)} />
                    <Legend />
                    <ReferenceLine y={b.target_pct} stroke={c.chartAxis} strokeDasharray="4 4" />
                    <Bar dataKey="oee_pct" name="OEE" fill={c.brandPurple} radius={[3, 3, 0, 0]} />
                    <Bar dataKey="availability_pct" name="Availability" fill={c.chartO1} />
                    <Bar dataKey="performance_pct" name="Performance" fill={c.chartO2} />
                    <Bar dataKey="quality_pct" name="Quality" fill={c.chartO3} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </Panel>
            <Panel span={6} title="The six big losses" note={d.meta?.reasons_source ? `stops from ${d.meta.reasons_source.replace(/_/g, " ")}` : ""}>
              <div style={{ height: 260 }}>
                <ResponsiveContainer>
                  <BarChart data={d.six_big_losses} layout="vertical" margin={{ left: 40, right: 16 }}>
                    <CartesianGrid stroke={c.chartAxis} strokeOpacity={0.15} horizontal={false} />
                    <XAxis type="number" tick={{ fill: c.chartAxis, fontSize: 11 }} tickFormatter={v => fmt(v / 1000, 1) + "k"} />
                    <YAxis type="category" dataKey="category" width={140} tick={{ fill: c.chartAxis, fontSize: 11 }} />
                    <Tooltip {...tip} formatter={(v, n, p) => [fmt(v) + " min", p.payload.group]} />
                    <Bar dataKey="minutes" radius={[0, 4, 4, 0]}>
                      {d.six_big_losses.map((s, i) => <Cell key={i} fill={s.group === "Availability" ? c.chartC1 : s.group === "Performance" ? c.chartC2 : c.chartC4} />)}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </Panel>
          </div>

          <div className="grid">
            <Panel span={5} title="OEE by line and shift">
              <table>
                <thead><tr><th>Line</th>{shifts.map(s => <th key={s} className="num">Shift {s}</th>)}</tr></thead>
                <tbody>
                  {lines.map(l => (
                    <tr key={l}>
                      <td><b>{l}</b></td>
                      {shifts.map(s => { const r = cell(l, s); return <td key={s} className="num" style={{ background: heat(r?.oee_pct) }}>{pct(r?.oee_pct)}</td>; })}
                    </tr>
                  ))}
                </tbody>
              </table>
              <div className="list" style={{ marginTop: 14 }}>
                {(d.insights || []).map((t, i) => <div key={i} className="item low"><div className="bar" /><div><b>{t}</b></div><div /></div>)}
              </div>
            </Panel>
            <Panel span={7} title="Line detail">
              <DataTable rows={d.by_line} columns={[
                { key: "line_id", label: "Line" }, { key: "class", label: "Class", render: r => <Status value={r.class} /> },
                { key: "oee_pct", label: "OEE", num: true, fmt: v => pct(v) },
                { key: "planned_min", label: "Planned min", num: true, fmt: v => fmt(v) }, { key: "downtime_min", label: "Downtime min", num: true, fmt: v => fmt(v) },
                { key: "good_qty", label: "Good units", num: true, fmt: v => fmt(v) },
                { key: "extra_units_at_target", label: "Extra units at target", num: true, fmt: v => (v ? "+" + fmt(v) : "–") },
              ]} />
              {d.reliability?.length > 0 && (
                <>
                  <h3 style={{ fontSize: 14, margin: "18px 0 8px" }}>Machines with the most stoppage time</h3>
                  <DataTable rows={d.reliability} maxRows={10} columns={[
                    { key: "machine_id", label: "Machine" }, { key: "line_id", label: "Line" }, { key: "stops", label: "Stops", num: true },
                    { key: "downtime_min", label: "Downtime min", num: true, fmt: v => fmt(v) },
                    { key: "mttr_min", label: "MTTR min", num: true }, { key: "mtbf_hours", label: "MTBF h", num: true },
                  ]} />
                </>
              )}
            </Panel>
          </div>
          <p className="small muted">
            Method: planned time from {d.meta?.planned_time_source}; downtime from {d.meta?.downtime_source}; performance basis: {d.meta?.performance_basis}.
          </p>
          <div style={{ marginTop: 18 }}><ActivityFeed agent="oee" title="OEE activity" /></div>
        </>
      )}
    </>
  );
}
