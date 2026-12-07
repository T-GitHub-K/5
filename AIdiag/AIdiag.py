import os
import io
import json
import re
import streamlit as st
import pandas as pd
import plotly.express as px
import google.generativeai as genai
from dotenv import load_dotenv

# PDF生成用（ReportLab Platypus）
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.lib.pagesizes import A4, landscape
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Image as RLImage
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import Table, TableStyle
from reportlab.lib import colors

# Word出力用（python-docx）
from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.section import WD_ORIENT
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT

# ==========================================
# 1. 環境変数と設定の読み込み
# ==========================================
load_dotenv()

SEARCH_PRIMARY = os.getenv("SEARCH_PRIMARY_MODEL", "gemini-3.8-flash")
SEARCH_FALLBACK = os.getenv("SEARCH_FALLBACK_MODEL", "gemini-3.7-flash")

PRIMARY_MODEL = os.getenv("DIAGNOSIS_PRIMARY_MODEL", "gemini-4-argon")
FALLBACK_MODEL = os.getenv("DIAGNOSIS_FALLBACK_MODEL", "gemini-3.8-flash")

# ==========================================
# 2. AI パース関数 ＆ デフォルト値・検索ロジック
# ==========================================
def parse_json_response(text):
    try:
        clean_text = re.sub(r"```json", "", text)
        clean_text = re.sub(r"```", "", clean_text).strip()
        return json.loads(clean_text)
    except Exception as e:
        print(f"JSONパースエラー: {e}")
        return None

def get_default_market_data(region, work_style):
    main_style = work_style[0] if work_style else "隔勤（隔日勤務）"
    
    if region == "大都市圏（東京・大阪など）":
        commission = 62.0
        if "隔勤" in main_style:
            avg_sales = 70000
            rides = 12
        elif "夜" in main_style:
            avg_sales = 35000
            rides = 24
        else:
            avg_sales = 25000
            rides = 24
    else:
        commission = 46.0
        if "隔勤" in main_style:
            avg_sales = 35000
            rides = 12
        elif "夜" in main_style:
            avg_sales = 20000
            rides = 24
        else:
            avg_sales = 15000
            rides = 24
            
    return {
        "avg_sales": avg_sales,
        "rides": rides,
        "commission": commission
    }

def fetch_market_data_with_fallback(region, work_style):
    api_key = os.getenv("GEMINI_API_KEY")
    default_data = get_default_market_data(region, work_style)
    
    if not api_key:
        return default_data
        
    main_style = work_style[0] if work_style else "隔勤（隔日勤務）"
    
    prompt = f"""
    あなたは日本のタクシー業界のアナリストです。
    指定されたエリアと勤務形態におけるタクシー乗務員の現在の平均的な営業エリアのデータを検索・推測し、以下のJSON形式「のみ」で出力してください。
    Markdownの装飾(```jsonなど)は一切含めないでください。
    
    エリア: {region}
    勤務形態: {main_style}
    
    {{
        "avg_sales": (1乗務あたりの平均営収の整数, 例: 60000),
        "rides": (月間の平均乗務回数の整数, 例: 12),
        "commission": (歩合率のパーセンテージの数値, 例: 60.0)
    }}
    """
    
    genai.configure(api_key=api_key)
    try:
        model = genai.GenerativeModel(SEARCH_PRIMARY)
        response = model.generate_content(prompt)
        parsed = parse_json_response(response.text)
        
        req_keys = ["avg_sales", "rides", "commission"]
        if parsed and all(k in parsed for k in req_keys):
            return parsed
        return default_data
    except Exception as e:
        print(f"[{SEARCH_PRIMARY}] 営業エリアのデータ検索エラー: {e}")
        try:
            model_fb = genai.GenerativeModel(SEARCH_FALLBACK)
            response_fb = model_fb.generate_content(prompt)
            parsed = parse_json_response(response_fb.text)
            req_keys = ["avg_sales", "rides", "commission"]
            if parsed and all(k in parsed for k in req_keys):
                return parsed
            return default_data
        except Exception:
            return default_data

# ==========================================
# 3. 診断ロジック ＆ PDF生成
# ==========================================
def generate_diagnosis(prompt):
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        return {"advice": "エラー: .env に GEMINI_API_KEY が設定されていません。"}, None
    
    genai.configure(api_key=api_key)
    
    try:
        model = genai.GenerativeModel(PRIMARY_MODEL)
        response = model.generate_content(prompt)
        parsed = parse_json_response(response.text)
        return (parsed if parsed else {"advice": "解析エラー"}), PRIMARY_MODEL
    except Exception as e_primary:
        print(f"[{PRIMARY_MODEL}] エラー: {e_primary}")
        try:
            model_fb = genai.GenerativeModel(FALLBACK_MODEL)
            response_fb = model_fb.generate_content(prompt)
            parsed = parse_json_response(response_fb.text)
            return (parsed if parsed else {"advice": "解析エラー"}), FALLBACK_MODEL
        except Exception as e_fb:
            print(f"[{FALLBACK_MODEL}] エラー: {e_fb}")
            return {"advice": "申し訳ありません。現在AI診断エンジンが混み合っているか、通信エラーが発生しました。"}, None

def strip_emojis_for_pdf(text):
    """PDF出力時に文字化けやフォント未対応になりやすい絵文字を除去する。"""
    if text is None:
        return ""
    text = str(text)
    text = re.sub(r'[🚖📊💡📄📥⚙️💰🔍🔄]', '', text)
    text = re.sub(r'[\U00010000-\U0010ffff]', '', text)
    return text


def normalize_reportlab_markup(text):
    """ReportLab Paragraph向けにHTML風タグを安全に整形する。

    - <br>, <br />, <BR> などを <br/> に統一
    - ReportLabで使用する <font color="..."> のみ許可
    - それ以外のタグは文字列としてエスケープ
    - 不正な/未エスケープのアンパサンドを処理
    """
    if text is None:
        return ""
    text = str(text)

    # 改行タグの表記揺れをReportLabで有効な自己終了タグへ統一
    text = re.sub(r'<br\s*/?>', '<br/>', text, flags=re.IGNORECASE)

    # 使用を許可するタグだけを一時トークン化する
    allowed_tags = []
    def preserve_tag(match):
        tag = match.group(0)
        allowed_tags.append(tag)
        return f"__REPORTLAB_TAG_{len(allowed_tags) - 1}__"

    text = re.sub(
        r'<font\s+color\s*=\s*["\'](?:#[0-9a-fA-F]{3,8}|[a-zA-Z]+)["\']\s*>|</font>|<br/>',
        preserve_tag,
        text,
        flags=re.IGNORECASE
    )

    # 未対応タグやタグのように見える文字列は表示文字としてエスケープ
    text = re.sub(r'<[^>]*>', lambda m: m.group(0).replace('<', '&lt;').replace('>', '&gt;'), text)

    # XMLで不正になる裸の & をエスケープ（既存の文字参照は維持）
    text = re.sub(r'&(?!#\d+;|#x[0-9a-fA-F]+;|[a-zA-Z][a-zA-Z0-9]+;)', '&amp;', text)

    # 許可タグを復元
    for i, tag in enumerate(allowed_tags):
        text = text.replace(f"__REPORTLAB_TAG_{i}__", tag)
    return text



def plain_text_for_reportlab(text):
    """ユーザー入力などHTML書式を含まない文字列をParagraph用にエスケープする。"""
    if text is None:
        return ""
    text = str(text)
    text = text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
    return text



# 比較表データ（ユーザー提示内容を表形式で掲載）
SYSTEM_COMPANY_ROWS = [
    ["システム会社名", "特色・概要", "メリット", "デメリット", "相性評価"],
    ["システムオリジン", "営業・給与・労務・車両管理まで網羅する総合システム", "2024年問題対応や複雑な歩合給計算に強い\n他社メーター・配車アプリとの連携実績\n100台超でも安定稼働", "多機能のため習熟に時間が必要\n導入・保守費用は中〜高水準", "92点\n規模・課題に対して手堅い選択"],
    ["協栄産業", "タクコンなど。都市部の中堅〜大手向け老舗", "A型・B型・AB型など複雑な賃金体系に強い\n手厚いサポート\nカスタマイズ性", "画面デザインが従来型で、若手には古く感じる場合がある", "90点\n都市部の労務・歩合計算に有力"],
    ["電脳交通", "クラウド型配車システム。タブレットで配車・動態管理", "直感的で使いやすい画面\n配車アプリとの親和性\n配車室の省人化\n初期費用を抑えやすい", "給与計算や車両整備管理などは基幹システム連携が必要な場合がある", "80点\n配車・乗務員端末の刷新に効果的"],
    ["ケイエムオフィス", "操作性・コストパフォーマンス重視のタクシー専用パッケージ", "必要機能がシンプル\n内勤者の操作負担軽減\nコストを抑えやすい傾向", "大規模事業者特有の独自ルール、特殊手当、労務管理への対応確認が必要", "75点\n業務標準化を重視する場合に有力"],
    ["モバイルクリエイト", "IP無線・配車・決済など車載機器からソフトまで提供", "無線・決済・アプリ連携を一括整備\n車内オペレーションの効率化\nワンストップ対応", "給与計算などバックオフィスより運行・配車・決済分野に強み", "85点\n車内業務負担の軽減に魅力"],
]


def create_pdf(text_content, chart_fig=None, sim_data=None, user_info=None, scores=None):
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=landscape(A4), rightMargin=28, leftMargin=28, topMargin=32, bottomMargin=32)
    pdfmetrics.registerFont(UnicodeCIDFont('HeiseiKakuGo-W5'))
    
    styles = getSampleStyleSheet()
    style_normal = ParagraphStyle(name='NormalJP', fontName='HeiseiKakuGo-W5', fontSize=10, leading=16)
    style_h1 = ParagraphStyle(name='Heading1JP', fontName='HeiseiKakuGo-W5', fontSize=16, leading=22, spaceAfter=15, textColor='#1f4e79')
    style_h2 = ParagraphStyle(name='Heading2JP', fontName='HeiseiKakuGo-W5', fontSize=12, leading=18, spaceAfter=8)
    
    flowables = []
    flowables.append(Paragraph("タクシー事業者向け 経営・労務AI診断結果", style_h1))
    flowables.append(Spacer(1, 10))

    # --- 0. 診断スコア（Wordと同じ項目を表形式で掲載） ---
    if scores:
        flowables.append(Paragraph("<font color='#1f4e79'>■ 診断スコア</font>", style_h2))
        score_rows = [["診断項目", "スコア"]]
        for key in ["採用力", "定着率", "デジタル・アプリ活用", "労務コンプライアンス", "地域基盤"]:
            score_rows.append([key, f"{scores.get(key, 50)}点"])
        score_table = Table(score_rows, colWidths=[320, 100], repeatRows=1)
        score_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#DCE6F1")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#1F4E79")),
            ("FONTNAME", (0, 0), (-1, -1), "HeiseiKakuGo-W5"),
            ("FONTSIZE", (0, 0), (-1, -1), 9),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#B7C9D6")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ALIGN", (1, 1), (1, -1), "CENTER"),
            ("LEFTPADDING", (0, 0), (-1, -1), 7),
            ("RIGHTPADDING", (0, 0), (-1, -1), 7),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        flowables.append(score_table)
        flowables.append(Spacer(1, 12))
    
    # --- 1. ユーザー入力情報の表示 ---
    if user_info:
        flowables.append(Paragraph("<font color='#1f4e79'>■ 貴社の現状（入力情報）</font>", style_h2))
        info_text = f"エリア: {user_info.get('region', '未設定')}\n"
        info_text += f"保有車両数: {user_info.get('fleet_size', '未設定')}\n"
        info_text += f"勤務形態: {user_info.get('work_style', '未指定')}\n"
        info_text += f"主な課題: {user_info.get('issues', 'なし')}\n"
        if user_info.get('free_text'):
            info_text += f"その他のお悩み: {user_info.get('free_text')}\n"
            
        clean_info_text = strip_emojis_for_pdf(info_text)
        for line in clean_info_text.split('\n'):
            flowables.append(Paragraph(plain_text_for_reportlab(line), style_normal))
        flowables.append(Spacer(1, 15))

    # --- 2. グラフの表示 ---
    if chart_fig is not None:
        try:
            img_bytes = chart_fig.to_image(format="png", width=600, height=450)
            img_stream = io.BytesIO(img_bytes)
            rl_img = RLImage(img_stream, width=400, height=300)
            flowables.append(rl_img)
            flowables.append(Spacer(1, 20))
        except Exception:
            flowables.append(Paragraph("※グラフ画像の生成に失敗しました。", style_normal))
            flowables.append(Spacer(1, 10))

    # --- 3. シミュレーション結果の表示 ---
    if sim_data:
        flowables.append(Paragraph("<font color='#1f4e79'>■ 簡易賃金シミュレーション結果</font>", style_h2))
        sim_text = f"想定月間乗務回数: {sim_data['rides']}回\n"
        sim_text += f"想定月間営収: {sim_data['m_sales']:,}円\n"
        sim_text += f"----------------------------------------\n"
        sim_text += f"想定総支給額: {sim_data['total_wage']:,}円\n"
        sim_text += f"※1乗務あたり{sim_data['avg_sales']:,}円、歩合率{sim_data['rate']}%で試算"
        
        for line in sim_text.split('\n'):
            flowables.append(Paragraph(plain_text_for_reportlab(line), style_normal))
        flowables.append(Spacer(1, 15))

    # --- 4. タクシー向けシステム会社の比較・評価表 ---
    flowables.append(Paragraph("<font color='#1f4e79'>■ タクシー向けシステム会社の比較・評価表</font>", style_h2))
    flowables.append(Paragraph("※評価は101台以上の大都市圏事業者を想定した参考評価です。", style_normal))
    comparison_data = []
    for row_index, row in enumerate(SYSTEM_COMPANY_ROWS):
        comparison_data.append([Paragraph(plain_text_for_reportlab(value).replace("\n", "<br/>") , style_normal) for value in row])
    comparison_table = Table(comparison_data, colWidths=[88, 135, 190, 150, 125], repeatRows=1)
    comparison_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#DCE6F1")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#1F4E79")),
        ("FONTNAME", (0, 0), (-1, -1), "HeiseiKakuGo-W5"),
        ("FONTSIZE", (0, 0), (-1, -1), 7),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#AABBCB")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ALIGN", (4, 1), (4, -1), "CENTER"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    flowables.append(comparison_table)
    flowables.append(Spacer(1, 12))

    # --- 5. AIアドバイスの表示 ---
    flowables.append(Paragraph("<font color='#1f4e79'>■ AIからのアドバイス</font>", style_h2))
    flowables.append(Spacer(1, 5))
    
    clean_text_content = strip_emojis_for_pdf(text_content)
    for line in clean_text_content.split('\n'):
        line = line.strip()
        if not line:
            flowables.append(Spacer(1, 8))
            continue
            
        line = re.sub(r'\*\*(.*?)\*\*', r"<font color='#333333'>\1</font>", line)
        heading_match = re.match(r'^(#+)\s*(.*)', line)
        if heading_match:
            clean_line = heading_match.group(2)
            formatted_text = f"<font color='#2c3e50'>■ {clean_line}</font>"
            flowables.append(Spacer(1, 8))
            flowables.append(Paragraph(normalize_reportlab_markup(formatted_text), style_h2))
        elif line.startswith('- ') or line.startswith('* '):
            flowables.append(Paragraph(normalize_reportlab_markup("・ " + line[2:]), style_normal))
        else:
            flowables.append(Paragraph(normalize_reportlab_markup(line), style_normal))
            
    doc.build(flowables)
    buffer.seek(0)
    return buffer

def _add_word_markdown_paragraph(doc, raw_line):
    """AIアドバイスの簡易Markdown（見出し/箇条書き/太字）をWord段落へ変換。"""
    line = raw_line.strip()
    if not line:
        return
    heading = re.match(r'^(#{1,6})\s*(.*)$', line)
    if heading:
        p = doc.add_paragraph(style='Heading 2' if len(heading.group(1)) < 3 else 'Heading 3')
        p.add_run(heading.group(2)).bold = True
        return
    bullet = line.startswith('- ') or line.startswith('* ')
    if bullet:
        p = doc.add_paragraph(style='List Bullet')
        line = line[2:].strip()
    else:
        p = doc.add_paragraph()
    # Markdown bold markers are converted into Word bold runs.
    pieces = re.split(r'(\*\*.*?\*\*)', line)
    for piece in pieces:
        if piece.startswith('**') and piece.endswith('**') and len(piece) >= 4:
            run = p.add_run(piece[2:-2])
            run.bold = True
        else:
            p.add_run(piece)


def _shade_word_cell(cell, hex_color):
    """Word表のセル背景色を設定する。"""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    shd = OxmlElement('w:shd')
    shd.set(qn('w:fill'), hex_color)
    cell._tc.get_or_add_tcPr().append(shd)


def _style_word_table(table, header=True):
    table.style = 'Table Grid'
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for row_index, row in enumerate(table.rows):
        for cell in row.cells:
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            for paragraph in cell.paragraphs:
                paragraph.paragraph_format.space_after = Pt(3)
                for run in paragraph.runs:
                    run.font.name = 'Yu Gothic'
                    run.font.size = Pt(9)
            if header and row_index == 0:
                _shade_word_cell(cell, 'DCE6F1')
                for paragraph in cell.paragraphs:
                    for run in paragraph.runs:
                        run.bold = True
                        run.font.color.rgb = RGBColor(31, 78, 121)


def create_word(text_content, chart_fig=None, sim_data=None, user_info=None, scores=None):
    """PDFと同じ診断内容を、表を中心としたWordレポートに出力する。"""
    doc = Document()
    section = doc.sections[0]
    section.orientation = WD_ORIENT.LANDSCAPE
    section.page_width, section.page_height = section.page_height, section.page_width
    section.top_margin = Inches(0.65)
    section.bottom_margin = Inches(0.65)
    section.left_margin = Inches(0.7)
    section.right_margin = Inches(0.7)

    normal = doc.styles['Normal']
    normal.font.name = 'Yu Gothic'
    normal.font.size = Pt(10)

    title = doc.add_heading('タクシー事業者向け 経営・労務AI診断結果', level=0)
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for run in title.runs:
        run.font.color.rgb = RGBColor(31, 78, 121)

    if user_info:
        doc.add_heading('貴社の現状（入力情報）', level=1)
        info_rows = [['項目', '入力内容'],
                     ['エリア', user_info.get('region', '未設定')],
                     ['保有車両数', user_info.get('fleet_size', '未設定')],
                     ['勤務形態', user_info.get('work_style', '未指定')],
                     ['主な課題', user_info.get('issues', 'なし')]]
        if user_info.get('free_text'):
            info_rows.append(['その他のお悩み', user_info.get('free_text')])
        table = doc.add_table(rows=len(info_rows), cols=2)
        for i, row in enumerate(info_rows):
            for j, value in enumerate(row):
                table.cell(i, j).text = str(value)
        _style_word_table(table)


    if scores:
        doc.add_heading('診断スコア', level=1)
        score_items = ['採用力', '定着率', 'デジタル・アプリ活用', '労務コンプライアンス', '地域基盤']
        table = doc.add_table(rows=1, cols=2)
        table.cell(0, 0).text = '診断項目'
        table.cell(0, 1).text = 'スコア'
        for item in score_items:
            cells = table.add_row().cells
            cells[0].text = item
            cells[1].text = f"{scores.get(item, 50)}点"
        _style_word_table(table)

    if chart_fig is not None:
        try:
            img_bytes = chart_fig.to_image(format='png', width=700, height=500)
            image_stream = io.BytesIO(img_bytes)
            doc.add_heading('診断スコアグラフ', level=1)
            doc.add_picture(image_stream, width=Inches(5.7))
            doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
        except Exception as ex:
            # グラフ画像化の失敗時も、スコア表とレポート出力は続行する
            print(f'Wordグラフ出力をスキップしました: {ex}')

    if sim_data:
        doc.add_heading('簡易賃金シミュレーション結果', level=1)
        sim_rows = [['項目', '試算値'],
                    ['想定月間乗務回数', f"{sim_data['rides']}回"],
                    ['想定月間営収', f"{sim_data['m_sales']:,}円"],
                    ['想定総支給額', f"{sim_data['total_wage']:,}円"],
                    ['計算条件', f"1乗務あたり{sim_data['avg_sales']:,}円、歩合率{sim_data['rate']}%"]]
        table = doc.add_table(rows=len(sim_rows), cols=2)
        for i, row in enumerate(sim_rows):
            for j, value in enumerate(row):
                table.cell(i, j).text = str(value)
        _style_word_table(table)
        note = doc.add_paragraph('※深夜割増や各種手当等は考慮していない簡易的な目安です。')
        note.runs[0].italic = True

    doc.add_heading('タクシー向けシステム会社の比較・評価表', level=1)
    note = doc.add_paragraph('※評価は101台以上の大都市圏事業者を想定した参考評価です。')
    if note.runs:
        note.runs[0].italic = True
        note.runs[0].font.size = Pt(8)
    comparison_table = doc.add_table(rows=1, cols=5)
    comparison_table.autofit = False
    widths = [Inches(1.05), Inches(1.55), Inches(2.15), Inches(1.75), Inches(1.35)]
    for idx, heading in enumerate(SYSTEM_COMPANY_ROWS[0]):
        comparison_table.rows[0].cells[idx].text = heading
    for data_row in SYSTEM_COMPANY_ROWS[1:]:
        cells = comparison_table.add_row().cells
        for idx, value in enumerate(data_row):
            cells[idx].text = value
    for row in comparison_table.rows:
        for idx, cell in enumerate(row.cells):
            cell.width = widths[idx]
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            for paragraph in cell.paragraphs:
                paragraph.paragraph_format.space_after = Pt(2)
                paragraph.paragraph_format.space_before = Pt(1)
                for run in paragraph.runs:
                    run.font.name = 'Yu Gothic'
                    run.font.size = Pt(7)
            if row == comparison_table.rows[0]:
                _shade_word_cell(cell, 'DCE6F1')
                for paragraph in cell.paragraphs:
                    for run in paragraph.runs:
                        run.bold = True
                        run.font.color.rgb = RGBColor(31, 78, 121)
    _style_word_table(comparison_table)
    # 共通スタイル適用後に見出し行の強調を再適用
    for cell in comparison_table.rows[0].cells:
        _shade_word_cell(cell, 'DCE6F1')
        for paragraph in cell.paragraphs:
            for run in paragraph.runs:
                run.bold = True
                run.font.color.rgb = RGBColor(31, 78, 121)
                run.font.size = Pt(7)

    doc.add_heading('AIからのアドバイス', level=1)
    advice = strip_emojis_for_pdf(text_content)
    for line in advice.splitlines():
        _add_word_markdown_paragraph(doc, line)


    if st.session_state.get('used_model'):
        model_caption = doc.add_paragraph(f"生成モデル: {st.session_state.get('used_model')}")
        model_caption.runs[0].italic = True


    word_buffer = io.BytesIO()
    doc.save(word_buffer)
    word_buffer.seek(0)
    return word_buffer


# ==========================================
# 4. Streamlit UI構築
# ==========================================
st.set_page_config(page_title="タクシー事業者向け 経営・労務AI診断", layout="centered")

st.title("🚖 タクシー事業者向け 経営・労務AI診断")
st.write("貴社の現状を入力するだけで、AIが課題をスコア化し、共に改善アクションを考えます。")

def clear_market_cache():
    st.session_state["market_data"] = None

# --- 入力セクション ---
st.header("1. 貴社の現状について教えてください")

col1, col2 = st.columns(2)
with col1:
    region = st.selectbox("主な営業エリア", ["大都市圏（東京・大阪など）", "地方都市・郊外"], on_change=clear_market_cache)
    fleet_size = st.selectbox("保有車両数", ["10〜30台", "31〜100台", "101台以上"])

with col2:
    if region == "大都市圏（東京・大阪など）":
        def_work_style = ["隔勤（隔日勤務）", "昼日勤", "夜日勤"]
    else:
        def_work_style = ["昼日勤", "夜日勤"]
        
    work_style = st.multiselect(
        "主流の勤務形態", 
        ["隔勤（隔日勤務）", "昼日勤", "夜日勤"], 
        default=def_work_style,
        placeholder="選択してください",
        on_change=clear_market_cache
    )

issues = st.multiselect(
    "現在抱えている主な課題（複数選択可）",
    ["若手が入社しても半年で辞めてしまう", "高齢化が進み、将来の乗務員確保が不安", "営収（営業収入）が伸び悩んでいる", "配車アプリの導入効果が実感できない", "2024年問題（改善基準告示）の労務管理が負担"],
    placeholder="選択してください"
)

st.subheader("より詳細な診断のための追加情報（任意）")
st.write("賃金シミュレーションの計算に使用します。指定がない場合は、エリアと勤務形態に応じた平均値が自動取得・設定されます。")

if st.session_state.get("market_data") is None:
    with st.spinner(f"最新の営業エリアのデータを検索中... ({SEARCH_PRIMARY})"):
        st.session_state["market_data"] = fetch_market_data_with_fallback(region, work_style)

current_market = st.session_state["market_data"]

col3, col4 = st.columns(2)
with col3:
    avg_sales = st.number_input("1台あたりの平均営収（1乗務/円）", min_value=0, step=1000, value=int(current_market["avg_sales"]))
    rides_per_month = st.number_input("月間平均乗務回数（回）", min_value=0, step=1, value=int(current_market["rides"]))
with col4:
    commission_rate = st.number_input("歩合給率（％）", min_value=0.0, max_value=100.0, step=1.0, value=float(current_market["commission"]))

if st.button("🔄 営業エリアのデータを再検索する", type="secondary"):
    clear_market_cache()
    if hasattr(st, "rerun"):
        st.rerun()
    else:
        st.experimental_rerun()

free_text = st.text_area("その他、具体的なお悩みがあればご自由にご記入ください", placeholder="例：足切り額のプレッシャーからか、新人が事故を起こしがちで定着しない…")

# --- 診断実行 ---
if st.button("AIで無料診断する", type="primary"):
    if not issues and not free_text:
        st.warning("課題を1つ以上選択、または自由記述欄に記入してください。")
    else:
        with st.spinner("AIが貴社の状況を分析し、スコアを算出しています..."):
            
            # 診断時の入力内容をセッションに保存（PDF出力用）
            st.session_state["diagnosed_user_info"] = {
                "region": region,
                "fleet_size": fleet_size,
                "work_style": ", ".join(work_style) if work_style else "未指定",
                "issues": ", ".join(issues) if issues else "なし",
                "free_text": free_text.strip() if free_text else ""
            }
            
            monthly_sales = avg_sales * rides_per_month
            total_wage = int(monthly_sales * (commission_rate / 100))
            
            st.session_state["sim_data"] = {
                "rides": rides_per_month,
                "avg_sales": avg_sales,
                "rate": commission_rate,
                "m_sales": monthly_sales,
                "total_wage": total_wage
            }

            prompt = f"""
            あなたは日本のタクシー事業者が抱える日々の苦労や課題に寄り添い、共に解決策を考える親身なサポーターです。
            上から目線や「〜すべき」「〜を徹底しろ」といったコンサルタント的な表現は避け、事業者の苦労に共感し、温かく励ますようなトーンでアドバイスを作成してください。
            
            ユーザーの入力内容を分析し、以下の指定されたJSON形式「のみ」を出力してください。
            Markdownの装飾(```jsonなど)は一切含めないでください。
            
            {{
                "scores": {{
                    "採用力": (1〜100の整数),
                    "定着率": (1〜100の整数),
                    "デジタル・アプリ活用": (1〜100の整数),
                    "労務コンプライアンス": (1〜100の整数),
                    "地域基盤": (1〜100の整数)
                }},
                "advice": "(ここに事業者に寄り添う温かいアドバイスをマークダウン形式で出力。「営収」「歩合」「隔勤」などの業界用語を自然に交え、{region}の地域性も考慮してください。シミュレーションで算出した想定総支給額は{total_wage}円です。この賃金によるモチベーションの観点も優しく触れてください)"
            }}
            
            【ユーザー情報】
            エリア: {region}
            保有車両数: {fleet_size}
            勤務形態: {', '.join(work_style) if work_style else '未指定'}
            課題: {', '.join(issues) if issues else 'なし'}
            自由記述: {free_text if free_text else 'なし'}
            """
            
            result_data, used_model = generate_diagnosis(prompt)
            
            if result_data and "scores" in result_data:
                st.session_state["diagnosis_scores"] = result_data["scores"]
            
            st.session_state["diagnosis_text"] = result_data.get("advice", "アドバイスの生成に失敗しました。") if result_data else "エラーが発生しました。"
            st.session_state["used_model"] = used_model

# --- 診断結果・ダウンロードセクション ---
if "diagnosis_text" in st.session_state:
    st.markdown("---")
    st.header("📊 診断結果")
    
    sd = st.session_state.get("sim_data")
    if sd:
        st.subheader("💰 簡易賃金シミュレーション")
        st.write(f"選択された勤務形態に基づき、**月間{sd['rides']}乗務**として試算しています。")
        
        c_a, c_b = st.columns(2)
        c_a.metric("想定 月間営収", f"{sd['m_sales']:,} 円")
        c_b.metric("想定 総支給額", f"{sd['total_wage']:,} 円")
        
        st.caption(f"※ 1乗務 {sd['avg_sales']:,}円 × {sd['rides']}乗務 × 歩合率 {sd['rate']}% で計算した簡易的な目安です（深夜割増や各種手当等は考慮していません）。")
        st.markdown("---")

    st.write("💡 **グラフの見方:** 点数が高い（外側に広い）ほど、現在の強みとして機能している部分です。逆に点数が低い（中心に近い）項目は、これから少しずつ改善していきたいポイントになります。")
    
    scores = st.session_state.get("diagnosis_scores", {"採用力": 50, "定着率": 50, "デジタル・アプリ活用": 50, "労務コンプライアンス": 50, "地域基盤": 50})
    
    df_score = pd.DataFrame(dict(
        スコア=[scores.get('採用力', 50), scores.get('定着率', 50), scores.get('デジタル・アプリ活用', 50), scores.get('労務コンプライアンス', 50), scores.get('地域基盤', 50)],
        項目=['採用力', '定着率', 'デジタル・アプリ活用', '労務コンプライアンス', '地域基盤']
    ))
    
    fig = px.line_polar(df_score, r='スコア', theta='項目', line_close=True, range_r=[0, 100])
    fig.update_traces(fill='toself', line_color='#1f77b4')
    st.plotly_chart(fig, width='stretch')

    st.subheader("💡 AIからのアドバイス")
    st.markdown(st.session_state["diagnosis_text"])
    
    if st.session_state.get("used_model"):
        st.caption(f"⚙️ Generated by {st.session_state['used_model']}")
        
    st.markdown("---")
    st.header("📄 診断レポートのダウンロード")
    st.write("Word形式またはPDF形式を選択できます。どちらも診断スコア・入力情報・シミュレーション・グラフ・システム会社比較表・AIアドバイスを同じ内容で出力します。")

    output_format = st.radio("出力形式", ["Word（.docx）", "PDF（.pdf）"], horizontal=True, key="report_output_format")
    report_scores = st.session_state.get("diagnosis_scores", scores)
    report_user_info = st.session_state.get("diagnosed_user_info")

    if output_format == "Word（.docx）":
        word_buffer = create_word(
            text_content=st.session_state["diagnosis_text"],
            chart_fig=fig,
            sim_data=sd,
            user_info=report_user_info,
            scores=report_scores
        )
        st.download_button(
            label="📥 Word形式で診断結果をダウンロード",
            data=word_buffer,
            file_name="タクシー事業者向け_経営・労務AI診断結果.docx",
            mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            type="primary",
            key="download_word_report"
        )
    else:
        pdf_buffer = create_pdf(
            text_content=st.session_state["diagnosis_text"],
            chart_fig=fig,
            sim_data=sd,
            user_info=report_user_info,
            scores=report_scores
        )
        st.download_button(
            label="📥 PDF形式で診断結果をダウンロード",
            data=pdf_buffer,
            file_name="タクシー事業者向け_経営・労務AI診断結果.pdf",
            mime="application/pdf",
            type="primary",
            key="download_pdf_report"
        )
