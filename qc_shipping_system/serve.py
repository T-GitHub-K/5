"""社内LAN公開用サーバ（waitress）

  python serve.py            … 0.0.0.0:5000 で待ち受け（他PCからアクセス可能）
  python serve.py --port 8080

・定期処理（自動バックアップ・納期アラート）もこのサーバで動作する。
・ログは logs/server.log に出力（自動起動時は画面が無いため）。
※ Flask の開発サーバ（app.py / F5）は社内公開に使わないこと。
"""
import argparse
import logging
import os
import socket
from logging.handlers import RotatingFileHandler

import config


def setup_logging():
    os.makedirs(config.LOG_DIR, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    fh = RotatingFileHandler(os.path.join(config.LOG_DIR, "server.log"), maxBytes=2_000_000, backupCount=5,
                             encoding="utf-8")
    fh.setFormatter(fmt)
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(fh)
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    root.addHandler(sh)


def local_ips():
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    return sorted(ip for ip in ips if not ip.startswith("127."))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=config.PORT)
    a = p.parse_args()
    setup_logging()
    from waitress import serve

    import scheduler
    from app import app

    log = logging.getLogger("qc.server")
    log.info("品質管理出荷チェックシステム（社内公開モード）を起動します。")
    log.info("このPC     : http://127.0.0.1:%d", a.port)
    for ip in local_ips():
        log.info("他のPCから : http://%s:%d", ip, a.port)
    scheduler.start()
    serve(app, host=a.host, port=a.port, threads=8)
