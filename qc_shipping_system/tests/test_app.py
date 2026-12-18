"""業務フロー（検品依頼 → 検品中 → 差戻し/検品完了 → 承認 → 通知）の結合テスト"""
import os
import sys
import tempfile

import pytest

os.environ["QC_DATA_DIR"] = tempfile.mkdtemp(prefix="qc_test_")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import app  # noqa: E402


@pytest.fixture()
def client():
    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c


def login(c, lid="kawamura"):
    r = c.post("/api/login", json={"login_id": lid, "password": "password"})
    assert r.status_code == 200


def test_login_required(client):
    assert client.get("/api/bootstrap").status_code == 401
    assert client.post("/api/login", json={"login_id": "kawamura", "password": "x"}).status_code == 401


def test_full_flow(client):
    login(client, "morishita")  # システム開発
    r = client.post("/api/cases", json={"customer": "テスト商事", "system": "テストシステム", "sales": "山川",
                                         "engineer": "森下", "amount": "1000000", "due_date": "2030-01-01"})
    cid = r.get_json()["id"]
    d = client.get(f"/api/cases/{cid}").get_json()
    assert d["case"]["status"] == "検品依頼" and len(d["checks"]) == 18

    # 検品者未入力では検品中にできない
    assert client.post(f"/api/cases/{cid}/status", json={"status": "検品中"}).status_code == 400
    case = d["case"] | {"inspector": "石川"}
    assert client.put(f"/api/cases/{cid}", json=case).status_code == 200
    assert client.post(f"/api/cases/{cid}/status", json={"status": "検品中"}).status_code == 200

    # 未確認が残っていると検品完了にできない
    assert client.post(f"/api/cases/{cid}/status", json={"status": "検品完了"}).status_code == 400
    checks = d["checks"]
    for k in checks:
        k["result"] = "OK" if k["no"] <= 12 else "未確認"
    checks[7]["result"] = "NG"
    client.put(f"/api/cases/{cid}/checks", json={"checks": checks})
    r = client.post(f"/api/cases/{cid}/status", json={"status": "検品完了"})
    assert r.status_code == 400 and "NG" in r.get_json()["error"]

    # 不具合内容なしでは差戻しにできない
    assert client.post(f"/api/cases/{cid}/status", json={"status": "差戻し"}).status_code == 400
    client.put(f"/api/cases/{cid}", json=case | {"defect": "0除算エラー"})
    assert client.post(f"/api/cases/{cid}/status", json={"status": "差戻し"}).status_code == 200
    r = client.post(f"/api/cases/{cid}/notify", json={"kind": "差戻し"}).get_json()
    assert r["mailto"].startswith("mailto:")

    # 修正 → 検品完了
    checks[7]["result"] = "OK"
    client.put(f"/api/cases/{cid}/checks", json={"checks": checks})
    client.post(f"/api/cases/{cid}/status", json={"status": "検品依頼"})
    client.post(f"/api/cases/{cid}/status", json={"status": "検品中"})
    assert client.post(f"/api/cases/{cid}/status", json={"status": "検品完了"}).status_code == 200

    # システム開発要員は承認できない
    assert client.post(f"/api/cases/{cid}/approve", json={"name": "森下", "date": "2030-01-01"}).status_code == 403
    login(client, "kawamura")
    assert client.post(f"/api/cases/{cid}/approve", json={"name": "", "date": ""}).status_code == 400
    assert client.post(f"/api/cases/{cid}/approve", json={"name": "河村", "date": "2030-01-01"}).status_code == 200
    client.post(f"/api/cases/{cid}/printed")
    client.post(f"/api/cases/{cid}/notify", json={"kind": "出荷承認"})
    d = client.get(f"/api/cases/{cid}").get_json()
    res = {k["no"]: k["result"] for k in d["checks"]}
    assert d["case"]["approved"] == 1
    assert all(res[n] == "OK" for n in (15, 16, 17, 18))
    assert len(d["notifications"]) == 2

    r = client.get(f"/api/cases/{cid}/checks.xlsx")
    assert r.status_code == 200 and r.data[:2] == b"PK"


def test_bootstrap(client):
    login(client)
    d = client.get("/api/bootstrap").get_json()
    assert d["me"]["name"] == "河村" and len(d["sales"]) == 6 and d["cases"]
