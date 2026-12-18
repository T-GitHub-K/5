"""出荷許可書の PDF 作成（reportlab。日本語は標準搭載の CID フォントを使用するためフォント準備は不要）。"""
import io

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

FONT = "HeiseiKakuGo-W5"
pdfmetrics.registerFont(UnicodeCIDFont(FONT))


def _jdate(s: str) -> str:
    if not s:
        return "－"
    y, m, d = s[:10].split("-")
    return f"{int(y)}年{int(m)}月{int(d)}日"


def _logo(path: str | None):
    """ロゴ画像を高さ14mmに縮小して右上に置く（読めない画像は無視）。"""
    if not path:
        return None
    try:
        from reportlab.lib.utils import ImageReader
        from reportlab.platypus import Image

        with open(path, "rb") as f:
            data = f.read()
        w, h = ImageReader(io.BytesIO(data)).getSize()
        hh = 14 * mm
        ww = min(hh * w / h, 60 * mm)
        img = Image(io.BytesIO(data), width=ww, height=ww * h / w)
        img.hAlign = "RIGHT"
        return img
    except Exception:  # noqa: BLE001
        return None


def permit_pdf(c, counts: dict, prog: tuple[int, int], company: str, logo_path: str | None = None) -> bytes:
    """c: 案件行, counts: 判定ごとの件数, prog: (プログラム数, うちOK), logo_path: 会社ロゴ画像"""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=22 * mm, rightMargin=22 * mm, topMargin=22 * mm,
                            bottomMargin=20 * mm, title="出荷許可書", author=company)
    st = ParagraphStyle("j", fontName=FONT, fontSize=10.5, leading=15)
    title = ParagraphStyle("t", fontName=FONT, fontSize=22, leading=28, alignment=1, spaceAfter=6)
    small = ParagraphStyle("s", fontName=FONT, fontSize=9, leading=13, alignment=2)
    P = lambda s: Paragraph(str(s).replace("\n", "<br/>"), st)  # noqa: E731
    rows = [
        ["お客様名", c["customer"]], ["システム名", c["system"]], ["金額", f"{c['amount']:,}円"],
        ["対象ソフト種別", c["soft_type"] + (f"（{c['version']}）" if c["version"] else "")],
        ["担当営業", c["sales"]], ["担当システム", c["engineer"]], ["品質サポート担当", c["inspector"] or "－"],
        ["出荷予定日", _jdate(c["due_date"])], ["状況", c["status"]], ["検品回数", f"第{c['round_no']}回"],
        ["品質チェック結果", f"OK {counts.get('OK', 0)}件／NG {counts.get('NG', 0)}件／未確認 {counts.get('未確認', 0)}件／"
                       f"対象外 {counts.get('対象外', 0)}件"],
        ["プログラム確認", f"{prog[1]} / {prog[0]} 本 OK" if prog[0] else "－"],
        ["承認者", c["approver"] or "－"], ["承認年月日", _jdate(c["approved_date"])],
    ]
    t = Table([[P(a), P(b)] for a, b in rows], colWidths=[45 * mm, 121 * mm])
    t.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.6, colors.HexColor("#9fb3cf")),
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#e8f1fd")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    stamp = Table([[P("承認印"), ""]], colWidths=[20 * mm, 25 * mm], rowHeights=[25 * mm])
    stamp.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.6, colors.HexColor("#9fb3cf")),
                               ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    stamp.hAlign = "RIGHT"
    head = [x for x in [_logo(logo_path)] if x]
    doc.build(head + [Paragraph("出 荷 許 可 書", title),
               Paragraph("ソフトウェア品質チェック・出荷承認手順書（QA-001）に基づき、下記ソフトウェアの出荷を許可する。", st),
               Spacer(1, 6 * mm), t, Spacer(1, 8 * mm), stamp, Spacer(1, 6 * mm),
               Paragraph(f"{company}　品質サポート部門", small)])
    return buf.getvalue()
