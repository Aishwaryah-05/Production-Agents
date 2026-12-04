# Production Intelligence Agents

Three AI agents for the shop floor, built to work with **any** data your teams give you:

| Agent | What it does | Needs at minimum |
|---|---|---|
| **Production Planning** | Turns open orders / POs into a finite-capacity schedule by line and shift. Checks material (BOM vs inventory + incoming POs) and starts an order only when components are available. Works out labour needs. Publishes the plan for other teams. | `demand_orders`, `lines` |
| **Production Monitoring** | Output vs target, yield, scrap, downtime pareto, machine health from telemetry, order progress, and alerts you can acknowledge. | `production_actuals` |
| **OEE Performance** | Availability × Performance × Quality from raw data (time-weighted), six big losses, loss waterfall, line × shift heatmap, MTBF / MTTR. | `production_actuals` |

Stack (as in the team setup guide): **React + Vite** UI (Montserrat, light/dark theme tokens) · **FastAPI** · **LangChain** ReAct loop · **Domo AI** text generation · **Neon PostgreSQL** via SQLAlchemy.

---

## Why it is generic

The agents never read a team's table directly. They ask for a **canonical entity** (e.g. `demand_orders`, `production_actuals`) and a **mapping** stored in Neon says which table and which columns hold it.

```
Supply chain table "scm_po"           canonical entity "demand_orders"        Planning engine
  PO Number   ─────────────────────▶   order_id
  SKU         ─────────────────────▶   product_id
  Qty         ─────────────────────▶   quantity              ──────▶  schedule, material check, labour
  Need By     ─────────────────────▶   due_date
```

* Change data source = change the mapping in **Data hub** (auto-suggested). No code changes.
* Optional data is optional: no BOM? material check is skipped. No calendar? default shifts from Settings. No telemetry? machine health is hidden. Each result lists the `capabilities` it used.
* 15 entities are defined in `backend/app/data/canonical.py`. Add a field there and every screen picks it up.

## Quick start

> Needs Python 3.11+, Node 20+, a Neon database, and (optionally) a Domo developer token.

1. **Install** – Windows: `scripts\setup.bat` · macOS/Linux: `bash scripts/setup.sh`
2. **Configure** – edit `backend/.env`:
   * `DATABASE_URL` = Neon connection string (Neon console → Connect). `postgresql://…?sslmode=require` is fine.
   * `DOMO_SUBDOMAIN`, `DOMO_TOKEN`, `DOMO_MODEL` for AI answers. Leave `LLM_PROVIDER=none` to start in offline mode.
3. **Load sample data** – `scripts\seed.bat` (or `bash scripts/seed.sh`). Loads the CSVs in `sample_data/` into Neon and applies `backend/scripts/sample_mappings.json`. Add `--all` to load every sample table.
4. **Run** – two terminals: `scripts\start-backend.bat` (API on :8000, docs at http://localhost:8000/docs) and `scripts\start-frontend.bat` (UI on http://localhost:5173).

Single-port option: `cd frontend && npm run build`, then the backend serves the UI at http://localhost:8000.

## Everyday flow

1. Supply chain, inventory, workforce, and maintenance write to Neon tables mapped in **Data hub**, or push orders/events via `POST /api/integration/demand-orders` and `POST /api/integration/events`.
2. **Planning → Run planning agent.** Watch the 9-step pipeline run live (`inputs` → `demand` → `rough_cut` → `materials` → `schedule` → `labour` → `exceptions` → `approval` → `feedback`), inspect any step's table/chart, and click **Approve and publish** to write `pa_out_*` tables.
3. **Auto-run (optional).** Enable `auto_run_on_input` in **Settings** so incoming integration events automatically start a debounced pipeline run (`auto:<source>`), stopping at human approval.
4. **Monitoring** follows execution against target and raises alerts.
5. **OEE** shows where capacity is lost. **Publish daily OEE** writes `pa_out_oee_daily`.
6. **Ask the agent** (top right) on any page for questions in plain English.

## Switching to real data later

1. Data hub → pick an entity → choose the team's table → **Match columns** → check → **Save mapping**.
2. Or edit `backend/scripts/sample_mappings.json` (copy it per team) and run `python -m scripts.seed_sample_data --only-mappings --mappings your_file.json`.
3. Tune rules (open statuses, efficiency, thresholds, OEE targets, loss keywords) in **Settings**.

See `docs/DATA_CONTRACT.md` for what to tell the other teams, and `docs/ARCHITECTURE.md` for how it works.

## Project layout

```
production-agents/
├── AGENTS.md                      rules for the Antigravity agent working on this repo
├── backend/
│   ├── app/
│   │   ├── main.py                FastAPI app (+ serves frontend/dist if built)
│   │   ├── core/                  config (.env), database + app tables (pa_*)
│   │   ├── data/                  canonical model, auto-mapper, repository, file ingest
│   │   ├── engines/               planning.py, monitoring.py, oee.py (deterministic maths)
│   │   ├── llm/domo_llm.py        Domo Text Generation as a LangChain LLM
│   │   ├── agents/                ReAct loop + tools for the 3 agents (offline fallback)
│   │   ├── services/              settings, plan storage / publishing
│   │   └── api/routes/            data, planning, monitoring, oee, chat, integration, system
│   ├── scripts/                   seed_sample_data.py, sample_mappings.json
│   ├── tests/                     pytest (no DB needed)
│   ├── requirements.txt
│   └── .env.example
├── frontend/
│   ├── src/pages/                 Overview, Planning, Monitoring, Oee, DataHub, Settings
│   ├── src/components/            AgentDrawer (chat), Gantt, DataTable, ui
│   └── src/styles/                theme.css (guide tokens), app.css
├── sample_data/                   the sample CSVs
├── db/neon_setup.sql              optional read-only role
├── docs/                          ARCHITECTURE, DATA_CONTRACT, ANTIGRAVITY_GUIDE
└── scripts/                       setup / seed / start (.bat and .sh)
```

## Troubleshooting

| Symptom | Fix |
|---|---|
| `409 Entity 'production_actuals' is not mapped` | Map it in Data hub (or run the seed). |
| UI shows "AI: offline mode" | Set `DOMO_SUBDOMAIN` + `DOMO_TOKEN`, `LLM_PROVIDER=domo`, restart backend. Settings → Test connection. |
| 403 from Domo | Token or model not enabled for Text Generation (see setup guide §13). |
| Agent returns raw text | Lower `LLM_TEMPERATURE`, or set `DOMO_USE_RESPONSE_FORMAT=true`. |
| Seeding is slow | Normal over the internet to Neon; default seed loads only the needed tables. |
| `ModuleNotFoundError: app` | Run uvicorn from `backend/`. |
| Plan says "historic data detected" | Order due dates are in the past, so the plan starts at the earliest release date. Set a start date to override. |
