@echo off
chcp 65001 > nul
rem 管理者として実行してください（右クリック→管理者として実行）
netsh advfirewall firewall delete rule name="QC Shipping System 5000" > nul 2>&1
netsh advfirewall firewall add rule name="QC Shipping System 5000" dir=in action=allow protocol=TCP localport=5000 profile=private,domain
echo ファイアウォールでポート5000（プライベート/ドメインネットワーク）を許可しました。
pause
