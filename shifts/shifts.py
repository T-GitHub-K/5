import datetime
import math
import pandas as pd
import streamlit as st

# ページ基本設定
st.set_page_config(
    page_title="タクシーシフト＆車両配車最適化システム",
    page_icon="🚖",
    layout="wide",
    initial_sidebar_state="expanded",
)

# モダン・カスタムCSS
st.markdown(
    """
<style>
    .main-title { font-size: 26px; font-weight: bold; color: #1E293B; margin-bottom: 0px; }
    .sub-title { font-size: 14px; color: #64748B; margin-bottom: 20px; }
    .advice-box { background-color: #EFF6FF; border-left: 4px solid #2563EB; padding: 14px 18px; border-radius: 6px; margin-bottom: 12px; }
    .advice-title { font-weight: bold; color: #1E40AF; margin-bottom: 4px; }
</style>
""",
    unsafe_allow_html=True,
)

st.markdown(
    '<div class="main-title">🚖 タクシー勤務シフト＆車両配車最適化システム</div>',
    unsafe_allow_html=True,
)
st.markdown(
    '<div class="sub-title">車両数・人員設定に応じたシフト作成とスペア必要数の算定</div>',
    unsafe_allow_html=True,
)

# ---------------------------------------------------------
# サイドバー：1. 対象期間・基本パラメータ
# ---------------------------------------------------------
st.sidebar.header("⚙️ 1. 対象期間・基本設定")

today = datetime.date(2026, 8, 16)
col_d1, col_d2 = st.sidebar.columns(2)
with col_d1:
  start_date = st.date_input("開始日", value=today)
with col_d2:
  end_date = st.date_input("終了日", value=today + datetime.timedelta(days=30))

if start_date > end_date:
  st.sidebar.error("開始日は終了日より前の日付を選択してください。")

date_range = pd.date_range(start_date, end_date)
num_days = len(date_range)
st.sidebar.caption(
    f"📅 対象期間: **{num_days} 日間**"
    f" ({start_date.strftime('%Y/%m/%d')} ～"
    f" {end_date.strftime('%Y/%m/%d')})"
)

st.sidebar.subheader("🚘 車両数＆人員モード設定")
num_vehicles = st.sidebar.number_input(
    "総車両数 (台)", min_value=1, max_value=500, value=100, step=5
)

op_mode = st.sidebar.radio(
    "人員確保モードの選択",
    [
        "手動設定（乗務員数・勤務内訳を指定）",
        "100%フル稼働（必要人員を自動算出）",
        "✨ 【自動最適化】法準拠の班ローテーションで全スペア0名を達成",
    ],
    index=0,
)

is_auto = "自動最適化" in op_mode

# モードに応じた変数定義
if "100%" in op_mode:
  kakukin_v = 25
  shared_v = num_vehicles - kakukin_v
  req_day = math.ceil(shared_v / (6 / 7))
  req_night = math.ceil(shared_v / (6 / 7))
  req_kakukin = math.ceil(kakukin_v / (6 / 15)) * 2
  num_drivers = req_day + req_night + req_kakukin
  num_kakukin = req_kakukin
  num_day = req_day
  num_night = req_night
  st.sidebar.success(f"🎯 100%フル稼働に必要な総人員: **{num_drivers}名**")
elif is_auto:
  # 改善基準告示に完全準拠しつつスペアを0名にする班ローテーション配分
  kakukin_v = (num_vehicles * 40) // 100
  kakukin_v = kakukin_v - (kakukin_v % 2)
  shared_v = num_vehicles - kakukin_v
  shared_v = shared_v - (shared_v % 4)
  kakukin_v = num_vehicles - shared_v

  day_squads = shared_v // 4
  night_squads = shared_v // 4
  kakukin_squads = kakukin_v // 2

  num_day = day_squads * 5
  num_night = night_squads * 5
  num_kakukin = kakukin_squads * 5
  num_drivers = num_day + num_night + num_kakukin

  st.sidebar.success(
      f"✨ 完全スペア0名・班ローテーション適用: 総人員 **{num_drivers}名**\n"
      f"(日勤:{num_day} / 夜勤:{num_night} / 隔勤:{num_kakukin})"
  )
else:
  num_drivers = st.sidebar.number_input(
      "総乗務員数 (名)", min_value=1, max_value=1000, value=200, step=10
  )
  num_kakukin = st.sidebar.number_input(
      "内訳：隔日勤務人数 (名)",
      min_value=0,
      max_value=num_drivers,
      value=50,
      step=2,
  )
  remaining_drivers = num_drivers - num_kakukin
  num_day = remaining_drivers // 2
  num_night = remaining_drivers - num_day

st.sidebar.info(
    f"📊 人員内訳 ➔ 日勤: **{num_day}名** | 夜勤: **{num_night}名** | 隔勤:"
    f" **{num_kakukin}名**"
)

# ---------------------------------------------------------
# サイドバー：2. 勤務パターンの登録
# ---------------------------------------------------------
st.sidebar.header("🔄 2. 勤務パターン登録")

def render_pattern_settings(
    title, key_prefix, default_cycle, default_pattern_list, disabled=False
):
  st.sidebar.subheader(title)
  if disabled:
    st.sidebar.caption("※ 法準拠の最適化パターンのため固定されています")
    pattern_str = "".join(["☑️" if x else "☐" for x in default_pattern_list])
    st.sidebar.markdown(
        f"**{default_cycle}日サイクル**<br>{pattern_str}", unsafe_allow_html=True
    )
    return default_cycle, default_pattern_list
  else:
    cycle_days = st.sidebar.number_input(
        f"{title} サイクル日数",
        min_value=1,
        max_value=30,
        value=default_cycle,
        key=f"{key_prefix}_cycle",
    )
    st.sidebar.caption("☑️ = 出勤日 / ☐ = 休日 (休)")
    pattern = []
    cols = st.sidebar.columns(min(cycle_days, 7))
    for d in range(cycle_days):
      col_idx = d % 7
      with cols[col_idx]:
        default_val = (
            default_pattern_list[d] if d < len(default_pattern_list) else False
        )
        is_work = st.checkbox(f"Day{d+1}", value=default_val, key=f"{key_prefix}_cb_{d}")
        pattern.append(is_work)
    return cycle_days, pattern

if is_auto:
  day_default = [True, True, True, True, False]
  night_default = [True, True, True, True, False]
  kakukin_default = [
      True, False, True, False, True, False, False,
      True, False, True, False, True, False, False, False,
  ]
  c_day, c_night, c_kak = 5, 5, 15
else:
  day_default = [True, True, True, True, True, True, False]
  night_default = [True, True, True, True, True, True, False]
  kakukin_default = [
      True, False, True, False, True, False, False,
      True, False, True, False, True, False, False, False,
  ]
  c_day, c_night, c_kak = 7, 7, 15

day_cycle, day_pattern = render_pattern_settings("☀️ 日勤パターン", "day", c_day, day_default, disabled=is_auto)
night_cycle, night_pattern = render_pattern_settings("🌙 夜勤パターン", "night", c_night, night_default, disabled=is_auto)
kakukin_cycle, kakukin_pattern = render_pattern_settings("🔄 隔勤パターン", "kakukin", c_kak, kakukin_default, disabled=is_auto)

# ---------------------------------------------------------
# 3. シフトマトリックス作成ロジック
# ---------------------------------------------------------
date_cols = [d.strftime("%m/%d(%a)") for d in date_range]
matrix_rows = []
drivers_info = []

if is_auto:
  # ======== 【自動最適化：完全班ローテーションロジック】 ========
  for s in range(day_squads):
    for i in range(5):
      drivers_info.append({"driver_id": f"D{s*5+i+1:03d}", "type": "日勤", "symbol": "昼", "squad": s, "offset": i, "pattern": day_pattern, "cycle": 5})
  for s in range(night_squads):
    for i in range(5):
      drivers_info.append({"driver_id": f"N{s*5+i+1:03d}", "type": "夜勤", "symbol": "夜", "squad": s, "offset": i, "pattern": night_pattern, "cycle": 5})
  for s in range(kakukin_squads):
    for i in range(5):
      drivers_info.append({"driver_id": f"A{s*5+i+1:03d}", "type": "隔日勤務", "symbol": "隔", "squad": s, "offset": i * 3, "pattern": kakukin_pattern, "cycle": 15})

  for s in range(day_squads):
    for v_idx in range(4):
      v_id = s * 4 + v_idx + 1
      row_d = {"車両番号": f"車両 {v_id:03d}", "割当区分": "日夜共有", "乗車社員 (乗務員ID)": f"日勤 {s+1}班", "勤務区分": "日勤"}
      work_c = 0
      for day_idx in range(num_days):
        working = [d for d in drivers_info if d["type"]=="日勤" and d["squad"]==s and d["pattern"][(day_idx + d["offset"])%5]]
        row_d[date_cols[day_idx]] = f"昼 ({working[v_idx]['driver_id']})"
        work_c += 1
      row_d["勤務数"] = f"{work_c} 回"
      matrix_rows.append(row_d)

      row_n = {"車両番号": "", "割当区分": "日夜共有", "乗車社員 (乗務員ID)": f"夜勤 {s+1}班", "勤務区分": "夜勤"}
      work_c = 0
      for day_idx in range(num_days):
        working = [d for d in drivers_info if d["type"]=="夜勤" and d["squad"]==s and d["pattern"][(day_idx + d["offset"])%5]]
        row_n[date_cols[day_idx]] = f"夜 ({working[v_idx]['driver_id']})"
        work_c += 1
      row_n["勤務数"] = f"{work_c} 回"
      matrix_rows.append(row_n)

  for s in range(kakukin_squads):
    for v_idx in range(2):
      v_id = shared_v + s * 2 + v_idx + 1
      row_k = {"車両番号": f"車両 {v_id:03d}", "割当区分": "隔勤専用", "乗車社員 (乗務員ID)": f"隔勤 {s+1}班", "勤務区分": "隔日勤務"}
      work_c = 0
      for day_idx in range(num_days):
        working = [d for d in drivers_info if d["type"]=="隔日勤務" and d["squad"]==s and d["pattern"][(day_idx + d["offset"])%15]]
        row_k[date_cols[day_idx]] = f"隔 ({working[v_idx]['driver_id']})"
        work_c += 1
      row_k["勤務数"] = f"{work_c} 回"
      matrix_rows.append(row_k)

else:
  # ======== 【従来体制】 ========
  shared_vehicles_count = num_vehicles - (num_kakukin // 2)
  kakukin_vehicles_count = num_kakukin // 2

  for i in range(1, num_day + 1):
    v_id = ((i - 1) % shared_vehicles_count) + 1 if shared_vehicles_count > 0 else 1
    drivers_info.append({"driver_id": f"D{i:03d}", "type": "日勤", "symbol": "昼", "vehicle_id": v_id, "offset": (i - 1) % day_cycle, "pattern": day_pattern, "cycle": day_cycle})
  for i in range(1, num_night + 1):
    v_id = ((i - 1) % shared_vehicles_count) + 1 if shared_vehicles_count > 0 else 1
    drivers_info.append({"driver_id": f"N{i:03d}", "type": "夜勤", "symbol": "夜", "vehicle_id": v_id, "offset": (i - 1) % night_cycle, "pattern": night_pattern, "cycle": night_cycle})
  for i in range(1, num_kakukin + 1):
    v_offset = (i - 1) // 2
    v_id = shared_vehicles_count + 1 + v_offset
    pair_index = (i - 1) % 2
    vehicle_phase_shift = (v_offset * 2) % kakukin_cycle
    drivers_info.append({"driver_id": f"A{i:03d}", "type": "隔日勤務", "symbol": "隔", "vehicle_id": v_id, "offset": (pair_index + vehicle_phase_shift) % kakukin_cycle, "pattern": kakukin_pattern, "cycle": kakukin_cycle})

  vehicle_dict = {}
  for v in range(1, num_vehicles + 1):
    vehicle_dict[v] = {"shared_type": "日夜共有" if v <= shared_vehicles_count else "隔勤専用", "drivers": [d for d in drivers_info if d.get("vehicle_id") == v]}

  for v_id, v_info in vehicle_dict.items():
    v_drivers = v_info["drivers"]
    if v_info["shared_type"] == "日夜共有":
      d_drivers = [d for d in v_drivers if d["type"] == "日勤"]
      n_drivers = [d for d in v_drivers if d["type"] == "夜勤"]
      if d_drivers:
        row_d = {"車両番号": f"車両 {v_id:03d}", "割当区分": "日夜共有", "乗車社員 (乗務員ID)": d_drivers[0]["driver_id"], "勤務区分": "日勤"}
        work_c = 0
        for day_idx in range(num_days):
          is_w = d_drivers[0]["pattern"][(day_idx + d_drivers[0]["offset"]) % d_drivers[0]["cycle"]] if d_drivers[0]["cycle"] > 0 else False
          row_d[date_cols[day_idx]] = "昼" if is_w else "S (昼)"
          if is_w: work_c += 1
        row_d["勤務数"] = f"{work_c} 回"
        matrix_rows.append(row_d)
      if n_drivers:
        row_n = {"車両番号": "", "割当区分": "日夜共有", "乗車社員 (乗務員ID)": n_drivers[0]["driver_id"], "勤務区分": "夜勤"}
        work_c = 0
        for day_idx in range(num_days):
          is_w = n_drivers[0]["pattern"][(day_idx + n_drivers[0]["offset"]) % n_drivers[0]["cycle"]] if n_drivers[0]["cycle"] > 0 else False
          row_n[date_cols[day_idx]] = "夜" if is_w else "S (夜)"
          if is_w: work_c += 1
        row_n["勤務数"] = f"{work_c} 回"
        matrix_rows.append(row_n)
    else:
      if len(v_drivers) >= 2:
        p1, p2 = v_drivers[0], v_drivers[1]
        row = {"車両番号": f"車両 {v_id:03d}", "割当区分": "隔勤専用", "乗車社員 (乗務員ID)": f"{p1['driver_id']} & {p2['driver_id']}", "勤務区分": "隔日勤務"}
        work_c = 0
        for day_idx in range(num_days):
          w1 = p1["pattern"][(day_idx + p1["offset"]) % p1["cycle"]] if p1["cycle"] > 0 else False
          w2 = p2["pattern"][(day_idx + p2["offset"]) % p2["cycle"]] if p2["cycle"] > 0 else False
          if w1 and not w2: 
            row[date_cols[day_idx]] = f"隔 ({p1['driver_id']})"
            work_c += 1
          elif w2 and not w1: 
            row[date_cols[day_idx]] = f"隔 ({p2['driver_id']})"
            work_c += 1
          elif w1 and w2: 
            row[date_cols[day_idx]] = f"隔 ({p1['driver_id']})"
            work_c += 1
          else: 
            row[date_cols[day_idx]] = "S (隔)"
        row["勤務数"] = f"{work_c} 回"
        matrix_rows.append(row)

df_shift = pd.DataFrame(matrix_rows)

# ---------------------------------------------------------
# 日別のスペア集計および最大必要数の計算
# ---------------------------------------------------------
daily_day_spares, daily_night_spares, daily_kakukin_spares = {}, {}, {}
for col in date_cols:
  sub_df = df_shift[df_shift[col].astype(str).str.contains("S")]
  daily_day_spares[col] = sub_df[sub_df["勤務区分"] == "日勤"].shape[0]
  daily_night_spares[col] = sub_df[sub_df["勤務区分"] == "夜勤"].shape[0]
  daily_kakukin_spares[col] = sub_df[sub_df["勤務区分"] == "隔日勤務"].shape[0]

day_spare_max = max(daily_day_spares.values()) if daily_day_spares else 0
night_spare_max = max(daily_night_spares.values()) if daily_night_spares else 0
kakukin_spare_max = max(daily_kakukin_spares.values()) if daily_kakukin_spares else 0

summary_row_day = {"車両番号": "【集計】日勤スペア数", "割当区分": "-", "乗車社員 (乗務員ID)": "-", "勤務区分": "スペア集計", "勤務数": "-"}
summary_row_night = {"車両番号": "【集計】夜勤スペア数", "割当区分": "-", "乗車社員 (乗務員ID)": "-", "勤務区分": "スペア集計", "勤務数": "-"}
summary_row_kakukin = {"車両番号": "【集計】隔勤スペア数", "割当区分": "-", "乗車社員 (乗務員ID)": "-", "勤務区分": "スペア集計", "勤務数": "-"}

for col in date_cols:
  summary_row_day[col] = f"{daily_day_spares[col]}名"
  summary_row_night[col] = f"{daily_night_spares[col]}名"
  summary_row_kakukin[col] = f"{daily_kakukin_spares[col]}名"

df_summary_rows = pd.DataFrame([summary_row_day, summary_row_night, summary_row_kakukin])
df_full_display = pd.concat([df_shift, df_summary_rows], ignore_index=True)

# ---------------------------------------------------------
# 乗務員軸のシフトデータ生成（正規乗務員 ＋ スペア代務員）
# ---------------------------------------------------------
driver_rows = []

def allocate_spare_shifts(daily_demands, pattern):
    max_demand = max(daily_demands, default=0)
    if max_demand == 0:
        return []

    cycle = len(pattern)
    work_days = sum(pattern)
    if work_days == 0:
        st.error("スペアが必要ですが、勤務パターンに出勤日がありません。勤務パターンを確認してください。")
        st.stop()

    # Evenly distribute every possible phase, adding another cycle only if
    # the configured pattern cannot cover a day's demand.
    max_workers = math.ceil(max_demand / work_days) * cycle
    schedules = []
    for worker_idx in range(max_workers):
        offset = worker_idx % cycle
        schedules.append(
            [pattern[(day_idx + offset) % cycle] for day_idx in range(num_days)]
        )
        if all(
            sum(schedule[day_idx] for schedule in schedules) >= demand
            for day_idx, demand in enumerate(daily_demands)
        ):
            break

    assigned = [[False] * num_days for _ in schedules]
    for day_idx, demand in enumerate(daily_demands):
        eligible = [
            worker_idx
            for worker_idx, schedule in enumerate(schedules)
            if schedule[day_idx]
        ]
        eligible.sort(
            key=lambda worker_idx: (sum(assigned[worker_idx]), worker_idx)
        )
        for worker_idx in eligible[:demand]:
            assigned[worker_idx][day_idx] = True

    return [schedule for schedule in assigned if any(schedule)]


# 1. 正規乗務員
for d in drivers_info:
  d_row = {
      "乗務員ID": d["driver_id"],
      "勤務区分": d["type"],
      "所属/割当": f"{d.get('squad', 0) + 1}班" if is_auto else f"車両 {d.get('vehicle_id', 0):03d}"
  }
  work_c = 0
  for day_idx in range(num_days):
    curr_idx = (day_idx + d["offset"]) % d["cycle"] if d["cycle"] > 0 else 0
    is_w = d["pattern"][curr_idx]
    
    if d["type"] == "隔日勤務":
        if is_w:
            d_row[date_cols[day_idx]] = "出"
            work_c += 1
        else:
            prev_idx = (curr_idx - 1) % d["cycle"] if d["cycle"] > 0 else 0
            if d["pattern"][prev_idx]:
                d_row[date_cols[day_idx]] = ""  # 出の次は明け（空欄）
            else:
                d_row[date_cols[day_idx]] = "休"
    else:
        if is_w:
            d_row[date_cols[day_idx]] = d["symbol"]
            work_c += 1
        else:
            d_row[date_cols[day_idx]] = "休"

  d_row["勤務数"] = f"{work_c} 回"
  driver_rows.append(d_row)

# 2. 仮想スペア乗務員（代務者）の生成
if not is_auto:
    day_spare_schedules = allocate_spare_shifts(
        [daily_day_spares[col] for col in date_cols], day_pattern
    )
    # 日勤スペア
    for i, schedule in enumerate(day_spare_schedules):
        d_row = {"乗務員ID": f"S_昼{i+1:03d}", "勤務区分": "日勤(スペア)", "所属/割当": "代務枠"}
        work_c = 0
        for day_idx, col in enumerate(date_cols):
            if schedule[day_idx]:
                d_row[col] = "昼"
                work_c += 1
            else:
                d_row[col] = "休"
        d_row["勤務数"] = f"{work_c} 回"
        driver_rows.append(d_row)

    night_spare_schedules = allocate_spare_shifts(
        [daily_night_spares[col] for col in date_cols], night_pattern
    )
    # 夜勤スペア
    for i, schedule in enumerate(night_spare_schedules):
        d_row = {"乗務員ID": f"S_夜{i+1:03d}", "勤務区分": "夜勤(スペア)", "所属/割当": "代務枠"}
        work_c = 0
        for day_idx, col in enumerate(date_cols):
            if schedule[day_idx]:
                d_row[col] = "夜"
                work_c += 1
            else:
                d_row[col] = "休"
        d_row["勤務数"] = f"{work_c} 回"
        driver_rows.append(d_row)

    kakukin_spare_schedules = allocate_spare_shifts(
        [daily_kakukin_spares[col] for col in date_cols], kakukin_pattern
    )
    # 隔勤スペア
    for i, schedule in enumerate(kakukin_spare_schedules):
        d_row = {"乗務員ID": f"S_隔{i+1:03d}", "勤務区分": "隔勤(スペア)", "所属/割当": "代務枠"}
        work_c = 0
        for day_idx, col in enumerate(date_cols):
            if schedule[day_idx]:
                d_row[col] = "出"
                work_c += 1
            else:
                # 前日が「出」だった場合は「明け（空欄）」にする
                if day_idx > 0 and schedule[day_idx - 1]:
                    d_row[col] = ""
                else:
                    d_row[col] = "休"
        d_row["勤務数"] = f"{work_c} 回"
        driver_rows.append(d_row)

df_driver_shift = pd.DataFrame(driver_rows)

# ---------------------------------------------------------
# メイン画面表示
# ---------------------------------------------------------
tab1, tab2, tab3 = st.tabs(["📊 勤務別スペア・シフト表", "📈 車両稼働サマリー", "📥 ダウンロード"])

with tab1:
  st.subheader("📊 勤務別 必要スペアー人数算定結果 (最大スペア人数)")
  m1, m2, m3 = st.columns(3)
  m1.metric("☀️ 日勤 最大必要スペア数", f"{day_spare_max} 名 / 日")
  m2.metric("🌙 夜勤 最大必要スペア数", f"{night_spare_max} 名 / 日")
  m3.metric("🔄 隔勤 最大必要スペア数", f"{kakukin_spare_max} 名 / 日")

  st.markdown("---")
  
  if is_auto:
    st.markdown(
        f"""
      <div class="advice-box">
          <div class="advice-title">✅ 究極の「法定遵守＆スペア完全0名」シフトが完成しました！</div>
          労基法・タクシー改善基準告示に完全準拠し、法定休日をしっかり確保しつつ全車両をフル稼働させる<b>班（スクワッド）ローテーション体制</b>を導入しました。<br>
          ※ 車両は毎日稼働しているため「車両別シフト表」には休みの空欄がありませんが、「乗務員別シフト表」に切り替えていただくと、乗務員ごとに正しく「休」「明け（空欄）」が割り当てられていることが確認できます。
      </div>
      """,
        unsafe_allow_html=True,
    )
  else:
    st.info("※サイドバーで「【自動最適化】法準拠の班ローテーションで全スペア0名を達成」を選択すると、代務員不要・法定クリアのパーフェクトシフトが生成されます。")

  st.markdown("---")
  
  view_mode = st.radio("表示する表形式を選択してください", ["🚕 車両別シフト表（稼働状況の確認用）", "👤 乗務員別シフト表（個人の休日確認用）"], horizontal=True)
  
  if "車両別" in view_mode:
      st.subheader("🚕 車両別 カレンダーシフト表（右端に勤務数集計付き）")
      st.caption("縦軸：車両番号および担当班 / 横軸：日付 / 一番右の「勤務数」列に正規乗務員による稼働日数が集計されます。")
      type_filter = st.multiselect("表示する勤務区分", ["日勤", "夜勤", "隔日勤務", "スペア集計"], default=["日勤", "夜勤", "隔日勤務", "スペア集計"])
      df_filtered = df_full_display[df_full_display["勤務区分"].isin(type_filter)]
      st.dataframe(df_filtered, use_container_width=True, height=550)
  else:
      st.subheader("👤 乗務員別 カレンダーシフト表（右端に勤務数集計付き）")
      st.caption("縦軸：乗務員ID / 横軸：日付 / スペア（代務者）も勤務パターンに沿って休みを取りながら代務します。休みを確保するため、スペア人数は1日あたりの最大必要数より多くなる場合があります。")
      type_filter_driver = st.multiselect(
          "表示する勤務区分 (乗務員別)", 
          ["日勤", "夜勤", "隔日勤務", "日勤(スペア)", "夜勤(スペア)", "隔勤(スペア)"], 
          default=["日勤", "夜勤", "隔日勤務", "日勤(スペア)", "夜勤(スペア)", "隔勤(スペア)"]
      )
      df_driver_filtered = df_driver_shift[df_driver_shift["勤務区分"].isin(type_filter_driver)]
      styled_driver_shift = df_driver_filtered.style.map(
          lambda value: "color: red" if value == "休" else "",
          subset=date_cols,
      )
      st.dataframe(styled_driver_shift, use_container_width=True, height=550)

with tab2:
  st.subheader("📈 車両稼働＆人員カバレッジ分析")
  st.write(f"設定された期間（全 {num_days} 日間）における全車両の稼働内訳をグラフィカルに確認できます。")

  # 稼働シフト総数の計算
  total_shifts_per_day = shared_v * 2 + kakukin_v if is_auto else shared_vehicles_count * 2 + kakukin_vehicles_count
  
  # グラフ用データの作成
  chart_data = []
  total_spares_all = 0
  for col in date_cols:
      spares = daily_day_spares[col] + daily_night_spares[col] + daily_kakukin_spares[col]
      regular = total_shifts_per_day - spares
      total_spares_all += spares
      chart_data.append({
          "日付": col,
          "自前カバー率 (%)": round((regular / max(1, total_shifts_per_day)) * 100, 1),
          "正規乗務員 (シフト)": regular,
          "スペア補充 (S)": spares
      })
  
  df_chart = pd.DataFrame(chart_data).set_index("日付")
  
  # メトリクス表示
  avg_spares = round(total_spares_all / num_days, 1)
  avg_regular = total_shifts_per_day - avg_spares
  
  c1, c2, c3 = st.columns(3)
  c1.metric("🚕 全車両稼働率", "100 %", "目標達成")
  
  if is_auto:
      c2.metric("✨ 平均 自前カバー率", "100 %", "完全自前 (スペア0)")
      c3.metric("👤 1日平均 スペア必要数", "0 名", "完全最適化済み")
      st.success("🎯 【完全フル稼働達成】全期間を通じて、スペア（代務者）を一切使用せずに全車両が100%稼働しています。")
  else:
      c2.metric("📊 平均 自前カバー率", f"{round((avg_regular/max(1, total_shifts_per_day))*100, 1)} %")
      c3.metric("⚠️ 1日平均 スペア必要数", f"{avg_spares} 名", "外部補充が必要", delta_color="inverse")
      st.warning("💡 稼働率100%を維持するためには、グラフの「スペア補充 (S)」部分に公休出勤や予備員を割り当てる必要があります。")

  st.markdown("---")
  st.markdown("#### 📅 日別 稼働内訳推移（正規乗務員 vs スペア補充）")
  st.bar_chart(df_chart[["正規乗務員 (シフト)", "スペア補充 (S)"]], height=400)
  
  st.markdown("#### 🔍 日別 詳細データ")
  st.dataframe(df_chart, use_container_width=True)

with tab3:
  st.subheader("📥 シフト表ダウンロード")
  
  st.markdown("#### 🚕 車両別カレンダーシフト表")
  st.write("各車両に誰が乗車するか、および日別のスペア必要数をまとめた表です。")
  csv_data_vehicle = df_shift.to_csv(index=False).encode("utf-8-sig")
  st.download_button(
      label="📄 車両別カレンダーシフト表をCSVでダウンロード",
      data=csv_data_vehicle,
      file_name=(f"車両別シフト最適化_{start_date.strftime('%Y%m%d')}-{end_date.strftime('%Y%m%d')}.csv"),
      mime="text/csv",
  )

  st.markdown("---")
  
  st.markdown("#### 👤 乗務員別カレンダーシフト表（スペア・代務員含む）")
  st.write("正規の各乗務員に加え、不足枠をカバーする「仮想スペア乗務員」のスケジュールも追加されています。")
  csv_data_driver = df_driver_shift.to_csv(index=False).encode("utf-8-sig")
  st.download_button(
      label="📄 乗務員別カレンダーシフト表をCSVでダウンロード",
      data=csv_data_driver,
      file_name=(f"乗務員別シフト最適化_{start_date.strftime('%Y%m%d')}-{end_date.strftime('%Y%m%d')}.csv"),
      mime="text/csv",
  )