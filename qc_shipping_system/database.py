"""SQLite データベース：接続・スキーマ・旧版からの移行・初期データ投入。"""
import json
import sqlite3
from datetime import date, datetime, timedelta

from flask import g
from werkzeug.security import check_password_hash, generate_password_hash

import config

SCHEMA_VERSION = 3

# 状況（手順書 QA-001「3.2 ステータス定義表」の用語に統一。検品中は作業マニュアルに準拠）
STATUSES = ["検品依頼", "検品中", "出荷承認待ち", "差し戻し", "出荷承認"]
RESULTS = ["未確認", "OK", "NG", "対象外"]
ROLES = ["営業", "システム開発", "品質サポート", "承認者", "管理者"]
SOFT_TYPES = ["パッケージ・カスタマイズ", "パッケージ", "カスタマイズ"]
CHECK_KINDS = ["検品", "承認出荷"]          # 検品＝判定前に全て確認が必要 / 承認出荷＝業務操作で記録
CHECK_TARGETS = ["共通", "パッケージ", "カスタマイズ"]
DEFAULT_PASSWORD = "password"

# 新規案件と初期サンプル案件に登録するプログラム確認の初期リスト
DEFAULT_PROGRAMS = [
    ("販売管理", "受注入力", "パッケージ"),
    ("販売管理", "売上計上", "パッケージ"),
    ("販売管理", "請求書発行", "カスタマイズ"),
    ("マスタ", "得意先マスタ保守", "パッケージ"),
    ("月次", "月次締め処理", "カスタマイズ"),
]

# 業務操作と連動して自動記録するチェック項目（auto_key）
AUTO_KEYS = {
    "sendback": "差し戻し処理（差し戻し時）",
    "sendback_mail": "差し戻し通知（差し戻しメール作成時）",
    "route": "承認回付（出荷承認待ちへ変更時）",
    "final": "最終確認（上長の承認時）",
    "print": "出荷許可書（印刷・PDF出力時）",
    "approve_mail": "承認・通知（出荷承認メール作成時）",
}
AUTO_BY_NO = {13: "sendback", 14: "sendback_mail", 15: "route", 16: "final", 17: "print", 18: "approve_mail"}

# 「ソフトウェア品質チェック項目表（出荷チェックシート）」の初期項目
DEFAULT_CHECK_ITEMS = [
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
    failed_count  INTEGER NOT NULL DEFAULT 0,
    locked_until  TEXT NOT NULL DEFAULT '',
    must_change   INTEGER NOT NULL DEFAULT 0,
    last_login    TEXT NOT NULL DEFAULT '',
    created_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cases (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    customer        TEXT NOT NULL,              -- お客様名
    system          TEXT NOT NULL,              -- システム名
    sales           TEXT NOT NULL DEFAULT '',   -- 担当営業
    engineer        TEXT NOT NULL DEFAULT '',   -- 担当システム（作成者）
    inspector       TEXT NOT NULL DEFAULT '',   -- 品質サポート担当（「、」区切り）
    amount          INTEGER NOT NULL DEFAULT 0, -- 見込み金額
    priority        TEXT NOT NULL DEFAULT '中',
    order_date      TEXT NOT NULL DEFAULT '',   -- 受注日
    due_date        TEXT NOT NULL DEFAULT '',   -- 出荷予定日
    soft_type       TEXT NOT NULL DEFAULT 'パッケージ・カスタマイズ',
    version         TEXT NOT NULL DEFAULT '',   -- バージョン・ビルド
    notes           TEXT NOT NULL DEFAULT '',   -- 特記事項
    defect          TEXT NOT NULL DEFAULT '',   -- 不具合内容（差し戻し理由）
    status          TEXT NOT NULL DEFAULT '検品依頼',
    approved        INTEGER NOT NULL DEFAULT 0,
    approver        TEXT NOT NULL DEFAULT '',
    approved_date   TEXT NOT NULL DEFAULT '',
    deleted_at      TEXT NOT NULL DEFAULT '',
    deleted_by      TEXT NOT NULL DEFAULT '',
    round_no        INTEGER NOT NULL DEFAULT 1,  -- 検品回数（再検品依頼で +1）
    inspect_started TEXT NOT NULL DEFAULT '',    -- 今回の検品開始日時
    version_no      INTEGER NOT NULL DEFAULT 1,  -- 同時編集検知用
    created_by      TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS check_master (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    no        INTEGER NOT NULL,
    category  TEXT NOT NULL,
    item      TEXT NOT NULL,
    kind      TEXT NOT NULL DEFAULT '検品',
    auto_key  TEXT NOT NULL DEFAULT '',
    soft_type TEXT NOT NULL DEFAULT '共通',
    active    INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS case_checks (
    case_id  INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    no       INTEGER NOT NULL,
    category TEXT NOT NULL,
    item     TEXT NOT NULL,
    kind     TEXT NOT NULL DEFAULT '検品',
    auto_key TEXT NOT NULL DEFAULT '',
    result   TEXT NOT NULL DEFAULT '未確認',
    checked  TEXT NOT NULL DEFAULT '',   -- 確認日・担当
    remarks  TEXT NOT NULL DEFAULT '',   -- 備考・不具合内容
    PRIMARY KEY (case_id, no)
);
CREATE TABLE IF NOT EXISTS programs (          -- プログラムメニューリスト（1本ずつ確認）
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id  INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    seq      INTEGER NOT NULL DEFAULT 0,
    menu     TEXT NOT NULL DEFAULT '',
    name     TEXT NOT NULL,
    ptype    TEXT NOT NULL DEFAULT '',
    result   TEXT NOT NULL DEFAULT '未確認',
    checked  TEXT NOT NULL DEFAULT '',
    remarks  TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS rounds (            -- 検品回数ごとの結果（判定時点のスナップショット）
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id       INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    round_no      INTEGER NOT NULL,
    result        TEXT NOT NULL,               -- 合格 / 差し戻し
    inspector     TEXT NOT NULL DEFAULT '',
    defect        TEXT NOT NULL DEFAULT '',
    cnt_ok        INTEGER NOT NULL DEFAULT 0,
    cnt_ng        INTEGER NOT NULL DEFAULT 0,
    cnt_un        INTEGER NOT NULL DEFAULT 0,
    cnt_na        INTEGER NOT NULL DEFAULT 0,
    prog_total    INTEGER NOT NULL DEFAULT 0,
    prog_ng       INTEGER NOT NULL DEFAULT 0,
    checks_json   TEXT NOT NULL DEFAULT '[]',
    programs_json TEXT NOT NULL DEFAULT '[]',
    started_at    TEXT NOT NULL DEFAULT '',
    judged_by     TEXT NOT NULL DEFAULT '',
    ts            TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS changes (           -- 項目単位の変更履歴
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    ts      TEXT NOT NULL,
    user    TEXT NOT NULL DEFAULT '',
    field   TEXT NOT NULL,
    old     TEXT NOT NULL DEFAULT '',
    new     TEXT NOT NULL DEFAULT ''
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
CREATE TABLE IF NOT EXISTS meta (              -- rev: データ更新のたびに +1（他端末への自動反映用）
    key   TEXT PRIMARY KEY,
    value INTEGER NOT NULL
);
INSERT OR IGNORE INTO meta(key, value) VALUES ('rev', 1);
CREATE TABLE IF NOT EXISTS kv (                -- スキーマ版数・自動処理の最終実行日など
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS activity (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    ts      TEXT NOT NULL,
    user    TEXT NOT NULL DEFAULT '',
    message TEXT NOT NULL
);
"""

ALL_TABLES = ["activity", "kv", "meta", "notifications", "attachments", "tasks", "changes", "rounds",
              "programs", "case_checks", "check_master", "cases", "users"]

# 旧版（v1）のDBに追加する列
ADD_COLUMNS = [
    ("users", "failed_count INTEGER NOT NULL DEFAULT 0"),
    ("users", "locked_until TEXT NOT NULL DEFAULT ''"),
    ("users", "must_change INTEGER NOT NULL DEFAULT 0"),
    ("users", "last_login TEXT NOT NULL DEFAULT ''"),
    ("cases", "round_no INTEGER NOT NULL DEFAULT 1"),
    ("cases", "inspect_started TEXT NOT NULL DEFAULT ''"),
    ("cases", "version_no INTEGER NOT NULL DEFAULT 1"),
    ("cases", "deleted_at TEXT NOT NULL DEFAULT ''"),
    ("cases", "deleted_by TEXT NOT NULL DEFAULT ''"),
    ("case_checks", "kind TEXT NOT NULL DEFAULT '検品'"),
    ("case_checks", "auto_key TEXT NOT NULL DEFAULT ''"),
]


def connect(path: str | None = None) -> sqlite3.Connection:
    con = sqlite3.connect(path or config.DB_PATH, timeout=15)  # 複数端末の同時書き込み時は待機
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


def kv_get(con, key: str, default: str = "") -> str:
    r = con.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
    return r[0] if r else default


def kv_set(con, key: str, value: str):
    con.execute("INSERT INTO kv(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))


def add_checks(con, case_id: int, soft_type: str):
    """チェック項目マスタから、対象ソフト種別に該当する有効な項目を案件へコピーする。"""
    if soft_type in ("パッケージ", "カスタマイズ"):
        rows = con.execute("SELECT * FROM check_master WHERE active=1 AND soft_type IN ('共通',?) ORDER BY no",
                           (soft_type,)).fetchall()
    else:
        rows = con.execute("SELECT * FROM check_master WHERE active=1 ORDER BY no").fetchall()
    con.executemany(
        "INSERT OR IGNORE INTO case_checks(case_id,no,category,item,kind,auto_key) VALUES(?,?,?,?,?,?)",
        [(case_id, r["no"], r["category"], r["item"], r["kind"], r["auto_key"]) for r in rows])


def snapshot_round(con, case_id: int, result: str, judged_by: str, ts: str | None = None):
    """判定時点のチェックシート・プログラム確認結果を「検品履歴」として保存する（同じ回は上書き）。"""
    c = con.execute("SELECT * FROM cases WHERE id=?", (case_id,)).fetchone()
    checks = [dict(r) for r in con.execute(
        "SELECT no,category,item,kind,result,checked,remarks FROM case_checks WHERE case_id=? ORDER BY no", (case_id,))]
    progs = [dict(r) for r in con.execute(
        "SELECT seq,menu,name,ptype,result,checked,remarks FROM programs WHERE case_id=? ORDER BY seq,id", (case_id,))]
    cnt = {r: sum(1 for k in checks if k["result"] == r) for r in RESULTS}
    con.execute("DELETE FROM rounds WHERE case_id=? AND round_no=?", (case_id, c["round_no"]))
    con.execute(
        """INSERT INTO rounds(case_id,round_no,result,inspector,defect,cnt_ok,cnt_ng,cnt_un,cnt_na,prog_total,prog_ng,
           checks_json,programs_json,started_at,judged_by,ts) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (case_id, c["round_no"], result, c["inspector"], c["defect"] if result == "差し戻し" else "",
         cnt["OK"], cnt["NG"], cnt["未確認"], cnt["対象外"], len(progs), sum(p["result"] == "NG" for p in progs),
         json.dumps(checks, ensure_ascii=False), json.dumps(progs, ensure_ascii=False),
         c["inspect_started"], judged_by, ts or now()))


def _cols(con, table: str) -> set:
    return {r[1] for r in con.execute(f"PRAGMA table_info({table})")}


def migrate(con):
    """旧版DBを最新の構造へ移行する（何度実行しても安全）。"""
    for table, coldef in ADD_COLUMNS:
        if coldef.split()[0] not in _cols(con, table):
            con.execute(f"ALTER TABLE {table} ADD COLUMN {coldef}")
    ver = int(kv_get(con, "schema_version", "1") or 1)
    if ver < 2:
        # 状況の名称を手順書に統一（検品完了 → 出荷承認待ち／出荷承認、差戻し → 差し戻し）
        con.execute("UPDATE cases SET status='出荷承認' WHERE status='検品完了' AND approved=1")
        con.execute("UPDATE cases SET status='出荷承認待ち' WHERE status='検品完了'")
        con.execute("UPDATE cases SET status='差し戻し', approved=0, approver='', approved_date='' WHERE status='差戻し'")
        con.execute("UPDATE cases SET approved=0 WHERE status<>'出荷承認'")
        con.execute("UPDATE notifications SET kind='差し戻し' WHERE kind='差戻し'")
        for no, key in AUTO_BY_NO.items():
            con.execute("UPDATE case_checks SET kind='承認出荷', auto_key=? WHERE no=?", (key, no))
        for u in con.execute("SELECT id, password_hash FROM users").fetchall():
            if check_password_hash(u["password_hash"], DEFAULT_PASSWORD):
                con.execute("UPDATE users SET must_change=1 WHERE id=?", (u["id"],))
        if con.execute("SELECT COUNT(*) FROM check_master").fetchone()[0] == 0:
            con.executemany(
                "INSERT INTO check_master(no,category,item,kind,auto_key) VALUES(?,?,?,?,?)",
                [(no, cat, item, "承認出荷" if no in AUTO_BY_NO else "検品", AUTO_BY_NO.get(no, ""))
                 for no, cat, item in DEFAULT_CHECK_ITEMS])
    if ver < SCHEMA_VERSION:
        kv_set(con, "schema_version", str(SCHEMA_VERSION))


def init_db(seed: bool = True, reset: bool = False):
    con = connect()
    if reset:
        con.executescript("".join(f"DROP TABLE IF EXISTS {t};" for t in ALL_TABLES))
    con.executescript(SCHEMA)
    migrate(con)
    if seed and con.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
        _seed(con)
    con.commit()
    con.close()


# ---------------------------------------------------------------- 初期データ（サンプル）
NG_NOTE = {8: "データ0件時に月次集計画面で0除算エラー", 10: "請求書PDFの合計金額の桁区切りが崩れる",
           11: "既存在庫マスタ連携で単位変換の不整合"}


def _fill_checks(con, cid: int, ngs: list[int], who: str, result: str):
    con.execute("UPDATE case_checks SET result='未確認', checked='', remarks='' WHERE case_id=?", (cid,))
    con.execute("UPDATE case_checks SET result='OK', checked=? WHERE case_id=? AND kind='検品'", (who, cid))
    for n in ngs:
        con.execute("UPDATE case_checks SET result='NG', remarks=? WHERE case_id=? AND no=?", (NG_NOTE[n], cid, n))
    mark = lambda key, res: con.execute(  # noqa: E731
        "UPDATE case_checks SET result=?, checked=? WHERE case_id=? AND auto_key=?", (res, who, cid, key))
    if result == "差し戻し":
        mark("sendback", "OK")
        mark("sendback_mail", "OK")
    else:
        mark("sendback", "対象外")
        mark("sendback_mail", "対象外")
        mark("route", "OK")


def _seed(con):
    ts = now()
    pw = generate_password_hash(DEFAULT_PASSWORD)
    users = [("admin", "管理者", "管理者"), ("kawamura", "河村", "承認者"),
             ("ishikawa", "石川", "品質サポート"), ("fujiwara", "藤原", "品質サポート"), ("miura", "三浦", "品質サポート"),
             ("yamakawa", "山川", "営業"), ("unno", "海野", "営業"), ("sakurai", "桜井", "営業"),
             ("morishita", "森下", "システム開発"), ("ishibashi", "石橋", "システム開発"), ("hojo", "北条", "システム開発")]
    con.executemany(
        "INSERT INTO users(login_id,name,role,email,password_hash,must_change,created_at) VALUES(?,?,?,?,?,1,?)",
        [(lid, n, r, "", pw, ts) for lid, n, r in users])

    d = lambda off: (date.today() + timedelta(days=off)).isoformat()  # noqa: E731
    dt = lambda off: d(off) + " 10:00:00"  # noqa: E731
    # (お客様名, システム名, 担当営業, 担当システム, 品質サポート担当, 金額, 優先度, 受注日, 出荷予定日, 状況,
    #  検品履歴[(結果, NG項目No, 検品開始, 判定日)])
    cases = [
        ("青葉交通株式会社", "タクコンシステム", "山川", "森下", "", 4800000, "高", -40, 12, "検品依頼", []),
        ("ひなたタクシー株式会社", "点呼支援システム", "海野", "石橋", "藤原", 3200000, "中", -60, 5, "検品中", []),
        ("みなと運輸株式会社", "ドラタク・Voo連動システム", "桜井", "北条", "石川", 6500000, "高", -90, -3, "検品中", []),
        ("さくら自動車株式会社", "タクコン追加システム", "山川", "石橋", "三浦", 5400000, "中", -120, 2, "出荷承認待ち",
         [("合格", [], -6, -1)]),
        ("あけぼのタクシー株式会社", "タクコン変更", "海野", "森下", "藤原", 2700000, "低", -75, 8, "出荷承認待ち",
         [("差し戻し", [10], -20, -15), ("合格", [], -5, -2)]),
        ("つばき交通株式会社", "退職金システム", "桜井", "北条", "三浦", 3900000, "高", -100, -1, "差し戻し",
         [("差し戻し", [8], -6, -2)]),
        ("かえでタクシー株式会社", "経理伝票システム", "山川", "北条", "石川", 7200000, "中", -170, -60, "出荷承認",
         [("差し戻し", [8, 11], -90, -85), ("合格", [], -72, -68)]),
        ("しおさい交通株式会社", "タクコンカスタマイズ", "桜井", "森下", "藤原", 2900000, "低", -150, -45, "出荷承認",
         [("合格", [], -55, -50)]),
    ]
    task_names = ["受入検査", "機能確認", "結合テスト確認", "最終動作確認", "帳票出力確認", "データ移行確認", "最終動作確認", "受入検査"]
    task_due = [14, 6, -2, 3, 9, 1, -70, -50]
    for i, (cu, sy, sa, en, ins, amt, pr, oo, do, st, hist) in enumerate(cases):
        created = dt(hist[0][2] - 2) if hist else dt(-3 - i)
        cid = con.execute(
            """INSERT INTO cases(customer,system,sales,engineer,inspector,amount,priority,order_date,due_date,status,
               version,notes,created_by,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (cu, sy, sa, en, ins, amt, pr, d(oo), d(do), "検品依頼", "Ver.1.0.0",
             "カスタマイズ箇所：帳票レイアウト・締め処理" if i % 2 == 0 else "", en, created, created)).lastrowid
        add_checks(con, cid, "パッケージ・カスタマイズ")
        con.execute("INSERT INTO tasks(case_id,name,due_date) VALUES(?,?,?)", (cid, task_names[i], d(task_due[i])))
        if i in (0, 2):
            con.executemany("INSERT INTO programs(case_id,seq,menu,name,ptype) VALUES(?,?,?,?,?)",
                            [(cid, n + 1, m, p, t) for n, (m, p, t) in enumerate(DEFAULT_PROGRAMS)])
        con.execute("INSERT INTO changes(case_id,ts,user,field,old,new) VALUES(?,?,?,?,?,?)",
                    (cid, created, en, "状況", "", "検品依頼（新規登録）"))
        prev = "検品依頼"
        for rn, (res, ngs, so, jo) in enumerate(hist, start=1):
            defect = "；".join(f"No.{n} {NG_NOTE[n]}" for n in ngs)
            con.execute("UPDATE cases SET round_no=?, inspect_started=?, defect=? WHERE id=?", (rn, dt(so), defect, cid))
            _fill_checks(con, cid, ngs, f"{d(jo)} {ins}", res)
            snapshot_round(con, cid, res, ins, dt(jo))
            new = "差し戻し" if res == "差し戻し" else "出荷承認待ち"
            con.execute("INSERT INTO changes(case_id,ts,user,field,old,new) VALUES(?,?,?,?,?,?)",
                        (cid, dt(jo), ins, "状況", prev, new))
            prev = new
        if st in ("出荷承認待ち", "出荷承認"):
            con.execute("UPDATE cases SET defect='' WHERE id=?", (cid,))
        if st == "検品中":
            con.execute("UPDATE cases SET inspect_started=? WHERE id=?", (dt(-3), cid))
            con.execute("UPDATE case_checks SET result='OK', checked=? WHERE case_id=? AND no<=6",
                        (f"{d(-1)} {ins}", cid))
        if st == "出荷承認":
            ad = d(do - 3)
            con.execute("UPDATE cases SET approved=1, approver='河村', approved_date=? WHERE id=?", (ad, cid))
            con.execute("UPDATE case_checks SET result='OK', checked=? WHERE case_id=? AND auto_key IN "
                        "('final','print','approve_mail')", (f"{ad} 河村", cid))
            con.execute("INSERT INTO changes(case_id,ts,user,field,old,new) VALUES(?,?,?,?,?,?)",
                        (cid, ad + " 15:00:00", "河村", "状況", "出荷承認待ち", "出荷承認"))
        con.execute("UPDATE cases SET status=? WHERE id=?", (st, cid))
    con.execute("INSERT INTO activity(ts,user,message) VALUES(?,?,?)", (ts, "システム", "初期データ（サンプル）を登録しました。"))
    kv_set(con, "schema_version", str(SCHEMA_VERSION))
