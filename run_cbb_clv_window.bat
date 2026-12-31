@echo off
cd /d "C:\Users\carls\.gemini\antigravity\scratch\nba-prop-model"
if not exist "cache\logs" mkdir "cache\logs"
echo ==== [%DATE% %TIME%] GreenCheckCbbClvWindow START ==== >> "cache\logs\cbb_clv_window.log"
"C:\Users\carls\AppData\Local\Python\pythoncore-3.15-64\python.exe" cbb_model.py --scope all --odds-api --no-log >> "cache\logs\cbb_clv_window.log" 2>&1
"C:\Users\carls\AppData\Local\Python\pythoncore-3.15-64\python.exe" cbb_model.py --capture-closing-window >> "cache\logs\cbb_clv_window.log" 2>&1
"C:\Users\carls\AppData\Local\Python\pythoncore-3.15-64\python.exe" cbb_model.py --audit-markets >> "cache\logs\cbb_clv_window.log" 2>&1
echo ==== [%DATE% %TIME%] EXIT=%ERRORLEVEL% ==== >> "cache\logs\cbb_clv_window.log"
