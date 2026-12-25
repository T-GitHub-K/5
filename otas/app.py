# app.py  ---  起動: .venv\Scripts\streamlit.exe run app.py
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
    "その他・分類外": "その他・分類外",   # ★追加
}
OTHER_SHEET = "その他・分類外"   # ★追加
COLS = ["No", "日付", "トピック", "頻度", "件名", "内容", "所見", "キーワード",
        "会社名", "製品区分", "機能分野", "担当者", "所要時間", "元行"]
COLS_OTHER = ["No", "日付", "分類区分", "トピック", "件名", "内容", "所見", "キーワード",
              "会社名", "製品区分", "機能分野", "担当者", "所要時間", "元行"]

st.set_page_config(page_title="日報ナレッジ検索", layout="wide")


def norm(s: str) -> str:
    return unicodedata.normalize("NFKC", str(s)).lower()


@st.cache_data(show_spinner="日報を読み込み中…")
def load() -> pd.DataFrame:
    frames = []
    for cat, sheet in SHEETS.items():
        df = pd.read_excel(XLSX, sheet_name=sheet, header=3)
        if len(df.columns) != 14:
            raise ValueError(
                f"シート「{sheet}」の列数が不正です。"
                f"必要: 14列、実際: {len(df.columns)}列"
            )
        if sheet == OTHER_SHEET:
            df.columns = COLS_OTHER
            df["頻度"] = 0
        else:
            df.columns = COLS
            df["分類区分"] = ""
            df["頻度"] = pd.to_numeric(df["頻度"], errors="coerce")
        df.insert(0, "カテゴリ", cat)
        frames.append(df)
    df = pd.concat(frames, ignore_index=True)
    df["日付"] = pd.to_datetime(df["日付"], errors="coerce")
    df["_text"] = (df[["トピック", "件名", "内容", "所見", "キーワード", "会社名"]]
                   .fillna("").astype(str).agg(" ".join, axis=1).map(norm))
    return df


if not XLSX.exists():
    st.error(f"入力ファイルが見つかりません: {XLSX}", title="Excelブックを配置してください")
    st.stop()

try:
    df = load()
except (FileNotFoundError, ValueError) as error:
    st.error(str(error), title="Excelブックを読み込めません")
    st.stop()

# ---------------- サイドバー(絞り込み) ----------------
st.sidebar.header("絞り込み")
cats = st.sidebar.multiselect("カテゴリ", list(SHEETS), default=list(SHEETS))
d = df[df["カテゴリ"].isin(cats)]
topics = st.sidebar.multiselect("トピック", sorted(d["トピック"].dropna().astype(str).unique()))
products = st.sidebar.multiselect("製品区分", sorted(d["製品区分"].dropna().astype(str).unique()))
company = st.sidebar.text_input("会社名(部分一致)")
d_with_dates = df["日付"].dropna()
if d_with_dates.empty:
    period = None
else:
    dmin = d_with_dates.min().date()
    dmax = d_with_dates.max().date()
    period_start = st.sidebar.date_input(
        "開始日",
        value=dmin,
        min_value=dmin,
        max_value=dmax,
        key="period_start",
    )
    period_end = st.sidebar.date_input(
        "終了日",
        value=dmax,
        min_value=dmin,
        max_value=dmax,
        key="period_end",
    )
    if period_end < period_start:
        st.sidebar.warning("終了日には開始日以降の日付を指定してください。")
        period_end = period_start
    period = (period_start, period_end)
incl_nodate = st.sidebar.checkbox("日付なしの行も含める", value=True)
kubun = st.sidebar.multiselect(
    "分類区分(その他・分類外のみ)",
    sorted(d["分類区分"].replace("", pd.NA).dropna().astype(str).unique()),
)
sort_by = st.sidebar.radio("並び順", ["頻度が高い順", "新しい順"])

# ---------------- 検索ボックス ----------------
st.title("日報ナレッジ検索(2026)")
q = st.text_input("キーワード(スペース区切りでAND検索)", placeholder="例: 納金機 エラー  /  VPN 接続")

mask = pd.Series(True, index=d.index)
for term in norm(q).split():
    mask &= d["_text"].str.contains(re.escape(term), regex=True)
if topics:
    mask &= d["トピック"].isin(topics)
if products:
    mask &= d["製品区分"].isin(products)
if company:
    mask &= d["会社名"].fillna("").str.contains(company, regex=False)
if kubun:                                        # ★追加
    mask &= d["分類区分"].isin(kubun)
if isinstance(period, tuple) and len(period) == 2:
    in_period = d["日付"].between(pd.Timestamp(period[0]), pd.Timestamp(period[1]))   # ★変更
    mask &= (in_period | d["日付"].isna()) if incl_nodate else in_period
res = d[mask]
res = (res.sort_values(["頻度", "日付"], ascending=[False, False])
       if sort_by == "頻度が高い順" else res.sort_values("日付", ascending=False))

# ---------------- 結果表示 ----------------
c1, c2, c3 = st.columns(3)
c1.metric("ヒット件数", f"{len(res):,}")
c2.metric("該当会社数", f"{res['会社名'].nunique():,}")
c3.metric("主なトピック", res["トピック"].mode().iat[0] if res["トピック"].notna().any() else "-")   # ★変更

tab1, tab2 = st.tabs(["検索結果", "頻度分析"])
with tab1:
    show = ["カテゴリ", "分類区分", "日付", "トピック", "頻度", "件名", "会社名", "担当者", "キーワード"]
    ev = st.dataframe(
        res[show],
        hide_index=True,
        height=380,
        on_select="rerun",
        selection_mode="single-row",
        key="search_results",
        alt="検索条件に一致した日報の一覧",
    )
    if ev.selection.rows:                       # 行を選ぶと下に全文表示
        r = res.iloc[ev.selection.rows[0]]
        dt = f"{r['日付']:%Y-%m-%d}" if pd.notna(r["日付"]) else "日付なし"   # ★変更
        st.subheader(f"{r['件名']}  ({r['会社名']} / {dt})")
        st.markdown("**内容・対応**\n\n" + str(r["内容"]))
        if pd.notna(r["所見"]):
            st.markdown("**所見・報告等**\n\n" + str(r["所見"]))
    st.download_button(
        "結果をCSVで保存",
        res.drop(columns="_text").to_csv(index=False).encode("utf-8-sig"),
        "search_result.csv",
        "text/csv",
        width="stretch",
    )
with tab2:
    if res.empty:
        st.info("分析できる検索結果がありません。")
    else:
        topic_counts = res["トピック"].value_counts().head(15)
        st.bar_chart(topic_counts, alt="検索結果上位15件のトピック別件数")
        monthly_counts = (
            res.dropna(subset=["日付"])
            .set_index("日付")
            .resample("MS")
            .size()
        )
        if not monthly_counts.empty:
            st.line_chart(monthly_counts, alt="検索結果の月別件数推移")