"""
Repository: load a canonical entity as a pandas DataFrame with canonical column names.

    df = load_entity("production_actuals", date_from=..., date_to=...)

Works for any table/view in the database, as long as a mapping exists.
"""
from __future__ import annotations

import datetime as dt
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
from sqlalchemy import select, text

from ..core.config import T, settings
from ..core.database import EntityMapping, InboundOrder, SessionLocal, engine
from .canonical import ENTITIES

IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*(\.[A-Za-z_][A-Za-z0-9_$]*)?$")
FORBIDDEN_SQL = re.compile(
    r"\b(insert|update|delete|drop|alter|truncate|create|grant|revoke|copy|call|do|execute|merge)\b|;|--", re.I)


class MissingEntity(Exception):
    """Raised when an entity is required but not mapped."""


def q(ident: str) -> str:
    """Quote an identifier (table or column) safely."""
    if "." in ident and IDENT.match(ident):
        return ".".join(f'"{p}"' for p in ident.split("."))
    return '"' + ident.replace('"', '""') + '"'


# ---------------------------------------------------------------- in-memory cache
# Every round trip to a remote Neon database costs hundreds of milliseconds, and the engines
# load the same entities on every request. Mappings and full entity frames are cached here and
# refreshed in the background by `refresh_cache()`; date filters are applied in pandas.
# Anything that changes mappings or source data must call `invalidate()`.
_lock = threading.RLock()
_maps: tuple[float, dict] | None = None
_frames: dict[str, tuple[float, pd.DataFrame]] = {}
_cache_meta: dict = {"last_refresh": None, "last_duration_s": None, "errors": {}}


def _ttl() -> float:
    return float(settings.data_cache_ttl_s)


def invalidate(entity: str | None = None) -> None:
    """Drop cached mappings and frames (all, or one entity)."""
    global _maps
    with _lock:
        _maps = None
        if entity:
            _frames.pop(entity, None)
        else:
            _frames.clear()


def cache_status() -> dict:
    with _lock:
        now = time.time()
        return {"ttl_s": _ttl(), **_cache_meta,
                "entities": {k: {"rows": int(len(v[1])), "age_s": round(now - v[0], 1)} for k, v in _frames.items()}}


def all_mappings() -> dict[str, EntityMapping]:
    global _maps
    with _lock:
        if _ttl() > 0 and _maps and time.time() - _maps[0] < _ttl():
            return dict(_maps[1])
    with SessionLocal() as s:
        maps = {m.entity: m for m in s.scalars(select(EntityMapping)).all()}
    with _lock:
        _maps = (time.time(), maps)
    return dict(maps)


def get_mapping(entity: str) -> EntityMapping | None:
    m = all_mappings().get(entity)
    return m if (m and m.enabled) else None


def is_mapped(entity: str) -> bool:
    return get_mapping(entity) is not None


def _coerce(df: pd.DataFrame, entity_name: str) -> pd.DataFrame:
    ent = ENTITIES[entity_name]
    for f in ent.fields:
        if f.name not in df.columns:
            continue
        col = df[f.name]
        if f.type == "num":
            df[f.name] = pd.to_numeric(col, errors="coerce")
        elif f.type in ("date", "datetime"):
            d = pd.to_datetime(col, errors="coerce", utc=False)
            try:
                d = d.dt.tz_localize(None)
            except (TypeError, AttributeError):
                pass
            df[f.name] = d.dt.normalize() if f.type == "date" else d
        elif f.type == "bool":
            df[f.name] = col.map(lambda v: str(v).strip().lower() in ("true", "1", "yes", "y", "t")
                                 if pd.notna(v) else False)
        else:
            df[f.name] = col.astype("string").str.strip()
    return df


def load_entity(entity: str, date_from: dt.date | None = None, date_to: dt.date | None = None,
                required: bool = False, limit: int | None = None) -> pd.DataFrame:
    """Return a DataFrame with canonical column names (only mapped fields are present).

    Served from the in-memory cache when it is fresh; otherwise read from the database."""
    if _ttl() <= 0 or limit:
        return _load_from_db(entity, date_from, date_to, required, limit)
    with _lock:
        hit = _frames.get(entity)
    if hit is None or time.time() - hit[0] >= _ttl():
        if get_mapping(entity) is None and entity != "demand_orders":
            return _load_from_db(entity, None, None, required, None)   # raises / returns empty as before
        full = _load_from_db(entity, None, None, required, None)
        with _lock:
            _frames[entity] = (time.time(), full)
    else:
        full = hit[1]
    return _filter_dates(entity, full, date_from, date_to).copy()


def _filter_dates(entity: str, df: pd.DataFrame, date_from, date_to) -> pd.DataFrame:
    field = ENTITIES[entity].date_field
    if df.empty or not field or field not in df or not (date_from or date_to):
        return df
    d = pd.to_datetime(df[field], errors="coerce").dt.normalize()
    keep = pd.Series(True, index=df.index)
    if date_from:
        keep &= d >= pd.Timestamp(date_from)
    if date_to:
        keep &= d <= pd.Timestamp(date_to)
    return df[keep]


def refresh_cache(workers: int = 6) -> dict:
    """Reload every mapped entity in parallel. Called at start-up and periodically by the app."""
    if _ttl() <= 0:
        return cache_status()
    started = time.perf_counter()
    invalidate_maps_only()
    names = list(all_mappings().keys())
    if "demand_orders" not in names:
        names.append("demand_orders")
    errors: dict[str, str] = {}

    def one(name: str):
        try:
            df = _load_from_db(name, None, None, False, None)
            with _lock:
                _frames[name] = (time.time(), df)
        except Exception as e:  # noqa: BLE001 - one bad mapping must not stop the others
            errors[name] = f"{type(e).__name__}: {str(e)[:200]}"

    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(one, names))
    with _lock:
        _cache_meta.update(last_refresh=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                           last_duration_s=round(time.perf_counter() - started, 2), errors=errors)
    return cache_status()


def invalidate_maps_only() -> None:
    global _maps
    with _lock:
        _maps = None


def _load_from_db(entity: str, date_from: dt.date | None, date_to: dt.date | None,
                  required: bool, limit: int | None) -> pd.DataFrame:
    ent = ENTITIES[entity]
    m = get_mapping(entity)
    if m is None:
        if entity == "demand_orders":
            return _with_inbound(pd.DataFrame(columns=["order_id", "product_id", "quantity", "due_date"]))
        if required:
            raise MissingEntity(f"Entity '{entity}' ({ent.label}) is not mapped. Map it in the Data Hub.")
        return pd.DataFrame()

    cmap = {k: v for k, v in (m.column_map or {}).items() if v and ent.field(k)}
    if not cmap:
        if required:
            raise MissingEntity(f"Entity '{entity}' has no mapped columns.")
        return pd.DataFrame()
    select_list = ", ".join(f"{q(src)} AS {q(canon)}" for canon, src in cmap.items())
    sql = f"SELECT {select_list} FROM {q(m.table_name)}"
    where, params = [], {}
    if m.where_clause:
        if FORBIDDEN_SQL.search(m.where_clause):
            raise ValueError("Unsafe where_clause in mapping")
        where.append(f"({m.where_clause})")
    df_field = ent.date_field
    if df_field and df_field in cmap and (date_from or date_to):
        # Cast so it works whether the source column is text, date or timestamp.
        col = f"CAST({q(cmap[df_field])} AS DATE)"
        if date_from:
            where.append(f"{col} >= :dfrom")
            params["dfrom"] = date_from
        if date_to:
            where.append(f"{col} <= :dto")
            params["dto"] = date_to
    if where:
        sql += " WHERE " + " AND ".join(where)
    if limit:
        sql += f" LIMIT {int(limit)}"
    with engine.connect() as conn:
        df = pd.read_sql(text(sql), conn, params=params)
    df = _coerce(df, entity)
    if entity == "demand_orders":
        df = _with_inbound(df)
    return df


def _with_inbound(df: pd.DataFrame) -> pd.DataFrame:
    """Merge orders pushed via the integration API / UI into demand_orders."""
    try:
        with engine.connect() as conn:
            inbound = pd.read_sql(text(f"SELECT * FROM {q(T('inbound_orders'))}"), conn)
    except Exception:
        return df
    if inbound.empty:
        return df
    inbound = inbound.drop(columns=[c for c in ("source", "created_at") if c in inbound.columns])
    inbound = _coerce(inbound, "demand_orders")
    out = pd.concat([df[~df["order_id"].isin(inbound["order_id"])] if "order_id" in df else df, inbound],
                    ignore_index=True)
    return out


def date_bounds(entity: str) -> tuple:
    """(min_date, max_date) of the entity's date field: from the cache when fresh, else in SQL."""
    ent = ENTITIES[entity]
    with _lock:
        hit = _frames.get(entity)
    if hit is not None and time.time() - hit[0] < _ttl() and ent.date_field and ent.date_field in hit[1]:
        d = pd.to_datetime(hit[1][ent.date_field], errors="coerce").dropna()
        return (d.min().date(), d.max().date()) if not d.empty else (None, None)
    m = get_mapping(entity)
    if not m or not ent.date_field or ent.date_field not in (m.column_map or {}):
        return None, None
    col = f"CAST({q(m.column_map[ent.date_field])} AS DATE)"
    sql = f"SELECT MIN({col}), MAX({col}) FROM {q(m.table_name)}"
    if m.where_clause and not FORBIDDEN_SQL.search(m.where_clause):
        sql += f" WHERE ({m.where_clause})"
    with engine.connect() as conn:
        lo, hi = conn.execute(text(sql)).one()
    return lo, hi


def entity_row_count(entity: str) -> int:
    """Row count for a mapped canonical entity (plus inbound orders for demand_orders)."""
    with _lock:
        hit = _frames.get(entity)
    if hit is not None and time.time() - hit[0] < _ttl():
        return int(len(hit[1]))
    total = 0
    m = get_mapping(entity)
    if m:
        sql = f"SELECT COUNT(*) FROM {q(m.table_name)}"
        if m.where_clause and not FORBIDDEN_SQL.search(m.where_clause):
            sql += f" WHERE ({m.where_clause})"
        with engine.connect() as conn:
            total += int(conn.execute(text(sql)).scalar() or 0)
    if entity == "demand_orders":
        try:
            with engine.connect() as conn:
                total += int(conn.execute(text(f"SELECT COUNT(*) FROM {q(T('inbound_orders'))}")).scalar() or 0)
        except Exception:
            pass
    return total


def preview_entity(entity: str, n: int = 20) -> dict:
    df = load_entity(entity, limit=n)
    return {"columns": list(df.columns), "rows": df_records(df)}


def df_records(df: pd.DataFrame, limit: int | None = None) -> list[dict]:
    """JSON-safe records."""
    if df is None or df.empty:
        return []
    d = df.head(limit) if limit else df
    d = d.copy()
    for c in d.columns:
        if pd.api.types.is_datetime64_any_dtype(d[c]):
            d[c] = d[c].dt.strftime("%Y-%m-%dT%H:%M:%S").where(d[c].notna(), None)
    d = d.astype(object).where(pd.notna(d), None)
    return d.to_dict(orient="records")


def upsert_inbound_orders(rows: list[dict], source: str = "api") -> int:
    n = 0
    with SessionLocal() as s:
        for r in rows:
            due = pd.to_datetime(r["due_date"]).date()
            rel = pd.to_datetime(r["release_date"]).to_pydatetime() if r.get("release_date") else None
            obj = s.get(InboundOrder, str(r["order_id"])) or InboundOrder(order_id=str(r["order_id"]))
            obj.product_id = str(r["product_id"])
            obj.quantity = float(r["quantity"])
            obj.due_date = due
            obj.priority = r.get("priority")
            obj.plant_id = r.get("plant_id")
            obj.release_date = rel
            obj.customer_id = r.get("customer_id")
            obj.status = r.get("status") or "RELEASED"
            obj.source = source
            s.merge(obj)
            n += 1
        s.commit()
    invalidate("demand_orders")
    return n
