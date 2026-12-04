import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowDownToLine, ArrowUpFromLine, Loader2, X } from "lucide-react";
import { api } from "../api/client";
import DataTable from "./DataTable";
import { Status } from "./ui";
import { fmt, label, relAge } from "../utils/format";

/** What one upstream input gives the agents: purpose, source team and table, fields, and sample records. */
export default function InputDetail({ input, onClose }) {
  const [cat, setCat] = useState(null);
  const [prev, setPrev] = useState({ loading: true });
  useEffect(() => {
    let live = true;
    api.entities().then(d => live && setCat(d)).catch(() => live && setCat({ entities: [] }));
    return () => { live = false; };
  }, []);
  useEffect(() => {
    let live = true;
    setPrev({ loading: true });
    api.entityPreview(input.entity).then(d => live && setPrev(d)).catch(e => live && setPrev({ error: e.message }));
    return () => { live = false; };
  }, [input.entity]);

  const e = cat?.entities?.find(x => x.name === input.entity);
  const mapped = e?.mapping?.column_map || {};
  const fields = (e?.fields || []).map(f => ({ ...f, source: mapped[f.name] || null }));
  const users = (e?.used_by || []).map(u => `${label(u)}${(e.required_for || []).includes(u) ? " (required)" : ""}`);

  return (
    <section className="input-detail" aria-label={input.label}>
      <div className="id-head">
        <div>
          <small>{input.provider_hint}</small>
          <h3>{input.label}</h3>
        </div>
        <Status value={input.status} />
        <button className="icon-btn" onClick={onClose} aria-label="Close details"><X size={16} /></button>
      </div>
      {!e ? <div className="empty small"><Loader2 size={16} className="spin" /> Loading…</div> : (
        <>
          <p className="dm-intro">{e.description}</p>
          <div className="io-row">
            <div><span><ArrowDownToLine size={13} />Comes from</span>
              <p>{input.provider_hint}, table <code>{e.mapping?.table_name || "not mapped"}</code>. {fmt(input.row_count)} rows, latest {input.age_hours != null ? relAge(input.age_hours) : "undated"}.</p></div>
            <div><span><ArrowUpFromLine size={13} />Gives</span>
              <p>{users.length ? `Used by the ${users.join(", ")} agent${users.length > 1 ? "s" : ""}.` : "Not used by an agent yet."} Provides {fields.filter(f => f.source).length} of {fields.length} fields.</p></div>
          </div>
          <h4 className="sub">Fields it provides</h4>
          <div className="field-chips">
            {fields.map(f => (
              <span key={f.name} className={f.source ? "on" : f.required ? "miss" : ""} title={f.source ? `From column ${f.source}` : f.required ? "Required, not mapped" : "Optional, not mapped"}>
                {f.label}{f.required ? " *" : ""}
              </span>
            ))}
          </div>
          <h4 className="sub">Sample records</h4>
          {prev.loading ? <div className="empty small"><Loader2 size={16} className="spin" /> Loading records…</div>
            : prev.error ? <div className="notice warn">{prev.error}</div>
              : <DataTable rows={(prev.rows || []).slice(0, 6)} empty="No records yet." />}
          <div className="dm-actions"><Link to="/data" className="ghost btn">Change mapping in Data hub</Link></div>
        </>
      )}
    </section>
  );
}
