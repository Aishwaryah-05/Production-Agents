"""Load CSV / Excel / JSON files into a table in Neon so they can be mapped to an entity."""
import io
import re

import pandas as pd

from ..core.config import settings
from ..core.database import engine


def safe_table_name(name: str) -> str:
    base = re.sub(r"\.(csv|xlsx|xls|json)$", "", name.strip(), flags=re.I)
    base = re.sub(r"[^a-zA-Z0-9_]", "_", base).strip("_").lower() or "uploaded"
    if base[0].isdigit():
        base = "t_" + base
    if base.startswith(settings.table_prefix):
        base = "src_" + base
    return base[:60]


def read_file(filename: str, content: bytes) -> pd.DataFrame:
    fn = filename.lower()
    if fn.endswith((".xlsx", ".xls")):
        df = pd.read_excel(io.BytesIO(content))
    elif fn.endswith(".json"):
        df = pd.read_json(io.BytesIO(content))
    else:
        df = pd.read_csv(io.BytesIO(content), sep=None, engine="python")
    df.columns = [re.sub(r"[^a-zA-Z0-9_]", "_", str(c)).strip("_").lower() or f"col_{i}"
                  for i, c in enumerate(df.columns)]
    return df


def load_dataframe(df: pd.DataFrame, table: str, mode: str = "replace") -> int:
    if mode not in ("replace", "append"):
        raise ValueError("mode must be replace or append")
    df.to_sql(table, engine, if_exists=mode, index=False, chunksize=max(1, 30000 // max(len(df.columns), 1)), method="multi")
    return len(df)
