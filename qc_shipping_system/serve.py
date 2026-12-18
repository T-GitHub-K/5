"""社内LAN公開用サーバ（waitress）

  python serve.py            … 0.0.0.0:5000 で待ち受け（他PCからアクセス可能）
  python serve.py --port 8080

※ Flask の開発サーバ（app.py / F5）は社内公開に使わないこと。
"""
import argparse
import socket

from waitress import serve

import config
from app import app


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
    print("品質管理出荷チェックシステム（社内公開モード）")
    print(f"  このPC     : http://127.0.0.1:{a.port}")
    for ip in local_ips():
        print(f"  他のPCから : http://{ip}:{a.port}")
    print("  停止するには Ctrl+C")
    serve(app, host=a.host, port=a.port, threads=8)
