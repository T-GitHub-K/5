"""バックアップ（サーバ稼働中でも安全な SQLite オンラインバックアップ＋添付ファイルのコピー）。"""
import os
import shutil
import sqlite3
from datetime import datetime

import config


def run_backup() -> str:
    os.makedirs(config.BACKUP_DIR, exist_ok=True)
    dest = os.path.join(config.BACKUP_DIR, datetime.now().strftime("%Y%m%d_%H%M%S"))
    os.makedirs(dest, exist_ok=True)
    src = sqlite3.connect(config.DB_PATH, timeout=30)
    dst = sqlite3.connect(os.path.join(dest, "qc_system.db"))
    with dst:
        src.backup(dst)
    dst.close()
    src.close()
    if os.path.isdir(config.UPLOAD_DIR):
        shutil.copytree(config.UPLOAD_DIR, os.path.join(dest, "uploads"), dirs_exist_ok=True)
    import logo

    if logo.path():
        shutil.copy2(logo.path(), dest)
    prune()
    return dest


def list_backups() -> list[dict]:
    if not os.path.isdir(config.BACKUP_DIR):
        return []
    out = []
    for name in sorted(os.listdir(config.BACKUP_DIR), reverse=True):
        path = os.path.join(config.BACKUP_DIR, name)
        db = os.path.join(path, "qc_system.db")
        if os.path.isfile(db):
            size = sum(os.path.getsize(os.path.join(r, f)) for r, _, fs in os.walk(path) for f in fs)
            out.append({"name": name, "path": path, "size": size,
                        "ts": datetime.strptime(name, "%Y%m%d_%H%M%S").strftime("%Y-%m-%d %H:%M:%S")
                        if len(name) == 15 else name})
    return out


def prune():
    for b in list_backups()[config.BACKUP_KEEP:]:
        shutil.rmtree(b["path"], ignore_errors=True)
