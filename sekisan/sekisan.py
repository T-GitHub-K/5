import streamlit as st
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
import matplotlib.ticker as ticker
import platform
import io

# --- 日本語フォント（豆腐文字）対策 ---
if platform.system() == 'Windows':
    plt.rcParams['font.family'] = 'Meiryo'
elif platform.system() == 'Darwin': # Mac
    plt.rcParams['font.family'] = 'Hiragino Sans'
else: # Linux / Streamlit Cloud等
    plt.rcParams['font.family'] = 'sans-serif'

st.title("積算歩合・最適率シミュレーションツール")

# 1. パラメータ設定
st.sidebar.header("1. 全体パラメータ設定")
shotei_hours = st.sidebar.number_input("所定時間 (h)", min_value=0.0, value=171.0, step=1.0)
overtime_hours = st.sidebar.number_input("残業時間 (h)", min_value=0.0, value=45.0, step=1.0)
midnight_hours = st.sidebar.number_input("深夜時間 (h)", min_value=0.0, value=48.0, step=1.0)
min_hourly_wage = st.sidebar.number_input("最低賃金時間単価 (円)", min_value=0, value=1280, step=10)

# 総労働時間 ＝ 所定時間 ＋ 残業時間
total_labor_hours = shotei_hours + overtime_hours

st.sidebar.markdown("---")
st.sidebar.metric("総労働時間 (所定＋残業)", f"{total_labor_hours:.1f} h")

st.header("2. CSVデータのアップロード")
st.write("必須カラム: `No`, `設定営収`, `最終歩率` (※歩率は55や55.5等の数値の場合は100で割って適用されます。Noは1から自動採番されます)")

encoding_option = st.selectbox(
    "ファイルの文字コードを選択してください",
    ["Auto (自動判定)", "UTF-8", "Shift-JIS (cp932)"]
)

uploaded_file = st.file_uploader("CSVファイルをドラッグ＆ドロップしてください", type=["csv"])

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

    required_cols = ['設定営収', '最終歩率']
    cols = list(df.columns)
    rename_mapping = {}
    for c in cols:
        sc = str(c).strip()
        if '営収' in sc:
            rename_mapping[c] = '設定営収'
        elif '歩率' in sc:
            rename_mapping[c] = '最終歩率'
            
    df = df.rename(columns=rename_mapping)

    if not all(col in df.columns for col in required_cols):
        st.error(f"CSVファイルに必須カラム（設定営収, 最終歩率）が含まれていません。現在のカラム: {list(df.columns)}")
        st.stop()

    # 数値化（カンマ・%・空白付きの文字列にも対応）
    for c in ['設定営収', '最終歩率']:
        df[c] = pd.to_numeric(
            df[c].astype(str).str.replace(',', '', regex=False).str.replace('%', '', regex=False).str.strip(),
            errors='coerce'
        )
    df = df.dropna(subset=['設定営収', '最終歩率']).reset_index(drop=True)

    # No0行（設定営収=0 かつ 最終歩率あり）があれば、CSV内の位置に関わらず先頭に移動する
    zero_mask = df['設定営収'] == 0
    if zero_mask.any():
        df = pd.concat([df[zero_mask].iloc[[0]], df[~zero_mask]], ignore_index=True)

    # No0行（設定営収=0 かつ最終歩率あり）の有無を判定
    # 先頭行の設定営収が0ならNo0として扱い、Noは0から、なければ従来どおり1から採番する
    has_zero_row = bool(len(df) > 0 and df.loc[0, '設定営収'] == 0)  # 上で先頭に移動済み
    if has_zero_row:
        df['No'] = range(0, len(df))
    else:
        df['No'] = range(1, len(df) + 1)

    # df['設定営収'] = df['設定営収'] / 100.0
    # df['最終歩率'] = df['最終歩率'] / 100.0
    
    if df['最終歩率'].max() > 1.0:
       df['最終歩率'] = df['最終歩率'] / 100.0

    # 係数の計算
    denom = total_labor_hours + (overtime_hours * 0.25) + (midnight_hours * 0.25)
    
    if denom > 0:
        raw_ot_coeff = (overtime_hours * 0.25 / denom) * 100
        raw_mid_coeff = (midnight_hours * 0.25 / denom) * 100
        ot_coeff = np.floor(raw_ot_coeff * 100) / 100
        mid_coeff = np.floor(raw_mid_coeff * 100) / 100
    else:
        ot_coeff = 0.0
        mid_coeff = 0.0

    base_coeff = 100.0 - (ot_coeff + mid_coeff)
    df['基本歩率'] = df['最終歩率'] * (base_coeff / 100.0)

    # No0行を分離（No1の設定営収未満の場合に適用する歩率）
    zero_row_df = None
    zero_base_rate = None
    if has_zero_row:
        zero_row_df = df.iloc[[0]].copy()
        zero_base_rate = float(zero_row_df.iloc[0]['基本歩率'])
        zero_row_df['積算歩率'] = zero_base_rate
        df = df.iloc[1:].reset_index(drop=True)
        if df.empty:
            st.error("No0の行以外に有効なデータ（No1以降）がありません。")
            st.stop()
        st.info(f"ℹ️ No0（設定営収=0）の歩率を検出しました。設定営収が最低値 No1（{df['設定営収'].min():,.0f}）未満の場合は、基本歩率 `{zero_base_rate:.4%}` で計算します。")

    sekisan_rates = []
    for i, row in df.iterrows():
        s_eigyo = row['設定営収']
        b_rate = row['基本歩率']
        
        if i == 0:
            s_rate = b_rate
        else:
            prev_row = df.iloc[i - 1]
            prev_eigyo = prev_row['設定営収']
            prev_b_rate = prev_row['基本歩率']
            
            diff_eigyo = s_eigyo - prev_eigyo
            if diff_eigyo > 0:
                s_rate = ((s_eigyo * b_rate) - (prev_eigyo * prev_b_rate)) / diff_eigyo
            else:
                s_rate = b_rate
        sekisan_rates.append(s_rate)

    df['積算歩率'] = sekisan_rates

    # 3. 積算歩合表
    st.header("3. 積算歩合表")
    st.write(f"**算出係数情報**: 残業係数: `{ot_coeff:.2f}%` | 深夜係数: `{mid_coeff:.2f}%` | 基本係数: `{base_coeff:.2f}%`")
    
    summary_display_cols = ['No', '設定営収', '最終歩率', '基本歩率', '積算歩率']
    if has_zero_row:
        summary_df = pd.concat([zero_row_df[summary_display_cols], df[summary_display_cols]], ignore_index=True)
    else:
        summary_df = df[summary_display_cols]
    st.dataframe(summary_df.style.format({
        "No": "{:,.0f}",
        "設定営収": "{:,.0f}",
        "最終歩率": "{:.2%}",
        "基本歩率": "{:.4%}",
        "積算歩率": "{:.4%}"
    }))

    def calculate_salary_from_table(target_sales):
        # No0がある場合、No1の設定営収未満はNo0の歩率で計算
        if has_zero_row and target_sales < df['設定営収'].min():
            return np.ceil(target_sales * zero_base_rate)
        total_sal = 0.0
        prev_e = 0.0
        for i, row in df.iterrows():
            curr_e = row['設定営収']
            rate = row['積算歩率']
            
            if target_sales >= curr_e:
                seg_sales = curr_e - prev_e if i > 0 else curr_e
                total_sal += np.ceil(seg_sales * rate)
                prev_e = curr_e
            else:
                seg_sales = target_sales - prev_e
                total_sal += np.ceil(seg_sales * rate)
                break
        return np.ceil(total_sal)

    df['最低賃金保証額'] = np.ceil(shotei_hours * min_hourly_wage)
    df['積算計算支給額'] = df['設定営収'].apply(calculate_salary_from_table)
    df['実質賃率'] = df['積算計算支給額'] / df['設定営収']

    # 4. 計算結果一覧
    st.header("4. 計算結果一覧")
    display_cols = ['No', '設定営収', '最終歩率', '積算歩率', '最低賃金保証額', '積算計算支給額', '実質賃率']
    
    total_revenue = df['設定営収'].sum()
    total_payout = df['積算計算支給額'].sum()
    overall_labor_rate = total_payout / total_revenue if total_revenue > 0 else 0

    total_row = pd.DataFrame([{
        'No': '【合計 / 全体賃率】',
        '設定営収': total_revenue,
        '最終歩率': 0,
        '積算歩率': 0,
        '最低賃金保証額': df['最低賃金保証額'].sum(),
        '積算計算支給額': total_payout,
        '実質賃率': overall_labor_rate
    }])
    
    display_df = pd.concat([df[display_cols], total_row], ignore_index=True)

    st.dataframe(display_df.style.format({
        "No": "{}",
        "設定営収": "{:,.0f}",
        "最終歩率": lambda x: f"{x:.2%}" if isinstance(x, float) and x > 0 else "-",
        "積算歩率": lambda x: f"{x:.4%}" if isinstance(x, float) and x > 0 else "-",
        "最低賃金保証額": "{:,.0f}",
        "積算計算支給額": "{:,.0f}",
        "実質賃率": "{:.2%}"
    }))

    # 5. 分析グラフ出力
    st.header("5. 分析グラフ出力")
    
    fig, ax = plt.subplots(figsize=(10, 6))
    sorted_df = df.sort_values('設定営収')
    
    ax.plot(sorted_df['設定営収'], sorted_df['積算計算支給額'], label='積算計算支給額', color='blue', marker='o', linewidth=2)
    ax.plot(sorted_df['設定営収'], sorted_df['最低賃金保証額'], label='最低賃金保証額', color='red', linestyle='--', alpha=0.7)
    
    for _, row in df.iterrows():
        ax.axvline(row['設定営収'], color='green', linestyle=':', alpha=0.3)
        
    ax.xaxis.set_major_formatter(ticker.FuncFormatter(lambda x, p: f'{int(x):,}円'))
    ax.yaxis.set_major_formatter(ticker.FuncFormatter(lambda y, p: f'{int(y):,}円'))

    ax.set_title("設定営収に対する積算計算支給額の推移")
    ax.set_xlabel("設定営収")
    ax.set_ylabel("支給額")
    ax.legend()
    ax.grid(True)
    
    plt.tight_layout()
    st.pyplot(fig)

    # 6. 個別シミュレーション機能
    st.header("6. 個別シミュレーション機能")
    st.write("任意の営業収入やパラメータを入力して、新規ロジックによる手当や支給額を確認できます。")
    
    col1, col2, col3, col4 = st.columns(4)
    with col1:
        sim_sales = st.number_input("営業収入 (円)", min_value=0, value=600000, step=10000)
    with col2:
        sim_shotei = st.number_input("所定時間 (h)", min_value=0.0, value=shotei_hours, step=1.0)
    with col3:
        sim_overtime = st.number_input("残業時間 (h)", min_value=0.0, value=overtime_hours, step=1.0)
    with col4:
        sim_midnight = st.number_input("深夜時間 (h)", min_value=0.0, value=midnight_hours, step=1.0)
        
    # シミュレーション用の総労働時間（所定時間 ＋ 残業時間）
    sim_total_labor_hours = sim_shotei + sim_overtime
    st.info(f"⏱️ **シミュレーション総労働時間 (所定＋残業)**: `{sim_total_labor_hours:.1f} h`")
        
    if st.button("シミュレーション実行"):
        sim_total_hours = sim_shotei + sim_overtime
        
        matched_row = df[df['設定営収'] >= sim_sales]
        if has_zero_row and sim_sales < df['設定営収'].min():
            # 設定営収の一番低い値（No1）未満 → No0の歩率
            sim_base_rate = zero_base_rate
        elif not matched_row.empty:
            sim_base_rate = matched_row.iloc[0]['基本歩率']
        else:
            sim_base_rate = df.iloc[-1]['基本歩率']
            
        sim_base_salary = sim_sales * sim_base_rate
        sim_ot_allowance = (sim_base_salary / sim_total_hours * sim_overtime * 0.25) if sim_total_hours > 0 else 0
        sim_mid_allowance = (sim_base_salary / sim_total_hours * sim_midnight * 0.25) if sim_total_hours > 0 else 0
        
        sim_over60_allowance = 0.0
        if sim_overtime > 60:
            sim_over60_allowance = (sim_base_salary / sim_total_hours * (sim_overtime - 60) * 0.25) if sim_total_hours > 0 else 0
            
        sim_total_allowances_salary = sim_base_salary + sim_ot_allowance + sim_mid_allowance + sim_over60_allowance
        sim_min_wage = sim_shotei * min_hourly_wage
        
        sim_final_salary = max(sim_total_allowances_salary, sim_min_wage)
        sim_effective_rate = sim_final_salary / sim_sales if sim_sales > 0 else 0
        
        st.success("--- シミュレーション結果 ---")
        sc1, sc2, sc3 = st.columns(3)
        sc1.metric("基本歩合給", f"{round(sim_base_salary):,} 円")
        sc1.metric("残業手当", f"{round(sim_ot_allowance):,} 円")
        
        sc2.metric("深夜手当", f"{round(sim_mid_allowance):,} 円")
        sc2.metric("60時間超残業手当", f"{round(sim_over60_allowance):,} 円")
        
        sc3.metric("手当等合計支給額", f"{round(sim_total_allowances_salary):,} 円")
        sc3.metric("最低賃金保証額 (所定×単価)", f"{round(sim_min_wage):,} 円")
        
        st.markdown(f"### 💡 最終支給額（比較後）: **{round(sim_final_salary):,} 円** （実質賃率: `{sim_effective_rate:.2%}`）")