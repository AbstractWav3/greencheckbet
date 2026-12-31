@echo off
cd /d "C:\Users\carls\.gemini\antigravity\scratch\nba-prop-model"
"C:\Users\carls\AppData\Local\Python\pythoncore-3.15-64\python.exe" run_daily.py --mode all --nhl-max-credits 22 --cbb-odds-api
pause
