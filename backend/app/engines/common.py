import datetime as dt
import math
import re

import pandas as pd


def norm_key(v) -> str:
    """'Final Assembly' -> 'FINAL_ASSEMBLY' so stages from different tables match."""
    if v is None or (isinstance(v, float) and math.isnan(v)) or v is pd.NA:
        return ""
    return re.sub(r"[^A-Z0-9]+", "_", str(v).upper()).strip("_")


def priority_rank(v, order: list[str]) -> float:
    if v is None or v is pd.NA or (isinstance(v, float) and math.isnan(v)):
        return len(order)
    try:
        return float(v)            # numeric priorities: 1 = highest
    except (TypeError, ValueError):
        pass
    k = norm_key(v)
    return order.index(k) if k in order else len(order)


def pct(n, d, digits=1):
    try:
        return round(100.0 * float(n) / float(d), digits) if d else None
    except (TypeError, ValueError):
        return None


def num(v, digits=2):
    try:
        f = float(v)
        return None if math.isnan(f) else round(f, digits)
    except (TypeError, ValueError):
        return None


def resolve_range(df: pd.DataFrame, col: str, date_from, date_to, default_days: int):
    """If no dates given, anchor on the latest date present in the data (works for historic samples)."""
    if date_from and date_to:
        return pd.Timestamp(date_from), pd.Timestamp(date_to)
    if df is None or df.empty or col not in df:
        end = pd.Timestamp(date_to or dt.date.today())
    else:
        end = pd.Timestamp(date_to) if date_to else df[col].max().normalize()
    start = pd.Timestamp(date_from) if date_from else end - pd.Timedelta(days=default_days - 1)
    return start, end


def records(df: pd.DataFrame, limit: int | None = None) -> list[dict]:
    from ..data.repository import df_records
    return df_records(df, limit)
