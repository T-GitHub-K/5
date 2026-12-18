@echo off
chcp 65001 > nul
cd /d %~dp0
if not exist .venv ( echo 先に setup.bat を実行してください。 & pause & exit /b 1 )
call .venv\Scripts\activate.bat
start "" http://127.0.0.1:5000
python app.py
