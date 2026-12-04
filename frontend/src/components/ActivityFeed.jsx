import { useCallback, useEffect, useState } from "react";
import { Activity, CalendarRange, CheckCircle2, Clock, Gauge, Inbox, Loader2, RefreshCw, Repeat, XCircle } from "lucide-react";
import { api } from "../api/client";
import { useInterval } from "../hooks/useInterval";
import { dt, label } from "../utils/format";

const AGENT_ICON = { planning: CalendarRange, monitoring: Activity, oee: Gauge, cycle: Repeat };
const KIND_ICON = { inbound: Inbox };

function tone(status) {
  if (["DONE", "PUBLISHED", "RECEIVED"].includes(status)) return "ok";
  if (["FAILED", "REJECTED"].includes(status)) return "bad";
  if (["RUNNING"].includes(status)) return "run";
  if (["AWAITING_APPROVAL", "PARTIAL", "DRAFT"].includes(status)) return "warn";
  return "";
}

/** Live list of what the agents have done, newest first. Refreshes every 20 s. */
export default function ActivityFeed({ agent, title = "Agent activity", limit = 30, maxHeight = 360 }) {
  const [items, setItems] = useState(null);
  const [err, setErr] = useState(null);
  const load = useCallback(() => api.activity(agent, limit).then(d => { setItems(d); setErr(null); }).catch(e => setErr(e.message)), [agent, limit]);
  useEffect(() => { load(); }, [load]);
  useInterval(load, 20000);

  return (
    <section className="panel">
      <div className="panel-head">
        <h3>{title}</h3><p>What the agents did, newest first · updates every 20 s</p>
        <div className="actions"><button className="icon-btn" onClick={load} aria-label="Refresh activity"><RefreshCw size={15} /></button></div>
      </div>
      {err && <div className="small muted">{err}</div>}
      {!items ? <div className="empty small"><Loader2 size={16} className="spin" /> Loading activity…</div>
        : !items.length ? <div className="empty small">No activity yet. Run the agent to see each step here.</div> : (
          <ol className="feed" style={{ maxHeight }}>
            {items.map((i, n) => {
              const Icon = KIND_ICON[i.kind] || AGENT_ICON[i.agent] || Clock;
              const t = tone(i.status);
              return (
                <li key={n} className={"feed-item " + t}>
                  <span className="feed-ico"><Icon size={13} /></span>
                  <div className="feed-body">
                    <b>{i.title}</b>
                    {i.detail && <p>{i.detail}</p>}
                  </div>
                  <div className="feed-meta">
                    <span className={"feed-status " + t}>
                      {t === "ok" ? <CheckCircle2 size={11} /> : t === "bad" ? <XCircle size={11} /> : t === "run" ? <Loader2 size={11} className="spin" /> : null}
                      {label(i.status)}
                    </span>
                    <small>{dt(i.at)}</small>
                  </div>
                </li>
              );
            })}
          </ol>
        )}
    </section>
  );
}
