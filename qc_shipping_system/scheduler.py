"""定期処理（5分ごとに確認）：1日1回の自動バックアップ・納期アラートメール。"""
import logging
import threading
import time
from datetime import date, datetime, timedelta

import backup
import config
import notifier
from database import connect, kv_get, kv_set, now

log = logging.getLogger("qc.scheduler")
_started = False


def start():
    global _started
    if _started:
        return
    _started = True
    threading.Thread(target=_loop, daemon=True, name="qc-scheduler").start()
    log.info("定期処理を開始しました。")


def _loop():
    while True:
        try:
            run_jobs()
        except Exception:  # noqa: BLE001
            log.exception("定期処理でエラーが発生しました")
        time.sleep(300)


def due_cases(con):
    limit = (date.today() + timedelta(days=config.ALERT_DAYS)).isoformat()
    return con.execute("SELECT * FROM cases WHERE deleted_at='' AND status<>'出荷承認' AND due_date<>'' AND due_date<=? "
                       "ORDER BY due_date", (limit,)).fetchall()


def run_jobs():
    con = connect()
    try:
        today, hour = date.today().isoformat(), datetime.now().hour
        if config.BACKUP_ENABLED and kv_get(con, "backup_date") != today and hour >= config.BACKUP_HOUR:
            path = backup.run_backup()
            kv_set(con, "backup_date", today)
            con.execute("INSERT INTO activity(ts,user,message) VALUES(?,?,?)", (now(), "システム", "自動バックアップを作成しました。"))
            con.commit()
            log.info("自動バックアップ: %s", path)
        if config.ALERT_MAIL and kv_get(con, "alert_date") != today and hour >= config.ALERT_HOUR:
            n = 0
            for c in due_cases(con):
                notifier.notify(con, c, "納期アラート", "システム（自動）", auto=True)
                n += 1
            kv_set(con, "alert_date", today)
            con.commit()
            log.info("納期アラート: %d件", n)
    finally:
        con.close()
