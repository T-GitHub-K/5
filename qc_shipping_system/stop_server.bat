@echo off
chcp 65001 > nul
rem 自動起動中のサーバを停止する（管理者として実行）
schtasks /End /TN "QCShippingSystem"
echo サーバを停止しました。再開するには: schtasks /Run /TN "QCShippingSystem"（またはPCを再起動）
pause
