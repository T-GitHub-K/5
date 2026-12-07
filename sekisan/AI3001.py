import numpy as np
import pandas as pd
import matplotlib.pyplot as plt

# 日本語フォントの設定（Windows環境向け）
plt.rcParams['font.family'] = 'MS Gothic'

import matplotlib.pyplot as plt
import matplotlib.font_manager as fm
import numpy as np

# ------------------------------------------------------------------------------
# 【文字化け対策】Windows標準のメイリオ/MSゴシックを明示的に読み込む
# ------------------------------------------------------------------------------
try:
    # メイリオまたはMSゴシックの指定
    plt.rcParams['font.family'] = 'sans-serif'
    plt.rcParams['font.sans-serif'] = ['Meiryo', 'MS Gothic', 'Yu Gothic', 'TakaoPGothic']
    plt.rcParams['axes.unicode_minus'] = False # マイナス記号の文字化け防止
except Exception as e:
    pass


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
    シミュレーション結果のグラフ可視化（文字化け完全防止版）
    """
    fig, axes = plt.subplots(1, 2, figsize=(15, 6.5))

    # 差額（万円）の計算
    df_results['diff_man'] = (df_results['new_salary'] - df_results['old_salary']) / 10000

    # ----------------------------------------------------
    # 1. 営業収入 vs 支給額（旧 vs 新）
    # ----------------------------------------------------
    axes[0].scatter(df_results['sales'] / 10000, df_results['old_salary'] / 10000, 
                    alpha=0.6, color='gray', label='旧制度支給額', marker='o')
    axes[0].scatter(df_results['sales'] / 10000, df_results['new_salary'] / 10000, 
                    alpha=0.7, color='blue', label='新制度支給額（積算歩合）', marker='^')

    # 足切り額の破線
    axes[0].axvline(x=opt_threshold / 10000, color='red', linestyle='--', 
                    label=f'最適足切り額 ({opt_threshold/10000:.0f}万円)')

    axes[0].set_title('① 営業収入と支給額の相関（旧 vs 新）', fontsize=12, fontweight='bold')
    axes[0].set_xlabel('営業収入（万円）', fontsize=10)
    axes[0].set_ylabel('総支給額（万円）', fontsize=10)
    axes[0].grid(True, linestyle=':', alpha=0.6)
    axes[0].legend(loc='upper left')

    # 注釈 1: 点の重なり説明
    axes[0].text(0.03, 0.05, 
                 '■ 凡例の見方:\n'
                 '・灰色(旧)と青(新)の点が重なる = 従来の手取りを維持\n'
                 f'・赤破線({opt_threshold/10000:.0f}万円)超過分 = 高歩率適用エリア',
                 transform=axes[0].transAxes, fontsize=9,
                 bbox=dict(boxstyle='round,pad=0.5', facecolor='whitesmoke', edgecolor='gray', alpha=0.9))

    # ----------------------------------------------------
    # 2. 個人別の支給差額分布（新給与 - 旧給与）
    # ----------------------------------------------------
    diff_values = df_results['diff_man'].values
    colors = ['crimson' if x < 0 else 'limegreen' for x in diff_values]

    # 棒グラフ描画
    axes[1].bar(range(len(diff_values)), diff_values, color=colors, alpha=0.8)
    axes[1].axhline(y=0, color='black', linewidth=1.2)

    axes[1].set_title('② 個人別の給与差額［新給与 - 旧給与］', fontsize=12, fontweight='bold')
    axes[1].set_xlabel('乗務員（個人ID）', fontsize=10)
    axes[1].set_ylabel('手取り変動額（万円）', fontsize=10)
    axes[1].grid(True, linestyle=':', alpha=0.6)

    # 表示枠の縦幅調整
    min_val, max_val = min(diff_values), max(diff_values)
    axes[1].set_ylim(min_val - 2.0, max_val + 2.0)

    min_idx = int(np.argmin(diff_values))
    max_idx = int(np.argmax(diff_values))

    # 注釈 2: 減額（赤色）箇所の矢印注釈
    if diff_values[min_idx] < 0:
        axes[1].annotate(f'最大手取り減少\n({diff_values[min_idx]:.2f}万円)',
                         xy=(min_idx, diff_values[min_idx]),
                         xytext=(min_idx, diff_values[min_idx] - 1.0),
                         ha='center',
                         arrowprops=dict(facecolor='crimson', shrink=0.05, width=1, headwidth=5),
                         bbox=dict(boxstyle='round,pad=0.3', facecolor='mistyrose', edgecolor='crimson', alpha=0.9),
                         fontsize=8)

    # 注釈 3: 増額（緑色）箇所の矢印注釈
    if diff_values[max_idx] > 0:
        axes[1].annotate(f'最大手取り増加\n(+{diff_values[max_idx]:.2f}万円)',
                         xy=(max_idx, diff_values[max_idx]),
                         xytext=(max_idx, diff_values[max_idx] + 1.0),
                         ha='center',
                         arrowprops=dict(facecolor='limegreen', shrink=0.05, width=1, headwidth=5),
                         bbox=dict(boxstyle='round,pad=0.3', facecolor='honeydew', edgecolor='limegreen', alpha=0.9),
                         fontsize=8)

    # 注釈 4: 棒グラフの意味説明ボックス
    axes[1].text(0.03, 0.82,
                 '■ 棒グラフの見方:\n'
                 '・上向き(緑): 新制度で給与アップ\n'
                 '・下向き(赤): 新制度で給与ダウン\n'
                 '・0ライン付近: 旧給与と同等維持',
                 transform=axes[1].transAxes, fontsize=9,
                 bbox=dict(boxstyle='round,pad=0.4', facecolor='white', edgecolor='gray', alpha=0.9))

    # 全体タイトル
    plt.suptitle(f'積算歩合最適化シミュレーション (足切り: {opt_threshold/10000:.0f}万円 / 基準歩率: {opt_base_rate*100:.2f}%)', 
                 fontsize=13, fontweight='bold')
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
# メイン処理ブロック（CSV読み込み版）
# ==============================================================================
if __name__ == "__main__":
    # --- 1. CSVファイルの読み込み ---
    # ※ CSVファイルのパスを適宜指定してください
    csv_file_path = "drivers_data.csv"
    
    try:
        # 文字化け対策として encoding='utf-8-sig' (Excel出力のCSV用) を指定
        df = pd.read_csv(csv_file_path, encoding='utf-8-sig')
        print(f"データ読み込み成功: {len(df)} 件のデータを処理します。")
    except FileNotFoundError:
        print(f"エラー: 指定されたファイル '{csv_file_path}' が見つかりません。")
        exit()

    # カラム名のマッピング（CSV側の項目名が異なる場合の対応）
    # 左側のキー（'営業収入'等）を実際のCSVの列名に合わせて変更してください
    column_mapping = {
        '営業収入': 'sales',
        '総労働時間': 'total_hours',
        '残業時間': 'over_hours',
        '深夜時間': 'night_hours',
        '旧支給額': 'old_salary'
    }
    
    # 列名が存在する場合はリネーム処理を実施
    df = df.rename(columns=column_mapping)

    # 必須カラムのチェック
    required_cols = ['sales', 'total_hours', 'over_hours', 'night_hours', 'old_salary']
    missing_cols = [col for col in required_cols if col not in df.columns]
    if missing_cols:
        print(f"エラー: CSVファイルに以下の必須列が含まれていません: {missing_cols}")
        exit()

    # 数値データへの変換と欠損値処理（空欄は0で補填）
    for col in required_cols:
        df[col] = pd.to_numeric(df[col], errors='coerce').fillna(0)

    # --- 2. 最適パラメータの探索 ---
    opt_threshold, opt_base_rate, opt_rmse = run_grid_search(df)

    print(f"\n最適足切り額: {opt_threshold:,.0f}円")
    print(f"最適基準歩率: {opt_base_rate * 100:.2f}%")
    print(f"全社賃率の標準誤差(RMSE): {opt_rmse * 100:.2f}%")

    # --- 3. 最適パラメータによる新給与の算出 ---
    df['new_salary'] = [
        calculate_new_salary(
            row['sales'], row['total_hours'], row['over_hours'], row['night_hours'],
            opt_threshold, opt_base_rate
        )
        for _, row in df.iterrows()
    ]

    # --- 4. 不利益変更対象者の抽出と要因分析 ---
    analyze_disadvantaged_drivers(df)

    # --- 5. グラフの描画 ---
    plot_simulation_results(df, opt_threshold, opt_base_rate)