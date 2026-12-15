# 1行目のコメント
# Start from the project directory with: .venv\Scripts\streamlit.exe run app.py

import re
import unicodedata
from pathlib import Path

import pandas as pd
import streamlit as st

XLSX = Path(__file__).resolve().parent / "otas2026.xlsx"
SHEETS = {
    "トラブル対応": "トラブル対応シート",
    "よくある質問": "よくある質問回答集",
    "新技術情報": "新しい技術情報集",
    "セキュリティ": "セキュリティ関連集",
}
COLS = [
    "No",
    "日付",
    "トピック",
    "頻度",
    "件名",
    "内容",
    "所見",
    "キーワード",
    "会社名",
    "製品区分",
    "機能分野",
    "担当者",
    "所要時間",
    "元行",
]

st.set_page_config(page_title="日報ナレッジ検索", layout="wide")


def norm(value: str) -> str:
    return unicodedata.normalize("NFKC", str(value)).lower()


@st.cache_data(show_spinner="日報を読み込み中...")
def load() -> pd.DataFrame:
    frames = []
    for category, sheet in SHEETS.items():
        frame = pd.read_excel(XLSX, sheet_name=sheet, header=3)
        if len(frame.columns) != len(COLS):
            raise ValueError(
                f"シート「{sheet}」の列数が不正です。"
                f"必要: {len(COLS)}列、実際: {len(frame.columns)}列"
            )
        frame.columns = COLS
        frame.insert(0, "カテゴリ", category)
        frame["頻度"] = pd.to_numeric(frame["頻度"], errors="coerce")
        frames.append(frame)

    df = pd.concat(frames, ignore_index=True)
    df["日付"] = pd.to_datetime(df["日付"], errors="coerce")
    df["_text"] = (
        df[
            ["トピック", "件名", "内容", "所見", "キーワード", "会社名"]
        ]
        .fillna("")
        .astype(str)
        .agg(" ".join, axis=1)
        .map(norm)
    )
    return df


if not XLSX.exists():
    st.error(
        f"入力ファイルが見つかりません: {XLSX}",
        title="Excelブックを配置してください",
    )
    st.stop()

try:
    df = load()
except (FileNotFoundError, ValueError) as error:
    st.error(str(error), title="Excelブックを読み込めません")
    st.stop()

# サイドバー
st.sidebar.header("絞り込み")
cats = st.sidebar.multiselect("カテゴリ", list(SHEETS), default=list(SHEETS))
d = df[df["カテゴリ"].isin(cats)]

topics = st.sidebar.multiselect(
    "トピック",
    sorted(d["トピック"].dropna().astype(str).unique()),
)
products = st.sidebar.multiselect(
    "製品区分",
    sorted(d["製品区分"].dropna().astype(str).unique()),
)
company = st.sidebar.text_input("会社名（部分一致）")

d_with_dates = d["日付"].dropna()
if d_with_dates.empty:
    period = None
else:
    dmin = d_with_dates.min().date()
    dmax = d_with_dates.max().date()
    period = st.sidebar.date_input(
        "期間",
        (dmin, dmax),
        min_value=dmin,
        max_value=dmax,
    )

sort_by = st.sidebar.radio("並び順", ["頻度が高い順", "新しい順"])

# 検索
st.title("日報ナレッジ検索（2026）")
q = st.text_input(
    "キーワード（スペース区切りでAND検索）",
    placeholder="例: 納金機 エラー / VPN 接続",
)

mask = pd.Series(True, index=d.index)
for term in norm(q).split():
    mask &= d["_text"].str.contains(re.escape(term), regex=True)
if topics:
    mask &= d["トピック"].isin(topics)
if products:
    mask &= d["製品区分"].isin(products)
if company:
    mask &= d["会社名"].fillna("").str.contains(company, regex=False)
if isinstance(period, tuple) and len(period) == 2:
    mask &= d["日付"].between(
        pd.Timestamp(period[0]),
        pd.Timestamp(period[1]),
    )

res = d[mask]
if sort_by == "頻度が高い順":
    res = res.sort_values(["頻度", "日付"], ascending=[False, False])
else:
    res = res.sort_values("日付", ascending=False)

# 結果表示
c1, c2, c3 = st.columns(3)
c1.metric("ヒット件数", f"{len(res):,}")
c2.metric("該当会社数", f"{res['会社名'].nunique():,}")
topic_mode = res["トピック"].mode()
c3.metric("主なトピック", topic_mode.iat[0] if not topic_mode.empty else "-")

tab1, tab2 = st.tabs(["検索結果", "頻度分析"])
with tab1:
    show = [
        "カテゴリ",
        "日付",
        "トピック",
        "頻度",
        "件名",
        "会社名",
        "担当者",
        "キーワード",
    ]
    selected = st.dataframe(
        res[show],
        hide_index=True,
        height=380,
        on_select="rerun",
        selection_mode="single-row",
        key="search_results",
        alt="検索条件に一致した日報の検索結果",
    )
    if selected.selection.rows:
        row = res.iloc[selected.selection.rows[0]]
        date_text = (
            row["日付"].strftime("%Y-%m-%d")
            if pd.notna(row["日付"])
            else "-"
        )
        st.subheader(
            f"{row['件名']} ({row['会社名']} / {date_text})"
        )
        st.markdown("**内容・対応**\n\n" + str(row["内容"]))
        if pd.notna(row["所見"]):
            st.markdown("**所見・報告等**\n\n" + str(row["所見"]))

    csv_bytes = (
        res.drop(columns="_text").to_csv(index=False).encode("utf-8-sig")
    )
    st.download_button(
        "結果をCSVで保存",
        csv_bytes,
        "search_result.csv",
        "text/csv",
        width="stretch",
    )

with tab2:
    if res.empty:
        st.info("分析できる検索結果がありません。")
    else:
        topic_counts = res["トピック"].value_counts().head(15)
        st.bar_chart(
            topic_counts,
            alt="検索結果上位15件のトピック別件数",
        )
        monthly_counts = (
            res.dropna(subset=["日付"])
            .set_index("日付")
            .resample("MS")
            .size()
        )
        if not monthly_counts.empty:
            st.line_chart(
                monthly_counts,
                alt="検索結果の月別件数推移",
            )
