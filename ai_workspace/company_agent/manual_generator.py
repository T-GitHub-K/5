# company_agent/manual_generator.py
"""追加ライブラリ不要で、見出し・太字・表付きのWord(.docx)運用マニュアルを動的生成するモジュール"""
import io
import zipfile
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape
import yaml

BASE_DIR = Path(__file__).parent


def _clean(text: str) -> str:
    return escape(str(text or "")).replace("\x00", "")


def _w_p_heading1(text: str) -> str:
    return f"""
    <w:p>
      <w:pPr>
        <w:spacing w:before="280" w:after="120"/>
        <w:pBdr><w:bottom w:val="single" w:sz="12" w:space="4" w:color="1F4E79"/></w:pBdr>
      </w:pPr>
      <w:r>
        <w:rPr><w:b/><w:color w:val="1F4E79"/><w:sz w:val="30"/><w:szCs w:val="30"/></w:rPr>
        <w:t>{_clean(text)}</w:t>
      </w:r>
    </w:p>"""


def _w_p_heading2(text: str) -> str:
    return f"""
    <w:p>
      <w:pPr><w:spacing w:before="200" w:after="80"/></w:pPr>
      <w:r>
        <w:rPr><w:b/><w:color w:val="2E75B6"/><w:sz w:val="24"/><w:szCs w:val="24"/></w:rPr>
        <w:t>{_clean(text)}</w:t>
      </w:r>
    </w:p>"""


def _w_p_text(text: str, bold_prefix: str = "", bullet: bool = False) -> str:
    indent_xml = '<w:ind w:left="360" w:hanging="240"/>' if bullet else ""
    prefix_str = ("・" if bullet else "") + bold_prefix
    runs = []
    if prefix_str:
        runs.append(
            f'<w:r><w:rPr><w:b/><w:sz w:val="21"/><w:szCs w:val="21"/></w:rPr>'
            f'<w:t xml:space="preserve">{_clean(prefix_str)}</w:t></w:r>'
        )
    if text:
        runs.append(
            f'<w:r><w:rPr><w:sz w:val="21"/><w:szCs w:val="21"/></w:rPr>'
            f'<w:t xml:space="preserve">{_clean(text)}</w:t></w:r>'
        )
    return f'<w:p><w:pPr><w:spacing w:after="80"/>{indent_xml}</w:pPr>{"".join(runs)}</w:p>'


def _w_p_code(code_text: str) -> str:
    lines = code_text.strip().splitlines()
    out = []
    for line in lines:
        out.append(f"""
        <w:p>
          <w:pPr>
            <w:shd w:val="clear" w:color="auto" w:fill="F2F4F8"/>
            <w:ind w:left="240" w:right="240"/>
            <w:spacing w:after="20"/>
          </w:pPr>
          <w:r>
            <w:rPr><w:rFonts w:ascii="Consolas" w:hAnsi="Consolas"/><w:sz w:val="19"/></w:rPr>
            <w:t xml:space="preserve">{_clean(line)}</w:t>
          </w:r>
        </w:p>""")
    return "".join(out)


def _w_table(headers: list[str], rows: list[list[str]]) -> str:
    borders = """
      <w:tblBorders>
        <w:top w:val="single" w:sz="6" w:space="0" w:color="A6A6A6"/>
        <w:left w:val="single" w:sz="6" w:space="0" w:color="A6A6A6"/>
        <w:bottom w:val="single" w:sz="6" w:space="0" w:color="A6A6A6"/>
        <w:right w:val="single" w:sz="6" w:space="0" w:color="A6A6A6"/>
        <w:insideH w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/>
        <w:insideV w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/>
      </w:tblBorders>"""

    tr_list = []
    # ヘッダー行
    h_cells = []
    for h in headers:
        h_cells.append(f"""
        <w:tc>
          <w:tcPr><w:shd w:val="clear" w:color="auto" w:fill="1F4E79"/></w:tcPr>
          <w:p><w:pPr><w:spacing w:before="60" w:after="60"/></w:pPr>
            <w:r><w:rPr><w:b/><w:color w:val="FFFFFF"/><w:sz w:val="20"/></w:rPr><w:t>{_clean(h)}</w:t></w:r>
          </w:p>
        </w:tc>""")
    tr_list.append(f"<w:tr>{''.join(h_cells)}</w:tr>")

    # データ行
    for r_idx, row in enumerate(rows):
        fill = "F9FBFD" if r_idx % 2 == 1 else "FFFFFF"
        cells = []
        for c_idx, cell in enumerate(row):
            bold_tag = "<w:b/>" if c_idx == 0 else ""
            cells.append(f"""
            <w:tc>
              <w:tcPr><w:shd w:val="clear" w:color="auto" w:fill="{fill}"/></w:tcPr>
              <w:p><w:pPr><w:spacing w:before="60" w:after="60"/></w:pPr>
                <w:r><w:rPr>{bold_tag}<w:sz w:val="19"/></w:rPr><w:t xml:space="preserve">{_clean(cell)}</w:t></w:r>
              </w:p>
            </w:tc>""")
        tr_list.append(f"<w:tr>{''.join(cells)}</w:tr>")

    return f'<w:tbl><w:tblPr><w:tblW w:w="5000" w:type="pct"/>{borders}</w:tblPr>{"".join(tr_list)}</w:tbl>'


def generate_system_manual_docx() -> bytes:
    """最新のシステム構成を反映したWord(.docx)マニュアルのバイナリを生成して返す"""
    today_str = datetime.now().strftime("%Y年%m月%d日")

    # 現在登録されているサブエージェント一覧を動的に取得
    config_dir = BASE_DIR / "sub_agents_config"
    agent_rows = []
    if config_dir.exists():
        for yf in sorted(config_dir.glob("*.yaml")):
            try:
                cfg = yaml.safe_load(yf.read_text(encoding="utf-8")) or {}
                k_folder = cfg.get("knowledge_folder", "-")
                k_path = BASE_DIR / "knowledge" / k_folder
                f_cnt = (
                    len([f for f in k_path.iterdir() if f.is_file() and not f.name.startswith(".")])
                    if k_path.exists()
                    else 0
                )
                agent_rows.append(
                    [
                        cfg.get("name", yf.stem),
                        f"knowledge/{k_folder}/ ({f_cnt}件)",
                        cfg.get("description", ""),
                    ]
                )
            except Exception:
                continue

    body = []

    # 表紙タイトル
    body.append(f"""
    <w:p>
      <w:pPr><w:jc w:val="center"/><w:spacing w:before="120" w:after="80"/></w:pPr>
      <w:r><w:rPr><w:b/><w:color w:val="1F4E79"/><w:sz w:val="40"/></w:rPr>
      <w:t>社内総合AIエージェント システム運用・管理マニュアル</w:t></w:r>
    </w:p>
    <w:p>
      <w:pPr><w:jc w:val="right"/><w:spacing w:after="240"/></w:pPr>
      <w:r><w:rPr><w:color w:val="595959"/><w:sz w:val="19"/></w:rPr>
      <w:t>出力日：{today_str} ｜ 基盤：Python + Streamlit + Google ADK + Gemini API</w:t></w:r>
    </w:p>""")

    # 第1章
    body.append(_w_p_heading1("1. システムの全体像と特徴"))
    body.append(
        _w_p_text(
            "本システムは、社内のあらゆる質問やファイル取り込み依頼を「総合受付AI」が受け付け、"
            "自動的に最適な「専門サブエージェント」へ振り分けて回答・処理するマルチAIエージェント基盤です。"
        )
    )
    body.append(_w_p_text("専門担当が存在しない分野でも、チャットで指示するだけで新しいAI担当・ナレッジ箱を自動生成できます。", "【特徴① 自己進化する組織】", True))
    body.append(_w_p_text("Word・PowerPoint・Excel・PDF（紙スキャン含む）・画像・ZIP・CSV・音声等、あらゆる形式のファイルをチャット欄から添付・格納できます。", "【特徴② 全形式ファイル対応】", True))
    body.append(_w_p_text("普段は右端に隠れている「ツリー表示」を開くことで、どのAIがどのツール・ナレッジを参照したかを緑色の経路で視覚的に追跡できます。", "【特徴③ 実行＆ナレッジツリー可視化】", True))

    # 第2章
    body.append(_w_p_heading1("2. 「どこに何を書く・入れるか」設定とファイルの役割分担"))
    body.append(
        _w_p_text(
            "本システムでは「全社共通の書式ルール」「担当AIごとの行動手順」「参照する事実データ（資料）」が明確に3階層に分かれています。"
            "修正や資料追加を行う際は、以下の表に従って配置してください。"
        )
    )
    body.append(
        _w_table(
            ["対象ファイル・フォルダ", "役割（会社での例え）", "ここに書く内容・入れるもの"],
            [
                [
                    "① company_agent/common_rules.md",
                    "全AI共通の書式ルール\n（全社報告書フォーマット規定）",
                    "全エージェントに共通適用したい「タイトル(#)やセクション(##)の文字サイズ階層」「太字(**)の使い方」「結論ファースト」等の出力スタイルを記述します。左サイドバーからも直接編集できます。",
                ],
                [
                    "② sub_agents_config/*.yaml",
                    "各担当AIの定義・手順書\n（職務経歴書・業務マニュアル）",
                    "・description：総合受付が「誰に振るか・どのナレッジ箱が最適か」を判断する看板\n・instruction：そのAI固有の調査手順（例：まずナレッジを探し無ければWeb検索する等）\n・knowledge_folder：紐づく専用ナレッジ箱の名前",
                ],
                [
                    "③ knowledge/〇〇/ 内の原本資料\n(.pdf/.docx/.pptx/.xlsx等)",
                    "専門キャビネットの原本資料\n（社内規定・台帳・日報）",
                    "AIに根拠として検索させたい公式文書やデータ原本です。ファイル名だけでなく「本文の中身」まで全文検索されます（画像やスキャンPDFも自動OCR対応）。",
                ],
                [
                    "④ knowledge/〇〇/ 内の .md\n(Markdownファイル)",
                    "専門キャビネットの補足メモ\n（調査ノート・現場FAQ）",
                    "チャットで「今の調査結果をナレッジに保存して」と指示した際に自動生成される知見ファイル、または人間が追記した補足ルールです。原本資料と全く対等に全文検索されます。",
                ],
                [
                    "⑤ shared_local_files/",
                    "全社共用フォルダ\n（共用棚）",
                    "特定の1部署・1担当に限定されない全社共通資料や、一時的に参照させたいファイルを置く場所です。",
                ],
            ],
        )
    )

    # 第3章
    body.append(_w_p_heading1("3. チャット画面からのファイル添付・最適ナレッジ自動取込"))
    body.append(_w_p_heading2("3-1. ファイルの添付と質問"))
    body.append(
        _w_p_text(
            "画面下部チャット入力欄の左にある「＋（クリップ）」アイコンから、任意のファイルを複数同時に添付して質問・要約依頼ができます。"
        )
    )
    body.append(_w_p_heading2("3-2. 最適なナレッジ箱をAIに判断させて取り込む方法"))
    body.append(
        _w_p_text(
            "どのフォルダに入れるべきか迷う資料でも、AIがファイルの中身を読んで最適な格納先を自動判断します。"
        )
    )
    body.append(_w_p_text("「この添付ファイルはどこに入れるのが最適か判断して、そのナレッジに取り込んで」", "【自動判断＋即時取込の指示例】：", True))
    body.append(_w_p_text("「この添付ファイルはどのナレッジ箱に入れるのが最適か教えて」（確認後に「OK、そこに入れて」で格納）", "【判断だけ先に聞く指示例】：", True))
    body.append(_w_p_text("「この添付ファイルを経理のナレッジに取り込んで」", "【格納先を指定する指示例】：", True))
    body.append(_w_p_text("「今の調査結果のまとめをナレッジに保存して」（日付つきの .md ファイルとして自動蓄積されます）", "【会話・Web調査結果の保存例】：", True))

    # 第4章
    body.append(_w_p_heading1("4. チャットからのAI組織編成（作成・修正・削除・統合）"))
    body.append(
        _w_p_text(
            "コードを触ることなく、普段のチャットから「エージェント編成・作成支援（agent_creator_support）」に話しかけるだけで組織を変更できます。"
            "安全のため、AIが必ず事前に案を提示し、ユーザーが「OK」「実行して」と承認した後に反映されます。"
        )
    )
    body.append(_w_p_text("「法務チェック専門のエージェントを新しく作成して。ナレッジ箱は legal にして」", "【新規作成】：", True))
    body.append(_w_p_text("「経理エージェントのスキル設定に『必ず消費税区分も確認すること』というルールを追加して」", "【スキル修正】：", True))
    body.append(_w_p_text("「〇〇担当エージェントは不要になったので削除して」（※完全消去ではなく sub_agents_config/_archive/ へ安全に退避されます）", "【安全削除】：", True))
    body.append(_w_p_text("「タクシー動向エージェントを、営業日報エージェントに包括（統合）して1つにまとめて」（※ナレッジ内のファイルも自動で合流します）", "【包括・統合】：", True))

    # 第5章
    body.append(_w_p_heading1("5. 共通書式ルール（タイトル・文字サイズ・太字）の変更手順"))
    body.append(_w_p_text("全エージェントの回答デザインを一括変更したい場合は、以下のいずれかの方法で変更できます。"))
    body.append(_w_p_text("画面左サイドバーの「📐 共通書式ルールを編集」ボタンをクリックし、画面上でテキストを書き換えて「保存して全AIに反映」を押します（再起動不要）。", "方法A（ブラウザ画面から簡単編集）：", True))
    body.append(_w_p_text("company_agent/common_rules.md をメモ帳やエディタで直接編集して保存し、左サイドバーの「🔄」ボタンを押します。", "方法B（ファイルを直接編集）：", True))

    # 第6章
    body.append(_w_p_heading1("6. 現在稼働中の専門サブエージェント一覧（自動出力）"))
    if agent_rows:
        body.append(_w_table(["エージェントID", "ナレッジ格納先（件数）", "担当業務・振り分け基準（description）"], agent_rows))
    else:
        body.append(_w_p_text("現在登録されている専門サブエージェントはありません。"))

    # 第7章
    body.append(_w_p_heading1("7. 起動コマンド・社内LAN共有方法（管理者向け）"))
    body.append(_w_p_text("作業フォルダ（ai_workspace）で仮想環境を有効化し、以下のコマンドで起動します。"))
    body.append(_w_code_block := _w_p_code("streamlit run ui_app.py --server.address 0.0.0.0 --server.port 8501"))
    body.append(
        _w_p_text(
            "同じ社内Wi-Fi／社内LANに接続している他の社員のPCからは、ブラウザで「http://親機PCのIPアドレス:8501」を開くだけで利用できます（社員側PCへのPythonインストールは不要です）。"
        )
    )

    document_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
    <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
      <w:body>
        {"".join(body)}
        <w:sectPr>
          <w:pgSz w:w="11906" w:h="16838"/>
          <w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/>
        </w:sectPr>
      </w:body>
    </w:document>"""

    styles_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
    <w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
      <w:docDefaults>
        <w:rPrDefault>
          <w:rPr>
            <w:rFonts w:ascii="Yu Gothic" w:hAnsi="Yu Gothic" w:eastAsia="Yu Gothic" w:cs="Yu Gothic"/>
            <w:sz w:val="21"/><w:szCs w:val="21"/>
          </w:rPr>
        </w:rPrDefault>
      </w:docDefaults>
    </w:styles>"""

    content_types_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
    <Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
      <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
      <Default Extension="xml" ContentType="application/xml"/>
      <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
      <Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
    </Types>"""

    rels_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
    <Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
      <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
    </Relationships>"""

    doc_rels_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
    <Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
      <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
    </Relationships>"""

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml.strip())
        zf.writestr("_rels/.rels", rels_xml.strip())
        zf.writestr("word/_rels/document.xml.rels", doc_rels_xml.strip())
        zf.writestr("word/styles.xml", styles_xml.strip())
        zf.writestr("word/document.xml", document_xml.strip())

    return buf.getvalue()