"""会社ロゴ画像（instance/logo.<拡張子> に保存。管理者が「システム設定」画面から変更する）。"""
import os

import config

TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}
# 拡張子だけでなくファイルの中身（先頭バイト）でも画像か確認する。SVG はスクリプトを含められるため受け付けない。
MAGIC = {".png": b"\x89PNG", ".jpg": b"\xff\xd8", ".jpeg": b"\xff\xd8", ".gif": b"GIF8", ".webp": b"RIFF"}
MAX_BYTES = 2 * 1024 * 1024


def path() -> str | None:
    for ext in TYPES:
        p = os.path.join(config.DATA_DIR, "logo" + ext)
        if os.path.isfile(p):
            return p
    return None


def version() -> int:
    """画像の更新時刻（ブラウザーのキャッシュ対策に URL へ付ける）。ロゴ未設定なら 0。"""
    p = path()
    return int(os.path.getmtime(p) * 1000) if p else 0


def mimetype(p: str) -> str:
    return TYPES[os.path.splitext(p)[1].lower()]


def save(filename: str, data: bytes) -> str | None:
    """保存できたら None、できなければエラーメッセージを返す。"""
    ext = os.path.splitext(filename or "")[1].lower()
    if ext not in TYPES:
        return "PNG・JPEG・GIF・WebP の画像ファイルを選択してください（SVG は使用できません）。"
    if len(data) > MAX_BYTES:
        return "ロゴ画像は2MB以下にしてください。"
    if not data.startswith(MAGIC[ext]) or (ext == ".webp" and data[8:12] != b"WEBP"):
        return "画像ファイルとして読み取れませんでした。ファイルの種類と拡張子を確認してください。"
    delete()
    with open(os.path.join(config.DATA_DIR, "logo" + ext), "wb") as f:
        f.write(data)
    return None


def delete():
    for ext in TYPES:
        p = os.path.join(config.DATA_DIR, "logo" + ext)
        if os.path.isfile(p):
            os.remove(p)
