import { useMemo, useState } from "react";
const shortD = t => new Date(t).toLocaleDateString(undefined, { day: "numeric", month: "short" });

const DAY = 86400000;

/**
 * Line-by-line schedule. Rows = lines, bars = contiguous allocations of one order on that line.
 * Colour = order outcome: on time, late, or held back by material.
 */
export default function Gantt({ schedule = [], orders = [], lines = [], selected, onSelect, windowDays = 21 }) {
  const byOrder = useMemo(() => Object.fromEntries(orders.map(o => [o.order_id, o])), [orders]);
  const bars = useMemo(() => {
    // merge consecutive allocations of the same order/line
    const m = new Map();
    for (const s of schedule) {
      const k = s.order_id + "|" + s.line_id + "|" + s.stage;
      const cur = m.get(k);
      const st = new Date(s.start).getTime(), en = new Date(s.end).getTime();
      if (!cur) m.set(k, { ...s, st, en, qty: s.qty });
      else { cur.st = Math.min(cur.st, st); cur.en = Math.max(cur.en, en); cur.qty += s.qty; }
    }
    return [...m.values()];
  }, [schedule]);

  const min = bars.length ? Math.min(...bars.map(b => b.st)) : Date.now();
  const max = bars.length ? Math.max(...bars.map(b => b.en)) : Date.now();
  const [offset, setOffset] = useState(0);
  const winStart = min + offset * DAY;
  const winEnd = Math.min(winStart + windowDays * DAY, Math.max(max, winStart + DAY));
  const span = winEnd - winStart;
  const lineIds = lines.length ? lines.map(l => l.line_id) : [...new Set(bars.map(b => b.line_id))];
  const lineMeta = Object.fromEntries(lines.map(l => [l.line_id, l]));
  const ticks = [];
  const step = Math.max(1, Math.round(windowDays / 10));
  for (let t = Math.ceil(winStart / DAY) * DAY; t <= winEnd; t += step * DAY) ticks.push(t);
  const totalDays = Math.ceil((max - min) / DAY);

  const cls = b => {
    const o = byOrder[b.order_id];
    if (selected && b.order_id === selected) return "sel";
    if (o?.late_days > 0) return "late";
    if (o?.material_status === "DELAYED") return "material";
    return "ontime";
  };

  if (!bars.length) return <div className="empty small">Run a plan to see the schedule.</div>;
  return (
    <div>
      <div className="row" style={{ justifyContent: "space-between", marginBottom: 10, alignItems: "center" }}>
        <div className="legend">
          <span><i style={{ background: "var(--brand-purple)" }} />On time</span>
          <span><i style={{ background: "var(--brand-blue)" }} />On time, waited for material</span>
          <span><i style={{ background: "var(--brand-orange)" }} />Late</span>
          <span><i style={{ background: "var(--depth-0)" }} />Selected order</span>
        </div>
        <div className="row" style={{ alignItems: "center" }}>
          <button className="ghost" disabled={offset <= 0} onClick={() => setOffset(o => Math.max(0, o - windowDays))}>Earlier</button>
          <span className="small muted">{shortD(winStart)} – {shortD(winEnd)}</span>
          <button className="ghost" disabled={offset + windowDays >= totalDays} onClick={() => setOffset(o => o + windowDays)}>Later</button>
        </div>
      </div>
      <div className="gantt">
        <div className="gantt-inner">
          {lineIds.map(lid => (
            <div className="g-row" key={lid}>
              <div className="g-label">{lid}<small>{lineMeta[lid]?.stage ? lineMeta[lid].stage.replace(/_/g, " ").toLowerCase() : ""}</small></div>
              <div className="g-track">
                {bars.filter(b => b.line_id === lid && b.en > winStart && b.st < winEnd).map(b => {
                  const left = Math.max(0, (b.st - winStart) / span) * 100;
                  const right = Math.min(1, (b.en - winStart) / span) * 100;
                  const o = byOrder[b.order_id];
                  return (
                    <div key={b.order_id + b.stage} className={"g-bar " + cls(b)} style={{ left: left + "%", width: Math.max(right - left, 0.15) + "%" }}
                      title={`${b.order_id} (${b.product_id})\n${b.stage} on ${b.line_id}\n${b.start.replace("T", " ")} → ${b.end.replace("T", " ")}\n${Math.round(b.qty).toLocaleString()} units, due ${o?.due_date ?? "–"}`}
                      onClick={() => onSelect?.(b.order_id)} />
                  );
                })}
              </div>
            </div>
          ))}
          <div className="g-axis">
            <div />
            <div className="g-ticks">
              {ticks.map(t => <span key={t} style={{ left: ((t - winStart) / span) * 100 + "%" }}>{shortD(t)}</span>)}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
