import streamlit as st
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
import platform
import io

# --- 日本語フォント（豆腐文字）対策 ---
if platform.system() == 'Windows':
    plt.rcParams['font.family'] = 'Meiryo'
elif platform.system() == 'Darwin': # Mac
    plt.rcParams['font.family'] = 'Hiragino Sans'
else: # Linux / Streamlit Cloud等
    plt.rcParams['font.family'] = 'sans-serif'

st.title("積算歩合最適率 生成・シミュレーションツール（賃率カーブ連動型）")

st.sidebar.header("1. 全体パラメータ設定")
target_labor_rate = st.sidebar.number_input("全体の目標賃率 (例: 0.55)", min_value=0.0, max_value=1.0, value=0.55, step=0.01)
min_rate = st.sidebar.number_input("最低賃率 (例: 0.40)", min_value=0.0, max_value=1.0, value=0.40, step=0.01)
max_rate = st.sidebar.number_input("最高賃率 (例: 0.65)", min_value=0.0, max_value=1.0, value=0.65, step=0.01)
min_hourly_wage = st.sidebar.number_input("最低賃金時間単価 (円)", min_value=0, value=1280, step=10)

st.header("2. CSVデータのアップロード")
st.write("必須カラム: `社員ID`（または社員CD）, `営業収入`, `総労働時間`, `残業時間`, `深夜時間`, `旧支給額`")

encoding_option = st.selectbox(
    "ファイルの文字コードを選択してください",
    ["Auto (自動判定・改善版)", "UTF-8", "Shift-JIS (cp932)"]
)

uploaded_file = st.file_uploader("CSVファイルをドラッグ＆ドロップしてください", type=["csv"])

# 最低賃金計算：総労働時間 × 最低賃金時間単価（端数切り上げ）
def calculate_min_wage(total_hours, min_wage_unit):
    return np.ceil(min_wage_unit * total_hours)

if uploaded_file is not None:
    try:
        bytes_data = uploaded_file.getvalue()
        df = None
        detected_encoding = ""

        if "Auto" in encoding_option:
            encodings_to_try = ['utf-8-sig', 'utf-8', 'cp932', 'shift_jis']
            for enc in encodings_to_try:
                try:
                    df = pd.read_csv(io.BytesIO(bytes_data), encoding=enc)
                    detected_encoding = enc
                    break
                except UnicodeDecodeError:
                    continue
            if df is None:
                st.error("自動判定に失敗しました。文字コードを手動（UTF-8 または Shift-JIS）で選択してください。")
                st.stop()
            else:
                st.info(f"ℹ️ 文字コードを自動検出しました: `{detected_encoding}`")
        elif "UTF-8" in encoding_option:
            df = pd.read_csv(io.BytesIO(bytes_data), encoding='utf-8')
        else:
            df = pd.read_csv(io.BytesIO(bytes_data), encoding='cp932')

    except Exception as e:
        st.error(f"ファイルの読み込みに失敗しました。エラー詳細: {e}")
        st.stop()

    if '社員CD' in df.columns and '社員ID' not in df.columns:
        df['社員ID'] = df['社員CD']

    # 各行の旧賃率（旧支給額 / 営業収入）を計算し、カーブ形状のベースとする
    df['旧賃率'] = df['旧支給額'] / df['営業収入']

    # 最低賃金保証額の算出
    df['最低賃金保証額'] = df.apply(
        lambda row: calculate_min_wage(row['総労働時間'], min_hourly_wage), 
        axis=1
    )
    
    # 3. 営業収入の棚（ステップ）の作成と最適化（最大50分割）
    st.header("3. 営業収入の棚（階級）設定と最適歩率の逆算")
    num_bins = st.slider("棚（階級）の分割数", min_value=3, max_value=50, value=10)
    
    min_sales = df['営業収入'].min()
    max_sales = df['営業収入'].max()
    
    bins = np.linspace(min_sales, max_sales, num_bins + 1)
    df['棚'] = pd.cut(df['営業収入'], bins=bins, include_lowest=True)
    
    total_revenue = df['営業収入'].sum()
    target_total_payout = total_revenue * target_labor_rate
    
    # 読み込んだCSVデータの各棚における「旧賃率カーブの傾向」を反映した歩率生成関数
    def generate_curve_summary_df(scale_factor):
        shelf_summary = []
        for i in range(len(bins)-1):
            bin_min = bins[i]
            bin_max = bins[i+1]
            
            sub_df = df[(df['営業収入'] >= bin_min) & (df['営業収入'] <= bin_max)] if i == 0 else df[(df['営業収入'] > bin_min) & (df['営業収入'] <= bin_max)]
            
            count = len(sub_df)
            avg_sales = sub_df['営業収入'].mean() if count > 0 else (bin_min + bin_max) / 2
            
            # 棚内にデータがある場合はその平均旧賃率（カーブ形状）をベースにし、なければ線形補間
            if count > 0 and not sub_df['旧賃率'].isnull().all():
                base_shelf_rate = sub_df['旧賃率'].mean()
            else:
                ratio = i / (num_bins - 1) if num_bins > 1 else 0.5
                base_shelf_rate = min_rate + (max_rate - min_rate) * ratio
            
            # スケール係数をかけつつ、設定された最低賃率・最高賃率の枠内に必ず収める（クランプ）
            calc_rate = round(float(np.clip(base_shelf_rate * scale_factor, min_rate, max_rate)), 4)
            
            shelf_summary.append({
                "棚番号": i + 1,
                "最小営業収入": bin_min,
                "最大営業収入": bin_max,
                "対象社員数": count,
                "平均営業収入": avg_sales,
                "積算歩率": calc_rate
            })
        return pd.DataFrame(shelf_summary)

    # 各計算段階（各棚の差額）ごとに端数切り上げ（np.ceil）を行う積算関数
    def calc_progressive_salary_with_summary(sales, summary_df):
        total_salary = 0.0
        for idx, s_row in summary_df.iterrows():
            b_min = s_row['最小営業収入']
            b_max = s_row['最大営業収入']
            rate = s_row['積算歩率']
            
            if sales > b_min:
                actual_in_bin = max(0.0, min(float(sales), b_max) - b_min)
                if idx == 0:
                    actual_in_bin = min(float(sales), b_max)
                bin_salary = np.ceil(actual_in_bin * rate)
                total_salary += bin_salary
                
        if total_salary == 0 and sales > 0:
            total_salary = np.ceil(sales * min_rate)
        return total_salary

    # 元データの賃率カーブ形状を維持しながら、全体の賃率が目標値を超えず、かつ限界まで近づく最適化探索
    best_scale = 1.0
    best_summary = generate_curve_summary_df(1.0)
    min_diff = float('inf')
    
    for test_scale in np.linspace(0.4, 1.6, 300):
        temp_summary = generate_curve_summary_df(test_scale)
        temp_calc = df['営業収入'].apply(lambda s: calc_progressive_salary_with_summary(s, temp_summary))
        temp_final = np.maximum(temp_calc, df['最低賃金保証額']).sum()
        
        diff = target_total_payout - temp_final
        if 0 <= diff < min_diff:
            min_diff = diff
            best_scale = test_scale
            best_summary = temp_summary

    summary_df = best_summary
    
    st.subheader(f"棚ごとの最適積算歩率設定表（CSV賃率カーブ連動・全体賃率 {target_labor_rate:.2%} に限界まで最適化）")
    st.dataframe(summary_df.style.format({
        "最小営業収入": "{:,.0f}",
        "最大営業収入": "{:,.0f}",
        "平均営業収入": "{:,.0f}",
        "積算歩率": "{:.2%}"
    }))

    # 各社員ごとの計算
    df['積算計算支給額'] = df['営業収入'].apply(lambda s: calc_progressive_salary_with_summary(s, summary_df))
    df['新支給額'] = df[['積算計算支給額', '最低賃金保証額']].max(axis=1)
    df['差額(新-旧)'] = df['新支給額'] - df['旧支給額']
    df['実質賃率'] = df['新支給額'] / df['営業収入']

    actual_achieved_rate = df['新支給額'].sum() / total_revenue
    st.info(f"💡 現在のパラメータでの実現全体賃率: **{actual_achieved_rate:.4%}** （目標: {target_labor_rate:.2%} に限界まで接近 / 設定賃率枠: {min_rate:.1%} 〜 {max_rate:.1%}）")

    st.subheader("社員別 計算結果一覧")
    display_cols = ['社員ID', '営業収入', '総労働時間', '残業時間', '深夜時間', '旧支給額', '最低賃金保証額', '積算計算支給額', '新支給額', '差額(新-旧)', '実質賃率']
    
    # 合計行の作成
    total_row = pd.DataFrame([{
        '社員ID': '【合計 / 全体賃率】',
        '営業収入': df['営業収入'].sum(),
        '総労働時間': df['総労働時間'].sum(),
        '残業時間': df['残業時間'].sum(),
        '深夜時間': df['深夜時間'].sum(),
        '旧支給額': df['旧支給額'].sum(),
        '最低賃金保証額': df['最低賃金保証額'].sum(),
        '積算計算支給額': df['積算計算支給額'].sum(),
        '新支給額': df['新支給額'].sum(),
        '差額(新-旧)': df['差額(新-旧)'].sum(),
        '実質賃率': actual_achieved_rate
    }])
    
    display_df = pd.concat([df[display_cols], total_row], ignore_index=True)

    st.dataframe(display_df.style.format({
        "営業収入": "{:,.0f}",
        "総労働時間": "{:,.1f}",
        "残業時間": "{:,.1f}",
        "深夜時間": "{:,.1f}",
        "旧支給額": "{:,.0f}",
        "最低賃金保証額": "{:,.0f}",
        "積算計算支給額": "{:,.0f}",
        "新支給額": "{:,.0f}",
        "差額(新-旧)": "{:+,.0f}",
        "実質賃率": "{:.2%}"
    }))

    # 4. 可視化グラフ出力（上段の推移図のみ）
    st.header("4. 分析グラフ出力")
    
    fig, ax = plt.subplots(figsize=(10, 6))
    
    sorted_df = df.sort_values('営業収入')
    
    ax.scatter(df['営業収入'], df['旧支給額'], label='旧支給額', color='gray', alpha=0.6)
    ax.plot(sorted_df['営業収入'], sorted_df['新支給額'], label='新支給額（積算歩合・カーブ連動最適化）', color='blue', alpha=0.8, linewidth=2)
    ax.scatter(df['営業収入'], df['最低賃金保証額'], label='最低賃金保証額', color='red', marker='x', alpha=0.5)
    
    for b in bins:
        ax.axvline(b, color='green', linestyle='--', alpha=0.3)
        
    ax.set_title("営業収入に対する支給額の推移（新旧比較・最低賃金保証）")
    ax.set_xlabel("営業収入")
    ax.set_ylabel("支給額")
    ax.legend()
    ax.grid(True)
    
    plt.tight_layout()
    st.pyplot(fig)

    # 5. 個別入力によるシミュレーション機能
    st.header("5. 個別データ入力シミュレーション")
    st.write("任意の営業収入や労働時間を入力して、最適化された積算歩合方式による支給額を確認できます。")
    
    col1, col2, col3, col4 = st.columns(4)
    with col1:
        sim_sales = st.number_input("営業収入 (円)", min_value=0, value=460000, step=10000)
    with col2:
        sim_total_hours = st.number_input("総労働時間 (h)", min_value=0.0, value=170.0, step=1.0)
    with col3:
        sim_overtime = st.number_input("残業時間 (h)", min_value=0.0, value=20.0, step=1.0)
    with col4:
        sim_midnight = st.number_input("深夜時間 (h)", min_value=0.0, value=10.0, step=1.0)
        
    if st.button("シミュレーション実行"):
        sim_calc_salary = calc_progressive_salary_with_summary(sim_sales, summary_df)
        sim_min_wage = calculate_min_wage(sim_total_hours, min_hourly_wage)
        sim_final_salary = max(sim_calc_salary, sim_min_wage)
        sim_effective_rate = sim_final_salary / sim_sales if sim_sales > 0 else 0
        
        st.success("--- シミュレーション結果 ---")
        col_a, col_b, col_c, col_d = st.columns(4)
        col_a.metric("最低賃金保証額", f"{sim_min_wage:,.0f} 円")
        col_b.metric("積算計算支給額", f"{sim_calc_salary:,.0f} 円")
        col_c.metric("最終支給額（比較後）", f"{sim_final_salary:,.0f} 円")
        col_d.metric("実質賃率", f"{sim_effective_rate:.2%}")
        
        if sim_calc_salary < sim_min_wage:
            st.info("ℹ️ 計算支給額が最低賃金保証額を下回ったため、**最低賃金保証額が適用**されています。")