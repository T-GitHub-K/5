/* 品質管理出荷チェックシステム フロントエンド */
"use strict";
const $ = s => document.querySelector(s);
const yen = n => (+n || 0).toLocaleString("ja-JP") + "円";
const e = s => String(s ?? "").replace(/[&<>"']/g, c => "&#" + c.charCodeAt(0) + ";");
const ST = ["検品依頼", "検品中", "出荷承認待ち", "差し戻し", "出荷承認"];
const KC = {検品依頼: "#6c8ef5", 検品中: "#18a8d8", 出荷承認待ち: "#f0a020", 差し戻し: "#e0663a", 出荷承認: "#1e9e57"};
const RC = {OK: "#1e9e57", NG: "#d93025", 未確認: "#8a9bb5", 対象外: "#6c8ef5"};
const PR = {高: 0, 中: 1, 低: 2};
const RES = ["未確認", "OK", "NG", "対象外"];
const LOCKED = ["出荷承認待ち", "出荷承認"];
const iso = (o = 0) => { const d = new Date(); d.setDate(d.getDate() + o); return d.toLocaleDateString("sv"); };
const today = iso();
const MENU = [["login", "🔑 ログイン切替"], ["dash", "ダッシュボード"], ["cases", "案件一覧"], ["tasks", "タスク"],
  ["appr", "承認待ち"], ["rep", "状況レポート"], ["qa", "品質分析"],
  ["master", "チェック項目", 1], ["users", "ユーザー管理", 1], ["backup", "バックアップ", 1], ["settings", "システム設定", 1],
  ["archive", "削除済み案件", 1]];
// 状況ごとの操作ボタン [変更先, ラベル, ボタン色]
const ACTIONS = {
  検品依頼: [["検品中", "▶ 検品開始", "b"]],
  検品中: [["出荷承認待ち", "✔ 合格（承認回付）", "g"], ["差し戻し", "✖ 差し戻し", "r"], ["検品依頼", "◀ 検品依頼に戻す", "s"]],
  出荷承認待ち: [["出荷承認", "✔ 承認", "g"], ["差し戻し", "✖ 差し戻し", "r"], ["検品中", "◀ 再検品", "s"]],
  差し戻し: [["検品依頼", "↻ 修正完了・再検品依頼", "b"]],
  出荷承認: [["出荷承認待ち", "承認取消", "s"]],
};
const MAIL_KINDS = {検品依頼: ["検品依頼"], 出荷承認待ち: ["出荷承認待ち"], 差し戻し: ["差し戻し"], 出荷承認: ["出荷承認"],
  納期アラート: ["検品依頼", "検品中", "出荷承認待ち", "差し戻し"]};

let D = {cases: [], tasks: [], log: [], sales: [], users: [], me: null};
let view = "dash", tab = "p", F = {}, S = {k: "due_date", d: 1}, cur = null, dtab = "info";
let QA = null, BK = null, M = null;
let logoVer = +document.body.dataset.logoVer || 0;
/* 会社ロゴ：画面左上・ログイン画面・ブラウザーのタブ・出荷許可書に表示 */
function applyLogo(ver) {
  if (ver === undefined || ver === logoVer) return;
  logoVer = ver;
  document.querySelectorAll(".logo").forEach(el => {
    el.classList.toggle("has-img", !!ver);
    el.innerHTML = ver ? `<img src="/logo?v=${ver}" alt="">` : e(el.dataset.letter);
  });
  $("#favicon").href = ver ? `/logo?v=${ver}` : "data:,";
}
/* 自動反映：POLL_MS ごとにサーバのリビジョンを確認し、変わっていれば最新データを再取得 */
const POLL_MS = 2000;
let rev = 0, dlgKind = "", dirty = false, curSnap = "", polling = false;

/* ---------- 共通 ---------- */
async function api(path, opt = {}) {
  const o = {method: opt.method || "GET", headers: {}};
  if (opt.body instanceof FormData) o.body = opt.body;
  else if (opt.body !== undefined) { o.headers["Content-Type"] = "application/json"; o.body = JSON.stringify(opt.body); }
  const r = await fetch(path, o);
  let j = {};
  try { j = await r.json(); } catch (_) { /* no body */ }
  if (r.status === 401 && path !== "/api/login") { showLogin(j.error); const x = new Error("login"); x.status = 401; throw x; }
  if (!r.ok) {
    const m = j.error || "エラーが発生しました。";
    if (!opt.quiet) toast(m, true);
    if (r.status === 409) { const b = $("#updBanner"); if (b) b.style.display = "flex"; }
    const x = new Error(m); x.status = r.status; throw x;
  }
  return j;
}
function toast(m = "更新しました。", err = false) {
  const t = $("#toast"); t.textContent = m; t.style.background = err ? "#d93025" : "#16325f";
  t.style.display = "block"; clearTimeout(t.h); t.h = setTimeout(() => t.style.display = "none", err ? 6000 : 3000);
}
const C = id => D.cases.find(c => c.id == id);
const isAdmin = () => D.me && D.me.role === "管理者";
const hasRole = (...r) => isAdmin() || r.includes(D.me.role);
const canT = (from, to) => { const r = D.transitions[`${from}→${to}`]; return !!r && hasRole(...r); };
const names = s => String(s || "").split(/[、,，]/).map(x => x.trim()).filter(Boolean);
const isInspector = c => isAdmin() || names(c.inspector).includes(D.me.name);
const fieldRoles = f => D.field_roles[f] || D.default_field_roles;
const over = t => t.status !== "出荷承認" && t.due_date && t.due_date < today;
const dueAlerts = () => D.cases.filter(c => c.status !== "出荷承認" && c.due_date && c.due_date <= iso(D.alert_days));
const pend = () => D.cases.filter(c => c.status === "出荷承認待ち");
const tag = s => `<span class="tag" style="--k:${KC[s] || "#8a9bb5"}">${e(s)}</span>`;
const rtag = r => `<span class="tag" style="--k:${RC[r] || (r === "合格" ? "#1e9e57" : "#e0663a")}">${e(r)}</span>`;
const go = v => { view = v; if (v === "master") M = null; if (v === "qa") QA = null; if (v === "backup") BK = null; render(); };
const openD = (h, wide = false, kind = "other") => { const d = $("#dlg"); d.className = wide ? "wide" : ""; d.innerHTML = h; dlgKind = kind; if (!d.open) d.showModal(); };
const cl = () => { if (dlgKind !== "force") $("#dlg").close(); };
const userOpts = role => [...new Set(D.users.filter(u => !role || u.role === role).map(u => u.name))].map(n => `<option value="${e(n)}">`).join("");
const fmtDate = d => d ? d.slice(0, 10).replace(/(\d+)-(\d+)-(\d+)/, "$1年$2月$3日") : "－";
const roundInfo = c => `第${c.round_no}回${c.sendbacks ? `<small class="red">（差し戻し${c.sendbacks}回）</small>` : ""}`;
const bars = (a, f) => {
  const m = Math.max(...a.map(x => x[1]), 1), k = ["#2f7bf0", "#18a8d8", "#6366f1", "#14b8a6", "#0ea5e9", "#8b5cf6"];
  return `<div class="chart">${a.map((x, i) => `<div class="col">${f(x[1])}<div class="bar" style="height:${x[1] / m * 78}%;background:${KC[x[0]] || k[i % 6]}"></div></div>`).join("")}</div><div class="lab">${a.map(x => `<span>${e(x[0])}</span>`).join("")}</div>`;
};
const prog = c => { const tot = c.cnt_ok + c.cnt_ng + c.cnt_un + c.cnt_na, done = tot - c.cnt_un; return `<div title="確認済 ${done}/${tot}（NG ${c.cnt_ng}）" style="display:flex;gap:6px;align-items:center"><div class="prog"><i style="width:${tot ? done / tot * 100 : 0}%;${c.cnt_ng ? "background:#d93025" : ""}"></i></div><small>${done}/${tot}</small></div>`; };
function nextHint(c) {
  const roles = new Set(Object.entries(D.transitions).filter(([k]) => k.startsWith(c.status + "→")).flatMap(([, v]) => v));
  return roles.size ? `次の操作：${[...roles].join("・")}` : "";
}
function canAct(c, to) {
  if (!canT(c.status, to)) return false;
  if (c.status === "検品中" && ["出荷承認待ち", "差し戻し"].includes(to) && (!isInspector(c) || D.me.name === c.engineer)) return false;
  if (c.status === "検品依頼" && D.me.name === c.engineer) return false;
  if (to === "出荷承認" && [c.engineer, ...names(c.inspector)].includes(D.me.name)) return false;
  return true;
}
function actBtns(c, stop = true) {
  const b = (ACTIONS[c.status] || []).filter(([to]) => canAct(c, to))
    .map(([to, l, k]) => `<button class="${k}" onclick="${stop ? "event.stopPropagation();" : ""}act(${c.id},'${to}')">${l}</button>`).join(" ");
  return b || `<small class="mu">${e(nextHint(c))}</small>`;
}

async function load() {
  try { D = await api("/api/bootstrap", {quiet: true}); } catch (_) { return; }
  rev = D.rev; QA = null;
  applyLogo(D.logo_ver);
  $("#login").style.display = "none";
  render();
  if (D.me.must_change) openPwForce();
}

/* ---------- 他端末の更新を自動反映 ---------- */
function setLive(ok) { const l = $("#live"); l.className = ok ? "on" : "off"; l.title = ok ? `自動更新中（${POLL_MS / 1000}秒ごと）` : "サーバに接続できません"; }
async function poll() {
  if (polling || !D.me || document.hidden) return;
  polling = true;
  try {
    const r = await fetch("/api/rev", {cache: "no-store"});
    if (r.status === 401) { let j = {}; try { j = await r.json(); } catch (_) { /* */ } showLogin(j.error); return; }
    if (!r.ok) { setLive(false); return; }
    setLive(true);
    const j = await r.json();
    if (j.rev !== rev) await remoteUpdate();
  } catch (_) { setLive(false); } finally { polling = false; }
}
async function remoteUpdate() {
  const a = document.activeElement;
  if (a && $("#view").contains(a) && /INPUT|SELECT|TEXTAREA/.test(a.tagName)) return;   // 入力中は次回に反映
  D = await api("/api/bootstrap", {quiet: true});
  rev = D.rev; QA = null; BK = null;
  applyLogo(D.logo_ver);
  render();
  const l = D.log[0];
  if (l && l.user !== D.me.name) toast(`🔄 ${l.user}：${l.message}`);
  if ($("#dlg").open && dlgKind === "detail" && cur) {
    if (!C(cur.case.id)) { $("#dlg").close(); toast("表示中の案件は他の端末で削除されました。", true); return; }
    const fresh = await api("/api/cases/" + cur.case.id, {quiet: true});
    if (JSON.stringify(fresh) === curSnap) return;
    if (!dirty) { cur = fresh; curSnap = JSON.stringify(fresh); drawDet(); return; }
    const b = $("#updBanner");
    if (b) b.style.display = "flex";
  }
}
setInterval(poll, POLL_MS);
document.addEventListener("visibilitychange", () => { if (!document.hidden) poll(); });
window.addEventListener("focus", poll);

/* ---------- ログイン・パスワード ---------- */
function showLogin(msg) {
  D.me = null; if ($("#dlg").open) { dlgKind = ""; $("#dlg").close(); }
  $("#ship").style.display = "none";
  $("#login").style.display = "flex"; $("#lwn").textContent = msg && msg !== "ログインしてください。" ? msg : "";
  setTimeout(() => $("#lid").focus(), 50);
}
async function doLogin(ev) {
  ev.preventDefault();
  $("#lwn").textContent = "";
  try {
    await api("/api/login", {method: "POST", body: {login_id: $("#lid").value, password: $("#lpw").value}, quiet: true});
    $("#lpw").value = ""; view = "dash"; await load(); toast(`${D.me.name}さんがログインしました。`);
  } catch (x) { $("#lwn").textContent = x.message; const b = $(".lbox"); b.classList.remove("shake"); void b.offsetWidth; b.classList.add("shake"); }
}
async function logout() { await api("/api/logout", {method: "POST"}); showLogin(); }
const pwFields = () => `<label>現在のパスワード</label><input id="pc" type="password" autocomplete="current-password">
<label>新しいパスワード（8文字以上・英字と数字を含む）</label><input id="pn" type="password" autocomplete="new-password">
<label>新しいパスワード（確認）</label><input id="pn2" type="password" autocomplete="new-password"><div id="pwn" class="warn"></div>`;
function openMe() {
  openD(`<h3>👤 ${e(D.me.name)}（${e(D.me.role)}）</h3><p class="mu">ログインID：${e(D.me.login_id)}　／　${D.idle_min}分間操作がないと自動でログアウトします。</p>
  <b>パスワード変更</b>${pwFields()}
  <p class="right"><button class="s" onclick="chgPw()">パスワード変更</button></p>
  <p class="right"><button class="r" onclick="logout()">ログアウト</button> <button class="s" onclick="cl()">閉じる</button></p>`);
}
function openPwForce() {
  openD(`<h3>🔒 パスワードの変更</h3><p>初回ログイン（または管理者による再設定）のため、パスワードを変更してください。変更するまで他の操作はできません。</p>${pwFields()}
  <p class="right"><button class="s" onclick="logout()">ログアウト</button> <button class="b" onclick="chgPw()">変更する</button></p>`, false, "force");
}
async function chgPw() {
  if ($("#pn").value !== $("#pn2").value) { $("#pwn").textContent = "新しいパスワードが一致しません。"; return; }
  try { await api("/api/password", {method: "POST", body: {current: $("#pc").value, new: $("#pn").value}, quiet: true}); }
  catch (x) { $("#pwn").textContent = x.message; return; }
  dlgKind = ""; $("#dlg").close(); toast("パスワードを変更しました。"); load();
}
$("#dlg").addEventListener("cancel", ev => { if (dlgKind === "force") ev.preventDefault(); });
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
  $("#usr").textContent = `👤 ${D.me.name}（${D.me.role}）`;
  $("#menu").innerHTML = MENU.filter(m => !m[2] || isAdmin()).map(m =>
    `<button class="${m[0] == "login" ? "lg" : view == m[0] ? "on" : ""}" onclick="${m[0] == "login" ? "logout()" : `go('${m[0]}')`}">${m[1]}${m[0] == "appr" && n ? `<span class="bdg">${n}</span>` : ""}</button>`).join("");
  const sb = D.cases.filter(c => c.status == "差し戻し").length, da = dueAlerts().length, ov = D.tasks.filter(over).length;
  const notes = [[`承認待ちが${n}件あります。`, "appr", n], [`差し戻しが${sb}件あります。`, "cases", sb],
    [`納期アラート（${D.alert_days}日以内・超過）が${da}件あります。`, "dash", da], [`期限切れのタスクが${ov}件あります。`, "tasks", ov]];
  $("#nl").innerHTML = notes.map(x => `<div onclick="go('${x[1]}')">🔔 ${x[0]}</div>`).join("");
  $("#bellN").textContent = notes.filter(x => x[2]).length;
  if (["master", "users", "backup", "settings", "archive"].includes(view) && !isAdmin()) view = "dash";
  const V = {dash: vDash, cases: vCases, tasks: vTasks, appr: vAppr, qa: vQa, master: vMaster, users: vUsers,
    backup: vBackup, settings: vSettings, archive: vArchive}[view];
  $("#view").innerHTML = (V || vRep)(cs, ts, n);
}
function vDash(cs, ts, n) {
  const hr = new Date().getHours(), al = dueAlerts();
  return `<div class="hello">${e(D.me.name)}さん、${hr < 11 ? "おはようございます" : hr < 18 ? "こんにちは" : "お疲れさまです"}。　${new Date().toLocaleDateString("ja-JP", {year: "numeric", month: "long", day: "numeric", weekday: "long"})}</div>
<div class="grid"><div class="card" style="--c:#2f7bf0"><h3>状況</h3>${ST.map(s => `${tag(s)} <b>${D.cases.filter(c => c.status == s).length}件</b><br>`).join("")}</div>
<div class="card" style="--c:#18a8d8"><h3>受注金額</h3><div class="big">${yen(D.cases.reduce((a, c) => a + c.amount, 0))}</div></div>
<div class="card" style="--c:#f0a020"><h3>承認待ちの件数</h3><div class="big">${n}件</div></div>
<div class="card" style="--c:#d93025"><h3>納期アラート</h3><div class="big ${al.length ? "red" : ""}">${al.length}件</div><small class="mu">出荷予定日まで${D.alert_days}日以内・超過で未承認</small></div></div>
${al.length ? `<div class="card alert"><h3>⚠ 納期アラート（出荷予定日が近い・過ぎている未承認の案件）</h3><div class="wrap"><table><tbody>${al.map(c => {
    const dd = Math.round((new Date(c.due_date) - new Date(today)) / 864e5);
    return `<tr class="row" onclick="det(${c.id})"><td><b class="${dd < 0 ? "red" : ""}">${dd < 0 ? `${-dd}日超過` : dd == 0 ? "本日" : `あと${dd}日`}</b></td><td>${e(c.customer)}</td><td>${e(c.system)}</td><td>${c.due_date}</td><td>${tag(c.status)}</td><td>${e(c.engineer)}／${e(c.inspector) || "－"}</td><td>${actBtns(c)}</td></tr>`;
  }).join("")}</tbody></table></div></div>` : ""}
<div class="card"><h3>状況ごとの金額</h3>${bars(ST.map(s => [s, D.cases.filter(c => c.status == s).reduce((a, c) => a + c.amount, 0)]), v => `<small>${yen(v)}</small>`)}</div>
<div class="card"><h3>最近のアクティビティ</h3>${D.log.slice(0, 8).map(l => `<div>・${e(l.message)} <small class="mu">（${e(l.user)}　${e(l.ts)}）</small></div>`).join("")}</div>`;
}
const CASE_COLS = [["customer", "お客様名"], ["system", "システム名"], ["sales", "担当営業"], ["engineer", "担当システム"], ["inspector", "品質サポート担当"],
  ["amount", "見込み金額"], ["priority", "優先度"], ["order_date", "受注日"], ["due_date", "出荷予定日"], ["status", "状況"]];
let lastList = [];
function vCases(cs) {
  const T = CASE_COLS, Vv = (c, x) => x == "priority" ? PR[c.priority] : c[x];
  const fl = cs.filter(c => T.every(([x]) => !F[x] || String(c[x]).includes(F[x]))).sort((a, b) => (Vv(a, S.k) > Vv(b, S.k) ? 1 : Vv(a, S.k) < Vv(b, S.k) ? -1 : 0) * S.d);
  lastList = fl;
  return `<div class="filt">${T.map(([x, l]) => x == "priority" || x == "status"
    ? `<select onchange="F.${x}=this.value;render()"><option value="">${l}：すべて</option>${(x == "priority" ? Object.keys(PR) : ST).map(o => `<option ${F[x] == o ? "selected" : ""}>${o}</option>`).join("")}</select>`
    : x == "amount" ? "" : `<input placeholder="${l}" value="${e(F[x] || "")}" onchange="F.${x}=this.value;render()">`).join("")}<button class="s" onclick="F={};render()">クリア</button><span class="sp"></span><button class="s" onclick="exportCsv()">📥 CSV出力（${fl.length}件）</button></div>
<div class="wrap"><table><thead><tr>${T.map(([x, l]) => ["amount", "priority", "order_date", "due_date", "status"].includes(x)
    ? `<th class="so" onclick="S.d=S.k=='${x}'?-S.d:1;S.k='${x}';render()">${l}${S.k == x ? S.d > 0 ? "▲" : "▼" : "↕"}</th>` : `<th>${l}</th>`).join("")}<th>検品回数</th><th>チェック</th><th>操作</th></tr></thead><tbody>
${fl.map(c => `<tr class="row" onclick="det(${c.id})"><td>${e(c.customer)}</td><td>${e(c.system)}</td><td>${e(c.sales)}</td><td>${e(c.engineer)}</td><td>${e(c.inspector) || "－"}</td><td>${yen(c.amount)}</td><td>${c.priority}</td><td>${c.order_date}</td><td class="${c.status != "出荷承認" && c.due_date < today ? "red" : ""}">${c.due_date}</td><td>${tag(c.status)}</td><td>${roundInfo(c)}</td><td>${prog(c)}</td><td>${actBtns(c)}</td></tr>`).join("") || `<tr><td colspan=13>該当する案件はありません。</td></tr>`}</tbody></table></div>`;
}
function exportCsv() {
  const head = [...CASE_COLS.map(x => x[1]), "検品回数", "差し戻し回数", "チェックOK", "チェックNG", "チェック未確認", "プログラム数", "プログラムOK", "承認者", "承認年月日", "特記事項", "不具合内容"];
  const q = v => `"${String(v ?? "").replace(/"/g, '""')}"`;
  const rows = lastList.map(c => [...CASE_COLS.map(([x]) => c[x]), c.round_no, c.sendbacks, c.cnt_ok, c.cnt_ng, c.cnt_un, c.prog_total, c.prog_ok, c.approver, c.approved_date, c.notes, c.defect]);
  const csv = "﻿" + [head, ...rows].map(r => r.map(q).join(",")).join("\r\n");
  const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([csv], {type: "text/csv"}));
  a.download = `案件一覧_${today.replace(/-/g, "")}.csv`; a.click(); URL.revokeObjectURL(a.href);
}
function vTasks(cs, ts) {
  return `<div class="kan">${ST.map(s => { const l = ts.filter(t => t.status == s); return `<div style="--k:${KC[s]}"><h3>${s}（${l.length}）</h3>${l.map(t => { const c = C(t.case_id);
    return `<div class="t ${over(t) ? "over" : ""}"><b>${e(t.customer)}</b><br>${e(t.system)}　<small>${roundInfo(c)}</small><br>${e(t.name)}／担当：${e(t.engineer)}<br>期限：${t.due_date || "－"}${over(t) ? " ⚠期限切れ" : ""}<div class="a">${actBtns(c)}<button class="s" onclick="det(${t.case_id})">詳細</button></div></div>`; }).join("")}</div>`; }).join("")}</div>`;
}
function vAppr(cs) {
  const st = tab == "a" ? "出荷承認" : "出荷承認待ち", l = cs.filter(c => c.status == st);
  return `<div class="tabs">${[["p", "承認待ち", "出荷承認待ち"], ["a", "承認済", "出荷承認"]].map(([t, x, s]) => `<button class="${t == tab ? "on" : ""}" onclick="tab='${t}';render()">${x}（${D.cases.filter(c => c.status == s).length}）</button>`).join("")}</div>
${tab == "p" && !hasRole("承認者") ? `<p class="hint">承認・差し戻しは承認者（上長）が行います。</p>` : ""}
<div class="wrap"><table><thead><tr><th>お客様名</th><th>システム名</th><th>担当システム</th><th>品質サポート担当</th><th>見込み金額</th><th>出荷予定日</th><th>検品回数</th><th>状況</th><th>承認者</th><th>承認年月日</th><th></th></tr></thead><tbody>
${l.map(c => `<tr class="row" onclick="det(${c.id})"><td>${e(c.customer)}</td><td>${e(c.system)}</td><td>${e(c.engineer)}</td><td>${e(c.inspector)}</td><td>${yen(c.amount)}</td><td>${c.due_date}</td><td>${roundInfo(c)}</td><td>${tag(c.status)}</td><td>${e(c.approver) || "－"}</td><td>${c.approved_date || "－"}</td><td>${actBtns(c)}${c.status == "出荷承認" ? ` <button class="b" onclick="event.stopPropagation();openShip(${c.id})">出荷許可書</button>` : ""}</td></tr>`).join("") || `<tr><td colspan=11>該当する案件はありません。</td></tr>`}</tbody></table></div>`;
}
function vRep() {
  view = "rep";
  const r = {}; D.cases.forEach(c => r[c.sales] = (r[c.sales] || 0) + c.amount);
  const a = Object.entries(r).sort((x, y) => y[1] - x[1]);
  return `<div class="card"><h3>直近6か月の受注金額推移（受注日ベース）</h3>${bars(D.sales, v => `<small>${(v / 1e4).toLocaleString("ja-JP")}万円</small>`)}</div>
<div class="card"><h3>担当営業ごとの受注金額ランキング</h3>${a.map((x, i) => `<div class="rank"><b>${i + 1}位</b><span style="width:48px">${e(x[0] || "未設定")}</span><div class="bar" style="width:${x[1] / a[0][1] * 50}%;background:${["#2f7bf0", "#18a8d8", "#6366f1"][i % 3]}"></div>${yen(x[1])}</div>`).join("")}</div>
<div class="card"><h3>状況ごとの件数</h3>${bars(ST.map(s => [s, D.cases.filter(c => c.status == s).length]), v => `<small>${v}件</small>`)}</div>`;
}

/* ---------- 削除済み案件（管理者） ---------- */
function vArchive() {
  const cases = D.archived_cases || [];
  return `<div class="card"><h3>削除済み案件</h3>
<p class="small mu">削除した案件はここに保管され、通常の一覧・集計には表示されません。案件の履歴・添付ファイルは保持されます。管理者はいつでも復元できます。</p>
<div class="wrap"><table><thead><tr><th>削除日時</th><th>削除者</th><th>お客様名</th><th>システム名</th><th>削除時の状況</th><th></th></tr></thead><tbody>
${cases.map(c => `<tr><td>${e(c.deleted_at)}</td><td>${e(c.deleted_by)}</td><td>${e(c.customer)}</td><td>${e(c.system)}</td><td>${tag(c.status)}</td><td><button class="b" onclick="restoreCase(${c.id})">復元</button></td></tr>`).join("") || `<tr><td colspan=6 class="mu">削除済み案件はありません。</td></tr>`}
</tbody></table></div></div>`;
}
async function restoreCase(id) {
  const c = (D.archived_cases || []).find(x => x.id === id);
  if (!c || !confirm(`案件「${c.system}」を通常の一覧に復元しますか？`)) return;
  await api(`/api/cases/${id}/restore`, {method: "POST"});
  await refresh(`案件「${c.system}」を復元しました。`);
}

/* ---------- 品質分析 ---------- */
function vQa() {
  if (!QA) { api("/api/analytics").then(j => { QA = j; if (view == "qa") render(); }); return `<p class="mu">集計しています…</p>`; }
  const s = QA.summary, pct = v => v == null ? "－" : v + "%", dd = v => v == null ? "－" : v + "日";
  const mx = Math.max(1, ...QA.monthly.map(m => m[1] + m[2])), nmx = Math.max(1, ...QA.ng_items.map(x => x[1]));
  const grp = (t, rows, lab) => `<div class="card"><h3>${t}</h3><table><thead><tr><th>${lab}</th><th>検品回数</th><th>差し戻し</th><th>差し戻し率</th></tr></thead><tbody>${rows.map(r => `<tr><td>${e(r[0])}</td><td>${r[1]}</td><td>${r[2]}</td><td>${r[1] ? Math.round(r[2] / r[1] * 100) : 0}%</td></tr>`).join("") || `<tr><td colspan=4>データがありません。</td></tr>`}</tbody></table></div>`;
  return `<div class="grid">
<div class="card" style="--c:#2f7bf0"><h3>検品回数（判定済み）</h3><div class="big">${s.rounds}回</div><small class="mu">合格 ${s.pass}／差し戻し ${s.sendback}</small></div>
<div class="card" style="--c:#e0663a"><h3>差し戻し率</h3><div class="big">${pct(s.sendback_rate)}</div></div>
<div class="card" style="--c:#1e9e57"><h3>一発合格率（第1回で合格）</h3><div class="big">${pct(s.first_pass_rate)}</div></div>
<div class="card" style="--c:#18a8d8"><h3>平均検品日数</h3><div class="big">${dd(s.avg_inspect_days)}</div><small class="mu">検品開始〜判定</small></div>
<div class="card" style="--c:#6366f1"><h3>平均リードタイム</h3><div class="big">${dd(s.avg_lead_days)}</div><small class="mu">検品依頼〜出荷承認</small></div></div>
<div class="card"><h3>月別の判定結果（直近6か月）</h3><div class="chart">${QA.monthly.map(m => `<div class="col"><small>${m[1] + m[2] ? `差戻 ${Math.round(m[2] / (m[1] + m[2]) * 100)}%` : ""}</small><div class="stack" style="height:${(m[1] + m[2]) / mx * 78}%"><i style="flex:${m[2]};background:#e0663a" title="差し戻し ${m[2]}"></i><i style="flex:${m[1]};background:#1e9e57" title="合格 ${m[1]}"></i></div></div>`).join("")}</div><div class="lab">${QA.monthly.map(m => `<span>${m[0]}<br><small>合格${m[1]}／差戻${m[2]}</small></span>`).join("")}</div>
<p class="small mu"><span class="dot" style="background:#1e9e57"></span>合格　<span class="dot" style="background:#e0663a"></span>差し戻し</p></div>
<div class="card"><h3>NGが多いチェック項目・プログラム（ワースト10）</h3>${QA.ng_items.map((x, i) => `<div class="rank"><b style="width:34px">${i + 1}位</b><span class="nglab">${e(x[0])}</span><div class="bar" style="width:${x[1] / nmx * 30}%;background:#e0663a"></div><b>${x[1]}回</b></div>`).join("") || `<p class="mu">NGの記録はまだありません。</p>`}
<p class="small mu">※ 開発工程の重点確認ポイント（簡易デバッグで見落としやすい項目）の把握に活用してください。</p></div>
<div class="grid2">${grp("担当システム（作成者）別", QA.by_engineer, "担当システム")}${grp("品質サポート担当別", QA.by_inspector, "品質サポート担当")}</div>
<div class="card"><h3>最近の差し戻し</h3>${QA.recent.map(r => `<div class="t"><b>${e(r.customer)}／${e(r.system)}</b>　第${r.round_no}回　<small class="mu">${e(r.ts)}　${e(r.inspector)}</small><div class="defect">${e(r.defect)}</div></div>`).join("") || `<p class="mu">差し戻しはありません。</p>`}</div>`;
}

/* ---------- 案件 新規作成・基本情報 ---------- */
function caseForm(c = {}, can = () => true) {
  const dis = f => can(f) ? "" : "disabled";
  const i = (id, l, v = "", t = "text", extra = "") => `<div><label>${l}</label><input id="f_${id}" type="${t}" value="${e(v)}" ${extra} ${dis(id)}></div>`;
  return `<div class="fg">${i("customer", "お客様名 ※", c.customer)}${i("system", "システム名 ※", c.system)}
${i("sales", "担当営業", c.sales, "text", "list='dl_sales'")}${i("engineer", "担当システム（作成者）", c.engineer, "text", "list='dl_eng'")}
${i("inspector", "品質サポート担当（複数の場合は「、」区切り）", c.inspector, "text", "list='dl_qa'")}${i("amount", "見込み金額", c.amount ?? "", "number")}
<div><label>優先度</label><select id="f_priority" ${dis("priority")}>${["高", "中", "低"].map(p => `<option ${p == (c.priority || "中") ? "selected" : ""}>${p}</option>`).join("")}</select></div>
<div><label>対象ソフト種別</label><select id="f_soft_type" ${dis("soft_type")}>${D.soft_types.map(p => `<option ${p == (c.soft_type || D.soft_types[0]) ? "selected" : ""}>${p}</option>`).join("")}</select></div>
${i("order_date", "受注日", c.order_date ?? today, "date")}${i("due_date", "出荷予定日", c.due_date ?? iso(30), "date")}
${c.id ? `<div><label>承認者</label><input value="${e(c.approver || "－")}" readonly></div>` : ""}
${i("version", "バージョン・ビルド日時", c.version)}
<div class="full"><label>特記事項（カスタマイズ箇所・検証時の注意点）</label><textarea id="f_notes" rows="2" ${dis("notes")}>${e(c.notes)}</textarea></div>
${c.id ? `<div class="full"><label>不具合内容（差し戻し理由）</label><textarea id="f_defect" rows="2" ${dis("defect")}>${e(c.defect)}</textarea></div>` : ""}</div>
<datalist id="dl_sales">${userOpts("営業")}</datalist><datalist id="dl_eng">${userOpts("システム開発")}</datalist><datalist id="dl_qa">${userOpts("品質サポート")}</datalist>`;
}
const readForm = () => Object.fromEntries(["customer", "system", "sales", "engineer", "inspector", "amount", "priority", "soft_type", "order_date", "due_date", "version", "notes", "defect"]
  .filter(k => $("#f_" + k)).map(k => [k, $("#f_" + k).value]));
function openNew() {
  if (!hasRole("営業", "システム開発")) { toast("案件の登録（検品依頼）は営業・システム開発が行います。", true); return; }
  openD(`<h3>案件の新規作成（検品依頼）</h3>${caseForm({engineer: D.me.role == "システム開発" ? D.me.name : "", sales: D.me.role == "営業" ? D.me.name : ""})}
<p class="small mu">※ 登録すると状況は「検品依頼」になり、品質サポートへ通知されます。品質サポート担当は空欄でも構いません（検品開始時に設定されます）。</p><div id="wn" class="warn"></div>
<p class="right"><button class="s" onclick="cl()">キャンセル</button> <button class="b" onclick="add()">登録</button></p>`, true);
}
async function add() {
  const v = readForm();
  if (!v.customer.trim() || !v.system.trim()) { $("#wn").textContent = "お客様名とシステム名を入力してください。"; return; }
  try { const r = await api("/api/cases", {method: "POST", body: v, quiet: true}); dlgKind = ""; toast(`案件「${v.system}」を登録しました。プログラム確認には初期リストを登録しています。内容を確認・編集してください。`); await load(); await det(r.id, "prog"); showMails(r.mails, r.id); }
  catch (x) { $("#wn").textContent = x.message; }
}

/* ---------- 状況の変更 ---------- */
async function act(id, to) {
  const c = C(id), from = c.status;
  if (to === "出荷承認") return openAp(id);
  if (from === "出荷承認") return unap(id);
  if (to === "差し戻し") return openSendback(id);
  const msg = to === "検品依頼" ? (from === "差し戻し" ? "修正が完了したので再検品を依頼します。\nチェックシートは次の検品回としてリセットされます（今回の結果は検品履歴に残ります）。よろしいですか？" : "検品依頼に戻しますか？")
    : to === "出荷承認待ち" ? "合格として上長へ承認を回付します。よろしいですか？"
      : from === "出荷承認待ち" ? "今回の判定を取り消して再検品しますか？" : null;
  if (msg && !confirm(msg)) return;
  const back = $("#dlg").open && dlgKind === "detail";
  const r = await api(`/api/cases/${id}/status`, {method: "POST", body: {status: to}});
  await refresh(`「${c.system}」を「${to}」にしました。`);
  showMails(r.mails, back ? id : 0);
}
async function openSendback(id) {
  const back = $("#dlg").open && dlgKind === "detail";
  const d = await api("/api/cases/" + id), c = d.case;
  const ng = [...d.checks.filter(k => k.result === "NG").map(k => `No.${k.no} ${k.category.split("｜").pop()}：${k.remarks || k.item}`),
    ...d.programs.filter(p => p.result === "NG").map(p => `プログラム「${p.name}」：${p.remarks || "NG"}`)];
  const def = c.defect || ng.join("\n");
  openD(`<h3>差し戻し：${e(c.customer)}／${e(c.system)}</h3><p class="small">担当システム（${e(c.engineer)}）・担当営業（${e(c.sales)}）へ差し戻し通知を送ります。</p>
<label>不具合内容・発生条件（必須）</label><textarea id="sbd" rows="6">${e(def)}</textarea><div id="wn" class="warn"></div>
<p class="right"><button class="s" onclick="${back ? `det(${id})` : "cl()"}">キャンセル</button> <button class="r" onclick="doSendback(${id},${back})">差し戻す</button></p>`);
}
async function doSendback(id, back) {
  const d = $("#sbd").value.trim();
  if (!d) { $("#wn").textContent = "不具合内容を入力してください。"; return; }
  let r;
  try { r = await api(`/api/cases/${id}/status`, {method: "POST", body: {status: "差し戻し", defect: d}, quiet: true}); }
  catch (x) { $("#wn").textContent = x.message; return; }
  if (back) { await load(); await det(id); toast("差し戻しました。"); } else { cl(); await refresh("差し戻しました。"); }
  showMails(r.mails, back ? id : 0);
}
function openAp(id) {
  const c = C(id), back = $("#dlg").open && dlgKind === "detail";
  openD(`<h3>出荷承認</h3><p>${e(c.customer)}／${e(c.system)}　${tag(c.status)}　${roundInfo(c)}</p>
<p class="small">品質チェック結果：OK ${c.cnt_ok}／NG ${c.cnt_ng}／未確認 ${c.cnt_un}／対象外 ${c.cnt_na}${c.prog_total ? `　プログラム ${c.prog_ok}/${c.prog_total}本 OK` : ""}</p>
<label>承認者氏名（ログインユーザー）</label><input value="${e(D.me.name)}" readonly><label>承認年月日</label><input id="ad" type="date" value="${today}"><div id="wn" class="warn"></div>
<p class="small mu">承認すると出荷許可書（PDF）を添付して、担当営業・担当システム・品質サポート担当へ通知します。</p>
<p class="right"><button class="s" onclick="${back ? `det(${id})` : "cl()"}">キャンセル</button> <button class="g" onclick="ap(${id},${back})">承認する</button></p>`);
}
async function ap(id, back) {
  const d = $("#ad");
  if (!d.value.trim()) { $("#wn").textContent = "承認年月日を入力してください。"; d.classList.add("shake"); return; }
  let r;
  try { r = await api(`/api/cases/${id}/approve`, {method: "POST", body: {date: d.value}, quiet: true}); }
  catch (x) { $("#wn").textContent = x.message; return; }
  if (back) { await load(); await det(id); } else { cl(); await refresh(); }
  toast(`「${C(id).system}」を出荷承認しました。`);
  showMails(r.mails, back ? id : 0);
}
async function unap(id) { if (!confirm("出荷承認を取り消して「出荷承認待ち」に戻しますか？")) return; await api(`/api/cases/${id}/unapprove`, {method: "POST"}); await refresh(`「${C(id).system}」の承認を取り消しました。`); }

/* ---------- 案件詳細 ---------- */
async function det(id, t) { cur = await api("/api/cases/" + id); curSnap = JSON.stringify(cur); dirty = false; if (t) dtab = t; drawDet(); }
$("#dlg").addEventListener("input", () => { dirty = true; });
$("#dlg").addEventListener("change", ev => { if (!ev.target.closest("#updBanner")) dirty = true; });
$("#dlg").addEventListener("close", () => { dirty = false; });
function drawDet() {
  const c = cur.case, locked = LOCKED.includes(c.status), shipped = c.status === "出荷承認";
  const canF = f => !locked && hasRole(...fieldRoles(f));
  const canCk = c.status === "検品中" && hasRole("品質サポート") && isInspector(c);
  const canPs = ["検品依頼", "検品中", "差し戻し"].includes(c.status) && hasRole("営業", "システム開発", "品質サポート");
  const tabs = [["info", "基本情報・状況"], ["check", `チェックシート（NG ${c.cnt_ng}／未確認 ${c.cnt_un}）`], ["prog", `プログラム確認（${c.prog_ok}/${c.prog_total}）`],
    ["files", `添付・タスク（${cur.attachments.length}）`], ["hist", `検品履歴（${cur.rounds.length}）`], ["chg", "変更履歴"], ["mail", `メール通知（${cur.notifications.length}）`]];
  const lockMsg = locked ? `<div class="lock">🔒 ${shipped ? "出荷承認済みのため変更できません（変更が必要な場合は承認者が承認取消）。" : "出荷承認待ちのため変更できません（変更が必要な場合は差し戻し、または再検品）。"}</div>` : "";
  let b = "";
  if (dtab == "info") {
    const anyF = ["customer", "inspector", "defect"].some(canF);
    b = `${lockMsg}${c.status == "差し戻し" && c.defect ? `<div class="defect">⚠ 不具合内容：${e(c.defect)}</div>` : ""}
<div class="actions"><b>操作：</b>${actBtns(c, false)}</div>
<p class="mu small">流れ：検品依頼 →（品質サポート）検品中 → 合格：出荷承認待ち ／ NG：差し戻し →（上長）出荷承認 → 出荷許可書・通知</p>
${caseForm(c, canF)}<p class="right">${isAdmin() && shipped ? `<button class="r" onclick="delCase()">削除</button> ` : ""}${anyF ? `<button class="b" onclick="saveCase()">基本情報を保存</button>` : ""}</p>`;
  } else if (dtab == "check") {
    let sec = "";
    b = `<div class="sum"><b>集計</b>${RES.map(r => `<span class="tag" style="--k:${RC[r]}">${r}: ${cur.checks.filter(k => k.result == r).length} 件</span>`).join("")}
<span class="sp"></span>${canCk ? `<button class="s" onclick="allOk()">検品項目の未確認をOKにする</button>` : ""}<a class="s" style="text-decoration:none" href="/api/cases/${c.id}/checks.xlsx">📥 Excel出力</a></div>
${canCk ? "" : `<p class="hint">チェックシートは「検品中」の間、この案件の品質サポート担当が入力できます。C区分（承認出荷）は業務操作に合わせて自動記録されます。</p>`}
<div class="wrap" style="max-height:50vh;overflow:auto"><table class="ck"><thead><tr><th>No</th><th>チェック区分</th><th>確認項目</th><th>判定</th><th>確認日・担当</th><th>備考・不具合内容</th></tr></thead><tbody>
${cur.checks.map((k, i) => { const s = k.category.split("｜")[0], hd = s != sec ? `<tr class="sec"><td colspan=6>${e(s)}</td></tr>` : ""; sec = s;
      const dis = canCk ? "" : "disabled";
      return hd + `<tr><td>${k.no}</td><td>${e(k.category.split("｜")[1] || k.category)}${k.auto_key ? ' <small class="mu" title="業務操作で自動記録">⚙</small>' : ""}</td><td class="it">${e(k.item)}</td>
<td><select class="res-${k.result}" onchange="ckSet(${i},'result',this.value)" ${dis}>${RES.map(r => `<option ${r == k.result ? "selected" : ""}>${r}</option>`).join("")}</select></td>
<td><input value="${e(k.checked)}" onchange="ckSet(${i},'checked',this.value)" style="min-width:140px" ${dis}></td><td><input value="${e(k.remarks)}" onchange="ckSet(${i},'remarks',this.value)" style="min-width:200px" ${dis}></td></tr>`; }).join("")}</tbody></table></div>
${canCk ? `<p class="right"><button class="b" onclick="saveChecks()">チェックシートを保存</button></p>` : ""}`;
  } else if (dtab == "prog") {
    const P = cur.programs, dS = canPs ? "" : "disabled", dR = canCk ? "" : "disabled";
    b = `<div class="sum"><b>プログラムメニューリスト</b>${RES.map(r => `<span class="tag" style="--k:${RC[r]}">${r}: ${P.filter(p => (p.result || "未確認") == r).length}</span>`).join("")}<span class="sp"></span>
${canCk ? `<button class="s" onclick="progAllOk()">未確認をすべてOKにする</button>` : ""}</div>
<p class="hint">チェック項目6「メニューリストに記載された全プログラムが起動・遷移できるか」を1本ずつ確認します。新規案件には初期リスト（販売管理・マスタ・月次）を登録しています。実際の納入対象に合わせて追加・編集・削除してください。${canPs ? "" : "（一覧の編集は検品依頼・検品中・差し戻しの間、営業・システム開発・品質サポートが行えます）"}${canCk ? "" : "　判定は検品中に品質サポート担当が入力します。"}</p>
<div class="wrap" style="max-height:42vh;overflow:auto"><table class="ck"><thead><tr><th>No</th><th>メニュー</th><th>プログラム名</th><th>区分</th><th>判定</th><th>確認日・担当</th><th>備考</th><th></th></tr></thead><tbody>
${P.map((p, i) => `<tr><td>${i + 1}</td><td><input value="${e(p.menu)}" onchange="pSet(${i},'menu',this.value)" ${dS}></td><td><input value="${e(p.name)}" onchange="pSet(${i},'name',this.value)" ${dS} style="min-width:160px"></td>
<td><input value="${e(p.ptype)}" onchange="pSet(${i},'ptype',this.value)" ${dS} list="dl_pt" style="width:110px"></td>
<td><select class="res-${p.result || "未確認"}" onchange="pSet(${i},'result',this.value)" ${dR}>${RES.map(r => `<option ${r == (p.result || "未確認") ? "selected" : ""}>${r}</option>`).join("")}</select></td>
<td><input value="${e(p.checked)}" onchange="pSet(${i},'checked',this.value)" ${dR} style="min-width:130px"></td><td><input value="${e(p.remarks)}" onchange="pSet(${i},'remarks',this.value)" ${dR} style="min-width:160px"></td>
<td>${canPs ? `<button class="s" onclick="cur.programs.splice(${i},1);dirty=true;drawDet()">✕</button>` : ""}</td></tr>`).join("") || `<tr><td colspan=8 class="mu">プログラムが登録されていません。</td></tr>`}</tbody></table></div>
<datalist id="dl_pt"><option value="パッケージ"><option value="カスタマイズ"></datalist>
${canPs ? `<details class="imp"><summary>＋ プログラムを追加・取り込み</summary>
<p><button class="s" onclick="cur.programs.push({menu:'',name:'新しいプログラム',ptype:'',result:'未確認',checked:'',remarks:''});dirty=true;drawDet()">1行追加</button>
　Excel／CSVから取り込み：<input type="file" id="pf" accept=".xlsx,.csv,.txt" style="width:auto"> <button class="s" onclick="progImport()">取り込む</button></p>
<label>Excelからコピーして貼り付け（1行1本：メニュー［Tab］プログラム名［Tab］区分）</label><textarea id="ppaste" rows="4" placeholder="販売管理	受注入力	パッケージ"></textarea>
<p class="right"><button class="s" onclick="progPaste()">貼り付け内容を追加</button></p></details>` : ""}
${canPs || canCk ? `<p class="right"><button class="b" onclick="savePrograms()">プログラム確認を保存</button></p>` : ""}`;
  } else if (dtab == "files") {
    b = `<h4>添付ファイル（プログラムメニューリスト・仕様書など）</h4>
${cur.attachments.map(a => `<div class="t">📎 <a href="/api/attachments/${a.id}">${e(a.filename)}</a> <small class="mu">${(a.size / 1024).toFixed(1)}KB　${e(a.uploaded_by)}　${a.uploaded_at}</small> ${!shipped && (a.uploaded_by == D.me.name || isAdmin()) ? `<button class="s" style="float:right" onclick="delAtt(${a.id})">削除</button>` : ""}</div>`).join("") || `<p class="mu">添付ファイルはありません。</p>`}
${shipped ? "" : `<p><input type="file" id="upf" style="width:auto"> <button class="b" onclick="upload()">アップロード</button></p>`}
<h4>タスク</h4>${cur.tasks.map(t => `<div class="t ${over({...t, status: c.status}) ? "over" : ""}">${e(t.name)}　期限：${t.due_date || "－"}${over({...t, status: c.status}) ? " ⚠期限切れ" : ""}${shipped ? "" : `<button class="s" style="float:right" onclick="delTask(${t.id})">削除</button>`}</div>`).join("") || `<p class="mu">タスクはありません。</p>`}
${shipped ? "" : `<div class="fg"><div><label>タスク名</label><input id="tn" placeholder="例：機能確認"></div><div><label>期限</label><input id="td" type="date" value="${c.due_date}"></div></div><p class="right"><button class="b" onclick="addTask()">タスク追加</button></p>`}`;
  } else if (dtab == "hist") {
    b = cur.rounds.length ? cur.rounds.slice().reverse().map(r => {
      const ngc = r.checks.filter(k => k.result == "NG"), ngp = r.programs.filter(p => p.result == "NG");
      return `<div class="rnd ${r.result == "差し戻し" ? "ng" : "ok"}"><div><b>第${r.round_no}回</b> ${rtag(r.result)}　<small>判定：${e(r.ts)}（${e(r.judged_by)}）　品質サポート担当：${e(r.inspector) || "－"}${r.started_at ? `　検品開始：${e(r.started_at)}` : ""}</small></div>
<div class="small">チェック OK ${r.cnt_ok}／NG ${r.cnt_ng}／未確認 ${r.cnt_un}／対象外 ${r.cnt_na}${r.prog_total ? `　プログラム ${r.prog_total}本（NG ${r.prog_ng}）` : ""}</div>
${r.defect ? `<div class="defect">${e(r.defect)}</div>` : ""}
${ngc.length || ngp.length ? `<ul class="small">${ngc.map(k => `<li class="red">No.${k.no} ${e(k.item)}${k.remarks ? `：${e(k.remarks)}` : ""}</li>`).join("")}${ngp.map(p => `<li class="red">プログラム「${e(p.name)}」${p.remarks ? `：${e(p.remarks)}` : ""}</li>`).join("")}</ul>` : ""}
<details><summary class="small">この回のチェックシート全体</summary><table class="ck small"><tbody>${r.checks.map(k => `<tr><td>${k.no}</td><td>${e(k.item)}</td><td>${rtag(k.result)}</td><td>${e(k.checked)}</td><td>${e(k.remarks)}</td></tr>`).join("")}</tbody></table></details></div>`;
    }).join("") : `<p class="mu">まだ判定（合格・差し戻し）された検品はありません。現在：第${c.round_no}回</p>`;
  } else if (dtab == "chg") {
    b = `<div class="wrap" style="max-height:55vh;overflow:auto"><table class="ck"><thead><tr><th>日時</th><th>変更者</th><th>項目</th><th>変更前</th><th>変更後</th></tr></thead><tbody>
${cur.changes.map(h => `<tr><td>${e(h.ts)}</td><td>${e(h.user)}</td><td>${e(h.field)}</td><td class="old">${e(h.old)}</td><td>${e(h.new)}</td></tr>`).join("") || `<tr><td colspan=5 class="mu">変更履歴はありません。</td></tr>`}</tbody></table></div>`;
  } else {
    const ks = Object.entries(MAIL_KINDS).filter(([, s]) => s.includes(c.status)).map(([k]) => k);
    b = `<p>${ks.map(k => `<button class="${k == "差し戻し" ? "r" : k == "出荷承認" ? "g" : "b"}" onclick="notify('${k}')">✉ ${k}通知を${k == "納期アラート" ? "" : "再"}送信</button>`).join(" ")}</p>
<p class="mu small">状況の変更時には自動で通知します（${D.auto_mail ? "自動通知：有効" : "自動通知：無効"}）。SMTP：${D.smtp ? "有効（ユーザー管理で登録したメールアドレスへ送信）" : "未設定 — 通知は記録され、メールソフトで開くこともできます"}</p>
${cur.notifications.map(m => `<div class="t"><b>${e(m.subject)}</b> <small class="mu">${m.ts}　${e(m.sent_by)}　［${e(m.kind)}］</small><br><small>宛先：${e(m.to_names)} ${m.to_addrs ? `&lt;${e(m.to_addrs)}&gt;` : ""}　結果：${e(m.result)}</small><details><summary class="small">本文</summary><pre class="mail">${e(m.body)}</pre></details></div>`).join("") || `<p class="mu">通知履歴はありません。</p>`}`;
  }
  openD(`<div id="updBanner" class="upd">⚠ 他の端末でこの案件が更新されました。入力中の内容は保存されていません。
<button class="s" onclick="det(cur.case.id)">最新を表示（入力を破棄）</button></div>
<h3>${e(c.customer)}／${e(c.system)}　${tag(c.status)}　<small>${roundInfo(c)}</small></h3>
<p class="small">見込み金額：${yen(c.amount)}　担当営業：${e(c.sales)}　担当システム：${e(c.engineer)}　品質サポート担当：${e(c.inspector) || "－"}　出荷予定日：${c.due_date}${c.approved ? `　承認年月日：${c.approved_date}` : ""}</p>
<div class="tabs">${tabs.map(([k, l]) => `<button class="${k == dtab ? "on" : ""}" onclick="dtab='${k}';drawDet()">${l}</button>`).join("")}</div>${b}
<p class="right">${shipped ? `<button class="b" onclick="cl();openShip(${c.id})">出荷許可書</button> ` : ""}<button class="s" onclick="cl()">閉じる</button></p>`, true, "detail");
}
async function refresh(msg) { if (msg) toast(msg); await load(); if (cur && $("#dlg").open && dlgKind === "detail") await det(cur.case.id); }
const vbody = extra => Object.assign({version_no: cur.case.version_no}, extra);
async function saveCase() { await api(`/api/cases/${cur.case.id}`, {method: "PUT", body: vbody(readForm())}); await refresh("基本情報を保存しました。"); }
async function delCase() { if (!confirm("削除してよろしいですか？")) return; await api(`/api/cases/${cur.case.id}`, {method: "DELETE"}); $("#dlg").close(); cur = null; await refresh("案件を削除済み案件へ移動しました。"); }
function ckSet(i, k, v) {
  const r = cur.checks[i]; r[k] = v;
  if (k == "result" && v != "未確認" && !r.checked) r.checked = `${today} ${D.me.name}`;
  if (k == "result") drawDet();
}
function allOk() { cur.checks.forEach(r => { if (r.result == "未確認" && r.kind == "検品") { r.result = "OK"; r.checked = r.checked || `${today} ${D.me.name}`; } }); dirty = true; drawDet(); }
async function saveChecks() { await api(`/api/cases/${cur.case.id}/checks`, {method: "PUT", body: vbody({checks: cur.checks})}); await refresh("チェックシートを保存しました。"); }
function pSet(i, k, v) { const p = cur.programs[i]; p[k] = v; if (k == "result" && v != "未確認" && !p.checked) p.checked = `${today} ${D.me.name}`; if (k == "result") drawDet(); }
function progAllOk() { cur.programs.forEach(p => { if ((p.result || "未確認") == "未確認") { p.result = "OK"; p.checked = p.checked || `${today} ${D.me.name}`; } }); dirty = true; drawDet(); }
const pushProgs = rows => { rows.forEach(r => cur.programs.push({menu: r.menu || "", name: r.name, ptype: r.ptype || "", result: "未確認", checked: "", remarks: ""})); dirty = true; drawDet(); toast(`${rows.length}本を追加しました。「プログラム確認を保存」を押してください。`); };
function progPaste() {
  const rows = $("#ppaste").value.split(/\r?\n/).map(l => l.split(/\t|,/).map(x => x.trim())).filter(c => c.some(Boolean))
    .map(c => { if (c.length > 1 && /^\d+$/.test(c[0])) c = c.slice(1); return c.length == 1 ? {name: c[0]} : {menu: c[0], name: c[1], ptype: c[2] || ""}; }).filter(r => r.name);
  if (!rows.length) { toast("貼り付け内容がありません。", true); return; }
  pushProgs(rows);
}
async function progImport() {
  const f = $("#pf").files[0]; if (!f) { toast("ファイルを選択してください。", true); return; }
  const fd = new FormData(); fd.append("file", f);
  const r = await api("/api/programs/parse", {method: "POST", body: fd});
  if (!r.programs.length) { toast("プログラムが見つかりませんでした。", true); return; }
  pushProgs(r.programs);
}
async function savePrograms() { await api(`/api/cases/${cur.case.id}/programs`, {method: "PUT", body: vbody({programs: cur.programs})}); await refresh("プログラム確認を保存しました。"); }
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
  showMails(r.mails, cur.case.id);
}

/* ---------- メールソフトでの通知作成（SMTP未設定時） ---------- */
function openMail(ev) {
  ev.preventDefault();
  const tab = window.open("about:blank", "_blank");
  if (!tab) { toast("メール作成用の別タブを開けませんでした。ポップアップを許可してください。", true); return; }
  tab.opener = null;
  tab.location.href = ev.currentTarget.href;
}
function showMails(mails, backId) {
  if (!mails || !mails.length) return;
  const permit = m => m.kind === "出荷承認";
  openD(`<h3>✉ メール通知の作成</h3>
<p class="small">メールサーバー（SMTP）が設定されていないため、通知メールは自動送信されていません。<br>下のボタンで別タブにメールソフト（Outlook など）を開き、内容を確認して送信してください。</p>
${mails.map(m => `<div class="t mailc"><b>［${e(m.kind)}］${e(m.subject)}</b><br>
<small>宛先：${e(m.names.join("、")) || "－"} ${m.addrs.length ? `&lt;${e(m.addrs.join(", "))}&gt;` : `<span class="red">（メールアドレス未登録のため、メールソフトで宛先を入力してください）</span>`}</small>
<div class="a">${permit(m) ? `<a class="s btnlink" href="/api/cases/${m.case_id}/permit.pdf?dl=1">① 出荷許可書PDFを保存</a><a class="b btnlink" href="${e(m.mailto)}" target="_blank" rel="noopener" onclick="openMail(event)">② メールソフトで作成</a>`
    : `<a class="b btnlink" href="${e(m.mailto)}" target="_blank" rel="noopener" onclick="openMail(event)">メールソフトで作成</a>`}</div></div>`).join("")}
${mails.some(permit) ? `<p class="hint">出荷許可書は、①で保存したPDFをメールに添付してください（ブラウザーからメールソフトを開く方法では、ファイルを自動で添付できません）。</p>` : ""}
<p class="small mu">送信した記録は、案件詳細の「メール通知」タブに残ります。メール作成画面は別タブで開きます。送信後はこのタブに戻って操作を続けてください。別タブが開かない場合はポップアップを許可してください。メールソフトが開かない場合は、Windowsの「既定のアプリ」でメール（MAILTO）を開くアプリを確認してください。</p>
<p class="right"><button class="s" onclick="${backId ? `det(${backId})` : "cl()"}">閉じる</button></p>`, false, "mail");
}

/* ---------- 出荷許可書 ---------- */
function openShip(id) {
  const c = C(id);
  if (c.status !== "出荷承認") { toast("出荷許可書は「出荷承認」の案件のみ発行できます。", true); return; }
  $("#ship").innerHTML = `<div class="sheet">${logoVer ? `<img class="sheet-logo" src="/logo?v=${logoVer}" alt="">` : ""}<h2>出荷許可書</h2><p class="small">ソフトウェア品質チェック・出荷承認手順書（QA-001）に基づき、下記ソフトウェアの出荷を許可する。</p>
<table><tr><th>お客様名</th><td>${e(c.customer)}</td></tr><tr><th>システム名</th><td>${e(c.system)}</td></tr><tr><th>金額</th><td>${yen(c.amount)}</td></tr>
<tr><th>対象ソフト種別</th><td>${e(c.soft_type)}${c.version ? "（" + e(c.version) + "）" : ""}</td></tr><tr><th>担当営業</th><td>${e(c.sales)}</td></tr><tr><th>担当システム</th><td>${e(c.engineer)}</td></tr><tr><th>品質サポート担当</th><td>${e(c.inspector) || "－"}</td></tr>
<tr><th>出荷予定日</th><td>${fmtDate(c.due_date)}</td></tr><tr><th>状況</th><td>${c.status}</td></tr><tr><th>検品回数</th><td>第${c.round_no}回${c.sendbacks ? `（差し戻し${c.sendbacks}回）` : ""}</td></tr>
<tr><th>品質チェック結果</th><td>OK ${c.cnt_ok}件／NG ${c.cnt_ng}件／未確認 ${c.cnt_un}件／対象外 ${c.cnt_na}件</td></tr>
<tr><th>プログラム確認</th><td>${c.prog_total ? `${c.prog_ok} / ${c.prog_total} 本 OK` : "－"}</td></tr>
<tr><th>承認者</th><td>${e(c.approver) || "－"}</td></tr><tr><th>承認年月日</th><td>${fmtDate(c.approved_date)}</td></tr></table>
<div class="foot">${e(D.company)}　品質サポート部門</div></div>
<div class="bt"><button class="b" onclick="printShip(${id})">印刷する</button><a class="s" style="text-decoration:none" href="/api/cases/${id}/permit.pdf?dl=1" onclick="setTimeout(load,800)">📄 PDFで保存</a><button class="s" onclick="$('#ship').style.display='none'">閉じる</button></div>`;
  $("#ship").style.display = "block";
}
async function printShip(id) {
  try { await api(`/api/cases/${id}/printed`, {method: "POST", quiet: true}); }
  catch (error) { if (error.status !== 401) toast(error.message, true); return; }
  window.print();
  load();
}

/* ---------- チェック項目マスタ（管理者） ---------- */
function vMaster() {
  if (!M) M = JSON.parse(JSON.stringify(D.master));
  return `<div class="card"><h3>チェック項目マスタ</h3><p class="small mu">変更は<b>今後登録する案件から</b>適用されます（登録済みの案件のチェックシートは変わりません）。
「検品」項目は合格判定の前に全て確認が必要です。⚙ の項目は業務操作（差し戻し・承認など）と連動して自動記録されるため、削除・無効化はできません（文言の変更は可能）。</p>
<div class="wrap"><table class="ck"><thead><tr><th>No</th><th>チェック区分</th><th>確認項目</th><th>種別</th><th>対象ソフト</th><th>有効</th><th></th></tr></thead><tbody>
${M.map((m, i) => `<tr><td><input type="number" value="${m.no}" style="width:64px" onchange="M[${i}].no=+this.value"></td>
<td><input value="${e(m.category)}" onchange="M[${i}].category=this.value" style="min-width:170px"></td><td class="it"><input value="${e(m.item)}" onchange="M[${i}].item=this.value" style="min-width:360px"></td>
<td>${m.auto_key ? `⚙ 承認出荷<br><small class="mu">${e(D.auto_keys[m.auto_key] || "")}</small>` : `<select onchange="M[${i}].kind=this.value">${D.check_kinds.map(k => `<option ${k == m.kind ? "selected" : ""}>${k}</option>`).join("")}</select>`}</td>
<td><select onchange="M[${i}].soft_type=this.value">${D.check_targets.map(k => `<option ${k == m.soft_type ? "selected" : ""}>${k}</option>`).join("")}</select></td>
<td>${m.auto_key ? "✔" : `<input type="checkbox" style="width:auto" ${m.active ? "checked" : ""} onchange="M[${i}].active=this.checked">`}</td>
<td>${m.auto_key ? "" : `<button class="s" onclick="M.splice(${i},1);render()">✕</button>`}</td></tr>`).join("")}</tbody></table></div>
<p class="right"><button class="s" onclick="M.push({no:Math.max(0,...M.map(x=>x.no))+1,category:'B.品質確認｜',item:'',kind:'検品',soft_type:'共通',active:true});render()">＋ 項目追加</button>
<button class="s" onclick="M=null;render()">変更を破棄</button> <button class="b" onclick="saveMaster()">保存</button></p></div>`;
}
async function saveMaster() { M.sort((a, b) => a.no - b.no); await api("/api/check-master", {method: "PUT", body: {items: M}}); M = null; await refresh("チェック項目を保存しました。"); }

/* ---------- バックアップ（管理者） ---------- */
function vBackup() {
  if (!BK) { api("/api/backups").then(j => { BK = j; if (view == "backup") render(); }); return `<p class="mu">読み込み中…</p>`; }
  return `<div class="card"><h3>自動バックアップ</h3><p>${BK.enabled ? `✅ サーバ稼働中、1日1回自動で作成し、最新${BK.keep}世代を保存します。` : "⚠ 自動バックアップは無効です（.env の QC_BACKUP_ENABLED）。"}<br><small class="mu">保存先：${e(BK.dir)}</small></p>
<p><button class="b" onclick="backupNow()">今すぐバックアップ</button></p>
<table><thead><tr><th>作成日時</th><th>名前</th><th>サイズ</th></tr></thead><tbody>${BK.backups.map(b => `<tr><td>${e(b.ts)}</td><td>${e(b.name)}</td><td>${(b.size / 1024).toFixed(0)}KB</td></tr>`).join("") || `<tr><td colspan=3 class="mu">バックアップはまだありません。</td></tr>`}</tbody></table>
<p class="hint">復元手順：①サーバを停止 → ②サーバPCで <code>python restore_backup.py ${BK.backups[0] ? e(BK.backups[0].name) : "&lt;名前&gt;"}</code> を実行 → ③サーバを起動。<br>※ 保存先はサーバPCとは別のディスク・NASにすると、PC故障時にも復元できます（.env の QC_BACKUP_DIR）。</p></div>`;
}
async function backupNow() { await api("/api/backups", {method: "POST"}); BK = null; toast("バックアップを作成しました。"); render(); }

/* ---------- システム設定（管理者） ---------- */
function vSettings() {
  return `<div class="card"><h3>会社ロゴ</h3>
<div class="logoset"><div class="logo-preview">${logoVer ? `<img src="/logo?v=${logoVer}" alt="現在のロゴ">` : `<div class="logo big">${e(document.querySelector(".brand .logo").dataset.letter)}</div><small class="mu">未設定（文字で表示中）</small>`}</div>
<div><p class="small">画面左上・ログイン画面・ブラウザーのタブ・出荷許可書（印刷・PDF）に表示されます。<br>
PNG・JPEG・GIF・WebP、2MB以下。背景が透明なPNGがおすすめです（正方形・横長どちらも可）。<br>変更は他のPCにも自動で反映されます。</p>
<p><input type="file" id="logof" accept=".png,.jpg,.jpeg,.gif,.webp" style="width:auto"> <button class="b" onclick="uploadLogo()">ロゴを変更</button>
${logoVer ? ` <button class="s" onclick="deleteLogo()">初期表示（文字）に戻す</button>` : ""}</p></div></div></div>
<div class="card"><h3>会社名・表示名</h3><p class="small">会社名：<b>${e(D.company)}</b><br>
会社名・ロゴ横の表示名は、サーバPCの <code>.env</code> の <code>QC_COMPANY_NAME</code>・<code>QC_COMPANY_BRAND</code> で変更し、サーバを再起動してください。</p></div>`;
}
async function uploadLogo() {
  const f = $("#logof").files[0]; if (!f) { toast("画像ファイルを選択してください。", true); return; }
  const fd = new FormData(); fd.append("file", f);
  const r = await api("/api/logo", {method: "POST", body: fd});
  applyLogo(r.logo_ver); render(); toast("会社ロゴを変更しました。");
}
async function deleteLogo() {
  if (!confirm("会社ロゴを削除して、初期表示（文字）に戻しますか？")) return;
  await api("/api/logo", {method: "DELETE"}); applyLogo(0); render(); toast("初期表示に戻しました。");
}

/* ---------- ユーザー管理（管理者） ---------- */
function vUsers() {
  return `<p class="right"><button class="b" onclick="editUser()">＋ ユーザー追加</button></p><div class="wrap"><table><thead><tr><th>ログインID</th><th>氏名</th><th>役割</th><th>メールアドレス</th><th>状態</th><th>最終ログイン</th></tr></thead><tbody>
${D.users.map(u => `<tr class="row" onclick="editUser(${u.id})"><td>${e(u.login_id)}</td><td>${e(u.name)}</td><td>${e(u.role)}</td><td>${e(u.email) || "－"}</td>
<td>${u.active ? "有効" : "<span class='mu'>無効</span>"}${u.locked_until && u.locked_until > new Date().toLocaleString("sv") ? ` <span class="tag" style="--k:#d93025">ロック中</span>` : ""}${u.must_change ? ` <span class="tag" style="--k:#f0a020">PW変更待ち</span>` : ""}</td><td>${e(u.last_login) || "－"}</td></tr>`).join("")}</tbody></table></div>
<p class="mu small">※ メールアドレスを登録すると通知メールの宛先になります（SMTP：${D.smtp ? "有効" : "未設定（記録のみ）"}）。パスワードを設定したユーザーは次回ログイン時に変更が必要です。保存するとロックも解除されます。</p>`;
}
function editUser(id) {
  const u = D.users.find(x => x.id == id) || {active: 1, role: "品質サポート"};
  openD(`<h3>${id ? "ユーザー編集" : "ユーザー追加"}</h3><label>ログインID</label><input id="u_login_id" value="${e(u.login_id)}"><label>氏名</label><input id="u_name" value="${e(u.name)}">
<label>役割</label><select id="u_role">${D.roles.map(r => `<option ${r == u.role ? "selected" : ""}>${r}</option>`).join("")}</select><label>メールアドレス</label><input id="u_email" type="email" value="${e(u.email)}">
<label>仮パスワード${id ? "（再設定する場合のみ入力）" : "（空欄の場合は password）"}</label><input id="u_password" type="password">
<label><input id="u_active" type="checkbox" style="width:auto" ${u.active ? "checked" : ""}> 有効</label>
<p class="right"><button class="s" onclick="cl()">キャンセル</button> <button class="b" onclick="saveUser(${id || 0})">保存</button></p>`);
}
async function saveUser(id) {
  const v = Object.fromEntries(["login_id", "name", "role", "email", "password"].map(k => [k, $("#u_" + k).value])); v.active = $("#u_active").checked;
  await api(id ? `/api/users/${id}` : "/api/users", {method: id ? "PUT" : "POST", body: v}); cl(); await refresh("ユーザーを保存しました。");
}

function toggleN() { const n = $("#nl"); n.style.display = n.style.display == "block" ? "none" : "block"; }
document.addEventListener("click", ev => { if (!ev.target.closest("#nl,#bell")) $("#nl").style.display = "none"; });
load();
