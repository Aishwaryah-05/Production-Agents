# Using this project in Google Antigravity

## 1. Open it

1. Unzip `production-agents.zip` somewhere simple, e.g. `C:\work\production-agents` (avoid OneDrive folders).
2. Antigravity → **Open Folder** → choose the `production-agents` folder (the one that contains `AGENTS.md`).
3. Antigravity reads `AGENTS.md` automatically, so its agent already knows the architecture and the rules (generic data layer, theme tokens, no hard-coded tables).

## 2. Let the Antigravity agent set it up (or do it yourself)

Paste this into the Agent panel:

> Read README.md and AGENTS.md. Run scripts/setup for my OS, create backend/.env from .env.example and ask me for the Neon DATABASE_URL and Domo token. Then run the seed script, start the backend and the frontend in two terminals, and open http://localhost:5173.

By hand, in the Antigravity terminal:

```bash
# Windows
scripts\setup.bat
notepad backend\.env          # paste Neon DATABASE_URL + Domo values
scripts\seed.bat
scripts\start-backend.bat     # terminal 1
scripts\start-frontend.bat    # terminal 2
```

```bash
# macOS / Linux
bash scripts/setup.sh && nano backend/.env && bash scripts/seed.sh
bash scripts/start-backend.sh      # terminal 1
bash scripts/start-frontend.sh     # terminal 2
```

Check: http://localhost:8000/api/health should say `"database": true`; http://localhost:5173 shows the Overview with three green dots.

## 3. Getting your Neon connection string

Neon console → your project → **Connect** → copy the string that starts with `postgresql://` (pooled is fine) → `DATABASE_URL=` in `backend/.env`. Everyone in the team can use the same database: this app only creates tables prefixed `pa_`.

## 4. Useful prompts for the Antigravity agent

* "Another team created table `wf_shift_headcount` in Neon. Map it to the `workforce_availability` entity using the Data hub API, then re-run the plan."
* "Add a field `changeover_family` to the `products` entity and use it in planning.py to group orders of the same family on a line."
* "Add an alert to monitoring.py when a machine's vibration exceeds a threshold from Settings."
* "Write a pytest for the OEE engine using a small in-memory DataFrame."
* "Build the frontend and serve it from FastAPI on port 8000."

## 5. When real data arrives

You do not change code. Open **Data hub**, pick the entity, choose the team's table, click **Match columns**, check the dropdowns and **Save mapping**. The "What the agent sees" preview shows exactly what the agents will read.
