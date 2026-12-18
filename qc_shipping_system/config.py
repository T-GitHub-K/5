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


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


def _flag(name: str, default: str) -> bool:
    return _env(name, default) == "1"


# データ保存先（SQLite DB・添付ファイル・秘密鍵）
DATA_DIR = _env("QC_DATA_DIR", "") or os.path.join(BASE_DIR, "instance")
os.makedirs(DATA_DIR, exist_ok=True)
DB_PATH = os.path.join(DATA_DIR, "qc_system.db")
UPLOAD_DIR = os.path.join(DATA_DIR, "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)
MAX_UPLOAD_MB = int(_env("QC_MAX_UPLOAD_MB", "20"))
LOG_DIR = _env("QC_LOG_DIR", "") or os.path.join(BASE_DIR, "logs")


def _load_secret() -> str:
    path = os.path.join(DATA_DIR, "secret_key.txt")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    key = secrets.token_hex(32)
    with open(path, "w", encoding="utf-8") as f:
        f.write(key)
    return key


SECRET_KEY = _env("QC_SECRET_KEY", "") or _load_secret()

# Web サーバ
HOST = _env("QC_HOST", "127.0.0.1")
PORT = int(_env("QC_PORT", "5000"))
DEBUG = _flag("QC_DEBUG", "1")
APP_URL = _env("QC_APP_URL", "")          # メール本文に載せるURL（例 http://192.168.1.10:5000）

# 会社名（画面左上・出荷許可書に表示）
COMPANY_NAME = _env("QC_COMPANY_NAME", "アジュール・アーク株式会社")
COMPANY_BRAND = _env("QC_COMPANY_BRAND", "AZURE ARC")

# ログインの安全対策
SESSION_IDLE_MIN = int(_env("QC_SESSION_IDLE_MIN", "60"))   # 無操作で自動ログアウト（分）
LOCK_THRESHOLD = int(_env("QC_LOCK_THRESHOLD", "5"))        # 連続失敗でロック（回）
LOCK_MINUTES = int(_env("QC_LOCK_MINUTES", "15"))           # ロック時間（分）
FORCE_PW_CHANGE = _flag("QC_FORCE_PW_CHANGE", "1")          # 初回ログイン時にパスワード変更を強制
PW_MIN_LEN = int(_env("QC_PW_MIN_LEN", "8"))

# メール通知（SMTP 未設定の場合は「通知履歴」に記録のみ行う）
SMTP_HOST = _env("QC_SMTP_HOST", "")
SMTP_PORT = int(_env("QC_SMTP_PORT", "587"))
SMTP_USER = _env("QC_SMTP_USER", "")
SMTP_PASSWORD = _env("QC_SMTP_PASSWORD", "")
SMTP_FROM = _env("QC_SMTP_FROM", SMTP_USER)
SMTP_TLS = _flag("QC_SMTP_TLS", "1")
AUTO_MAIL = _flag("QC_AUTO_MAIL", "1")       # 状況変更時に自動でメール通知する

# 納期アラート
ALERT_DAYS = int(_env("QC_ALERT_DAYS", "3"))   # 出荷予定日の何日前から警告するか
ALERT_MAIL = _flag("QC_ALERT_MAIL", "1")       # 1日1回、対象案件の担当者へメール
ALERT_HOUR = int(_env("QC_ALERT_HOUR", "8"))   # アラートメールを送る時刻（時）

# 自動バックアップ（サーバ起動中、1日1回）
BACKUP_ENABLED = _flag("QC_BACKUP_ENABLED", "1")
BACKUP_DIR = _env("QC_BACKUP_DIR", "") or os.path.join(BASE_DIR, "backups")
BACKUP_KEEP = int(_env("QC_BACKUP_KEEP", "7"))  # 残す世代数
BACKUP_HOUR = int(_env("QC_BACKUP_HOUR", "0"))  # この時刻以降の最初の確認で実行
