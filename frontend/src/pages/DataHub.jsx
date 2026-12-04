import { useEffect, useMemo, useState } from "react";
import { Eye, Trash2, Upload, Wand2 } from "lucide-react";
import { api } from "../api/client";
import DataTable from "../components/DataTable";
import { ErrorNote, Loading, Panel, Status, Tabs, useToast } from "../components/ui";

const AGENT_LABEL = { planning: "Planning", monitoring: "Monitoring", oee: "OEE" };

export default function DataHub() {
  const toast = useToast();
  const [cat, setCat] = useState(null);
  const [tables, setTables] = useState([]);
  const [sel, setSel] = useState("demand_orders");
  const [tab, setTab] = useState("map");
  const [error, setError] = useState(null);

  const load = () => Promise.all([api.entities().then(setCat), api.tables().then(setTables)]).catch(e => setError(e.message));
  useEffect(() => { load(); }, []);

  const entity = cat?.entities.find(e => e.name === sel);

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Data hub</h1>
          <p>The agents never depend on one team's table layout. Each business entity below is pointed at any table or view in
            your Neon database, column by column. When a team gives you new data, change the mapping here; no code changes.</p>
        </div>
      </div>
      <ErrorNote error={error} />
      <Tabs value={tab} onChange={setTab} tabs={[{ key: "map", label: "Map entities" }, { key: "upload", label: "Upload a file" }, { key: "tables", label: "Browse tables", count: tables.length }]} />

      {!cat ? <Loading /> : tab === "map" ? (
        <div className="grid">
          <Panel span={4} title="Entities">
            <div className="small" style={{ marginBottom: 12 }}>
              {["planning", "monitoring", "oee"].map(a => (
                <div key={a}>
                  <Status value={cat.readiness[a]?.ready ? "OK" : "SHORT"} /> {AGENT_LABEL[a]} agent
                  {cat.readiness[a]?.ready ? " is ready" : ` needs ${cat.readiness[a]?.missing_required.join(", ")}`}
                </div>
              ))}
            </div>
            {[["Planning inputs", e => e.used_by[0] === "planning"], ["Shop-floor data (monitoring and OEE)", e => e.used_by[0] !== "planning"]].map(([title, test]) => (
              <div key={title} style={{ marginBottom: 14 }}>
                <div className="small muted" style={{ marginBottom: 6 }}>{title}</div>
                {cat.entities.filter(test).map(e => (
                  <button key={e.name} className={"nav" + (sel === e.name ? " active" : "")} style={{ width: "100%", background: sel === e.name ? undefined : "none" }}
                    onClick={() => setSel(e.name)}>
                    <span style={{ flex: 1, textAlign: "left" }}>{e.label}{e.required_for.length ? " *" : ""}</span>
                    <span className={"pill " + (e.status === "mapped" ? "ok" : e.status === "incomplete" ? "warn" : e.status === "required" ? "bad" : "")}>
                      {e.status === "mapped" ? "Mapped" : e.status === "incomplete" ? "Incomplete" : e.status === "required" ? "Needed" : "Optional"}
                    </span>
                  </button>
                ))}
              </div>
            ))}
            <p className="small muted">* required by at least one agent. Unmapped optional data is skipped and the agent says what it left out.</p>
          </Panel>
          <div className="span-8">
            {entity && <MappingEditor key={entity.name} entity={entity} tables={tables} onSaved={() => { load(); toast(`${entity.label} mapping saved`); }} />}
          </div>
        </div>
      ) : tab === "upload" ? (
        <UploadPanel entities={cat.entities} onDone={(table, ent) => { load(); if (ent) { setSel(ent); setTab("map"); } toast(`Loaded table ${table}`); }} />
      ) : (
        <TableBrowser tables={tables} />
      )}
    </>
  );
}

function MappingEditor({ entity, tables, onSaved }) {
  const [table, setTable] = useState(entity.mapping?.table_name || "");
  const [cols, setCols] = useState([]);
  const [map, setMap] = useState(entity.mapping?.column_map || {});
  const [where, setWhere] = useState(entity.mapping?.where_clause || "");
  const [scores, setScores] = useState({});
  const [cands, setCands] = useState(null);
  const [preview, setPreview] = useState(null);
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!table) { setCols([]); return; }
    api.tableColumns(table).then(c => setCols(c.map(x => x.name))).catch(e => setErr(e.message));
  }, [table]);

  async function autoMap(t = table) {
    if (!t) return;
    const s = await api.suggest(entity.name, t);
    setMap(s.mapping); setScores(s.scores);
  }
  async function findTables() {
    setCands(null);
    const s = await api.suggest(entity.name);
    setCands(s.candidates);
  }
  async function save() {
    setBusy(true); setErr(null);
    try {
      const r = await api.saveMapping(entity.name, { table_name: table, column_map: map, where_clause: where || null });
      setPreview(r.preview); onSaved();
    } catch (e) { setErr(e.message); } finally { setBusy(false); }
  }
  async function remove() {
    await api.deleteMapping(entity.name); setMap({}); setTable(""); setPreview(null); onSaved();
  }
  const missing = useMemo(() => entity.fields.filter(f => f.required && !map[f.name]).map(f => f.name), [entity, map]);

  return (
    <>
      <Panel title={entity.label} note={entity.provider_hint ? `Usually from: ${entity.provider_hint}` : ""}>
        <p style={{ marginTop: 0, color: "var(--text-secondary)" }}>{entity.description}</p>
        <ErrorNote error={err} />
        <div className="row" style={{ marginBottom: 14 }}>
          <label className="field" style={{ minWidth: 260 }}>Source table or view
            <select value={table} onChange={e => { setTable(e.target.value); setMap({}); setScores({}); autoMap(e.target.value); }}>
              <option value="">Choose a table</option>
              {tables.map(t => <option key={t.name} value={t.name}>{t.name} ({t.rows?.toLocaleString() ?? "?"} rows)</option>)}
            </select>
          </label>
          <button className="ghost" onClick={findTables}><Wand2 size={15} />Find matching tables</button>
          <button className="ghost" disabled={!table} onClick={() => autoMap()}><Wand2 size={15} />Match columns</button>
        </div>
        {cands && (
          <div className="notice" style={{ flexDirection: "column" }}>
            <b>Best matches for {entity.label.toLowerCase()}</b>
            {cands.map(c => (
              <div key={c.table} className="row" style={{ alignItems: "center", width: "100%" }}>
                <span style={{ flex: 1 }}>{c.table}: {c.required_matched} of {c.required_total} required fields found</span>
                <button className="link" onClick={() => { setTable(c.table); setMap(c.mapping); setCands(null); }}>Use this table</button>
              </div>
            ))}
          </div>
        )}
        {table && (
          <table>
            <thead><tr><th>Field the agent needs</th><th>Meaning</th><th>Your column</th></tr></thead>
            <tbody>
              {entity.fields.map(f => (
                <tr key={f.name}>
                  <td><b>{f.name}</b>{f.required && <span className="pill bad" style={{ marginLeft: 6 }}>required</span>}</td>
                  <td style={{ whiteSpace: "normal", color: "var(--text-secondary)" }}>{f.description}</td>
                  <td>
                    <select value={map[f.name] || ""} onChange={e => setMap({ ...map, [f.name]: e.target.value || null })}
                      style={{ minWidth: 200, borderColor: f.required && !map[f.name] ? "var(--bad)" : undefined }}>
                      <option value="">Not available</option>
                      {cols.map(c => <option key={c} value={c}>{c}</option>)}
                    </select>
                    {scores[f.name] && scores[f.name] < 0.95 && <span className="small muted"> check</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {table && (
          <>
            <label className="field" style={{ marginTop: 14 }}>Optional filter (SQL condition on the source table)
              <input value={where} placeholder="e.g. data_quality = 'VALID'" onChange={e => setWhere(e.target.value)} />
            </label>
            <div className="row" style={{ marginTop: 14, alignItems: "center" }}>
              {missing.length > 0 && <span className="small down">Map {missing.join(", ")} to save.</span>}
              <div style={{ marginLeft: "auto" }} className="row">
                {entity.mapping && <button className="ghost" onClick={remove}><Trash2 size={15} />Remove mapping</button>}
                <button className="ghost" onClick={async () => setPreview(await api.entityPreview(entity.name).catch(e => ({ error: e.message })))} disabled={!entity.mapping}><Eye size={15} />Preview</button>
                <button className="primary" disabled={busy || missing.length > 0} onClick={save}>{busy ? "Saving…" : "Save mapping"}</button>
              </div>
            </div>
          </>
        )}
      </Panel>
      {preview && (
        <Panel title="What the agent sees" note="First rows, with your columns renamed to the agent's field names" style={{ marginTop: 18 }}>
          {preview.error ? <ErrorNote error={preview.error} /> : <DataTable rows={preview.rows} />}
        </Panel>
      )}
    </>
  );
}

function UploadPanel({ entities, onDone }) {
  const [file, setFile] = useState(null);
  const [name, setName] = useState("");
  const [mode, setMode] = useState("replace");
  const [ent, setEnt] = useState("");
  const [res, setRes] = useState(null);
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(false);
  async function go() {
    setBusy(true); setErr(null);
    try { const r = await api.upload(file, name, mode, ent); setRes(r); onDone(r.table, ent); }
    catch (e) { setErr(e.message); } finally { setBusy(false); }
  }
  return (
    <Panel title="Load a CSV, Excel or JSON file into Neon" note="It becomes a table you can map">
      <p className="small muted" style={{ marginTop: 0 }}>
        Use this when a team sends a file instead of writing to the shared database. Column names are cleaned to lower_snake_case.
      </p>
      <ErrorNote error={err} />
      <div className="row">
        <label className="field">File<input type="file" accept=".csv,.xlsx,.xls,.json" onChange={e => { setFile(e.target.files[0]); setName(e.target.files[0]?.name.replace(/\.\w+$/, "") || ""); }} /></label>
        <label className="field">Table name<input value={name} onChange={e => setName(e.target.value)} /></label>
        <label className="field">If the table exists
          <select value={mode} onChange={e => setMode(e.target.value)}><option value="replace">Replace it</option><option value="append">Add rows</option></select>
        </label>
        <label className="field">Then map it as
          <select value={ent} onChange={e => setEnt(e.target.value)}>
            <option value="">Decide later</option>{entities.map(e => <option key={e.name} value={e.name}>{e.label}</option>)}
          </select>
        </label>
        <button className="primary" disabled={!file || busy} onClick={go}><Upload size={15} />{busy ? "Loading…" : "Load file"}</button>
      </div>
      {res && <div className="notice" style={{ marginTop: 14 }}>Loaded {res.rows.toLocaleString()} rows into {res.table}.</div>}
    </Panel>
  );
}

function TableBrowser({ tables }) {
  const [t, setT] = useState(null);
  const [p, setP] = useState(null);
  useEffect(() => { if (t) api.tablePreview(t).then(setP); }, [t]);
  return (
    <div className="grid">
      <Panel span={4} title="Tables and views">
        <div className="table-wrap" style={{ maxHeight: 600 }}>
          <table><tbody>{tables.map(x => (
            <tr key={x.name} onClick={() => setT(x.name)} style={{ cursor: "pointer" }}>
              <td style={{ fontWeight: t === x.name ? 700 : 500 }}>{x.name}</td><td className="num">{x.rows?.toLocaleString()}</td>
            </tr>))}</tbody></table>
        </div>
      </Panel>
      <Panel span={8} title={t || "Pick a table"}>{t && (p ? <DataTable rows={p.rows} /> : <Loading />)}</Panel>
    </div>
  );
}
