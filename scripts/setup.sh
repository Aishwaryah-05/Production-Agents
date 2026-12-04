#!/usr/bin/env bash
# One-time setup on macOS / Linux. Run from the project folder: bash scripts/setup.sh
set -e
cd "$(dirname "$0")/../backend"
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
[ -f .env ] || cp .env.example .env
cd ../frontend && npm install
echo "Edit backend/.env (DATABASE_URL from Neon, Domo token), then run: bash scripts/seed.sh"
