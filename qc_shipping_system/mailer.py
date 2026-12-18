"""メール送信（SMTP）。SMTP 未設定時は送信せず、その旨を返す。"""
import smtplib
from email.header import Header
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formatdate

import config


def smtp_enabled() -> bool:
    return bool(config.SMTP_HOST and config.SMTP_FROM)


def send_mail(to_addrs: list[str], subject: str, body: str,
              attachments: list[tuple[str, bytes]] | None = None) -> tuple[bool, str]:
    """attachments: [(ファイル名, バイト列)]"""
    if not to_addrs:
        return False, "宛先メールアドレスが未登録のため送信していません（記録のみ）。"
    if not smtp_enabled():
        return False, "SMTP未設定のため送信していません（記録のみ）。"
    msg = MIMEMultipart()
    msg["Subject"] = str(Header(subject, "utf-8"))
    msg["From"] = config.SMTP_FROM
    msg["To"] = ", ".join(to_addrs)
    msg["Date"] = formatdate(localtime=True)
    msg.attach(MIMEText(body, "plain", "utf-8"))
    for name, data in attachments or []:
        part = MIMEApplication(data, Name=name)
        part.add_header("Content-Disposition", "attachment", filename=("utf-8", "", name))
        msg.attach(part)
    try:
        with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=20) as s:
            if config.SMTP_TLS:
                s.starttls()
            if config.SMTP_USER:
                s.login(config.SMTP_USER, config.SMTP_PASSWORD)
            s.sendmail(config.SMTP_FROM, to_addrs, msg.as_string())
        return True, "送信しました。"
    except Exception as ex:  # noqa: BLE001
        return False, f"送信に失敗しました：{ex}"
