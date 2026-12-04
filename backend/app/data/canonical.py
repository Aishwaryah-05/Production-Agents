"""
Canonical data model.

The agents NEVER read a team's table directly. They ask for a canonical entity
(e.g. "demand_orders") and the repository translates it using the saved mapping
(table + column names). That is what makes the agents generic: when another team
gives you a new table, you only change the mapping (in the UI or via API), not code.

Each field: name, type, required flag, description, synonyms used by the auto-mapper.
Types: str | num | date | datetime | bool
"""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Field:
    name: str
    type: str = "str"
    required: bool = False
    description: str = ""
    synonyms: tuple[str, ...] = ()


@dataclass(frozen=True)
class Entity:
    name: str
    label: str
    description: str
    used_by: tuple[str, ...]            # agents: planning | monitoring | oee
    required_for: tuple[str, ...]       # agents that cannot run without it
    fields: tuple[Field, ...] = field(default_factory=tuple)
    date_field: str | None = None        # used to push date filters down to SQL
    provider_hint: str = ""             # which team usually owns this data

    @property
    def required_fields(self) -> list[str]:
        return [f.name for f in self.fields if f.required]

    def field(self, name: str) -> Field | None:
        return next((f for f in self.fields if f.name == name), None)


F = Field

ENTITIES: dict[str, Entity] = {}


def _e(entity: Entity) -> None:
    ENTITIES[entity.name] = entity


# ----------------------------------------------------------------------------- planning inputs
_e(Entity(
    "demand_orders", "Demand / Production Orders",
    "What must be produced: production orders, customer orders or POs released by supply chain.",
    used_by=("planning", "monitoring"), required_for=("planning",), date_field="due_date",
    provider_hint="Supply chain / order management",
    fields=(
        F("order_id", "str", True, "Unique order number", ("production_order_id", "po_id", "po_number", "order_no", "order_number", "work_order", "wo_id", "customer_order_id", "id")),
        F("product_id", "str", True, "Item / SKU to produce", ("sku", "item_id", "material", "item", "product_code", "part_number", "fg_code")),
        F("quantity", "num", True, "Quantity to produce", ("order_qty", "qty", "planned_qty", "order_quantity", "demand_qty", "required_qty")),
        F("due_date", "date", True, "Date the order must be finished", ("due", "need_by", "needed_by", "required_by", "need_date", "required_date", "deadline", "requested_delivery_date", "delivery_date", "promised_date", "planned_finish")),
        F("priority", "str", False, "HIGH/MEDIUM/LOW or a number (1 = highest)", ("prio", "order_priority", "rank", "urgency", "importance")),
        F("plant_id", "str", False, "Plant / site that must produce it", ("plant", "site", "site_id", "factory", "location_id")),
        F("release_date", "datetime", False, "Earliest start (material ready / released)", ("planned_start", "start_date", "earliest_start", "release_ts", "order_date")),
        F("status", "str", False, "Order status (only open statuses are planned)", ("order_status", "state", "po_status")),
        F("customer_id", "str", False, "Customer reference", ("customer", "customer_code")),
    ),
))

_e(Entity(
    "products", "Products / Items", "Product master with standard cycle time and cost.",
    used_by=("planning", "oee"), required_for=(), provider_hint="Engineering / master data",
    fields=(
        F("product_id", "str", True, "Product / SKU", ("sku", "item_id", "product_code")),
        F("product_name", "str", False, "Description", ("name", "description", "item_name")),
        F("product_family", "str", False, "Family / group", ("family", "category", "product_group")),
        F("cycle_time_sec", "num", False, "Standard (ideal) cycle time per unit in seconds", ("standard_cycle_sec", "cycle_sec", "ideal_cycle_time", "std_cycle_time", "cycle_time")),
        F("unit_cost", "num", False, "Standard unit cost", ("standard_unit_cost_inr", "unit_cost_inr", "std_cost", "cost")),
    ),
))

_e(Entity(
    "lines", "Production Lines / Work Centres", "Resources that can be scheduled, with rated capacity.",
    used_by=("planning", "monitoring", "oee"), required_for=("planning",), provider_hint="Engineering / master data",
    fields=(
        F("line_id", "str", True, "Line / work-centre id", ("line", "work_center", "workcenter", "resource_id", "resource")),
        F("plant_id", "str", False, "Plant / site", ("plant", "site", "site_id")),
        F("stage", "str", False, "Process stage this line performs (matches routing stage)", ("area", "line_type", "process_area", "department", "operation_type")),
        F("capacity_per_hour", "num", False, "Rated / ideal output per hour", ("nominal_capacity_per_hour", "capacity", "rate_per_hour", "uph", "units_per_hour", "ideal_rate")),
        F("crew_size", "num", False, "Operators needed to run the line", ("headcount", "operators", "manpower", "crew")),
        F("line_name", "str", False, "Display name", ("name", "description")),
    ),
))

_e(Entity(
    "routing", "Routing / Operations", "Sequence of operations per product (stage, cycle time, setup).",
    used_by=("planning",), required_for=(), provider_hint="Engineering",
    fields=(
        F("product_id", "str", True, "Product", ("sku", "item_id")),
        F("operation_seq", "num", False, "Operation sequence", ("seq", "sequence", "op_seq", "step")),
        F("station_id", "str", False, "Station / operation id", ("station", "operation_id", "workstation")),
        F("stage", "str", False, "Process stage (SMT, ASSEMBLY...). If empty it is looked up from stations.", ("process_area", "area", "line_type", "work_center_type")),
        F("cycle_time_sec", "num", False, "Cycle time of the operation (sec/unit)", ("standard_cycle_sec", "cycle_sec", "run_time_sec")),
        F("setup_min", "num", False, "Setup / changeover minutes", ("setup_time_min", "setup", "changeover_min")),
    ),
))

_e(Entity(
    "stations", "Stations", "Station master used to resolve routing stage.",
    used_by=("planning",), required_for=(), provider_hint="Engineering",
    fields=(
        F("station_id", "str", True, "Station id", ("station", "workstation")),
        F("stage", "str", False, "Process area / stage", ("process_area", "area", "line_type")),
        F("station_name", "str", False, "Name", ("name",)),
    ),
))

_e(Entity(
    "bom", "Bill of Materials", "Components needed per unit of product.",
    used_by=("planning",), required_for=(), provider_hint="Engineering / inventory",
    fields=(
        F("product_id", "str", True, "Parent product", ("parent", "parent_item", "sku", "fg_code")),
        F("material_id", "str", True, "Component", ("component", "component_id", "part_id", "child_item")),
        F("qty_per", "num", True, "Quantity per parent unit", ("component_qty", "quantity_per", "qty", "usage")),
        F("scrap_factor", "num", False, "Scrap allowance (0.02 = 2%)", ("scrap", "scrap_pct", "yield_loss")),
    ),
))

_e(Entity(
    "inventory", "Inventory On Hand", "Stock snapshot of components (from inventory team).",
    used_by=("planning",), required_for=(), date_field="snapshot_date", provider_hint="Inventory team",
    fields=(
        F("material_id", "str", True, "Material / component", ("item_id", "part_id", "sku", "component")),
        F("on_hand_qty", "num", True, "Physical on-hand qty", ("on_hand", "qty_on_hand", "stock_qty", "quantity", "available_qty")),
        F("allocated_qty", "num", False, "Already allocated", ("allocated", "reserved_qty", "committed_qty")),
        F("blocked_qty", "num", False, "Blocked qty", ("blocked",)),
        F("hold_qty", "num", False, "Quality hold qty", ("quality_hold_qty", "qc_hold_qty", "on_hold")),
        F("plant_id", "str", False, "Plant", ("plant", "site")),
        F("snapshot_date", "date", False, "Snapshot date (latest is used)", ("date", "as_of_date", "stock_date")),
    ),
))

_e(Entity(
    "material_supply", "Incoming Material (Purchase Orders)", "Open purchase orders / ASNs from supply chain.",
    used_by=("planning",), required_for=(), date_field="expected_date", provider_hint="Supply chain / procurement",
    fields=(
        F("material_id", "str", True, "Material", ("item_id", "part_id", "component")),
        F("quantity", "num", True, "Ordered quantity", ("ordered_qty", "po_qty", "qty")),
        F("expected_date", "date", True, "Expected arrival date", ("promised_date", "eta", "delivery_date", "due_date")),
        F("received_qty", "num", False, "Already received", ("receipt_qty", "delivered_qty")),
        F("plant_id", "str", False, "Destination plant", ("plant", "site")),
        F("status", "str", False, "PO status", ("po_status", "state")),
        F("po_id", "str", False, "PO number", ("po_number", "purchase_order")),
    ),
))

_e(Entity(
    "shift_calendar", "Shift Calendar", "Working shifts per day. If missing, default shifts from Settings are used.",
    used_by=("planning", "oee"), required_for=(), date_field="date", provider_hint="Workforce / HR",
    fields=(
        F("date", "date", True, "Calendar date", ("calendar_date", "work_date", "day")),
        F("shift_id", "str", True, "Shift code", ("shift", "shift_code", "shift_name")),
        F("shift_start", "datetime", False, "Shift start timestamp", ("start", "start_ts", "start_time")),
        F("shift_end", "datetime", False, "Shift end timestamp", ("end", "end_ts", "end_time")),
        F("planned_minutes", "num", False, "Planned minutes in shift", ("shift_minutes", "available_minutes", "planned_time_min")),
        F("break_minutes", "num", False, "Planned break minutes", ("breaks", "break_min")),
        F("is_working_day", "bool", False, "Working flag", ("working", "is_working", "working_day")),
    ),
))

_e(Entity(
    "workforce_availability", "Workforce Availability", "Available headcount per shift (from workforce team).",
    used_by=("planning",), required_for=(), date_field="date", provider_hint="Predictive workforce team",
    fields=(
        F("date", "date", True, "Date", ("work_date", "calendar_date")),
        F("shift_id", "str", True, "Shift", ("shift",)),
        F("available_headcount", "num", True, "People available", ("headcount", "available", "present_count")),
        F("plant_id", "str", False, "Plant", ("plant", "site")),
        F("line_id", "str", False, "Line (optional)", ("line",)),
    ),
))

_e(Entity(
    "maintenance_windows", "Maintenance Windows", "Planned maintenance windows that reduce line capacity.",
    used_by=("planning",), required_for=(), date_field="start_ts", provider_hint="Predictive maintenance team",
    fields=(
        F("line_id", "str", True, "Line / work-centre id", ("line", "work_center", "workcenter", "resource_id", "resource")),
        F("start_ts", "datetime", True, "Window start timestamp", ("start", "start_time", "begin_ts", "from_ts", "planned_start")),
        F("end_ts", "datetime", True, "Window end timestamp", ("end", "end_time", "finish_ts", "to_ts", "planned_end")),
        F("machine_id", "str", False, "Machine", ("machine", "equipment_id", "asset_id")),
        F("reason", "str", False, "Maintenance reason", ("reason_code", "description", "type", "maintenance_type")),
        F("status", "str", False, "Window status", ("state", "window_status", "closure_status")),
    ),
))

# ----------------------------------------------------------------------------- execution / monitoring inputs
_e(Entity(
    "production_actuals", "Production Actuals", "Output reported from the shop floor (MES), any granularity (hour/shift/day).",
    used_by=("monitoring", "oee"), required_for=("monitoring", "oee"), date_field="date", provider_hint="MES / shop floor",
    fields=(
        F("date", "date", True, "Production date", ("event_date", "prod_date", "production_date", "work_date")),
        F("line_id", "str", True, "Line", ("line", "work_center", "resource_id")),
        F("actual_qty", "num", True, "Total units produced", ("actual", "produced", "produced_qty", "output", "output_qty", "total_count", "qty_produced", "units_produced")),
        F("timestamp", "datetime", False, "Record timestamp", ("event_ts", "ts", "datetime", "time")),
        F("shift_id", "str", False, "Shift", ("shift",)),
        F("plant_id", "str", False, "Plant", ("plant", "site")),
        F("product_id", "str", False, "Product", ("sku", "item_id")),
        F("order_id", "str", False, "Production order", ("production_order_id", "work_order", "po_id")),
        F("target_qty", "num", False, "Planned / target units", ("target", "planned_qty", "plan_qty")),
        F("good_qty", "num", False, "Good units", ("good", "good_count", "ok_qty")),
        F("reject_qty", "num", False, "Rejected / scrap units", ("reject", "rejects", "scrap", "scrap_qty", "ng_qty", "defect_qty", "defects")),
        F("rework_qty", "num", False, "Rework units", ("rework",)),
        F("downtime_min", "num", False, "Downtime minutes in the record", ("downtime", "stop_minutes", "downtime_minutes")),
        F("downtime_reason", "str", False, "Main downtime reason", ("reason", "reason_code", "stop_reason")),
        F("planned_minutes", "num", False, "Planned production minutes of the record (if known)", ("planned_time_min", "available_minutes")),
    ),
))

_e(Entity(
    "downtime_events", "Downtime Events", "Individual stoppage events.",
    used_by=("monitoring", "oee"), required_for=(), date_field="start_ts", provider_hint="MES / maintenance",
    fields=(
        F("start_ts", "datetime", True, "Start timestamp", ("start", "start_time", "event_ts", "timestamp")),
        F("duration_min", "num", True, "Duration minutes", ("duration", "minutes", "downtime_min")),
        F("event_id", "str", False, "Event id", ("downtime_id", "id")),
        F("machine_id", "str", False, "Machine", ("machine", "equipment_id", "asset_id")),
        F("line_id", "str", False, "Line", ("line",)),
        F("plant_id", "str", False, "Plant", ("plant", "site")),
        F("reason", "str", False, "Reason code", ("reason_code", "cause", "downtime_reason")),
        F("status", "str", False, "Open / closed", ("closure_status", "state")),
        F("impact_units", "num", False, "Units lost", ("lost_units", "impact")),
    ),
))

_e(Entity(
    "machine_telemetry", "Machine Telemetry", "Sensor readings per machine (IoT).",
    used_by=("monitoring",), required_for=(), date_field="timestamp", provider_hint="IoT / predictive maintenance team",
    fields=(
        F("timestamp", "datetime", True, "Reading timestamp", ("ts", "event_ts", "time")),
        F("machine_id", "str", True, "Machine", ("machine", "equipment_id", "asset_id")),
        F("line_id", "str", False, "Line", ("line",)),
        F("temperature", "num", False, "Temperature", ("temperature_c", "temp")),
        F("vibration", "num", False, "Vibration", ("vibration_mm_s", "vib")),
        F("current", "num", False, "Motor current", ("motor_current_a", "amps")),
        F("pressure", "num", False, "Pressure", ("pressure_bar",)),
        F("state", "str", False, "RUNNING / IDLE / DOWN ...", ("machine_state", "status")),
        F("alarm_code", "str", False, "Active alarm", ("alarm",)),
        F("is_anomaly", "bool", False, "Anomaly flag from a model", ("anomaly", "anomaly_flag")),
    ),
))

_e(Entity(
    "machines", "Machines", "Machine master.",
    used_by=("monitoring", "oee"), required_for=(), provider_hint="Maintenance",
    fields=(
        F("machine_id", "str", True, "Machine id", ("machine", "equipment_id")),
        F("machine_name", "str", False, "Name", ("name",)),
        F("line_id", "str", False, "Line", ("line",)),
        F("criticality", "str", False, "A/B/C", ("class",)),
    ),
))

_e(Entity(
    "quality_inspections", "Quality Inspections", "Inspection results (from quality team).",
    used_by=("monitoring", "oee"), required_for=(), date_field="inspection_ts", provider_hint="Quality team",
    fields=(
        F("inspection_ts", "datetime", True, "Timestamp", ("timestamp", "ts", "inspection_date")),
        F("result", "str", True, "PASS / FAIL", ("outcome", "status")),
        F("line_id", "str", False, "Line", ("line",)),
        F("product_id", "str", False, "Product", ("sku",)),
        F("defect_code", "str", False, "Defect", ("defect",)),
        F("order_id", "str", False, "Production order", ("production_order_id",)),
    ),
))


AGENTS = {
    "planning": "Production Planning Agent",
    "monitoring": "Production Monitoring Agent",
    "oee": "OEE Performance Agent",
}


def entity_catalog() -> list[dict]:
    return [
        {
            "name": e.name, "label": e.label, "description": e.description,
            "used_by": list(e.used_by), "required_for": list(e.required_for),
            "provider_hint": e.provider_hint, "date_field": e.date_field,
            "fields": [f.__dict__ | {"synonyms": list(f.synonyms)} for f in e.fields],
        }
        for e in ENTITIES.values()
    ]
