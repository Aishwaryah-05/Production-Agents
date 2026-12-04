"""Auto-mapping: suggest which table and which columns fit a canonical entity."""
import difflib
import re

from sqlalchemy import inspect

from ..core.config import settings
from ..core.database import engine
from .canonical import ENTITIES, Entity


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


def _score(field_name: str, synonyms: tuple[str, ...], column: str) -> float:
    c = norm(column)
    cands = [norm(field_name)] + [norm(s) for s in synonyms]
    if c in cands:
        return 1.0 if c == cands[0] else 0.95
    best = 0.0
    for cand in cands:
        if not cand:
            continue
        if len(cand) >= 4 and (c.startswith(cand) or c.endswith(cand) or cand in c):
            best = max(best, 0.8)
        best = max(best, difflib.SequenceMatcher(None, c, cand).ratio() * 0.85)
    return best


def suggest_columns(entity: Entity, columns: list[str], threshold: float = 0.72) -> dict[str, dict]:
    """Return {canonical_field: {"column": col, "score": s}} using a greedy best-match assignment."""
    pairs = []
    for f in entity.fields:
        for col in columns:
            s = _score(f.name, f.synonyms, col)
            if s >= threshold:
                pairs.append((s, f.required, f.name, col))
    pairs.sort(key=lambda p: (-p[0], not p[1]))
    used_f, used_c, out = set(), set(), {}
    for s, _, fname, col in pairs:
        if fname in used_f or col in used_c:
            continue
        out[fname] = {"column": col, "score": round(s, 2)}
        used_f.add(fname)
        used_c.add(col)
    return out


def list_tables(include_app_tables: bool = False) -> list[str]:
    insp = inspect(engine)
    names = insp.get_table_names() + insp.get_view_names()
    if not include_app_tables:
        names = [n for n in names if not n.startswith(settings.table_prefix)]
    return sorted(set(names))


def table_columns(table: str) -> list[dict]:
    insp = inspect(engine)
    return [{"name": c["name"], "type": str(c["type"])} for c in insp.get_columns(table)]


def suggest_tables(entity_name: str, top: int = 5) -> list[dict]:
    """Rank every table in the database by how well it fits the entity."""
    entity = ENTITIES[entity_name]
    ranked = []
    for t in list_tables():
        try:
            cols = [c["name"] for c in table_columns(t)]
        except Exception:
            continue
        m = suggest_columns(entity, cols)
        req = entity.required_fields
        req_hit = sum(1 for r in req if r in m)
        coverage = req_hit / len(req) if req else 0
        score = coverage * 0.7 + (sum(v["score"] for v in m.values()) / max(len(entity.fields), 1)) * 0.3
        name_bonus = 0.1 if any(tok in norm(t) for tok in norm(entity_name).split("_") if len(tok) > 3) else 0
        ranked.append({"table": t, "score": round(score + name_bonus, 3), "required_matched": req_hit,
                       "required_total": len(req), "mapping": {k: v["column"] for k, v in m.items()}})
    ranked.sort(key=lambda r: -r["score"])
    return ranked[:top]
