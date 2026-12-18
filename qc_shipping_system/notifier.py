"""メール通知：宛先の決定・本文作成・通知履歴への記録・バックグラウンド送信。"""
import logging
import re
import threading
from urllib.parse import quote

import config
import mailer
from database import connect, now

log = logging.getLogger("qc.notifier")

KINDS = ["検品依頼", "出荷承認待ち", "差し戻し", "出荷承認", "納期アラート"]
# 種類ごとに、手動で（再）送信できる案件の状況
ALLOWED_STATUS = {
    "検品依頼": ("検品依頼",),
    "出荷承認待ち": ("出荷承認待ち",),
    "差し戻し": ("差し戻し",),
    "出荷承認": ("出荷承認",),
    "納期アラート": ("検品依頼", "検品中", "出荷承認待ち", "差し戻し"),
}


def split_names(s: str) -> list[str]:
    return [n.strip() for n in re.split(r"[、,，]", s or "") if n.strip()]


def recipients(con, c, kind: str) -> tuple[list[str], list[str]]:
    if kind == "検品依頼":
        names = split_names(c["inspector"]) or [r["name"] for r in con.execute(
            "SELECT name FROM users WHERE role='品質サポート' AND active=1")]
    elif kind == "出荷承認待ち":
        names = [r["name"] for r in con.execute("SELECT name FROM users WHERE role='承認者' AND active=1")]
    elif kind == "差し戻し":
        names = [c["sales"], c["engineer"]]
    else:  # 出荷承認・納期アラート
        names = [c["sales"], c["engineer"], *split_names(c["inspector"])]
    names = list(dict.fromkeys(n.strip() for n in names if n and n.strip()))
    if not names:
        return [], []
    ph = ",".join("?" * len(names))
    addrs = [r["email"] for r in con.execute(
        "SELECT email FROM users WHERE active=1 AND email<>'' AND name IN (" + ph + ")", names)]
    return names, list(dict.fromkeys(addrs))


def build(c, kind: str, names: list[str], sender: str) -> tuple[str, str]:
    subject = f"【{kind}】{c['customer']}／{c['system']}"
    lead = {
        "検品依頼": "下記案件の検品（品質チェック）をお願いします。",
        "出荷承認待ち": "下記案件の品質チェックが合格しました。最終確認・出荷承認をお願いします。",
        "差し戻し": "下記案件は品質チェックの結果、差し戻しとなりました。修正後、再検品依頼をお願いします。",
        "出荷承認": "下記案件の出荷が承認されました。出荷許可書を添付します。出荷・納品作業へ移行してください。",
        "納期アラート": "下記案件は出荷予定日が近づいています（または過ぎています）が、まだ出荷承認されていません。",
    }[kind]
    lines = [f"{'、'.join(names) or '関係者'} 様", "", lead, "",
             f"お客様名　　：{c['customer']}", f"システム名　：{c['system']}",
             f"見込み金額　：{c['amount']:,}円", f"出荷予定日　：{c['due_date']}", f"状況　　　　：{c['status']}",
             f"担当営業　　：{c['sales']}", f"担当システム：{c['engineer']}",
             f"品質サポート担当：{c['inspector'] or '未定'}", f"検品回数　　：第{c['round_no']}回"]
    if c["version"]:
        lines.append(f"バージョン　：{c['version']}")
    if kind == "差し戻し":
        lines += ["", "■ 不具合内容", c["defect"]]
    if kind == "出荷承認":
        lines += [f"承認者　　　：{c['approver']}", f"承認年月日　：{c['approved_date']}"]
    if config.APP_URL:
        lines += ["", f"システム：{config.APP_URL}"]
    lines += ["", f"送信者：{sender}（品質管理出荷チェックシステム）"]
    return subject, "\n".join(lines)


MAILTO_LIMIT = 1900   # Outlook 等は長い mailto を受け付けないため、URL全体をこの文字数以内にする


def make_mailto(addrs: list[str], subject: str, body: str) -> str:
    """メールソフト起動用の mailto URL。長すぎる場合は補足行を省き、長い行を短くする。"""
    head = f"mailto:{','.join(addrs)}?subject={quote(subject)}&body="
    fits = lambda t: len(head) + len(quote(t)) <= MAILTO_LIMIT  # noqa: E731
    if fits(body):
        return head + quote(body)
    # ① 補足的な行を省く
    skip = ("見込み金額", "担当営業", "担当システム", "品質サポート担当", "検品回数", "バージョン", "送信者")
    lines = [ln for ln in body.split("\n") if not ln.startswith(skip)]
    # ② それでも長ければ、一番長い行（不具合内容など）を短くする
    while not fits("\n".join(lines)):
        i = max(range(len(lines)), key=lambda k: len(lines[k]))
        if len(lines[i]) <= 20:
            break
        lines[i] = lines[i][: max(20, len(lines[i]) - 20)].rstrip("…") + "…（続きはシステムで確認）"
    return head + quote("\n".join(lines))


def notify(con, c, kind: str, sender: str, attachments=None, auto: bool = False) -> dict:
    """通知履歴へ記録し、SMTP 設定済みならバックグラウンドで送信する。con の commit は呼び出し側で行う。"""
    names, addrs = recipients(con, c, kind)
    subject, body = build(c, kind, names, sender)
    send = bool(addrs) and mailer.smtp_enabled()
    if send:
        result = "送信中…"
    elif not addrs:
        result = "宛先メールアドレスが未登録のため送信していません（記録のみ）。"
    else:
        result = "SMTP未設定のため送信していません（記録のみ）。"
    nid = con.execute(
        "INSERT INTO notifications(case_id,kind,to_names,to_addrs,subject,body,result,sent_by,ts) VALUES(?,?,?,?,?,?,?,?,?)",
        (c["id"], kind + ("（自動）" if auto else ""), "、".join(names), ", ".join(addrs), subject, body, result,
         sender, now())).lastrowid
    if send:
        threading.Thread(target=_send, args=(nid, addrs, subject, body, attachments), daemon=True).start()
    mailto = make_mailto(addrs, subject, body)
    return {"ok": send, "result": result, "mailto": mailto, "kind": kind, "case_id": c["id"], "subject": subject,
            "names": names, "addrs": addrs, "customer": c["customer"], "system": c["system"]}


def _send(nid: int, addrs, subject, body, attachments):
    ok, msg = mailer.send_mail(addrs, subject, body, attachments)
    try:
        con = connect()
        con.execute("UPDATE notifications SET result=? WHERE id=?", (msg, nid))
        con.commit()
        con.close()
    except Exception:  # noqa: BLE001
        log.exception("通知結果の記録に失敗しました")
    if not ok:
        log.warning("メール送信失敗: %s", msg)
