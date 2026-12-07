import numpy as np
import pandas as pd
import matplotlib.pyplot as plt

# 日本語フォントの設定（Windows環境向け）
plt.rcParams['font.family'] = 'MS Gothic'


def calculate_new_salary(sales, total_hours, over_hours, night_hours, threshold, base_rate, high_rate=0.60):
    """
    新制度（積算歩合）に基づく支給額計算ロジック
    
    ・足切り額以下の営業収入：基準歩率 (base_rate) を適用
    ・足切り額超過部分：高歩率 (high_rate) を適用
    ・割増賃金（残業・深夜）は基準歩率から得られる時給換算額をベースに計算
    """
    # 1. 基本歩合給の計算（累増歩合/足切り適用）
    if sales <= threshold:
        base_pay = sales * base_rate
    else:
        # 足切り超過部分に高歩率を適用する例
        base_pay = (threshold * base_rate) + ((sales - threshold) * high_rate)

    # 2. 割増賃金の算定基礎となる時給換算額 M
    # ※ 総労働時間が0の場合はエラー回避のため0とする
    m_rate = (sales * base_rate) / total_hours if total_hours > 0 else 0

    # 3. 割増手当の計算（時間外25%、深夜25%）
    overtime_pay = m_rate * 0.25 * over_hours
    night_pay = m_rate * 0.25 * night_hours

    # 4. 新制度での総支給額
    total_new_salary = base_pay + overtime_pay + night_pay
    return total_new_salary


def run_grid_search(df):
    """
    旧制度の支給額と新制度の支給額の誤差（RMSE）を最小化する
    「最適足切り額」と「最適基準歩率」を探索する
    """
    best_rmse = float('inf')
    best_threshold = 0
    best_base_rate = 0.0

    # 探索範囲の設定
    threshold_candidates = np.arange(400000, 700000, 10000)  # 40万〜70万円（1万円刻み）
    base_rate_candidates = np.arange(0.45, 0.58, 0.005)       # 45%〜58%（0.5%刻み）

    for th in threshold_candidates:
        for rate in base_rate_candidates:
            new_salaries = []
            for _, row in df.iterrows():
                new_sal = calculate_new_salary(
                    sales=row['sales'],
                    total_hours=row['total_hours'],
                    over_hours=row['over_hours'],
                    night_hours=row['night_hours'],
                    threshold=th,
                    base_rate=rate
                )
                new_salaries.append(new_sal)

            # 実質賃率の誤差（RMSE）を計算
            # 旧制度での実質歩率 vs 新制度での実質歩率の差分を計測
            old_rates = df['old_salary'] / df['sales']
            new_rates = np.array(new_salaries) / df['sales']
            
            rmse = np.sqrt(np.mean((old_rates - new_rates) ** 2))

            if rmse < best_rmse:
                best_rmse = rmse
                best_threshold = th
                best_base_rate = rate

    return best_threshold, best_base_rate, best_rmse


def plot_simulation_results(df_results, opt_threshold, opt_base_rate):
    """
    シミュレーション結果のグラフ可視化
    """
    fig, axes = plt.subplots(1, 2, figsize=(14, 6))

    # 1. 営業収入 vs 支給額（旧 vs 新）
    axes[0].scatter(df_results['sales'] / 10000, df_results['old_salary'] / 10000, 
                    alpha=0.6, color='gray', label='旧制度支給額', marker='o')
    axes[0].scatter(df_results['sales'] / 10000, df_results['new_salary'] / 10000, 
                    alpha=0.7, color='blue', label='新制度支給額（積算歩合）', marker='^')

    # 足切り額のラインを表示
    axes[0].axvline(x=opt_threshold / 10000, color='red', linestyle='--', 
                    label=f'最適足切り額 ({opt_threshold/10000:.0f}万円)')

    axes[0].set_title('営業収入と支給額の相関（旧 vs 新）', fontsize=12, fontweight='bold')
    axes[0].set_xlabel('営業収入（万円）', fontsize=10)
    axes[0].set_ylabel('総支給額（万円）', fontsize=10)
    axes[0].grid(True, linestyle=':', alpha=0.6)
    axes[0].legend()

    # 2. 差額分布（新給与 - 旧給与）
    diff_values = (df_results['new_salary'] - df_results['old_salary']) / 10000
    colors = ['crimson' if x < 0 else 'limegreen' for x in diff_values]

    axes[1].bar(range(len(diff_values)), diff_values, color=colors, alpha=0.8)
    axes[1].axhline(y=0, color='black', linewidth=1)

    axes[1].set_title('個人別の支給差額分布（新給与 - 旧給与）', fontsize=12, fontweight='bold')
    axes[1].set_xlabel('乗務員インデックス', fontsize=10)
    axes[1].set_ylabel('差額（万円）', fontsize=10)
    axes[1].grid(True, linestyle=':', alpha=0.6)

    plt.suptitle(f'積算歩合最適化シミュレーション結果 (足切り: {opt_threshold/10000:.0f}万円 / 基準歩率: {opt_base_rate*100:.2f}%)', 
                 fontsize=14, fontweight='bold')
    plt.tight_layout()
    plt.show()


def analyze_disadvantaged_drivers(df_results, threshold_amount=0):
    """
    不利益変更（旧給与より下がる乗務員）の自動抽出および原因分析
    """
    df_results['diff'] = df_results['new_salary'] - df_results['old_salary']
    df_results['diff_rate'] = (df_results['diff'] / df_results['old_salary']) * 100

    # 減額対象者を抽出
    disadvantaged_df = df_results[df_results['diff'] < -threshold_amount].copy()

    print("\n" + "=" * 70)
    print("【不利益変更（手取り減少）対象者の分析結果】")
    print(f"該当人数: {len(disadvantaged_df)} 名 / 全体 {len(df_results)} 名中 "
          f"({len(disadvantaged_df) / len(df_results) * 100:.1f}%)")
    print("=" * 70)

    if len(disadvantaged_df) == 0:
        print("旧給与を下回る乗務員は存在しません（全員維持または増額）。")
        return disadvantaged_df

    # 減少理由の判定
    reasons = []
    avg_over = df_results['over_hours'].mean()

    for _, row in disadvantaged_df.iterrows():
        reason_list = []
        if row['sales'] < 580000:
            reason_list.append("営業収入が足切り未満")
        if row['over_hours'] < avg_over * 0.7:
            reason_list.append("時間外（残業）が全体平均より少ない")
        if row['night_hours'] == 0:
            reason_list.append("深夜労働がない（昼勤主体）")

        if not reason_list:
            reason_list.append("歩率改定による影響（全社調整範囲内）")

        reasons.append(" / ".join(reason_list))

    disadvantaged_df['減額要因'] = reasons

    # 表示用フォーマット整形
    summary_cols = ['sales', 'old_salary', 'new_salary', 'diff', 'diff_rate', 'over_hours', '減額要因']
    display_df = disadvantaged_df[summary_cols].copy()
    display_df.columns = ['営業収入', '旧給与', '新給与', '差額(円)', '変動率(%)', '残業時間', '主な減額要因']
    display_df = display_df.sort_values(by='差額(円)')

    pd.set_option('display.max_columns', None)
    pd.set_option('display.width', 1000)
    print(display_df.to_string(formatters={
        '営業収入': '{:,.0f}'.format,
        '旧給与': '{:,.0f}'.format,
        '新給与': '{:,.0f}'.format,
        '差額(円)': '{:,.0f}'.format,
        '変動率(%)': '{:.2f}%'.format,
        '残業時間': '{:.1f}h'.format
    }))

    return disadvantaged_df


# ==============================================================================
# メイン処理ブロック
# ==============================================================================
if __name__ == "__main__":
    # --- サンプルデータの生成（実データがある場合は pd.read_csv 等で読み込んでください） ---
    np.random.seed(42)
    n_drivers = 50

    sales_data = np.random.normal(550000, 80000, n_drivers).clip(380000, 750000)
    total_hours_data = np.random.normal(170, 10, n_drivers).clip(150, 190)
    over_hours_data = np.random.normal(30, 12, n_drivers).clip(0, 50)
    night_hours_data = np.random.normal(15, 8, n_drivers).clip(0, 35)

    # 旧給与（一律で約55%相当の支給を行っていたと仮定）
    old_salary_data = sales_data * 0.55

    df = pd.DataFrame({
        'sales': sales_data,
        'total_hours': total_hours_data,
        'over_hours': over_hours_data,
        'night_hours': night_hours_data,
        'old_salary': old_salary_data
    })

    # --- 1. 最適パラメータの探索 ---
    opt_threshold, opt_base_rate, opt_rmse = run_grid_search(df)

    print(f"最適足切り額: {opt_threshold:,.0f}円")
    print(f"最適基準歩率: {opt_base_rate * 100:.2f}%")
    print(f"全社賃率の標準誤差(RMSE): {opt_rmse * 100:.2f}%")

    # --- 2. 最適パラメータによる新給与の算出 ---
    df['new_salary'] = [
        calculate_new_salary(
            row['sales'], row['total_hours'], row['over_hours'], row['night_hours'],
            opt_threshold, opt_base_rate
        )
        for _, row in df.iterrows()
    ]

    # --- 3. 不利益変更対象者の抽出と要因分析 ---
    analyze_disadvantaged_drivers(df)

    # --- 4. グラフの描画 ---
    plot_simulation_results(df, opt_threshold, opt_base_rate)