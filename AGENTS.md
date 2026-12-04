# Project rules for AI coding agents (Antigravity, Claude Code, Cursor)

## What this is
Three manufacturing agents (Production Planning, Production Monitoring, OEE Performance) with a FastAPI + LangChain backend, Domo AI as LLM, Neon PostgreSQL, and a React + Vite UI. Read `README.md` and `docs/ARCHITECTURE.md` first.

## Golden rules
1. **Never hard-code a team's table or column name in engines, agents or UI.** Read data only through `app.data.repository.load_entity(<entity>)`, which returns canonical column names. Sources are configured as mappings (Data hub / `pa_entity_mappings`).
2. **Every optional input must be optional.** Check `if "field" in df` / `df.empty` and add a warning or capability flag instead of failing.
3. **Numbers come from engines (`app/engines/*`), never from the LLM.** Agent tools return compact JSON from engines; the LLM explains it.
4. The agent SQL tool is read-only (`run_sql`): one SELECT, read-only transaction, 8 s timeout. Keep it that way.
5. App tables are prefixed with `TABLE_PREFIX` (default `pa_`); outputs for other teams are `pa_out_*`. Do not create unprefixed tables.
6. Secrets live only in `backend/.env`. Never put the Domo token in frontend code.

## Backend conventions
* Python 3.11+, FastAPI routers in `app/api/routes/`, one router per area, prefix `/api/<area>`.
* New canonical field/entity: edit `app/data/canonical.py` (add synonyms for the auto-mapper).
* New business rule threshold: add a default in `app/services/settings_service.py` so it is editable in the UI.
* Tests: `cd backend && pytest -q` (no database needed for unit tests).
* Run: `cd backend && uvicorn app.main:app --reload --port 8000`. API docs at `/docs`.

## Frontend conventions
* React 18 + Vite, Recharts, lucide-react. API calls only via `src/api/client.js`.
* Use CSS tokens from `src/styles/theme.css` (setup guide section 9). **No hard-coded hex colours in components**; charts read tokens through `useChartColors()`. Montserrat everywhere. Light is default; dark via `:root[data-theme="dark"]`.
* Copy: sentence case, plain verbs, no all-caps labels.
* Run: `cd frontend && npm run dev` (proxies `/api` to :8000).

## Data flow with other teams
Inbound: mapped Neon tables or `POST /api/integration/demand-orders`. Outbound: `pa_out_*` tables and `/api/integration/*`. See `docs/DATA_CONTRACT.md`.
