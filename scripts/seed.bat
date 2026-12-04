@echo off
REM Loads the sample CSVs into Neon and creates the default mappings.
cd /d %~dp0\..\backend
call .venv\Scripts\activate
python -m scripts.seed_sample_data %*
