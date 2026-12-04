"""Unit tests that need no database:  cd backend && pytest -q"""
import datetime as dt

import pandas as pd

from app.data.canonical import ENTITIES
from app.data.mapper import suggest_columns
from app.engines.common import norm_key, priority_rank
from app.engines.planning import MaterialModel, build_buckets
from app.services.settings_service import DEFAULTS


def test_norm_key_matches_stage_names():
    assert norm_key("Final Assembly") == norm_key("FINAL_ASSEMBLY") == "FINAL_ASSEMBLY"


def test_priority_rank_text_and_numbers():
    order = ["HIGH", "MEDIUM", "LOW"]
    assert priority_rank("high", order) < priority_rank("Low", order)
    assert priority_rank(1, order) < priority_rank(2, order)


def test_auto_mapping_of_a_foreign_po_file():
    m = suggest_columns(ENTITIES["demand_orders"], ["PO Number", "SKU", "Qty", "Need By", "Urgency", "Site"])
    got = {k: v["column"] for k, v in m.items()}
    assert got["order_id"] == "PO Number" and got["quantity"] == "Qty" and got["due_date"] == "Need By"


def test_default_buckets_skip_sunday():
    cfg = DEFAULTS["planning"]
    b = build_buckets(dt.date(2026, 8, 2), 1, cfg, pd.DataFrame())  # 2026-08-02 is a Sunday
    assert b == []
    b = build_buckets(dt.date(2026, 8, 3), 1, cfg, pd.DataFrame())
    assert len(b) == 3 and all(x.minutes == 450 for x in b)


def test_material_model_waits_for_supply():
    bom = pd.DataFrame({"product_id": ["P"], "material_id": ["M"], "qty_per": [2.0], "scrap_factor": [0.0]})
    mm = MaterialModel(bom, use_plant=False)
    mm.initial["M"] = 100
    mm.events["M"].append((dt.date(2026, 1, 10), 200.0))
    d0 = dt.date(2026, 1, 1)
    assert mm.ready_date(None, "P", 50, d0) == d0                     # needs 100, have 100
    mm.commit(None, "P", 50, d0, "O1")
    assert mm.ready_date(None, "P", 50, d0) == dt.date(2026, 1, 10)  # must wait for the PO
    assert mm.gating(None, "P", 50, d0) == ["M"]
