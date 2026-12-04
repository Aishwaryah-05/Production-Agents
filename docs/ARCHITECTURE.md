# Architecture

```
 React UI (Vite)  ──/api──▶  FastAPI
                               │
          ┌────────────────────┼──────────────────────────┐
          ▼                    ▼                          ▼
   Data layer            Engines (pure maths)        Agents (LangChain)
   canonical.py          planning.py                 base.py  ReAct loop → Domo AI
   mapper.py             monitoring.py               *_agent.py tools wrap the engines
   repository.py ◀────── oee.py                      offline() fallback without a token
          │
          ▼
   Neon PostgreSQL:  team tables (any shape)  +  pa_* app tables  +  pa_out_* published outputs
```

## Principles

1. **Numbers come from engines, words come from the LLM.** Engines are deterministic Python (pandas). The LLM only decides which tool to call and explains results, so answers cannot invent figures. Every agent also works without the LLM (offline mode).
2. **Canonical entities + mappings.** `load_entity("production_actuals", date_from, date_to)` returns a DataFrame with canonical column names whatever the source table looks like. Date filters are pushed down to SQL.
3. **Graceful degradation.** Each optional entity unlocks a feature; missing ones are reported in `capabilities` / `warnings`.
4. **Shared outputs.** Published plans and OEE are written to `pa_out_*` tables and exposed under `/api/integration/*`.

## Planning engine (`engines/planning.py`)

1. Open orders = mapped `demand_orders` filtered by open statuses + orders in `pa_inbound_orders`; already-produced quantity is netted when actuals carry an order id.
2. Horizon: start = today, or the earliest release date when all due dates are in the past (historic data). Length = latest due date + 14 days (max 180) unless set.
3. Stages per product: routing → (stations) → stage; matched to the `stage` of lines (`"Final Assembly"` = `FINAL_ASSEMBLY`). Stages without a line are reported and skipped.
4. Buckets: one per shift from the calendar (shift length − breaks) or default shifts. Capacity per bucket = minutes × efficiency.
5. Sequencing: priority → due date → release date. Each stage goes to the eligible line (same plant when known) that finishes it earliest; setup minutes are added; orders may split across shifts; next stage may overlap.
6. Material (ATP): stock at start (latest snapshot ≤ start, net of allocated/blocked/hold) + incoming PO quantities by date. An order starts only when every component is available without breaking earlier commitments. Gating materials are reported.
   `supply_mode=full` (auto for historic replays) counts every PO on its promised date; `outstanding` counts open quantity of open POs.
7. Labour: crew size × running minutes per line and shift, compared with `workforce_availability` when mapped.
8. Recommendations split lateness into material vs capacity causes.

## Monitoring engine

Window defaults to the last N days present in the data. Plan-vs-target KPIs with deltas vs the previous window, line × shift table, hourly profile of the last day, downtime pareto (events or actuals), telemetry health (model flag or z-score per machine), quality pass rate and defects, order progress (done % vs expected % from release → due), alerts with stable ids and acknowledgements.

## OEE engine

* Planned time: `planned_minutes` on actuals → shift calendar (length − breaks) → records × record_minutes.
* Availability = (planned − downtime) / planned.
* Performance = ideal minutes / run minutes, ideal from line capacity or product cycle time; otherwise target scaled to run time. Capped at 100% with a warning.
* Quality = good / total.
* All aggregates are sums of minutes and units, never averages of percentages.

## Agent loop

`agents/base.py` follows setup-guide §6.6: prompt with tool list → model returns `{"action": tool, "input": {...}}` or `{"action": "final"}` → tool runs → result added to scratchpad → max `AGENT_MAX_STEPS`. Tools per agent:

* Planning: `run_production_plan`, `get_latest_plan`, `get_order_schedule`, `list_open_orders`, `get_realistic_efficiency` (+ common)
* Monitoring: `get_monitoring_summary`, `get_alerts`, `get_order_progress`, `get_machine_health`, `compare_plan_vs_actual` (+ common)
* OEE: `get_oee_summary`, `get_oee_trend`, `get_loss_analysis` (+ common)
* Common: `get_data_catalog`, `get_schema`, `run_sql` (single read-only SELECT, 8 s timeout, 50 rows)

## Adding things

* **New field**: add it to the entity in `canonical.py`; use it in an engine with `if "field" in df`.
* **New entity**: add an `Entity(...)`; it appears in the Data hub automatically.
* **New tool**: write a `@tool` function in the agent file and add it to `TOOLS`.
* **New page**: add it under `frontend/src/pages`, a route in `App.jsx`, an API call in `api/client.js`.
