"""品質管理出荷チェックシステム（Flask + SQLite）

開発時の起動:  python app.py      → http://127.0.0.1:5000
社内公開:      python serve.py    （run_server.bat）
"""
import csv
import io
import json
import os
import time
import uuid
from datetime import date, datetime, timedelta
from functools import wraps

from flask import Flask, g, jsonify, render_template, request, send_file, session
from werkzeug.security import check_password_hash, generate_password_hash

import backup
import config
import logo
import notifier
from database import (AUTO_KEYS, CHECK_KINDS, CHECK_TARGETS, DEFAULT_PROGRAMS, RESULTS, ROLES, SOFT_TYPES, STATUSES,
                      add_checks, close_db, get_db, init_db, now, snapshot_round)
from mailer import smtp_enabled
from notifier import split_names

app = Flask(__name__)
app.config.update(SECRET_KEY=config.SECRET_KEY, MAX_CONTENT_LENGTH=config.MAX_UPLOAD_MB * 1024 * 1024,
                  SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax")
app.json.ensure_ascii = False
app.teardown_appcontext(close_db)

ADMIN, QA, DEV, SALES, APPROVER = "管理者", "品質サポート", "システム開発", "営業", "承認者"

# 状況の変更（元→先）と、操作できる役割（管理者は常に可）
TRANSITIONS = {
    "検品依頼→検品中": [QA],
    "検品中→検品依頼": [QA],
    "検品中→出荷承認待ち": [QA],
    "検品中→差し戻し": [QA],
    "出荷承認待ち→差し戻し": [APPROVER],
    "出荷承認待ち→検品中": [QA, APPROVER],
    "差し戻し→検品依頼": [DEV, SALES],
    "出荷承認待ち→出荷承認": [APPROVER],   # 承認（/approve）
    "出荷承認→出荷承認待ち": [APPROVER],   # 承認取消（/unapprove）
}
FIELD_LABELS = {"customer": "お客様名", "system": "システム名", "sales": "担当営業", "engineer": "担当システム",
                "inspector": "品質サポート担当", "amount": "見込み金額", "priority": "優先度", "order_date": "受注日",
                "due_date": "出荷予定日", "soft_type": "対象ソフト種別", "version": "バージョン・ビルド",
                "notes": "特記事項", "defect": "不具合内容"}
CASE_FIELDS = list(FIELD_LABELS)
FIELD_ROLES = {"inspector": [QA], "defect": [QA, APPROVER]}   # その他の項目は営業・システム開発
DEFAULT_FIELD_ROLES = [SALES, DEV]
LOCKED = ("出荷承認待ち", "出荷承認")
LOCK_MSG = ("「出荷承認待ち」「出荷承認」の案件は変更できません。"
            "変更が必要な場合は、差し戻し（または承認取消→再検品）を行ってください。")
NO_MUST_CHANGE = {"bootstrap", "change_password", "rev"}


# ---------------------------------------------------------------- 共通
class ApiError(Exception):
    def __init__(self, msg: str, code: int = 400):
        super().__init__(msg)
        self.msg, self.code = msg, code


@app.errorhandler(ApiError)
def _api_error(e: ApiError):
    return jsonify(error=e.msg), e.code


@app.errorhandler(413)
def _too_large(_e):
    return jsonify(error=f"ファイルサイズが上限（{config.MAX_UPLOAD_MB}MB）を超えています。"), 413


def current_rev() -> int:
    row = get_db().execute("SELECT value FROM meta WHERE key='rev'").fetchone()
    return row[0] if row else 0


@app.after_request
def _after(resp):
    """更新系API が成功したらリビジョンを +1（他端末へ自動反映）。API 応答はキャッシュさせない。"""
    if request.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
        if (request.method in ("POST", "PUT", "DELETE") and resp.status_code < 400
                and request.path not in ("/api/logout", "/api/login")):
            db = get_db()
            db.execute("UPDATE meta SET value=value+1 WHERE key='rev'")
            db.commit()
    return resp


def today() -> str:
    return date.today().isoformat()


def body() -> dict:
    return request.get_json(silent=True) or {}


def login_required(f):
    @wraps(f)
    def wrap(*a, **kw):
        uid = session.get("uid")
        u = get_db().execute("SELECT * FROM users WHERE id=? AND active=1", (uid,)).fetchone() if uid else None
        if not u:
            return jsonify(error="ログインしてください。"), 401
        t = time.time()
        if t - session.get("last", t) > config.SESSION_IDLE_MIN * 60:
            session.clear()
            return jsonify(error=f"{config.SESSION_IDLE_MIN}分間操作がなかったため、ログアウトしました。"), 401
        if request.endpoint != "rev":          # 自動反映の確認は「操作」とみなさない
            session["last"] = t
        g.user = u
        if config.FORCE_PW_CHANGE and u["must_change"] and request.endpoint not in NO_MUST_CHANGE:
            return jsonify(error="パスワードを変更してから操作してください。"), 403
        return f(*a, **kw)

    return wrap


def me() -> str:
    return g.user["name"]


def has_role(*roles) -> bool:
    return g.user["role"] in roles or g.user["role"] == ADMIN


def require_role(*roles):
    if not has_role(*roles):
        raise ApiError(f"この操作は「{'・'.join(roles)}」のみ実行できます。", 403)


def log(msg: str):
    get_db().execute("INSERT INTO activity(ts,user,message) VALUES(?,?,?)", (now(), me(), msg))


def record(cid: int, field: str, old, new):
    """項目単位の変更履歴。"""
    get_db().execute("INSERT INTO changes(case_id,ts,user,field,old,new) VALUES(?,?,?,?,?,?)",
                     (cid, now(), me(), field, "" if old is None else str(old), "" if new is None else str(new)))


def touch(cid: int):
    get_db().execute("UPDATE cases SET version_no=version_no+1, updated_at=? WHERE id=?", (now(), cid))


def get_case(cid: int):
    c = get_db().execute("SELECT * FROM cases WHERE id=? AND deleted_at=''", (cid,)).fetchone()
    if not c:
        raise ApiError("案件が見つかりません。他の端末で削除された可能性があります。", 404)
    return c


def check_version(c, b: dict):
    v = b.get("version_no")
    if v is not None and int(v) != c["version_no"]:
        raise ApiError("他の人が先にこの案件を更新しています。「最新を表示」で内容を確認してから、もう一度操作してください。", 409)


def mark(cid: int, key: str, result: str = "OK", who: str | None = None):
    """業務操作に連動して、チェックシートの該当項目（auto_key）を記録する（未確認の場合のみ）。"""
    get_db().execute(
        "UPDATE case_checks SET result=?, checked=? WHERE case_id=? AND auto_key=? AND result='未確認'",
        (result, f"{today()} {who or me()}", cid, key))


def unmark(cid: int, *keys: str):
    for k in keys:
        get_db().execute("UPDATE case_checks SET result='未確認', checked='' WHERE case_id=? AND auto_key=?", (cid, k))


def check_independence(engineer: str, inspector: str):
    if engineer and engineer.strip() in split_names(inspector):
        raise ApiError("品質サポート担当に、担当システム（作成者）と同じ人は指定できません。"
                       "（手順書QA-001：作成者とは独立した第三者チェック）")


def require_inspector(c):
    if g.user["role"] != ADMIN and me() not in split_names(c["inspector"]):
        raise ApiError("この操作は、この案件の「品質サポート担当」に指定された人だけが行えます。"
                       "必要であれば基本情報の品質サポート担当に自分を追加してください。", 403)


def notify(c_or_id, kind: str, auto: bool = True) -> dict | None:
    db = get_db()
    c = get_case(c_or_id) if isinstance(c_or_id, int) else c_or_id
    if auto and not config.AUTO_MAIL:
        return None
    att = None
    if kind == "出荷承認":
        att = [(f"出荷許可書_{c['customer']}_{c['system']}.pdf", make_pdf(c))]
    r = notifier.notify(db, c, kind, me(), att, auto=auto)
    if not r["ok"]:                     # 送信されなかった通知は画面に返し、メールソフトで作成できるようにする
        g.setdefault("mails", []).append(r)
    if kind == "差し戻し":
        mark(c["id"], "sendback_mail")
    if kind == "出荷承認":
        mark(c["id"], "approve_mail")
    return r


CASE_SQL = """
SELECT c.*,
  (SELECT COUNT(*) FROM case_checks k WHERE k.case_id=c.id AND k.result='OK')    AS cnt_ok,
  (SELECT COUNT(*) FROM case_checks k WHERE k.case_id=c.id AND k.result='NG')    AS cnt_ng,
  (SELECT COUNT(*) FROM case_checks k WHERE k.case_id=c.id AND k.result='未確認') AS cnt_un,
  (SELECT COUNT(*) FROM case_checks k WHERE k.case_id=c.id AND k.result='対象外') AS cnt_na,
  (SELECT COUNT(*) FROM programs p WHERE p.case_id=c.id)                         AS prog_total,
  (SELECT COUNT(*) FROM programs p WHERE p.case_id=c.id AND p.result='OK')       AS prog_ok,
  (SELECT COUNT(*) FROM programs p WHERE p.case_id=c.id AND p.result='NG')       AS prog_ng,
  (SELECT COUNT(*) FROM rounds r WHERE r.case_id=c.id AND r.result='差し戻し')    AS sendbacks
FROM cases c
"""


# ---------------------------------------------------------------- 画面
@app.get("/")
def index():
    return render_template("index.html", brand=config.COMPANY_BRAND, company=config.COMPANY_NAME,
                           logo_ver=logo.version())


@app.get("/logo")
def logo_image():
    """会社ロゴ（ログイン画面でも表示するため、ログイン不要）。"""
    p = logo.path()
    if not p:
        return "", 404
    with open(p, "rb") as f:          # メモリに読み込んで返す（送信中でもロゴを差し替え・削除できるように）
        data = f.read()
    resp = send_file(io.BytesIO(data), mimetype=logo.mimetype(p), max_age=0)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


# ---------------------------------------------------------------- 認証・ログインの安全対策
@app.post("/api/login")
def login():
    b = body()
    db = get_db()
    u = db.execute("SELECT * FROM users WHERE login_id=? AND active=1", ((b.get("login_id") or "").strip(),)).fetchone()
    if u and u["locked_until"] and u["locked_until"] > now():
        raise ApiError(f"パスワードを{config.LOCK_THRESHOLD}回続けて間違えたため、{u['locked_until'][11:16]} まで"
                       "ロックされています。急ぐ場合は管理者に解除を依頼してください。", 423)
    if not u or not check_password_hash(u["password_hash"], b.get("password") or ""):
        if u:
            n = u["failed_count"] + 1
            if n >= config.LOCK_THRESHOLD:
                until = (datetime.now() + timedelta(minutes=config.LOCK_MINUTES)).strftime("%Y-%m-%d %H:%M:%S")
                db.execute("UPDATE users SET failed_count=0, locked_until=? WHERE id=?", (until, u["id"]))
                db.execute("INSERT INTO activity(ts,user,message) VALUES(?,?,?)",
                           (now(), "システム", f"{u['name']}さんのアカウントをロックしました（ログイン失敗）。"))
            else:
                db.execute("UPDATE users SET failed_count=? WHERE id=?", (n, u["id"]))
            db.commit()
        raise ApiError("ログインIDまたはパスワードが正しくありません。", 401)
    db.execute("UPDATE users SET failed_count=0, locked_until='', last_login=? WHERE id=?", (now(), u["id"]))
    session.clear()
    session["uid"] = u["id"]
    session["last"] = time.time()
    g.user = u
    log(f"{u['name']}さんがログインしました。")
    db.commit()
    return jsonify(ok=True)


@app.post("/api/logout")
def logout():
    session.clear()
    return jsonify(ok=True)


def check_password_policy(pw: str, login_id: str):
    if len(pw) < config.PW_MIN_LEN:
        raise ApiError(f"パスワードは{config.PW_MIN_LEN}文字以上にしてください。")
    if not any(ch.isalpha() for ch in pw) or not any(ch.isdigit() for ch in pw):
        raise ApiError("パスワードは英字と数字を両方含めてください。")
    if pw.lower() in ("password", login_id.lower()) or login_id.lower() in pw.lower():
        raise ApiError("ログインIDや「password」を含むパスワードは使えません。")


@app.post("/api/password")
@login_required
def change_password():
    b = body()
    if not check_password_hash(g.user["password_hash"], b.get("current") or ""):
        raise ApiError("現在のパスワードが正しくありません。")
    new = b.get("new") or ""
    check_password_policy(new, g.user["login_id"])
    if check_password_hash(g.user["password_hash"], new):
        raise ApiError("現在と同じパスワードは使えません。")
    get_db().execute("UPDATE users SET password_hash=?, must_change=0 WHERE id=?", (generate_password_hash(new), g.user["id"]))
    log("パスワードを変更しました。")
    get_db().commit()
    return jsonify(ok=True)


# ---------------------------------------------------------------- 一括取得・自動反映
@app.get("/api/bootstrap")
@login_required
def bootstrap():
    db = get_db()
    u = g.user
    me_ = {k: u[k] for k in ("id", "login_id", "name", "role", "email")}
    me_["must_change"] = bool(config.FORCE_PW_CHANGE and u["must_change"])
    tasks = [dict(r) for r in db.execute(
        "SELECT t.*, c.status, c.customer, c.system, c.engineer FROM tasks t JOIN cases c ON c.id=t.case_id "
        "WHERE c.deleted_at='' ORDER BY t.due_date")]
    logs = [dict(r) for r in db.execute("SELECT * FROM activity ORDER BY id DESC LIMIT 10")]
    y, m = date.today().year, date.today().month
    sales = []
    for i in range(5, -1, -1):
        mm, yy = m - i, y
        while mm <= 0:
            mm, yy = mm + 12, yy - 1
        total = db.execute("SELECT COALESCE(SUM(amount),0) FROM cases WHERE deleted_at='' AND substr(order_date,1,7)=?",
                           (f"{yy:04d}-{mm:02d}",)).fetchone()[0]
        sales.append([f"{mm}月", total])
    admin = u["role"] == ADMIN
    cols = "id,login_id,name,role,email,active,must_change,locked_until,last_login" if admin else "id,name,role"
    users = [dict(r) for r in db.execute(f"SELECT {cols} FROM users ORDER BY id")]
    master = [dict(r) for r in db.execute("SELECT * FROM check_master ORDER BY no")] if admin else []
    archived_cases = ([dict(r) for r in db.execute(
        "SELECT id,customer,system,status,deleted_at,deleted_by FROM cases WHERE deleted_at<>'' ORDER BY deleted_at DESC")]
        if admin else [])
    return jsonify(rev=current_rev(), me=me_, cases=[dict(r) for r in db.execute(
                       CASE_SQL + " WHERE c.deleted_at='' ORDER BY c.due_date")],
                   archived_cases=archived_cases,
                   tasks=tasks, log=logs, sales=sales, users=users, master=master,
                   statuses=STATUSES, results=RESULTS, roles=ROLES, soft_types=SOFT_TYPES,
                   check_kinds=CHECK_KINDS, check_targets=CHECK_TARGETS, auto_keys=AUTO_KEYS,
                   transitions=TRANSITIONS, field_roles=FIELD_ROLES, default_field_roles=DEFAULT_FIELD_ROLES,
                   alert_days=config.ALERT_DAYS, smtp=smtp_enabled(), auto_mail=config.AUTO_MAIL,
                   company=config.COMPANY_NAME, idle_min=config.SESSION_IDLE_MIN,
                   logo_ver=logo.version())


@app.get("/api/rev")
@login_required
def rev():
    """各端末が数秒おきに呼び出す軽量API。値が変わっていたら最新データを再取得する。"""
    return jsonify(rev=current_rev())


# ---------------------------------------------------------------- 案件
def _case_values(b: dict, base: dict | None = None) -> dict:
    v = dict(base or {})
    for f in CASE_FIELDS:
        if f in b:
            v[f] = b[f]
    v = {k: (str(v.get(k) if v.get(k) is not None else "")).strip() for k in CASE_FIELDS}
    if not v["customer"] or not v["system"]:
        raise ApiError("お客様名とシステム名を入力してください。")
    try:
        v["amount"] = int(float(v["amount"] or 0))
    except ValueError:
        raise ApiError("見込み金額は数値で入力してください。")
    if v["priority"] not in ("高", "中", "低"):
        v["priority"] = "中"
    if v["soft_type"] not in SOFT_TYPES:
        v["soft_type"] = SOFT_TYPES[0]
    v["inspector"] = "、".join(split_names(v["inspector"]))
    return v


@app.post("/api/cases")
@login_required
def create_case():
    require_role(SALES, DEV)
    v = _case_values(body())
    check_independence(v["engineer"], v["inspector"])
    db = get_db()
    ts = now()
    cid = db.execute(
        f"INSERT INTO cases({','.join(CASE_FIELDS)},status,created_by,created_at,updated_at) "
        f"VALUES({','.join('?' * len(CASE_FIELDS))},'検品依頼',?,?,?)",
        [v[f] for f in CASE_FIELDS] + [me(), ts, ts]).lastrowid
    add_checks(db, cid, v["soft_type"])
    db.executemany("INSERT INTO programs(case_id,seq,menu,name,ptype) VALUES(?,?,?,?,?)",
                   [(cid, n + 1, menu, name, ptype) for n, (menu, name, ptype) in enumerate(DEFAULT_PROGRAMS)])
    db.execute("INSERT INTO tasks(case_id,name,due_date) VALUES(?,?,?)", (cid, "受入検査", v["due_date"]))
    record(cid, "状況", "", "検品依頼（新規登録）")
    log(f"案件「{v['system']}」を検品依頼として登録しました。")
    notify(cid, "検品依頼")
    db.commit()
    return jsonify(id=cid, mails=g.get("mails", []))


@app.get("/api/cases/<int:cid>")
@login_required
def case_detail(cid):
    db = get_db()
    c = db.execute(CASE_SQL + " WHERE c.id=? AND c.deleted_at=''", (cid,)).fetchone()
    if not c:
        raise ApiError("案件が見つかりません。他の端末で削除された可能性があります。", 404)
    q = lambda sql: [dict(r) for r in db.execute(sql, (cid,))]  # noqa: E731
    rounds = q("SELECT * FROM rounds WHERE case_id=? ORDER BY round_no")
    for r in rounds:
        r["checks"] = json.loads(r.pop("checks_json"))
        r["programs"] = json.loads(r.pop("programs_json"))
    return jsonify(case=dict(c),
                   checks=q("SELECT * FROM case_checks WHERE case_id=? ORDER BY no"),
                   programs=q("SELECT * FROM programs WHERE case_id=? ORDER BY seq, id"),
                   tasks=q("SELECT * FROM tasks WHERE case_id=? ORDER BY due_date"),
                   attachments=q("SELECT * FROM attachments WHERE case_id=? ORDER BY id"),
                   notifications=q("SELECT * FROM notifications WHERE case_id=? ORDER BY id DESC"),
                   rounds=rounds,
                   changes=q("SELECT * FROM changes WHERE case_id=? ORDER BY id DESC"))


@app.put("/api/cases/<int:cid>")
@login_required
def update_case(cid):
    c = get_case(cid)
    b = body()
    check_version(c, b)
    if c["status"] in LOCKED:
        raise ApiError(LOCK_MSG)
    v = _case_values(b, dict(c))
    changed = [f for f in CASE_FIELDS if str(v[f]) != str(c[f])]
    for f in changed:
        roles = FIELD_ROLES.get(f, DEFAULT_FIELD_ROLES)
        if not has_role(*roles):
            raise ApiError(f"「{FIELD_LABELS[f]}」を変更できるのは「{'・'.join(roles)}」だけです。", 403)
    check_independence(v["engineer"], v["inspector"])
    if not changed:
        return jsonify(ok=True)
    db = get_db()
    db.execute(f"UPDATE cases SET {','.join(f + '=?' for f in changed)} WHERE id=?", [v[f] for f in changed] + [cid])
    for f in changed:
        record(cid, FIELD_LABELS[f], c[f], v[f])
    touch(cid)
    log(f"案件「{v['system']}」の基本情報（{'・'.join(FIELD_LABELS[f] for f in changed)}）を更新しました。")
    db.commit()
    return jsonify(ok=True)


@app.delete("/api/cases/<int:cid>")
@login_required
def delete_case(cid):
    require_role(ADMIN)
    c = get_case(cid)
    if c["status"] != "出荷承認":
        raise ApiError("出荷承認済みの案件のみ削除できます。")
    db = get_db()
    deleted_at = now()
    db.execute("UPDATE cases SET deleted_at=?,deleted_by=? WHERE id=?", (deleted_at, me(), cid))
    touch(cid)
    record(cid, "案件アーカイブ", "", f"{deleted_at}（{me()}）")
    log(f"案件「{c['system']}」を削除済み案件へ移動しました。")
    db.commit()
    return jsonify(ok=True)


@app.post("/api/cases/<int:cid>/restore")
@login_required
def restore_case(cid):
    require_role(ADMIN)
    db = get_db()
    c = db.execute("SELECT * FROM cases WHERE id=? AND deleted_at<>''", (cid,)).fetchone()
    if not c:
        raise ApiError("削除済み案件が見つかりません。", 404)
    archived = f"{c['deleted_at']}（{c['deleted_by']}）"
    db.execute("UPDATE cases SET deleted_at='',deleted_by='' WHERE id=?", (cid,))
    touch(cid)
    record(cid, "案件アーカイブ", archived, "復元")
    log(f"案件「{c['system']}」を削除済み案件から復元しました。")
    db.commit()
    return jsonify(ok=True)


# ---------------------------------------------------------------- 状況の変更（業務ルール）
def apply_transition(c, to: str, defect: str | None = None):
    frm, cid, db = c["status"], c["id"], get_db()
    key = f"{frm}→{to}"
    if to not in STATUSES:
        raise ApiError("不正な状況です。")
    if key not in TRANSITIONS:
        raise ApiError(f"「{frm}」から「{to}」には変更できません。")
    if to == "出荷承認" or frm == "出荷承認":
        raise ApiError("承認・承認取消は「承認」ボタンから行ってください。")
    require_role(*TRANSITIONS[key])
    upd: dict = {}

    if key == "検品依頼→検品中":
        ins = c["inspector"]
        if not split_names(ins):
            if g.user["role"] != QA:
                raise ApiError("品質サポート担当を入力・保存してから検品を開始してください。")
            ins = me()                     # 品質サポート要員が開始した場合は自分を担当に設定
            upd["inspector"] = ins
        check_independence(c["engineer"], ins)
        if me() == c["engineer"]:
            raise ApiError("担当システム（作成者）本人は検品を開始できません。")
        upd["inspect_started"] = now()

    if frm == "検品中" and to in ("出荷承認待ち", "差し戻し"):
        require_inspector(c)
        if me() == c["engineer"]:
            raise ApiError("担当システム（作成者）本人は判定できません。")

    if to == "出荷承認待ち":
        ng = db.execute("SELECT COUNT(*) FROM case_checks WHERE case_id=? AND result='NG'", (cid,)).fetchone()[0]
        if ng:
            raise ApiError(f"チェックシートにNGが{ng}件あります。不具合内容を記録して「差し戻し」にしてください。")
        un = db.execute("SELECT COUNT(*) FROM case_checks WHERE case_id=? AND kind='検品' AND result='未確認'",
                        (cid,)).fetchone()[0]
        if un:
            raise ApiError(f"チェックシートの検品項目に未確認が{un}件あります。")
        png = db.execute("SELECT COUNT(*) FROM programs WHERE case_id=? AND result='NG'", (cid,)).fetchone()[0]
        if png:
            raise ApiError(f"プログラム確認にNGが{png}本あります。「差し戻し」にしてください。")
        pun = db.execute("SELECT COUNT(*) FROM programs WHERE case_id=? AND result='未確認'", (cid,)).fetchone()[0]
        if pun:
            raise ApiError(f"プログラム確認に未確認が{pun}本あります。")

    if to == "差し戻し":
        d = (defect if defect is not None else c["defect"]).strip()
        if not d:
            raise ApiError("差し戻しの場合は、不具合内容を入力してください。")
        if d != c["defect"]:
            upd["defect"] = d

    if key == "差し戻し→検品依頼":            # 修正完了・再検品依頼 → 次の検品回へ
        upd.update(round_no=c["round_no"] + 1, defect="", inspect_started="")
        db.execute("UPDATE case_checks SET result='未確認', checked='', remarks='' WHERE case_id=?", (cid,))
        db.execute("UPDATE programs SET result='未確認', checked='', remarks='' WHERE case_id=?", (cid,))
    if key == "検品中→検品依頼":
        upd["inspect_started"] = ""
    if key == "出荷承認待ち→検品中":            # 再検品：今回の判定を取り消す
        db.execute("DELETE FROM rounds WHERE case_id=? AND round_no=?", (cid, c["round_no"]))
        unmark(cid, "route", "sendback", "sendback_mail")

    sets = dict(upd, status=to)
    db.execute(f"UPDATE cases SET {','.join(k + '=?' for k in sets)} WHERE id=?", list(sets.values()) + [cid])
    labels = {"inspector": "品質サポート担当", "defect": "不具合内容", "round_no": "検品回数"}
    for k, v in upd.items():
        if k in labels:
            record(cid, labels[k], c[k], v)
    record(cid, "状況", frm, to)
    touch(cid)

    if to == "出荷承認待ち":
        mark(cid, "sendback", "対象外")
        mark(cid, "sendback_mail", "対象外")
        mark(cid, "route")
        snapshot_round(db, cid, "合格", me())
        notify(cid, "出荷承認待ち")
    elif to == "差し戻し":
        if frm == "出荷承認待ち":            # 上長による差し戻し
            unmark(cid, "sendback", "sendback_mail", "route")
        mark(cid, "sendback")
        notify(cid, "差し戻し")
        snapshot_round(db, cid, "差し戻し", me())
    elif key == "差し戻し→検品依頼":
        notify(cid, "検品依頼")
    log(f"案件「{c['system']}」の状況を「{frm}」から「{to}」に変更しました。")


@app.post("/api/cases/<int:cid>/status")
@login_required
def change_status(cid):
    b = body()
    apply_transition(get_case(cid), b.get("status", ""), b.get("defect"))
    get_db().commit()
    return jsonify(ok=True, mails=g.get("mails", []))


@app.post("/api/cases/<int:cid>/approve")
@login_required
def approve(cid):
    require_role(APPROVER)
    c = get_case(cid)
    b = body()
    supplied_name, d = (b.get("name") or "").strip(), (b.get("date") or "").strip()
    if supplied_name and supplied_name != me():
        raise ApiError("承認者氏名はログインユーザーと一致する必要があります。")
    if not d:
        raise ApiError("承認年月日を入力してください。")
    name = me()
    if c["status"] != "出荷承認待ち":
        raise ApiError("「出荷承認待ち」の案件のみ承認できます。差し戻しの案件は承認できません。")
    inspectors = split_names(c["inspector"])
    if me() in {c["engineer"], *inspectors}:
        raise ApiError("担当システム（作成者）・品質サポート担当本人は承認できません。（手順書QA-001：独立した承認）")
    db = get_db()
    db.execute("UPDATE cases SET status='出荷承認', approved=1, approver=?, approved_date=? WHERE id=?", (name, d, cid))
    record(cid, "状況", "出荷承認待ち", "出荷承認")
    record(cid, "承認者", "", f"{name}（{d}）")
    mark(cid, "final")
    touch(cid)
    log(f"案件「{c['system']}」を出荷承認しました。")
    notify(cid, "出荷承認")
    db.commit()
    return jsonify(ok=True, mails=g.get("mails", []))


@app.post("/api/cases/<int:cid>/unapprove")
@login_required
def unapprove(cid):
    require_role(APPROVER)
    c = get_case(cid)
    if c["status"] != "出荷承認":
        raise ApiError("出荷承認済みの案件ではありません。")
    db = get_db()
    db.execute("UPDATE cases SET status='出荷承認待ち', approved=0, approver='', approved_date='' WHERE id=?", (cid,))
    unmark(cid, "final", "print", "approve_mail")
    record(cid, "状況", "出荷承認", "出荷承認待ち（承認取消）")
    touch(cid)
    log(f"案件「{c['system']}」の出荷承認を取り消しました。")
    db.commit()
    return jsonify(ok=True)


# ---------------------------------------------------------------- 出荷許可書
def make_pdf(c) -> bytes:
    from pdf import permit_pdf

    db = get_db()
    counts = {r[0]: r[1] for r in db.execute(
        "SELECT result, COUNT(*) FROM case_checks WHERE case_id=? GROUP BY result", (c["id"],))}
    p = db.execute("SELECT COUNT(*), SUM(result='OK') FROM programs WHERE case_id=?", (c["id"],)).fetchone()
    return permit_pdf(c, counts, (p[0] or 0, p[1] or 0), config.COMPANY_NAME, logo.path())


@app.post("/api/cases/<int:cid>/printed")
@login_required
def printed(cid):
    c = get_case(cid)
    if c["status"] != "出荷承認":
        raise ApiError("出荷許可書は「出荷承認」の案件のみ発行できます。")
    mark(cid, "print")
    log(f"案件「{c['system']}」の出荷許可書を印刷しました。")
    get_db().commit()
    return jsonify(ok=True)


@app.get("/api/cases/<int:cid>/permit.pdf")
@login_required
def permit(cid):
    c = get_case(cid)
    if c["status"] != "出荷承認":
        raise ApiError("出荷許可書は「出荷承認」の案件のみ発行できます。")
    data = make_pdf(c)
    mark(cid, "print")
    get_db().commit()
    return send_file(io.BytesIO(data), mimetype="application/pdf", as_attachment=request.args.get("dl") == "1",
                     download_name=f"出荷許可書_{c['customer']}_{c['system']}.pdf")


# ---------------------------------------------------------------- チェックシート
@app.put("/api/cases/<int:cid>/checks")
@login_required
def save_checks(cid):
    c = get_case(cid)
    b = body()
    check_version(c, b)
    if c["status"] != "検品中":
        raise ApiError("チェックシートは「検品中」の間だけ入力できます。")
    require_role(QA)
    require_inspector(c)
    db = get_db()
    cur = {r["no"]: dict(r) for r in db.execute("SELECT * FROM case_checks WHERE case_id=?", (cid,))}
    n = 0
    for r in b.get("checks", []):
        no = int(r.get("no", 0))
        old = cur.get(no)
        if not old:
            continue
        res = r.get("result", "未確認")
        if res not in RESULTS:
            raise ApiError(f"No.{no} の判定が不正です。")
        new = {"result": res, "checked": (r.get("checked") or "").strip(), "remarks": (r.get("remarks") or "").strip()}
        if any(new[k] != old[k] for k in new):
            db.execute("UPDATE case_checks SET result=?, checked=?, remarks=? WHERE case_id=? AND no=?",
                       (new["result"], new["checked"], new["remarks"], cid, no))
            if new["result"] != old["result"]:
                record(cid, f"チェックNo.{no} 判定", old["result"], new["result"])
            if new["remarks"] != old["remarks"]:
                record(cid, f"チェックNo.{no} 備考", old["remarks"], new["remarks"])
            n += 1
    if n:
        touch(cid)
        log(f"案件「{c['system']}」のチェックシートを更新しました（{n}項目）。")
    db.commit()
    return jsonify(ok=True)


def _verdict(checks) -> str:
    if any(k["result"] == "NG" for k in checks):
        return "NG（差し戻し）"
    if any(k["result"] == "未確認" and k["kind"] == "検品" for k in checks):
        return "未完了"
    return "合格"


@app.get("/api/cases/<int:cid>/checks.xlsx")
@login_required
def export_checks(cid):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    c = get_case(cid)
    db = get_db()
    checks = [dict(r) for r in db.execute("SELECT * FROM case_checks WHERE case_id=? ORDER BY no", (cid,))]
    progs = [dict(r) for r in db.execute("SELECT * FROM programs WHERE case_id=? ORDER BY seq, id", (cid,))]
    cnt = {r: sum(1 for k in checks if k["result"] == r) for r in RESULTS}
    wb = Workbook()
    ws = wb.active
    ws.title = "出荷チェックシート"
    thin = Side(style="thin", color="9FB3CF")
    bd = Border(left=thin, right=thin, top=thin, bottom=thin)
    head = PatternFill("solid", fgColor="E8F1FD")
    colors = {"OK": "1E9E57", "NG": "D93025", "対象外": "6C8EF5", "未確認": "8A9BB5"}
    ws["A1"] = "ソフトウェア品質チェック項目表（出荷チェックシート）"
    ws["A1"].font = Font(size=14, bold=True)
    ws["A3"] = "■ 基本情報"
    ws["A3"].font = Font(bold=True)
    info = [("案件名／顧客名", f"{c['system']}／{c['customer']}", "出荷予定日", c["due_date"]),
            ("担当営業", c["sales"], "担当システム", c["engineer"]),
            ("品質サポート担当", c["inspector"], "チェック実施日", today()),
            ("対象ソフト種別", c["soft_type"], "総合判定", _verdict(checks))]
    for i, (a, b_, cc, d) in enumerate(info, start=4):
        ws.cell(i, 1, a).fill = head
        ws.merge_cells(start_row=i, start_column=2, end_row=i, end_column=3)
        ws.cell(i, 2, b_)
        ws.cell(i, 4, cc).fill = head
        ws.merge_cells(start_row=i, start_column=5, end_row=i, end_column=6)
        ws.cell(i, 5, d)
        for col in range(1, 7):
            ws.cell(i, col).border = bd
    ws.cell(9, 1, "集計").font = Font(bold=True)
    for j, r in enumerate(RESULTS):
        ws.cell(9, 2 + j, f"{r}: {cnt[r]} 件")
    for j, h in enumerate(["No", "チェック区分", "確認項目", "判定", "確認日・担当", "備考・不具合内容"], start=1):
        cell = ws.cell(11, j, h)
        cell.font, cell.fill, cell.border = Font(bold=True), head, bd
    for i, k in enumerate(checks, start=12):
        for j, val in enumerate([k["no"], k["category"], k["item"], k["result"], k["checked"], k["remarks"]], start=1):
            cell = ws.cell(i, j, val)
            cell.border = bd
            cell.alignment = Alignment(wrap_text=True, vertical="center")
        ws.cell(i, 4).font = Font(bold=True, color=colors[k["result"]])
    last = len(checks) + 13
    ws.cell(last, 1, "検品回数")
    ws.cell(last, 2, f"第{c['round_no']}回")
    ws.cell(last + 1, 1, "承認者")
    ws.cell(last + 1, 2, c["approver"] or "")
    ws.cell(last + 1, 4, "承認年月日")
    ws.cell(last + 1, 5, c["approved_date"] or "")
    for col, w in zip("ABCDEF", (6, 24, 58, 10, 20, 36)):
        ws.column_dimensions[col].width = w
    if progs:
        ps = wb.create_sheet("プログラム確認")
        for j, h in enumerate(["No", "メニュー", "プログラム名", "区分", "判定", "確認日・担当", "備考"], start=1):
            cell = ps.cell(1, j, h)
            cell.font, cell.fill, cell.border = Font(bold=True), head, bd
        for i, p in enumerate(progs, start=2):
            for j, val in enumerate([p["seq"], p["menu"], p["name"], p["ptype"], p["result"], p["checked"], p["remarks"]], 1):
                ps.cell(i, j, val).border = bd
            ps.cell(i, 5).font = Font(bold=True, color=colors[p["result"]])
        for col, w in zip("ABCDEFG", (6, 20, 32, 14, 10, 20, 36)):
            ps.column_dimensions[col].width = w
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return send_file(buf, as_attachment=True, download_name=f"出荷チェックシート_{c['customer']}_{c['system']}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


# ---------------------------------------------------------------- プログラムメニューリスト（1本ずつ確認）
@app.put("/api/cases/<int:cid>/programs")
@login_required
def save_programs(cid):
    c = get_case(cid)
    b = body()
    check_version(c, b)
    if c["status"] in LOCKED:
        raise ApiError(LOCK_MSG)
    db = get_db()
    old = {r["id"]: dict(r) for r in db.execute("SELECT * FROM programs WHERE case_id=?", (cid,))}
    rows = []
    for i, r in enumerate(b.get("programs", []), start=1):
        name = (r.get("name") or "").strip()
        if not name:
            continue
        res = r.get("result") or "未確認"
        if res not in RESULTS:
            raise ApiError(f"{name} の判定が不正です。")
        rows.append({"id": r.get("id") if r.get("id") in old else None, "seq": i, "menu": (r.get("menu") or "").strip(),
                     "name": name, "ptype": (r.get("ptype") or "").strip(), "result": res,
                     "checked": (r.get("checked") or "").strip(), "remarks": (r.get("remarks") or "").strip()})
    keep = {r["id"] for r in rows if r["id"]}
    struct = keep != set(old) or any(not r["id"] or any(r[k] != old[r["id"]][k] for k in ("menu", "name", "ptype", "seq"))
                                     for r in rows)
    results = any((r["result"], r["checked"], r["remarks"]) !=
                  ((old[r["id"]]["result"], old[r["id"]]["checked"], old[r["id"]]["remarks"]) if r["id"] else ("未確認", "", ""))
                  for r in rows)
    if struct:
        if c["status"] not in ("検品依頼", "検品中", "差し戻し"):
            raise ApiError("この状況ではプログラムの追加・削除はできません。")
        require_role(SALES, DEV, QA)
    if results:
        if c["status"] != "検品中":
            raise ApiError("プログラムの判定は「検品中」の間だけ入力できます。")
        require_role(QA)
        require_inspector(c)
    if not struct and not results:
        return jsonify(ok=True)
    for pid in set(old) - keep:
        db.execute("DELETE FROM programs WHERE id=?", (pid,))
    for r in rows:
        vals = [r[k] for k in ("seq", "menu", "name", "ptype", "result", "checked", "remarks")]
        if r["id"]:
            db.execute("UPDATE programs SET seq=?,menu=?,name=?,ptype=?,result=?,checked=?,remarks=? WHERE id=?",
                       vals + [r["id"]])
        else:
            db.execute("INSERT INTO programs(case_id,seq,menu,name,ptype,result,checked,remarks) VALUES(?,?,?,?,?,?,?,?)",
                       [cid] + vals)
    ng = sum(r["result"] == "NG" for r in rows)
    ok = sum(r["result"] == "OK" for r in rows)
    record(cid, "プログラム確認", f"{len(old)}本", f"{len(rows)}本（OK {ok}／NG {ng}）")
    touch(cid)
    log(f"案件「{c['system']}」のプログラム確認を更新しました。")
    db.commit()
    return jsonify(ok=True)


@app.post("/api/programs/parse")
@login_required
def parse_programs():
    """Excel / CSV のプログラムメニューリストを読み取り、行データとして返す（保存は画面側で行う）。"""
    f = request.files.get("file")
    if not f or not f.filename:
        raise ApiError("ファイルを選択してください。")
    ext = os.path.splitext(f.filename)[1].lower()
    raw = f.read()
    if ext in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook

        ws = load_workbook(io.BytesIO(raw), read_only=True, data_only=True).worksheets[0]
        table = [["" if v is None else str(v).strip() for v in row] for row in ws.iter_rows(values_only=True)]
    elif ext in (".csv", ".txt"):
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp932", errors="replace")
        table = [[v.strip() for v in row] for row in csv.reader(io.StringIO(text), delimiter="\t" if "\t" in text else ",")]
    else:
        raise ApiError("Excel（.xlsx）または CSV ファイルを選択してください。")
    table = [row for row in table if any(row)]
    if table and any(k in "".join(table[0]) for k in ("プログラム", "名称", "メニュー")):
        table = table[1:]
    out = []
    for row in table:
        cells = list(row)
        while cells and cells[-1] == "":
            cells.pop()
        if len(cells) > 1 and cells[0].isdigit():      # 先頭の連番列は無視
            cells = cells[1:]
        if len(cells) == 1:
            out.append({"menu": "", "name": cells[0], "ptype": ""})
        elif len(cells) == 2:
            out.append({"menu": cells[0], "name": cells[1], "ptype": ""})
        elif cells:
            out.append({"menu": cells[0], "name": cells[1], "ptype": cells[2]})
    return jsonify(programs=[p for p in out if p["name"]][:1000])


# ---------------------------------------------------------------- タスク
def _not_shipped(c):
    if c["status"] == "出荷承認":
        raise ApiError(LOCK_MSG)


@app.post("/api/cases/<int:cid>/tasks")
@login_required
def add_task(cid):
    c = get_case(cid)
    _not_shipped(c)
    b = body()
    name = (b.get("name") or "").strip()
    if not name:
        raise ApiError("タスク名を入力してください。")
    db = get_db()
    db.execute("INSERT INTO tasks(case_id,name,due_date) VALUES(?,?,?)", (cid, name, b.get("due_date") or ""))
    record(cid, "タスク追加", "", f"{name}（期限 {b.get('due_date') or '－'}）")
    log(f"案件「{c['system']}」にタスク「{name}」を追加しました。")
    db.commit()
    return jsonify(ok=True)


@app.delete("/api/tasks/<int:tid>")
@login_required
def delete_task(tid):
    db = get_db()
    t = db.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
    if t:
        _not_shipped(get_case(t["case_id"]))
        db.execute("DELETE FROM tasks WHERE id=?", (tid,))
        record(t["case_id"], "タスク削除", t["name"], "")
        db.commit()
    return jsonify(ok=True)


# ---------------------------------------------------------------- 添付ファイル
@app.post("/api/cases/<int:cid>/attachments")
@login_required
def upload(cid):
    c = get_case(cid)
    _not_shipped(c)
    f = request.files.get("file")
    if not f or not f.filename:
        raise ApiError("ファイルを選択してください。")
    ext = os.path.splitext(f.filename)[1].lower()[:10]
    stored = uuid.uuid4().hex + ext
    path = os.path.join(config.UPLOAD_DIR, stored)
    f.save(path)
    db = get_db()
    name = os.path.basename(f.filename)
    db.execute("INSERT INTO attachments(case_id,filename,stored_name,size,uploaded_by,uploaded_at) VALUES(?,?,?,?,?,?)",
               (cid, name, stored, os.path.getsize(path), me(), now()))
    record(cid, "添付ファイル追加", "", name)
    log(f"案件「{c['system']}」にファイル「{name}」を添付しました。")
    db.commit()
    return jsonify(ok=True)


@app.get("/api/attachments/<int:aid>")
@login_required
def download(aid):
    a = get_db().execute(
        "SELECT a.* FROM attachments a JOIN cases c ON c.id=a.case_id "
        "WHERE a.id=? AND c.deleted_at=''", (aid,)).fetchone()
    if not a:
        raise ApiError("ファイルが見つかりません。", 404)
    return send_file(os.path.join(config.UPLOAD_DIR, a["stored_name"]), as_attachment=True, download_name=a["filename"])


@app.delete("/api/attachments/<int:aid>")
@login_required
def delete_attachment(aid):
    db = get_db()
    a = db.execute("SELECT * FROM attachments WHERE id=?", (aid,)).fetchone()
    if a:
        _not_shipped(get_case(a["case_id"]))
        if a["uploaded_by"] != me() and g.user["role"] != ADMIN:
            raise ApiError("添付ファイルを削除できるのは、登録した本人か管理者だけです。", 403)
        p = os.path.join(config.UPLOAD_DIR, a["stored_name"])
        if os.path.exists(p):
            os.remove(p)
        db.execute("DELETE FROM attachments WHERE id=?", (aid,))
        record(a["case_id"], "添付ファイル削除", a["filename"], "")
        db.commit()
    return jsonify(ok=True)


# ---------------------------------------------------------------- メール通知（手動の再送）
@app.post("/api/cases/<int:cid>/notify")
@login_required
def notify_manual(cid):
    c = get_case(cid)
    kind = body().get("kind", "")
    if kind not in notifier.KINDS:
        raise ApiError("通知の種類が不正です。")
    if c["status"] not in notifier.ALLOWED_STATUS[kind]:
        raise ApiError(f"状況が「{c['status']}」の案件には「{kind}」通知を送れません。")
    r = notify(c, kind, auto=False)
    log(f"案件「{c['system']}」の{kind}通知を作成しました。")
    get_db().commit()
    return jsonify(r | {"mails": g.get("mails", [])})


# ---------------------------------------------------------------- 品質分析
@app.get("/api/analytics")
@login_required
def analytics():
    db = get_db()
    rounds = [dict(r) for r in db.execute(
        "SELECT r.*, c.engineer, c.system, c.customer FROM rounds r JOIN cases c ON c.id=r.case_id "
        "WHERE c.deleted_at='' ORDER BY r.ts")]
    total = len(rounds)
    back = [r for r in rounds if r["result"] == "差し戻し"]
    firsts = [r for r in rounds if r["round_no"] == 1]
    days = []
    for r in rounds:
        if r["started_at"]:
            try:
                days.append((datetime.fromisoformat(r["ts"]) - datetime.fromisoformat(r["started_at"])).total_seconds() / 86400)
            except ValueError:
                pass
    lead = []
    for r in db.execute("""SELECT c.created_at, MAX(h.ts) AS ts FROM cases c JOIN changes h ON h.case_id=c.id
                           WHERE c.deleted_at='' AND c.status='出荷承認' AND h.field='状況'
                           AND h.new='出荷承認' GROUP BY c.id"""):
        try:
            lead.append((datetime.fromisoformat(r["ts"]) - datetime.fromisoformat(r["created_at"])).total_seconds() / 86400)
        except (TypeError, ValueError):
            pass
    ng = {}
    for r in rounds:
        for k in json.loads(r["checks_json"]):
            if k["result"] == "NG":
                key = f"No.{k['no']} {k['category'].split('｜')[-1]}：{k['item']}"
                ng[key] = ng.get(key, 0) + 1
        for p in json.loads(r["programs_json"]):
            if p["result"] == "NG":
                key = f"プログラム：{p['name']}"
                ng[key] = ng.get(key, 0) + 1

    def group(keyf):
        out = {}
        for r in rounds:
            for k in keyf(r):
                o = out.setdefault(k or "未設定", [0, 0])
                o[0] += 1
                o[1] += r["result"] == "差し戻し"
        return sorted(([k, v[0], v[1]] for k, v in out.items()), key=lambda x: (-x[2], -x[1]))

    y, m = date.today().year, date.today().month
    monthly = []
    for i in range(5, -1, -1):
        mm, yy = m - i, y
        while mm <= 0:
            mm, yy = mm + 12, yy - 1
        ym = f"{yy:04d}-{mm:02d}"
        rs = [r for r in rounds if r["ts"].startswith(ym)]
        monthly.append([f"{mm}月", sum(r["result"] == "合格" for r in rs), sum(r["result"] == "差し戻し" for r in rs)])
    avg = lambda xs: round(sum(xs) / len(xs), 1) if xs else None  # noqa: E731
    return jsonify(
        summary={"rounds": total, "pass": total - len(back), "sendback": len(back),
                 "sendback_rate": round(len(back) / total * 100, 1) if total else None,
                 "first_pass_rate": round(sum(r["result"] == "合格" for r in firsts) / len(firsts) * 100, 1) if firsts else None,
                 "avg_inspect_days": avg(days), "avg_lead_days": avg(lead)},
        ng_items=sorted(ng.items(), key=lambda x: -x[1])[:10],
        by_engineer=group(lambda r: [r["engineer"]]),
        by_inspector=group(lambda r: split_names(r["inspector"])),
        monthly=monthly,
        recent=[{k: r[k] for k in ("customer", "system", "round_no", "result", "inspector", "defect", "ts")}
                for r in reversed(back[-10:])])


# ---------------------------------------------------------------- チェック項目マスタ（管理者）
@app.put("/api/check-master")
@login_required
def save_master():
    require_role(ADMIN)
    items = body().get("items", [])
    db = get_db()
    old = {r["id"]: dict(r) for r in db.execute("SELECT * FROM check_master")}
    seen, rows = set(), []
    for r in items:
        try:
            no = int(r.get("no"))
        except (TypeError, ValueError):
            raise ApiError("No は数字で入力してください。")
        cat, item = (r.get("category") or "").strip(), (r.get("item") or "").strip()
        if no <= 0 or not cat or not item:
            raise ApiError("No・チェック区分・確認項目は必須です。")
        if no in seen:
            raise ApiError(f"No.{no} が重複しています。")
        seen.add(no)
        kind = r.get("kind") if r.get("kind") in CHECK_KINDS else "検品"
        st = r.get("soft_type") if r.get("soft_type") in CHECK_TARGETS else "共通"
        rid = r.get("id") if r.get("id") in old else None
        auto = old[rid]["auto_key"] if rid else ""
        active = 1 if (r.get("active", True) or auto) else 0
        rows.append((rid, no, cat, item, "承認出荷" if auto else kind, auto, st, active))
    keep = {r[0] for r in rows if r[0]}
    for rid in set(old) - keep:
        if old[rid]["auto_key"]:
            raise ApiError(f"No.{old[rid]['no']} は業務操作と連動する項目のため削除できません（文言の変更は可能）。")
        db.execute("DELETE FROM check_master WHERE id=?", (rid,))
    for rid, *vals in rows:
        if rid:
            db.execute("UPDATE check_master SET no=?,category=?,item=?,kind=?,auto_key=?,soft_type=?,active=? WHERE id=?",
                       vals + [rid])
        else:
            db.execute("INSERT INTO check_master(no,category,item,kind,auto_key,soft_type,active) VALUES(?,?,?,?,?,?,?)", vals)
    log("チェック項目マスタを更新しました（今後登録する案件から適用）。")
    db.commit()
    return jsonify(ok=True)


# ---------------------------------------------------------------- 会社ロゴ（管理者）
@app.post("/api/logo")
@login_required
def upload_logo():
    require_role(ADMIN)
    f = request.files.get("file")
    if not f or not f.filename:
        raise ApiError("画像ファイルを選択してください。")
    err = logo.save(f.filename, f.read())
    if err:
        raise ApiError(err)
    log("会社ロゴを変更しました。")
    get_db().commit()
    return jsonify(ok=True, logo_ver=logo.version())


@app.delete("/api/logo")
@login_required
def delete_logo():
    require_role(ADMIN)
    logo.delete()
    log("会社ロゴを初期表示（文字）に戻しました。")
    get_db().commit()
    return jsonify(ok=True)


# ---------------------------------------------------------------- バックアップ（管理者）
@app.get("/api/backups")
@login_required
def backups():
    require_role(ADMIN)
    return jsonify(backups=[{k: b[k] for k in ("name", "size", "ts")} for b in backup.list_backups()],
                   dir=config.BACKUP_DIR, keep=config.BACKUP_KEEP, enabled=config.BACKUP_ENABLED)


@app.post("/api/backups")
@login_required
def backup_now():
    require_role(ADMIN)
    path = backup.run_backup()
    log("手動バックアップを作成しました。")
    get_db().commit()
    return jsonify(ok=True, path=path)


# ---------------------------------------------------------------- ユーザー管理（管理者）
def _user_values(b: dict, new: bool) -> dict:
    v = {k: (b.get(k) or "").strip() for k in ("login_id", "name", "role", "email")}
    if not v["login_id"] or not v["name"]:
        raise ApiError("ログインIDと氏名を入力してください。")
    if v["role"] not in ROLES:
        raise ApiError("役割が不正です。")
    v["active"] = 1 if b.get("active", True) else 0
    pw = b.get("password") or ""
    if new and not pw:
        pw = "password"
    if pw:                                   # 管理者が設定したパスワードは仮パスワード扱い
        v["password_hash"] = generate_password_hash(pw)
        v["must_change"] = 1
    v["failed_count"], v["locked_until"] = 0, ""   # 保存時にロックも解除
    return v


@app.post("/api/users")
@login_required
def create_user():
    require_role(ADMIN)
    v = _user_values(body(), True)
    db = get_db()
    if db.execute("SELECT 1 FROM users WHERE login_id=?", (v["login_id"],)).fetchone():
        raise ApiError("そのログインIDは既に使われています。")
    v["created_at"] = now()
    db.execute(f"INSERT INTO users({','.join(v)}) VALUES({','.join('?' * len(v))})", list(v.values()))
    log(f"ユーザー「{v['name']}」を追加しました。")
    db.commit()
    return jsonify(ok=True)


@app.put("/api/users/<int:uid>")
@login_required
def update_user(uid):
    require_role(ADMIN)
    v = _user_values(body(), False)
    db = get_db()
    if db.execute("SELECT 1 FROM users WHERE login_id=? AND id<>?", (v["login_id"], uid)).fetchone():
        raise ApiError("そのログインIDは既に使われています。")
    if uid == g.user["id"] and (not v["active"] or v["role"] != ADMIN):
        raise ApiError("自分自身の管理者権限・有効状態は変更できません。")
    if uid == g.user["id"]:
        v.pop("must_change", None)
    db.execute(f"UPDATE users SET {','.join(k + '=?' for k in v)} WHERE id=?", list(v.values()) + [uid])
    log(f"ユーザー「{v['name']}」を更新しました。")
    db.commit()
    return jsonify(ok=True)


# ----------------------------------------------------------------
init_db()

if __name__ == "__main__":
    import scheduler

    if not config.DEBUG or os.environ.get("WERKZEUG_RUN_MAIN") == "true":
        scheduler.start()
    print(f" * 品質管理出荷チェックシステム（開発用）  http://{config.HOST}:{config.PORT}")
    app.run(host=config.HOST, port=config.PORT, debug=config.DEBUG)
