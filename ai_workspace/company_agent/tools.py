# company_agent/tools.py
import io
import json
import os
import re
import shutil
import time
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path

import openpyxl
import pypdf
from google import genai
from google.adk.agents import Agent
from google.adk.tools import google_search
from google.adk.tools.agent_tool import AgentTool
from google.genai import types

BASE_DIR = Path(__file__).parent
STAGING_DIR = BASE_DIR / "_staging_uploads"
MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}


# --- HTMLテキスト抽出クラス ---
class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.texts = []
        self._skip = False

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript"):
            self._skip = True

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript"):
            self._skip = False

    def handle_data(self, data):
        if not self._skip and data.strip():
            self.texts.append(data.strip())


# --- Office文書・ZIP・各種バイナリのテキスト抽出ヘルパー ---
def _extract_docx_bytes(raw_bytes: bytes) -> str:
    """Word(.docx)から段落・表テキストを抽出する（追加ライブラリ不要）"""
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    lines = []
    with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
        for xml_name in ("word/document.xml", "word/header1.xml", "word/footer1.xml"):
            if xml_name not in zf.namelist():
                continue
            root = ET.fromstring(zf.read(xml_name))
            for p in root.iter(f"{{{ns['w']}}}p"):
                texts = [t.text for t in p.iter(f"{{{ns['w']}}}t") if t.text]
                if texts:
                    lines.append("".join(texts))
    return "\n".join(lines)


def _extract_pptx_bytes(raw_bytes: bytes) -> str:
    """PowerPoint(.pptx)から全スライド・ノートのテキストを抽出する（追加ライブラリ不要）"""
    ns_a = "http://schemas.openxmlformats.org/drawingml/2006/main"
    lines = []
    with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
        slide_files = sorted(
            [n for n in zf.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)],
            key=lambda x: int(re.search(r"(\d+)", x).group(1)),
        )
        for idx, s_name in enumerate(slide_files, start=1):
            root = ET.fromstring(zf.read(s_name))
            s_lines = []
            for p in root.iter(f"{{{ns_a}}}p"):
                texts = [t.text for t in p.iter(f"{{{ns_a}}}t") if t.text]
                if texts:
                    s_lines.append("".join(texts))
            if s_lines:
                lines.append(f"--- スライド {idx} ---\n" + "\n".join(s_lines))

            note_name = f"ppt/notesSlides/notesSlide{idx}.xml"
            if note_name in zf.namelist():
                n_root = ET.fromstring(zf.read(note_name))
                n_texts = [t.text for t in n_root.iter(f"{{{ns_a}}}t") if t.text]
                if n_texts:
                    lines.append(f"[スライド {idx} ノート]: " + " ".join(n_texts))
    return "\n".join(lines)


def _extract_xlsx_bytes(raw_bytes: bytes) -> str:
    """Excel(.xlsx / .xlsm)から全シートのセル値を抽出する"""
    wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), data_only=True)
    lines = []
    for sheet in wb.sheetnames:
        ws = wb[sheet]
        lines.append(f"--- シート: {sheet} ---")
        for row in ws.iter_rows(values_only=True):
            if any(row):
                lines.append(" | ".join(str(c) if c is not None else "" for c in row))
    return "\n".join(lines)


def _extract_xls_bytes(raw_bytes: bytes) -> str:
    """旧Excel(.xls)から全シートを抽出する（xlrd導入時）"""
    try:
        import xlrd  # type: ignore

        wb = xlrd.open_workbook(file_contents=raw_bytes)
        lines = []
        for sheet in wb.sheets():
            lines.append(f"--- シート: {sheet.name} ---")
            for r in range(sheet.nrows):
                row_vals = [str(sheet.cell_value(r, c)).strip() for c in range(sheet.ncols)]
                if any(row_vals):
                    lines.append(" | ".join(row_vals))
        return "\n".join(lines)
    except ImportError:
        return "（※旧形式 .xls の読み取りには `pip install xlrd` を実行するか .xlsx 形式で保存してください）"


def extract_any_bytes_text(filename: str, raw_bytes: bytes, _depth: int = 0) -> str:
    """あらゆるファイルのバイト列からテキストを抽出する共通関数（チャット添付・ナレッジ共通）"""
    suffix = Path(filename).suffix.lower()

    try:
        if suffix == ".pdf":
            reader = pypdf.PdfReader(io.BytesIO(raw_bytes))
            return "\n".join(page.extract_text() or "" for page in reader.pages)

        if suffix in (".xlsx", ".xlsm"):
            return _extract_xlsx_bytes(raw_bytes)

        if suffix == ".xls":
            return _extract_xls_bytes(raw_bytes)

        if suffix == ".docx":
            return _extract_docx_bytes(raw_bytes)

        if suffix == ".pptx":
            return _extract_pptx_bytes(raw_bytes)

        if suffix in (".html", ".htm"):
            html_str = raw_bytes.decode("utf-8", errors="ignore")
            parser = _TextExtractor()
            parser.feed(html_str)
            return "\n".join(parser.texts)

        if suffix == ".zip" and _depth < 1:
            out = [f"【ZIPアーカイブ内容: {filename}】"]
            with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
                names = [n for n in zf.namelist() if not n.endswith("/")]
                out.append("収録ファイル一覧: " + ", ".join(names[:50]))
                for inner in names[:15]:
                    inner_bytes = zf.read(inner)
                    if len(inner_bytes) <= 10 * 1024 * 1024:
                        extracted = extract_any_bytes_text(inner, inner_bytes, _depth=_depth + 1)
                        if extracted.strip():
                            out.append(f"\n--- ZIP内ファイル: {inner} ---\n{extracted[:3000]}")
            return "\n".join(out)

        # JSON / YAML / CSV / TXT / MD / プログラムソース等のテキスト系判定
        for enc in ("utf-8-sig", "cp932", "euc_jp"):
            try:
                text = raw_bytes.decode(enc)
                # 制御文字だらけの未知バイナリでないか簡易チェック
                if "\x00" not in text[:1000]:
                    return text
            except UnicodeDecodeError:
                continue

        # それでもデコードできない未知のバイナリファイル
        if b"\x00" in raw_bytes[:512]:
            return f"（※バイナリ形式ファイル `{filename}` / サイズ: {len(raw_bytes):,} bytes）"
        return raw_bytes.decode("utf-8", errors="ignore")
    except Exception as e:
        return f"（※ファイル `{filename}` の解析中にエラーが発生しました: {e}）"


def _ocr_with_gemini_cached(file_path: Path, mime_type: str) -> str:
    """画像やスキャンPDFをGemini視覚機能でテキスト化し、キャッシュに保存して高速化する"""
    cache_dir = file_path.parent / ".ai_text_cache"
    cache_dir.mkdir(exist_ok=True)
    mtime = int(file_path.stat().st_mtime)
    cache_file = cache_dir / f"{file_path.name}.{mtime}.txt"

    if cache_file.exists():
        return cache_file.read_text(encoding="utf-8")

    try:
        client = genai.Client()
        raw_bytes = file_path.read_bytes()
        resp = client.models.generate_content(
            model=MODEL_NAME,
            contents=[
                types.Part.from_bytes(data=raw_bytes, mime_type=mime_type),
                "この資料（画像またはスキャン文書）に含まれるすべての文字・表・図解の内容を検索しやすいよう正確に日本語で書き起こしてください。",
            ],
        )
        extracted = (resp.text or "").strip()
        if extracted:
            cache_file.write_text(extracted, encoding="utf-8")
        return extracted
    except Exception as e:
        return f"（※画像/スキャンOCR読取スキップ: {e}）"


def _read_file_text(file_path: Path) -> str:
    """ナレッジ箱・共有フォルダ内のあらゆるファイルをテキスト化して返す内部関数"""
    suffix = file_path.suffix.lower()

    # 画像ファイルはGemini視覚OCR＋キャッシュでテキスト化
    if suffix in IMAGE_SUFFIXES:
        mime_map = {
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
            ".gif": "image/gif",
            ".bmp": "image/bmp",
        }
        return _ocr_with_gemini_cached(file_path, mime_map.get(suffix, "image/png"))

    raw_bytes = file_path.read_bytes()
    text = extract_any_bytes_text(file_path.name, raw_bytes)

    # PDFで文字がほとんど抽出できなかった場合（＝紙のスキャンPDF）は自動で視覚OCRへ切替
    if suffix == ".pdf" and len(text.strip()) < 25 and len(raw_bytes) < 20 * 1024 * 1024:
        ocr_text = _ocr_with_gemini_cached(file_path, "application/pdf")
        if ocr_text:
            return ocr_text

    return text


# --- 1. 専門ナレッジ検索・ローカルファイル検索ツール ---
def search_knowledge(folder_name: str, keyword: str = "") -> str:
    """指定された専門ナレッジフォルダ(knowledge配下)の複数ファイルから情報を検索して読み込む。
    PDF(スキャン含む)・Word・PowerPoint・Excel・CSV・TXT・MD・ZIP・画像に対応。
    Args:
        folder_name: ナレッジのフォルダ名（例: 'keiri', 'daily_reports'）
        keyword: 探したい単語（空欄なら全ファイルから先頭を取得）
    """
    target_dir = BASE_DIR / "knowledge" / folder_name
    if not target_dir.exists():
        return f"ナレッジフォルダ '{folder_name}' はまだ空か存在しません。"

    files = sorted(
        [f for f in target_dir.iterdir() if f.is_file() and not f.name.startswith(".")]
    )
    if not files:
        return "フォルダ内にファイルがありません。"

    results = []
    for f in files:
        text = _read_file_text(f)
        if keyword:
            if keyword.lower() in f.name.lower() or keyword.lower() in text.lower():
                idx = text.lower().find(keyword.lower())
                start = max(0, idx - 300)
                excerpt = text[start : start + 1500] if idx != -1 else text[:1500]
                results.append(f"【ファイル名: {f.name}】\n{excerpt}")
        else:
            results.append(f"【ファイル名: {f.name}】\n{text[:1500]}")

        if len(results) >= 15:
            break

    if not results:
        return f"'{folder_name}' 内のファイル（全{len(files)}件）に『{keyword}』に関する記述は見つかりませんでした。"

    return "\n\n".join(results)


def read_local_files(keyword: str = "") -> str:
    """PC内の共有ローカルフォルダ(shared_local_files)からファイル一覧または中身を全文検索して取得する。
    Args:
        keyword: 探したいファイル名または本文キーワード（空欄ならファイル一覧を返す）
    """
    local_dir = BASE_DIR / "shared_local_files"
    local_dir.mkdir(exist_ok=True)
    files = sorted(
        [f for f in local_dir.iterdir() if f.is_file() and not f.name.startswith(".")]
    )
    if not keyword:
        return (
            "ローカルファイル一覧: " + ", ".join(f.name for f in files)
            if files
            else "共有ローカルフォルダにファイルはありません。"
        )

    results = []
    for f in files:
        text = _read_file_text(f)
        if keyword.lower() in f.name.lower() or keyword.lower() in text.lower():
            idx = text.lower().find(keyword.lower())
            start = max(0, idx - 300)
            excerpt = text[start : start + 2500] if idx != -1 else text[:2500]
            results.append(f"【{f.name}】\n{excerpt}")
        if len(results) >= 10:
            break

    return "\n\n".join(results) if results else f"『{keyword}』に該当するローカルファイルは見つかりませんでした。"


# --- 2. チャット添付ファイルをナレッジ箱へ原本のまま取り込むツール ---
def save_staged_uploads(uploaded_files) -> list[str]:
    """ui_app.py から呼ばれて添付ファイルを一時ステージング領域に保管する"""
    STAGING_DIR.mkdir(parents=True, exist_ok=True)
    now = time.time()
    # 24時間以上前の古い一時ファイルは自動掃除
    for old_f in STAGING_DIR.iterdir():
        if old_f.is_file() and (now - old_f.stat().st_mtime) > 86400:
            try:
                old_f.unlink()
            except OSError:
                pass

    saved_names = []
    for uf in uploaded_files:
        safe_name = Path(uf.name).name
        (STAGING_DIR / safe_name).write_bytes(uf.getvalue())
        saved_names.append(safe_name)

    if saved_names:
        (STAGING_DIR / "_latest_batch.json").write_text(
            json.dumps(saved_names, ensure_ascii=False), encoding="utf-8"
        )
    return saved_names


def import_uploaded_files(folder_name: str, target_filename: str = "") -> str:
    """ユーザーがチャット欄に添付したファイルを、原本のまま指定ナレッジフォルダ(knowledge配下)に取り込む・保存する。
    「添付ファイルをナレッジに取り込んで」「今のファイルを保存して」と指示された時に実行する。
    Args:
        folder_name: 取り込み先のナレッジフォルダ名（例: 'keiri', 'daily_reports', 'spec'。共有箱なら 'shared_local_files'）
        target_filename: 特定のファイル名だけ取り込む場合に指定（空欄なら直近に添付された全ファイルを取り込む）
    """
    if not STAGING_DIR.exists():
        return "チャットに添付されたファイルが見つかりません。クリップマーク(📎)からファイルを添付してください。"

    candidates = []
    if target_filename:
        exact = STAGING_DIR / Path(target_filename).name
        if exact.exists():
            candidates = [exact]
        else:
            candidates = [
                f
                for f in STAGING_DIR.iterdir()
                if f.is_file()
                and not f.name.startswith("_")
                and target_filename.lower() in f.name.lower()
            ]
    else:
        batch_meta = STAGING_DIR / "_latest_batch.json"
        if batch_meta.exists():
            try:
                names = json.loads(batch_meta.read_text(encoding="utf-8"))
                candidates = [STAGING_DIR / n for n in names if (STAGING_DIR / n).exists()]
            except Exception:
                candidates = []
        if not candidates:
            candidates = [
                f for f in STAGING_DIR.iterdir() if f.is_file() and not f.name.startswith("_")
            ]

    if not candidates:
        return "取り込み対象の添付ファイルが見つかりませんでした。"

    if folder_name == "shared_local_files":
        dest_dir = BASE_DIR / "shared_local_files"
        dest_label = "shared_local_files"
    else:
        safe_folder = re.sub(r'[\\/:*?"<>|.]', "_", folder_name).strip("_") or "shared"
        dest_dir = BASE_DIR / "knowledge" / safe_folder
        dest_label = f"knowledge/{safe_folder}"

    dest_dir.mkdir(parents=True, exist_ok=True)

    copied = []
    for src in candidates:
        dst = dest_dir / src.name
        shutil.copy2(str(src), str(dst))
        copied.append(src.name)

    return (
        f"添付ファイル（{', '.join(copied)}）を `{dest_label}/` に原本のまま取り込みました！"
        f" 今後の検索から自動的に参照されます。"
    )


# --- 3. Webページ本文取得＆ナレッジメモ保存＆Google検索ツール ---
def fetch_web_page(url: str) -> str:
    """指定されたURLのWebページにアクセスし、本文テキストを取得する。
    Args:
        url: 取得したいWebページのURL（https://...）
    """
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as res:
            html = res.read().decode("utf-8", errors="ignore")
        parser = _TextExtractor()
        parser.feed(html)
        return "\n".join(parser.texts)[:5000]
    except Exception as e:
        return f"ページ取得エラー: {e}"


def save_to_knowledge(folder_name: str, title: str, content: str) -> str:
    """調査結果やまとめた知見テキストを、指定された専門ナレッジフォルダ(knowledge配下)にMarkdownファイルとして保存・蓄積する。
    ※添付ファイルそのものを取り込む場合は `import_uploaded_files` を使うこと。
    Args:
        folder_name: 保存先のナレッジフォルダ名（例: 'keiri', 'daily_reports', 'taxi_trends'）
        title: ファイルのタイトル（例: '東京大阪タクシー動向まとめ'）
        content: 保存する本文テキスト（調査結果の要約やデータなど）
    """
    safe_folder = re.sub(r'[\\/:*?"<>|.]', "_", folder_name).strip("_") or "shared"
    safe_title = re.sub(r'[\\/:*?"<>|]', "_", title).strip()

    target_dir = BASE_DIR / "knowledge" / safe_folder
    target_dir.mkdir(parents=True, exist_ok=True)

    today = datetime.now().strftime("%Y-%m-%d")
    file_name = f"{today}_{safe_title}.md"
    file_path = target_dir / file_name

    file_path.write_text(content, encoding="utf-8")
    return f"ナレッジを保存しました！ 保存先: knowledge/{safe_folder}/{file_name}"


_search_agent = Agent(
    name="google_search_specialist",
    model=MODEL_NAME,
    description="最新のWeb情報をGoogle検索で調べて要約を返すツール。",
    instruction="指定されたキーワードについてGoogle検索を行い、事実を簡潔に日本語でまとめて返してください。",
    tools=[google_search],
)

web_search = AgentTool(agent=_search_agent)