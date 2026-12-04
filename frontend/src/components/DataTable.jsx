import { useMemo, useState } from "react";
import { Status } from "./ui";

/**
 * Generic sortable table.
 * columns: [{key, label, num?, render?(row), status?, fmt?(v)}] - if omitted, derived from the first row.
 */
export default function DataTable({ rows = [], columns, maxRows = 500, empty = "No rows", onRowClick, rowKey }) {
  const cols = useMemo(() => columns || Object.keys(rows[0] || {}).map(k => ({ key: k, label: k })), [columns, rows]);
  const [sort, setSort] = useState(null);
  const sorted = useMemo(() => {
    if (!sort) return rows;
    const { key, dir } = sort;
    return [...rows].sort((a, b) => {
      const x = a[key], y = b[key];
      if (x === y) return 0;
      if (x === null || x === undefined) return 1;
      if (y === null || y === undefined) return -1;
      return (x > y ? 1 : -1) * dir;
    });
  }, [rows, sort]);
  if (!rows.length) return <div className="empty small">{empty}</div>;
  const toggle = k => setSort(s => (s && s.key === k ? { key: k, dir: -s.dir } : { key: k, dir: 1 }));
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            {cols.map(c => (
              <th key={c.key} className={c.num ? "num" : ""} onClick={() => toggle(c.key)}
                aria-sort={sort?.key === c.key ? (sort.dir > 0 ? "ascending" : "descending") : "none"}>
                {c.label}{sort?.key === c.key ? (sort.dir > 0 ? " ▲" : " ▼") : ""}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {sorted.slice(0, maxRows).map((r, i) => (
            <tr key={rowKey ? r[rowKey] : i} onClick={onRowClick ? () => onRowClick(r) : undefined}
              style={onRowClick ? { cursor: "pointer" } : undefined}>
              {cols.map(c => (
                <td key={c.key} className={c.num ? "num" : ""}>
                  {c.render ? c.render(r) : c.status ? <Status value={r[c.key]} /> : c.fmt ? c.fmt(r[c.key]) : fmtCell(r[c.key])}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {rows.length > maxRows && <div className="small muted" style={{ padding: 8 }}>Showing {maxRows} of {rows.length} rows</div>}
    </div>
  );
}

function fmtCell(v) {
  if (v === null || v === undefined) return "–";
  if (typeof v === "boolean") return v ? "Yes" : "No";
  if (typeof v === "number") return v.toLocaleString(undefined, { maximumFractionDigits: 2 });
  if (typeof v === "object") return JSON.stringify(v);
  const s = String(v);
  return /^\d{4}-\d{2}-\d{2}T00:00:00$/.test(s) ? s.slice(0, 10) : s.replace(/^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}).*$/, "$1 $2");
}
