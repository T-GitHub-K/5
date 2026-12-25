"""業務ルール・権限・履歴・ログイン対策などの結合テスト（pytest）"""
import io
import os
import sys
import tempfile

import pytest

os.environ["QC_DATA_DIR"] = tempfile.mkdtemp(prefix="qc_test_")
os.environ["QC_BACKUP_DIR"] = tempfile.mkdtemp(prefix="qc_bk_")
os.environ["QC_FORCE_PW_CHANGE"] = "0"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
from app import app  # noqa: E402


@pytest.fixture()
def client():
    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c


def login(c, lid):
    r = c.post("/api/login", json={"login_id": lid, "password": "password"})
    assert r.status_code == 200, r.get_json()


def detail(c, cid):
    return c.get(f"/api/cases/{cid}").get_json()


def status(c, cid, to, **kw):
    return c.post(f"/api/cases/{cid}/status", json={"status": to, **kw})


def new_case(c, **kw):
    login(c, "morishita")
    body = {"customer": "テスト商事", "system": "テストシステム", "sales": "山川", "engineer": "森下",
            "amount": "1000000", "due_date": "2030-01-01"} | kw
    r = c.post("/api/cases", json=body)
    assert r.status_code == 200, r.get_json()
    return r.get_json()["id"]


def pass_all_checks(c, cid):
    d = detail(c, cid)
    for k in d["checks"]:
        if k["kind"] == "検品":
            k["result"] = "OK"
    r = c.put(f"/api/cases/{cid}/checks", json={"checks": d["checks"], "version_no": d["case"]["version_no"]})
    assert r.status_code == 200, r.get_json()


def pass_all_programs(c, cid):
    d = detail(c, cid)
    for program in d["programs"]:
        program["result"] = "OK"
    r = c.put(f"/api/cases/{cid}/programs",
              json={"programs": d["programs"], "version_no": d["case"]["version_no"]})
    assert r.status_code == 200, r.get_json()


def test_login_required(client):
    assert client.get("/api/bootstrap").status_code == 401
    assert client.post("/api/login", json={"login_id": "kawamura", "password": "x"}).status_code == 401


def test_full_flow_with_rounds_and_auto_checks(client):
    cid = new_case(client)
    d = detail(client, cid)
    assert [(p["menu"], p["name"], p["ptype"]) for p in d["programs"]] == [
        ("販売管理", "受注入力", "パッケージ"),
        ("販売管理", "売上計上", "パッケージ"),
        ("販売管理", "請求書発行", "カスタマイズ"),
        ("マスタ", "得意先マスタ保守", "パッケージ"),
        ("月次", "月次締め処理", "カスタマイズ"),
    ]
    assert all(p["result"] == "未確認" for p in d["programs"])
    attachment = client.post(f"/api/cases/{cid}/attachments",
                             data={"file": (io.BytesIO(b"test evidence"), "evidence.txt")},
                             content_type="multipart/form-data")
    assert attachment.status_code == 200
    aid = detail(client, cid)["attachments"][0]["id"]
    d = detail(client, cid)
    assert d["case"]["status"] == "検品依頼" and len(d["checks"]) == 18
    # 開発者は検品開始できない（役割）
    assert status(client, cid, "検品中").status_code == 403
    # 品質サポートが開始 → 自分が担当に自動設定
    login(client, "ishikawa")
    assert status(client, cid, "検品中").status_code == 200
    assert detail(client, cid)["case"]["inspector"] == "石川"
    # 未確認が残っていると合格にできない
    assert status(client, cid, "出荷承認待ち").status_code == 400
    # 他の品質サポート（担当外）はチェックシートを入力できない
    login(client, "fujiwara")
    d = detail(client, cid)
    assert client.put(f"/api/cases/{cid}/checks", json={"checks": d["checks"]}).status_code == 403
    login(client, "ishikawa")
    pass_all_checks(client, cid)
    pass_all_programs(client, cid)
    d = detail(client, cid)
    d["checks"][7]["result"] = "NG"
    client.put(f"/api/cases/{cid}/checks", json={"checks": d["checks"], "version_no": d["case"]["version_no"]})
    r = status(client, cid, "出荷承認待ち")
    assert r.status_code == 400 and "NG" in r.get_json()["error"]
    # 不具合内容なしでは差し戻しできない
    assert status(client, cid, "差し戻し").status_code == 400
    assert status(client, cid, "差し戻し", defect="0除算エラー").status_code == 200
    d = detail(client, cid)
    assert len(d["rounds"]) == 1 and d["rounds"][0]["result"] == "差し戻し" and d["rounds"][0]["cnt_ng"] == 1
    res = {k["no"]: k["result"] for k in d["checks"]}
    assert res[13] == "OK" and res[14] == "OK"          # 差し戻し処理・差し戻し通知を自動記録
    assert any(n["kind"].startswith("差し戻し") for n in d["notifications"])
    # 差し戻しの案件は承認できない
    login(client, "kawamura")
    assert client.post(f"/api/cases/{cid}/approve", json={"name": "河村", "date": "2030-01-01"}).status_code == 400
    # 再検品依頼は開発側 → 第2回へ（チェックはリセット）
    assert status(client, cid, "検品依頼").status_code == 403
    login(client, "morishita")
    assert status(client, cid, "検品依頼").status_code == 200
    d = detail(client, cid)
    assert d["case"]["round_no"] == 2 and d["case"]["defect"] == ""
    assert all(k["result"] == "未確認" for k in d["checks"])
    # 第2回：合格
    login(client, "ishikawa")
    status(client, cid, "検品中")
    pass_all_checks(client, cid)
    pass_all_programs(client, cid)
    assert status(client, cid, "出荷承認待ち").status_code == 200
    # 出荷承認待ちは変更禁止
    d = detail(client, cid)
    assert client.put(f"/api/cases/{cid}", json=d["case"] | {"notes": "x"}).status_code == 400
    # 品質サポート担当本人・開発者は承認できない
    login(client, "kawamura")
    assert client.post(f"/api/cases/{cid}/approve", json={"name": "石川", "date": "2030-01-01"}).status_code == 400
    assert client.post(f"/api/cases/{cid}/approve", json={"name": "", "date": ""}).status_code == 400
    r = client.post(f"/api/cases/{cid}/approve", json={"date": "2030-01-01"})
    assert r.status_code == 200
    mails = r.get_json()["mails"]   # SMTP未設定 → メールソフト作成用の情報が返る
    assert mails and mails[0]["kind"] == "出荷承認" and mails[0]["mailto"].startswith("mailto:")
    r = client.get(f"/api/cases/{cid}/permit.pdf")
    assert r.status_code == 200 and r.data[:4] == b"%PDF"
    d = detail(client, cid)
    res = {k["no"]: k["result"] for k in d["checks"]}
    assert d["case"]["status"] == "出荷承認" and d["case"]["approved"] == 1
    assert d["case"]["approver"] == "河村"
    assert all(res[n] == "OK" for n in (15, 16, 17, 18))
    assert [r["result"] for r in d["rounds"]] == ["差し戻し", "合格"]
    assert any(h["field"] == "状況" and h["new"] == "出荷承認" for h in d["changes"])
    # 承認後はタスク追加も不可
    assert client.post(f"/api/cases/{cid}/tasks", json={"name": "x"}).status_code == 400
    assert client.get(f"/api/cases/{cid}/checks.xlsx").data[:2] == b"PK"
    # 品質分析
    a = client.get("/api/analytics").get_json()
    assert a["summary"]["rounds"] >= 2 and a["ng_items"]
    login(client, "admin")
    assert client.delete(f"/api/cases/{cid}").status_code == 200
    assert client.get(f"/api/cases/{cid}").status_code == 404
    b = client.get("/api/bootstrap").get_json()
    assert cid not in {c["id"] for c in b["cases"]}
    assert client.get(f"/api/attachments/{aid}").status_code == 404
    archived = next(c for c in b["archived_cases"] if c["id"] == cid)
    assert archived["deleted_by"] == "管理者"
    assert archived["status"] == "出荷承認"
    login(client, "kawamura")
    assert client.get("/api/bootstrap").get_json()["archived_cases"] == []
    assert client.post(f"/api/cases/{cid}/restore").status_code == 403
    login(client, "admin")
    assert client.post(f"/api/cases/{cid}/restore").status_code == 200
    restored = detail(client, cid)
    assert restored["case"]["status"] == "出荷承認"
    assert [r["result"] for r in restored["rounds"]] == ["差し戻し", "合格"]
    assert restored["attachments"][0]["id"] == aid
    downloaded = client.get(f"/api/attachments/{aid}")
    assert downloaded.status_code == 200 and downloaded.data == b"test evidence"
    logs = client.get("/api/bootstrap").get_json()["log"]
    assert any(x["message"] == "案件「テストシステム」を削除済み案件へ移動しました。" for x in logs)
    assert any(x["message"] == "案件「テストシステム」を削除済み案件から復元しました。" for x in logs)


def test_only_approved_cases_can_be_deleted(client):
    cid = new_case(client)
    login(client, "admin")
    r = client.delete(f"/api/cases/{cid}")
    assert r.status_code == 400
    assert client.get(f"/api/cases/{cid}").status_code == 200


def test_independence(client):
    # 作成者を品質サポート担当にできない
    login(client, "morishita")
    r = client.post("/api/cases", json={"customer": "A", "system": "B", "engineer": "森下", "inspector": "森下"})
    assert r.status_code == 400
    # 承認者自身が品質サポート担当の案件は承認できない
    cid = new_case(client, engineer="管理者", inspector="")
    login(client, "ishikawa")
    status(client, cid, "検品中")
    pass_all_checks(client, cid)
    pass_all_programs(client, cid)
    status(client, cid, "出荷承認待ち")
    login(client, "admin")
    r = client.post(f"/api/cases/{cid}/approve", json={"name": "石川", "date": "2030-01-01"})
    assert r.status_code == 400
    r = client.post(f"/api/cases/{cid}/approve", json={"date": "2030-01-01"})
    assert r.status_code == 400 and "本人" in r.get_json()["error"]


def test_field_roles_and_conflict(client):
    cid = new_case(client)
    d = detail(client, cid)
    # 開発者は品質サポート担当を変更できない
    r = client.put(f"/api/cases/{cid}", json=d["case"] | {"inspector": "藤原"})
    assert r.status_code == 403
    # 同時編集：古い version_no で保存すると 409
    assert client.put(f"/api/cases/{cid}", json=d["case"] | {"notes": "1回目"}).status_code == 200
    r = client.put(f"/api/cases/{cid}", json=d["case"] | {"notes": "古い画面から"})
    assert r.status_code == 409
    h = detail(client, cid)["changes"]
    assert any(x["field"] == "特記事項" and x["new"] == "1回目" for x in h)


def test_programs(client):
    cid = new_case(client)
    login(client, "morishita")
    csv = "メニュー,プログラム名,区分\n販売,受注入力,パッケージ\n販売,請求書発行,カスタマイズ\n".encode("cp932")
    r = client.post("/api/programs/parse", data={"file": (io.BytesIO(csv), "list.csv")}, content_type="multipart/form-data")
    progs = r.get_json()["programs"]
    assert [p["name"] for p in progs] == ["受注入力", "請求書発行"]
    d = detail(client, cid)
    assert client.put(f"/api/cases/{cid}/programs", json={"programs": progs, "version_no": d["case"]["version_no"]}).status_code == 200
    # 開発者は判定を入力できない
    d = detail(client, cid)
    p = d["programs"]
    p[0]["result"] = "OK"
    assert client.put(f"/api/cases/{cid}/programs", json={"programs": p}).status_code == 400
    login(client, "ishikawa")
    status(client, cid, "検品中")
    pass_all_checks(client, cid)
    r = status(client, cid, "出荷承認待ち")
    assert r.status_code == 400 and "プログラム" in r.get_json()["error"]
    d = detail(client, cid)
    for x in d["programs"]:
        x["result"] = "OK"
    assert client.put(f"/api/cases/{cid}/programs", json={"programs": d["programs"]}).status_code == 200
    assert status(client, cid, "出荷承認待ち").status_code == 200
    assert detail(client, cid)["rounds"][0]["prog_total"] == 2


def test_lockout_and_password_policy(client):
    for _ in range(config.LOCK_THRESHOLD):
        client.post("/api/login", json={"login_id": "unno", "password": "bad"})
    r = client.post("/api/login", json={"login_id": "unno", "password": "password"})
    assert r.status_code == 423
    # 管理者が保存するとロック解除
    login(client, "admin")
    users = client.get("/api/bootstrap").get_json()["users"]
    u = next(x for x in users if x["login_id"] == "unno")
    assert client.put(f"/api/users/{u['id']}", json=u | {"password": ""}).status_code == 200
    login(client, "unno")
    assert client.post("/api/password", json={"current": "password", "new": "short1"}).status_code == 400
    assert client.post("/api/password", json={"current": "password", "new": "abcdefgh"}).status_code == 400
    assert client.post("/api/password", json={"current": "password", "new": "Quality2026"}).status_code == 200


def test_force_password_change(client, monkeypatch):
    monkeypatch.setattr(config, "FORCE_PW_CHANGE", True)
    login(client, "sakurai")
    assert client.get("/api/bootstrap").get_json()["me"]["must_change"] is True
    r = client.post("/api/cases", json={"customer": "A", "system": "B"})
    assert r.status_code == 403
    assert client.post("/api/password", json={"current": "password", "new": "Sakura2026x"}).status_code == 200
    assert client.get("/api/bootstrap").get_json()["me"]["must_change"] is False


def test_idle_timeout(client, monkeypatch):
    login(client, "kawamura")
    monkeypatch.setattr(config, "SESSION_IDLE_MIN", 0)
    import time
    time.sleep(0.01)
    assert client.get("/api/bootstrap").status_code == 401


def test_rev_increments_on_update(client):
    login(client, "kawamura")
    r0 = client.get("/api/rev").get_json()["rev"]
    cid = next(c["id"] for c in client.get("/api/bootstrap").get_json()["cases"] if c["status"] != "出荷承認")
    client.post(f"/api/cases/{cid}/tasks", json={"name": "確認", "due_date": "2030-01-01"})
    r1 = client.get("/api/rev").get_json()["rev"]
    assert r1 == r0 + 1
    client.post(f"/api/cases/{cid}/tasks", json={"name": ""})
    assert client.get("/api/rev").get_json()["rev"] == r1


def test_master_and_backup(client):
    login(client, "admin")
    m = client.get("/api/bootstrap").get_json()["master"]
    m.append({"no": 19, "category": "B.品質確認｜性能", "item": "大量データで応答が10秒以内か", "kind": "検品", "soft_type": "共通"})
    assert client.put("/api/check-master", json={"items": m}).status_code == 200
    # 連動項目は削除できない
    m2 = [x for x in client.get("/api/bootstrap").get_json()["master"] if x["no"] != 13]
    assert client.put("/api/check-master", json={"items": m2}).status_code == 400
    cid = new_case(client)
    assert len(detail(client, cid)["checks"]) == 19
    login(client, "admin")
    assert client.post("/api/backups").status_code == 200
    assert client.get("/api/backups").get_json()["backups"]


def test_migration_from_v1(tmp_path):
    """旧版（v1）のDBが最新の構造へ移行されること"""
    import sqlite3

    import database

    p = tmp_path / "old.db"
    con = sqlite3.connect(p)
    con.executescript("""
    CREATE TABLE users(id INTEGER PRIMARY KEY, login_id TEXT UNIQUE, name TEXT, role TEXT, email TEXT DEFAULT '',
      password_hash TEXT, active INTEGER DEFAULT 1, created_at TEXT);
    CREATE TABLE cases(id INTEGER PRIMARY KEY, customer TEXT, system TEXT, sales TEXT DEFAULT '', engineer TEXT DEFAULT '',
      inspector TEXT DEFAULT '', amount INTEGER DEFAULT 0, priority TEXT DEFAULT '中', order_date TEXT DEFAULT '',
      due_date TEXT DEFAULT '', soft_type TEXT DEFAULT 'パッケージ・カスタマイズ', version TEXT DEFAULT '', notes TEXT DEFAULT '',
      defect TEXT DEFAULT '', status TEXT DEFAULT '検品依頼', approved INTEGER DEFAULT 0, approver TEXT DEFAULT '',
      approved_date TEXT DEFAULT '', created_by TEXT DEFAULT '', created_at TEXT, updated_at TEXT);
    CREATE TABLE case_checks(case_id INTEGER, no INTEGER, category TEXT, item TEXT, result TEXT DEFAULT '未確認',
      checked TEXT DEFAULT '', remarks TEXT DEFAULT '', PRIMARY KEY(case_id,no));
    CREATE TABLE notifications(id INTEGER PRIMARY KEY, case_id INTEGER, kind TEXT, to_names TEXT, to_addrs TEXT,
      subject TEXT, body TEXT, result TEXT, sent_by TEXT, ts TEXT);
    """)
    from werkzeug.security import generate_password_hash
    con.execute("INSERT INTO users VALUES(1,'a','A','管理者','',?,1,'x')", (generate_password_hash("password"),))
    for i, (st, ap) in enumerate([("検品完了", 1), ("検品完了", 0), ("差戻し", 0)], start=1):
        con.execute("INSERT INTO cases(id,customer,system,status,approved,created_at,updated_at) VALUES(?,?,?,?,?,'x','x')",
                    (i, "c", "s", st, ap))
        con.execute("INSERT INTO case_checks(case_id,no,category,item) VALUES(?,13,'C','x')", (i,))
    con.commit()
    con.close()
    con = database.connect(str(p))
    con.executescript(database.SCHEMA)
    database.migrate(con)
    database.migrate(con)  # 2回実行しても安全
    st = [r[0] for r in con.execute("SELECT status FROM cases ORDER BY id")]
    assert st == ["出荷承認", "出荷承認待ち", "差し戻し"]
    assert con.execute("SELECT auto_key FROM case_checks WHERE no=13").fetchone()[0] == "sendback"
    assert con.execute("SELECT must_change FROM users").fetchone()[0] == 1
    assert con.execute("SELECT COUNT(*) FROM check_master").fetchone()[0] == 18
    assert {"deleted_at", "deleted_by"} <= database._cols(con, "cases")
    assert database.kv_get(con, "schema_version") == str(database.SCHEMA_VERSION)


def test_migration_from_v2_adds_archive_columns(tmp_path):
    import database

    p = tmp_path / "v2.db"
    old_schema = database.SCHEMA.replace("    deleted_at      TEXT NOT NULL DEFAULT '',\n", "")
    old_schema = old_schema.replace("    deleted_by      TEXT NOT NULL DEFAULT '',\n", "")
    con = database.connect(str(p))
    con.executescript(old_schema)
    database.kv_set(con, "schema_version", "2")
    database.migrate(con)
    assert {"deleted_at", "deleted_by"} <= database._cols(con, "cases")
    assert database.kv_get(con, "schema_version") == str(database.SCHEMA_VERSION)
    con.close()


def test_logo(client):
    import base64
    png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
    assert client.get("/logo").status_code == 404
    login(client, "kawamura")
    up = lambda data, name: client.post("/api/logo", data={"file": (io.BytesIO(data), name)}, content_type="multipart/form-data")
    assert up(png, "logo.png").status_code == 403            # 管理者のみ
    login(client, "admin")
    assert up(b"<svg onload=alert(1)>", "logo.svg").status_code == 400
    assert up(b"not an image", "logo.png").status_code == 400
    r = up(png, "会社ロゴ.png")
    assert r.status_code == 200 and r.get_json()["logo_ver"] > 0
    r = client.get("/logo")
    assert r.status_code == 200 and r.mimetype == "image/png" and r.data == png
    assert client.get("/api/bootstrap").get_json()["logo_ver"] > 0
    assert b"/logo?v=" in client.get("/").data
    # 出荷許可書PDF（ロゴ入り）
    cid = next(c["id"] for c in client.get("/api/bootstrap").get_json()["cases"] if c["status"] == "出荷承認")
    assert client.get(f"/api/cases/{cid}/permit.pdf").data[:4] == b"%PDF"
    assert client.delete("/api/logo").status_code == 200
    assert client.get("/logo").status_code == 404


def test_mailto_prompt_without_smtp():
    """SMTP未設定時は、通知が送信できなかったメールを mailto 付きで返す。"""
    import notifier
    long = "あ" * 3000
    url = notifier.make_mailto(["a@example.com"], "件名", "顧客：X\n" + long)
    assert len(url) <= notifier.MAILTO_LIMIT
    assert url.startswith("mailto:a@example.com?subject=")
