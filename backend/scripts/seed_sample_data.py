"""
Load the sample CSVs into your database (Neon) and create the default entity mappings.

Run from backend/:
    python -m scripts.seed_sample_data                       # load the tables the agents use + mappings (fast)
    python -m scripts.seed_sample_data --all                 # load EVERY sample csv (other teams' data too)
    python -m scripts.seed_sample_data --only-mappings       # just (re)apply sample_mappings.json
    python -m scripts.seed_sample_data --tables fact_production_order dim_production_line
    python -m scripts.seed_sample_data --mappings my_team_mappings.json --only-mappings

Each CSV becomes a table with the same name as the file. Tables of other teams in the same
Neon database are never touched (we only replace tables whose names match the CSV files).
"""
import argparse
import json
import sys
import time
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.database import EntityMapping, SessionLocal, engine, init_db  # noqa: E402
from app.data.mapper import list_tables, table_columns  # noqa: E402

DEFAULT_DATA = ROOT.parent / "sample_data"
DEFAULT_MAPPINGS = Path(__file__).parent / "sample_mappings.json"


def load_csvs(folder: Path, only: list[str] | None) -> None:
    files = sorted(folder.glob("*.csv"))
    if only:
        files = [f for f in files if f.stem in only]
    for f in files:
        t0 = time.time()
        df = pd.read_csv(f)
        df.to_sql(f.stem, engine, if_exists="replace", index=False, chunksize=max(1, 30000 // max(len(df.columns), 1)),
                  method="multi")
        print(f"  loaded {f.stem:40s} {len(df):>7,} rows  ({time.time() - t0:.1f}s)")


def apply_mappings(path: Path) -> None:
    cfg = json.loads(path.read_text())
    tables = set(list_tables())
    with SessionLocal() as s:
        for entity, m in cfg.items():
            if entity.startswith("_"):
                continue
            if m["table_name"] not in tables:
                print(f"  skip {entity}: table {m['table_name']} not found")
                continue
            cols = {c["name"] for c in table_columns(m["table_name"])}
            cmap = {k: v for k, v in m["column_map"].items() if v in cols}
            s.merge(EntityMapping(entity=entity, table_name=m["table_name"], column_map=cmap,
                                  where_clause=m.get("where_clause"), enabled=True))
            print(f"  mapped {entity:22s} -> {m['table_name']} ({len(cmap)} fields)")
        s.commit()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=DEFAULT_DATA)
    ap.add_argument("--mappings", type=Path, default=DEFAULT_MAPPINGS)
    ap.add_argument("--only-mappings", action="store_true")
    ap.add_argument("--tables", nargs="*")
    ap.add_argument("--all", action="store_true", help="load every CSV, not only the ones used by the mappings")
    a = ap.parse_args()
    init_db()
    if not a.only_mappings:
        print(f"Loading CSVs from {a.data} ...")
        only = a.tables
        if not only and not a.all:
            cfg = json.loads(a.mappings.read_text())
            only = sorted({m["table_name"] for k, m in cfg.items() if not k.startswith("_")} | {"mart_daily_line_shift_kpi"})
        load_csvs(a.data, only)
    print(f"Applying mappings from {a.mappings} ...")
    apply_mappings(a.mappings)
    print("Done. Start the API and open the UI.")


if __name__ == "__main__":
    main()
