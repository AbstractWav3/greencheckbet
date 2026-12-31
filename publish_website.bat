@echo off
title Publish GreenCheck Website
cd /d "%~dp0"
echo === Syncing latest dashboards (zero secrets) ===
"C:\Users\carls\AppData\Local\Python\pythoncore-3.15-64\python.exe" sync_website.py
if errorlevel 1 (
  echo.
  echo Sync failed. Press any key to close.
  pause >nul
  exit /b 1
)
echo.
echo === Deploying to Vercel ===
cd /d "%~dp0website"
call npx --yes vercel link --project greencheck-sports --yes
call npx --yes vercel deploy --prod --yes
echo.
pause
