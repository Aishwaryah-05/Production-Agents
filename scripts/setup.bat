@echo off
REM One-time setup on Windows. Run from the project folder: scripts\setup.bat
cd /d %~dp0\..\backend
python -m venv .venv || goto :err
call .venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt || goto :err
if not exist .env copy .env.example .env
echo.
echo Edit backend\.env (DATABASE_URL from Neon, Domo token), then run scripts\seed.bat
cd ..\frontend
call npm install || goto :err
echo Setup finished.
goto :eof
:err
echo Setup failed - see the message above.
exit /b 1
