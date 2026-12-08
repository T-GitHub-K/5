# company_agent/tools.py
import os
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
import pypdf
import openpyxl
from google.adk.agents import Agent
from google.adk.tools import google_search
from google.adk.tools.agent_tool import AgentTool

from datetime import datetime
import re

BASE_DIR = Path(__file__).parent
MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")


# --- 1. ローカルファイル・ナレッジ読込用内部関数 ---
def _read_file_text(file_path: Path) -> str:
    """拡張子と文字コードに応じてPDF・Excel・CSV・TXTの中身を読み取る内部関数"""
    suffix = file_path.suffix.lower()
    if suffix == ".pdf":
        reader = pypdf.PdfReader(str(file_path))
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    elif suffix in [".xlsx", ".xlsm"]:
        wb = openpyxl.load_workbook(file_path, data_only=True)
        lines = []
        for sheet in wb.sheetnames:
            ws = wb[sheet]
            lines.append(f"--- シート: {sheet} ---")
            for row in ws.iter_rows(values_only=True):
                if any(row):
                    lines.append(" | ".join(str(c) if c is not None else "" for c in row))
        return "\n".join(lines)
    else:
        # txt, csv 等：UTF-8（BOM付含む）と Shift-JIS（Windows/Excel標準）を自動判別
        for enc in ("utf-8-sig", "cp932"):
            try:
                return file_path.read_text(encoding=enc)
            except UnicodeDecodeError:
                continue
        return file_path.read_text(encoding="utf-8", errors="ignore")
    

def search_knowledge(folder_name: str, keyword: str = "") -> str:
    """指定された専門ナレッジフォルダ(knowledge配下)の複数ファイルから情報を検索して読み込む。
    Args:
        folder_name: ナレッジのフォルダ名（例: 'keiri', 'daily_reports'）
        keyword: 探したい単語（例: 'A社', 'トラブル', '山田'。空欄なら全ファイルから先頭を取得）
    """
    target_dir = BASE_DIR / "knowledge" / folder_name
    if not target_dir.exists():
        return f"ナレッジフォルダ '{folder_name}' はまだ空か存在しません。"

    files = sorted([f for f in target_dir.iterdir() if f.is_file()])
    if not files:
        return "フォルダ内にファイルがありません。"

    results = []
    for f in files:
        text = _read_file_text(f)
        # キーワード指定がある場合は、ファイル名か本文にキーワードが含まれる日報だけ抽出！
        if keyword:
            if keyword.lower() in f.name.lower() or keyword.lower() in text.lower():
                # 該当箇所の前後を抜粋して読み込む
                idx = text.lower().find(keyword.lower())
                start = max(0, idx - 300)
                excerpt = text[start : start + 1500] if idx != -1 else text[:1500]
                results.append(f"【ファイル名: {f.name}】\n{excerpt}")
        else:
            results.append(f"【ファイル名: {f.name}】\n{text[:1500]}")

        # 一度に返しすぎないよう最大15件までに制限
        if len(results) >= 15:
            break

    if not results:
        return f"'{folder_name}' 内のファイル（全{len(files)}件）に『{keyword}』に関する記述は見つかりませんでした。"

    return "\n\n".join(results)


def read_local_files(keyword: str = "") -> str:
    """PC内の共有ローカルフォルダ(shared_local_files)からファイル一覧または中身を取得する。
    Args:
        keyword: 探したいファイル名の一部（空欄ならファイル一覧を返す）
    """
    local_dir = BASE_DIR / "shared_local_files"
    local_dir.mkdir(exist_ok=True)
    files = [f for f in local_dir.iterdir() if f.is_file()]
    if not keyword:
        return "ローカルファイル一覧: " + ", ".join(f.name for f in files)
    matched = [f for f in files if keyword.lower() in f.name.lower()]
    return "\n\n".join(f"【{f.name}】\n{_read_file_text(f)[:3000]}" for f in matched) or "該当ファイルなし"


# --- 2. Webページ本文取得ツール ---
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

# --- tools.py の一番下に追記（① ナレッジ自動蓄積ツール） ---

def save_to_knowledge(folder_name: str, title: str, content: str) -> str:
    """調査結果やまとめた知見を、指定された専門ナレッジフォルダ(knowledge配下)にファイルとして保存・蓄積する。
    Args:
        folder_name: 保存先のナレッジフォルダ名（例: 'keiri', 'daily_reports', 'taxi_trends'）
        title: ファイルのタイトル（例: '東京大阪タクシー動向まとめ'）
        content: 保存する本文テキスト（調査結果の要約やデータなど）
    """
    # フォルダ名・ファイル名に使えない記号を安全に除去
    safe_folder = re.sub(r'[\\/:*?"<>|.]', "_", folder_name).strip("_") or "shared"
    safe_title = re.sub(r'[\\/:*?"<>|]', "_", title).strip()

    target_dir = BASE_DIR / "knowledge" / safe_folder
    target_dir.mkdir(parents=True, exist_ok=True)

    today = datetime.now().strftime("%Y-%m-%d")
    file_name = f"{today}_{safe_title}.md"
    file_path = target_dir / file_name

    file_path.write_text(content, encoding="utf-8")
    return f"ナレッジを保存しました！ 保存先: knowledge/{safe_folder}/{file_name}"


# --- 3. Google検索ツール（検索専門ミニエージェント） ---
_search_agent = Agent(
    name="google_search_specialist",
    model=MODEL_NAME,
    description="最新のWeb情報をGoogle検索で調べて要約を返すツール。",
    instruction="指定されたキーワードについてGoogle検索を行い、事実を簡潔に日本語でまとめて返してください。",
    tools=[google_search],
)

web_search = AgentTool(agent=_search_agent)