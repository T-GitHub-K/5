"""バックアップからの復元（サーバを停止してから実行すること）

  python restore_backup.py                 … バックアップ一覧を表示
  python restore_backup.py 20261218_020000 … 指定したバックアップに戻す
"""
import os
import shutil
import sys
from datetime import datetime

import backup
import config

if __name__ == "__main__":
    items = backup.list_backups()
    if len(sys.argv) < 2:
        print(f"バックアップ保存先: {config.BACKUP_DIR}")
        for b in items:
            print(f"  {b['name']}  ({b['ts']}, {b['size'] / 1024:.0f}KB)")
        sys.exit("復元するには: python restore_backup.py <名前>")
    b = next((x for x in items if x["name"] == sys.argv[1]), None)
    if not b:
        sys.exit("指定したバックアップが見つかりません。")
    if input(f"{b['ts']} の状態に戻します。現在のデータは instance_before_restore_* に退避します。"
             "サーバは停止しましたか？ (yes/no): ").strip() != "yes":
        sys.exit("中止しました。")
    keep = config.DATA_DIR.rstrip("\\/") + "_before_restore_" + datetime.now().strftime("%Y%m%d_%H%M%S")
    shutil.copytree(config.DATA_DIR, keep)
    shutil.copy2(os.path.join(b["path"], "qc_system.db"), config.DB_PATH)
    if os.path.isdir(os.path.join(b["path"], "uploads")):
        shutil.rmtree(config.UPLOAD_DIR, ignore_errors=True)
        shutil.copytree(os.path.join(b["path"], "uploads"), config.UPLOAD_DIR)
    import logo

    logo.delete()
    for ext in logo.TYPES:
        p = os.path.join(b["path"], "logo" + ext)
        if os.path.isfile(p):
            shutil.copy2(p, config.DATA_DIR)
    print(f"復元しました。（復元前のデータ: {keep}）")
