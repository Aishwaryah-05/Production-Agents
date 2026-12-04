import { createContext, useCallback, useContext, useState } from "react";
import { AlertTriangle, Loader2 } from "lucide-react";
import { label, statusClass } from "../utils/format";

export function Band({ children }) {
  return <div className="band">{children}</div>;
}

export function Fig({ value, label: l, delta, goodWhenUp = true, lead, unit = "" }) {
  let cls = "";
  if (delta !== null && delta !== undefined && delta !== 0) cls = (delta > 0) === goodWhenUp ? "up" : "down";
  return (
    <div className={"fig" + (lead ? " lead" : "")}>
      <div className="v">{value}{unit}</div>
      <div className="l">{l}</div>
      {delta !== null && delta !== undefined && (
        <div className={"d " + cls}>{delta > 0 ? "+" : ""}{Number(delta).toLocaleString(undefined, { maximumFractionDigits: 2 })} vs previous period</div>
      )}
    </div>
  );
}

export function Panel({ title, note, actions, span = 12, children, style }) {
  return (
    <section className={`panel span-${span}`} style={style}>
      {(title || actions) && (
        <div className="panel-head">
          {title && <h3>{title}</h3>}
          {note && <p>{note}</p>}
          {actions && <div className="actions">{actions}</div>}
        </div>
      )}
      {children}
    </section>
  );
}

export const Status = ({ value }) => <span className={"pill " + statusClass(value)}>{label(value)}</span>;

export const Empty = ({ title, children }) => (
  <div className="empty"><b>{title}</b>{children}</div>
);

export const Loading = ({ text = "Loading" }) => (
  <div className="empty"><Loader2 className="spin" size={20} /> <div className="small">{text}…</div></div>
);

export function ErrorNote({ error, onRetry }) {
  if (!error) return null;
  return (
    <div className="notice bad">
      <AlertTriangle size={16} />
      <div style={{ flex: 1 }}>{error}</div>
      {onRetry && <button className="link" onClick={() => onRetry()}>Try again</button>}
    </div>
  );
}

const ToastCtx = createContext(() => {});
export function ToastProvider({ children }) {
  const [msg, setMsg] = useState(null);
  const show = useCallback(m => { setMsg(m); setTimeout(() => setMsg(null), 2800); }, []);
  return (
    <ToastCtx.Provider value={show}>
      {children}
      {msg && <div className="toast" role="status">{msg}</div>}
    </ToastCtx.Provider>
  );
}
export const useToast = () => useContext(ToastCtx);

export function Tabs({ tabs, value, onChange }) {
  return (
    <div className="tabs" role="tablist">
      {tabs.map(t => (
        <button key={t.key} role="tab" aria-selected={value === t.key} className={"tab" + (value === t.key ? " active" : "")}
          onClick={() => onChange(t.key)}>{t.label}{t.count !== undefined ? ` (${t.count})` : ""}</button>
      ))}
    </div>
  );
}

export function Modal({ title, onClose, children }) {
  return (
    <div className="modal-back" onClick={onClose}>
      <div className="modal" role="dialog" aria-modal="true" aria-label={title} onClick={e => e.stopPropagation()}>
        <h2>{title}</h2>
        {children}
      </div>
    </div>
  );
}
