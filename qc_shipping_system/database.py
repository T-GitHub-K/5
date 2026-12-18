"""SQLite データベース：接続・スキーマ作成・初期データ投入。"""
import sqlite3
from datetime import date, datetime, timedelta

from flask import g
from werkzeug.security import generate_password_hash

import config

STATUSES = ["検品依頼", "検品中", "検品完了", "差戻し"]
RESULTS = ["未確認", "OK", "NG", "対象外"]
ROLES = ["営業", "システム開発", "品質サポート", "承認者", "管理者"]
APPROVER_ROLES = ("承認者", "管理者")
DEFAULT_PASSWORD = "password"

# 「ソフトウェア品質チェック項目表（出荷チェックシート）」の確認項目
CHECK_ITEMS = [
    (1, "A.検品依頼｜事前資料", "営業提示の「プログラムメニューリスト」が添付されているか"),
    (2, "A.検品依頼｜対象範囲", "納入対象のパッケージ・カスタマイズソフトに漏れがないか"),
    (3, "A.検品依頼｜環境・版数", "対象プログラムのバージョン・ビルド日時が最新かつ正確か"),
    (4, "A.検品依頼｜開発テスト", "システム開発要員による簡易デバッグ（単体確認）が完了しているか"),
    (5, "A.検品依頼｜引継ぎ情報", "カスタマイズ箇所や検証時の注意点（特記事項）が記載されているか"),
    (6, "B.品質確認｜網羅性", "メニューリストに記載された全プログラムが起動・遷移できるか"),
    (7, "B.品質確認｜正常系動作", "仕様通りに登録・更新・削除・検索の一連の操作が正しく完了するか"),
    (8, "B.品質確認｜異常系・例外", "必須入力漏れ・不正値・0除算・データ0件時にエラーや強制終了しないか"),
    (9, "B.品質確認｜画面・UI", "誤字脱字、文字化け、レイアウト崩れ、項目名の不整合がないか"),
    (10, "B.品質確認｜帳票・出力", "帳票印刷・PDF出力・CSV出力の内容（数値・日付・文字コード等）が正確か"),
    (11, "B.品質確認｜データ連携", "他ソフト・DB・既存パッケージ機能との連携に不整合やデグレがないか"),
    (12, "B.品質確認｜固有要件", "顧客固有のカスタマイズ仕様・計算ロジックが設計資料と一致しているか"),
    (13, "C.承認出荷｜差し戻し処理", "NGがある場合、不具合内容を一覧画面に記録し「差し戻し」にしたか"),
    (14, "C.承認出荷｜差し戻し通知", "担当システム・担当営業へ差し戻しメール通知を送信したか"),
    (15, "C.承認出荷｜承認回付", "全項目OKの場合、ステータスを「出荷承認待ち」に変更したか"),
    (16, "C.承認出荷｜最終確認", "【上長】品質チェック結果および特記事項を確認し、問題ないか"),
    (17, "C.承認出荷｜出荷許可書", "【上長】出荷許可書を印刷し、所定の保管・添付を行ったか"),
    (18, "C.承認出荷｜承認・通知", "【上長】ステータスを「出荷承認」にし、各担当へメール通知したか"),
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    login_id      TEXT NOT NULL UNIQUE,
    name          TEXT NOT NULL,
    role          TEXT NOT NULL,
    email         TEXT NOT NULL DEFAULT '',
    password_hash TEXT NOT NULL,
    active        INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cases (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    customer      TEXT NOT NULL,              -- お客様名
    system        TEXT NOT NULL,              -- システム名
    sales         TEXT NOT NULL DEFAULT '',   -- 営業担当者
    engineer      TEXT NOT NULL DEFAULT '',   -- システム担当者
    inspector     TEXT NOT NULL DEFAULT '',   -- 検品者（「、」区切り）
    amount        INTEGER NOT NULL DEFAULT 0, -- 見込み金額
    priority      TEXT NOT NULL DEFAULT '中', -- 優先度 高/中/低
    order_date    TEXT NOT NULL DEFAULT '',   -- 受注日
    due_date      TEXT NOT NULL DEFAULT '',   -- 納入日（出荷予定日）
    soft_type     TEXT NOT NULL DEFAULT 'パッケージ・カスタマイズ',
    version       TEXT NOT NULL DEFAULT '',   -- バージョン・ビルド
    notes         TEXT NOT NULL DEFAULT '',   -- 特記事項
    defect        TEXT NOT NULL DEFAULT '',   -- 不具合内容（差戻し理由）
    status        TEXT NOT NULL DEFAULT '検品依頼',
    approved      INTEGER NOT NULL DEFAULT 0,
    approver      TEXT NOT NULL DEFAULT '',
    approved_date TEXT NOT NULL DEFAULT '',
    created_by    TEXT NOT NULL DEFAULT '',
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS case_checks (
    case_id  INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    no       INTEGER NOT NULL,
    category TEXT NOT NULL,
    item     TEXT NOT NULL,
    result   TEXT NOT NULL DEFAULT '未確認',
    checked  TEXT NOT NULL DEFAULT '',   -- 確認日・担当
    remarks  TEXT NOT NULL DEFAULT '',   -- 備考・不具合内容
    PRIMARY KEY (case_id, no)
);
CREATE TABLE IF NOT EXISTS tasks (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id  INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    name     TEXT NOT NULL,
    due_date TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS attachments (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id     INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    filename    TEXT NOT NULL,
    stored_name TEXT NOT NULL,
    size        INTEGER NOT NULL DEFAULT 0,
    uploaded_by TEXT NOT NULL DEFAULT '',
    uploaded_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS notifications (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id  INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    kind     TEXT NOT NULL,
    to_names TEXT NOT NULL DEFAULT '',
    to_addrs TEXT NOT NULL DEFAULT '',
    subject  TEXT NOT NULL,
    body     TEXT NOT NULL,
    result   TEXT NOT NULL DEFAULT '',
    sent_by  TEXT NOT NULL DEFAULT '',
    ts       TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS activity (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    ts      TEXT NOT NULL,
    user    TEXT NOT NULL DEFAULT '',
    message TEXT NOT NULL
);
"""


def connect(path: str | None = None) -> sqlite3.Connection:
    con = sqlite3.connect(path or config.DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = connect()
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def add_checks(db: sqlite3.Connection, case_id: int):
    db.executemany(
        "INSERT OR IGNORE INTO case_checks(case_id,no,category,item) VALUES(?,?,?,?)",
        [(case_id, no, cat, item) for no, cat, item in CHECK_ITEMS],
    )


def init_db(seed: bool = True, reset: bool = False):
    con = connect()
    if reset:
        con.executescript(
            "DROP TABLE IF EXISTS activity; DROP TABLE IF EXISTS notifications;"
            "DROP TABLE IF EXISTS attachments; DROP TABLE IF EXISTS tasks;"
            "DROP TABLE IF EXISTS case_checks; DROP TABLE IF EXISTS cases;"
            "DROP TABLE IF EXISTS users;"
        )
    con.executescript(SCHEMA)
    if seed and con.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
        _seed(con)
    con.commit()
    con.close()


def _seed(con: sqlite3.Connection):
    ts = now()
    pw = generate_password_hash(DEFAULT_PASSWORD)
    users = [
        ("admin", "管理者", "管理者"),
        ("kawamura", "河村", "承認者"),
        ("ishikawa", "石川", "品質サポート"),
        ("fujiwara", "藤原", "品質サポート"),
        ("miura", "三浦", "品質サポート"),
        ("yamakawa", "山川", "営業"),
        ("unno", "海野", "営業"),
        ("sakurai", "桜井", "営業"),
        ("morishita", "森下", "システム開発"),
        ("ishibashi", "石橋", "システム開発"),
        ("hojo", "北条", "システム開発"),
    ]
    con.executemany(
        "INSERT INTO users(login_id,name,role,email,password_hash,created_at) VALUES(?,?,?,?,?,?)",
        [(lid, n, r, "", pw, ts) for lid, n, r in users],
    )

    d = lambda off: (date.today() + timedelta(days=off)).isoformat()  # noqa: E731
    # (お客様名, システム名, 営業, システム, 検品者, 金額, 優先度, 受注日offset, 納入日offset, 状況, 承認)
    cases = [
        ("青葉商事株式会社", "販売管理システム", "山川", "森下", "石川", 4800000, "高", -40, 12, "検品依頼", 0),
        ("ひなた物産株式会社", "在庫管理システム", "海野", "石橋", "藤原", 3200000, "中", -60, 5, "検品中", 0),
        ("みなと運輸株式会社", "配送管理システム", "桜井", "北条", "石川", 6500000, "高", -90, -3, "検品中", 0),
        ("さくら精機株式会社", "生産管理システム", "山川", "石橋", "三浦", 5400000, "中", -120, 2, "検品完了", 0),
        ("あけぼの食品株式会社", "受発注システム", "海野", "森下", "藤原", 2700000, "低", -75, 8, "検品完了", 0),
        ("つばき電機株式会社", "会計連携システム", "桜井", "北条", "三浦", 3900000, "高", -100, -1, "差戻し", 0),
        ("かえで建設株式会社", "工事原価管理システム", "山川", "北条", "石川", 7200000, "中", -170, -60, "検品完了", 1),
        ("しおさい水産株式会社", "販売管理システム", "桜井", "森下", "藤原", 2900000, "低", -150, -45, "検品完了", 1),
    ]
    tasks = ["受入検査", "機能確認", "結合テスト確認", "最終動作確認", "帳票出力確認", "データ移行確認", "最終動作確認", "受入検査"]
    task_due = [14, 6, -2, 3, 9, 1, -70, -50]
    for i, c in enumerate(cases):
        cur = con.execute(
            """INSERT INTO cases(customer,system,sales,engineer,inspector,amount,priority,order_date,due_date,
               status,approved,approver,approved_date,version,notes,defect,created_by,created_at,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (c[0], c[1], c[2], c[3], c[4], c[5], c[6], d(c[7]), d(c[8]), c[9], c[10],
             "河村" if c[10] else "", d(c[8] - 3) if c[10] else "", "Ver.1.0.0",
             "カスタマイズ箇所：帳票レイアウト・締め処理" if i % 2 == 0 else "",
             "異常系：データ0件時に月次集計画面で0除算エラーが発生（No.8）" if c[9] == "差戻し" else "",
             "システム", ts, ts),
        )
        cid = cur.lastrowid
        add_checks(con, cid)
        con.execute("INSERT INTO tasks(case_id,name,due_date) VALUES(?,?,?)", (cid, tasks[i], d(task_due[i])))
        who = f"{d(c[8] - 5)} {c[4]}"
        st = c[9]
        if st == "検品中":
            con.execute("UPDATE case_checks SET result='OK',checked=? WHERE case_id=? AND no<=6", (who, cid))
        elif st in ("検品完了", "差戻し"):
            con.execute("UPDATE case_checks SET result='OK',checked=? WHERE case_id=? AND no<=12", (who, cid))
            con.execute("UPDATE case_checks SET result='対象外' WHERE case_id=? AND no IN (13,14)", (cid,))
            con.execute("UPDATE case_checks SET result='OK',checked=? WHERE case_id=? AND no=15", (who, cid))
            if st == "差戻し":
                con.execute("UPDATE case_checks SET result='OK',checked=? WHERE case_id=? AND no IN (13,14)", (who, cid))
                con.execute("UPDATE case_checks SET result='未確認',checked='' WHERE case_id=? AND no=15", (cid,))
                con.execute(
                    "UPDATE case_checks SET result='NG',remarks=? WHERE case_id=? AND no=8",
                    ("データ0件時に月次集計画面で0除算エラー", cid),
                )
            if c[10]:
                con.execute(
                    "UPDATE case_checks SET result='OK',checked=? WHERE case_id=? AND no IN (16,17,18)",
                    (f"{d(c[8] - 3)} 河村", cid),
                )
    con.execute(
        "INSERT INTO activity(ts,user,message) VALUES(?,?,?)",
        (ts, "システム", "初期データ（サンプル）を登録しました。"),
    )
