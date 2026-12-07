import os
import json
import re
import time
import streamlit as st
from dotenv import load_dotenv
from google import genai
from google.genai import types

# 環境変数の読み込み (.env から GEMINI_API_KEY や ADMIN_MODE 等を自動読込)
load_dotenv()

# --- 管理者モード判定 (環境変数 ADMIN_MODE が "true", "1", "yes" 等の場合に有効化) ---
ADMIN_MODE = os.getenv("ADMIN_MODE", "false").lower() in ["true", "1", "yes"]

# --- 検索エンジンの設定 ---
SEARCH_PRIMARY = os.getenv("SEARCH_PRIMARY_MODEL", "gemini-3.8-flash")
SEARCH_FALLBACK = os.getenv("SEARCH_FALLBACK_MODEL", "gemini-3.7-flash")
search_models = [SEARCH_PRIMARY, SEARCH_FALLBACK]

# --- 診断エンジンの設定 ---
PRIMARY_MODEL = os.getenv("DIAGNOSIS_PRIMARY_MODEL", "gemini-4-argon")
FALLBACK_MODEL = os.getenv("DIAGNOSIS_FALLBACK_MODEL", "gemini-3.8-flash")

# 確認用出力
print(f"検索モデル: {search_models}")
print(f"診断プライマリ: {PRIMARY_MODEL}")
print(f"診断フォールバック: {FALLBACK_MODEL}")

# Gemini SDK Client の初期化
client = genai.Client()

# 標準（既定）データ（2024年4月施行改正改善基準告示に準拠）
DEFAULT_STANDARDS = {
    "kakukin_general_default": 262,
    "kakukin_general_max": 270,
    "kakukin_general_rest_min": 24,
    
    "kakukin_garage_default": 288,
    "kakukin_garage_max": 300,
    "kakukin_garage_rest_min": 22,
    
    "nikkin_monthly_default": 288,
    "nikkin_monthly_max": 300,
    "nikkin_rest_target": 11,
    "nikkin_rest_min": 9,
    
    "annual_max": 3300,
    "as_of": "2024年4月施行基準（標準設定値）"
}

def fetch_latest_standards_from_web():
    """
    管理者モードで明示的に手動実行された時のみ呼び出されるWeb取得処理
    """
    prompt = """
    厚生労働省の最新の「自動車運転者の労働時間等の改善のための基準（改善基準告示）」における
    【タクシー運転者（一般・車庫待ち等）】の以下の数値基準と、参照した情報の確認年月を検索してください。

    以下の項目を含めた形式で回答してください:
    kakukin_general_default: [一般隔日勤務の原則月間拘束時間上限の数値(262)]
    kakukin_general_max: [一般隔日勤務の特例協定時月間拘束時間上限の数値(270)]
    kakukin_general_rest_min: [一般隔日勤務の最低継続休息時間の数値(24)]
    kakukin_garage_default: [車庫待ち等隔日勤務の原則月間拘束時間上限の数値(288)]
    kakukin_garage_max: [車庫待ち等隔日勤務の特例協定時月間拘束時間上限の数値(300)]
    kakukin_garage_rest_min: [車庫待ち等隔日勤務の最低継続休息時間の数値(22)]
    nikkin_monthly_max: [日勤の月間拘束時間原則上限の数値(288)]
    nikkin_rest_target: [日勤の目標継続休息時間の数値(11)]
    nikkin_rest_min: [日勤の最低継続休息時間の数値(9)]
    annual_max: [年間拘束時間上限の数値(3300)]
    as_of: [参照した最新の基準または確認年月]
    """
    
    last_error = None

    for model_name in search_models:
        max_attempts = 2
        for attempt in range(max_attempts):
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        tools=[types.Tool(google_search=types.GoogleSearch())],
                        temperature=0.1
                    )
                )
                text = response.text

                def extract_val(key, default):
                    match = re.search(f"{key}:\\s*(\\d+)", text)
                    return int(match.group(1)) if match else default

                as_of_match = re.search(r"as_of:\s*(.+)", text)
                as_of_str = as_of_match.group(1).strip() if as_of_match else "最新の改善基準告示"

                extracted = {
                    "kakukin_general_default": extract_val("kakukin_general_default", 262),
                    "kakukin_general_max": extract_val("kakukin_general_max", 270),
                    "kakukin_general_rest_min": extract_val("kakukin_general_rest_min", 24),
                    "kakukin_garage_default": extract_val("kakukin_garage_default", 288),
                    "kakukin_garage_max": extract_val("kakukin_garage_max", 300),
                    "kakukin_garage_rest_min": extract_val("kakukin_garage_rest_min", 22),
                    "nikkin_monthly_default": extract_val("nikkin_monthly_max", 288),
                    "nikkin_monthly_max": extract_val("nikkin_monthly_max", 300),
                    "nikkin_rest_target": extract_val("nikkin_rest_target", 11),
                    "nikkin_rest_min": extract_val("nikkin_rest_min", 9),
                    "annual_max": extract_val("annual_max", 3300),
                    "as_of": f"{as_of_str}（Web手動更新 via {model_name}）"
                }
                return extracted, True, None

            except Exception as e:
                last_error = f"{model_name} (Attempt {attempt+1}): {str(e)}"
                time.sleep(1)

    return DEFAULT_STANDARDS, False, last_error

# ページ基本設定
st.set_page_config(
    page_title="タクシー事業者向け 労務管理セルフ診断ツール",
    page_icon="🚕",
    layout="wide"
)

# セッション状態の初期化
if "standards_data" not in st.session_state:
    st.session_state.standards_data = DEFAULT_STANDARDS
if "is_live_data" not in st.session_state:
    st.session_state.is_live_data = False
if "err_msg" not in st.session_state:
    st.session_state.err_msg = None

st.title("🚕 タクシー事業者向け 労務管理セルフ診断")
st.markdown("⏱️ **所要時間：約5〜10分** ｜ 直近の勤務実績・勤務表を確認しながらご回答ください。")
st.caption("改善基準告示の主要項目および労働基準法上の労働時間・時間外労働等の基準をベースに、自社の労務管理上のリスクを診断します。")

# --- 管理者モード・手動更新パネル ---
if ADMIN_MODE:
    st.sidebar.markdown("### 🔑 管理者コントロール")
    st.sidebar.info("管理者モードが有効です（`ADMIN_MODE=true`）")
    if st.sidebar.button("🔄 告示基準データをWebから手動取得", use_container_width=True):
        with st.spinner("Webから最新データを検索取得中..."):
            fetched_std, success, err = fetch_latest_standards_from_web()
            st.session_state.standards_data = fetched_std
            st.session_state.is_live_data = success
            st.session_state.err_msg = err
            if success:
                st.toast("最新の告示基準データを取得しました！", icon="✅")
            else:
                st.toast("Web取得に失敗したため標準値にフォールバックしました", icon="⚠️")
        st.rerun()

std = st.session_state.standards_data
is_live_data = st.session_state.is_live_data
err_msg = st.session_state.err_msg

if is_live_data:
    st.success(f"🟢 **手動Web取得データ適用中**: 適用基準 `[{std['as_of']}]` を使用しています。")
else:
    st.info(f"📌 **標準データ適用中**: 適用基準 `[{std['as_of']}]` を使用しています。")
    if err_msg:
        with st.expander("🛠️ 手動取得時のエラー詳細（デバッグ用）"):
            st.code(err_msg)

st.info("""
※本診断は改善基準告示および労働基準法に基づくセルフチェックツールであり、直ちに法令違反等を断定するものではありません。
自社の労務管理上の弱点・リスク発見および管理体制の改善優先順位の把握にご活用ください。
""")

st.divider()

# ----------------------------------------------------
# 1. 基本情報・勤務形態の選択
# ----------------------------------------------------
st.subheader("1. 勤務形態および基本情報")

col_a, col_b = st.columns(2)

with col_a:
    work_type = st.radio(
        "1-1. 主な勤務形態を選択してください（必須）",
        ["日勤（昼勤・夜勤）", "隔日勤務（隔勤）"],
        help="選択した勤務形態に応じて、各設問の判定基準数値が自動的に切り替えられます。"
    )

    is_garage_waiting = st.radio(
        "1-2. 「車庫待ち等の自動車運転者」（駅待ち・客待ちメイン等）に該当しますか？",
        ["該当しない（通常のタクシー乗務）", "該当する（車庫待ち等）"],
        help="車庫待ち等運転者の場合、一般タクシーと異なり拘束時間や休息時間の特例規定（月間原則288h/特例300h、休息22h）が適用されます。"
    )

with col_b:
    is_hire = st.radio(
        "1-3. 「ハイヤー運転者」に該当しますか？",
        ["該当しない（一般タクシー等）", "該当する（ハイヤー専業等）"],
        help="ハイヤー運転者には一般的なタクシー用の改善基準告示表が適用されないため、個別管理が必要です。"
    )

    target_workers = st.selectbox(
        "1-4. 診断対象となる運転者数（規模）",
        ["10人未満", "10〜49人", "50〜99人", "100人以上"],
        help="対象人数規模に応じた実務上の確認手順をAIが自動提案します。"
    )

is_kakukin_selected = "隔日" in work_type
is_garage_selected = "該当する" in is_garage_waiting
is_hire_selected = "該当する" in is_hire

# 判定基準の厳格な適用マッピング
if is_hire_selected:
    current_work_label = "ハイヤー運転者（一般タクシー改善基準告示表の適用除外・個別管理対象）"
    rest_target_label = "ハイヤー適用基準"
    target_monthly_default = std["nikkin_monthly_default"]
    monthly_limit_normal = std["nikkin_monthly_default"]
    monthly_limit_special = std["nikkin_monthly_max"]
    min_rest_hours = std["nikkin_rest_min"]
elif is_garage_selected and is_kakukin_selected:
    current_work_label = f"車庫待ち等・隔日勤務 / 月間拘束時間 原則{std['kakukin_garage_default']}時間以内（特例{std['kakukin_garage_max']}時間以内）"
    rest_target_label = f"継続{std['kakukin_garage_rest_min']}時間以上"
    target_monthly_default = std["kakukin_garage_default"]
    monthly_limit_normal = std["kakukin_garage_default"]
    monthly_limit_special = std["kakukin_garage_max"]
    min_rest_hours = std["kakukin_garage_rest_min"]
elif is_kakukin_selected:
    current_work_label = f"一般タクシー・隔日勤務 / 月間拘束時間 原則{std['kakukin_general_default']}時間以内（特例{std['kakukin_general_max']}時間以内）"
    rest_target_label = f"継続{std['kakukin_general_rest_min']}時間以上"
    target_monthly_default = std["kakukin_general_default"]
    monthly_limit_normal = std["kakukin_general_default"]
    monthly_limit_special = std["kakukin_general_max"]
    min_rest_hours = std["kakukin_general_rest_min"]
else:
    current_work_label = f"日勤 / 月間拘束時間 原則{std['nikkin_monthly_default']}時間以内（協定時最大{std['nikkin_monthly_max']}時間以内）"
    rest_target_label = f"継続11時間以上を基本とし、9時間を下回らない"
    target_monthly_default = std["nikkin_monthly_default"]
    monthly_limit_normal = std["nikkin_monthly_default"]
    monthly_limit_special = std["nikkin_monthly_max"]
    min_rest_hours = std["nikkin_rest_min"]

if is_hire_selected:
    st.warning(f"⚠️ **適用判定注記**: 【{current_work_label}】 一般タクシーの告示数値と異なるため、個別点検が必要です。")
elif is_garage_selected and is_kakukin_selected:
    st.info(f"ℹ️ **適用判定注記**: 【{current_work_label}】 車庫待ち等の特例（月間原則288h/特例300h、休息22h）が適用されます。")
else:
    st.success(f"📌 **現在の適用判定基準**: 【{current_work_label}】 休息期間：【{rest_target_label}】")

# ----------------------------------------------------
# 2. 実務診断入力フォーム
# ----------------------------------------------------
with st.form("compliance_form"):

    st.subheader("2. 拘束時間・休息期間・運転時間")

    monthly_hours = st.number_input(
        f"2-1. 直近月における実際の月間拘束時間（時間）",
        min_value=0, max_value=400, value=target_monthly_default, step=1,
        key=f"monthly_hours_{work_type}_{is_garage_waiting}",
        help="※勤務形態に応じた原則上限・特例上限と照らし合わせて判定されます。"
    )

    has_special_agreetment_kaizen = st.radio(
        "2-2. 改善基準告示の「拘束時間延長に関する特例労使協定」を締結・届出していますか？",
        ["はい", "いいえ", "分からない"], index=0
    )

    rest_hours = st.number_input(
        "2-3. 勤務終了から次回勤務開始までの「継続休息時間」（時間）",
        min_value=0, max_value=48, value=min_rest_hours, step=1,
        key=f"rest_hours_{work_type}_{is_garage_waiting}"
    )

    drive_time_check = st.radio(
        "2-4. 改善基準告示上の「運転時間」が基準内であることを確認していますか？\n（・2日を平均して1日当たり 9時間以内 ／ ・2週間を平均して1週間当たり 44時間以内）",
        ["はい（常に確認・管理している）", "一部（意識しているが超過する場合がある）", "いいえ（確認していない）", "分からない"], index=0
    )

    consecutive_drive_check = st.radio(
        "2-5. 「連続運転時間」（4時間以内）および運転の中断（1回10分以上・合計30分以上、原則休憩扱い）を確認していますか？",
        ["はい（適切に中断・休憩を確保）", "一部（連続運転になりがち）", "いいえ（確認していない）", "分からない"], index=0
    )

    st.divider()
    st.subheader("3. 休日・シフト管理")

    holiday_spec = st.radio(
        "3-1. 就業規則や勤務表上で「法定休日」（原則週1日または4週4日）を明番（明け休み）や公休と区別して事前特定していますか？",
        ["はい（事前に明記している）", "一部（特定しているが曖昧）", "いいえ（明番＝休み扱いになっている）", "分からない"], index=0
    )

    holiday_work_check = st.radio(
        "3-2. 事前に特定した法定休日に労働させる場合、36協定の範囲内であることや、割増賃金・振替休日等の処理が適切に行われているか確認できていますか？",
        ["はい（適切に管理・処理している）", "一部（手続や計算に不安がある）", "いいえ", "分からない"], index=0
    )

    holiday_frequency_check = st.radio(
        "3-3. 直近の勤務実績で、法定休日労働が「2週間に1回以内」となっていることを確認していますか？",
        ["はい（2週間に1回以内を順守）", "一部（2週連続で発生する場合がある）", "いいえ（把握・管理していない）", "分からない"], index=0
    )

    st.divider()
    st.subheader("4. 労働時間の適正把握・乗務外労働")

    time_record_type = st.radio(
        "4-1. 労働時間を適正に把握するため、デジタコ・点呼・アルコールチェッカー等の客観的記録と自己申告等を適切に突き合わせて管理できていますか？",
        ["はい（突合して確認できている）", "一部（一部手書きや突合不足あり）", "いいえ", "分からない"], index=0
    )

    off_ride_work = st.radio(
        "4-2. 拘束時間に含まれる乗務外の作業（点検、洗車、点呼前後準備、手待時間等）が、不払労働にならず正しい「労働時間」として計上されているか確認していますか？",
        ["はい（適切に計上・把握している）", "一部（漏れがある可能性がある）", "いいえ", "分からない"], index=0
    )

    # 4-3. アプリ配車対応の追加設問
    app_dispatch_management = st.radio(
        "4-3. アプリ配車の受注待機時間・迎車時間を正しく拘束時間として計上し、かつ休憩時の配車割り込みを防ぐアプリ制御・ルール（休憩モード化等）を行っていますか？",
        ["はい（迎車・待機の労働時間計上および休憩時のアプリOFFルールを徹底）",
         "一部（迎車・待機は管理しているが、休憩中の配車通知オフやルール徹底が不十分）",
         "いいえ（アプリ配車の休憩制御や労働時間管理を行っていない）",
         "アプリ配車は導入していない・未対象"], index=0,
        help="アプリ配車の受諾待ち時間（手待時間）を休憩扱いにしてしまったり、休憩中に配車通知が入って休憩が中断されるリスクを防ぐための管理項目です。"
    )

    st.divider()
    st.subheader("5. 36協定・時間外労働")

    has_36_agreement = st.radio(
        "5-1. 時間外・休日労働に関する「36協定（特別条項付き含む）」を適切に締結・届出していますか？",
        ["はい", "一部（特別条項なし）", "いいえ", "分からない"], index=0
    )

    overtime_limit_check = st.radio(
        "5-2. 実際の労働時間について、労基法上の法定労働時間（原則1日8h/週40h）を超える時間外労働が36協定上限内に収まっていることを確認していますか？",
        ["はい（上限内で適正に管理）", "一部（超過の懸念・確認不足あり）", "いいえ（管理していない）", "分からない"], index=0
    )

    st.divider()
    st.subheader("6. 年次有給休暇・年間拘束時間")

    paid_leave_manage = st.radio(
        "6-1. 年10日以上付与対象者に対して「年5日以上の有休取得」を確実に行わせ、かつ管理簿で指定状況を管理していますか？",
        ["はい（取得＆管理簿で管理）", "一部（取得させているが管理簿がない）", "いいえ", "分からない"], index=0
    )

    submitted = st.form_submit_button("🔍 労務リスク診断を実行する", type="primary", use_container_width=True)

# ----------------------------------------------------
# 診断ロジックおよび結果表示
# ----------------------------------------------------
if submitted:
    st.divider()
    st.header("📋 診断・労務リスク評価結果")

    diagnoses = []

    def make_diag(item, status, score, points, problem, reason, action):
        return {
            "item": item,
            "status": status,
            "score": score,      # 優先順位ソート用（高いほどリスク大）
            "points": points,    # 100点満点評価用（0〜100点）
            "problem": problem,
            "reason": reason,
            "action": action
        }

    # 1. 月間拘束時間判定
    if is_hire_selected:
        diagnoses.append(make_diag("月間拘束時間（ハイヤー）", "🟡 要確認", 3, 50,
            "ハイヤー運転者のため、一般タクシー告示表の自動数値判定から除外されています。",
            "ハイヤー運転者には固有の労務管理基準・協定範囲が適用されます。",
            "ハイヤー適用基準に基づき、締結済みの労使協定内容と実働データを個別点検してください。"))
    else:
        if monthly_hours > monthly_limit_special:
            diagnoses.append(make_diag("月間拘束時間", "🔴 要改善", 5, 0,
                f"月間拘束時間（{monthly_hours}時間）が特例上限の{monthly_limit_special}時間を超過しています。",
                "特例上限を超える運用は法令違反（改善基準告示違反）となり、行政処分の対象となります。",
                f"シフトの見直し、勤務回数の調整、長距離運行等の発生要因を精査し、月{monthly_limit_special}時間以内に収めてください。"))
        elif monthly_hours > monthly_limit_normal:
            if has_special_agreetment_kaizen == "はい":
                diagnoses.append(make_diag("月間拘束時間", "🟡 要確認", 3, 50,
                    f"原則上限（{monthly_limit_normal}h）を超え{monthly_hours}hとなっていますが、特例協定が締結されています。",
                    "特例協定の適用条件（年6か月以内）および年間累計推移（年3,300h以内）との兼ね合いを確認する必要があります。",
                    "特例協定の内容を確認し、年間3,300時間以内に収まるペースで推移しているか累計点検してください。"))
            else:
                diagnoses.append(make_diag("月間拘束時間", "🟠 改善推奨", 4, 25,
                    f"原則上限（{monthly_limit_normal}h）を超過していますが、特例協定の締結・適用状態が不明確です。",
                    "特例協定なしで原則を超過した場合、告示基準に抵触する可能性があります。",
                    f"改善基準特例労使協定の手続き状況を確認し、必要に応じて拘束時間を月{monthly_limit_normal}h以内に抑制してください。"))
        else:
            diagnoses.append(make_diag("月間拘束時間", "🟢 適合", 1, 100,
                "なし", f"原則の月間上限（{monthly_limit_normal}時間以内）をクリアしています。",
                "年間拘束時間（年3,300時間以内）の累計推移を見据えて良好な管理を維持してください。"))

    # 2. 継続休息時間判定
    if not is_hire_selected:
        if rest_hours < min_rest_hours:
            diagnoses.append(make_diag("継続休息時間", "🔴 要改善", 5, 0,
                f"休息時間（{rest_hours}時間）が設定基準（継続{min_rest_hours}時間以上）未満です。",
                f"選択された勤務区分において継続{min_rest_hours}時間未満の休息は明確な基準下限を下回ります。",
                f"乗務終了から次回乗務開始までのインターバルを必ず【継続{min_rest_hours}時間以上】確保するシフトに改定してください。※「明番（明け休み）」を休息時間と正しく識別して管理が必要です。"))
        else:
            if is_kakukin_selected and rest_hours == min_rest_hours:
                diagnoses.append(make_diag("継続休息時間", "🟢 適合", 1, 100,
                    "なし", f"隔日勤務の最低基準（継続{min_rest_hours}時間）を確保できています。",
                    "今後も継続的なインターバル確保を行ってください。"))
            elif not is_kakukin_selected and rest_hours < std["nikkin_rest_target"]:
                diagnoses.append(make_diag("継続休息時間（日勤）", "🟡 要確認", 3, 50,
                    f"最低下限（9時間）はクリアしていますが、基本目標（11時間）を下回っています（{rest_hours}時間）。",
                    "現行基準では「継続11時間以上与えるよう努めること（基本）」と規定されています。",
                    "可能な限り勤務間インターバルを11時間以上に延ばす運用を検討してください。"))
            else:
                diagnoses.append(make_diag("継続休息時間", "🟢 良好", 0, 100,
                    "なし", "基準を十分に満たす休息期間が確保されています。",
                    "非常に良好な運用です。現行の勤務管理を維持してください。"))

    # 3. 運転時間・連続運転時間判定
    if "はい" in drive_time_check:
        diagnoses.append(make_diag("改善基準上の運転時間管理", "🟢 良好", 0, 100,
            "なし", "2日を平均して1日当たり9時間以内・2週間を平均して1週間当たり44時間以内の運転時間基準が適切に把握されています。",
            "引き続き適正な運転時間管理を継続してください。"))
    elif "一部" in drive_time_check or "分からない" in drive_time_check:
        diagnoses.append(make_diag("改善基準上の運転時間管理", "🟡 要確認", 3, 50,
            "2日平均9hや2週間平均44hの運転時間集計が不十分な可能性があります。",
            "拘束時間だけでなく、運転時間そのものの超過も改善基準告示違反となります。",
            "デジタコ等のデータから「運転時間」を抽出・集計する運用を整えてください。"))
    else:
        diagnoses.append(make_diag("改善基準上の運転時間管理", "🟠 改善推奨", 4, 25,
            "運転時間の集計・確認が行われていません。",
            "長距離運行や繁忙期に運転時間の上限を超過するリスクがあります。",
            "乗務日報やシステム上で運転時間を可視化する仕組みを導入してください。"))

    if "はい" in consecutive_drive_check:
        diagnoses.append(make_diag("連続運転時間の管理", "🟢 良好", 0, 100,
            "なし", "連続運転4時間以内および適切な運転中断（1回10分以上・計30分以上）が確保されています。",
            "引き続き安全運行と疲労軽減のための休憩確保を行ってください。"))
    else:
        diagnoses.append(make_diag("連続運転時間の管理", "🟡 要確認", 3, 50,
            "連続運転（4時間超過）に対する運転中断・休憩確保の確認が不十分な可能性があります。",
            "長時間連続運転はドライバーの疲労蓄積と重大事故リスクに直結します。",
            "デジタコデータ等で連続運転時間をチェックし、運転中断の指示を行ってください。"))

    # 4. 休日管理・法定休日労働
    if "はい" in holiday_spec:
        diagnoses.append(make_diag("法定休日の事前特定", "🟢 良好", 0, 100,
            "なし", "就業規則・シフト上で法定休日と明番が明確に区別されています。", "現状の運用を継続してください。"))
    else:
        diagnoses.append(make_diag("法定休日の事前特定", "🟠 改善推奨", 4, 25,
            "明番（明け休み）と法定休日の区別が曖昧になっている可能性があります。",
            "明番は休息期間であり法定休日とは別概念です。区別がない場合、割増賃金計算等の不備に繋がります。",
            "シフト表上で「明」「公休」「法定休日」の区分を明確に明記・事前特定してください。"))

    if "はい" in holiday_work_check:
        diagnoses.append(make_diag("法定休日労働の労務手続・計算", "🟢 良好", 0, 100,
            "なし", "法定休日における労働について、36協定の範囲内かつ割増賃金・振替等の処理が適正に行われています。",
            "引き続き適正な運用を行ってください。"))
    else:
        diagnoses.append(make_diag("法定休日労働の労務手続・計算", "🟠 改善推奨", 4, 25,
            "法定休日労働における36協定・割増賃金手当等の処理に不備がある可能性があります。",
            "事前に特定した法定休日に労働させる場合は、36協定や割増賃金率の確認が必要です。",
            "法定休日出勤時の36協定適用関係、割増賃金率の計算運用を総点検してください。"))

    if "はい" in holiday_frequency_check:
        diagnoses.append(make_diag("法定休日労働の頻度（2週1回以内）", "🟢 良好", 0, 100,
            "なし", "法定休日労働が告示基準である「2週間に1回以内」に収まっています。", "運用を維持してください。"))
    else:
        diagnoses.append(make_diag("法定休日労働の頻度（2週1回以内）", "🟡 要確認", 3, 50,
            "休日労働が2週連続で発生するなど、基準を超過している可能性があります。",
            "告示上、休日労働は「2週間に1回以内」と制限されています。",
            "連続での休日出勤を避けるよう勤務表作成ルールを見直してください。"))

    # 5. 乗務外労働・アプリ配車管理
    if "はい" in off_ride_work:
        diagnoses.append(make_diag("乗務外の「労働時間」把握", "🟢 良好", 0, 100,
            "なし", "乗務外作業（点検・洗車・準備等）が正しい労働時間として集計されています。", "現行体制を維持してください。"))
    else:
        diagnoses.append(make_diag("乗務外の「労働時間」把握", "🟠 改善推奨", 4, 25,
            "乗務外作業（点検・洗車・準備等）が適切に労働時間として把握されていない可能性があります。",
            "「乗務時間＝労働時間」とみなすと実労働時間が過小評価され、不払リスクが生じます。",
            "点呼前後作業や洗車・手待時間等の標準作業時間を設定し、適正に計上されているか確認してください。"))

    # 4-3 アプリ配車対応の判定追加
    if "はい" in app_dispatch_management:
        diagnoses.append(make_diag("アプリ配車・迎車の時間管理", "🟢 良好", 0, 100,
            "なし", "アプリ配車時の待機・迎車時間が正しく労働時間として管理され、休憩時のアプリオフ運用も徹底されています。",
            "アプリ運用の定着を今後も継続してください。"))
    elif "未対象" in app_dispatch_management:
        diagnoses.append(make_diag("アプリ配車・迎車の時間管理", "🟢 良好", 0, 100,
            "なし", "アプリ配車未導入（対象外）のため評価スキップ。", "自社の運行形態に応じた管理を継続してください。"))
    elif "一部" in app_dispatch_management:
        diagnoses.append(make_diag("アプリ配車・迎車の時間管理", "🟡 要確認", 3, 50,
            "休憩中の配車通知の受諾や、アプリを入れたままの「手待時間（待機）」が休憩扱いになっている懸念があります。",
            "配車リクエストに応じる義務がある待機時間は労働時間（手待時間）であり、休憩ではありません。また休憩中の配車通知は連続運転中断を阻害します。",
            "乗務員に対し「休憩時は必ずアプリを休憩モード/オフラインにする」運用ルールを点呼等で徹底周知してください。"))
    else:
        diagnoses.append(make_diag("アプリ配車・迎車の時間管理", "🟠 改善推奨", 4, 25,
            "アプリ配車の受諾待ち時間や迎車時間、休憩時の制御ルールが確立されていません。",
            "実車時間のみを労働時間と誤認したり、アプリ配車によって休憩が形骸化・未付与（労基法違反）となるリスクがあります。",
            "デジタコ/勤怠の打刻ルールとアプリの休憩モード切り替え手順をセットでマニュアル化・指導してください。"))

    # 6. 時間外労働
    if "はい" in overtime_limit_check:
        diagnoses.append(make_diag("36協定・時間外労働上限管理", "🟢 良好", 0, 100,
            "なし", "法定労働時間を超える時間外労働が36協定枠内で適正に管理されています。", "運用を維持してください。"))
    else:
        diagnoses.append(make_diag("36協定・時間外労働上限管理", "🟠 改善推奨", 4, 25,
            "時間外労働の実績把握や36協定上限の確認が不十分な可能性があります。",
            "労基法上の時間外労働上限の厳守が必要です。",
            "月ごとの時間外労働時間を個別集計し、36協定限度時間との対比を行ってください。"))

    # 7. 客観的記録・有休
    if "いいえ" in time_record_type or "分からない" in time_record_type:
        diagnoses.append(make_diag("客観的記録との突き合わせ", "🟡 要確認", 3, 50,
            "客観的記録との突合が不足している可能性があります。",
            "適正な労働時間把握のためにはデジタコや点呼記録等の突き合わせが有効です。",
            "デジタコ乗務記録やアルコール検知器のログを活用した時間突合の運用を検討してください。"))

    if "いいえ" in paid_leave_manage or "分からない" in paid_leave_manage:
        diagnoses.append(make_diag("年5日有休管理簿", "🟡 要確認", 3, 50,
            "年5日有給休暇の確実な取得および管理簿の整備状況の確認が必要です。",
            "年5日の有休取得義務は企業側の管理責任が問われる項目です。",
            "年次有給休暇管理簿を作成・更新し、取得基準日からの取得日数を一括管理してください。"))

    # ------------------------------------------------
    # 📊 総合診断サマリー & 総合得点（100点満点）の算出
    # ------------------------------------------------
    total_score = sum(d["points"] for d in diagnoses) / len(diagnoses) if diagnoses else 100

    count_red = sum(1 for d in diagnoses if d["status"] == "🔴 要改善")
    count_orange = sum(1 for d in diagnoses if d["status"] == "🟠 改善推奨")
    count_yellow = sum(1 for d in diagnoses if d["status"] == "🟡 要確認")
    count_green = sum(1 for d in diagnoses if d["status"] in ["🟢 適合", "🟢 良好"])

    st.subheader("📊 総合診断サマリー & 遵守スコア")

    if total_score >= 90:
        st.success(f"🟢 **総合評価スコア：{total_score:.1f}点 / 100点満点 （判定：優良）** — 重大な法令リスクは検出されませんでした。")
    elif total_score >= 75:
        st.info(f"ℹ️ **総合評価スコア：{total_score:.1f}点 / 100点満点 （判定：おおむね良好）** — 一部要確認項目がありますが、適正に管理されています。")
    elif total_score >= 60:
        st.warning(f"⚠️ **総合評価スコア：{total_score:.1f}点 / 100点満点 （判定：注意）** — 複数の改善推奨・要確認項目があります。見直しを推奨します。")
    else:
        st.error(f"🚨 **総合評価スコア：{total_score:.1f}点 / 100点満点 （判定：要改善）** — 迅速な是正が必要な高リスク項目が含まれています。")

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("🔴 要改善", f"{count_red} 項目")
    m2.metric("🟠 改善推奨", f"{count_orange} 項目")
    m3.metric("🟡 要確認", f"{count_yellow} 項目")
    m4.metric("🟢 適合 / 良好", f"{count_green} 項目")

    st.divider()

    # ------------------------------------------------
    # 🚨 優先して確認・改善すべきTOP3項目
    # ------------------------------------------------
    sorted_diagnoses = sorted(diagnoses, key=lambda x: x["score"], reverse=True)
    top_risks = [d for d in sorted_diagnoses if d["score"] >= 3][:3]

    st.subheader("🚨 優先して確認・改善すべきTOP3項目")
    if top_risks:
        for idx, risk in enumerate(top_risks, 1):
            with st.expander(f"【優先順位 {idx}】{risk['status']} （個別評価: {risk['points']}点） ： {risk['item']}", expanded=True):
                st.markdown(f"**📌 現状の状況・課題**: {risk['problem']}")
                st.markdown(f"**❓ なぜ確認が必要か（リスク）**: {risk['reason']}")
                st.markdown(f"**💡 まず確認・推奨するアクション**: {risk['action']}")
    else:
        st.success("🟢 優先対応が必要な高リスク項目はありません。現行の良好な運用を維持してください。")

    st.divider()
    st.subheader("📑 全診断項目の詳細一覧（各項目点数評価つき）")

    for diag in diagnoses:
        col1, col2 = st.columns([1.2, 3])
        with col1:
            st.markdown(f"### {diag['status']}")
            st.caption(f"**{diag['item']}**")
            st.markdown(f"**評価点数: `{diag['points']}点` / 100点**")
        with col2:
            st.write(f"**【状態・課題】** {diag['problem']}")
            st.write(f"**【対応アクション】** {diag['action']}")
        st.divider()

    # ------------------------------------------------
    # AIによる現場実践アクションプラン生成
    # ------------------------------------------------
    st.subheader("🤖 AIによる現場実践アクションプラン（実行手順）")
    
    models_to_try = [PRIMARY_MODEL, FALLBACK_MODEL]

    system_instruction = f"""
【ペルソナ・前提条件】
- あなたは、タクシー業界の運行管理・労務管理および「改善基準告示」に精通した、実務経験豊富なプロフェッショナル・コンサルタントです。
- 単なる学問的な法令解説ではなく、実際のタクシー事業者の現場（運行管理者や経営層）が直面する課題に寄り添った、実践的で具体的なアドバイスを提供してください。
- 文体は丁寧で信頼感のあるトーン（です・ます調）を維持し、威圧的・断定的な表現は避けてください。

【絶対条件（MUST）】
1. 最新基準の遵守:
   - 適用されている最新基準（{std['as_of']}）に基づき、経営者・運行管理者・労務担当者が「誰が・いつまでに・何を・どの帳票を使って確認・実行するか」まで落とし込んだ具体策を出力してください。
   - 一般タクシー隔日勤務の場合は「継続休息時間：継続24時間以上」「月間拘束：原則262h（特例270h）」を前提とし、車庫待ち等の場合は「継続休息時間：継続22時間以上」「月間拘束：原則288h（特例300h）」を前提として解説してください。
2. アプリ配車運用への指導:
   - アプリ配車導入企業で手待時間（待機時間）の混同や休憩阻害のリスクが検出されている場合、点呼時での「休憩モード切り替え手順」の徹底や、客待ち・配車待ちを明確に区分する実務的指導を必ず盛り込んでください。
3. 日本語の厳守（ハングル文字等の混入禁止）:
   - 出力は必ず自然な日本語のみで行ってください。ハングル文字、中国語の簡体字・繁体字など、日本語以外の文字や記号が混入することを固く禁じます。
4. 法的境界線の死守（社労士法への配慮）:
   - 本ツールは簡易セルフチェックおよび社内運用の目安です。「行政指導が確定している」「確実に違法である」といった断定表現や、社会保険労務士の独占業務領域に踏み込む法的断定は行わないでください。
"""

    risk_summary = [f"{d['item']}:{d['status']}({d['points']}点)" for d in top_risks] if top_risks else ["全項目適合（特記すべきリスクなし）"]

    prompt = f"""
以下の診断結果（総合スコア: {total_score:.1f}点）に基づき、経営層・現場管理者が即座に動ける具体的アクションプランを出力してください。

【入力データ】
- 勤務形態: 
{work_type} / 車庫待ち該当: {is_garage_waiting}
- 対象人数規模: 
{target_workers}
- 直近の月間拘束時間: 
{monthly_hours}時間 (上限基準: 原則{monthly_limit_normal}h / 特例{monthly_limit_special}h)
- 継続休息時間: 
{rest_hours}時間 (最低基準: 継続{min_rest_hours}h以上)
- アプリ配車管理状況:
{app_dispatch_management}
- 検出されたリスク項目・スコア: 
{risk_summary}

【出力フォーマット】
1. 貴社の労務管理における現状評価と重点テーマ（総合スコアを踏まえた総括）
2. 担当者別・期限付アクションプラン（「誰が」「いつまでに」「何を・どの帳票で確認・改善するか」）
   - 【経営者・所長】
   - 【運行管理者・労務担当者】
3. 現場で誤解しやすいポイントのワンポイント解説（「明番」と法定休日の区別、アプリ配車時の休憩（配車通知オフ）運用の重要性等）
"""

    response_text = None
    used_model_name = None

    with st.spinner("AIが現場向け改善アクションプランを生成中..."):
        for current_model in models_to_try:
            if response_text:
                break
            try:
                response = client.models.generate_content(
                    model=current_model,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=system_instruction,
                        temperature=0.1
                    )
                )
                response_text = response.text
                used_model_name = current_model
            except Exception:
                pass

        if response_text:
            st.markdown(response_text)
            st.caption(f"⚙️ Generated by `{used_model_name}`")
        else:
            st.error("現在AIモデルが混雑しています。再度「🔍 労務リスク診断を実行する」を押してください。")