@echo off
chcp 65001 >nul
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (set PY=py) else (set PY=python)
if not exist .venv %PY% -m venv .venv
call .venv\Scripts\activate
pip install -q -r requirements.txt
echo Mo trinh duyet tai http://127.0.0.1:8013
python app.py
pause
