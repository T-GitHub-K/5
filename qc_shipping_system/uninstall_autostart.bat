@echo off
chcp 65001 > nul
rem 自動起動の登録を解除する（管理者として実行）
schtasks /End /TN "QCShippingSystem" > nul 2>&1
schtasks /Delete /TN "QCShippingSystem" /F
echo 自動起動を解除しました。
pause
