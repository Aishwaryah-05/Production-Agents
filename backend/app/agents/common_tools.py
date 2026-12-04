"""Tools shared by all agents: data catalog, schema discovery and read-only SQL."""
import json
import re

from langchain_core.tools import tool
from sqlalchemy import inspect, text

from ..core.config import settings
from ..core.database import ro_engine
from ..data.canonical import ENTITIES
from ..data.repository import all_mappings

FORBIDDEN = re.compile(r"\b(insert|update|delete|drop|alter|truncate|create|grant|revoke|copy|call|do|merge|execute)\b", re.I)
MAX_CHARS = 3500


def compact(obj, limit: int = MAX_CHARS) -> str:
    s = json.dumps(obj, default=str, separators=(",", ":"))
    return s if len(s) <= limit else s[:limit] + "...(truncated)"


@tool
def get_data_catalog() -> str:
    """Show which business entities (orders, lines, actuals, telemetry...) are mapped to which database tables."""
    maps = all_mappings()
    out = []
    for name, e in ENTITIES.items():
        m = maps.get(name)
        out.append({"entity": name, "label": e.label, "mapped_table": m.table_name if m else None,
                    "columns": m.column_map if m else None, "used_by": list(e.used_by)})
    return compact(out, 6000)


@tool
def get_schema() -> str:
    """List all database tables and their columns (to write SQL)."""
    insp = inspect(ro_engine)
    skip_prefix = settings.table_prefix
    lines = []
    for t in insp.get_table_names() + insp.get_view_names():
        if t.startswith(skip_prefix) and not t.startswith(skip_prefix + "out_"):
            continue
        cols = ", ".join(c["name"] for c in insp.get_columns(t))
        lines.append(f"{t}({cols})")
    return "\n".join(lines)[:6000]


@tool
def run_sql(query: str) -> str:
    """Run ONE read-only PostgreSQL SELECT query and return up to 50 rows."""
    qy = query.strip().rstrip(";")
    if ";" in qy or not re.match(r"^(select|with)\b", qy, re.I) or FORBIDDEN.search(qy):
        return "ERROR: only a single read-only SELECT is allowed."
    try:
        with ro_engine.connect() as conn:
            with conn.begin():
                conn.execute(text("SET TRANSACTION READ ONLY"))
                conn.execute(text("SET LOCAL statement_timeout = 8000"))
                res = conn.execute(text(f"SELECT * FROM ({qy}) AS t LIMIT 50"))
                cols = list(res.keys())
                rows = [dict(zip(cols, r)) for r in res.fetchall()]
        return compact(rows) if rows else "No rows."
    except Exception as e:  # noqa: BLE001
        return f"ERROR: {str(e)[:500]}"


COMMON_TOOLS = [get_data_catalog, get_schema, run_sql]
