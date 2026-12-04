import { useMemo, useState } from "react";
import { AlertTriangle, CheckCircle2, Cog, Gauge, OctagonAlert, Thermometer, Timer, Waves } from "lucide-react";
import { fmt, label, pct } from "../utils/format";

const HEALTH = { OK: { cls: "ok", icon: CheckCircle2 }, WARNING: { cls: "warn", icon: AlertTriangle }, CRITICAL: { cls: "bad", icon: OctagonAlert } };

/** Line speed bars and one tile per machine: state, health, uptime, stops, downtime and sensors. */
export default function MachineFloor({ data, compact = false }) {
  const [line, setLine] = useState("");
  const [health, setHealth] = useState("");
  const machines = data?.machines || [];
  const lines = data?.lines || [];
  const lineIds = useMemo(() => [...new Set(machines.map(m => m.line_id).filter(Boolean))].sort(), [machines]);
  const shown = machines.filter(m => (!line || m.line_id === line) && (!health || m.health === health));

  return (
    <div className="floor">
      {lines.length > 0 && (
        <div className="speed-grid">
          {lines.map(l => {
            const p = Math.max(0, Math.min(100, l.speed_pct || 0));
            return (
              <div key={l.line_id} className="speed-card">
                <div className="sc-head"><b><Gauge size={13} />{l.line_id}</b><span className={"pill " + (l.speed_pct >= 90 ? "ok" : l.speed_pct >= 80 ? "warn" : "bad")}>{pct(l.speed_pct, 0)} speed</span></div>
                <div className="sc-rate"><b>{fmt(l.actual_rate_per_h)}</b><span> / {fmt(l.ideal_rate_per_h)} units per hour</span></div>
                <div className="sc-bar" role="img" aria-label={`Running at ${pct(l.speed_pct, 0)} of ideal speed`}><i style={{ width: `${p}%` }} /></div>
                <div className="sc-foot">
                  <span>Output {fmt(l.actual_qty)}</span><span>Avail. {pct(l.availability_pct, 0)}</span>
                  <span>OEE {pct(l.oee_pct, 0)}</span><span>Down {fmt(l.downtime_min)} min</span>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {machines.length > 0 && (
        <>
          <div className="floor-filters">
            <span className="small muted">{shown.length} of {machines.length} machines</span>
            <select value={line} onChange={e => setLine(e.target.value)} aria-label="Filter by line">
              <option value="">All lines</option>{lineIds.map(l => <option key={l}>{l}</option>)}
            </select>
            <select value={health} onChange={e => setHealth(e.target.value)} aria-label="Filter by health">
              <option value="">Any health</option><option value="CRITICAL">Critical</option><option value="WARNING">Warning</option><option value="OK">OK</option>
            </select>
          </div>
          <div className={"machine-grid" + (compact ? " compact" : "")}>
            {shown.map(m => {
              const h = HEALTH[m.health] || HEALTH.OK;
              const HIcon = h.icon;
              return (
                <div key={m.machine_id} className={"machine " + h.cls}>
                  <div className="m-head">
                    <span className="m-ico"><Cog size={14} /></span>
                    <div className="m-name" title={`${m.machine_name || m.machine_id} (${m.machine_id}${m.line_id ? `, ${m.line_id}` : ""})`}><b>{m.machine_name || m.machine_id}</b><small>{m.machine_id}{m.line_id ? ` · ${m.line_id}` : ""}</small></div>
                    <span className={"pill " + h.cls}><HIcon size={11} />{label(m.health)}</span>
                  </div>
                  <div className="m-state">
                    <span className={"m-dot " + String(m.last_state || "").toLowerCase()} />
                    {m.last_state ? label(m.last_state) : "No telemetry"}
                    {m.running_pct != null && <em>{pct(m.running_pct, 0)} running</em>}
                  </div>
                  <small className="m-period">Last 24 hours</small>
                  <div className="m-stats" aria-label="Last 24 hours">
                    <div title="Minutes stopped in the last 24 hours"><span><Timer size={11} />Downtime</span><b>{fmt(m.downtime_24h_min ?? 0)}<small> min</small></b></div>
                    <div title="Stops in the last 24 hours"><span><OctagonAlert size={11} />Stops</span><b>{fmt(m.stops_24h ?? 0)}</b></div>
                    <div title="Average temperature reading"><span><Thermometer size={11} />Avg temp</span><b>{m.avg_temperature != null ? fmt(m.avg_temperature, 1) : "–"}</b></div>
                    <div title="Highest vibration reading"><span><Waves size={11} />Vibration</span><b>{m.max_vibration != null ? fmt(m.max_vibration, 2) : "–"}</b></div>
                  </div>
                  {!compact && (m.last_stop_reason || m.anomalies_24h > 0) && (
                    <div className="m-foot">
                      {m.anomalies_24h > 0 && <span>{m.anomalies_24h} sensor anomalies in 24 h</span>}
                      {m.last_stop_reason && <span title={label(m.last_stop_reason)}>Last stop: {label(m.last_stop_reason)}</span>}
                      {m.downtime_7d_min != null && <span>{fmt(m.downtime_7d_min)} min down in 7 days</span>}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </>
      )}
      {!machines.length && !lines.length && <div className="empty small">Map machine telemetry, downtime events or production actuals to see the floor.</div>}
    </div>
  );
}
