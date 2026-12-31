@echo off
cd /d "C:\Users\carls\.gemini\antigravity\scratch\nba-prop-model"
if not exist "cache\logs" mkdir "cache\logs"
echo ==== [%DATE% %TIME%] GreenCheckDailyRun START ==== >> "cache\logs\daily_auto.log"
"C:\Users\carls\AppData\Local\Python\pythoncore-3.15-64\python.exe" run_daily.py --mode all --nhl-max-credits 22 --cbb-odds-api >> "cache\logs\daily_auto.log" 2>&1
echo ==== [%DATE% %TIME%] EXIT=%ERRORLEVEL% ==== >> "cache\logs\daily_auto.log"
