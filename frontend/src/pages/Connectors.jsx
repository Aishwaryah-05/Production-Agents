import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { CheckCircle2, Database, Loader2, RefreshCw } from "lucide-react";
import { api } from "../api/client";
import { ErrorNote, Status } from "../components/ui";
import { dt, fmt } from "../utils/format";

/* Only Neon PostgreSQL is live. The rest are listed so the catalogue is visible,
   but they are not enabled in this deployment. */
const OTHERS = [
  { key: "oracle", abbr: "OR", name: "Oracle", kind: "Database", hint: "Plant data warehouse", tone: "red" },
  { key: "mysql", abbr: "MY", name: "MySQL", kind: "Database", hint: "Line-side application database", tone: "blue" },
  { key: "sap", abbr: "SAP", name: "SAP", kind: "ERP", hint: "Production orders, BOM, purchase orders", tone: "blue" },
  { key: "snowflake", abbr: "SF", name: "Snowflake", kind: "Warehouse", hint: "Group reporting warehouse", tone: "teal" },
  { key: "mes", abbr: "MES", name: "MES", kind: "Shop floor", hint: "Actuals, downtime and line state", tone: "teal" },
  { key: "api", abbr: "API", name: "REST API", kind: "Webhook", hint: "Generic endpoint for any in-house system", tone: "navy" },
  { key: "teams", abbr: "MT", name: "Microsoft Teams", kind: "Messaging", hint: "Shift handover channel", tone: "purple" },
  { key: "powerbi", abbr: "BI", name: "Microsoft Power BI", kind: "Reporting", hint: "Leadership dashboards", tone: "orange" },
];
const TOTAL = OTHERS.length + 1;

export default function Connectors() {
  const [conn, setConn] = useState(null);
  const [ent, setEnt] = useState(null);
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    setBusy(true); setErr(null);
    Promise.all([
      api.connectors().then(d => setConn(d.connectors?.[0] || null)),
      api.entities().then(setEnt).catch(() => setEnt({ entities: [] })),
    ]).catch(e => setErr(e.message)).finally(() => setBusy(false));
  }, []);
  useEffect(load, [load]);

  const entities = ent?.entities || [];
  const mapped = entities.filter(e => e.mapping);
  const active = conn?.connected ? 1 : 0;

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Connectors</h1>
          <p>Connect the agents to the systems the plant already runs on. All data is read from and published to the Neon PostgreSQL database.</p>
        </div>
        <div className="actions">
          <button className="ghost" onClick={load} disabled={busy}>
            {busy ? <Loader2 size={15} className="spin" /> : <RefreshCw size={15} />}Check connection
          </button>
        </div>
      </div>

      <ErrorNote error={err} onRetry={load} />

      <div className="stat-cards">
        <div className="stat-card t-teal">
          <div className="v">{conn ? active : "…"}<small> of {TOTAL}</small></div>
          <b>Connectors active</b><span>Only Neon PostgreSQL is enabled</span>
        </div>
        <div className="stat-card t-blue">
          <div className="v">{ent ? mapped.length : "…"}<small> of {entities.length || "…"}</small></div>
          <b>Entities mapped</b><span>Team tables linked in the Data hub</span>
        </div>
        <div className="stat-card t-purple">
          <div className="v">{conn?.table_count ?? "–"}</div>
          <b>Tables in database</b><span>Readable by the agents</span>
        </div>
        <div className="stat-card t-orange">
          <div className="v">{conn?.latency_ms != null ? `${fmt(conn.latency_ms, 0)} ms` : "–"}</div>
          <b>Last check</b><span>{conn?.checked_at ? dt(conn.checked_at.replace("Z", "")) + " UTC" : "Not checked yet"}</span>
        </div>
      </div>

      <div className="conn-grid">
        <div className={"conn-card live t-teal" + (conn && !conn.connected ? " down" : "")}>
          <div className="conn-head">
            <span className="conn-logo"><Database size={16} /></span>
            <div><b>Neon PostgreSQL</b>
              {conn ? (conn.connected
                ? <span className="pill ok"><CheckCircle2 size={12} />Connected</span>
                : <span className="pill bad">Not reachable</span>)
                : <span className="pill">Checking</span>}
            </div>
          </div>
          <p>Database · Primary source and output store for planning, monitoring and OEE</p>
          <small>{conn?.server_version ? `PostgreSQL ${conn.server_version.split(" ")[0]}` : " "}</small>
          <Link to="/data" className="primary conn-btn">Manage mappings</Link>
        </div>
        {OTHERS.map(c => (
          <div key={c.key} className={`conn-card t-${c.tone}`}>
            <div className="conn-head">
              <span className="conn-logo">{c.abbr}</span>
              <div><b>{c.name}</b><span className="pill">Not connected</span></div>
            </div>
            <p>{c.kind} · {c.hint}</p>
            <small>&nbsp;</small>
            <button className="primary conn-btn" disabled title="Not enabled in this deployment">Not available</button>
          </div>
        ))}
      </div>

      <div className="grid">
        <section className="panel span-5">
          <div className="panel-head"><h3>Neon connection</h3><p>Credentials are never shown</p></div>
          <dl className="kv">
            <dt>Status</dt><dd>{conn ? <Status value={conn.connected ? "OK" : "FAILED"} /> : "…"}{conn?.error && <span className="small muted"> {conn.error}</span>}</dd>
            <dt>Provider</dt><dd>{conn?.provider ?? "–"}</dd>
            <dt>Host</dt><dd><code>{conn?.host || "–"}</code></dd>
            <dt>Database</dt><dd><code>{conn?.database || "–"}</code></dd>
            <dt>Server version</dt><dd>{conn?.server_version || "–"}</dd>
            <dt>Response time</dt><dd>{conn?.latency_ms != null ? `${fmt(conn.latency_ms, 1)} ms` : "–"}</dd>
            <dt>Published outputs</dt><dd><code>pa_out_*</code> tables and <code>/api/integration/*</code></dd>
          </dl>
        </section>
        <section className="panel span-7">
          <div className="panel-head"><h3>Data flowing through Neon</h3><p>Mapped entities and their source tables</p></div>
          {!ent ? <div className="empty small">Loading…</div> : mapped.length === 0 ? (
            <div className="empty small">No entities mapped yet. Open the <Link to="/data">Data hub</Link> to link your tables.</div>
          ) : (
            <div className="table-wrap">
              <table>
                <thead><tr><th>Entity</th><th>Source table</th><th>Used by</th><th>Status</th></tr></thead>
                <tbody>
                  {mapped.map(e => (
                    <tr key={e.name}>
                      <td><b>{e.label || e.name}</b></td>
                      <td><code>{e.mapping.table_name}</code></td>
                      <td>{(e.used_by || []).join(", ")}</td>
                      <td><Status value={e.status === "mapped" ? "OK" : "PARTIAL"} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </div>
    </>
  );
}
