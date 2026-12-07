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
PRIMARY_MODEL = os.getenv("DIAGNOSIS_PRIMARY_MODEL", "gemini-3.8-flash")
FALLBACK_MODEL = os.getenv("DIAGNOSIS_FALLBACK_MODEL", "gemini-3.7-flash")

# 確認用出力
print(f"検索モデル: {search_models}")
print(f"診断プライマリ: {PRIMARY_MODEL}")
print(f"診断フォールバック: {FALLBACK_MODEL}")

# Gemini SDK Client の初期化
client = genai.Client()

# 標準（既定）データ（手動取得を行わない場合はこの基準値で動作）
DEFAULT_STANDARDS = {
    "kakukin_monthly_default": 262,
    "kakukin_monthly_max": 270,
    "kakukin_rest_min": 22,
    "nikkin_monthly_max": 288,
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
    【タクシー運転者（ハイヤー・バス・トラックを除く）】の以下の数値基準と、参照した情報の確認年月を検索してください。

    ※重要：バスやトラックの基準（月294時間など）と混同しないでください。タクシー日勤の月間拘束時間原則上限は288時間です。

    以下の項目を含めた形式で回答してください:
    kakukin_monthly_default: [隔日勤務の原則月間拘束時間上限の数値(通常262)]
    kakukin_monthly_max: [隔日勤務の特例協定時月間拘束時間上限の数値(通常270)]
    kakukin_rest_min: [隔日勤務の最低継続休息時間の数値(通常22)]
    nikkin_monthly_max: [日勤の月間拘束時間原則上限の数値(通常288)]
    nikkin_rest_target: [日勤の目標継続休息時間の数値(通常11)]
    nikkin_rest_min: [日勤の最低継続休息時間の数値(通常9)]
    annual_max: [年間拘束時間上限の数値(通常3300)]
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
                        tools=[types.Tool(google_search=types.GoogleSearch())]
                    )
                )
                text = response.text

                def extract_val(key, default):
                    match = re.search(f"{key}:\\s*(\\d+)", text)
                    return int(match.group(1)) if match else default

                as_of_match = re.search(r"as_of:\s*(.+)", text)
                as_of_str = as_of_match.group(1).strip() if as_of_match else "最新の改善基準告示"

                extracted = {
                    "kakukin_monthly_default": extract_val("kakukin_monthly_default", 262),
                    "kakukin_monthly_max": extract_val("kakukin_monthly_max", 270),
                    "kakukin_rest_min": extract_val("kakukin_rest_min", 22),
                    "nikkin_monthly_max": extract_val("nikkin_monthly_max", 288),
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

# セッション状態の初期化（自動でのWeb検索は行わず、デフォルト値を設定）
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

# 使用する基準データの保持
std = st.session_state.standards_data
is_live_data = st.session_state.is_live_data
err_msg = st.session_state.err_msg

# 適用基準のステータス表示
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
        help="車庫待ち等運転者の場合、1か月の拘束時間（最大322h特例等）や夜間休息時間等で特例規定が適用されます。"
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

# 勤務形態に応じた動的基準値の設定
if is_hire_selected:
    current_work_label = "ハイヤー運転者（一般タクシー改善基準告示表の適用除外・個別管理対象）"
    rest_target_label = "ハイヤー適用基準"
    target_monthly_default = 288
elif is_garage_selected:
    current_work_label = "車庫待ち等自動車運転者（特例規定適用）"
    rest_target_label = "車庫待ち特例基準"
    target_monthly_default = 288
elif is_kakukin_selected:
    target_monthly_default = std["kakukin_monthly_default"]
    rest_target_label = f"継続{std['kakukin_rest_min']}時間以上"
    current_work_label = f"隔日勤務 / 月間拘束時間 原則{target_monthly_default}時間以内（特例270時間以内）"
else:
    target_monthly_default = std["nikkin_monthly_max"]
    rest_target_label = f"継続11時間以上を基本とし、9時間を下回らない"
    current_work_label = f"日勤 / 月間拘束時間 原則{target_monthly_default}時間以内（協定時最大300時間以内）"

if is_hire_selected:
    st.warning(f"⚠️ **適用判定注記**: 【{current_work_label}】 一般タクシーの告示数値と異なるため、個別点検が必要です。")
elif is_garage_selected:
    st.info(f"ℹ️ **適用判定注記**: 【{current_work_label}】 一定の要件を満たす場合、拘束時間・休息時間の特例（最大322時間等）が適用可能です。")
else:
    st.success(f"📌 **現在の適用判定基準**: 【{current_work_label}】 休息期間：【{rest_target_label}】")

# ----------------------------------------------------
# 2. 実務診断入力フォーム
# ----------------------------------------------------
with st.form("compliance_form"):

    st.subheader("2. 拘束時間・休息期間・運転時間")

    monthly_hours = st.number_input(
        f"2-1. 直近月における実際の月間拘束時間（時間）",
        min_value=0,
        max_value=400,
        value=target_monthly_default,
        step=1,
        key=f"monthly_hours_{work_type}",
        help="※日勤は通常288時間（労使協定締結時300時間まで可）ですが、年間拘束時間の上限（年3,300時間以内）を守るためには年間を通じた累計管理・平準化が必要です。"
    )

    has_special_agreetment_kaizen = st.radio(
        "2-2. 改善基準告示の「拘束時間延長に関する特例労使協定」を締結・届出していますか？",
        ["はい", "いいえ", "分からない"],
        index=0,
        help="隔日勤務等で原則の上限（262h等）や日勤原則上限（288h）を超えて拘束時間を延長（隔勤270h、日勤300h）するために必要な特例協定です。"
    )

    if is_kakukin_selected:
        rest_hours = st.number_input(
            "2-3. 勤務終了から次回勤務開始までの「継続休息時間」（時間）",
            min_value=0, max_value=48, value=std["kakukin_rest_min"], step=1,
            key=f"rest_hours_{work_type}",
            help=f"隔日勤務の基準：継続{std['kakukin_rest_min']}時間以上"
        )
    else:
        rest_hours = st.number_input(
            "2-3. 勤務終了から次回勤務開始までの「継続休息時間」（時間）",
            min_value=0, max_value=48, value=std["nikkin_rest_target"], step=1,
            key=f"rest_hours_{work_type}",
            help=f"日勤の基準：継続11時間以上を与えるよう努めることを基本とし、継続9時間を下回らないこと。"
        )

    drive_time_check = st.radio(
        "2-4. 改善基準告示上の「運転時間」が基準内であることを確認していますか？\n（・2日を平均して1日当たり 9時間以内 ／ ・2週間を平均して1週間当たり 44時間以内）",
        ["はい（常に確認・管理している）", "一部（意識しているが超過する場合がある）", "いいえ（確認していない）", "分からない"],
        index=0,
        help="※ここでいう「運転時間」は、労働基準法上の「労働時間（原則1日8h/週40h）」とは別概念の規制です。"
    )

    consecutive_drive_check = st.radio(
        "2-5. 「連続運転時間」（4時間以内）および運転の中断（1回10分以上・合計30分以上、原則休憩扱い）を確認していますか？",
        ["はい（適切に中断・休憩を確保）", "一部（連続運転になりがち）", "いいえ（確認していない）", "分からない"],
        index=0
    )

    st.divider()
    st.subheader("3. 休日・シフト管理")

    holiday_spec = st.radio(
        "3-1. 就業規則や勤務表上で「法定休日」（原則週1日または4週4日）を明番（明け休み）や公休と区別して事前特定していますか？",
        ["はい（事前に明記している）", "一部（特定しているが曖昧）", "いいえ（明番＝休み扱いになっている）", "分からない"],
        index=0,
        help="※明番（明け休み）は「継続休息期間」であり、労働基準法上の「法定休日（原則週1日、または4週4日）」とは別概念です。"
    )

    holiday_work_check = st.radio(
        "3-2. 事前に特定した法定休日に労働させる場合、36協定の範囲内であることや、割増賃金・振替休日等の処理が適切に行われているか確認できていますか？",
        ["はい（適切に管理・処理している）", "一部（手続や計算に不安がある）", "いいえ", "分からない"],
        index=0,
        help="※法定休日労働の際は、36協定の届出および法定の割増賃金の支払いや適切な振替処理が必要です。"
    )

    holiday_frequency_check = st.radio(
        "3-3. 直近の勤務実績で、法定休日労働が「2週間に1回以内」となっていることを確認していますか？",
        ["はい（2週間に1回以内を順守）", "一部（2週連続で発生する場合がある）", "いいえ（把握・管理していない）", "分からない"],
        index=0,
        help="改善基準告示では、休日労働は2週間に1回以内、かつ月間拘束時間の範囲内と規定されています。"
    )

    st.divider()
    st.subheader("4. 労働時間の適正把握・乗務外労働")

    time_record_type = st.radio(
        "4-1. 労働時間を適正に把握するため、デジタコ・点呼・アルコールチェッカー等の客観的記録と自己申告等を適切に突き合わせて管理できていますか？",
        ["はい（突合して確認できている）", "一部（一部手書きや突合不足あり）", "いいえ", "分からない"],
        index=0
    )

    off_ride_work = st.radio(
        "4-2. 拘束時間に含まれる乗務外の作業（点検、洗車、点呼前後準備、手待時間等）が、不払労働にならず正しい「労働時間」として計上されているか確認していますか？",
        ["はい（適切に計上・把握している）", "一部（漏れがある可能性がある）", "いいえ", "分からない"],
        index=0,
        help="※「拘束時間（労働時間＋休憩時間）」と「労働時間」は別概念です。乗務以外の作業・手待時間が労働時間として適正にカウントされているかを確認します。"
    )

    st.divider()
    st.subheader("5. 36協定・時間外労働")

    has_36_agreement = st.radio(
        "5-1. 時間外・休日労働に関する「36協定（特別条項付き含む）」を適切に締結・届出していますか？",
        ["はい", "一部（特別条項なし）", "いいえ", "分からない"],
        index=0
    )

    overtime_limit_check = st.radio(
        "5-2. 実際の労働時間について、労基法上の法定労働時間（原則1日8h/週40h）を超える時間外労働が36協定上限（原則：月45h・年360h／特別条項適用時：年960h以内）内に収まっていることを確認していますか？",
        ["はい（上限内で適正に管理）", "一部（超過の懸念・確認不足あり）", "いいえ（管理していない）", "分からない"],
        index=0,
        help="タクシー運転者の時間外労働の上限は、特別条項適用時で年960時間以内など、労基法上の上限が適用されます。"
    )

    st.divider()
    st.subheader("6. 年次有給休暇・年間拘束時間")

    paid_leave_manage = st.radio(
        "6-1. 年10日以上付与対象者に対して「年5日以上の有休取得」を確実に行わせ、かつ管理簿で指定状況を管理していますか？",
        ["はい（取得＆管理簿で管理）", "一部（取得させているが管理簿がない）", "いいえ", "分からない"],
        index=0
    )

    submitted = st.form_submit_button("🔍 労務リスク診断を実行する", type="primary", use_container_width=True)

# ----------------------------------------------------
# 診断ロジックおよび結果表示
# ----------------------------------------------------
if submitted:
    st.divider()
    st.header("📋 診断・労務リスク評価結果")

    diagnoses = []

    # 1. 月間拘束時間判定
    if is_hire_selected:
        diagnoses.append({
            "item": "月間拘束時間（ハイヤー）",
            "status": "🟡 要確認",
            "score": 3,
            "problem": "ハイヤー運転者のため、一般タクシー告示表の自動数値判定から除外されています。",
            "reason": "ハイヤー運転者には固有の労務管理基準・協定範囲が適用されます。",
            "action": "ハイヤー適用基準に基づき、締結済みの労使協定内容と実働データを個別点検してください。"
        })
    elif is_garage_selected:
        if monthly_hours > 322:
            diagnoses.append({
                "item": "月間拘束時間（車庫待ち等）",
                "status": "🔴 要改善",
                "score": 5,
                "problem": f"月間拘束時間（{monthly_hours}時間）が車庫待ち等の特例最大上限（322時間）を超過しています。",
                "reason": "300時間を超えた場合は行政処分や指導の対応となります。",
                "action": "勤務シフトを見直し、車庫待ち特例の範囲内に収まるよう調整してください。"
            })
        else:
            diagnoses.append({
                "item": "月間拘束時間（車庫待ち等）",
                "status": "🟢 適合",
                "score": 1,
                "problem": "なし",
                "reason": "車庫待ち等の特例範囲内で運用されています。",
                "action": "夜間休息時間や勤務間インターバルの特例要件も併せて確認を維持してください。"
            })
    elif is_kakukin_selected:
        k_def = std["kakukin_monthly_default"]
        k_max = std["kakukin_monthly_max"]
        if monthly_hours > k_max:
            diagnoses.append({
                "item": "月間拘束時間（隔勤）",
                "status": "🔴 要改善",
                "score": 5,
                "problem": f"月間拘束時間（{monthly_hours}時間）が特例上限の{k_max}時間を超過しています。",
                "reason": "300時間を超えた場合は行政処分や指導の対応となります。",
                "action": "シフトの見直し、勤務回数の調整、長距離運行等の発生要因を精査してください。"
            })
        elif monthly_hours > k_def:
            if has_special_agreetment_kaizen == "はい":
                diagnoses.append({
                    "item": "月間拘束時間（隔勤）",
                    "status": "🟡 要確認",
                    "score": 3,
                    "problem": f"原則上限（{k_def}h）を超え{monthly_hours}hとなっていますが、特例協定が締結されています。",
                    "reason": "特例協定の適用条件および年間累計推移（年3,300h以内）との兼ね合いを確認する必要があります。",
                    "action": "特例協定の内容を確認し、年間3,300時間以内に収まるペースで推移しているか累計点検してください。"
                })
            else:
                diagnoses.append({
                    "item": "月間拘束時間（隔勤）",
                    "status": "🟠 改善推奨",
                    "score": 4,
                    "problem": f"原則上限（{k_def}h）を超過していますが、特例協定の締結・適用状態が不明確です。",
                    "reason": "特例協定なしで原則を超過した場合、告示基準に抵触する可能性があります。",
                    "action": f"改善基準特例労使協定の手続き状況を確認し、必要に応じて拘束時間を月{k_def}h以内に抑制してください。"
                })
        else:
            diagnoses.append({
                "item": "月間拘束時間（隔勤）",
                "status": "🟢 適合",
                "score": 1,
                "problem": "なし",
                "reason": f"原則の月間上限（{k_def}時間以内）をクリアしています。",
                "action": "年間拘束時間（年3,300時間以内）の累計推移を見据えて良好な管理を維持してください。"
            })
    else: # 日勤
        if monthly_hours > 300:
            diagnoses.append({
                "item": "月間拘束時間（日勤）",
                "status": "🔴 要改善",
                "score": 5,
                "problem": f"日勤の月間拘束時間（{monthly_hours}時間）が延長特例上限（300時間）を超過しています。",
                "reason": "300時間を超えた場合は行政処分や指導の対応となります。",
                "action": "勤務シフトを見直し、月間拘束時間を直ちに修正・抑制してください。"
            })
        elif monthly_hours > 288:
            diagnoses.append({
                "item": "月間拘束時間（日勤）",
                "status": "🟡 要確認",
                "score": 3,
                "problem": f"日勤の月間拘束時間（{monthly_hours}時間）が通常上限の288時間を超えています。",
                "reason": "288時間以上300時間以下の場合は労使協定が必要です。",
                "action": "拘束時間延長に関する労使協定が適切に締結・届出されているか確認し、年6か月以内の適用範囲内であるかを点検してください。"
            })
        else:
            if monthly_hours > 275:
                diagnoses.append({
                    "item": "月間拘束時間（日勤）",
                    "status": "🟡 要確認",
                    "score": 3,
                    "problem": f"月間拘束時間は通常上限内（{monthly_hours}h / 288h）ですが、年間3,300時間上限との関係に注意が必要です。",
                    "reason": "通常288時間は月間上限ですが、年間3,300時間上限を12か月で平均すると月275時間となります。高水準が続くと年間上限を超過する恐れがあります。",
                    "action": "年間累計を確認し、年間3,300時間以内に収まるよう年間を通じた累計管理・平準化を行ってください。（※月275時間は12か月で単純平均した目安であり、月間の法定上限ではありません）"
                })
            else:
                diagnoses.append({
                    "item": "月間拘束時間（日勤）",
                    "status": "🟢 適合",
                    "score": 1,
                    "problem": "なし",
                    "reason": "日勤の通常月間拘束時間上限（288時間以内）に収まっています。",
                    "action": "年間拘束時間（年3,300時間以内）の累計推移を見据え、引き続き平準化を維持してください。"
                })

    # 2. 継続休息時間判定
    if not is_hire_selected:
        if is_kakukin_selected:
            if rest_hours < std["kakukin_rest_min"]:
                diagnoses.append({
                    "item": "継続休息時間（隔勤）",
                    "status": "🔴 要改善",
                    "score": 5,
                    "problem": f"休息時間（{rest_hours}時間）が隔日勤務の基準（継続{std['kakukin_rest_min']}時間）未満です。",
                    "reason": "隔日勤務において継続22時間未満の休息は明確な基準下限を下回ります。",
                    "action": "乗務終了から次回乗務開始までのインターバルを必ず継続22時間以上確保するシフトに改定してください。"
                })
            else:
                diagnoses.append({
                    "item": "継続休息時間（隔勤）",
                    "status": "🟢 適合",
                    "score": 1,
                    "problem": "なし",
                    "reason": f"隔日勤務の最低基準（継続{std['kakukin_rest_min']}時間）を確保できています。",
                    "action": "今後も継続的なインターバル確保を行ってください。"
                })
        else: # 日勤
            if rest_hours < std["nikkin_rest_min"]:
                diagnoses.append({
                    "item": "継続休息時間（日勤）",
                    "status": "🔴 要改善",
                    "score": 5,
                    "problem": f"休息時間（{rest_hours}時間）が最低下限（継続9時間）を下回っています。",
                    "reason": "継続9時間未満は法令上の下限を満たしておらず、最優先での見直しが必要です。",
                    "action": "勤務間のインターバルが最低9時間（基本11時間）空くようにシフトを組み直してください。"
                })
            elif rest_hours < std["nikkin_rest_target"]:
                diagnoses.append({
                    "item": "継続休息時間（日勤）",
                    "status": "🟡 要確認",
                    "score": 3,
                    "problem": f"最低下限（9時間）はクリアしていますが、基本目標（11時間）を下回っています（{rest_hours}時間）。",
                    "reason": "現行基準では「継続11時間以上与えるよう努めること（基本）」と規定されています。",
                    "action": "可能な限り勤務間インターバルを11時間以上に延ばす運用を検討してください。"
                })
            else:
                diagnoses.append({
                    "item": "継続休息時間（日勤）",
                    "status": "🟢 良好",
                    "score": 0,
                    "problem": "なし",
                    "reason": "基準を意識した運用が行われており、基本目標である「継続11時間以上」の休息期間が確保されています。",
                    "action": "非常に良好な運用です。現行の勤務管理を維持してください。"
                })

    # 3. 運転時間・連続運転時間の判定
    if "はい" in drive_time_check:
        diagnoses.append({
            "item": "改善基準上の運転時間管理",
            "status": "🟢 良好",
            "score": 0,
            "problem": "なし",
            "reason": "2日を平均して1日当たり9時間以内・2週間を平均して1週間当たり44時間以内の運転時間基準が適切に把握されています。",
            "action": "※なお、これは労基法上の労働時間（原則週40時間）とは別規定のため、36協定管理も併せて継続してください。"
        })
    elif "一部" in drive_time_check or "分からない" in drive_time_check:
        diagnoses.append({
            "item": "改善基準上の運転時間管理",
            "status": "🟡 要確認",
            "score": 3,
            "problem": "2日平均9hや2週間平均44hの運転時間集計が不十分な可能性があります。",
            "reason": "拘束時間だけでなく、運転時間そのものの超過も改善基準告示違反となります。",
            "action": "デジタコ等のデータから「運転時間」を抽出・集計する運用を整えてください。"
        })
    else:
        diagnoses.append({
            "item": "改善基準上の運転時間管理",
            "status": "🟠 改善推奨",
            "score": 4,
            "problem": "運転時間の集計・確認が行われていません。",
            "reason": "長距離運行や繁忙期に運転時間の上限（2日平均9h・2週間平均44h）を超過するリスクがあります。",
            "action": "乗務日報やシステム上で運転時間を可視化する仕組みを導入してください。"
        })

    if "はい" in consecutive_drive_check:
        diagnoses.append({
            "item": "連続運転時間の管理",
            "status": "🟢 良好",
            "score": 0,
            "problem": "なし",
            "reason": "連続運転4時間以内および適切な運転中断（1回10分以上・計30分以上、原則休憩扱い）が確保されています。",
            "action": "引き続き安全運行と疲労軽減のための休憩確保を行ってください。"
        })
    else:
        diagnoses.append({
            "item": "連続運転時間の管理",
            "status": "🟡 要確認",
            "score": 3,
            "problem": "連続運転（4時間超過）に対する運転中断・休憩確保の確認が不十分な可能性があります。",
            "reason": "長時間連続運転はドライバーの疲労蓄積と重大事故リスクに直結します。",
            "action": "デジタコデータ等で連続運転時間をチェックし、運転中断（原則休憩扱い）の指示を行ってください。"
        })

    # 4. 休日管理・法定休日労働
    if "はい" in holiday_spec:
        diagnoses.append({
            "item": "法定休日の事前特定",
            "status": "🟢 良好",
            "score": 0,
            "problem": "なし",
            "reason": "就業規則・シフト上で法定休日（原則週1日、または4週4日）と明番が明確に区別されています。",
            "action": "現状の運用を継続してください。"
        })
    else:
        diagnoses.append({
            "item": "法定休日の事前特定",
            "status": "🟠 改善推奨",
            "score": 4,
            "problem": "明番（明け休み）と法定休日の区別が曖昧になっている可能性があります。",
            "reason": "明番は継続休息期間であり、法定休日（原則週1日または4週4日）とは別概念です。区別がない場合、割増賃金や休日労働計算の不備に繋がります。",
            "action": "シフト表上で「明」「公休」「法定休日」の区分を明確に明記・事前特定してください。"
        })

    if "はい" in holiday_work_check:
        diagnoses.append({
            "item": "法定休日労働の労務手続・計算",
            "status": "🟢 良好",
            "score": 0,
            "problem": "なし",
            "reason": "事前特定した法定休日における労働について、36協定の範囲内であることや割増賃金・振替等の処理が適正に行われています。",
            "action": "引き続き適正な休日労働手続・割増計算を行ってください。"
        })
    else:
        diagnoses.append({
            "item": "法定休日労働の労務手続・計算",
            "status": "🟠 改善推奨",
            "score": 4,
            "problem": "法定休日労働における36協定・割増賃金手当・振替休日等の処理に不備がある可能性があります。",
            "reason": "事前に特定した法定休日に労働させる場合は、36協定、休日労働の割増賃金、振替休日等の取扱いが適切であるか確認が必要です。",
            "action": "法定休日出勤時の36協定適用関係、割増賃金率の計算、および振替手続きの運用を総点検してください。"
        })

    if "はい" in holiday_frequency_check:
        diagnoses.append({
            "item": "法定休日労働の頻度（2週1回以内）",
            "status": "🟢 良好",
            "score": 0,
            "problem": "なし",
            "reason": "法定休日労働が告示基準である「2週間に1回以内」に収まっています。",
            "action": "休息期間と法定休日をそれぞれ適切に管理する運用を維持してください。"
        })
    else:
        diagnoses.append({
            "item": "法定休日労働の頻度（2週1回以内）",
            "status": "🟡 要確認",
            "score": 3,
            "problem": "休日労働が2週連続で発生するなど、基準（2週間に1回以内）を超過している可能性があります。",
            "reason": "告示上、休日労働は「2週間に1回以内かつ月間拘束時間の範囲内」と制限されています。",
            "action": "連続での休日出勤を避けるよう勤務表作成ルールを見直してください。"
        })

    # 5. 乗務外労働（労働時間の適正把握）
    if "はい" in off_ride_work:
        diagnoses.append({
            "item": "乗務外の「労働時間」把握",
            "status": "🟢 良好",
            "score": 0,
            "problem": "なし",
            "reason": "拘束時間に含まれる乗務外作業（点検・洗車・点呼前後準備・手待時間等）が、不払にならず正しい労働時間として集計されています。",
            "action": "現行の管理体制を維持してください。"
        })
    else:
        diagnoses.append({
            "item": "乗務外の「労働時間」把握",
            "status": "🟠 改善推奨",
            "score": 4,
            "problem": "拘束時間に含まれるが労働時間として扱う必要がある乗務外作業（点検・洗車・準備・手待時間等）が適切に把握されていない可能性があります。",
            "reason": "「乗務時間＝労働時間」とみなすと実労働時間が過小評価され、不払トラブル等のリスクが生じます。",
            "action": "点呼前後作業や洗車・手待時間等の標準作業時間を設定し、実労働時間として適正に計上されているか確認してください。"
        })

    # 6. 時間外労働（36協定・法定労働時間週40h管理）
    if "はい" in overtime_limit_check:
        diagnoses.append({
            "item": "36協定・時間外労働上限管理",
            "status": "🟢 良好",
            "score": 0,
            "problem": "なし",
            "reason": "法定労働時間（1日8h/週40h）を超える時間外労働が36協定枠内（原則：月45h・年360h／特別条項時：年960h）で適正に管理されています。",
            "action": "特別条項適用時における年960時間上限等の推移も引き続き注視してください。"
        })
    else:
        diagnoses.append({
            "item": "36協定・時間外労働上限管理",
            "status": "🟠 改善推奨",
            "score": 4,
            "problem": "時間外労働の実績把握や36協定上限の確認が不十分な可能性があります。",
            "reason": "改善基準告示の拘束時間枠とは別に、労基法上の時間外労働上限（特別条項時 年960h以内等）の厳守が必要です。",
            "action": "月ごとの時間外労働時間を個別集計し、36協定限度時間との対比を行ってください。"
        })

    # 7. 客観的記録・有休
    if "いいえ" in time_record_type or "分からない" in time_record_type:
        diagnoses.append({
            "item": "客観的記録との突き合わせ",
            "status": "🟡 要確認",
            "score": 3,
            "problem": "自己申告や手書き日報頼みとなっており、客観的記録との突合が不足している可能性があります。",
            "reason": "適正な労働時間把握のためには、デジタコや点呼記録等の客観的記録との突き合わせが有効です。",
            "action": "デジタコ乗務記録やアルコール検知器のログを活用した時間突合の運用を検討してください。"
        })

    if "いいえ" in paid_leave_manage or "分からない" in paid_leave_manage:
        diagnoses.append({
            "item": "年5日有休管理簿",
            "status": "🟡 要確認",
            "score": 3,
            "problem": "年5日有給休暇の確実な取得および管理簿の整備状況の確認が必要です。",
            "reason": "年5日の有休取得義務は企業側の管理責任が問われる項目です。",
            "action": "年次有給休暇管理簿を作成・更新し、取得基準日からの取得日数を一括管理してください。"
        })

    # ------------------------------------------------
    # 📊 総合診断サマリー（判定カウントの集計表示）
    # ------------------------------------------------
    count_red = sum(1 for d in diagnoses if d["status"] == "🔴 要改善")
    count_orange = sum(1 for d in diagnoses if d["status"] == "🟠 改善推奨")
    count_yellow = sum(1 for d in diagnoses if d["status"] == "🟡 要確認")
    count_green = sum(1 for d in diagnoses if d["status"] in ["🟢 適合", "🟢 良好"])

    st.subheader("📊 総合診断サマリー")
    
    if count_red > 0:
        st.error(f"⚠️ **総合判定：要改善項目あり（🔴 要改善 {count_red}件）**")
    elif count_orange > 0:
        st.warning(f"⚠️ **総合判定：改善推奨項目あり（🟠 改善推奨 {count_orange}件）**")
    elif count_yellow > 0:
        st.info(f"ℹ️ **総合判定：要確認項目あり（🟡 要確認 {count_yellow}件）**")
    else:
        st.success("🟢 **総合判定：良好（重大なリスクは検出されませんでした）**")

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
            with st.expander(f"【優先順位 {idx}】{risk['status']} ： {risk['item']}", expanded=True):
                st.markdown(f"**📌 現状の状況・課題**: {risk['problem']}")
                st.markdown(f"**❓ なぜ確認が必要か（リスク）**: {risk['reason']}")
                st.markdown(f"**💡 まず確認・推奨するアクション**: {risk['action']}")
    else:
        st.success("🟢 優先対応が必要な高リスク項目はありません。現行の良好な運用を維持してください。")

    st.divider()
    st.subheader("📑 全診断項目の詳細一覧")

    for diag in diagnoses:
        col1, col2 = st.columns([1, 3])
        with col1:
            st.markdown(f"### {diag['status']}")
            st.caption(f"**{diag['item']}**")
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
あなたはタクシー事業者の労務管理に精通した実践的コンサルタントです。
適用されている最新基準（{std['as_of']}）に基づき、単なるアドバイスにとどまらず、タクシー会社の経営者・運行管理者・労務担当者が「誰が・いつまでに・何を・どの帳票を使って確認・実行するか」まで落とし込んだ具体策を出力してください。

【厳格に遵守すべき法的解説ルール】
1. タクシー日勤の月間拘束時間上限は通常288時間であり、288時間以上300時間以下の場合は労使協定が必要です。300時間を超えた場合は行政処分や指導の対応となります。
2. 年間拘束時間（年3,300h）の説明では、「原則275時間」などの誤解を招く用語を使わないでください。必ず「年間3,300時間以内に収まるよう年間を通じた累計管理・平準化が必要です。※年間3,300時間を12か月で単純平均すると月275時間ですが、これは月間の法定上限ではありません」と正確に記述してください。
3. 「拘束時間（労働時間＋休憩時間）」と「労働時間」は明確に分離し、「拘束時間に含まれるが、労働時間として扱う必要がある乗務外作業（点検・洗車・準備・手待時間等）が適切に把握・計上されているか」を説明してください。
4. 運転時間の基準表現は必ず「2日を平均して1日当たり9時間以内、2週間を平均して1週間当たり44時間以内」と正確に記述してください。
5. 法定休日について「暦日24時間」と単純定義せず、「法定休日（原則として週1日、または4週間を通じ4日以上）」とし、明番・休息期間（インターバル）とは完全な別概念であることを強調してください。
6. 法定休日労働の処理については「事前に特定した法定休日に労働させる場合は、36協定、休日労働の割増賃金、振替休日等の取扱いが適切であるか確認する」としてください。
7. 対象人数規模（{target_workers}）に応じた具体的な抽出・突合手順（例: 小規模事業者の場合は全件ではなく「直近月で拘束時間が長かった上位2名程度を抽出してデジタコ・点呼記録・日報と突合する」等）を提示してください。
"""

    risk_summary = [d['item'] + ':' + d['status'] for d in top_risks] if top_risks else ["全項目適合（特記すべきリスクなし）"]

    prompt = f"""
以下の診断結果に基づき、経営層・現場管理者が即座に動ける具体的アクションプランを出力してください。

【入力データ】
- 勤務形態: {work_type}
- 車庫待ち該当: {is_garage_waiting}
- ハイヤー該当: {is_hire}
- 対象人数規模: {target_workers}
- 直近の月間拘束時間: {monthly_hours}時間
- 継続休息時間: {rest_hours}時間
- 検出されたリスク項目: {risk_summary}

【出力フォーマット】
1. 貴社の労務管理における現状評価と重点テーマ
2. 担当者別・期限付アクションプラン（「誰が」「いつまでに」「何を・どの帳票で確認・改善するか」）
   - 【経営者・所長】（例：次期シフト編成方針、36協定・特別条項の確認）
   - 【運行管理者・労務担当者】（例：直近月の拘束時間上位2名程度の抽出、デジタコ・点呼記録との突合、乗務外作業時間の計上確認）
3. 現場で誤解しやすいポイントのワンポイント解説（タクシー日勤は通常288hで288h〜300hは労使協定が必要・300h超は行政処分や指導の対象となる点、年3,300hの累計管理（※月275hは単純平均目安）、運転時間と労働時間の分離、明番と法定休日の区別など）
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
                        system_instruction=system_instruction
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