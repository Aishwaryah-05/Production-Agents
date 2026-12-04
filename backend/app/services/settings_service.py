"""Business settings (thresholds, defaults) stored in the DB and editable from the UI."""
import copy
import time

from ..core.database import AppSetting, SessionLocal

DEFAULTS: dict = {
    "planning": {
        "open_statuses": ["RELEASED", "OPEN", "NEW", "PLANNED", "IN_PROGRESS", "CONFIRMED", "CREATED"],
        "priority_order": ["CRITICAL", "URGENT", "HIGH", "MEDIUM", "NORMAL", "LOW"],
        "efficiency_pct": 85,              # share of rated capacity you can really plan
        "horizon_days": 0,                 # 0 = auto (covers latest due date + 14 days, max 180)
        "supply_mode": "auto",
        "material_constrained": True,      # delay orders until components are available (ATP)             # auto | outstanding | full  (full = replay historic POs)
        "stage_overlap": True,             # next stage may start after first bucket of previous stage
        "default_capacity_per_hour": 100,  # used if a line has no capacity and no cycle time is known
        "default_crew_size": 6,
        "include_in_transit_supply": True,
        "default_shifts": [                # used on dates not covered by the shift calendar
            {"shift_id": "A", "start": "06:00", "end": "14:00", "break_minutes": 30},
            {"shift_id": "B", "start": "14:00", "end": "22:00", "break_minutes": 30},
            {"shift_id": "C", "start": "22:00", "end": "06:00", "break_minutes": 30},
        ],
        "working_weekdays": [0, 1, 2, 3, 4, 5],  # Mon..Sat
        "efficiency_source": "fixed",      # fixed | oee
        "oee_lookback_days": 30,
        "input_max_age_hours": {
            "demand_orders": 48,
            "inventory": 48,
            "material_supply": 48,
            "production_actuals": 48,
            "workforce_availability": 48,
            "maintenance_windows": 48,
            "lines": 168,
            "products": 168,
            "routing": 168,
            "bom": 168,
            "shift_calendar": 168,
        },
        "auto_run_on_input": False,
        "auto_run_debounce_minutes": 5,
        "watch_interval_minutes": 0,
    },
    "monitoring": {
        "default_days": 7,
        "attainment_alert_pct": 90,
        "scrap_alert_pct": 3,
        "downtime_alert_min_per_shift": 60,
        "long_downtime_event_min": 45,
        "telemetry_zscore": 3.0,
        "order_behind_pct": 15,
    },
    "oee": {
        "default_days": 30,
        "world_class_pct": 85,
        "target_pct": 75,
        "low_pct": 60,
        "record_minutes": 60,               # length of one production_actuals record when no calendar
        "performance_basis": "auto",        # auto | target | ideal_rate
        "loss_categories": {
            "Equipment Failure": ["FAULT", "BREAKDOWN", "FAILURE", "EQUIPMENT", "ELECTRICAL", "MECHANICAL"],
            "Setup & Adjustment": ["CHANGEOVER", "SETUP", "ADJUST", "CALIBRAT"],
            "Idling & Minor Stops": ["MICRO", "JAM", "MINOR", "IDLE", "BLOCKED", "STARVED"],
            "Material / Planning": ["MATERIAL", "NO_ORDER", "PLANNING", "LABOUR", "LABOR", "MANPOWER"],
        },
    },
}


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict) and k != "loss_categories":
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


_SETTINGS_TTL_S = 30.0
_cache: tuple[float, dict] | None = None


def _stored() -> dict:
    """Stored overrides, cached briefly: engines read settings many times per request."""
    global _cache
    if _cache and time.time() - _cache[0] < _SETTINGS_TTL_S:
        return _cache[1]
    with SessionLocal() as s:
        stored = {r.key: r.value for r in s.query(AppSetting).all()}
    _cache = (time.time(), stored)
    return stored


def _invalidate() -> None:
    global _cache
    _cache = None


def get_settings(section: str | None = None) -> dict:
    stored = _stored()
    merged = {k: _merge(v, stored.get(k, {})) for k, v in DEFAULTS.items()}
    return merged[section] if section else merged


def update_settings(section: str, values: dict) -> dict:
    if section not in DEFAULTS:
        raise KeyError(section)
    with SessionLocal() as s:
        row = s.get(AppSetting, section)
        current = row.value if row else {}
        new = _merge(current, values)
        if row:
            row.value = new
        else:
            s.add(AppSetting(key=section, value=new))
        s.commit()
    _invalidate()
    return get_settings(section)


def reset_settings(section: str) -> dict:
    with SessionLocal() as s:
        row = s.get(AppSetting, section)
        if row:
            s.delete(row)
            s.commit()
    _invalidate()
    return get_settings(section)
