-- OPTIONAL hardening for Neon (setup guide section 4.1).
-- Run in the Neon SQL editor as the project owner. The app works without this
-- (it then uses DATABASE_URL for everything and forces agent SQL into READ ONLY transactions).

-- 1. Read-only role used only by the agents' run_sql tool
CREATE ROLE agent_ro WITH LOGIN PASSWORD 'change_me_ro';
GRANT USAGE ON SCHEMA public TO agent_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO agent_ro;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO agent_ro;

-- 2. Put its connection string in backend/.env:
-- READONLY_DATABASE_URL=postgresql://agent_ro:change_me_ro@ep-xxxx.aws.neon.tech/neondb?sslmode=require

-- 3. Tables this app creates (all prefixed pa_):
--   pa_entity_mappings, pa_settings, pa_inbound_orders, pa_plan_runs, pa_alert_acks,
--   pa_conversations, pa_messages
-- Published outputs other teams can read:
--   pa_out_production_schedule, pa_out_order_plan, pa_out_material_requirements,
--   pa_out_material_shortages, pa_out_labour_requirements, pa_out_oee_daily
