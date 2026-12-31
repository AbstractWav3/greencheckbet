@echo off
REM Register Windows Scheduled Tasks for automated GreenCheck pre-game CLV & inactive sweeps (0 Odds API credits!)
set PY=C:\Users\carls\AppData\Local\Python\pythoncore-3.15-64\python.exe
set ROOT=C:\Users\carls\.gemini\antigravity\scratch\nba-prop-model

schtasks /Create /F /SC DAILY /TN "GreenCheck_CLV_5PM" /ST 16:55 /TR "\"%PY%\" \"%ROOT%\pregame_lock_check.py\" --lock-window --notify"
schtasks /Create /F /SC DAILY /TN "GreenCheck_CLV_7PM" /ST 18:55 /TR "\"%PY%\" \"%ROOT%\pregame_lock_check.py\" --lock-window --notify"
schtasks /Create /F /SC DAILY /TN "GreenCheck_CLV_9PM" /ST 20:55 /TR "\"%PY%\" \"%ROOT%\pregame_lock_check.py\" --lock-window --notify"
schtasks /Create /F /SC DAILY /TN "GreenCheck_CLV_10PM" /ST 21:55 /TR "\"%PY%\" \"%ROOT%\pregame_lock_check.py\" --lock-window --notify"
echo Done! Scheduled 4 daily T-5min pre-game CLV & lock-window sweeps (4:55, 6:55, 8:55, 9:55 PM ET).
pause
