/* 品質管理出荷チェックシステム フロントエンド（サンプル画面の操作を踏襲） */
"use strict";
const $ = s => document.querySelector(s);
const yen = n => (+n || 0).toLocaleString("ja-JP") + "円";
const e = s => String(s ?? "").replace(/[&<>"']/g, c => "&#" + c.charCodeAt(0) + ";");
const ST = ["検品依頼", "検品中", "検品完了", "差戻し"];
const KC = {検品依頼: "#6c8ef5", 検品中: "#18a8d8", 検品完了: "#1e9e57", 差戻し: "#e0663a"};
const PR = {高: 0, 中: 1, 低: 2};
const RES = ["未確認", "OK", "NG", "対象外"];
const DONE = ["検品完了", "差戻し"];
const iso = (o = 0) => { const d = new Date(); d.setDate(d.getDate() + o); return d.toLocaleDateString("sv"); };
const today = iso();
const MENU = [["login", "🔑 ログイン"], ["dash", "ダッシュボード"], ["cases", "案件一覧"], ["tasks", "タスク"], ["appr", "承認待"], ["rep", "状況レポート"], ["users", "ユーザー管理"]];

let D = {cases: [], tasks: [], log: [], sales: [], users: [], me: null};
let view = "dash", tab = "p", F = {}, S = {k: "due_date", d: 1}, cur = null, dtab = "info";

/* ---------- 共通 ---------- */
async function api(path, opt = {}) {
  const o = {method: opt.method || "GET", headers: {}};
  if (opt.body instanceof FormData) o.body = opt.body;
  else if (opt.body !== undefined) { o.headers["Content-Type"] = "application/json"; o.body = JSON.stringify(opt.body); }
  const r = await fetch(path, o);
  let j = {};
  try { j = await r.json(); } catch (_) { /* no body */ }
  if (r.status === 401 && path !== "/api/login") { showLogin(); throw new Error("login"); }
  if (!r.ok) { const m = j.error || "エラーが発生しました。"; if (!opt.quiet) toast(m, true); throw new Error(m); }
  return j;
}
function toast(m = "更新しました。", err = false) {
  const t = $("#toast"); t.textContent = m; t.style.background = err ? "#d93025" : "#16325f";
  t.style.display = "block"; clearTimeout(t.h); t.h = setTimeout(() => t.style.display = "none", err ? 5000 : 3000);
}
const C = id => D.cases.find(c => c.id == id);
const isApprover = () => D.me && ["承認者", "管理者"].includes(D.me.role);
const over = t => t.status !== "検品完了" && t.due_date && t.due_date < today;
const pend = () => D.cases.filter(c => DONE.includes(c.status) && !c.approved);
const tag = s => `<span class="tag" style="--k:${KC[s]}">${s}</span>`;
const go = v => { view = v; render(); };
const openD = (h, wide = false) => { const d = $("#dlg"); d.className = wide ? "wide" : ""; d.innerHTML = h; if (!d.open) d.showModal(); };
const cl = () => $("#dlg").close();
const userOpts = role => [...new Set(D.users.filter(u => !role || u.role === role).map(u => u.name))].map(n => `<option value="${e(n)}">`).join("");
const fmtDate = d => d ? d.replace(/(\d+)-(\d+)-(\d+)/, "$1年$2月$3日") : "－";
const bars = (a, f) => {
  const m = Math.max(...a.map(x => x[1]), 1), k = ["#2f7bf0", "#18a8d8", "#6366f1", "#14b8a6", "#0ea5e9", "#8b5cf6"];
  return `<div class="chart">${a.map((x, i) => `<div class="col">${f(x[1])}<div class="bar" style="height:${x[1] / m * 78}%;background:${k[i % 6]}"></div></div>`).join("")}</div><div class="lab">${a.map(x => `<span>${e(x[0])}</span>`).join("")}</div>`;
};
const prog = c => { const tot = c.cnt_ok + c.cnt_ng + c.cnt_un + c.cnt_na, done = tot - c.cnt_un; return `<div title="確認済 ${done}/${tot}（NG ${c.cnt_ng}）" style="display:flex;gap:6px;align-items:center"><div class="prog"><i style="width:${tot ? done / tot * 100 : 0}%;${c.cnt_ng ? "background:#d93025" : ""}"></i></div><small>${done}/${tot}</small></div>`; };

async function load() {
  try { D = await api("/api/bootstrap", {quiet: true}); } catch (_) { return; }
  $("#login").style.display = "none";
  render();
}

/* ---------- ログイン ---------- */
function showLogin() { $("#login").style.display = "flex"; setTimeout(() => $("#lid").focus(), 50); }
async function doLogin(ev) {
  ev.preventDefault();
  $("#lwn").textContent = "";
  try {
    await api("/api/login", {method: "POST", body: {login_id: $("#lid").value, password: $("#lpw").value}, quiet: true});
    $("#lpw").value = ""; view = "dash"; await load(); toast(`${D.me.name}さんがログインしました。`);
  } catch (x) { $("#lwn").textContent = x.message; $(".lbox").classList.remove("shake"); void $(".lbox").offsetWidth; $(".lbox").classList.add("shake"); }
}
async function logout() { await api("/api/logout", {method: "POST"}); cl(); D.me = null; showLogin(); }
function openMe() {
  openD(`<h3>👤 ${e(D.me.name)}（${e(D.me.role)}）</h3><p class="mu">ログインID：${e(D.me.login_id)}</p>
  <b>パスワード変更</b><label>現在のパスワード</label><input id="pc" type="password"><label>新しいパスワード（6文字以上）</label><input id="pn" type="password">
  <p class="right"><button class="s" onclick="chgPw()">パスワード変更</button></p>
  <p class="right"><button class="r" onclick="logout()">ログアウト</button> <button class="s" onclick="cl()">閉じる</button></p>`);
}
async function chgPw() { await api("/api/password", {method: "POST", body: {current: $("#pc").value, new: $("#pn").value}}); cl(); toast("パスワードを変更しました。"); }
function toggleTheme() {
  const r = document.documentElement, dark = r.dataset.theme ? r.dataset.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
  r.dataset.theme = dark ? "light" : "dark"; localStorage.qcTheme = r.dataset.theme;
}
if (localStorage.qcTheme) document.documentElement.dataset.theme = localStorage.qcTheme;

/* ---------- 画面描画 ---------- */
function render() {
  if (!D.me) return;
  const n = pend().length, k = $("#q").value.trim();
  const cs = D.cases.filter(c => !k || (c.customer + c.system + c.sales + c.engineer + c.inspector).includes(k));
  const ts = D.tasks.filter(t => cs.some(c => c.id === t.case_id));
  $("#usr").textContent = "👤 " + D.me.name;
  $("#menu").innerHTML = MENU.filter(m => m[0] !== "users" || D.me.role === "管理者").map(m =>
    `<button class="${m[0] == "login" ? "lg" : view == m[0] ? "on" : ""}" onclick="${m[0] == "login" ? "logout()" : `go('${m[0]}')`}">${m[0] == "login" ? "🔑 ログイン切替" : m[1]}${m[0] == "appr" && n ? `<span class="bdg">${n}</span>` : ""}</button>`).join("");
  const notes = [[`承認待ちが${n}件あります。`, "appr", n], [`差戻しが${D.cases.filter(c => c.status == "差戻し").length}件あります。`, "cases", D.cases.filter(c => c.status == "差戻し").length], [`期限切れのタスクが${D.tasks.filter(over).length}件あります。`, "tasks", D.tasks.filter(over).length]];
  $("#nl").innerHTML = notes.map(x => `<div onclick="go('${x[1]}')">🔔 ${x[0]}</div>`).join("");
  $("#bellN").textContent = notes.filter(x => x[2]).length;
  let h = "";
  if (view == "dash") {
    const hr = new Date().getHours();
    h = `<div class="hello">${e(D.me.name)}さん、${hr < 11 ? "おはようございます" : hr < 18 ? "こんにちは" : "お疲れさまです"}。　${new Date().toLocaleDateString("ja-JP", {year: "numeric", month: "long", day: "numeric", weekday: "long"})}</div>
<div class="grid"><div class="card" style="--c:#2f7bf0"><h3>状況</h3>${ST.map(s => `${tag(s)} <b>${D.cases.filter(c => c.status == s).length}件</b><br>`).join("")}</div>
<div class="card" style="--c:#18a8d8"><h3>受注金額</h3><div class="big">${yen(D.cases.reduce((a, c) => a + c.amount, 0))}</div></div>
<div class="card" style="--c:#6366f1"><h3>未完了のタスク数</h3><div class="big">${D.tasks.filter(t => t.status != "検品完了").length}件</div></div>
<div class="card" style="--c:#1e9e57"><h3>承認待ちの件数</h3><div class="big">${n}件</div></div></div>
<div class="card"><h3>状況ごとの金額</h3>${bars(ST.map(s => [s, D.cases.filter(c => c.status == s).reduce((a, c) => a + c.amount, 0)]), v => `<small>${yen(v)}</small>`)}</div>
<div class="card"><h3>最近のアクティビティ</h3>${D.log.slice(0, 8).map(l => `<div>・${e(l.message)} <small class="mu">（${e(l.user)}　${e(l.ts)}）</small></div>`).join("")}</div>`;
  } else if (view == "cases") {
    const T = [["customer", "お客様名"], ["system", "システム名"], ["sales", "営業担当者"], ["engineer", "システム担当者"], ["inspector", "検品者"], ["amount", "見込み金額"], ["priority", "優先度"], ["order_date", "受注日"], ["due_date", "納入日"], ["status", "状況"]];
    const V = (c, x) => x == "priority" ? PR[c.priority] : c[x];
    const fl = cs.filter(c => T.every(([x]) => !F[x] || String(c[x]).includes(F[x]))).sort((a, b) => (V(a, S.k) > V(b, S.k) ? 1 : V(a, S.k) < V(b, S.k) ? -1 : 0) * S.d);
    h = `<div class="filt">${T.map(([x, l]) => x == "priority" || x == "status"
      ? `<select onchange="F.${x}=this.value;render()"><option value="">${l}：すべて</option>${(x == "priority" ? Object.keys(PR) : ST).map(o => `<option ${F[x] == o ? "selected" : ""}>${o}</option>`).join("")}</select>`
      : x == "amount" ? "" : `<input placeholder="${l}" value="${e(F[x] || "")}" onchange="F.${x}=this.value;render()">`).join("")}<button class="s" onclick="F={};render()">クリア</button></div>
<div class="wrap"><table><thead><tr>${T.map(([x, l]) => ["amount", "priority", "order_date", "due_date", "status"].includes(x)
      ? `<th class="so" onclick="S.d=S.k=='${x}'?-S.d:1;S.k='${x}';render()">${l}${S.k == x ? S.d > 0 ? "▲" : "▼" : "↕"}</th>` : `<th>${l}</th>`).join("")}<th>チェック</th><th>承認</th></tr></thead><tbody>
${fl.map(c => `<tr class="row" onclick="det(${c.id})"><td>${e(c.customer)}</td><td>${e(c.system)}</td><td>${e(c.sales)}</td><td>${e(c.engineer)}</td><td>${e(c.inspector) || "－"}</td><td>${yen(c.amount)}</td><td>${c.priority}</td><td>${c.order_date}</td><td>${c.due_date}</td><td>${tag(c.status)}</td><td>${prog(c)}</td><td>${btn(c)}</td></tr>`).join("") || `<tr><td colspan=12>該当する案件はありません。</td></tr>`}</tbody></table></div>`;
  } else if (view == "tasks") {
    h = `<div class="kan">${ST.map((s, i) => { const l = ts.filter(t => t.status == s); return `<div style="--k:${KC[s]}"><h3>${s}（${l.length}）</h3>${l.map(t =>
      `<div class="t ${over(t) ? "over" : ""}"><b>${e(t.customer)}</b><br>${e(t.system)}<br>${e(t.name)}／担当：${e(t.engineer)}<br>期限：${t.due_date || "－"}${over(t) ? " ⚠期限切れ" : ""}<div class="a">${i ? `<button class="s" onclick="mv(${t.case_id},-1)">◀ 戻る</button>` : ""}${i < 3 ? `<button class="s" onclick="mv(${t.case_id},1)">次へ ▶</button>` : ""}<button class="s" onclick="det(${t.case_id})">詳細</button></div></div>`).join("")}</div>`; }).join("")}</div>`;
  } else if (view == "appr") {
    const cnt = t => D.cases.filter(c => DONE.includes(c.status) && !!c.approved == (t == "a")).length;
    const l = cs.filter(c => DONE.includes(c.status) && !!c.approved == (tab == "a"));
    h = `<div class="tabs">${[["p", "承認待ち"], ["a", "承認済"]].map(([t, x]) => `<button class="${t == tab ? "on" : ""}" onclick="tab='${t}';render()">${x}（${cnt(t)}）</button>`).join("")}</div>
<div class="wrap"><table><thead><tr><th>お客様名</th><th>システム名</th><th>システム担当者</th><th>見込み金額</th><th>納入日</th><th>状況</th><th>承認者</th><th>承認年月日</th><th></th></tr></thead><tbody>
${l.map(c => `<tr class="row" onclick="det(${c.id})"><td>${e(c.customer)}</td><td>${e(c.system)}</td><td>${e(c.engineer)}</td><td>${yen(c.amount)}</td><td>${c.due_date}</td><td>${tag(c.status)}</td><td>${e(c.approver) || "－"}</td><td>${c.approved_date || "－"}</td><td>${btn(c)}${c.approved ? ` <button class="b" onclick="event.stopPropagation();openShip(${c.id})">出荷承認書</button>` : ""}</td></tr>`).join("") || `<tr><td colspan=9>該当する案件はありません。</td></tr>`}</tbody></table></div>`;
  } else if (view == "users" && D.me.role == "管理者") {
    h = `<p class="right"><button class="b" onclick="editUser()">＋ ユーザー追加</button></p><div class="wrap"><table><thead><tr><th>ログインID</th><th>氏名</th><th>役割</th><th>メールアドレス</th><th>状態</th></tr></thead><tbody>
${D.users.map(u => `<tr class="row" onclick="editUser(${u.id})"><td>${e(u.login_id)}</td><td>${e(u.name)}</td><td>${e(u.role)}</td><td>${e(u.email) || "－"}</td><td>${u.active ? "有効" : "<span class='mu'>無効</span>"}</td></tr>`).join("")}</tbody></table></div>
<p class="mu small">※ メールアドレスを登録すると、差戻し・出荷承認の通知メールの宛先になります（SMTP設定：${D.smtp ? "有効" : "未設定（記録のみ）"}）。</p>`;
  } else {
    view = "rep";
    const r = {}; D.cases.forEach(c => r[c.sales] = (r[c.sales] || 0) + c.amount);
    const a = Object.entries(r).sort((x, y) => y[1] - x[1]);
    h = `<div class="card"><h3>直近6か月の受注金額推移（受注日ベース）</h3>${bars(D.sales, v => `<small>${(v / 1e4).toLocaleString("ja-JP")}万円</small>`)}</div>
<div class="card"><h3>営業担当者ごとの受注金額ランキング</h3>${a.map((x, i) => `<div class="rank"><b>${i + 1}位</b><span style="width:48px">${e(x[0] || "未設定")}</span><div class="bar" style="width:${x[1] / a[0][1] * 50}%;background:${["#2f7bf0", "#18a8d8", "#6366f1"][i % 3]}"></div>${yen(x[1])}</div>`).join("")}</div>
<div class="card"><h3>状況ごとの件数</h3>${bars(ST.map(s => [s, D.cases.filter(c => c.status == s).length]), v => `<small>${v}件</small>`)}</div>`;
  }
  $("#view").innerHTML = h;
}
const btn = c => DONE.includes(c.status) ? (c.approved
  ? `<button class="s" onclick="event.stopPropagation();unap(${c.id})" ${isApprover() ? "" : "disabled"}>承認取消</button>`
  : `<button class="g" onclick="event.stopPropagation();openAp(${c.id})" ${isApprover() ? "" : "disabled title='承認者のみ'"}>承認</button>`) : "";
function toggleN() { const n = $("#nl"); n.style.display = n.style.display == "block" ? "none" : "block"; }
document.addEventListener("click", ev => { if (!ev.target.closest("#nl,#bell")) $("#nl").style.display = "none"; });

/* ---------- 案件 新規作成 ---------- */
function caseForm(c = {}) {
  const i = (id, l, v = "", t = "text", extra = "") => `<div><label>${l}</label><input id="f_${id}" type="${t}" value="${e(v)}" ${extra}></div>`;
  return `<div class="fg">${i("customer", "お客様名 ※", c.customer)}${i("system", "システム名 ※", c.system)}
${i("sales", "営業担当者", c.sales, "text", "list='dl_sales'")}${i("engineer", "システム担当者", c.engineer, "text", "list='dl_eng'")}
${i("inspector", "検品者（複数の場合は「、」で区切る）", c.inspector, "text", "list='dl_qa'")}${i("amount", "見込み金額", c.amount ?? "", "number")}
<div><label>優先度</label><select id="f_priority">${["高", "中", "低"].map(p => `<option ${p == (c.priority || "中") ? "selected" : ""}>${p}</option>`).join("")}</select></div>
<div><label>対象ソフト種別</label><select id="f_soft_type">${["パッケージ・カスタマイズ", "パッケージ", "カスタマイズ"].map(p => `<option ${p == (c.soft_type || "パッケージ・カスタマイズ") ? "selected" : ""}>${p}</option>`).join("")}</select></div>
${i("order_date", "受注日", c.order_date ?? today, "date")}${i("due_date", "納入日（出荷予定日）", c.due_date ?? iso(30), "date")}
${i("version", "バージョン・ビルド日時", c.version)}
<div class="full"><label>特記事項（カスタマイズ箇所・検証時の注意点）</label><textarea id="f_notes" rows="2">${e(c.notes)}</textarea></div>
${c.id ? `<div class="full"><label>不具合内容（差戻し時は必須）</label><textarea id="f_defect" rows="2">${e(c.defect)}</textarea></div>` : ""}</div>
<datalist id="dl_sales">${userOpts("営業")}</datalist><datalist id="dl_eng">${userOpts("システム開発")}</datalist><datalist id="dl_qa">${userOpts("品質サポート")}</datalist>`;
}
const readForm = () => Object.fromEntries(["customer", "system", "sales", "engineer", "inspector", "amount", "priority", "soft_type", "order_date", "due_date", "version", "notes", "defect"]
  .filter(k => $("#f_" + k)).map(k => [k, $("#f_" + k).value]));
function openNew() {
  openD(`<h3>案件の新規作成（検品依頼）</h3>${caseForm({engineer: D.me.role == "システム開発" ? D.me.name : ""})}<div id="wn" class="warn"></div>
<p class="right"><button class="s" onclick="cl()">キャンセル</button> <button class="b" onclick="add()">追加</button></p>`, true);
}
async function add() {
  const v = readForm();
  if (!v.customer.trim() || !v.system.trim()) { $("#wn").textContent = "お客様名とシステム名を入力してください。"; return; }
  const r = await api("/api/cases", {method: "POST", body: v}); cl(); toast(`案件「${v.system}」を追加しました。`); await load(); det(r.id, "files");
}

/* ---------- 案件詳細 ---------- */
async function det(id, t) { cur = await api("/api/cases/" + id); if (t) dtab = t; drawDet(); }
function drawDet() {
  const c = cur.case, tabs = [["info", "基本情報・状況"], ["check", `チェックシート（NG ${c.cnt_ng}／未確認 ${c.cnt_un}）`], ["files", `添付・タスク（${cur.attachments.length}）`], ["mail", `メール通知（${cur.notifications.length}）`]];
  let b = "";
  if (dtab == "info") {
    b = `${c.status == "差戻し" && c.defect ? `<div class="defect">⚠ 不具合内容：${e(c.defect)}</div>` : ""}
<div class="fg"><div><label>状況を変更</label><select onchange="setSt(this.value)">${ST.map(s => `<option ${s == c.status ? "selected" : ""}>${s}</option>`).join("")}</select></div>
<div><label>承認</label><div style="padding:6px 0">${c.approved ? `✅ 承認済（${e(c.approver)}／${c.approved_date}）` : "未承認"}</div></div></div>
<p class="mu small">流れ：検品依頼 →（検品者を入力）検品中 →（チェックシート記入）検品完了／差戻し → 承認 → 出荷承認書印刷 → メール通知</p>
${caseForm(c)}<p class="right">${D.me.role == "管理者" ? `<button class="r" onclick="delCase()">削除</button> ` : ""}<button class="b" onclick="saveCase()">基本情報を保存</button></p>`;
  } else if (dtab == "check") {
    let sec = "";
    b = `<div class="sum"><b>集計</b>${RES.map(r => `<span class="tag" style="--k:${{OK: "#1e9e57", NG: "#d93025", 未確認: "#8a9bb5", 対象外: "#6c8ef5"}[r]}">${r}: ${cur.checks.filter(k => k.result == r).length} 件</span>`).join("")}
<span class="sp"></span><button class="s" onclick="allOk()">A・B区分の未確認をOKにする</button><a class="s" style="text-decoration:none" href="/api/cases/${c.id}/checks.xlsx">📥 Excel出力</a></div>
<div class="wrap" style="max-height:52vh;overflow:auto"><table class="ck"><thead><tr><th>No</th><th>チェック区分</th><th>確認項目</th><th>判定</th><th>確認日・担当</th><th>備考・不具合内容</th></tr></thead><tbody>
${cur.checks.map((k, i) => { const s = k.category.split("｜")[0], hd = s != sec ? `<tr class="sec"><td colspan=6>${e(s)}</td></tr>` : ""; sec = s;
      return hd + `<tr><td>${k.no}</td><td>${e(k.category.split("｜")[1] || k.category)}</td><td class="it">${e(k.item)}</td>
<td><select class="res-${k.result}" onchange="ckSet(${i},'result',this.value)">${RES.map(r => `<option ${r == k.result ? "selected" : ""}>${r}</option>`).join("")}</select></td>
<td><input value="${e(k.checked)}" onchange="ckSet(${i},'checked',this.value)" style="min-width:140px"></td><td><input value="${e(k.remarks)}" onchange="ckSet(${i},'remarks',this.value)" style="min-width:200px"></td></tr>`; }).join("")}</tbody></table></div>
<p class="right"><button class="b" onclick="saveChecks()">チェックシートを保存</button></p>`;
  } else if (dtab == "files") {
    b = `<h4>添付ファイル（プログラムメニューリスト・仕様書など）</h4>
${cur.attachments.map(a => `<div class="t">📎 <a href="/api/attachments/${a.id}">${e(a.filename)}</a> <small class="mu">${(a.size / 1024).toFixed(1)}KB　${e(a.uploaded_by)}　${a.uploaded_at}</small> <button class="s" style="float:right" onclick="delAtt(${a.id})">削除</button></div>`).join("") || `<p class="mu">添付ファイルはありません。</p>`}
<p><input type="file" id="upf" style="width:auto"> <button class="b" onclick="upload()">アップロード</button></p>
<h4>タスク</h4>${cur.tasks.map(t => `<div class="t ${over({...t, status: c.status}) ? "over" : ""}">${e(t.name)}　期限：${t.due_date || "－"}${over({...t, status: c.status}) ? " ⚠期限切れ" : ""}<button class="s" style="float:right" onclick="delTask(${t.id})">削除</button></div>`).join("") || `<p class="mu">タスクはありません。</p>`}
<div class="fg"><div><label>タスク名</label><input id="tn" placeholder="例：機能確認"></div><div><label>期限</label><input id="td" type="date" value="${c.due_date}"></div></div><p class="right"><button class="b" onclick="addTask()">タスク追加</button></p>`;
  } else {
    b = `<p>${c.status == "差戻し" ? `<button class="r" onclick="notify('差戻し')">✉ 差戻し通知（担当システム・担当営業）</button> ` : ""}
${c.approved ? `<button class="g" onclick="notify('出荷承認')">✉ 出荷承認通知（各担当）</button> ` : ""}
${c.status == "検品依頼" ? `<button class="b" onclick="notify('検品依頼')">✉ 検品依頼通知（検品者）</button>` : ""}
${!(c.status == "差戻し" || c.approved || c.status == "検品依頼") ? `<span class="mu">現在の状況では送信できる通知はありません（差戻し・承認済・検品依頼の時に送信できます）。</span>` : ""}</p>
<p class="mu small">SMTP：${D.smtp ? "有効（登録済みメールアドレスへ送信）" : "未設定 — 通知は記録され、メールソフトで開くこともできます"}</p>
${cur.notifications.map(m => `<div class="t"><b>${e(m.subject)}</b> <small class="mu">${m.ts}　${e(m.sent_by)}</small><br><small>宛先：${e(m.to_names)} ${m.to_addrs ? `&lt;${e(m.to_addrs)}&gt;` : ""}　結果：${e(m.result)}</small><details><summary class="small">本文</summary><pre class="mail">${e(m.body)}</pre></details></div>`).join("") || `<p class="mu">通知履歴はありません。</p>`}`;
  }
  openD(`<h3>${e(c.customer)}／${e(c.system)}　${tag(c.status)}</h3>
<p class="small">見込み金額：${yen(c.amount)}　優先度：${c.priority}　営業担当者：${e(c.sales)}　システム担当者：${e(c.engineer)}　検品者：${e(c.inspector) || "－"}　受注日：${c.order_date}　納入日：${c.due_date}</p>
<div class="tabs">${tabs.map(([k, l]) => `<button class="${k == dtab ? "on" : ""}" onclick="dtab='${k}';drawDet()">${l}</button>`).join("")}</div>${b}
<p class="right">${c.approved ? `<button class="b" onclick="cl();openShip(${c.id})">出荷承認</button> ` : ""}<button class="s" onclick="cl()">閉じる</button></p>`, true);
}
async function refresh(msg) { if (msg) toast(msg); await load(); if (cur && $("#dlg").open) await det(cur.case.id); }
async function setSt(s) { try { await api(`/api/cases/${cur.case.id}/status`, {method: "POST", body: {status: s}}); await refresh(`状況を「${s}」に変更しました。`); } catch (_) { drawDet(); } }
async function saveCase() { await api(`/api/cases/${cur.case.id}`, {method: "PUT", body: readForm()}); await refresh("基本情報を保存しました。"); }
async function delCase() { if (!confirm("この案件を削除します。よろしいですか？")) return; await api(`/api/cases/${cur.case.id}`, {method: "DELETE"}); cl(); cur = null; await refresh("案件を削除しました。"); }
function ckSet(i, k, v) {
  const r = cur.checks[i]; r[k] = v;
  if (k == "result" && v != "未確認" && !r.checked) r.checked = `${today} ${D.me.name}`;
  if (k == "result") drawDet();
}
function allOk() { cur.checks.forEach(r => { if (r.result == "未確認" && /^[AB]\./.test(r.category)) { r.result = "OK"; r.checked = r.checked || `${today} ${D.me.name}`; } }); drawDet(); }
async function saveChecks() { await api(`/api/cases/${cur.case.id}/checks`, {method: "PUT", body: {checks: cur.checks}}); await refresh("チェックシートを保存しました。"); }
async function upload() {
  const f = $("#upf").files[0]; if (!f) { toast("ファイルを選択してください。", true); return; }
  const fd = new FormData(); fd.append("file", f);
  await api(`/api/cases/${cur.case.id}/attachments`, {method: "POST", body: fd}); await refresh("ファイルを添付しました。");
}
async function delAtt(id) { if (!confirm("添付ファイルを削除しますか？")) return; await api(`/api/attachments/${id}`, {method: "DELETE"}); await refresh("削除しました。"); }
async function addTask() { await api(`/api/cases/${cur.case.id}/tasks`, {method: "POST", body: {name: $("#tn").value, due_date: $("#td").value}}); await refresh("タスクを追加しました。"); }
async function delTask(id) { await api(`/api/tasks/${id}`, {method: "DELETE"}); await refresh("タスクを削除しました。"); }
async function notify(kind) {
  const r = await api(`/api/cases/${cur.case.id}/notify`, {method: "POST", body: {kind}});
  await refresh(`${kind}通知：${r.result}`);
  if (!r.ok && confirm("メールソフト（Outlook等）で通知メールを作成しますか？\n※出荷承認書はPDF保存して添付してください。")) location.href = r.mailto;
}

/* ---------- タスク移動・承認 ---------- */
async function mv(cid, d) { await api(`/api/cases/${cid}/move`, {method: "POST", body: {dir: d}}); await refresh(`タスク「${C(cid).system}」を移動しました。`); }
function openAp(id) {
  openD(`<h3>承認</h3><p>${e(C(id).customer)}／${e(C(id).system)}　${tag(C(id).status)}</p><label>承認者氏名</label><input id="an" value="${e(D.me.name)}"><label>承認年月日</label><input id="ad" type="date" value="${today}"><div id="wn" class="warn"></div>
<p class="right"><button class="s" onclick="cl()">キャンセル</button> <button class="g" onclick="ap(${id})">承認する</button></p>`);
}
async function ap(id) {
  const a = $("#an"), d = $("#ad"), m = [a, d].filter(x => !x.value.trim());
  if (m.length) { $("#wn").textContent = "承認者氏名と承認年月日を入力してください。"; m.forEach(x => { x.classList.remove("shake"); void x.offsetWidth; x.classList.add("shake"); }); return; }
  await api(`/api/cases/${id}/approve`, {method: "POST", body: {name: a.value, date: d.value}}); cl(); await refresh(`案件「${C(id).system}」を承認しました。`);
}
async function unap(id) { if (!confirm("承認を取り消しますか？")) return; await api(`/api/cases/${id}/unapprove`, {method: "POST"}); await refresh(`案件「${C(id).system}」の承認を取り消しました。`); }

/* ---------- 出荷承認書 ---------- */
function openShip(id) {
  const c = C(id);
  $("#ship").innerHTML = `<div class="sheet"><h2>出荷承認書</h2><table><tr><th>お客様名</th><td>${e(c.customer)}</td></tr><tr><th>システム名</th><td>${e(c.system)}</td></tr><tr><th>金額</th><td>${yen(c.amount)}</td></tr>
<tr><th>対象ソフト種別</th><td>${e(c.soft_type)}${c.version ? "（" + e(c.version) + "）" : ""}</td></tr><tr><th>営業担当者</th><td>${e(c.sales)}</td></tr><tr><th>システム担当者</th><td>${e(c.engineer)}</td></tr><tr><th>検品者</th><td>${e(c.inspector) || "－"}</td></tr>
<tr><th>納入日</th><td>${fmtDate(c.due_date)}</td></tr><tr><th>状況</th><td style="${c.status == "差戻し" ? "color:#d93025;font-weight:700" : ""}">${c.status}</td></tr>
${c.status == "差戻し" ? `<tr><th>不具合内容</th><td style="color:#d93025">${e(c.defect)}</td></tr>` : ""}
<tr><th>品質チェック結果</th><td>OK ${c.cnt_ok}件／NG ${c.cnt_ng}件／未確認 ${c.cnt_un}件／対象外 ${c.cnt_na}件</td></tr>
<tr><th>承認者</th><td>${e(c.approver) || "－"}</td></tr><tr><th>承認年月日</th><td>${fmtDate(c.approved_date)}</td></tr></table>
<div class="foot">${e(D.company)}　品質サポート部門</div></div>
<div class="bt"><button class="b" onclick="printShip(${id})">印刷する</button><button class="s" onclick="$('#ship').style.display='none'">閉じる</button></div>`;
  $("#ship").style.display = "block";
}
async function printShip(id) { try { await api(`/api/cases/${id}/printed`, {method: "POST"}); } catch (_) { /* 印刷は続行 */ } window.print(); load(); }

/* ---------- ユーザー管理 ---------- */
function editUser(id) {
  const u = D.users.find(x => x.id == id) || {active: 1, role: "品質サポート"};
  openD(`<h3>${id ? "ユーザー編集" : "ユーザー追加"}</h3><label>ログインID</label><input id="u_login_id" value="${e(u.login_id)}"><label>氏名</label><input id="u_name" value="${e(u.name)}">
<label>役割</label><select id="u_role">${D.roles.map(r => `<option ${r == u.role ? "selected" : ""}>${r}</option>`).join("")}</select><label>メールアドレス</label><input id="u_email" type="email" value="${e(u.email)}">
<label>パスワード${id ? "（変更する場合のみ入力）" : "（空欄の場合は password）"}</label><input id="u_password" type="password">
<label><input id="u_active" type="checkbox" style="width:auto" ${u.active ? "checked" : ""}> 有効</label>
<p class="right"><button class="s" onclick="cl()">キャンセル</button> <button class="b" onclick="saveUser(${id || 0})">保存</button></p>`);
}
async function saveUser(id) {
  const v = Object.fromEntries(["login_id", "name", "role", "email", "password"].map(k => [k, $("#u_" + k).value])); v.active = $("#u_active").checked;
  await api(id ? `/api/users/${id}` : "/api/users", {method: id ? "PUT" : "POST", body: v}); cl(); await refresh("ユーザーを保存しました。");
}

load();
