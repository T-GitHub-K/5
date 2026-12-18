@echo off
chcp 65001 > nul
cd /d %~dp0
echo [1/3] 仮想環境(.venv)を作成しています...
if not exist .venv python -m venv .venv
echo [2/3] 必要なモジュールをインストールしています...
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
echo [3/3] データベースを初期化しています...
python init_db.py
if not exist .env copy .env.example .env > nul
echo.
echo セットアップ完了。run.bat で起動してください。
pause
