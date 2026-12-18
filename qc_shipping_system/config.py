"""アプリケーション設定。

環境変数、またはプロジェクト直下の .env ファイルで上書きできる（.env.example 参照）。
"""
import os
import secrets

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

try:  # python-dotenv が入っていれば .env を読み込む
    from dotenv import load_dotenv

    load_dotenv(os.path.join(BASE_DIR, ".env"))
except ImportError:  # pragma: no cover
    pass

# データ保存先（SQLite DB・添付ファイル・秘密鍵）
DATA_DIR = os.environ.get("QC_DATA_DIR") or os.path.join(BASE_DIR, "instance")
os.makedirs(DATA_DIR, exist_ok=True)
DB_PATH = os.path.join(DATA_DIR, "qc_system.db")
UPLOAD_DIR = os.path.join(DATA_DIR, "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)
MAX_UPLOAD_MB = int(os.environ.get("QC_MAX_UPLOAD_MB", "20"))


def _load_secret() -> str:
    path = os.path.join(DATA_DIR, "secret_key.txt")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    key = secrets.token_hex(32)
    with open(path, "w", encoding="utf-8") as f:
        f.write(key)
    return key


SECRET_KEY = os.environ.get("QC_SECRET_KEY") or _load_secret()

# Web サーバ
HOST = os.environ.get("QC_HOST", "127.0.0.1")
PORT = int(os.environ.get("QC_PORT", "5000"))
DEBUG = os.environ.get("QC_DEBUG", "1") == "1"

# 会社名（画面左上・出荷承認書に表示）
COMPANY_NAME = os.environ.get("QC_COMPANY_NAME", "アジュール・アーク株式会社")
COMPANY_BRAND = os.environ.get("QC_COMPANY_BRAND", "AZURE ARC")

# メール通知（SMTP 未設定の場合は「通知履歴」に記録のみ行う）
SMTP_HOST = os.environ.get("QC_SMTP_HOST", "")
SMTP_PORT = int(os.environ.get("QC_SMTP_PORT", "587"))
SMTP_USER = os.environ.get("QC_SMTP_USER", "")
SMTP_PASSWORD = os.environ.get("QC_SMTP_PASSWORD", "")
SMTP_FROM = os.environ.get("QC_SMTP_FROM", SMTP_USER)
SMTP_TLS = os.environ.get("QC_SMTP_TLS", "1") == "1"
