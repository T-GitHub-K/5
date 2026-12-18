"""品質管理出荷チェックシステム（Flask + SQLite）

起動:  python app.py   →  http://127.0.0.1:5000
"""
import io
import os
import uuid
from datetime import date
from functools import wraps
from urllib.parse import quote

from flask import Flask, g, jsonify, render_template, request, send_file, session
from werkzeug.security import check_password_hash, generate_password_hash

import config
from database import (APPROVER_ROLES, CHECK_ITEMS, DEFAULT_PASSWORD, RESULTS, ROLES, STATUSES,
                      add_checks, close_db, get_db, init_db, now)
from mailer import send_mail, smtp_enabled

app = Flask(__name__)
app.config.update(SECRET_KEY=config.SECRET_KEY, MAX_CONTENT_LENGTH=config.MAX_UPLOAD_MB * 1024 * 1024)
app.json.ensure_ascii = False
app.teardown_appcontext(close_db)

CASE_FIELDS = ["customer", "system", "sales", "engineer", "inspector", "amount", "priority",
               "order_date", "due_date", "soft_type", "version", "notes", "defect"]
CHECKED_SECTIONS = ("A.", "B.")  # 検品完了の前に全て確認が必要な区分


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
        g.user = u
        return f(*a, **kw)

    return wrap


def require_role(*roles):
    if g.user["role"] not in roles:
        raise ApiError(f"この操作は「{'・'.join(roles)}」のみ実行できます。", 403)


def log(msg: str):
    get_db().execute("INSERT INTO activity(ts,user,message) VALUES(?,?,?)", (now(), g.user["name"], msg))


def get_case(cid: int):
    c = get_db().execute("SELECT * FROM cases WHERE id=?", (cid,)).fetchone()
    if not c:
        raise ApiError("案件が見つかりません。", 404)
    return c


def mark_check(cid: int, no: int, result: str = "OK"):
    """業務操作に連動してチェックシート（C区分）を自動記録する（未確認の場合のみ）。"""
    get_db().execute(
        "UPDATE case_checks SET result=?, checked=? WHERE case_id=? AND no=? AND result='未確認'",
        (result, f"{today()} {g.user['name']}", cid, no),
    )


CASE_SQL = """
SELECT c.*,
  (SELECT COUNT(*) FROM case_checks k WHERE k.case_id=c.id AND k.result='OK')    AS cnt_ok,
  (SELECT COUNT(*) FROM case_checks k WHERE k.case_id=c.id AND k.result='NG')    AS cnt_ng,
  (SELECT COUNT(*) FROM case_checks k WHERE k.case_id=c.id AND k.result='未確認') AS cnt_un,
  (SELECT COUNT(*) FROM case_checks k WHERE k.case_id=c.id AND k.result='対象外') AS cnt_na
FROM cases c
"""


def case_list():
    return [dict(r) for r in get_db().execute(CASE_SQL + " ORDER BY c.due_date")]


# ---------------------------------------------------------------- 画面
@app.get("/")
def index():
    return render_template("index.html", brand=config.COMPANY_BRAND, company=config.COMPANY_NAME)


# ---------------------------------------------------------------- 認証
@app.post("/api/login")
def login():
    b = body()
    u = get_db().execute("SELECT * FROM users WHERE login_id=? AND active=1",
                         ((b.get("login_id") or "").strip(),)).fetchone()
    if not u or not check_password_hash(u["password_hash"], b.get("password") or ""):
        raise ApiError("ログインIDまたはパスワードが正しくありません。", 401)
    session.clear()
    session["uid"] = u["id"]
    g.user = u
    log(f"{u['name']}さんがログインしました。")
    get_db().commit()
    return jsonify(ok=True)


@app.post("/api/logout")
def logout():
    session.clear()
    return jsonify(ok=True)


@app.post("/api/password")
@login_required
def change_password():
    b = body()
    if not check_password_hash(g.user["password_hash"], b.get("current") or ""):
        raise ApiError("現在のパスワードが正しくありません。")
    new = b.get("new") or ""
    if len(new) < 6:
        raise ApiError("新しいパスワードは6文字以上にしてください。")
    get_db().execute("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(new), g.user["id"]))
    get_db().commit()
    return jsonify(ok=True)


# ---------------------------------------------------------------- 一括取得
@app.get("/api/bootstrap")
@login_required
def bootstrap():
    db = get_db()
    me = {k: g.user[k] for k in ("id", "login_id", "name", "role", "email")}
    tasks = [dict(r) for r in db.execute(
        "SELECT t.*, c.status, c.customer, c.system, c.engineer FROM tasks t JOIN cases c ON c.id=t.case_id ORDER BY t.due_date")]
    logs = [dict(r) for r in db.execute("SELECT * FROM activity ORDER BY id DESC LIMIT 10")]
    # 直近6か月の受注金額（受注日ベース）
    y, m = date.today().year, date.today().month
    sales = []
    for i in range(5, -1, -1):
        mm, yy = m - i, y
        while mm <= 0:
            mm, yy = mm + 12, yy - 1
        ym = f"{yy:04d}-{mm:02d}"
        total = db.execute("SELECT COALESCE(SUM(amount),0) FROM cases WHERE substr(order_date,1,7)=?", (ym,)).fetchone()[0]
        sales.append([f"{mm}月", total])
    cols = "id,login_id,name,role,email,active" if g.user["role"] == "管理者" else "id,name,role"
    users = [dict(r) for r in db.execute(f"SELECT {cols} FROM users ORDER BY id")]
    return jsonify(me=me, cases=case_list(), tasks=tasks, log=logs, sales=sales, users=users,
                   statuses=STATUSES, results=RESULTS, roles=ROLES, smtp=smtp_enabled(),
                   company=config.COMPANY_NAME)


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
    v["inspector"] = v["inspector"].replace(",", "、")
    return v


@app.post("/api/cases")
@login_required
def create_case():
    v = _case_values(body())
    if not v["soft_type"]:
        v["soft_type"] = "パッケージ・カスタマイズ"
    db = get_db()
    ts = now()
    cur = db.execute(
        f"INSERT INTO cases({','.join(CASE_FIELDS)},status,created_by,created_at,updated_at) "
        f"VALUES({','.join('?' * len(CASE_FIELDS))},'検品依頼',?,?,?)",
        [v[f] for f in CASE_FIELDS] + [g.user["name"], ts, ts])
    cid = cur.lastrowid
    add_checks(db, cid)
    db.execute("INSERT INTO tasks(case_id,name,due_date) VALUES(?,?,?)", (cid, "受入検査", v["due_date"]))
    log(f"案件「{v['system']}」を追加しました。")
    db.commit()
    return jsonify(id=cid)


@app.get("/api/cases/<int:cid>")
@login_required
def case_detail(cid):
    db = get_db()
    c = db.execute(CASE_SQL + " WHERE c.id=?", (cid,)).fetchone()
    if not c:
        raise ApiError("案件が見つかりません。", 404)
    q = lambda sql: [dict(r) for r in db.execute(sql, (cid,))]  # noqa: E731
    return jsonify(case=dict(c),
                   checks=q("SELECT * FROM case_checks WHERE case_id=? ORDER BY no"),
                   tasks=q("SELECT * FROM tasks WHERE case_id=? ORDER BY due_date"),
                   attachments=q("SELECT * FROM attachments WHERE case_id=? ORDER BY id"),
                   notifications=q("SELECT * FROM notifications WHERE case_id=? ORDER BY id DESC"))


@app.put("/api/cases/<int:cid>")
@login_required
def update_case(cid):
    c = get_case(cid)
    v = _case_values(body(), dict(c))
    db = get_db()
    db.execute(f"UPDATE cases SET {','.join(f + '=?' for f in CASE_FIELDS)}, updated_at=? WHERE id=?",
               [v[f] for f in CASE_FIELDS] + [now(), cid])
    log(f"案件「{v['system']}」の基本情報を更新しました。")
    db.commit()
    return jsonify(ok=True)


@app.delete("/api/cases/<int:cid>")
@login_required
def delete_case(cid):
    require_role("管理者")
    c = get_case(cid)
    db = get_db()
    for a in db.execute("SELECT stored_name FROM attachments WHERE case_id=?", (cid,)):
        p = os.path.join(config.UPLOAD_DIR, a["stored_name"])
        if os.path.exists(p):
            os.remove(p)
    db.execute("DELETE FROM cases WHERE id=?", (cid,))
    log(f"案件「{c['system']}」を削除しました。")
    db.commit()
    return jsonify(ok=True)


def apply_status(c, new: str):
    if new not in STATUSES:
        raise ApiError("不正な状況です。")
    if new == c["status"]:
        return
    db, cid = get_db(), c["id"]
    if new == "検品中" and not c["inspector"].strip():
        raise ApiError("検品者を入力・保存してから「検品中」にしてください。")
    if new == "検品完了":
        ng = db.execute("SELECT COUNT(*) FROM case_checks WHERE case_id=? AND result='NG'", (cid,)).fetchone()[0]
        if ng:
            raise ApiError(f"チェックシートにNGが{ng}件あります。不具合内容を記録して「差戻し」にしてください。")
        un = db.execute("SELECT COUNT(*) FROM case_checks WHERE case_id=? AND result='未確認' "
                        "AND (category LIKE 'A.%' OR category LIKE 'B.%')", (cid,)).fetchone()[0]
        if un:
            raise ApiError(f"チェックシートのA・B区分に未確認の項目が{un}件あります。")
    if new == "差戻し" and not c["defect"].strip():
        raise ApiError("差戻しの場合は、基本情報の「不具合内容」を入力・保存してください。")
    reset = new not in ("検品完了", "差戻し")
    db.execute("UPDATE cases SET status=?, updated_at=?" +
               (", approved=0, approver='', approved_date=''" if reset else "") + " WHERE id=?",
               (new, now(), cid))
    if new == "検品完了":
        mark_check(cid, 13, "対象外")
        mark_check(cid, 14, "対象外")
        mark_check(cid, 15)
    if new == "差戻し":
        mark_check(cid, 13)
    log(f"案件「{c['system']}」の状況を「{new}」に変更しました。")


@app.post("/api/cases/<int:cid>/status")
@login_required
def change_status(cid):
    apply_status(get_case(cid), body().get("status", ""))
    get_db().commit()
    return jsonify(ok=True)


@app.post("/api/cases/<int:cid>/move")
@login_required
def move_case(cid):
    """カンバンの「次へ」「戻る」。"""
    c = get_case(cid)
    i = STATUSES.index(c["status"]) + (1 if int(body().get("dir", 1)) > 0 else -1)
    if not 0 <= i < len(STATUSES):
        raise ApiError("これ以上移動できません。")
    apply_status(c, STATUSES[i])
    get_db().commit()
    return jsonify(ok=True)


@app.post("/api/cases/<int:cid>/approve")
@login_required
def approve(cid):
    require_role(*APPROVER_ROLES)
    c = get_case(cid)
    b = body()
    name, d = (b.get("name") or "").strip(), (b.get("date") or "").strip()
    if not name or not d:
        raise ApiError("承認者氏名と承認年月日を入力してください。")
    if c["status"] not in ("検品完了", "差戻し"):
        raise ApiError("「検品完了」または「差戻し」の案件のみ承認できます。")
    db = get_db()
    db.execute("UPDATE cases SET approved=1, approver=?, approved_date=?, updated_at=? WHERE id=?", (name, d, now(), cid))
    mark_check(cid, 16)
    log(f"案件「{c['system']}」を承認しました。")
    db.commit()
    return jsonify(ok=True)


@app.post("/api/cases/<int:cid>/unapprove")
@login_required
def unapprove(cid):
    require_role(*APPROVER_ROLES)
    c = get_case(cid)
    db = get_db()
    db.execute("UPDATE cases SET approved=0, approver='', approved_date='', updated_at=? WHERE id=?", (now(), cid))
    log(f"案件「{c['system']}」の承認を取り消しました。")
    db.commit()
    return jsonify(ok=True)


@app.post("/api/cases/<int:cid>/printed")
@login_required
def printed(cid):
    c = get_case(cid)
    if c["approved"]:
        mark_check(cid, 17)
        log(f"案件「{c['system']}」の出荷承認書を印刷しました。")
        get_db().commit()
    return jsonify(ok=True)


# ---------------------------------------------------------------- チェックシート
@app.put("/api/cases/<int:cid>/checks")
@login_required
def save_checks(cid):
    c = get_case(cid)
    db = get_db()
    for r in body().get("checks", []):
        res = r.get("result", "未確認")
        if res not in RESULTS:
            raise ApiError(f"No.{r.get('no')} の判定が不正です。")
        db.execute("UPDATE case_checks SET result=?, checked=?, remarks=? WHERE case_id=? AND no=?",
                   (res, (r.get("checked") or "").strip(), (r.get("remarks") or "").strip(), cid, int(r.get("no", 0))))
    log(f"案件「{c['system']}」のチェックシートを更新しました。")
    db.commit()
    return jsonify(ok=True)


def _verdict(checks) -> str:
    if any(k["result"] == "NG" for k in checks):
        return "NG（差戻し）"
    if any(k["result"] == "未確認" and k["category"].startswith(CHECKED_SECTIONS) for k in checks):
        return "未完了"
    return "合格"


@app.get("/api/cases/<int:cid>/checks.xlsx")
@login_required
def export_checks(cid):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    c = get_case(cid)
    checks = [dict(r) for r in get_db().execute("SELECT * FROM case_checks WHERE case_id=? ORDER BY no", (cid,))]
    cnt = {r: sum(1 for k in checks if k["result"] == r) for r in RESULTS}
    wb = Workbook()
    ws = wb.active
    ws.title = "出荷チェックシート"
    thin = Side(style="thin", color="9FB3CF")
    bd = Border(left=thin, right=thin, top=thin, bottom=thin)
    head = PatternFill("solid", fgColor="E8F1FD")
    ws["A1"] = "ソフトウェア品質チェック項目表（出荷チェックシート）"
    ws["A1"].font = Font(size=14, bold=True)
    ws["A3"] = "■ 基本情報"
    ws["A3"].font = Font(bold=True)
    info = [
        ("案件名／顧客名", f"{c['system']}／{c['customer']}", "出荷予定日", c["due_date"]),
        ("担当営業", c["sales"], "担当システム", c["engineer"]),
        ("品質サポート担当", c["inspector"], "チェック実施日", today()),
        ("対象ソフト種別", c["soft_type"], "総合判定", _verdict(checks)),
    ]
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
    hdr = ["No", "チェック区分", "確認項目", "判定", "確認日・担当", "備考・不具合内容"]
    for j, h in enumerate(hdr, start=1):
        cell = ws.cell(11, j, h)
        cell.font, cell.fill, cell.border = Font(bold=True), head, bd
    colors = {"OK": "1E9E57", "NG": "D93025", "対象外": "6C8EF5", "未確認": "8A9BB5"}
    for i, k in enumerate(checks, start=12):
        for j, val in enumerate([k["no"], k["category"], k["item"], k["result"], k["checked"], k["remarks"]], start=1):
            cell = ws.cell(i, j, val)
            cell.border = bd
            cell.alignment = Alignment(wrap_text=True, vertical="center")
        ws.cell(i, 4).font = Font(bold=True, color=colors[k["result"]])
    ws.cell(len(checks) + 13, 1, "承認者")
    ws.cell(len(checks) + 13, 2, c["approver"] or "")
    ws.cell(len(checks) + 13, 4, "承認年月日")
    ws.cell(len(checks) + 13, 5, c["approved_date"] or "")
    for col, w in zip("ABCDEF", (6, 24, 58, 10, 20, 36)):
        ws.column_dimensions[col].width = w
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return send_file(buf, as_attachment=True, download_name=f"出荷チェックシート_{c['customer']}_{c['system']}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


# ---------------------------------------------------------------- タスク
@app.post("/api/cases/<int:cid>/tasks")
@login_required
def add_task(cid):
    c = get_case(cid)
    b = body()
    name = (b.get("name") or "").strip()
    if not name:
        raise ApiError("タスク名を入力してください。")
    db = get_db()
    db.execute("INSERT INTO tasks(case_id,name,due_date) VALUES(?,?,?)", (cid, name, b.get("due_date") or ""))
    log(f"案件「{c['system']}」にタスク「{name}」を追加しました。")
    db.commit()
    return jsonify(ok=True)


@app.delete("/api/tasks/<int:tid>")
@login_required
def delete_task(tid):
    db = get_db()
    db.execute("DELETE FROM tasks WHERE id=?", (tid,))
    db.commit()
    return jsonify(ok=True)


# ---------------------------------------------------------------- 添付ファイル（プログラムメニューリスト等）
@app.post("/api/cases/<int:cid>/attachments")
@login_required
def upload(cid):
    c = get_case(cid)
    f = request.files.get("file")
    if not f or not f.filename:
        raise ApiError("ファイルを選択してください。")
    ext = os.path.splitext(f.filename)[1].lower()[:10]
    stored = uuid.uuid4().hex + ext
    path = os.path.join(config.UPLOAD_DIR, stored)
    f.save(path)
    db = get_db()
    db.execute("INSERT INTO attachments(case_id,filename,stored_name,size,uploaded_by,uploaded_at) VALUES(?,?,?,?,?,?)",
               (cid, os.path.basename(f.filename), stored, os.path.getsize(path), g.user["name"], now()))
    log(f"案件「{c['system']}」にファイル「{f.filename}」を添付しました。")
    db.commit()
    return jsonify(ok=True)


@app.get("/api/attachments/<int:aid>")
@login_required
def download(aid):
    a = get_db().execute("SELECT * FROM attachments WHERE id=?", (aid,)).fetchone()
    if not a:
        raise ApiError("ファイルが見つかりません。", 404)
    return send_file(os.path.join(config.UPLOAD_DIR, a["stored_name"]), as_attachment=True, download_name=a["filename"])


@app.delete("/api/attachments/<int:aid>")
@login_required
def delete_attachment(aid):
    db = get_db()
    a = db.execute("SELECT * FROM attachments WHERE id=?", (aid,)).fetchone()
    if a:
        p = os.path.join(config.UPLOAD_DIR, a["stored_name"])
        if os.path.exists(p):
            os.remove(p)
        db.execute("DELETE FROM attachments WHERE id=?", (aid,))
        db.commit()
    return jsonify(ok=True)


# ---------------------------------------------------------------- メール通知
@app.post("/api/cases/<int:cid>/notify")
@login_required
def notify(cid):
    c = get_case(cid)
    kind = body().get("kind", "")
    if kind not in ("差戻し", "出荷承認", "検品依頼"):
        raise ApiError("通知の種類が不正です。")
    if kind == "差戻し" and c["status"] != "差戻し":
        raise ApiError("状況が「差戻し」の案件のみ差戻し通知を送れます。")
    if kind == "出荷承認" and not c["approved"]:
        raise ApiError("承認済みの案件のみ出荷承認通知を送れます。")
    names = [c["sales"], c["engineer"]]
    if kind == "出荷承認":
        names += c["inspector"].split("、")
    if kind == "検品依頼" and c["inspector"].strip():
        names = c["inspector"].split("、")
    names = list(dict.fromkeys(n.strip() for n in names if n and n.strip()))
    db = get_db()
    ph = ",".join("?" * len(names)) or "''"
    addrs = [r["email"] for r in db.execute(
        "SELECT email FROM users WHERE email<>'' AND name IN (" + ph + ")", names)]
    subject = f"【{kind}】{c['customer']}／{c['system']}"
    lines = [f"{'、'.join(names)} 様", "", f"下記案件について「{kind}」のご連絡です。", "",
             f"お客様名　：{c['customer']}", f"システム名：{c['system']}", f"見込み金額：{c['amount']:,}円",
             f"納入日　　：{c['due_date']}", f"状況　　　：{c['status']}"]
    if kind == "差戻し":
        lines += ["", "■ 不具合内容", c["defect"], "", "修正後、再度「検品依頼」として登録してください。"]
    if kind == "出荷承認":
        lines += [f"承認者　　：{c['approver']}", f"承認年月日：{c['approved_date']}", "",
                  "出荷承認書を添付します。出荷・納品作業へ移行してください。"]
    lines += ["", f"送信者：{g.user['name']}（品質管理出荷チェックシステム）"]
    text = "\n".join(lines)
    ok, result = send_mail(addrs, subject, text)
    db.execute("INSERT INTO notifications(case_id,kind,to_names,to_addrs,subject,body,result,sent_by,ts) "
               "VALUES(?,?,?,?,?,?,?,?,?)",
               (cid, kind, "、".join(names), ", ".join(addrs), subject, text, result, g.user["name"], now()))
    if kind == "差戻し":
        mark_check(cid, 14)
    if kind == "出荷承認":
        mark_check(cid, 18)
    log(f"案件「{c['system']}」の{kind}通知を作成しました。")
    db.commit()
    mailto = f"mailto:{','.join(addrs)}?subject={quote(subject)}&body={quote(text)}"
    return jsonify(ok=ok, result=result, mailto=mailto)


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
        pw = DEFAULT_PASSWORD
    if pw:
        v["password_hash"] = generate_password_hash(pw)
    return v


@app.post("/api/users")
@login_required
def create_user():
    require_role("管理者")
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
    require_role("管理者")
    v = _user_values(body(), False)
    db = get_db()
    if db.execute("SELECT 1 FROM users WHERE login_id=? AND id<>?", (v["login_id"], uid)).fetchone():
        raise ApiError("そのログインIDは既に使われています。")
    if uid == g.user["id"] and (not v["active"] or v["role"] != "管理者"):
        raise ApiError("自分自身の管理者権限・有効状態は変更できません。")
    db.execute(f"UPDATE users SET {','.join(k + '=?' for k in v)} WHERE id=?", list(v.values()) + [uid])
    log(f"ユーザー「{v['name']}」を更新しました。")
    db.commit()
    return jsonify(ok=True)


# ----------------------------------------------------------------
init_db()

if __name__ == "__main__":
    print(f" * 品質管理出荷チェックシステム  http://{config.HOST}:{config.PORT}")
    app.run(host=config.HOST, port=config.PORT, debug=config.DEBUG)
