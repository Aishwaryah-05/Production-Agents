# Data contract with the other teams

Share this with the teams whose output we use or who use ours. Column names do **not** have to match: we map any names in the Data hub. What matters is that the information exists.

## What we need from you (inbound)

| From team | Entity | Minimum information | Nice to have |
|---|---|---|---|
| Supply chain | `demand_orders` | order id, product, quantity, due date | priority, plant, release / earliest start date, status |
| Supply chain / procurement | `material_supply` | material, quantity, expected date | received qty, status, plant, PO number |
| Inventory | `inventory` | material, on-hand qty | allocated, blocked, quality hold, plant, snapshot date |
| Predictive workforce | `workforce_availability` | date, shift, available headcount | plant, line |
| Predictive maintenance | `maintenance_windows` | line id, start timestamp, end timestamp | machine, reason, status |
| Engineering / master data | `lines`, `products`, `routing`, `stations`, `bom` | line id; product id; BOM product–material–qty | line capacity per hour, stage, crew size; cycle times, setup minutes |
| MES / shop floor | `production_actuals` | date, line, units produced | shift, timestamp, product, order id, target, good, reject, downtime minutes + reason |
| Maintenance / IoT | `downtime_events`, `machine_telemetry`, `machines` | start + duration; timestamp + machine | reason, status; temperature, vibration, current, state, anomaly flag |
| Quality | `quality_inspections` | timestamp, result | line, product, defect code, order id |

**Three ways to give it to us**

1. Write it to a table or view in the shared Neon database (best). Tell us the name; we map it.
2. Send a CSV / Excel file; we upload it in the Data hub.
3. Orders only: call the API.

```http
POST /api/integration/demand-orders
Content-Type: application/json

{
  "source": "supply_chain",
  "orders": [
    {"order_id": "SC-PO-9001", "product_id": "SPH-A15-128", "quantity": 2500,
     "due_date": "2026-12-20", "priority": "HIGH", "plant_id": "IN-TN-01", "release_date": "2026-12-08"}
  ]
}
```

4. **Notify the planning pipeline when any team updates a Neon table**: call `POST /api/integration/events`. When `planning.auto_run_on_input` is enabled in Settings, events within `auto_run_debounce_minutes` collapse into one automatic pipeline run (`trigger = "auto:<source>"`) that stops at human approval.

```http
POST /api/integration/events
Content-Type: application/json
```

Examples per team:

```json
// Supply chain (after updating POs or incoming supply)
{"source": "supply_chain", "entity": "material_supply", "message": "Updated open PO ETAs"}

// Inventory (after writing a new stock snapshot)
{"source": "inventory", "entity": "inventory", "message": "Daily stock snapshot loaded"}

// Predictive workforce (after updating shift headcount)
{"source": "workforce", "entity": "workforce_availability", "message": "Shift B headcount revised"}

// Predictive maintenance (after scheduling a planned outage)
{"source": "maintenance", "entity": "maintenance_windows", "message": "SMT-L1 PM window added"}
```

## What we give you (outbound)

Updated when a plan is **published** (Planning page) or daily OEE is **published** (OEE page).

| Table in Neon | API | For |
|---|---|---|
| `pa_out_production_schedule` | `GET /api/integration/plan/schedule` | everyone: what runs where and when |
| `pa_out_order_plan` | (same) | supply chain / customer service: planned finish per order |
| `pa_out_material_requirements`, `pa_out_material_shortages` | `GET /api/integration/plan/material-requirements` | inventory, procurement |
| `pa_out_labour_requirements` | `GET /api/integration/plan/labour` | predictive workforce |
| `pa_out_oee_daily` | `GET /api/integration/oee/daily` | maintenance, executive dashboards |
| – | `GET /api/integration/monitoring/alerts` | anyone who needs live alerts |

`GET /api/integration/contract` returns this contract as JSON.
