@echo off
chcp 65001 > nul
rem ============================================================
rem  PC起動時にサーバを自動起動する（Windows タスクスケジューラに登録）
rem  ※ 右クリック →「管理者として実行」してください
rem ============================================================
cd /d %~dp0
if not exist .venv\Scripts\pythonw.exe ( echo 先に setup.bat を実行してください。 & pause & exit /b 1 )
.venv\Scripts\python -m pip install -q -r requirements.txt
schtasks /Create /TN "QCShippingSystem" /TR "\"%~dp0.venv\Scripts\pythonw.exe\" \"%~dp0serve.py\"" /SC ONSTART /RU SYSTEM /RL HIGHEST /DELAY 0001:00 /F
if errorlevel 1 ( echo 登録に失敗しました。管理者として実行してください。 & pause & exit /b 1 )
schtasks /Run /TN "QCShippingSystem"
echo.
echo 自動起動を登録し、サーバを起動しました。
echo  - PC起動の約1分後に自動で起動します（ログイン不要）。
echo  - ログ: %~dp0logs\server.log
echo  - 停止: stop_server.bat ／ 解除: uninstall_autostart.bat
echo  ※ 自動起動中は run_server.bat を同時に起動しないでください（ポートが重複します）。
pause
