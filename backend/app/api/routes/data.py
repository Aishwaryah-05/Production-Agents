"""Data Hub: catalog of canonical entities, table discovery, auto-mapping, uploads."""
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import text

from ...core.database import EntityMapping, SessionLocal, engine
from ...data import ingest
from ...data.canonical import AGENTS, ENTITIES, entity_catalog
from ...data.mapper import list_tables, suggest_columns, suggest_tables, table_columns
from ...data.repository import FORBIDDEN_SQL, all_mappings, df_records, invalidate, preview_entity, q

router = APIRouter(prefix="/api/data", tags=["data"])


def readiness() -> dict:
    maps = all_mappings()
    out = {}
    for agent in AGENTS:
        req = [e.name for e in ENTITIES.values() if agent in e.required_for]
        opt = [e.name for e in ENTITIES.values() if agent in e.used_by and agent not in e.required_for]
        missing = [r for r in req if r not in maps]
        out[agent] = {"ready": not missing, "missing_required": missing,
                      "optional_mapped": [o for o in opt if o in maps], "optional_missing": [o for o in opt if o not in maps]}
    return out


@router.get("/entities")
def entities():
    maps = all_mappings()
    cat = entity_catalog()
    for e in cat:
        m = maps.get(e["name"])
        e["mapping"] = None if not m else {"table_name": m.table_name, "column_map": m.column_map,
                                           "where_clause": m.where_clause, "enabled": m.enabled,
                                           "updated_at": m.updated_at.isoformat() if m.updated_at else None}
        e["status"] = "mapped" if m else ("required" if e["required_for"] else "optional")
        if m:
            missing = [f["name"] for f in e["fields"] if f["required"] and not m.column_map.get(f["name"])]
            if missing:
                e["status"] = "incomplete"
                e["missing_fields"] = missing
    return {"entities": cat, "readiness": readiness()}


@router.get("/readiness")
def get_readiness():
    return readiness()


@router.get("/tables")
def tables():
    out = []
    with engine.connect() as conn:
        for t in list_tables():
            try:
                n = conn.execute(text(f"SELECT COUNT(*) FROM {q(t)}")).scalar()
            except Exception:  # noqa: BLE001
                n = None
            out.append({"name": t, "rows": n})
    return out


@router.get("/tables/{table}/columns")
def columns(table: str):
    if table not in list_tables():
        raise HTTPException(404, "Table not found")
    return table_columns(table)


@router.get("/tables/{table}/preview")
def preview_table(table: str, limit: int = 20):
    if table not in list_tables():
        raise HTTPException(404, "Table not found")
    import pandas as pd
    with engine.connect() as conn:
        df = pd.read_sql(text(f"SELECT * FROM {q(table)} LIMIT :n"), conn, params={"n": min(limit, 200)})
    return {"columns": list(df.columns), "rows": df_records(df)}


@router.get("/suggest/{entity}")
def suggest(entity: str, table: str | None = None):
    if entity not in ENTITIES:
        raise HTTPException(404, "Unknown entity")
    if table:
        cols = [c["name"] for c in table_columns(table)]
        m = suggest_columns(ENTITIES[entity], cols)
        return {"table": table, "mapping": {k: v["column"] for k, v in m.items()},
                "scores": {k: v["score"] for k, v in m.items()}, "columns": cols}
    return {"candidates": suggest_tables(entity)}


class MappingIn(BaseModel):
    table_name: str
    column_map: dict[str, str | None]
    where_clause: str | None = None
    enabled: bool = True


@router.put("/mappings/{entity}")
def save_mapping(entity: str, body: MappingIn):
    if entity not in ENTITIES:
        raise HTTPException(404, "Unknown entity")
    if body.table_name not in list_tables():
        raise HTTPException(400, f"Table '{body.table_name}' does not exist")
    cols = {c["name"] for c in table_columns(body.table_name)}
    ent = ENTITIES[entity]
    cmap = {k: v for k, v in body.column_map.items() if v and ent.field(k)}
    bad = [v for v in cmap.values() if v not in cols]
    if bad:
        raise HTTPException(400, f"Columns not in table: {bad}")
    missing = [f for f in ent.required_fields if f not in cmap]
    if missing:
        raise HTTPException(400, f"Required fields not mapped: {missing}")
    if body.where_clause and FORBIDDEN_SQL.search(body.where_clause):
        raise HTTPException(400, "where_clause may only contain a filter expression")
    with SessionLocal() as s:
        s.merge(EntityMapping(entity=entity, table_name=body.table_name, column_map=cmap,
                              where_clause=body.where_clause or None, enabled=body.enabled))
        s.commit()
    invalidate(entity)
    try:
        prev = preview_entity(entity, 5)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"Mapping saved but data could not be read: {e}") from e
    return {"ok": True, "preview": prev}


@router.delete("/mappings/{entity}")
def delete_mapping(entity: str):
    with SessionLocal() as s:
        m = s.get(EntityMapping, entity)
        if m:
            s.delete(m)
            s.commit()
    invalidate(entity)
    return {"ok": True}


@router.get("/entities/{entity}/preview")
def entity_preview(entity: str, limit: int = 20):
    if entity not in ENTITIES:
        raise HTTPException(404, "Unknown entity")
    try:
        return preview_entity(entity, min(limit, 200))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, str(e)) from e


@router.post("/upload")
async def upload(file: UploadFile = File(...), table_name: str = Form(""), mode: str = Form("replace"),
                 entity: str = Form("")):
    content = await file.read()
    try:
        df = ingest.read_file(file.filename or "upload.csv", content)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"Could not read file: {e}") from e
    table = ingest.safe_table_name(table_name or file.filename or "uploaded")
    n = ingest.load_dataframe(df, table, mode)
    invalidate()  # any mapped entity may read this table
    out = {"table": table, "rows": n, "columns": list(df.columns)}
    if entity and entity in ENTITIES:
        m = suggest_columns(ENTITIES[entity], list(df.columns))
        out["suggested_mapping"] = {k: v["column"] for k, v in m.items()}
    return out


@router.get("/mappings")
def mappings():
    return {k: {"table_name": v.table_name, "column_map": v.column_map, "where_clause": v.where_clause}
            for k, v in all_mappings().items()}
