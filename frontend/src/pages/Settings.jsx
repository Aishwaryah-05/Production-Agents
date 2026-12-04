import { useEffect, useState } from "react";
import { RotateCcw, Save, Zap } from "lucide-react";
import { api } from "../api/client";
import { ErrorNote, Loading, Panel, useToast } from "../components/ui";

const HELP = {
  open_statuses: "Order statuses that still need planning",
  priority_order: "Highest priority first",
  efficiency_pct: "Share of rated line capacity you can really plan (OEE is a good guide)",
  horizon_days: "0 = automatic (latest due date + 14 days)",
  supply_mode: "auto, outstanding (open PO quantity) or full (replay historic POs)",
  material_constrained: "Start an order only when its components are available",
  stage_overlap: "Let the next stage start while the previous one is still running",
  default_capacity_per_hour: "Used when a line has no rated capacity and no cycle time is known",
  default_crew_size: "People per running line when the line has no crew size",
  include_in_transit_supply: "Count in-transit stock as supply",
  default_shifts: "Used on dates the shift calendar does not cover",
  working_weekdays: "0 = Monday … 6 = Sunday",
  efficiency_source: "fixed (use efficiency_pct) or oee (use each line's recent OEE, bounded 40–95%)",
  oee_lookback_days: "Days of OEE history used when efficiency_source is oee",
  input_max_age_hours: "Max age in hours before each upstream input is marked stale",
  auto_run_on_input: "Automatically start a pipeline run when another team sends new data",
  auto_run_debounce_minutes: "Wait time to group bursts of incoming events into one pipeline run",
  watch_interval_minutes: "Background DB polling interval in minutes (0 = off)",
  default_days: "Days shown when no dates are chosen",
  attainment_alert_pct: "Alert when a line-shift makes less than this % of target",
  scrap_alert_pct: "Alert above this scrap %",
  downtime_alert_min_per_shift: "Alert above this many downtime minutes in a shift",
  long_downtime_event_min: "A single stop longer than this raises an alert",
  telemetry_zscore: "Sensor reading this many standard deviations from normal counts as an anomaly",
  order_behind_pct: "Order is behind when done % trails expected % by more than this",
  world_class_pct: "World-class OEE benchmark",
  target_pct: "Your OEE target",
  low_pct: "Below this OEE is critical",
  record_minutes: "Minutes covered by one production record when there is no shift calendar",
  performance_basis: "auto, ideal_rate or target",
  loss_categories: "Keywords that sort downtime reasons into loss categories",
};
const TITLES = { planning: "Planning agent", monitoring: "Monitoring agent", oee: "OEE agent" };

export default function Settings() {
  const toast = useToast();
  const [s, setS] = useState(null);
  const [err, setErr] = useState(null);
  const [llm, setLlm] = useState(null);
  useEffect(() => { api.settings().then(setS).catch(e => setErr(e.message)); }, []);

  const save = async sec => {
    try { const r = await api.saveSettings(sec, s[sec]); setS({ ...s, [sec]: r }); toast(`${TITLES[sec]} settings saved`); }
    catch (e) { setErr(e.message); }
  };
  const reset = async sec => { const r = await api.resetSettings(sec); setS({ ...s, [sec]: r }); toast("Defaults restored"); };
  const set = (sec, k, v) => setS({ ...s, [sec]: { ...s[sec], [k]: v } });

  return (
    <>
      <div className="page-head">
        <div><h1>Settings</h1><p>Rules and thresholds the agents use. They are stored in the database, so the whole team shares them.</p></div>
      </div>
      <ErrorNote error={err} />
      <Panel title="AI connection" note="Domo AI text generation">
        <div className="row" style={{ alignItems: "center" }}>
          <button className="ghost" onClick={async () => setLlm(await api.llmPing())}><Zap size={15} />Test connection</button>
          {llm && <span className={llm.ok ? "up" : "down"}>{llm.ok ? `Connected (${llm.model}): ${llm.detail}` : llm.detail}</span>}
        </div>
        <p className="small muted">Set DOMO_SUBDOMAIN, DOMO_TOKEN and DOMO_MODEL in backend/.env. Without them, every agent still answers in offline mode from the same calculations.</p>
      </Panel>
      {!s ? <Loading /> : Object.keys(TITLES).map(sec => (
        <Panel key={sec} title={TITLES[sec]} style={{ marginTop: 18 }} actions={<>
          <button className="ghost" onClick={() => reset(sec)}><RotateCcw size={14} />Defaults</button>
          <button className="primary" onClick={() => save(sec)}><Save size={14} />Save</button></>}>
          <div className="grid" style={{ marginBottom: 0 }}>
            {Object.entries(s[sec]).map(([k, v]) => (
              <label key={k} className={"field " + (typeof v === "object" && !Array.isArray(v) || k === "default_shifts" ? "span-12" : "span-4")}>
                {k.replace(/_/g, " ")}
                <Editor value={v} onChange={nv => set(sec, k, nv)} />
                <span className="small muted">{HELP[k]}</span>
              </label>
            ))}
          </div>
        </Panel>
      ))}
    </>
  );
}

function Editor({ value, onChange }) {
  const [txt, setTxt] = useState(() => (typeof value === "object" && !(Array.isArray(value) && value.every(x => typeof x !== "object")) ? JSON.stringify(value, null, 1) : ""));
  if (typeof value === "boolean") return <input type="checkbox" checked={value} onChange={e => onChange(e.target.checked)} style={{ width: 20 }} />;
  if (typeof value === "number") return <input type="number" value={value} step="any" onChange={e => onChange(e.target.value === "" ? 0 : Number(e.target.value))} />;
  if (Array.isArray(value) && value.every(x => typeof x !== "object"))
    return <input value={value.join(", ")} onChange={e => onChange(e.target.value.split(",").map(x => x.trim()).filter(Boolean).map(x => (/^\d+$/.test(x) ? Number(x) : x)))} />;
  if (typeof value === "object")
    return <textarea rows={5} value={txt} onChange={e => { setTxt(e.target.value); try { onChange(JSON.parse(e.target.value)); } catch { /* wait for valid JSON */ } }} style={{ fontFamily: "inherit" }} />;
  return <input value={value ?? ""} onChange={e => onChange(e.target.value)} />;
}
