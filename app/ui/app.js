"use strict";
// ======================================================================
//  RPGM Translator TH - หน้าจอโปรแกรม
// ======================================================================
const TOKEN = new URLSearchParams(location.search).get("t") || "";
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => Array.from(el.querySelectorAll(s));
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const S = {
  mode: "browser",
  proj: null,          // ข้อมูลเกม
  entries: [],
  byGroup: {},
  groups: {},
  tab: "dialog",
  view: null,          // {type:'group'|'sub'|'search', gid, sub, q}
  filter: "all",
  dirty: {},           // id -> คำแปล
  dirtySrc: {},        // id -> ที่มาของคำแปล (ลงประวัติ) ไม่มี = พิมพ์เอง
  saveTimer: null,
  rendered: 0,
  viewList: [],
  expanded: {},
  checked: new Set(),  // ฉากที่ติ๊กไว้: "g|gid" หรือ "s|gid|first|count"
  lastIssues: [],
  settings: loadSettings(),
};
const TYPE_TH = { msg: "บทพูด", choice: "ตัวเลือก", script: "สคริปต์", param: "ชื่อ", field: "", js: "ปลั๊กอิน" };
const CODE_RE = /\\+[A-Za-z]+\[[^\]\n]*\]|\\+[A-Za-z]+<[^>\n]*>|\\+[{}$.|!><^]|\\+[A-Za-z]{1,2}(?![A-Za-z])|%\d+|<[^<>\n]{1,40}>/g;
const THAI_ZW = /[ัิ-ฺ็-๎]/g;
const AI_PROMPT = `แปลข้อความจากเกม RPG Maker ต่อไปนี้เป็นภาษาไทยที่เป็นธรรมชาติ
กฎสำคัญ:
1. คงบรรทัด <<<ตัวเลข>>> หรือ <<<ตัวเลข|ชื่อผู้พูด>>> ไว้ทุกอัน ห้ามแก้ ห้ามลบ ห้ามรวมหรือสลับลำดับ (ชื่อผู้พูดมีไว้ให้รู้ว่าใครพูด ไม่ต้องแปล)
2. แปลเฉพาะข้อความที่อยู่ใต้ <<<ตัวเลข>>> แต่ละอัน และขึ้นบรรทัดใหม่ประมาณเดิม (กล่องข้อความในเกมแสดงได้ราวๆ 4 บรรทัด บรรทัดละไม่เกิน ~40 ตัวอักษร)
   คำแปลใต้เลขไหนต้องมาจากต้นฉบับของเลขนั้นเท่านั้น ถ้าประโยคยาวต่อกันหลายข้อ ห้ามรวมหรือย้ายเนื้อหาไปไว้ข้ออื่น
3. ห้ามแปลหรือแก้โค้ดควบคุม เช่น \\C[2] \\N[1] \\V[3] \\I[5] \\{ \\} \\! \\. \\| %1 <...> ให้คงไว้ตำแหน่งเดิม
4. ชื่อตัวละครให้ใช้คำแปลเดียวกันตลอด
5. ตอบกลับเฉพาะผลลัพธ์ในรูปแบบเดิมทั้งหมด ใส่ไว้ในกล่อง code block
`;

const AI_PROMPT_MASK_RULE = "3. เครื่องหมาย ⟦1⟧ ⟦2⟧ ... คือโค้ดของเกม (ชื่อตัวละคร สี ไอคอน หยุดรอ ฯลฯ) ห้ามแปล ห้ามลบ ห้ามแก้ตัวเลข ให้คงไว้ทุกตัวในตำแหน่งที่เหมาะสมของประโยคแปล\n";
function aiPrompt(mask) { return mask ? AI_PROMPT.replace(/^3\..*\n/m, AI_PROMPT_MASK_RULE) : AI_PROMPT; }

function loadSettings() {
  let s = {};
  try { s = JSON.parse(localStorage.getItem("rpgmtr") || "{}"); } catch (e) { /* ignore */ }
  return Object.assign({ theme: "dark", lineMax: 40, maxLines: 4, chunk: 8000, chunkBy: "chars", chunkN: 50, prompt: true, maskCodes: true }, s);
}
function saveSettingsLocal() { try { localStorage.setItem("rpgmtr", JSON.stringify(S.settings)); } catch (e) { /* ignore */ } }
document.documentElement.dataset.theme = S.settings.theme;

// ------------------------------------------------------------------ API
async function api(path, body) {
  const opt = { method: body === undefined ? "GET" : "POST", headers: { "X-Token": TOKEN } };
  if (body !== undefined) { opt.body = JSON.stringify(body); opt.headers["Content-Type"] = "application/json"; }
  const r = await fetch(path, opt);
  let data;
  try { data = await r.json(); } catch (e) { data = { error: "HTTP " + r.status }; }
  if (!r.ok || data.error) throw new Error(data.error || "HTTP " + r.status);
  return data;
}
function toast(msg, kind = "", ms = 3500) {
  const t = $("#toast");
  t.textContent = msg; t.className = "toast " + kind;
  clearTimeout(toast._t); toast._t = setTimeout(() => t.classList.add("hidden"), ms);
}

// ------------------------------------------------------------------ เริ่มต้น
async function init() {
  bindStatic();
  try { await api("/api/hello", {}); } catch (e) { /* ignore */ }
  const st = await api("/api/state");
  S.mode = st.mode;
  $("#verLine").textContent = `เวอร์ชัน ${st.version} · ${st.mode === "window" ? "หน้าต่างโปรแกรม" : "โหมดเบราว์เซอร์"}`;
  if (st.edition) $$(".brand").forEach((b) => b.insertAdjacentHTML("beforeend", ` <span class="ct-ed">🛡 ตรวจเนื้อหา</span>`));
  renderRecent(st.recent);
  if (st.pending_open) await openGame(st.pending_open);
  else if (st.loaded) await loadProject();
  setInterval(heartbeat, 4000);
  if (st.auto_update !== false) setTimeout(() => checkUpdate(false), 1500);
  $("#btnUpd").onclick = () => checkUpdate(true);
}
// ------------------------------------------------------------------ อัปเดตอัตโนมัติ (GitHub Releases)
async function checkUpdate(force) {
  let r;
  try { r = await api("/api/update_check", { force }); } catch (e) { r = { ok: false, msg: e.message }; }
  S.upd = r;
  const bar = $("#updBar");
  if (r.ok && (r.available || r.need_full)) {
    bar.innerHTML = `🎉 มีเวอร์ชันใหม่ <b>v${esc(r.latest)}</b> (ตอนนี้ v${esc(r.current)}) <button class="btn primary" id="updGo">อัปเดตเลย</button> <button class="btn" id="updInfo">ดูว่ามีอะไรใหม่</button> <button class="btn icon" id="updX" title="ซ่อน">✕</button>`;
    bar.classList.remove("hidden");
    $("#updGo").onclick = r.need_full ? () => openUpdate(true) : startUpdate;
    $("#updInfo").onclick = () => openUpdate(true);
    $("#updX").onclick = () => bar.classList.add("hidden");
  }
  if (force) openUpdate(false);
}
async function openUpdate(fromBar) {
  const r = S.upd || {};
  const st = await api("/api/state").catch(() => ({}));
  modal("🔄 อัปเดตโปรแกรม", `
    ${r.ok ? (r.available ? `<p>มีเวอร์ชันใหม่ <b>v${esc(r.latest)}</b> (ตอนนี้ v${esc(r.current)}) </p>
      <div class="log" style="max-height:300px;white-space:pre-wrap">${esc(r.notes || "-")}</div>`
      : r.need_full ? `<p>มีเวอร์ชันใหม่ <b>v${esc(r.latest)}</b> ที่ต้องโหลดโปรแกรมใหม่ทั้งชุด (ส่วนประกอบ Python เปลี่ยน) โหลด RPGMTranslator.zip จาก <code>${esc(r.page)}</code> แล้วแตกไฟล์ทับของเดิม</p>`
      : `<p>✅ ใช้เวอร์ชันล่าสุดอยู่แล้ว (v${esc(r.current)})</p>`) : `<p>${esc(r.msg || "ตรวจหาอัปเดตไม่ได้")}</p>`}
    <p class="muted small">อัปเดตแล้วการตั้งค่า, API key และคำแปลของทุกเกมยังอยู่ครบ (ไม่อยู่ในไฟล์อัปเดต)</p>
    <label><input type="checkbox" id="updAuto" ${st.auto_update !== false ? "checked" : ""}> ตรวจหาอัปเดตทุกครั้งที่เปิดโปรแกรม</label>`,
    `${r.available ? `<button class="btn primary" id="updGo2">อัปเดตเลย</button>` : ""}<button class="btn" id="updClose">ปิด</button>`);
  $("#updAuto").onchange = () => api("/api/update_check", { auto_update: $("#updAuto").checked, force: false }).catch(() => {});
  $("#updClose").onclick = closeModal;
  if ($("#updGo2")) $("#updGo2").onclick = startUpdate;
}
async function startUpdate() {
  await flushSave().catch(() => {});
  try { await api("/api/update_download", {}); } catch (e) { toast(e.message, "err", 8000); return; }
  $("#updBar").classList.add("hidden");
  jobModal("ดาวน์โหลดอัปเดต");
}
async function applyUpdate() {
  await flushSave().catch(() => {});
  await api("/api/update_apply", {});
  document.body.innerHTML = `<div style="padding:60px;text-align:center;font-size:20px">🔄 กำลังอัปเดต... โปรแกรมจะเปิดใหม่เองในไม่กี่วินาที</div>`;
}
async function heartbeat() {
  try {
    const st = await api("/api/state");
    if (st.pending_open) await openGame(st.pending_open);
  } catch (e) { /* ignore */ }
}

function renderRecent(rec) {
  const box = $("#recentBox"), list = $("#recentList");
  if (!rec || !rec.length) { box.classList.add("hidden"); return; }
  box.classList.remove("hidden");
  list.innerHTML = rec.map((r) => `<div class="recent-item" data-path="${esc(r.path)}">
      <div>🎮</div><div class="ri-main"><div class="ri-title">${esc(r.title)}</div><div class="ri-path">${esc(r.path)}</div></div>
      <div class="muted small">${esc(r.time || "")}</div><div class="x" title="ลบออกจากรายการ">✕</div></div>`).join("");
  $$(".recent-item", list).forEach((el) => el.addEventListener("click", async (ev) => {
    if (ev.target.classList.contains("x")) {
      ev.stopPropagation();
      await api("/api/recent_remove", { path: el.dataset.path });
      el.remove();
      return;
    }
    openGame(el.dataset.path);
  }));
}

async function openGame(path) {
  if (!path) return;
  await flushSave();
  toast("กำลังเปิด " + path + " ...", "", 20000);
  try {
    const r = await api("/api/open", { path });
    if (r.kind) { afterImport(r); return; }  // ลากไฟล์/โฟลเดอร์คำแปลมาวาง
    await loadProject();
    toast("เปิดเกมแล้ว: " + r.title, "ok");
  } catch (e) {
    toast(e.message, "err", 8000);
  }
}

async function loadProject() {
  const p = await api("/api/project");
  S.proj = p;
  S.entries = p.entries;
  setGlossary(p.glossary || []);
  S.voices = p.voices || {};
  S.voiceIds = null;
  S.faceUrl = {};
  S.checkOk = new Set(p.check_ok || []);
  S.fit = p.fit; S.fitW = p.fit_widths || {};
  S.byGroup = {};
  S.groups = {};
  for (const g of p.groups) { S.groups[g.id] = g; S.byGroup[g.id] = []; }
  for (const e of S.entries) S.byGroup[e.g].push(e);
  S.same = new Map();
  for (const e of S.entries) { const a = S.same.get(e.o); if (a) a.push(e.id); else S.same.set(e.o, [e.id]); }
  $("#welcome").classList.add("hidden");
  $("#editor").classList.remove("hidden");
  $("#gameTitle").textContent = p.title;
  $("#engineBadge").textContent = "RPG Maker " + p.engine;
  $("#gamePath").textContent = p.root;
  document.title = p.title + " - RPGM Translator TH";
  if (p.errors && p.errors.length) toast("อ่านบางไฟล์ไม่ได้:\n" + p.errors.slice(0, 5).join("\n"), "err", 9000);
  if (p.recovered) toast(`พบคำแปลเดิมในไฟล์เกม (ที่เคยแปลด้วยโปรแกรมเดิม) ดึงกลับมาให้ ${p.recovered} รายการ`, "ok", 9000);
  if (p.no_words) toast(`พบข้อความที่มีแต่โค้ดเกม/ตัวเลข/เครื่องหมาย (เช่น \\N[1] หรือ ……) ${p.no_words} รายการ ใช้ต้นฉบับให้เลย ไม่ต้องแปล`, "ok", 10000);
  if (p.already_thai) toast(`พบข้อความที่เป็นภาษาไทยอยู่แล้ว ${p.already_thai} รายการ นับว่าแปลแล้วให้ (ปุ่ม "ยังไม่แปล" / แปลที่เหลือ / ส่งออกเฉพาะที่ยังไม่แปล จะข้ามข้อความพวกนี้)`, "ok", 12000);
  const firstDialog = p.groups.find((g) => g.kind !== "other");
  S.tab = firstDialog ? "dialog" : "other";
  setTab(S.tab);
  const first = p.groups.find((g) => (S.tab === "dialog" ? g.kind !== "other" : g.kind === "other"));
  if (first) showGroup(first.id);
  updateSrcBtn();
  updateOverall();
  if (window.ContentHook) ContentHook.loaded();
}

// ------------------------------------------------------------------ แถบซ้าย
function setTab(tab) {
  S.tab = tab;
  $$(".tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  renderTree();
}
function groupStats(list) {
  let done = 0;
  for (const e of list) if (e.tr) done++;
  return [done, list.length];
}
function pgHtml(done, total) {
  const pct = total ? Math.round((done * 100) / total) : 0;
  return `<span class="ct">${done}/${total}</span><span class="pg"><div style="width:${pct}%"></div></span>`;
}
function renderTree() {
  const tree = $("#tree");
  if (!S.proj) { tree.innerHTML = ""; return; }
  const q = $("#sideFilter").value.trim().toLowerCase();
  const gs = S.proj.groups.filter((g) => (S.tab === "dialog" ? g.kind !== "other" : g.kind === "other"));
  let html = "";
  let lastKind = "";
  const kindTh = { map: "แผนที่ (ฉากในเกม)", ce: "เหตุการณ์ส่วนกลาง", troop: "ฉากต่อสู้", other: "หมวดข้อความ" };
  for (const g of gs) {
    const list = S.byGroup[g.id];
    const subs = g.subs.filter((s) => !q || s.name.toLowerCase().includes(q) || g.name.toLowerCase().includes(q));
    if (q && !subs.length && !g.name.toLowerCase().includes(q)) continue;
    if (g.kind !== lastKind && S.tab === "dialog") { html += `<div class="tree-sec">${kindTh[g.kind] || ""}</div>`; lastKind = g.kind; }
    const [d, t] = groupStats(list);
    const open = q ? true : S.expanded[g.id];
    const hasSubs = g.subs.length > 1 || (g.subs.length === 1 && g.subs[0].name);
    const act = S.view && S.view.type === "group" && S.view.gid === g.id ? " active" : "";
    const gk = "g|" + g.id;
    html += `<div class="node${act}${d === t ? " full" : ""}" data-g="${esc(g.id)}">
      <span class="ckzone"><input type="checkbox" class="ck" tabindex="-1" data-k="${esc(gk)}" ${S.checked.has(gk) ? "checked" : ""} title="ติ๊กเพื่อเลือกทั้งหมวด/แผนที่นี้ (กดค้างแล้วลากคลุมหลายแถวได้)"></span>
      <span class="tw">${hasSubs ? (open ? "▼" : "▶") : ""}</span><span class="nm" title="${esc(g.name)}">${esc(g.name)}</span>${pgHtml(d, t)}</div>`;
    if (open && hasSubs) {
      for (const s of subs) {
        const sl = S.entries.slice(s.first, s.first + s.count);
        const [sd, st] = groupStats(sl);
        const sact = S.view && S.view.type === "sub" && S.view.gid === g.id && S.view.first === s.first ? " active" : "";
        const sk = `s|${g.id}|${s.first}|${s.count}`;
        html += `<div class="node sub${sact}${sd === st ? " full" : ""}" data-g="${esc(g.id)}" data-first="${s.first}" data-count="${s.count}">
          <span class="ckzone"><input type="checkbox" class="ck" tabindex="-1" data-k="${esc(sk)}" ${S.checked.has(sk) || S.checked.has(gk) ? "checked" : ""} title="ติ๊กเพื่อเลือกฉากนี้ (กดค้างแล้วลากคลุมหลายแถวได้)"></span><span class="nm" title="${esc(s.name)}">${esc(s.name || "(ไม่มีชื่อ)")}</span>${pgHtml(sd, st)}</div>`;
      }
    }
  }
  tree.innerHTML = html || `<div class="empty">ไม่มีข้อความในหมวดนี้</div>`;
  updateCheckBar();
}
function checkedIds() {
  const ids = new Set();
  for (const k of S.checked) {
    const p = k.split("|");
    if (p[0] === "g") for (const e of S.byGroup[p[1]] || []) ids.add(e.id);
    else for (let i = +p[2]; i < +p[2] + +p[3]; i++) ids.add(i);
  }
  return [...ids].sort((a, b) => a - b);
}
function updateCheckBar() {
  const has = S.checked.size > 0;
  $$("#checkBar .need-check").forEach((b) => (b.disabled = !has));
  if (!has) { $("#checkInfo").textContent = "กดค้างแล้วลากเมาส์คลุมรายชื่อฉาก เพื่อติ๊กหลายอัน"; return; }
  const ids = checkedIds();
  const todo = ids.filter((i) => !S.entries[i].tr).length;
  $("#checkInfo").textContent = `ติ๊กไว้ ${S.checked.size} รายการ · ${ids.length} ข้อความ (ยังไม่แปล ${todo})`;
}
function setChecked(k, on) {
  if (on) {
    S.checked.add(k);
    if (k.startsWith("g|")) { const gid = k.slice(2); for (const x of [...S.checked]) if (x.startsWith("s|" + gid + "|")) S.checked.delete(x); }
  } else {
    S.checked.delete(k);
    if (k.startsWith("s|")) {  // ยกเลิกฉากย่อยของแผนที่ที่ติ๊กทั้งอัน -> แตกเป็นฉากย่อยที่เหลือ
      const gid = k.split("|")[1];
      if (S.checked.has("g|" + gid)) {
        S.checked.delete("g|" + gid);
        for (const s of S.groups[gid].subs) { const sk = `s|${gid}|${s.first}|${s.count}`; if (sk !== k) S.checked.add(sk); }
      }
    }
  }
}
// ลากเมาส์คลุมแถวในแถบซ้ายเพื่อติ๊ก/ยกเลิกหลายอัน (กดตรงไหนของแถวก็ได้)
//  - คลิกเฉยๆ = เปิดฉาก, คลิกช่อง ☐ = ติ๊ก, Ctrl+คลิก = ติ๊ก, Shift+คลิก = ติ๊กเป็นช่วง
//  - กดค้างแล้วลากขึ้น/ลง = ติ๊กทุกแถวที่ลากผ่าน (ถ้าแถวแรกติ๊กอยู่แล้ว = ยกเลิกแทน)
function treeNodes() { return $$("#tree .node"); }
function nodeAt(x, y) {
  const el = document.elementFromPoint(x, y);
  return el ? el.closest("#tree .node") : null;
}
function dragPaint(toNode) {
  const d = S.drag;
  const nodes = treeNodes();
  const i0 = nodes.indexOf(d.start), i1 = nodes.indexOf(toNode);
  if (i0 < 0 || i1 < 0) return;
  const lo = Math.min(i0, i1), hi = Math.max(i0, i1);
  // คืนค่าแถวที่หลุดออกจากช่วง แล้วทาช่วงใหม่
  S.checked = new Set(d.snap);
  nodes.forEach((n, i) => n.classList.toggle("dragsel", i >= lo && i <= hi));
  for (let i = lo; i <= hi; i++) { const bx = $(".ck", nodes[i]); if (bx) setChecked(bx.dataset.k, d.on); }
  for (const n of nodes) { const bx = $(".ck", n); if (bx) bx.checked = isNodeChecked(bx.dataset.k); }
  updateCheckBar();
}
function isNodeChecked(k) {
  if (S.checked.has(k)) return true;
  if (k.startsWith("s|")) return S.checked.has("g|" + k.split("|")[1]);
  return false;
}
function onTreeMouseDown(ev) {
  if (ev.button !== 0) return;
  const node = ev.target.closest(".node");
  if (!node) return;
  const box = $(".ck", node);
  if (!box) return;
  ev.preventDefault();  // กันการลากแล้วเป็นการคลุมตัวหนังสือ
  S.drag = { start: node, on: !box.checked, snap: new Set(S.checked), x: ev.clientX, y: ev.clientY, active: false, last: node };
  if (ev.target.closest(".ckzone") || ev.ctrlKey || ev.metaKey) { S.drag.active = true; dragPaint(node); }
}
function onTreeMouseMove(ev) {
  const d = S.drag;
  if (!d) return;
  if (!(ev.buttons & 1)) { onTreeMouseUp(); return; }
  d.mx = ev.clientX; d.my = ev.clientY;
  if (!d.active && Math.abs(ev.clientY - d.y) + Math.abs(ev.clientX - d.x) < 6) return;
  if (!d.active) { d.active = true; dragPaint(d.start); }
  const n = nodeAt(ev.clientX, ev.clientY);
  if (n && n !== d.last) { d.last = n; dragPaint(n); }
  // ลากเลยขอบบน/ล่าง = เลื่อนรายการให้เอง
  const r = $("#tree").getBoundingClientRect();
  d.scroll = ev.clientY < r.top + 30 ? -1 : ev.clientY > r.bottom - 30 ? 1 : 0;
  if (d.scroll && !d.timer) {
    d.timer = setInterval(() => {
      if (!S.drag || !S.drag.scroll) return;
      const t = $("#tree");
      t.scrollTop += S.drag.scroll * 18;
      const rr = t.getBoundingClientRect();
      const y = Math.min(Math.max(S.drag.my, rr.top + 4), rr.bottom - 4);
      const nn = nodeAt(rr.left + 40, y);
      if (nn && nn !== S.drag.last) { S.drag.last = nn; dragPaint(nn); }
    }, 40);
  }
}
function onTreeMouseUp() {
  const d = S.drag;
  if (!d) return;
  clearInterval(d.timer);
  S.drag = null;
  if (d.active) { S.suppressClick = true; setTimeout(() => (S.suppressClick = false), 0); S.lastCheckKey = nodeKey(d.start); renderTree(); }
}
function nodeKey(n) { const bx = $(".ck", n); return bx ? bx.dataset.k : ""; }
function shiftCheck(node) {
  // Shift+คลิก: ติ๊กทุกแถวตั้งแต่แถวที่ติ๊กล่าสุดถึงแถวนี้
  const nodes = treeNodes();
  const last = S.lastCheckKey ? nodes.find((n) => nodeKey(n) === S.lastCheckKey) : null;
  const i0 = last ? nodes.indexOf(last) : nodes.indexOf(node), i1 = nodes.indexOf(node);
  for (let i = Math.min(i0, i1); i <= Math.max(i0, i1); i++) setChecked(nodeKey(nodes[i]), true);
  S.lastCheckKey = nodeKey(node);
  renderTree();
}
function tabGroups() { return S.proj.groups.filter((g) => (S.tab === "dialog" ? g.kind !== "other" : g.kind === "other")); }
function selectAllVisible() {
  // เลือกทุกอย่างที่เห็นในแท็บนี้ (ตามตัวกรองชื่อด้านบน)
  const q = $("#sideFilter").value.trim().toLowerCase();
  for (const g of tabGroups()) {
    if (!q || g.name.toLowerCase().includes(q)) { setChecked("g|" + g.id, true); continue; }
    for (const s of g.subs) if (s.name.toLowerCase().includes(q)) setChecked(`s|${g.id}|${s.first}|${s.count}`, true);
  }
  renderTree();
}
function selectTodo() {
  // เลือกเฉพาะฉากที่ยังแปลไม่ครบ
  for (const g of tabGroups()) {
    if (S.byGroup[g.id].every((e) => e.tr)) continue;
    if (g.subs.length <= 1) { setChecked("g|" + g.id, true); continue; }
    for (const s of g.subs) if (S.entries.slice(s.first, s.first + s.count).some((e) => !e.tr)) setChecked(`s|${g.id}|${s.first}|${s.count}`, true);
  }
  renderTree();
}
function onTreeClick(ev) {
  const n = ev.target.closest(".node");
  if (S.suppressClick) { ev.preventDefault(); S.suppressClick = false; if (n) S.lastCheckKey = nodeKey(n); return; }
  if (!n) return;
  if (ev.shiftKey) { ev.preventDefault(); shiftCheck(n); return; }
  if (ev.target.closest(".ckzone") || ev.ctrlKey || ev.metaKey) { ev.preventDefault(); S.lastCheckKey = nodeKey(n); return; }
  const gid = n.dataset.g;
  if (n.dataset.first !== undefined) {
    showSub(gid, +n.dataset.first, +n.dataset.count);
  } else {
    if (ev.target.classList.contains("tw") || (S.view && S.view.gid === gid && S.view.type === "group")) S.expanded[gid] = !S.expanded[gid];
    else S.expanded[gid] = true;
    showGroup(gid);
  }
}

// ------------------------------------------------------------------ รายการข้อความ
function showGroup(gid) {
  S.view = { type: "group", gid };
  $("#searchInput").value = "";
  renderTree();
  renderList();
}
function showSub(gid, first, count) {
  S.view = { type: "sub", gid, first, count };
  $("#searchInput").value = "";
  renderTree();
  renderList();
}
function currentEntries() {
  const v = S.view;
  if (!v) return [];
  if (v.type === "ids") return v.ids.map((i) => S.entries[i]).filter(Boolean);
  if (v.type === "search") {
    const q = v.q.toLowerCase();
    return S.entries.filter((e) => e.o.toLowerCase().includes(q) || (e.ro || "").toLowerCase().includes(q) || (e.tr || "").toLowerCase().includes(q) || (e.sp || "").toLowerCase().includes(q));
  }
  const list = S.byGroup[v.gid] || [];
  if (v.type === "sub") return list.filter((e) => e.id >= v.first && e.id < v.first + v.count);
  return list;
}
function filtered(list) {
  if (S.filter === "todo") return list.filter((e) => !e.tr);
  if (S.filter === "done") return list.filter((e) => e.tr);
  if (S.filter === "warn") return list.filter((e) => e.tr && warnings(e).length);
  return list;
}
function viewTitle() {
  const v = S.view;
  if (!v) return "";
  if (v.type === "search") return `ผลการค้นหา "${v.q}"`;
  if (v.type === "ids") return v.title;
  const g = S.groups[v.gid];
  if (v.type === "sub") { const e = S.entries[v.first]; return `${g.name} › ${e ? e.s : ""}`; }
  return g ? g.name : "";
}
function updateWhereCount() {
  const all = currentEntries();
  const [d, t] = groupStats(all);
  $("#whereCount").textContent = `แปลแล้ว ${d}/${t}` + (S.viewList.length !== t ? ` · แสดง ${S.viewList.length}` : "");
}
function renderList() {
  const all = currentEntries();
  S.viewList = filtered(all);
  const [d, t] = groupStats(all);
  $("#whereTitle").textContent = viewTitle();
  $("#whereCount").textContent = `แปลแล้ว ${d}/${t}` + (S.viewList.length !== t ? ` · แสดง ${S.viewList.length}` : "");
  const list = $("#list");
  list.innerHTML = "";
  list.scrollTop = 0;
  S.rendered = 0;
  S.lastSub = null;
  if (!S.viewList.length) {
    list.innerHTML = `<div class="empty">${t ? "ไม่มีรายการที่ตรงกับตัวกรอง" : "ไม่มีข้อความ"}</div>`;
    return;
  }
  renderMore();
}
function renderMore() {
  const list = $("#list");
  const old = $(".more", list);
  if (old) old.remove();
  const end = Math.min(S.viewList.length, S.rendered + 150);
  const frag = document.createDocumentFragment();
  for (let i = S.rendered; i < end; i++) {
    const e = S.viewList[i];
    const flat = S.view.type === "search" || S.view.type === "ids";
    const subKey = (flat ? e.g + "|" : "") + e.s;
    if (subKey !== S.lastSub && (e.s || flat)) {
      const h = document.createElement("div");
      h.className = "sec-head";
      const g = S.groups[e.g];
      h.innerHTML = flat || S.view.type === "group" && g.kind === "other"
        ? `${esc(flat ? g.name + " › " : "")}${esc(e.s || "")}`
        : `${esc(e.s)} <span class="muted small">${esc(g.name)}</span>`;
      frag.appendChild(h);
      S.lastSub = subKey;
    }
    if (e.c) {
      const c = document.createElement("div");
      c.className = "ctx";
      c.textContent = "📝 " + e.c;
      frag.appendChild(c);
    }
    frag.appendChild(rowEl(e));
  }
  S.rendered = end;
  list.appendChild(frag);
  $$("textarea", list).forEach((ta) => { if (!ta.dataset.sized) { autosize(ta); ta.dataset.sized = 1; } });
  if (S.rendered < S.viewList.length) {
    const m = document.createElement("div");
    m.className = "more";
    m.textContent = `แสดง ${S.rendered}/${S.viewList.length} · เลื่อนลงเพื่อดูเพิ่ม`;
    list.appendChild(m);
  }
}
function hlCodes(s) {
  let out = "", pos = 0;
  s.replace(CODE_RE, (m, off) => { out += esc(s.slice(pos, off)) + `<span class="code">${esc(m)}</span>`; pos = off + m.length; return m; });
  return out + esc(s.slice(pos));
}
function speakerColor(name) {
  let h = 0;
  for (const c of name) h = (h * 31 + c.charCodeAt(0)) % 360;
  return `hsl(${h} 45% 38%)`;
}
function rowEl(e) {
  const r = document.createElement("div");
  r.className = "row";
  r.dataset.id = e.id;
  const tt = TYPE_TH[e.t] ?? "";
  const lbl = e.g.startsWith("map") || e.g === "ce" || e.g === "troops" ? "" : e.l;
  r.innerHTML = `<div class="meta">
      <span class="id">#${e.id}</span>
      ${e.sp ? `<span class="chip" style="background:${speakerColor(e.sp.replace(/ \d+\]$/, ''))}" title="${esc(e.sp)}">${esc(e.sp)}</span>` : ""}
      ${tt && e.t !== "msg" ? `<span><span class="chip t ${e.t}">${tt}</span></span>` : ""}
      ${lbl ? `<span class="lbl" title="${esc(lbl)}">${esc(lbl)}</span>` : ""}
      <button class="btn small gone" title="แปลข้อความนี้ด้วย Google (ใช้คำจากสมุดคำ 📖)">🌐 Google</button>
      <button class="btn small gone hist" title="ดูคำแปลเวอร์ชันก่อนของข้อความนี้ และกลับไปใช้ได้">🕘 ประวัติ</button>
      <button class="btn small gone srced" title="แก้ต้นฉบับที่ใช้แปล (ไฟล์เกมไม่เปลี่ยน) แล้วกลับมาหาได้ที่ปุ่ม ✏️ ต้นฉบับที่แก้">✏️ แก้ต้นฉบับ</button>
      <button class="btn small gone shiftb" title="คำแปลตั้งแต่ข้อนี้เคลื่อนไม่ตรงต้นฉบับ? ขยับทั้งช่วงขึ้น/ลงได้">↕ เคลื่อน</button>
    </div>
    <div class="orig${e.ro !== undefined ? " edited" : ""}">${hlCodes(e.o)}${srcWas(e)}<button class="btn small copy" title="คัดลอกต้นฉบับไปช่องคำแปล">→</button>${sameCount(e) > 1 ? `<button class="btn small same" title="ใช้คำแปลในช่องนี้กับทุกข้อความที่ต้นฉบับเหมือนกันทุกตัวอักษร (ถ้าช่องคำแปลว่าง = ใช้ต้นฉบับ ไม่ต้องแปล)">≡ ทั้งหมด ${sameCount(e)}</button>` : ""}</div>
    <div class="trcell"><textarea rows="1" spellcheck="false" placeholder="พิมพ์คำแปล...">${esc(e.tr || "")}</textarea><div class="warns"></div></div>`;
  const ta = $("textarea", r);
  if (e.tr) ta.classList.add("done");
  showWarns(e, r);
  if (window.ContentHook) ContentHook.row(e, r);  // 🛡 ตรวจเนื้อหา
  return r;
}
// ------------------------------------------------------------------ ✏️ แก้ต้นฉบับ
// e.o = ต้นฉบับที่ใช้แปล, e.ro = ต้นฉบับในเกม (มีเฉพาะข้อความที่แก้), e.rt = เวลา, e.rv = คำแปลตอนที่แก้
function srcWas(e) {
  if (e.ro === undefined) return "";
  const t = e.rt ? new Date(e.rt * 1000).toLocaleString("th-TH", { dateStyle: "medium", timeStyle: "short" }) : "";
  return `<div class="src-was"><b>✏️ แก้ต้นฉบับแล้ว</b> ${esc(t)} · เดิม:\n${hlCodes(e.ro)}</div>`;
}
function srcStale(e) { return e.ro !== undefined && !!e.rv && e.tr === e.rv; }
function srcEdited() { return S.entries.filter((e) => e.ro !== undefined); }
function updateSrcBtn() {
  const n = srcEdited().length;
  $("#btnSrcEd").classList.toggle("hidden", !n);
  $("#btnSrcEd").textContent = `✏️ ต้นฉบับที่แก้ (${n})`;
}
function showSrcEdited() {
  const l = srcEdited();
  if (!l.length) { toast("ยังไม่เคยแก้ต้นฉบับในเกมนี้ ชี้ที่ข้อความแล้วกด ✏️ แก้ต้นฉบับ", "", 5000); return; }
  $("#searchInput").value = "";
  showIdsView(l.map((e) => e.id), "✏️ ต้นฉบับที่เคยแก้ (ทั้งเกม)");
}
function closeSrcEdit() { const b = $("#srcBox"); if (b) b.remove(); }
function openSrcEdit(id) {
  const e = S.entries[id];
  closeSrcEdit();
  const box = document.createElement("div");
  box.id = "srcBox";
  box.className = "modal";
  box.innerHTML = `<div class="modal-box hist-box"><div class="modal-head"><h2>✏️ แก้ต้นฉบับ #${id}</h2><button class="btn icon" data-do="close" title="ปิด">✕</button></div>
    <div class="modal-body"><div class="muted small">ต้นฉบับในเกม</div><div class="orig hist-txt">${hlCodes(e.ro ?? e.o)}</div>
      <div class="muted small">ต้นฉบับที่จะใช้แปล (Google / AI / Export ใช้ข้อความนี้ · ไฟล์เกมไม่เปลี่ยน)</div>
      <textarea id="srcText" spellcheck="false" rows="4">${esc(e.o)}</textarea></div>
    <div class="modal-foot">${e.ro !== undefined ? `<button class="btn" data-do="reset">↩ คืนต้นฉบับเดิม</button>` : ""}
      <button class="btn" data-do="google" title="บันทึกแล้วให้ Google แปลข้อความนี้ใหม่ (ทับคำแปลเดิม ดูอันเก่าได้ที่ 🕘 ประวัติ)">🌐 บันทึกแล้วแปลด้วย Google</button>
      <button class="btn primary" data-do="save" title="Ctrl+Enter">บันทึก</button></div></div>`;
  document.body.appendChild(box);
  const ta = $("#srcText", box);
  ta.focus();
  const save = async (text, google) => {
    const btns = $$("button", box);
    btns.forEach((b) => (b.disabled = true));
    try {
      await flushSave();  // ให้โปรแกรมรู้คำแปลล่าสุดก่อน จะได้บอกถูกว่าแปลก่อนหรือหลังแก้ต้นฉบับ
      applySource(await api("/api/source", { id, text }));
    } catch (er) { toast("แก้ต้นฉบับไม่สำเร็จ: " + er.message, "err"); btns.forEach((b) => (b.disabled = false)); return; }
    box.remove();
    const row = $(`#list .row[data-id="${id}"]`);
    if (google && row) { row._ow = Date.now(); googleOne(row, $(".gone", row)); }
  };
  box.addEventListener("keydown", (ev) => { if (ev.key === "Enter" && ev.ctrlKey && !$(".primary", box).disabled) { ev.preventDefault(); save(ta.value); } });
  box.addEventListener("click", (ev) => {
    const b = ev.target.closest("button");
    if (!b) return;
    if (b.dataset.do === "close") closeSrcEdit();
    else if (b.dataset.do === "reset") save("");
    else save(ta.value, b.dataset.do === "google");
  });
}
function applySource(r) {
  const e = S.entries[r.id];
  const old = S.same.get(e.o) || [];
  S.same.set(e.o, old.filter((i) => i !== e.id));
  S.same.set(r.o, [...(S.same.get(r.o) || []), e.id]);
  e.o = r.o;
  for (const k of ["ro", "rt", "rv"]) { if (r[k] === undefined) delete e[k]; else e[k] = r[k]; }
  S.checkOk && S.checkOk.delete(e.id);
  const row = $(`#list .row[data-id="${e.id}"]`);
  if (row) { const nr = rowEl(e); row.replaceWith(nr); autosize($("textarea", nr)); }
  updateSrcBtn();
  updateOverall();
}
function sameCount(e) { return S.same ? (S.same.get(e.o) || []).length : 0; }
// ใช้คำแปลเดียวกันกับทุกข้อความที่ต้นฉบับเหมือนกัน (ช่องว่าง = คงต้นฉบับ)
function applySame(row) {
  const e = S.entries[+row.dataset.id];
  const tr = $("textarea", row).value.trim() ? $("textarea", row).value : e.o;
  const ids = S.same.get(e.o) || [];
  let n = 0;
  for (const id of ids) {
    const x = S.entries[id];
    if (x.tr === tr) continue;
    x.tr = tr;
    S.checkOk && S.checkOk.delete(id);
    S.dirty[id] = tr;
    S.dirtySrc[id] = "same";
    n++;
    const r = $(`.row[data-id="${id}"]`);
    if (r) { const ta = $("textarea", r); ta.value = tr; ta.classList.add("done"); autosize(ta); showWarns(x, r); }
  }
  if (n) scheduleSave();
  toast(n ? `ใส่ "${tr.length > 30 ? tr.slice(0, 30) + "…" : tr}" ให้ ${ids.length} ข้อความที่ต้นฉบับเหมือนกันแล้ว` + (tr === e.o ? " (คงต้นฉบับ ไม่ต้องแปล)" : "") : "ทุกข้อความที่เหมือนกันใช้คำนี้อยู่แล้ว", "ok", 5000);
}
function autosize(ta) {
  ta.style.height = "auto";
  ta.style.height = ta.scrollHeight + 2 + "px";
}
function visualLen(s) { return s.replace(CODE_RE, "").replace(THAI_ZW, "").length; }
// ---------------------------------------------------------------- 🩺 ตรวจคำแปล
// ชนิดปัญหา: sev "bad" = ควรแก้ก่อนใส่ลงเกม, "" = น่าสงสัย, "fit" = ล้นกล่อง (โปรแกรมจัดให้ตอนใส่ลงเกม)
const CHECK_KINDS = {
  code: { sev: "bad", fix: true, name: "โค้ดเกมหาย", tip: "เช่น \\N[1] ชื่อตัวละคร \\C[2] สี \\V[3] ตัวแปร \\I[5] ไอคอน หายไปจากคำแปล ในเกมชื่อ/สี/ตัวเลขนั้นจะไม่ขึ้น" },
  ph: { sev: "bad", fix: true, name: "เครื่องหมาย ⟦ ⟧ ค้าง", tip: "เครื่องหมายแทนโค้ด/คำในสมุดคำที่ AI ไม่ได้ถอดออก จะโผล่ในเกมตรงๆ" },
  junk: { sev: "bad", fix: true, name: "ขยะจาก AI", tip: "หัว <<<12>>> หรือ ``` ที่ติดมาจากคำตอบ AI" },
  codex: { sev: "bad", fix: false, name: "โค้ดเกินมา", tip: "มีโค้ดที่ต้นฉบับไม่มี (AI แต่งเพิ่มหรือแก้ตัวเลขในโค้ด) อาจทำให้สี/ชื่อผิด" },
  bsl: { sev: "", fix: true, name: "มี \\ ที่ไม่ใช่โค้ด", tip: "เกมจะกลืนตัว \\ ทิ้ง ข้อความอาจแสดงผิด" },
  src: { sev: "", fix: false, name: "แก้ต้นฉบับแล้ว ยังไม่ได้แปลใหม่", tip: "คำแปลนี้ทำไว้ก่อนแก้ต้นฉบับ ✏️ กด 🔁 แปลใหม่ หรือ 👌 ถ้าคำแปลเดิมใช้ได้อยู่แล้ว" },
  cjk: { sev: "", fix: false, name: "ยังมีภาษาญี่ปุ่น/จีนเหลือ", tip: "แปลไม่ครบ มีคานะ/คันจิค้างอยู่ในคำแปล" },
  same: { sev: "", fix: false, name: "ยังเป็นต้นฉบับ", tip: "คำแปลเหมือนต้นฉบับทุกตัวอักษร (ยังไม่ได้แปล)" },
  num: { sev: "", fix: false, name: "ตัวเลขไม่ตรง", tip: "ตัวเลขในต้นฉบับไม่อยู่ในคำแปล (ถ้าเขียนเป็นคำแล้วก็ไม่เป็นไร)" },
  loop: { sev: "", fix: false, name: "ข้อความซ้ำวน", tip: "มีคำเดิมซ้ำต่อกันหลายรอบ มักเกิดจาก AI วนลูป" },
  len: { sev: "", fix: false, name: "ยาว/สั้นผิดปกติ", tip: "อาจแปลขาด หรือ AI ใส่คำอธิบาย/แปลรวมข้อความอื่นมาด้วย" },
  gloss: { sev: "", fix: false, name: "ไม่ตรงสมุดคำ 📖", tip: "ไม่ได้ใช้คำแปลที่กำหนดไว้ในสมุดคำ" },
  quote: { sev: "", fix: false, name: "เครื่องหมายคำพูดในสคริปต์", tip: "โปรแกรมจะใส่ \\ ให้ตอนใส่ลงเกม" },
  fit: { sev: "fit", fix: false, name: "ยาวเกินกล่อง", tip: "ตอนใส่ลงเกมโปรแกรมจะตัดบรรทัด/แบ่งกล่องให้เอง" },
};
const CJK_RE1 = /[぀-ヺヽ-ヿ㐀-䶿一-鿿豈-﫿ｦ-ﾟ가-힯]/;
const PH_RE1 = /⟦|⟧|〚|〛|\[\[\s*\d+\s*\]\]/;
const JUNK_RE1 = /^\s*(?:<<<\s*\d*[^>\n]*>{0,3}|>>>|```[\w-]*)\s*$/m;
const STRAY_BSL1 = /(?<!\\)\\(?![A-Za-z{}$.|!><^\\])/;
const ck = (c) => c.startsWith("\\") ? c.toLowerCase() : c; // \n[1] = \N[1] ในเกม
function nums(s) {
  s = s.replace(CODE_RE, " ").replace(/[０-９]/g, (c) => String.fromCharCode(c.charCodeAt(0) - 0xFEE0))
    .replace(/[๐-๙]/g, (c) => String.fromCharCode(c.charCodeAt(0) - 0x0E50 + 48));
  return (s.match(/\d+/g) || []).map((n) => String(+n));
}
// คืน [[ระดับ, ข้อความ, ชนิด], ...]  withFit=false ข้ามการคำนวณกล่อง (ช้า)
function checkEntry(e, withFit = true) {
  const w = [];
  const tr = e.tr || "";
  if (!tr || (S.checkOk && S.checkOk.has(e.id))) return w;
  const add = (k, msg) => w.push([CHECK_KINDS[k].sev, msg || CHECK_KINDS[k].name, k]);
  if (srcStale(e)) add("src");
  const codes = (e.o.match(CODE_RE) || []);
  const trCodesRaw = tr.replace(new RegExp(JUNK_RE1.source, "gm"), "").match(CODE_RE) || [];
  const trCodes = trCodesRaw.map(ck);
  const miss = codes.filter((c) => { const i = trCodes.indexOf(ck(c)); if (i >= 0) { trCodes.splice(i, 1); return false; } return true; });
  if (miss.length) add("code", "โค้ดหาย: " + [...new Set(miss)].join(" "));
  const oCodes = codes.map(ck);
  const extra = trCodesRaw.filter((c) => { const i = oCodes.indexOf(ck(c)); if (i >= 0) { oCodes.splice(i, 1); return false; } return true; });
  if (extra.length) add("codex", "โค้ดเกินมา: " + [...new Set(extra)].join(" "));
  if (PH_RE1.test(tr) && !PH_RE1.test(e.o)) add("ph");
  if (JUNK_RE1.test(tr) && !JUNK_RE1.test(e.o)) add("junk");
  if (e.t !== "script" && e.t !== "js" && STRAY_BSL1.test(tr) && !STRAY_BSL1.test(e.o)) add("bsl");
  const oCjk = CJK_RE1.test(e.o);
  if (oCjk && tr.trim() === e.o.trim()) add("same");
  else if (oCjk && CJK_RE1.test(tr.replace(CODE_RE, ""))) add("cjk");
  if (tr.trim() !== e.o.trim()) {
    const tn = nums(tr);
    const nm = nums(e.o).filter((n) => { const i = tn.indexOf(n); if (i >= 0) { tn.splice(i, 1); return false; } return true; });
    if (nm.length) add("num", "ตัวเลขไม่ตรง: " + [...new Set(nm)].join(" "));
    const loopRe = /(.{4,}?)\1{4,}/s;
    if (loopRe.test(tr) && !loopRe.test(e.o)) add("loop");
    const ol = visualLen(e.o), tl = visualLen(tr);
    if (ol >= 8) {
      const r = tl / ol, hi = oCjk ? 8 : 4, lo = oCjk ? 0.25 : 0.3;
      if (r > hi) add("len", `ยาวผิดปกติ (${tl} ตัว ต้นฉบับ ${ol}) อาจมีคำอธิบาย/ข้อความอื่นปนมา`);
      else if (r < lo) add("len", `สั้นผิดปกติ (${tl} ตัว ต้นฉบับ ${ol}) อาจแปลไม่ครบ`);
    }
  }
  if (e.t === "msg" && withFit) {
    const lines = tr.split("\n");
    if (S.fit && S.fit.enabled) {
      const est = fitEstimate(e, tr);
      if (est.long || est.boxes > 1)
        add("fit", est.boxes > 1 ? `ยาวเกินกล่อง ตอนใส่ลงเกมจะแบ่งเป็น ${est.boxes} กล่องข้อความ (กดดูตัวอย่าง)`
          : `${est.long} บรรทัดยาวเกินกล่อง ตอนใส่ลงเกมจะตัดบรรทัดให้ (กดดูตัวอย่าง)`);
    } else {
      const lm = S.settings.lineMax;
      const long = lines.filter((l) => visualLen(l) > lm).length;
      if (long) w.push(["", `${long} บรรทัดยาวเกิน ${lm} ตัวอักษร (อาจล้นกล่องข้อความ)`, "fit"]);
      if (lines.length > S.settings.maxLines) w.push(["", `${lines.length} บรรทัด (กล่องข้อความแสดงได้ ${S.settings.maxLines})`, "fit"]);
    }
  }
  for (const [o, t] of S.glossWarn || []) {
    o.lastIndex = 0;
    if (o.test(e.o) && !tr.includes(t)) { add("gloss", `คำว่า ${o.src} ต้องแปลว่า "${t}" (สมุดคำ 📖)`); break; }
  }
  if (e.t === "script" && /["'`]/.test(tr)) add("quote", "มีเครื่องหมายคำพูดในสคริปต์ (โปรแกรมจะใส่ \\ ให้)");
  return w;
}
function warnings(e) { return checkEntry(e, true); }
function isBad(e) { return e.tr && checkEntry(e, false).some((w) => w[0] === "bad"); }
function updateCheckBadge() {
  clearTimeout(S.badgeT);
  S.badgeT = setTimeout(() => {
    const b = $("#btnCheck");
    if (!b || !S.entries.length) return;
    const n = S.entries.filter(isBad).length;
    b.innerHTML = "🩺 ตรวจคำแปล" + (n ? ` <span class="badge-bad">${n}</span>` : "");
    b.title = n ? `มี ${n} ข้อความที่โค้ดเกมหาย/มีขยะจาก AI กดเพื่อดูและซ่อม` : "ตรวจหาโค้ดเกมที่หาย คำที่ยังไม่แปล ฯลฯ";
  }, 400);
}
function showWarns(e, row) {
  const w = warnings(e);
  const box = $(".warns", row);
  box.className = "warns" + (w.some((x) => x[0] === "bad") ? " bad" : "");
  box.innerHTML = w.map((x) => x[0] === "fit" ? `<span class="fitw" title="ดูตัวอย่างในกล่องข้อความ">📐 ${esc(x[1])}</span>` : "⚠ " + esc(x[1])).join("   ");
}
// ---------------------------------------------------------------- จัดข้อความให้พอดีกล่อง (ประมาณ; ตัวจริงคำนวณตอนใส่ลงเกม)
const THAI_RE1 = /[\u0E00-\u0E7F]/;
const THAI_ZW1 = /[ัิ-ฺ็-๎]/;
function fitThaiSize(fs, ow) { const lh = Math.max(36, fs * 1.3); const t = Math.floor((lh - ow) / 1.33); return Math.max(Math.round(fs * 0.7), Math.min(fs, t)); }
function fitWidth(s) {
  const f = S.fit, ts = fitThaiSize(f.font_size, f.outline);
  let w = 0;
  s = s.replace(/\\[A-Za-z]+\[[^\]]*\]|\\[A-Za-z]+<[^>]*>|\\[{}\\$.|!><^]|\\[A-Za-z]+/g, (c) => {
    const u = c[1].toUpperCase();
    if (u === "I" && c.includes("[")) w += 36; else if ((u === "N" || u === "P") && c.includes("[")) w += 6 * 0.6 * ts;
    else if (u === "V" && c.includes("[")) w += 1.5 * f.font_size;
    return "";
  });
  for (const ch of s) {
    if (THAI_ZW1.test(ch)) continue;
    const t = S.fitW[ch];
    if (THAI_RE1.test(ch)) w += (t ?? 0.6) * ts;
    else if (t !== undefined && ch !== " ") w += t * f.font_size;
    else { const o = ch.codePointAt(0); w += (o < 0x1100 || (o >= 0xff61 && o <= 0xffdc) || (o >= 0x2000 && o <= 0x206f) ? 0.5 : 1) * f.font_size; }
  }
  return w;
}
const SEG = (typeof Intl !== "undefined" && Intl.Segmenter) ? new Intl.Segmenter("th", { granularity: "word" }) : null;
function fitCountLines(l, maxw) {
  const lw = fitWidth(l);
  if (lw <= maxw) return 1;
  if (!SEG) return Math.ceil(lw / (maxw * 0.9));
  let n = 1, cur = 0;
  for (const { segment } of SEG.segment(l)) {
    const w = fitWidth(segment);
    if (cur + w > maxw && cur > 0) { n++; cur = segment === " " ? 0 : w; } else cur += w;
  }
  return n;
}
function fitEstimate(e, tr) {
  const f = S.fit;
  const maxw = (e.sc ? f.w_scroll : e.f ? f.w_face : f.w_noface) * 0.96;
  let n = 0, long = 0;
  for (const l of tr.split("\n")) { const k = fitCountLines(l, maxw); if (k > 1) long++; n += k; }
  return { long, lines: n, boxes: e.sc ? 1 : Math.ceil(n / (f.lines || 4)) };
}
async function fitPreview(e) {
  const r = await api("/api/fit_preview", { id: e.id, text: e.tr || "" });
  const f = S.fit, w = e.sc ? f.w_scroll : e.f ? f.w_face : f.w_noface;
  modal("📐 ตัวอย่างในกล่องข้อความ", `
    <p class="muted small">ความกว้างข้อความ ${w}px${e.f ? " (มีรูปหน้า)" : ""} · กล่องละ ${f.lines} บรรทัด · คำแปลในโปรแกรมไม่ถูกเปลี่ยน จัดให้ตอนกด 💾 ใส่คำแปลลงเกม</p>
    ${r.boxes.map((b, i) => `<div class="fitbox"><div class="muted small">กล่องที่ ${i + 1}</div>${b.map((l) => `<div class="fitln">${esc(l) || "&nbsp;"}</div>`).join("")}</div>`).join("")}`, "", false);
}
function onListInput(ev) {
  const ta = ev.target;
  if (ta.tagName !== "TEXTAREA") return;
  const row = ta.closest(".row");
  const e = S.entries[+row.dataset.id];
  e.tr = ta.value;
  S.checkOk && S.checkOk.delete(e.id);
  ta.classList.toggle("done", !!e.tr.trim());
  autosize(ta);
  showWarns(e, row);
  markDirty(e.id, e.tr);
}
async function googleOne(row, btn) {
  const e = S.entries[+row.dataset.id];
  const ta = $("textarea", row);
  if (e.tr && e.tr.trim() && !confirmOverwrite(row)) return;
  btn.disabled = true;
  const old = btn.textContent;
  btn.textContent = "⏳ กำลังแปล...";
  try {
    const r = await api("/api/translate_one", { id: e.id });
    ta.value = r.tr;
    ta.dispatchEvent(new Event("input", { bubbles: true }));
    S.dirtySrc[e.id] = "Google";
    updateOverall(); renderTreeSoon(); updateWhereCount();
  } catch (er) { toast("Google แปลข้อความ #" + e.id + " ไม่ได้: " + er.message, "err", 7000); }
  btn.disabled = false;
  btn.textContent = old;
}
function confirmOverwrite(row) {
  // กดครั้งแรกเมื่อมีคำแปลอยู่แล้ว = เตือนก่อน กดซ้ำภายใน 3 วิ = แปลทับ
  if (row._ow && Date.now() - row._ow < 3000) return true;
  row._ow = Date.now();
  toast("ข้อความนี้แปลไว้แล้ว กด 🌐 Google อีกครั้งเพื่อแปลทับ", "", 3000);
  return false;
}
function onListClick(ev) {
  const fw = ev.target.closest(".fitw");
  if (fw) { fitPreview(S.entries[+fw.closest(".row").dataset.id]); return; }
  const hb = ev.target.closest(".hist");
  if (hb) { openHistory(+hb.closest(".row").dataset.id); return; }
  const se = ev.target.closest(".srced");
  if (se) { openSrcEdit(+se.closest(".row").dataset.id); return; }
  const sb = ev.target.closest(".shiftb");
  if (sb) { openShift(+sb.closest(".row").dataset.id); return; }
  const g = ev.target.closest(".gone");
  if (g) { googleOne(g.closest(".row"), g); return; }
  const sm = ev.target.closest(".same");
  if (sm) { applySame(sm.closest(".row")); return; }
  const b = ev.target.closest(".copy");
  if (!b) return;
  const row = b.closest(".row");
  const e = S.entries[+row.dataset.id];
  const ta = $("textarea", row);
  ta.value = e.o;
  ta.dispatchEvent(new Event("input", { bubbles: true }));
  ta.focus();
}
function onListKey(ev) {
  if (ev.target.tagName !== "TEXTAREA") return;
  if ((ev.key === "Enter" && ev.ctrlKey) || (ev.key === "ArrowDown" && ev.altKey) || (ev.key === "ArrowUp" && ev.altKey)) {
    ev.preventDefault();
    const tas = $$("#list textarea");
    const i = tas.indexOf(ev.target) + (ev.key === "ArrowUp" ? -1 : 1);
    if (i >= tas.length && S.rendered < S.viewList.length) { renderMore(); }
    const all = $$("#list textarea");
    if (all[i]) { all[i].focus(); all[i].scrollIntoView({ block: "center" }); }
  }
}
function onListFocus(ev) {
  $$(".row.focus").forEach((r) => r.classList.remove("focus"));
  const r = ev.target.closest && ev.target.closest(".row");
  if (r) r.classList.add("focus");
}

// ------------------------------------------------------------------ บันทึก
function markDirty(id, tr, src) {
  S.dirty[id] = tr;
  if (src) S.dirtySrc[id] = src; else delete S.dirtySrc[id];
  scheduleSave();
}
function scheduleSave() {
  $("#saveState").textContent = "ยังไม่บันทึก...";
  $("#saveState").className = "save-state dirty";
  clearTimeout(S.saveTimer);
  S.saveTimer = setTimeout(flushSave, 900);
}
async function flushSave() {
  clearTimeout(S.saveTimer);
  const ch = S.dirty;
  if (!Object.keys(ch).length) return;
  const src = S.dirtySrc;
  S.dirty = {};
  S.dirtySrc = {};
  try {
    await api("/api/save", { changes: ch, src });
    $("#saveState").textContent = "บันทึกแล้ว ✓";
    $("#saveState").className = "save-state";
    updateOverall();
    renderTreeSoon();
    updateWhereCount();
  } catch (e) {
    S.dirty = { ...ch, ...S.dirty };  // ที่พิมพ์ใหม่ระหว่างบันทึกต้องชนะของเก่า
    S.dirtySrc = { ...src, ...S.dirtySrc };
    $("#saveState").textContent = "บันทึกไม่สำเร็จ!";
    toast("บันทึกไม่สำเร็จ: " + e.message, "err");
  }
}
function renderTreeSoon() { clearTimeout(S.treeT); S.treeT = setTimeout(renderTree, 300); }
function updateOverall() {
  if (window.ContentHook) ContentHook.changed();
  const [d, t] = groupStats(S.entries);
  const pct = t ? (d * 100) / t : 0;
  $("#overallBar").style.width = pct + "%";
  $("#overallText").textContent = `แปลแล้ว ${d.toLocaleString()} / ${t.toLocaleString()} (${pct.toFixed(1)}%)`;
  updateCheckBadge();
}
window.addEventListener("beforeunload", () => {
  if (Object.keys(S.dirty).length) navigator.sendBeacon && fetch("/api/save", { method: "POST", keepalive: true, headers: { "X-Token": TOKEN, "Content-Type": "application/json" }, body: JSON.stringify({ changes: S.dirty, src: S.dirtySrc }) });
});

// ------------------------------------------------------------------ 🕘 ประวัติคำแปล
const HIST_SRC = { edit: "✏️ แก้เอง", restore: "↩ กลับไปใช้อันเก่า", same: "≡ ใช้กับทุกข้อความที่เหมือนกัน", replace: "ค้นหา/แทนที่",
  import: "⬆ Import", autofix: "🔧 ซ่อมอัตโนมัติ", gloss: "📖 สมุดคำ", shift: "↕ ขยับคำแปลที่เคลื่อน" };
function closeHistory() { const h = $("#histBox"); if (h) h.remove(); }
// เปิดซ้อนบนหน้าต่างอื่นได้ (เช่น 🩺 ตรวจคำแปล) โดยหน้าต่างเดิมยังอยู่
async function openHistory(id) {
  const e = S.entries[id];
  if (!e) return;
  await flushSave();
  let vs;
  try { vs = (await api("/api/history", { id })).versions; } catch (er) { toast(er.message, "err"); return; }
  closeHistory();
  const box = document.createElement("div");
  box.id = "histBox";
  box.className = "modal";
  const when = (v) => v.t ? new Date(v.t * 1000).toLocaleString("th-TH", { dateStyle: "medium", timeStyle: "short" }) : "ก่อนเริ่มเก็บประวัติ";
  box.innerHTML = `<div class="modal-box hist-box"><div class="modal-head"><h2>🕘 ประวัติคำแปล #${id}</h2><button class="btn icon" data-x="1" title="ปิด">✕</button></div>
    <div class="modal-body"><div class="muted small">ต้นฉบับ</div><div class="orig hist-txt">${hlCodes(e.o)}${srcWas(e)}</div>
    ${vs.length ? vs.map((v, i) => `<div class="hist-v${v.cur ? " cur" : ""}">
      <div class="hist-h"><span class="small">${v.cur ? "<b>ใช้อยู่ตอนนี้</b> · " : ""}<span class="muted">${esc(when(v))}${v.s ? " · " + esc(HIST_SRC[v.s] || "🤖 " + v.s) : ""}</span></span>
        ${v.cur || !v.x ? "" : `<button class="btn small" data-use="${i}">↩ ใช้คำแปลนี้</button>`}</div>
      <div class="hist-txt">${v.x ? hlCodes(v.x) : `<span class="muted">(ลบคำแปล)</span>`}</div></div>`).join("")
    : `<p class="muted">ข้อความนี้ยังไม่เคยมีคำแปล</p>`}
    ${vs.length === 1 && vs[0].cur ? `<p class="muted small">ยังไม่มีเวอร์ชันก่อนหน้า จะเริ่มเก็บเมื่อคำแปลนี้ถูกแก้หรือแปลใหม่</p>` : ""}</div></div>`;
  document.body.appendChild(box);
  box.addEventListener("mousedown", (ev) => { if (ev.target === box) closeHistory(); });
  box.addEventListener("click", (ev) => {
    const b = ev.target.closest("button");
    if (!b) return;
    if (b.dataset.use !== undefined) {
      const tr = vs[+b.dataset.use].x;
      applyChanged({ [id]: tr });
      markDirty(id, tr, "restore");
      flushSave();
      toast("กลับไปใช้คำแปลเวอร์ชันนี้แล้ว (อันที่ใช้อยู่ก่อนหน้ายังอยู่ในประวัติ)", "ok");
    }
    closeHistory();
  });
}

// ------------------------------------------------------------------ modal
function modal(title, bodyHtml, footHtml = "", wide = false) {
  $("#modalTitle").textContent = title;
  const oldBody = $("#modalBody");
  const nb = oldBody.cloneNode(false);  // ล้าง event listener ของหน้าต่างก่อน
  oldBody.replaceWith(nb);
  nb.innerHTML = bodyHtml;
  $("#modalFoot").innerHTML = footHtml;
  $(".modal-box").style.width = wide ? "min(1100px,100%)" : "";
  $("#modal").classList.remove("hidden");
  return $("#modalBody");
}
function closeModal() { $("#modal").classList.add("hidden"); S.onModalClose && S.onModalClose(); S.onModalClose = null; }

function scopeOptions(def = "view") {
  const v = S.view;
  const g = v && S.groups[v.gid];
  const n = currentEntries().length;
  const nc = S.checked.size ? checkedIds().length : 0;
  const opts = [
    ...(nc ? [["checked", `ฉากที่ติ๊กไว้ในแถบซ้าย (${S.checked.size} รายการ, ${nc} ข้อความ)`]] : []),
    ["view", `หน้าที่เปิดอยู่: ${viewTitle()} (${n})`],
    ...(v && v.type === "sub" ? [["group", `ทั้ง ${g.name} (${(S.byGroup[v.gid] || []).length})`]] : []),
    ["dialog", `บทสนทนาทั้งหมด (${S.entries.filter((e) => S.groups[e.g].kind !== "other").length})`],
    ["other", `ข้อความอื่นๆ ทั้งหมด (${S.entries.filter((e) => S.groups[e.g].kind === "other").length})`],
    ["all", `ทั้งเกม (${S.entries.length})`],
    ...(S.checkIds && S.checkIds.length ? [["check", `ข้อความที่ 🩺 ตรวจพบปัญหา (${S.checkIds.length})`]] : []),
    ...(S.glossMiss && S.glossMiss.length ? [["gloss", `ข้อความที่ยังไม่ได้ใช้คำในสมุดคำ 📖 (${S.glossMiss.length})`]] : []),
    ...(S.voiceIds && S.voiceIds.length ? [["voice", `บทของตัวละครที่เพิ่งตั้งสรรพนาม 🗣 (${S.voiceIds.length})`]] : []),
  ];
  return opts.map(([k, t]) => `<label><input type="radio" name="scope" value="${k}" ${k === def ? "checked" : ""}> ${esc(t)}</label>`).join("");
}
function scopeIds(scope) {
  let list;
  if (scope === "checked") return checkedIds();
  if (scope === "gloss") return [...(S.glossMiss || [])];
  if (scope === "check") return [...(S.checkIds || [])];
  if (scope === "voice") return [...(S.voiceIds || [])];
  if (scope === "view") list = currentEntries();
  else if (scope === "group") list = S.byGroup[S.view.gid];
  else if (scope === "dialog") list = S.entries.filter((e) => S.groups[e.g].kind !== "other");
  else if (scope === "other") list = S.entries.filter((e) => S.groups[e.g].kind === "other");
  else list = S.entries;
  return list.map((e) => e.id);
}
function safeName(s) { return (s || "export").replace(/[\\/:*?"<>|\s]+/g, "_").slice(0, 60); }

// ------------------------------------------------------------------ Export
async function openExport(defScope) {
  await flushSave();
  const body = modal("Export ข้อความ (นำไปให้ AI แปล)", `
    <div class="field"><label class="h">ข้อความที่จะส่งออก</label><div class="opts" style="flex-direction:column">${scopeOptions(defScope || "view")}</div></div>
    <div class="field opts">
      <label><input type="checkbox" id="exTodo" ${["check", "gloss", "voice"].includes(defScope) ? "" : "checked"}> เฉพาะที่ยังไม่แปล</label>
      <label><input type="checkbox" id="exPrompt" ${S.settings.prompt ? "checked" : ""}> ใส่คำสั่งสำหรับ AI ไว้ด้านบน</label>
      <label title="เช่น \\N[1] \\C[2] จะกลายเป็น ⟦1⟧ ⟦2⟧ ตอน Import โปรแกรมจะใส่โค้ดจริงกลับให้เอง"><input type="checkbox" id="exMask" ${S.settings.maskCodes ? "checked" : ""}> แทนโค้ดเกมด้วย ⟦1⟧ ⟦2⟧ (กัน AI แปล/แก้โค้ด)</label>
    </div>
    <div class="field"><label class="h">รูปแบบ</label><div class="opts">
      <label><input type="radio" name="fmt" value="txt" checked> ข้อความสำหรับ AI (&lt;&lt;&lt;เลข&gt;&gt;&gt;)</label>
      <label><input type="radio" name="fmt" value="csv"> CSV (Excel / Google Sheets)</label>
      <label><input type="radio" name="fmt" value="json"> JSON</label>
    </div></div>
    <div class="field"><label class="h">แบ่งเป็นชุดสำหรับวางในแชท AI</label>
      <div class="opts"><label><input type="radio" name="chunkBy" value="chars" ${S.settings.chunkBy !== "count" ? "checked" : ""}> ชุดละไม่เกิน <input type="number" id="exChunk" value="${S.settings.chunk}" min="500" step="500" style="width:90px"> ตัวอักษร</label>
      <label><input type="radio" name="chunkBy" value="count" ${S.settings.chunkBy === "count" ? "checked" : ""}> ชุดละ <input type="number" id="exChunkN" value="${S.settings.chunkN}" min="1" step="10" style="width:70px"> ข้อความ</label></div>
      <div class="muted small">ตัดชุดเฉพาะระหว่างข้อความ ไม่ตัดกลางไดอาล็อก (AI ส่วนใหญ่รับได้ราว 5,000-15,000 ตัวอักษรต่อครั้ง ถ้าคำตอบ AI ขาดท้าย ให้ลดขนาดชุดลง)</div>
      <div class="chunks" id="exChunks"></div>
    </div>
    <textarea class="preview" id="exPreview" readonly></textarea>
    <div class="muted small" id="exInfo"></div>`,
    `<button class="btn" id="exSave">💾 บันทึกเป็นไฟล์...</button><button class="btn primary" id="exCopyAll">📋 คัดลอกทั้งหมด</button>`, true);
  const state = { text: "", chunks: [] };
  const refresh = async () => {
    const scope = $("input[name=scope]:checked", body).value;
    const fmt = $("input[name=fmt]:checked", body).value;
    S.settings.chunk = +$("#exChunk").value || 8000;
    S.settings.chunkBy = $("input[name=chunkBy]:checked", body).value;
    S.settings.chunkN = Math.max(1, +$("#exChunkN").value || 50);
    S.settings.prompt = $("#exPrompt").checked;
    S.settings.maskCodes = $("#exMask").checked;
    saveSettingsLocal();
    const r = await api("/api/export", { ids: scopeIds(scope), fmt, only_untranslated: $("#exTodo").checked, mask_codes: fmt === "txt" && S.settings.maskCodes });
    const nf = Object.keys(r.changed || {}).length;
    if (nf) {
      applyChanged(r.changed);
      toast(`ใส่คำแปลจากสมุดคำ 📖 ให้แล้ว ${nf} ข้อความ (มีแต่ชื่อ / คำที่กำหนดไว้ ไม่ต้องส่งให้ AI)`, "ok", 6000);
    }
    state.fmt = fmt;
    state.text = r.text;
    state.count = r.count;
    state.chunks = fmt === "txt" ? splitChunks(r.text, S.settings.chunkBy === "count" ? 0 : S.settings.chunk, S.settings.chunkBy === "count" ? S.settings.chunkN : 0) : [r.text];
    // คำสั่งถึง AI ทำแยกต่อชุด (บอกสรรพนามเฉพาะตัวละครที่อยู่ในชุดนั้น)
    const withPrompt = fmt === "txt" && S.settings.prompt;
    state.preFor = (t) => withPrompt ? aiPrompt(S.settings.maskCodes) + extraPrompt(r, t) + "\n" : "";
    $("#exPreview").value = (state.preFor(state.chunks[0]) + state.chunks[0]).slice(0, 200000);
    $("#exInfo").textContent = `${r.count} ข้อความ · ${r.text.length.toLocaleString()} ตัวอักษร` + (state.chunks.length > 1 ? ` · ${state.chunks.length} ชุด` : "");
    $("#exChunks").innerHTML = state.chunks.length > 1 ? state.chunks.map((c, i) => `<button class="btn small" data-i="${i}">📋 ชุด ${i + 1}</button>`).join("") : "";
  };
  body.addEventListener("change", refresh);
  $("#exChunks").addEventListener("click", async (ev) => {
    const b = ev.target.closest("button"); if (!b) return;
    const i = +b.dataset.i;
    await copyText(state.preFor(state.chunks[i]) + state.chunks[i]);
    S.lastCopied = chunkIds(state.chunks[i]);
    $("#exPreview").value = state.preFor(state.chunks[i]) + state.chunks[i];
    b.classList.add("copied");
    toast(`คัดลอกชุด ${i + 1}/${state.chunks.length} แล้ว นำไปวางในแชท AI ได้เลย`, "ok");
  });
  $("#exCopyAll").onclick = async () => { await copyText(state.preFor(state.text) + state.text); S.lastCopied = state.fmt === "txt" ? chunkIds(state.text) : null; toast("คัดลอกแล้ว", "ok"); };
  $("#exSave").onclick = async () => {
    const ext = state.fmt;
    const name = safeName(S.proj.title) + "_" + safeName(viewTitleShort()) + "." + ext;
    const def = await api("/api/export_default_path", { name });
    let path = (await api("/api/pick", { kind: "save", start: def.path })).path;
    if (!path) {
      if (S.mode === "window" || navigator.userAgent.includes("Windows")) { /* ผู้ใช้กดยกเลิก */ return; }
      path = def.path;
    }
    const scope = $("input[name=scope]:checked", body).value;
    const r = await api("/api/export", { ids: scopeIds(scope), fmt: state.fmt, only_untranslated: $("#exTodo").checked, mask_codes: state.fmt === "txt" && S.settings.maskCodes, save_path: path });
    toast("บันทึกแล้ว: " + r.path, "ok", 6000);
  };
  await refresh();
}
function chunkIds(t) { return [...t.matchAll(/^<<<(\d+)(?:\|[^>\n]*)?>>>/gm)].map((m) => +m[1]); }
function viewTitleShort() { const v = S.view; if (!v) return "all"; return v.type === "search" ? "search" : (S.groups[v.gid] || {}).name || "all"; }
// แบ่งเป็นชุด ตัดเฉพาะก่อนหัวข้อ <<<เลข>>> เท่านั้น (ไม่ตัดกลางไดอาล็อก แม้ข้อความเดียวจะยาวเกินขนาดชุด)
// size = จำกัดจำนวนตัวอักษร, count = จำกัดจำนวนข้อความ (0 = ไม่จำกัด)
function splitChunks(text, size, count = 0) {
  const blocks = text.replace(/\n+$/, "").split(/\n(?=<<<\d+(?:\|[^>\n]*)?>>>)/);
  const out = [];
  let cur = "", n = 0;
  for (const b of blocks) {
    if (cur && ((size && cur.length + 1 + b.length > size) || (count && n >= count))) { out.push(cur + "\n"); cur = ""; n = 0; }
    cur += (cur ? "\n" : "") + b;
    n++;
  }
  if (cur.trim()) out.push(cur.replace(/\n*$/, "\n"));
  return out.length ? out : [""];
}
async function copyText(t) {
  try { await navigator.clipboard.writeText(t); return; } catch (e) { /* fallback */ }
  const ta = document.createElement("textarea");
  ta.value = t; document.body.appendChild(ta); ta.select(); document.execCommand("copy"); ta.remove();
}

// ------------------------------------------------------------------ Import
function openImport() {
  const body = modal("Import คำแปล", `
    <p class="muted">วางคำตอบจาก AI ที่นี่ (ต้องมีบรรทัด <code>&lt;&lt;&lt;เลข&gt;&gt;&gt;</code> เหมือนตอน export) หรือเปิดไฟล์ .txt / .csv / .json
    ข้อความที่ไม่มีเลขตรงกันจะถูกข้าม วางทีละชุดได้</p>
    <textarea class="preview" id="imText" placeholder="วางข้อความที่แปลแล้วที่นี่..."></textarea>
    <div class="muted small" id="imInfo"></div>`,
    `<button class="btn" id="imFile">📂 เปิดไฟล์...</button><button class="btn" id="imTexts">📥 โฟลเดอร์ texts_ (โปรแกรมเดิม)</button><button class="btn primary" id="imGo">⬆ นำเข้า</button>`, true);
  const ta = $("#imText", body);
  ta.addEventListener("input", () => {
    const n = (ta.value.match(/^\s*<<<\s*\d+\s*(?:\|[^>\n]*)?>>>/gm) || []).length;
    $("#imInfo").textContent = n ? `พบ ${n} รายการ` : "";
  });
  setTimeout(() => ta.focus(), 50);
  $("#imGo").onclick = async () => {
    if (!ta.value.trim()) return toast("ยังไม่ได้วางข้อความ", "err");
    try { afterImport(await api("/api/import", { content: ta.value })); } catch (e) { toast(e.message, "err", 8000); }
  };
  $("#imFile").onclick = async () => {
    const p = (await api("/api/pick", { kind: "file" })).path;
    if (!p) { if (S.mode !== "window") pickLocalFile(); return; }
    try { afterImport(await api("/api/import_path", { path: p })); } catch (e) { toast(e.message, "err", 8000); }
  };
  $("#imTexts").onclick = importTextsFolder;
}
async function importTextsFolder() {
  const p = (await api("/api/pick", { kind: "folder" })).path;
  if (!p) return;
  try { afterImport(await api("/api/import_path", { path: p })); } catch (e) { toast(e.message, "err", 8000); }
}
function pickLocalFile(use) {
  use = use || (async (content, fmt) => {
    try { afterImport(await api("/api/import", { content, fmt })); } catch (e) { toast(e.message, "err", 8000); }
  });
  const inp = document.createElement("input");
  inp.type = "file"; inp.accept = ".txt,.csv,.json";
  inp.onchange = async () => {
    const f = inp.files[0]; if (!f) return;
    const text = await f.text();
    use(text, f.name.toLowerCase().endsWith(".csv") ? "csv" : f.name.toLowerCase().endsWith(".json") ? "json" : null);
  };
  inp.click();
}
function afterImport(r) {
  applyChanged(r.changed || {});
  closeModal();
  let msg = `นำเข้าคำแปลแล้ว ${r.count} รายการ`;
  if (r.found !== undefined && r.found !== r.count) msg += ` (พบ ${r.found}, ข้ามที่ว่าง/เหมือนต้นฉบับ ${r.found - r.count})`;
  // เทียบกับชุดที่คัดลอกไปล่าสุด: คำตอบ AI ขาดท้ายหรือไม่
  let missing = [];
  if (r.ids && S.lastCopied && S.lastCopied.length) {
    const got = new Set(r.ids);
    if (S.lastCopied.some((id) => got.has(id))) missing = S.lastCopied.filter((id) => !got.has(id) && !(S.entries[id] && S.entries[id].tr));
  }
  if (r.cut_off || missing.length) {
    msg += `\n⚠ คำตอบ AI ขาดท้าย` + (missing.length ? ` ยังไม่ได้ ${missing.length} ข้อความ (#${missing.slice(0, 5).join(", #")}${missing.length > 5 ? ", ..." : ""})` : "")
      + ` เปิด Export (ติ๊ก "เฉพาะที่ยังไม่แปล") แล้วคัดลอกใหม่ หรือลดขนาดชุดลง`;
  }
  if (r.code_lost && r.code_lost.length) {
    msg += `\n⚠ ${r.code_lost.length} รายการโค้ดเกมหาย/ถูกแก้ (เช่น \\N[1]) กด 🩺 ตรวจคำแปล เพื่อซ่อม/แปลใหม่`;
    S.filter = "warn";
    $$("#segFilter button").forEach((x) => x.classList.toggle("active", x.dataset.f === "warn"));
    renderList();
  }
  if (r.term_miss && r.term_miss.length) {
    msg += `\n⚠ ${r.term_miss.length} รายการ AI ไม่ได้ใช้คำที่กำหนดไว้ในสมุดคำ 📖 (ดูได้ที่ตัวกรอง "มีคำเตือน" หรือเปิด 📖 > แปลใหม่)`;
    S.glossMiss = [...new Set([...(S.glossMiss || []), ...r.term_miss])];
  }
  if (r.moved || r.gone) msg += `\nเลขข้อเปลี่ยนไปตั้งแต่ตอน Export: ย้ายไปข้อที่ถูกให้แล้ว ${r.moved || 0}` + (r.gone ? `, ไม่พบข้อเดิม ${r.gone} (ข้าม)` : "");
  if (r.shift && r.shift.length) {
    msg += `\n⚠ คำแปลอาจเคลื่อนไม่ตรงข้อ ${r.shift.length} ช่วง (เริ่ม #${r.shift[0].first}) ดูและแก้ในหน้าต่างที่เปิดขึ้นมา`;
    openShift();
  }
  toast(msg, r.count ? ((r.shift && r.shift.length) || (r.code_lost && r.code_lost.length) || (r.term_miss && r.term_miss.length) || r.cut_off || missing.length ? "err" : "ok") : "err", 12000);
}
function applyChanged(changed) {
  for (const [id, tr] of Object.entries(changed)) {
    const e = S.entries[+id];
    if (!e) continue;
    e.tr = tr;
    S.checkOk && S.checkOk.delete(e.id);
    const row = $(`.row[data-id="${id}"]`);
    if (row) { const ta = $("textarea", row); ta.value = tr; ta.classList.toggle("done", !!tr); autosize(ta); showWarns(e, row); }
    if (S.chkSync) S.chkSync(e.id);
  }
  updateOverall();
  renderTree();
  updateWhereCount();
}

const LLM_HELP = {
  ollama: `<b>AI ในเครื่อง ฟรี ไม่ต้องใช้เน็ต</b> (ต้องมีการ์ดจอแรงพอ ยิ่งโมเดลใหญ่ยิ่งแปลดีแต่ช้า)<br>
    1. โหลด Ollama ที่ <code>ollama.com/download</code> ติดตั้งแล้วเปิดทิ้งไว้<br>
    2. เปิด Command Prompt พิมพ์ <code>ollama pull qwen2.5:7b</code> (การ์ดจอ 8GB) หรือ <code>ollama pull qwen2.5:14b</code> (12-16GB) หรือ <code>qwen2.5:3b</code> (เครื่องเบา)<br>
    &nbsp;&nbsp;&nbsp;โมเดลภาษาไทย Typhoon: ค้นหา "typhoon" ที่ <code>ollama.com/search</code> แล้ว pull ตามชื่อที่เห็น<br>
    3. กด "📋 ดึงรายชื่อโมเดล" แล้วเลือกโมเดล → "ทดสอบ"`,
  lmstudio: `<b>AI ในเครื่อง ฟรี ไม่ต้องใช้เน็ต</b> แบบมีหน้าจอ เลือกโมเดลง่าย<br>
    1. โหลด LM Studio ที่ <code>lmstudio.ai</code> → แท็บค้นหา พิมพ์ <code>qwen2.5 7b instruct</code> หรือ <code>typhoon</code> แล้วดาวน์โหลด<br>
    2. ไปแท็บ Developer (ไอคอน &lt;/&gt;) โหลดโมเดล แล้วกด Start Server (พอร์ต 1234)<br>
    3. กด "📋 ดึงรายชื่อโมเดล" แล้วเลือกโมเดล → "ทดสอบ"`,
  gemini: `<b>ฟรีรายวัน</b> (มีโควตาต่อนาที/ต่อวัน ถ้าเต็มโปรแกรมจะรอแล้วแปลต่อเอง ถ้าโควตาวันนี้หมดจะสลับไป API สำรองที่ตั้งไว้ด้านล่าง หรือหยุดและบอก)<br>
    1. เข้า <code>aistudio.google.com/apikey</code> ล็อกอิน Google → Create API key → คัดลอกมาวาง<br>
    2. โมเดลแนะนำ <code>gemini-3.5-flash-lite</code> (กด "📋 ดึงรายชื่อโมเดล" เพื่อดูรุ่นที่ใช้ได้) → "ทดสอบ"<br>
    เนื้อหาผู้ใหญ่บางฉากอาจถูกปฏิเสธ จะขึ้นในรายงานปัญหา แล้วใช้ Google แปลที่เหลือได้`,
  groq: `<b>ฟรี เร็วมาก</b> (มีโควตาต่อนาที/ต่อวัน โปรแกรมรอเองเมื่อเต็ม)<br>
    1. เข้า <code>console.groq.com/keys</code> สมัคร → Create API Key → คัดลอกมาวาง<br>
    2. โมเดลแนะนำ <code>llama-3.3-70b-versatile</code> หรือ qwen (กด "📋 ดึงรายชื่อโมเดล") → "ทดสอบ"`,
  custom: `เซิร์ฟเวอร์อื่นที่รองรับ OpenAI API (เช่น OpenRouter, vLLM, koboldcpp) ใส่ที่อยู่ที่ลงท้ายด้วย <code>/v1</code> key และชื่อโมเดล`,
};
// ------------------------------------------------------------------ งานเบื้องหลัง (Google / ใส่ลงเกม)
async function openTranslate(defScope) {
  await flushSave();
  let st;
  try { st = await api("/api/mt_settings", {}); } catch (e) { toast(e.message, "err"); return; }
  const def = defScope || (S.checked.size ? "checked" : "view");
  const body = modal("แปลอัตโนมัติ (ทีละฉาก)", `
    <div class="field"><label class="h">แปลด้วย</label><div class="opts">
      <label><input type="radio" name="eng" value="google" ${st.engine !== "claude" ? "checked" : ""}> 🌐 Google Translate (ฟรี เร็ว คุณภาพพอใช้)</label>
      <label><input type="radio" name="eng" value="llm" ${st.engine === "llm" ? "checked" : ""}> 🖥️ AI ในเครื่อง / AI ฟรี (Ollama, LM Studio, Gemini, Groq · เห็นบริบท + ชื่อตัวละคร)</label>
      <label><input type="radio" name="eng" value="claude" ${st.engine === "claude" ? "checked" : ""}> 🤖 Claude (แปลเป็นธรรมชาติ เข้าใจบริบท ต้องมี API key คิดเงินตามใช้)</label>
    </div></div>
    <div id="llmBox" class="claude-box ${st.engine === "llm" ? "" : "hidden"}">
      <div class="field"><label class="h">ใช้ AI ตัวไหน</label><select id="lprov">${Object.entries(st.llm).map(([k, v]) => `<option value="${k}" ${k === st.llm_provider ? "selected" : ""}>${esc(v.name)}</option>`).join("")}</select></div>
      <div class="muted small llm-help" id="lhelp"></div>
      <div class="field"><label class="h">ที่อยู่ API</label><input id="lurl" style="width:100%" spellcheck="false"></div>
      <div class="field" id="lkeyRow"><label class="h">API key</label><input id="lkey" type="password" style="width:100%" autocomplete="off" spellcheck="false" placeholder="วาง key ที่นี่"></div>
      <div class="field"><label class="h">โมเดล</label>
        <div class="path-row" style="max-width:none"><input id="lmodel" list="lmodels" spellcheck="false" placeholder="ชื่อโมเดล"><datalist id="lmodels"></datalist>
        <button class="btn" id="llist">📋 ดึงรายชื่อโมเดล</button><button class="btn" id="ltest">ทดสอบ</button></div>
        <div class="muted small" id="lres"></div></div>
      <div class="field"><label class="h">🔁 API สำรอง (สลับให้เองเมื่อตัวที่ใช้อยู่โควตาหมด / key ใช้ไม่ได้ / ล่ม)</label>
        <div id="lfb" class="fb-list"></div>
        <label class="small"><input type="checkbox" id="lfbg" ${st.fallback_google ? "checked" : ""}> ถ้า AI ทุกตัวใช้ไม่ได้ ให้ใช้ 🌐 Google แปลส่วนที่เหลือต่อ</label>
        <div class="muted small">ติ๊กตัวที่จะใช้สำรอง เรียงลำดับด้วย ▲▼ · ตั้ง key/โมเดลของแต่ละตัวได้โดยเลือกใน "ใช้ AI ตัวไหน" ด้านบน (ค่าที่ใส่จะจำแยกตามตัว) · คำแปลที่ได้แล้วไม่หายตอนสลับ</div></div>
    </div>
    <div id="claudeBox" class="claude-box ${st.engine === "claude" ? "" : "hidden"}">
      <div class="field"><label class="h">Claude API key</label>
        <div class="path-row" style="max-width:none"><input id="ckey" type="password" placeholder="sk-ant-..." value="${esc(st.key_mask)}" autocomplete="off" spellcheck="false">
        <button class="btn" id="ctest">ทดสอบ key</button></div>
        <div class="muted small">ขอ key ได้ที่ console.anthropic.com → API Keys (ต้องเติมเครดิต) · key เก็บไว้ในไฟล์ settings.json ของโปรแกรมในเครื่องนี้เท่านั้น <span id="ctestRes"></span></div></div>
      <div class="field"><label class="h">โมเดล</label><select id="cmodel">${st.models.map((m) => `<option value="${m.id}" ${m.id === st.claude_model ? "selected" : ""}>${esc(m.name)} · $${m.in}/$${m.out} ต่อล้าน token</option>`).join("")}</select></div>

    </div>
    <div id="noteBox" class="${st.engine === "google" ? "hidden" : ""}">
      <div class="field"><label class="h">คำสั่งเพิ่มเติมถึง AI (ไม่บังคับ)</label>
        <textarea id="cnote" rows="2" style="width:100%" placeholder="เช่น ให้ตัวเอกพูดแทนตัวเองว่า 'ฉัน' ลงท้าย 'ค่ะ', แม่พูดแบบผู้ดี, ใช้คำหยาบได้ตามต้นฉบับ">${esc(st.claude_note)}</textarea></div>
    </div>
    <div class="field"><label class="h">ข้อความที่จะแปล</label><div class="opts" style="flex-direction:column">${scopeOptions(def)}</div>
      <div class="muted small">💡 ติ๊กช่องหน้าชื่อฉาก/หมวดในแถบซ้ายเพื่อเลือกหลายฉาก</div></div>
    <div class="field opts"><label><input type="checkbox" id="gOver" ${["gloss", "check", "voice"].includes(def) ? "checked" : ""}> แปลทับข้อความที่แปลไว้แล้ว</label></div>
    <div class="muted" id="estInfo"></div>`,
    `<button class="btn primary" id="gGo">▶ เริ่มแปล</button>`);
  const eng = () => $("input[name=eng]:checked", body).value;
  let curProv = st.llm_provider in st.llm ? st.llm_provider : "ollama";
  const lp = () => curProv;
  const fillLlm = () => {
    const v = st.llm[lp()];
    $("#lurl").value = v.url || ""; $("#lmodel").value = v.model || ""; $("#lkey").value = v.key_mask || "";
    $("#lkeyRow").classList.toggle("hidden", !v.need_key && lp() !== "custom");
    $("#lhelp").innerHTML = LLM_HELP[lp()] || "";
    $("#lres").textContent = "";
  };
  // ลำดับ API สำรอง: ตัวที่เปิดใช้ (เรียงตามที่ตั้ง) แล้วตามด้วยตัวที่เหลือ
  let fbOn = new Set((st.llm_fallback || []).filter((k) => k in st.llm));
  let fbOrder = [...(st.llm_fallback || []).filter((k) => k in st.llm), ...Object.keys(st.llm).filter((k) => !fbOn.has(k))];
  const renderFb = () => {
    const rows = fbOrder.filter((k) => k !== lp());
    $("#lfb").innerHTML = rows.map((k, i) => {
      const v = st.llm[k];
      const stt = v.ready ? `✅ ${esc(v.model)}` : v.need_key && !v.key_mask ? "⚠️ ยังไม่ได้ใส่ key" : !v.model ? "⚠️ ยังไม่ได้เลือกโมเดล" : "⚠️ ยังไม่พร้อม";
      return `<div class="fb-row"><label><input type="checkbox" data-fb="${k}" ${fbOn.has(k) ? "checked" : ""}> ${fbOn.has(k) ? `<b>${[...rows].filter((x) => fbOn.has(x)).indexOf(k) + 1}.</b> ` : ""}${esc(v.name)}</label>
        <span class="muted small">${stt}</span><span class="fb-btns"><button class="btn tiny" data-up="${k}" ${i ? "" : "disabled"}>▲</button><button class="btn tiny" data-down="${k}" ${i < rows.length - 1 ? "" : "disabled"}>▼</button></span></div>`;
    }).join("");
  };
  $("#lfb").onclick = (ev) => {
    const b = ev.target.closest("button");
    if (!b) return;
    ev.preventDefault();
    const k = b.dataset.up || b.dataset.down;
    const rows = fbOrder.filter((x) => x !== lp());
    const i = rows.indexOf(k), j = b.dataset.up ? i - 1 : i + 1;
    if (j < 0 || j >= rows.length) return;
    [rows[i], rows[j]] = [rows[j], rows[i]];
    fbOrder = [lp(), ...rows];
    renderFb();
  };
  $("#lfb").onchange = (ev) => {
    const k = ev.target.dataset.fb;
    if (!k) return;
    if (ev.target.checked) {
      fbOn.add(k);
      if (!st.llm[k].ready) toast(`${st.llm[k].name} ยังไม่พร้อม: เลือกใน "ใช้ AI ตัวไหน" แล้วใส่ key/โมเดลก่อน (ไม่งั้นจะถูกข้าม)`, "err", 7000);
    } else fbOn.delete(k);
    renderFb();
  };
  fillLlm();
  renderFb();
  $("#lprov").onchange = async () => { await saveCfg(); curProv = $("#lprov").value; fillLlm(); renderFb(); };
  const llmBody = () => ({ llm_provider: lp(), llm_url: $("#lurl").value, llm_model: $("#lmodel").value, llm_key: $("#lkey").value,
    llm_fallback: fbOrder.filter((k) => fbOn.has(k) && k !== lp()), fallback_google: $("#lfbg").checked });
  const saveCfg = async () => {
    const r = await api("/api/mt_settings", { engine: eng(), claude_key: $("#ckey").value, claude_model: $("#cmodel").value, claude_note: $("#cnote").value, line_max: S.settings.lineMax, max_lines: S.settings.maxLines, ...llmBody() });
    st.llm = r.llm;
    renderFb();
    return r;
  };
  $("#llist").onclick = async () => {
    $("#lres").textContent = "กำลังดึงรายชื่อ...";
    await saveCfg();
    const r = await api("/api/llm_models", { provider: lp() }).catch((e) => ({ ok: false, msg: e.message }));
    if (!r.ok) { $("#lres").textContent = "❌ " + r.msg; return; }
    $("#lmodels").innerHTML = r.models.map((m) => `<option value="${esc(m)}">`).join("");
    $("#lres").textContent = r.models.length ? `พบ ${r.models.length} โมเดล: ${r.models.slice(0, 12).join(", ")}${r.models.length > 12 ? " ..." : ""} (คลิกช่องโมเดลเพื่อเลือก)` : "ไม่พบโมเดล (Ollama: ใช้คำสั่ง ollama pull ก่อน / LM Studio: โหลดโมเดลก่อน)";
    if (!$("#lmodel").value && r.models[0]) $("#lmodel").value = r.models[0];
  };
  $("#ltest").onclick = async () => {
    $("#lres").textContent = "กำลังทดสอบ... (AI ในเครื่องครั้งแรกอาจใช้เวลาโหลดโมเดล 10-60 วินาที)";
    await saveCfg();
    const r = await api("/api/llm_test", { provider: lp() }).catch((e) => ({ ok: false, msg: e.message }));
    $("#lres").textContent = r.ok ? r.msg : "❌ " + r.msg;
  };
  const est = async () => {
    const ids = scopeIds($("input[name=scope]:checked", body).value);
    try {
      const r = await api("/api/estimate", { ids, overwrite: $("#gOver").checked, model: $("#cmodel").value });
      if (!$("#estInfo")) return;
      $("#estInfo").textContent = `จะแปล ${r.count.toLocaleString()} ข้อความ (${r.chars.toLocaleString()} ตัวอักษร)` +
        (eng() === "claude" && r.count ? ` · ค่าใช้จ่าย Claude ประมาณ $${r.cost < 0.01 ? "<0.01" : r.cost.toFixed(2)} (กะคร่าวๆ)` : "");
    } catch (e) { /* ignore */ }
  };
  body.addEventListener("change", (e) => {
    if (e.target.name === "eng") {
      $("#claudeBox").classList.toggle("hidden", eng() !== "claude");
      $("#llmBox").classList.toggle("hidden", eng() !== "llm");
      $("#noteBox").classList.toggle("hidden", eng() === "google");
    }
    est();
  });
  $("#ctest").onclick = async () => {
    $("#ctestRes").textContent = " กำลังทดสอบ...";
    await saveCfg();
    const r = await api("/api/test_key", {}).catch((e) => ({ ok: false, msg: e.message }));
    $("#ctestRes").textContent = (r.ok ? " ✅ " : " ❌ ") + r.msg;
  };
  est();
  $("#gGo").onclick = async () => {
    const st2 = await saveCfg();
    if (eng() === "claude" && !st2.has_key) { toast("ใส่ API key ของ Claude ก่อน", "err"); return; }
    if (eng() === "llm" && !$("#lmodel").value.trim()) { toast("เลือกโมเดลก่อน (กด 📋 ดึงรายชื่อโมเดล)", "err"); return; }
    if (eng() === "llm" && st2.llm[lp()].need_key && !st2.llm[lp()].key_mask) { toast("ใส่ API key ก่อน", "err"); return; }
    const ids = scopeIds($("input[name=scope]:checked", body).value);
    try {
      await api("/api/translate", { ids, engine: eng(), overwrite: $("#gOver").checked });
      jobModal(eng() === "claude" ? "แปลด้วย Claude" : eng() === "llm" ? "แปลด้วย " + st2.llm[lp()].name : "แปลด้วย Google");
    } catch (e) { toast(e.message, "err"); }
  };
}
const openGoogle = () => openTranslate();
function jobModal(title) {
  modal(title, `<div class="bar" style="height:10px;margin-bottom:10px"><div id="jobBar"></div></div><div class="muted small hidden" id="jobActive"></div><div class="log" id="jobLog"></div><div id="jobIssues"></div>`,
    `<button class="btn" id="jobCancel">⏹ หยุด</button><button class="btn primary hidden" id="jobPlay">▶ เล่นเกม</button><button class="btn" id="jobOk">ปิด (ทำงานต่อเบื้องหลัง)</button>`);
  $("#jobCancel").onclick = () => api("/api/cancel", {});
  $("#jobOk").onclick = closeModal;
  $("#jobLog").textContent = (S.job && S.job.text) || "";
  if (S.job && S.job.polling) { renderIssues($("#jobIssues")); return; }
  S.job = { n: 0, cs: 0, text: "", polling: true, title };
  S.lastIssues = []; S.lastFatal = null;
  pollJob();
}
async function pollJob() {
  const J = S.job;
  try {
    // งานที่ล้มเหลวมีช่อง error ในผลลัพธ์ จึงอ่านเองไม่ผ่าน api() (ซึ่งจะโยน error แล้วหน้าจอค้าง)
    const jr = await fetch(`/api/job?since=${J.n}&cs=${J.cs}`, { headers: { "X-Token": TOKEN } });
    if (!jr.ok) throw new Error("HTTP " + jr.status);
    const j = await jr.json();
    J.n = j.n; J.cs = j.cn;
    if (j.log.length) J.text += j.log.join("\n") + "\n";
    const log = $("#jobLog");
    if (log) { log.textContent = J.text; log.scrollTop = log.scrollHeight; }
    if (j.changes.length) { const ch = {}; for (const [id, tr] of j.changes) ch[id] = tr; applyChanged(ch); }
    if (j.issues && j.issues.length !== (J.nIssues || 0)) { J.nIssues = j.issues.length; S.lastIssues = j.issues; S.lastFatal = j.fatal; renderIssues($("#jobIssues")); }
    const ja = $("#jobActive");
    if (ja) { ja.classList.toggle("hidden", !j.active); ja.textContent = "กำลังใช้: " + (j.active || ""); }
    const [a, b] = j.progress;
    const pct = b ? (a * 100) / b : j.running ? 30 : 100;
    if ($("#jobBar")) $("#jobBar").style.width = pct + "%";
    const badge = $("#jobBadge");
    badge.classList.toggle("hidden", !j.running);
    badge.textContent = `⏳ ${J.title}` + (b ? ` ${a}/${b}` : "...");
    if (!j.running) {
      J.polling = false;
      if ($("#jobCancel")) $("#jobCancel").classList.add("hidden");
      if ($("#jobOk")) $("#jobOk").textContent = "ปิด";
      if (j.result && j.result.update_ready && $("#jobPlay")) {
        const pb = $("#jobPlay");
        pb.textContent = "🔄 ปิดแล้วเปิดใหม่เพื่ออัปเดต";
        pb.classList.remove("hidden");
        pb.onclick = () => applyUpdate().catch((e) => toast(e.message, "err", 8000));
      }
      if (j.result && j.result.play && $("#jobPlay")) {
        const pb = $("#jobPlay");
        pb.classList.remove("hidden");
        pb.onclick = () => api("/api/play", { path: j.result.play }).then(() => toast("เปิดเกมแล้ว", "ok")).catch((e) => toast(e.message, "err"));
      }
      if (j.error) {
        toast("ผิดพลาด: " + j.error, "err", 9000);
        if ($("#jobOk")) $("#jobOk").textContent = "ปิด (มีข้อผิดพลาด ดู log ด้านบน)";
      }
      else if (j.issues && j.issues.length) toast(`${J.title}: มีปัญหา ${j.issues.length} จุด ดูรายงานได้ที่เมนู ⋯ > รายงานปัญหาการแปล`, "err", 9000);
      else if ($("#modal").classList.contains("hidden")) toast(J.title + " เสร็จแล้ว", "ok");
      return;
    }
  } catch (e) { /* ignore */ }
  setTimeout(pollJob, 800);
}
async function syncFromServer() {
  try {
    const p = await api("/api/project");
    const changed = {};
    for (const e of p.entries) if ((S.entries[e.id] || {}).tr !== e.tr && !(e.id in S.dirty)) changed[e.id] = e.tr;
    applyChanged(changed);
  } catch (e) { /* ignore */ }
}
function renderIssues(box) {
  if (!box) return;
  const iss = S.lastIssues || [];
  if (!iss.length) { box.innerHTML = ""; return; }
  const total = iss.reduce((a, x) => a + x.count, 0);
  box.innerHTML = `<h3 class="issues-h">⚠ แปลไม่ได้ ${iss.length} จุด (${total} ข้อความ)</h3>
    ${S.lastFatal ? `<p class="warns bad">งานหยุดเพราะ: ${esc(S.lastFatal)}</p>` : ""}
    <table class="issues"><thead><tr><th>ฉาก</th><th>ข้อความ</th><th>สาเหตุ</th><th></th></tr></thead><tbody>
    ${iss.map((x, i) => `<tr><td>${esc(x.scene)}</td><td>${x.count} <span class="muted small">(#${x.ids.slice(0, 4).join(", #")}${x.ids.length > 4 ? ", ..." : ""})</span></td>
      <td>${esc(x.reason)}</td><td><button class="btn small" data-i="${i}">ไปดู</button></td></tr>`).join("")}</tbody></table>`;
  box.querySelectorAll("button[data-i]").forEach((b) => (b.onclick = () => { closeModal(); gotoIssue(iss[+b.dataset.i]); }));
}
function gotoIssue(x) {
  const e = S.entries[x.first];
  if (!e) return;
  const g = S.groups[e.g];
  setTab(g.kind === "other" ? "other" : "dialog");
  const sub = g.subs.find((s) => x.first >= s.first && x.first < s.first + s.count);
  S.expanded[g.id] = true;
  if (sub && (sub.name || g.subs.length > 1)) showSub(g.id, sub.first, sub.count); else showGroup(g.id);
  setTimeout(() => {
    const row = $(`.row[data-id="${x.first}"]`);
    if (row) { row.scrollIntoView({ block: "center" }); row.classList.add("focus"); }
  }, 100);
}
// ---------------------------------------------------------------- 🩺 หน้าต่างตรวจคำแปล
async function openCheck() {
  await flushSave();
  const st = { kind: "", fit: false, scope: "all", shown: 200 };
  const body = modal("🩺 ตรวจคำแปล", `
    <div class="chk-top">
      <label>ตรวจ: <select id="chkScope"><option value="all">ทั้งเกม</option><option value="view">หน้าที่เปิดอยู่ (${esc(viewTitle())})</option>${S.checked.size ? `<option value="checked">ฉากที่ติ๊กไว้</option>` : ""}</select></label>
      <button class="btn" id="chkShift" title="หาช่วงที่คำแปลเลื่อนไปอยู่ผิดข้อ แล้วขยับกลับทั้งช่วง">↕ คำแปลเคลื่อน</button>
      <label class="small"><input type="checkbox" id="chkFit"> ตรวจความยาวเกินกล่องด้วย (ช้า · โปรแกรมจัดให้เองตอนใส่ลงเกมอยู่แล้ว)</label>
    </div>
    <div id="chkKinds" class="chk-kinds"></div>
    <div id="chkActs" class="chk-acts"></div>
    <div id="chkList"></div>`, "", true);
  let res = [];
  const run = () => {
    const sc = st.scope;
    const list = sc === "view" ? currentEntries() : sc === "checked" ? checkedIds().map((i) => S.entries[i]) : S.entries;
    res = [];
    for (const e of list) {
      if (!e || !e.tr) continue;
      const w = checkEntry(e, st.fit);
      if (w.length) res.push({ e, w });
    }
    const sevRank = (x) => x.w.some((y) => y[0] === "bad") ? 0 : x.w.some((y) => y[0] === "") ? 1 : 2;
    res.sort((a, b) => sevRank(a) - sevRank(b) || a.e.id - b.e.id);
    render();
  };
  const sel = () => res.filter((x) => st.kind ? x.w.some((y) => y[2] === st.kind) : x.w.length);
  const fixable = (x) => x.w.some((y) => CHECK_KINDS[y[2]] && CHECK_KINDS[y[2]].fix);
  const icon = (sev) => sev === "bad" ? "⛔" : sev === "fit" ? "📐" : "⚠";
  const render = () => {
    res = res.filter((x) => x.w.length);  // ที่แก้จนไม่มีปัญหาแล้ว
    renderTop();
    renderRows();
  };
  const warnHtml = (x) => x.w.map((y) => `<div class="${y[0] === "bad" ? "warns bad" : "warns"}">${icon(y[0])} ${esc(y[1])}</div>`).join("")
    || `<div class="chk-okd">✅ ${x.e.tr ? "ไม่มีปัญหาแล้ว" : "ลบคำแปลแล้ว"}</div>`;
  // หัวข้อ + ปุ่ม (live = กำลังพิมพ์แก้อยู่ ห้ามเปลี่ยนหัวข้อที่เลือกไว้)
  const renderTop = (live = false) => {
    const all = res.filter((x) => x.w.length);
    const cnt = {};
    for (const x of all) for (const k of new Set(x.w.map((y) => y[2]))) cnt[k] = (cnt[k] || 0) + 1;
    if (!live && st.kind && !cnt[st.kind]) st.kind = "";
    const hidden = S.checkOk.size ? ` <span class="muted small">(ซ่อนที่กด 👌 ไม่เป็นไร ไว้ ${S.checkOk.size} ข้อความ · <a href="#" id="chkUnhide">แสดงอีกครั้ง</a>)</span>` : "";
    $("#chkKinds", body).innerHTML = !all.length ? `<p class="ok-big">✅ ไม่พบปัญหา${hidden}</p>`
      : `<button class="chip-k ${st.kind ? "" : "on"}" data-k="">ทั้งหมด <b>${all.length}</b></button>` +
      Object.keys(CHECK_KINDS).filter((k) => cnt[k] || k === st.kind).map((k) => {
        const c = CHECK_KINDS[k];
        return `<button class="chip-k sev-${c.sev || "warn"} ${st.kind === k ? "on" : ""}" data-k="${k}" title="${esc(c.tip)}">${icon(c.sev)} ${esc(c.name)} <b>${cnt[k] || 0}</b></button>`;
      }).join("") + hidden;
    const cur = sel();
    const nFix = cur.filter(fixable).length;
    const k = st.kind && CHECK_KINDS[st.kind];
    $("#chkActs", body).innerHTML = !cur.length ? "" : `
      ${k ? `<div class="muted small">${esc(k.tip)}</div>` : `<div class="muted small">⛔ = ควรแก้ก่อนใส่ลงเกม · ⚠ = น่าสงสัย ลองดูอีกที · กดหัวข้อด้านบนเพื่อดูทีละชนิด · แก้คำแปลในตารางได้เลย บันทึกอัตโนมัติ</div>`}
      <div class="btn-row">
        ${nFix ? `<button class="btn primary" id="chkFix" title="ใส่โค้ดเกมกลับ (⟦1⟧ เป็น \\N[1], ＼N[1] เป็น \\N[1], โค้ดหัว/ท้ายประโยค), ลบ <<<12>>> และ \`\`\`, ใส่คำแปลแทน ⟦W1⟧ ของสมุดคำ, ลบ \\ ที่ไม่ใช่โค้ด">🔧 ซ่อมอัตโนมัติ (${nFix})</button>` : ""}
        <button class="btn" id="chkOpen" title="แสดงเฉพาะข้อความเหล่านี้ในรายการหลัก (เห็นบริบทของฉาก)">📝 เปิดในรายการหลัก (${cur.length})</button>
        <button class="btn" id="chkRetr" title="ส่งข้อความเหล่านี้ไปแปลใหม่ (Google / AI / Claude) แปลทับของเดิม">🔁 แปลใหม่ (${cur.length})</button>
        <button class="btn" id="chkExport" title="Export ข้อความเหล่านี้ไปให้ AI แปลใหม่">⬇ Export</button>
        ${k && k.sev !== "bad" ? `<button class="btn" id="chkOkAll" title="ซ่อนคำเตือนของทุกข้อความในหัวข้อนี้ (ถ้าแก้คำแปลภายหลังจะตรวจใหม่)">👌 ไม่เป็นไรทั้งหมด</button>` : ""}
      </div>`;
  };
  const renderRows = () => {
    const cur = sel();
    $("#chkList", body).innerHTML = !cur.length ? "" : `<table class="issues chk"><thead><tr><th>#</th><th>ต้นฉบับ</th><th>คำแปล</th><th>ปัญหา</th><th></th></tr></thead><tbody>
      ${cur.slice(0, st.shown).map((x) => `<tr data-id="${x.e.id}">
        <td class="muted small">${x.e.id}<br>${esc(S.groups[x.e.g].name)}${x.e.s ? " › " + esc(x.e.s) : ""}</td>
        <td class="chk-txt">${hlCodes(x.e.o)}</td><td class="trcell-chk"><textarea rows="1" spellcheck="false" title="แก้คำแปลได้ตรงนี้เลย บันทึกอัตโนมัติ (Ctrl+Enter = ช่องถัดไป)">${esc(x.e.tr)}</textarea></td>
        <td class="small chk-w">${warnHtml(x)}</td>
        <td class="nowrap"><button class="btn small" data-go="${x.e.id}">ไปดู</button><br><button class="btn small" data-hist="${x.e.id}" title="ดูคำแปลเวอร์ชันก่อน และกลับไปใช้ได้">🕘 ประวัติ</button><br><button class="btn small" data-ok="${x.e.id}" title="คำเตือนนี้ไม่เป็นไร ซ่อนไว้ (ถ้าแก้คำแปลภายหลังจะตรวจใหม่)">👌</button></td></tr>`).join("")}
      </tbody></table>${cur.length > st.shown ? `<button class="btn" id="chkMore">แสดงเพิ่ม (${cur.length - st.shown})</button>` : ""}`;
    $$("#chkList textarea", body).forEach(autosize);
  };
  // คำแปลเปลี่ยน (พิมพ์แก้ที่นี่ / กลับไปใช้อันเก่า / งานแปลเบื้องหลัง): ตรวจใหม่เฉพาะแถวนั้น แถวไม่หายไประหว่างแก้
  let topT = 0;
  const sync = (id, typing) => {
    if (!body.isConnected) { S.chkSync = null; return; }
    const x = res.find((r) => r.e.id === id);
    if (!x) return;
    x.w = checkEntry(x.e, st.fit);
    const row = $(`#chkList tr[data-id="${id}"]`, body);
    if (row) {
      const ta = $("textarea", row);
      if (!typing) ta.value = x.e.tr;
      autosize(ta);
      $(".chk-w", row).innerHTML = warnHtml(x);
    }
    clearTimeout(topT);
    topT = setTimeout(() => { if (body.isConnected) renderTop(true); }, 300);
  };
  S.chkSync = sync;
  body.addEventListener("input", (ev) => {
    const ta = ev.target;
    if (ta.tagName !== "TEXTAREA") return;
    const e = S.entries[+ta.closest("tr").dataset.id];
    e.tr = ta.value;
    S.checkOk.delete(e.id);
    const main = $(`#list .row[data-id="${e.id}"]`);
    if (main) { const mt = $("textarea", main); mt.value = e.tr; mt.classList.toggle("done", !!e.tr.trim()); autosize(mt); showWarns(e, main); }
    sync(e.id, true);
    markDirty(e.id, e.tr);
  });
  body.addEventListener("keydown", (ev) => {
    if (ev.target.tagName !== "TEXTAREA" || ev.key !== "Enter" || !ev.ctrlKey) return;
    ev.preventDefault();
    const tas = $$("#chkList textarea", body);
    const nx = tas[tas.indexOf(ev.target) + 1];
    if (nx) { nx.focus(); nx.scrollIntoView({ block: "center" }); }
  });
  const ids = () => sel().map((x) => x.e.id);
  const setOk = async (list, on = true) => {
    try {
      await flushSave();  // ให้โปรแกรมจำ "ไม่เป็นไร" กับคำแปลที่เพิ่งพิมพ์ ไม่ใช่อันเก่า
      const r = await api("/api/check_ok", { ids: list, on });
      S.checkOk = new Set(r.check_ok);
      run();
      if (S.view) renderList();
      updateCheckBadge();
    } catch (er) { toast(er.message, "err"); }
  };
  body.addEventListener("change", (ev) => {
    if (ev.target.id === "chkScope") { st.scope = ev.target.value; run(); }
    if (ev.target.id === "chkFit") { st.fit = ev.target.checked; run(); }
  });
  body.addEventListener("click", async (ev) => {
    const t = ev.target.closest("button, a");
    if (!t) return;
    if (t.id === "chkShift") { closeModal(); openShift(); return; }
    if (t.id === "chkUnhide") { ev.preventDefault(); await setOk([...S.checkOk], false); return; }
    if (t.dataset.k !== undefined) { st.kind = t.dataset.k; st.shown = 200; render(); return; }
    if (t.dataset.go) { closeModal(); gotoIssue({ first: +t.dataset.go }); return; }
    if (t.dataset.hist) { openHistory(+t.dataset.hist); return; }
    if (t.dataset.ok) { await setOk([+t.dataset.ok]); return; }
    if (t.id === "chkMore") { st.shown += 300; render(); return; }
    if (t.id === "chkOkAll") { await setOk(ids()); return; }
    if (t.id === "chkFix") {
      t.disabled = true;
      const fx = sel().filter(fixable).map((x) => x.e.id);
      try {
        await flushSave();
        const r = await api("/api/autofix", { ids: fx });
        applyChanged(r.changed || {});
        const n = Object.keys(r.changed || {}).length;
        run();
        toast(`ซ่อมแล้ว ${n} ข้อความ` + (r.still.length ? ` · ยังมีโค้ดหาย ${r.still.length} ข้อความที่โปรแกรมเดาตำแหน่งไม่ได้ ให้แก้เองในตาราง หรือแปลใหม่ (🔁)` : ""), r.still.length ? "err" : "ok", 9000);
      } catch (er) { toast(er.message, "err"); t.disabled = false; }
      return;
    }
    if (t.id === "chkOpen") {
      closeModal();
      showIdsView(ids(), `🩺 ผลตรวจ: ${st.kind ? CHECK_KINDS[st.kind].name : "ทุกปัญหา"}`);
      return;
    }
    if (t.id === "chkRetr") { S.checkIds = ids(); closeModal(); openTranslate("check"); return; }
    if (t.id === "chkExport") { S.checkIds = ids(); closeModal(); openExport("check"); return; }
  });
  run();
}
// ---------------------------------------------------------------- ↕ คำแปลเคลื่อน
// k = คำแปลที่ถูกของข้อนี้อยู่ถัดไปกี่ข้อ (ลบ = อยู่ก่อนหน้า)
async function openShift(from) {
  const manual = from !== undefined;
  const v = currentEntries();
  const last = manual && v.length && v.some((e) => e.id === from) ? v[v.length - 1].id : "";
  const body = modal("↕ คำแปลเคลื่อนไม่ตรงต้นฉบับ", `
    <div id="shManual"><h3>ขยับเอง</h3>
      <div class="chk-top">
        <label>ตั้งแต่ # <input type="number" id="shA" min="0" value="${manual ? from : ""}" style="width:90px"></label>
        <label>ถึง # <input type="number" id="shB" min="0" value="${last}" style="width:90px"></label>
        <label>คำแปลที่ถูกอยู่ <select id="shDir"><option value="1">ข้อถัดไป (ดึงขึ้น)</option><option value="-1">ข้อก่อนหน้า (เลื่อนลง)</option></select></label>
        <label><input type="number" id="shN" min="1" max="50" value="1" style="width:60px"> ข้อ</label>
        <button class="btn" id="shPrev">👁 ดูตัวอย่าง</button></div>
      <p class="muted small">เลข # อยู่หัวข้อความแต่ละอัน · ข้อที่ไม่มีคำแปลมาแทนจะว่างไว้ให้แปลใหม่ · คำแปลเดิมอยู่ใน 🕘 ประวัติ กลับไปใช้ได้</p>
      <div id="shOut"></div></div>
    <div id="shAuto"><h3>ช่วงที่น่าสงสัย</h3><div id="shRuns" class="muted">${manual ? `<button class="btn" id="shFind">🔍 ให้โปรแกรมหาทั้งเกม</button>` : "กำลังตรวจทั้งเกม..."}</div></div>`, "", true);
  if (!manual) body.insertBefore($("#shAuto", body), $("#shManual", body));
  const table = (nw) => {
    const ids = Object.keys(nw).map(Number).sort((a, b) => a - b);
    const cut = ids.slice(0, 60);
    return `<table class="issues chk"><thead><tr><th>#</th><th>ต้นฉบับ</th><th>คำแปลตอนนี้</th><th>หลังขยับ</th></tr></thead><tbody>${cut.map((i) => `<tr>
      <td class="muted small">${i}</td><td class="chk-txt">${hlCodes(S.entries[i].o)}</td><td class="chk-txt muted">${esc(S.entries[i].tr || "")}</td>
      <td class="chk-txt">${nw[i] ? esc(nw[i]) : `<span class="muted">(ว่าง รอแปลใหม่)</span>`}</td></tr>`).join("")}</tbody></table>`
      + (ids.length > cut.length ? `<p class="muted small">... อีก ${ids.length - cut.length} ข้อ</p>` : "");
  };
  let runs = [];
  const find = async () => {
    const box = $("#shRuns", body);
    box.textContent = "กำลังตรวจทั้งเกม...";
    try {
      await flushSave();
      runs = (await api("/api/shift", {})).runs;
    } catch (er) { box.textContent = er.message; return; }
    if (!box.isConnected) return;
    box.className = "";
    box.innerHTML = !runs.length ? `<p>ไม่พบช่วงที่น่าสงสัย <span class="muted small">(ช่วงสั้นกว่า 10 ข้ออาจหาไม่เจอ ถ้าเห็นเองให้ใช้ "ขยับเอง")</span></p>`
      : `<p class="muted small">โปรแกรมเดาจากโค้ดเกม ตัวเลข คำในสมุดคำ เครื่องหมาย และความยาว ข้อหัว/ท้ายช่วงอาจคลาดไปไม่กี่ข้อ ดูตัวอย่างก่อน ถ้าไม่พอดีกด ✎ ปรับช่วงก่อน</p>` + runs.map((r, i) => `<details ${i ? "" : "open"}><summary>
        <b>#${r.first} – #${r.last}</b> (${r.n} ข้อ) คำแปลที่ถูกอยู่ข้อ${r.k > 0 ? "ถัดไป" : "ก่อนหน้า"} ${Math.abs(r.k)} ข้อ
        <button class="btn small primary" data-run="${i}">↕ ขยับช่วงนี้</button> <button class="btn small" data-adj="${i}" title="หัว/ท้ายช่วงที่โปรแกรมเดาอาจเกินหรือขาดไปไม่กี่ข้อ">✎ ปรับช่วงก่อน</button> <button class="btn small" data-go="${r.first}">ไปดู</button></summary>${table(r.new)}</details>`).join("");
  };
  const apply = async (rs) => {
    await flushSave();
    const r = await api("/api/shift", { runs: rs, apply: true });
    applyChanged(r.new);
    const empty = Object.values(r.new).filter((t) => !t).length;
    toast(`ขยับแล้ว ${Object.keys(r.new).length} ข้อ` + (empty ? ` · ว่าง ${empty} ข้อ กด 🌐 แปลที่เหลือ เพื่อเติม` : "") + ` · ถ้าไม่ถูก กลับไปใช้อันเดิมได้ที่ 🕘 ประวัติ`, "ok", 9000);
  };
  const manRun = () => {
    const a = $("#shA", body).value, b = $("#shB", body).value;
    if (a === "" || b === "" || +a > +b) throw new Error("ใส่เลข # เริ่มและจบก่อน (เริ่มต้องไม่เกินจบ)");
    return [[+a, +b, +$("#shDir", body).value * Math.max(1, +$("#shN", body).value || 1)]];
  };
  let shown = null;
  body.addEventListener("input", (ev) => { if (ev.target.closest("#shManual")) { shown = null; $("#shOut", body).innerHTML = ""; } });
  body.addEventListener("click", async (ev) => {
    const t = ev.target.closest("button");
    if (!t) return;
    ev.preventDefault();
    if (t.dataset.go) { closeModal(); gotoIssue({ first: +t.dataset.go }); return; }
    if (t.dataset.adj !== undefined) {
      const r = runs[+t.dataset.adj];
      $("#shA", body).value = r.first; $("#shB", body).value = r.last;
      $("#shDir", body).value = r.k > 0 ? "1" : "-1"; $("#shN", body).value = Math.abs(r.k);
      $("#shPrev", body).click();
      $("#shManual", body).scrollIntoView({ block: "start" });
      return;
    }
    t.disabled = true;
    try {
      if (t.id === "shFind") { await find(); return; }
      if (t.id === "shPrev") {
        await flushSave();
        const rs = manRun();
        const nw = (await api("/api/shift", { runs: rs })).new;
        shown = rs;
        $("#shOut", body).innerHTML = Object.keys(nw).length ? `<button class="btn primary" id="shGo">↕ ขยับตามนี้</button>${table(nw)}` : `<p class="muted">ไม่มีอะไรเปลี่ยน</p>`;
      }
      if (t.id === "shGo" && shown) { await apply(shown); shown = null; $("#shOut", body).innerHTML = ""; }
      if (t.dataset.run !== undefined) { const r = runs[+t.dataset.run]; await apply([[r.first, r.last, r.k]]); await find(); }
    } catch (er) { toast(er.message, "err", 6000); }
    t.disabled = false;
  });
  if (!manual) find();
}
function openIssues() {
  const body = modal("รายงานปัญหาการแปลล่าสุด", `<div id="issBox"></div>`, "", true);
  if (!(S.lastIssues || []).length) { $("#issBox", body).innerHTML = `<p class="muted">ยังไม่มีปัญหาจากการแปลอัตโนมัติครั้งล่าสุด</p>`; return; }
  renderIssues($("#issBox", body));
}
async function openApply() {
  await flushSave();
  const [d] = groupStats(S.entries);
  const bad = S.entries.filter(isBad).length;
  modal("ใส่คำแปลลงเกม", `
    <p>จะเขียนคำแปล <b>${d.toLocaleString()}</b> รายการลงไฟล์เกม</p>
    <ul>
      <li>ครั้งแรกจะสำรองไฟล์ต้นฉบับไว้เป็น <code>.bak</code> และทุกครั้งจะสร้างจากต้นฉบับใหม่ ใส่ซ้ำกี่รอบก็ได้</li>
      <li>ข้อความที่ยังไม่แปลจะใช้ภาษาเดิม</li>
      <li>ถ้าเกมแพ็กไว้ใน .exe (แตกไฟล์ออกมาใน _extracted) จะสร้างเกมฉบับแปลในโฟลเดอร์ <code>_TH</code> ให้ (ครั้งแรกดาวน์โหลด NW.js ~70 MB)</li>
      <li>ใส่ฟอนต์ไทย + ปลั๊กอิน <code>RPGMTR_ThaiFix</code> ให้อัตโนมัติ กันสระ/วรรณยุกต์ลอย เพี้ยน หรือเลยขอบกล่องข้อความ</li>
    </ul>
    ${bad ? `<p class="warns bad">⚠ มี ${bad} รายการที่โค้ดเกมหาย/มีขยะจาก AI (กด 🩺 ตรวจคำแปล เพื่อซ่อม) เกมยังเล่นได้ แต่สี/ชื่อ/ตัวแปรในข้อความนั้นอาจหายไป</p>` : ""}`,
    `<button class="btn" id="apCancel">ยกเลิก</button><button class="btn primary" id="apGo">💾 ใส่คำแปลลงเกม</button>`);
  $("#apCancel").onclick = closeModal;
  $("#apGo").onclick = async () => {
    try { await api("/api/apply", {}); jobModal("ใส่คำแปลลงเกม"); } catch (e) { toast(e.message, "err"); }
  };
}

// ------------------------------------------------------------------ ค้นหา / แทนที่
// แสดงรายการข้อความตาม id (ผลตรวจ 🩺 / บทของตัวละคร 🗣)
function showIdsView(list, title) {
  const prev = S.view && S.view.type !== "search" && S.view.type !== "ids" ? S.view.gid : (S.view || {}).prev;
  S.view = { type: "ids", ids: list, title, gid: prev, prev };
  S.filter = "all";
  $$("#segFilter button").forEach((x) => x.classList.toggle("active", x.dataset.f === "all"));
  renderTree();
  renderList();
}
function onSearch() {
  const q = $("#searchInput").value.trim();
  clearTimeout(S.searchT);
  S.searchT = setTimeout(() => {
    if (!q) { if (S.view && (S.view.type === "search" || S.view.type === "ids")) showGroup(S.view.prev || S.proj.groups[0].id); return; }
    const prev = S.view && S.view.type !== "search" && S.view.type !== "ids" ? S.view.gid : (S.view || {}).prev;
    S.view = { type: "search", q, prev, gid: prev };
    renderTree();
    renderList();
  }, 250);
}
function doReplace() {
  const f = $("#repFind").value;
  const w = $("#repWith").value;
  if (!f) return;
  const pool = $("#repScopeAll").checked ? S.entries : currentEntries();
  let n = 0;
  for (const e of pool) {
    if (e.tr && e.tr.includes(f)) { e.tr = e.tr.split(f).join(w); S.dirty[e.id] = e.tr; S.dirtySrc[e.id] = "replace"; n++; }
  }
  $("#repInfo").textContent = `แทนที่ใน ${n} รายการ`;
  if (n) { flushSave(); renderList(); }
}

// ------------------------------------------------------------------ เมนูอื่นๆ
async function onMore(act) {
  $("#moreMenu").classList.add("hidden");
  if (act === "openfolder") return api("/api/openpath", {}).catch((e) => toast(e.message, "err"));
  if (act === "importtexts") return importTextsFolder();
  if (act === "repack") { await flushSave(); try { await api("/api/repack", {}); jobModal("สร้างเกมฉบับแปล (_TH)"); } catch (e) { toast(e.message, "err"); } return; }
  if (act === "restore") {
    modal("คืนค่าไฟล์เกมเป็นต้นฉบับ", `<p>ไฟล์เกมจะกลับเป็นภาษาเดิม (จากไฟล์ .bak) คำแปลในโปรแกรมยังอยู่ครบ กด "ใส่คำแปลลงเกม" ใหม่ได้ทุกเมื่อ</p>`,
      `<button class="btn" id="rsNo">ยกเลิก</button><button class="btn danger" id="rsGo">↩ คืนค่า</button>`);
    $("#rsNo").onclick = closeModal;
    $("#rsGo").onclick = async () => { const r = await api("/api/restore", {}); closeModal(); toast(`คืนค่าแล้ว ${r.count} ไฟล์`, "ok"); };
    return;
  }
  if (act === "settings") return openSettings();
  if (act === "glossary") return openGlossary();
  if (act === "voices") return openVoices();
  if (act === "srcedited") return showSrcEdited();
  if (act === "issues") return openIssues();
  if (act === "check") return openCheck();
  if (act === "shift") return openShift();
  if (act === "help") return openHelp();
  if (act === "update") return checkUpdate(true);
  if (act === "close") {
    await flushSave();
    await api("/api/close", {});
    S.proj = null;
    $("#editor").classList.add("hidden");
    $("#welcome").classList.remove("hidden");
    document.title = "RPGM Translator TH";
    const st = await api("/api/state");
    renderRecent(st.recent);
  }
}
function openSettings() {
  modal("ตั้งค่า", `
    <div class="field"><label class="h">ธีม</label><div class="opts">
      <label><input type="radio" name="theme" value="dark" ${S.settings.theme === "dark" ? "checked" : ""}> มืด</label>
      <label><input type="radio" name="theme" value="light" ${S.settings.theme === "light" ? "checked" : ""}> สว่าง</label></div></div>
    <div class="field"><label class="h">เตือนเมื่อบรรทัดยาวเกิน (ตัวอักษร ไม่นับสระบน/ล่าง วรรณยุกต์)</label>
      <input type="number" id="stLine" value="${S.settings.lineMax}" min="10" max="200"> <span class="muted small">กล่องข้อความ MV/MZ ปกติ ~40 ถ้ามีรูปหน้า, ~55 ถ้าไม่มี</span></div>
    <div class="field"><label class="h">เตือนเมื่อบทพูดมีบรรทัดเกิน</label><input type="number" id="stLines" value="${S.settings.maxLines}" min="1" max="20"></div>
    ${S.fit ? `<hr><div class="field"><label class="h">📐 จัดข้อความให้พอดีกล่อง (เฉพาะเกมนี้)</label>
      <label><input type="checkbox" id="fitOn" ${S.fit.enabled ? "checked" : ""}> ตอนใส่คำแปลลงเกม ตัดบรรทัดภาษาไทยตามความกว้างกล่องจริง (ไม่ตัดกลางคำ) และถ้าบรรทัดเกิน แบ่งเป็นกล่องข้อความใหม่ให้</label>
      <div class="muted small">คำแปลในโปรแกรมไม่ถูกเปลี่ยน ปิดได้ถ้าเกมมีปลั๊กอินตัดบรรทัดเอง · ช่องว่าง = ค่าที่โปรแกรมตรวจจากเกม</div>
      <div class="fitgrid">
        <label>บรรทัดต่อกล่อง <input type="number" id="fitLines" min="1" max="20" placeholder="${S.fit.auto.lines}"></label>
        <label>ขนาดตัวอักษรในเกม (px) <input type="number" id="fitFs" min="10" max="60" placeholder="${S.fit.auto.font_size}"></label>
        <label>ความกว้างหน้าจอเกม (px) <input type="number" id="fitSw" min="300" max="4000" placeholder="${S.fit.auto.screen_w}"></label>
        <label>ความกว้างข้อความ มีรูปหน้า (px) <input type="number" id="fitWf" min="100" max="4000" placeholder="${S.fit.w_face}"></label>
        <label>ความกว้างข้อความ ไม่มีรูปหน้า (px) <input type="number" id="fitWn" min="100" max="4000" placeholder="${S.fit.w_noface}"></label>
      </div></div>` : ""}`,
    `<button class="btn primary" id="stOk">บันทึก</button>`);
  if (S.fit) {
    const u = S.fit.user || {};
    $("#fitLines").value = u.lines || ""; $("#fitFs").value = u.font_size || ""; $("#fitSw").value = u.screen_w || "";
    $("#fitWf").value = u.w_face_user || ""; $("#fitWn").value = u.w_noface_user || "";
  }
  $("#stOk").onclick = async () => {
    if (S.fit) {
      const r = await api("/api/fit", { set: { enabled: $("#fitOn").checked, lines: +$("#fitLines").value || 0, font_size: +$("#fitFs").value || 0,
        screen_w: +$("#fitSw").value || 0, w_face_user: +$("#fitWf").value || 0, w_noface_user: +$("#fitWn").value || 0 } });
      S.fit = r.fit;
    }
    S.settings.theme = $("input[name=theme]:checked").value;
    S.settings.lineMax = +$("#stLine").value || 40;
    S.settings.maxLines = +$("#stLines").value || 4;
    saveSettingsLocal();
    document.documentElement.dataset.theme = S.settings.theme;
    closeModal();
    renderList();
  };
}
function openHelp() {
  modal("วิธีใช้", `<div class="help">
    <h3>1. เปิดเกม</h3>
    <p>ลากโฟลเดอร์เกม RPG Maker MV/MZ มาวางในหน้าต่างนี้ หรือลากไปวางบนไฟล์ <code>RPGM_Translator.bat</code> หรือกด "เลือกโฟลเดอร์เกม"
    เกมที่แพ็กไว้ใน .exe ไฟล์เดียว ต้องแตกไฟล์ออกมาก่อน (ต้องมีโฟลเดอร์ <code>www\\data</code> หรือ <code>data</code>)</p>
    <h3>2. แปล / แก้คำแปล</h3>
    <ul><li><b>🩺 ตรวจคำแปล</b> หาโค้ดเกมที่หาย (\\N[1] \\C[2] ...), ⟦1⟧ ค้าง, ขยะจาก AI, ภาษาญี่ปุ่นที่ยังเหลือ, ตัวเลขไม่ตรง ฯลฯ กด 🔧 ซ่อมอัตโนมัติ หรือ 🔁 แปลใหม่เฉพาะข้อความที่มีปัญหา หรือพิมพ์แก้ในตารางได้เลย</li>
    <li><b>🕘 ประวัติ</b> (ที่หัวข้อความแต่ละอัน และในหน้าต่างตรวจคำแปล) ดูคำแปลเวอร์ชันก่อน พร้อมเวลาและที่มา กด ↩ เพื่อกลับไปใช้</li>
    <li><b>✏️ แก้ต้นฉบับ</b> (ที่หัวข้อความแต่ละอัน) แก้ข้อความที่จะส่งไปแปล ไฟล์เกมไม่เปลี่ยน กลับมาดูทั้งหมดที่เคยแก้ได้ที่ปุ่ม <b>✏️ ต้นฉบับที่แก้</b> ข้างช่องค้นหา</li><li>แท็บ <b>บทสนทนา / ฉาก</b> แบ่งตามแผนที่ และ event ในแผนที่ (กด ▶ เพื่อดู event ย่อย) รวมถึงเหตุการณ์ส่วนกลางและฉากต่อสู้</li>
    <li>แท็บ <b>ข้อความอื่นๆ</b> แบ่งเป็นหมวด ตัวละคร อาชีพ สกิล ไอเท็ม อาวุธ ชุดเกราะ ศัตรู สถานะ ระบบ/เมนู ปลั๊กอิน</li>
    <li>พิมพ์คำแปลในช่องขวา บันทึกอัตโนมัติ · <code>Ctrl+Enter</code> หรือ <code>Alt+↓</code> ไปช่องถัดไป · ปุ่ม → คัดลอกต้นฉบับ</li>
    <li>ข้อความในกรอบสีม่วงคือโค้ดควบคุม ห้ามแปล (เช่น <code>\\C[2]</code> สี, <code>\\N[1]</code> ชื่อตัวละคร) ต้องคงไว้ในคำแปล ถ้าหายจะมีคำเตือนสีแดง</li>
    <li>ช่องว่าง = ใช้ข้อความเดิม</li></ul>
    <h3>3. ให้ AI แปล (ChatGPT / Claude / Gemini)</h3>
    <ul><li>กด <b>⬇ Export</b> เลือกฉาก/หมวดที่จะแปล ติ๊ก "เฉพาะที่ยังไม่แปล" แล้วกดคัดลอกทีละชุด ไปวางในแชท AI</li>
    <li>คัดลอกคำตอบของ AI กลับมา กด <b>⬆ Import</b> แล้ววาง กดนำเข้า (ทำทีละชุดได้)</li>
    <li>รูปแบบ CSV ใช้กับ Excel / Google Sheets ได้ (คอลัมน์ translation)</li></ul>
    <h3>3.5 แปลอัตโนมัติทีละฉาก (Google / AI / Claude)</h3>
    <ul><li>ติ๊กช่องหน้าชื่อฉากในแถบซ้าย แล้วกด <b>🤖 แปลที่ติ๊ก</b> หรือกด <b>🤖 แปลฉากนี้</b></li>
    <li>กด <b>🌐 Google</b> ที่หัวข้อความแต่ละอัน เพื่อแปลเฉพาะข้อความนั้น หรือกด <b>🌐 แปลที่เหลือ</b> ให้ Google แปลเฉพาะข้อความที่ยังว่างอยู่ (ไม่ทับที่แปลเองไว้)</li>
    <li>เลือกหลายฉาก: กดค้างที่ชื่อฉากในแถบซ้ายแล้วลากเมาส์ขึ้น/ลง (ถ้าแถวแรกติ๊กอยู่ = ยกเลิกแทน) · Shift+คลิก = ติ๊กเป็นช่วง · Ctrl+คลิก = ติ๊กทีละอัน</li>
    <li><b>🖥️ AI ในเครื่อง / AI ฟรี</b>: Ollama, LM Studio (ฟรี รันบนการ์ดจอเครื่องนี้) หรือ Gemini, Groq (ฟรีรายวัน ใช้ key ของตัวเอง) วิธีตั้งค่าอยู่ในหน้าต่างแปลอัตโนมัติ เลือกผู้ให้บริการแล้วกด 📋 ดึงรายชื่อโมเดล > ทดสอบ</li>
    <li>Claude ต้องใส่ API key (console.anthropic.com) คิดเงินตามใช้ มีประมาณราคาให้ก่อนเริ่ม</li>
    <li>ถ้าแปลไม่ได้ จะมีรายงานว่าฉากไหน ข้อความไหน เพราะอะไร กด "ไปดู" ได้ (ดูย้อนหลังที่ ⋯ > รายงานปัญหา)</li></ul>
    <h3>3.5.1 สรรพนามประจำตัวละคร 🗣</h3>
    <ul><li>กด <b>🗣 สรรพนาม</b> ตั้งว่าตัวละครแต่ละคนแทนตัวเอง / เรียกคนอื่นว่าอะไร เช่น A ใช้ ข้า / เจ้า, B ใช้ ฉัน / เธอ (มีแถวสำหรับบทบรรยาย/ความคิดตัวเองด้วย)</li>
    <li>AI / Claude และคำสั่งตอน Export ใช้เป็น <b>ค่าเริ่มต้น</b> แต่ปรับตามฉากได้ เช่น ฉากโกรธ/รุนแรงอาจใช้ แก (Google ใช้ไม่ได้)</li>
    <li>บันทึกแล้วถ้ามีบทที่แปลไว้แล้ว กด 🔁 แปลใหม่ เฉพาะบทของตัวละครที่แก้ได้</li></ul>
    <h3>3.6 สมุดคำ 📖 (ชื่อ / คำที่ไม่อยากให้ AI แปล)</h3>
    <ul><li>กด <b>📖 สมุดคำ</b> ใส่คำต้นฉบับกับคำแปลที่ต้องการ เช่น <code>obama = โอบามา</code> หรือชื่อตัวละคร (มีรายชื่อที่โปรแกรมเดาจากเกมให้กดเพิ่มได้เลย)</li>
    <li>คำเหล่านี้ <b>ไม่ถูกส่งให้ AI / Google แปล</b>: โปรแกรมเปลี่ยนเป็นรหัส ⟦W1⟧ ⟦W2⟧ ก่อนส่ง (AI ไม่เห็นคำแปลของคุณ) แล้วใส่คำแปลของคุณกลับให้เอง (ทั้งแปลอัตโนมัติ และ Export/Import กับแชท AI) · ช่องที่มีแต่คำนั้น (เช่นช่องชื่อ) ใส่คำแปลให้เลย</li>
    <li>กดบันทึกแล้วใช้กับทั้งเกม: คำแปลเก่าของคำนั้นถูกเปลี่ยนเป็นคำใหม่ให้ทุกข้อความ · ข้อความที่แก้เองไม่ได้ จะมีปุ่ม 🔁 แปลใหม่เฉพาะข้อความเหล่านั้น</li>
    <li><b>📋 คัดลอก</b> / <b>⬇ Export เป็นไฟล์</b> ในหน้าต่างสมุดคำ = เอารายการคำออกไปใช้ที่อื่น เลือกได้ว่าเป็นข้อความ, ตาราง (Excel) หรือ JSON · ถ้าค้นหาอยู่ จะได้เฉพาะคำที่ค้นเจอ</li>
    <li><b>⬆ Import</b> ในหน้าต่างสมุดคำ = เอารายการคำกลับเข้ามา (เช่นจากอีกเกม) วางข้อความหรือเปิดไฟล์ .txt / .csv / .json ก็ได้ คำที่มีอยู่แล้วจะใช้คำแปลที่นำเข้า ตรวจดูก่อนแล้วกดบันทึก</li>
    <li>ถ้าพิมพ์เองแล้วไม่ตรงกับสมุดคำ จะมีคำเตือนสีเหลือง (ใช้ตัวกรอง "มีคำเตือน" หาได้)</li></ul>
    <h3>4. ใส่คำแปลลงเกม</h3>
    <p>กด <b>💾 ใส่คำแปลลงเกม</b> ไฟล์ต้นฉบับสำรองเป็น .bak เสมอ แล้วกด <b>▶ เล่น</b> เพื่อทดสอบ
    เกมที่แตกไฟล์จาก .exe โปรแกรมจะสร้างโฟลเดอร์ <code>ชื่อเกม_TH</code> ที่เปิดเล่นได้ให้</p>
    <h3>4.5 จัดข้อความให้พอดีกล่อง 📐</h3>
    <ul><li>ตอนใส่คำแปลลงเกม บรรทัดที่ยาวเกินกล่องจะถูกตัดบรรทัดใหม่ (ตัดคำไทยไม่ให้ขาดกลางคำ วัดตามฟอนต์จริง) และถ้าบรรทัดเกินที่กล่องแสดงได้ จะแบ่งเป็นกล่องข้อความใหม่ (รูปหน้า/ชื่อเดิม)</li>
    <li>ข้อความที่จะถูกจัดมีป้าย 📐 สีฟ้า กดเพื่อดูตัวอย่าง · คำแปลในโปรแกรมไม่ถูกเปลี่ยน · ปรับ/ปิดได้ที่ ⋯ > ตั้งค่า</li></ul>
    <h3>อัปเดตโปรแกรม</h3>
    <p>ถ้ามีเวอร์ชันใหม่ จะมีแถบแจ้งมุมขวาล่าง กด "อัปเดตเลย" โปรแกรมจะโหลดจาก GitHub แล้วเปิดใหม่เอง การตั้งค่าและคำแปลอยู่ครบ (ตรวจเองได้ที่ ⋯ > ตรวจหาอัปเดต)</p>
    <h3>คำแปลเก็บที่ไหน</h3>
    <p>ไฟล์ <code>translation_th.rpgmtr.json</code> ในโฟลเดอร์เกม (ข้าง www) ย้ายเครื่องก็คัดลอกไฟล์นี้ไปด้วย
    เกมที่เคยแปลด้วยโปรแกรมเดิม (มีไฟล์ .bak) จะดึงคำแปลเดิมกลับมาให้อัตโนมัติตอนเปิดครั้งแรก หรือนำเข้าโฟลเดอร์ <code>texts_ชื่อเกม</code> จากเมนู ⋯</p>
  </div>`, "", true);
}

// ------------------------------------------------------------------ Google แปลที่เหลือ
function openGoogleRest() {
  const todo = (list) => list.filter((e) => !(e.tr && e.tr.trim())).map((e) => e.id);
  const v = S.view;
  const opts = [];
  if (S.checked.size) opts.push(["checked", "ฉากที่ติ๊กไว้ในแถบซ้าย", todo(checkedIds().map((i) => S.entries[i]))]);
  opts.push(["view", "หน้าที่เปิดอยู่: " + viewTitle(), todo(currentEntries())]);
  if (v && v.type === "sub") opts.push(["group", "ทั้ง " + S.groups[v.gid].name, todo(S.byGroup[v.gid])]);
  opts.push(["dialog", "บทสนทนาทั้งหมด", todo(S.entries.filter((e) => S.groups[e.g].kind !== "other"))]);
  opts.push(["all", "ทั้งเกม (รวมเมนู ไอเท็ม ฯลฯ)", todo(S.entries)]);
  const def = (opts.find((o) => o[2].length) || opts[0])[0];
  const body = modal("🌐 ให้ Google แปลข้อความที่ยังไม่ได้แปล", `
    <p>สำหรับเก็บตกข้อความที่ยังว่างอยู่ หลังแปลเอง / ให้ AI แปลไปแล้ว · <b>ข้อความที่แปลไว้แล้วจะไม่ถูกแตะ</b></p>
    <div class="field"><label class="h">แปลที่เหลือใน</label><div class="opts" style="flex-direction:column">
    ${opts.map(([k, t, ids]) => `<label><input type="radio" name="grs" value="${k}" ${k === def ? "checked" : ""} ${ids.length ? "" : "disabled"}> ${esc(t)} — <b>เหลือ ${ids.length.toLocaleString()} ข้อความ</b></label>`).join("")}
    </div></div>
    <div class="muted small">คำในสมุดคำ 📖 ใช้คำแปลของคุณเสมอ (${(S.glossary || []).filter((g) => g[1]).length} คำ)</div>`,
    `<button class="btn primary" id="grGo">▶ เริ่มแปลด้วย Google</button>`);
  $("#grGo").onclick = async () => {
    const k = $("input[name=grs]:checked", body);
    const o = k && opts.find((x) => x[0] === k.value);
    if (!o || !o[2].length) { toast("ไม่มีข้อความที่ยังไม่แปล", "ok"); return; }
    await flushSave();
    try {
      await api("/api/translate", { ids: o[2], engine: "google", overwrite: false });
      jobModal("Google แปลที่เหลือ");
    } catch (e) { toast(e.message, "err"); }
  };
}

// ------------------------------------------------------------------ สมุดชื่อตัวละคร
// คำอังกฤษ/ตัวเลข: ไม่สนตัวพิมพ์เล็กใหญ่ และต้องเป็นทั้งคำ (obama ไม่ไปโดน obamacare) ตรงกับ core.Terms
function termRe(o) {
  const esc2 = o.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  let r;
  if (/^[\x20-\x7e]+$/.test(o)) {
    r = new RegExp((/^[A-Za-z0-9]/.test(o) ? "(?<![A-Za-z0-9])" : "") + esc2 + (/[A-Za-z0-9]$/.test(o) ? "(?![A-Za-z0-9])" : ""), "i");
  } else r = new RegExp(esc2);
  r.src = o;
  return r;
}
function setGlossary(items) {
  S.glossary = items;
  S.glossWarn = items.filter((g) => g[0] && g[1]).sort((a, b) => b[0].length - a[0].length).map((g) => [termRe(g[0]), g[1]]);
}
function extraPrompt(r, text) {
  const g = glossPrompt(r);
  return g + voicePrompt(text, g ? 7 : 6);
}
function glossPrompt(r) {
  // คำในสมุดคำถูกซ่อนเป็น ⟦W1⟧ ⟦W2⟧ ไม่บอก AI ว่าแปลว่าอะไร บอกแค่ว่าเป็นคำนาม (+ชนิดคำถ้าใส่ไว้)
  if (!r.term_ph || !r.term_ph.length) return "";
  const hints = r.term_hints || [];
  return "6. เครื่องหมาย ⟦W1⟧ ⟦W2⟧ ... คือคำนาม (ชื่อคน สิ่งของ สถานที่ ฯลฯ) ที่แปลเอง ให้ใส่ไว้ในประโยคแปลทั้งก้อนพร้อมวงเล็บ ห้ามแปล ห้ามแก้ ห้ามลบ"
    + " ใช้เป็นคำนามและวางคำขยายตามไวยากรณ์ไทย เช่น big ⟦W1⟧ = ⟦W1⟧ตัวใหญ่\n"
    + (hints.length ? "   ชนิดของคำ: " + hints.map((h) => `${h[0]} = ${h[1]}`).join(", ") + "\n" : "");
}
async function openGlossary() {
  await flushSave();
  let r;
  try { r = await api("/api/glossary", {}); } catch (e) { toast(e.message, "err"); return; }
  let items = r.glossary.map((g) => [...g]);
  let cands = r.candidates;
  let stats = r.stats || {};
  const missAll = () => [...new Set(Object.values(stats).flatMap((d) => d.miss))];
  S.glossMiss = missAll();
  const body = modal("📖 สมุดคำ (ชื่อ / คำที่แปลเอง)", `
    <p class="muted small" style="margin-top:0">คำที่ใส่ไว้ที่นี่ <b>จะไม่ให้ AI / Google แปล</b> แต่ใช้คำแปลของคุณแทนทั้งเกม (ชื่อตัวละคร หรือคำอะไรก็ได้ เช่น obama = โอบามา)
    · ตอนแปลอัตโนมัติและ Export ให้ AI โปรแกรมล็อกคำนี้ไว้แล้วใส่คำแปลของคุณกลับให้เอง
    · กดบันทึกแล้ว คำแปลที่มีอยู่แล้วทั้งเกมจะถูกแก้ให้ตรงด้วย (เช่นเปลี่ยนคำแปลเก่าเป็นคำใหม่)
    · คำภาษาอังกฤษไม่สนตัวพิมพ์เล็ก/ใหญ่ (Obama, OBAMA ก็นับ)</p>
    <div class="gl-wrap">
      <div class="gl-col">
        <div class="gl-head"><b>คำที่กำหนดไว้</b> <span class="muted small" id="glCount"></span>
          <input id="glFilter" placeholder="ค้นหา..." spellcheck="false"></div>
        <div class="gl-export small">
          <button class="btn small" id="glCopy">📋 คัดลอก</button>
          <button class="btn small" id="glExport">⬇ Export เป็นไฟล์...</button>
          <select id="glFmt" title="รูปแบบ">
            <option value="txt">ข้อความ (ต้นฉบับ = คำแปล)</option>
            <option value="table">ตาราง (Excel / Google Sheets)</option>
            <option value="json">JSON</option></select>
          <label><input type="checkbox" id="glNote" checked> รวมชนิดคำ</label>
          <button class="btn small" id="glImport" style="margin-left:auto">⬆ Import...</button></div>
        <div class="gl-import hidden" id="glImBox">
          <textarea id="glImText" rows="5" spellcheck="false" placeholder="วางรายการคำที่นี่ บรรทัดละคำ เช่น obama = โอบามา | ชื่อคน&#10;หรือวางตารางจาก Excel / เปิดไฟล์ .txt .csv .json ที่ Export ไว้"></textarea>
          <div class="gl-export small"><button class="btn small primary" id="glImGo">⬆ นำเข้าข้อความที่วาง</button>
            <button class="btn small" id="glImFile">📂 เปิดไฟล์...</button>
            <span class="muted">คำที่มีอยู่แล้วจะใช้คำแปลที่นำเข้า · ยังไม่มีผลจนกว่าจะกดบันทึก</span></div></div>
        <table class="gl"><thead><tr><th>ต้นฉบับ</th><th>คำแปลของคุณ</th><th>ชนิดคำ (บอก AI)</th><th>ในเกม</th><th></th></tr></thead><tbody id="glBody"></tbody></table>
        <button class="btn small" id="glAdd">＋ เพิ่มคำ</button>
        <div id="glMiss" class="small" style="margin-top:8px"></div>
      </div>
      <div class="gl-col">
        <div class="gl-head"><b>ชื่อที่พบในเกม</b> <span class="muted small">(กด ＋ เพื่อเพิ่ม)</span>
          <button class="btn small" id="glAddAll" title="เพิ่มชื่อจากฐานข้อมูลตัวละครทั้งหมด">＋ ตัวละครทั้งหมด</button></div>
        <div class="gl-cands" id="glCands"></div>
      </div>
    </div>`,
    `<span class="muted small" id="glInfo" style="margin-right:auto"></span><button class="btn" id="glCancel">ยกเลิก</button><button class="btn primary" id="glSave">💾 บันทึก</button>`, true);
  const glMatch = (g) => { const q = $("#glFilter").value.trim().toLowerCase(); return !q || g.join(" ").toLowerCase().includes(q); };
  const shown = () => items.filter((g) => glMatch(g) && g[0]);
  const draw = () => {
    const q = $("#glFilter").value.trim();
    $("#glBody").innerHTML = items.map((g, i) => !glMatch(g) ? "" : `<tr data-i="${i}">
      <td><input class="gl-o" value="${esc(g[0])}" spellcheck="false"></td>
      <td><input class="gl-t" value="${esc(g[1])}" placeholder="ชื่อภาษาไทย" spellcheck="false"></td>
      <td><input class="gl-n" value="${esc(g[2] || "")}" placeholder="บอก AI ว่าคืออะไร เช่น ชื่อคน ผู้หญิง" spellcheck="false"></td>
      <td class="small" style="white-space:nowrap">${glStat(g)}</td>
      <td><button class="btn small icon gl-del" title="ลบ">✕</button></td></tr>`).join("") ||
      `<tr><td colspan="5" class="muted small" style="padding:10px">ยังไม่มีคำ กด ＋ จากรายการขวา หรือ ＋ เพิ่มคำ</td></tr>`;
    const miss = missAll();
    $("#glMiss").innerHTML = miss.length ? `<span class="warns">⚠ ${miss.length} ข้อความที่แปลไว้แล้วแต่ยังไม่ได้ใช้คำของคุณ (แก้อัตโนมัติไม่ได้ เพราะไม่รู้ว่าคำแปลเดิมเขียนคำนั้นว่าอะไร)</span>
      <button class="btn small" id="glRetr">🔁 แปลใหม่ ${miss.length} ข้อความนี้</button>` : "";
    const nx = shown().length;
    $("#glCount").textContent = q ? `(${nx}/${items.length})` : `(${items.length})`;
    $("#glCopy").textContent = q ? `📋 คัดลอก ${nx} คำที่ค้นเจอ` : "📋 คัดลอก";
    const rb = $("#glRetr");
    if (rb) rb.onclick = async () => { await saveGloss(false); openTranslate("gloss"); };
    const have = new Set(items.map((g) => g[0]));
    const cs = cands.filter((c) => !have.has(c.o));
    $("#glCands").innerHTML = cs.map((c) => `<div class="gl-cand" data-o="${esc(c.o)}">
      <button class="btn small gl-pick" title="เพิ่มลงสมุด">＋</button>
      <span class="gl-name">${esc(c.o)}</span>${c.th ? `<span class="gl-th">= ${esc(c.th)}</span>` : ""}
      <span class="muted small">${esc(c.src)} · ${c.n} ครั้ง</span></div>`).join("") || `<div class="muted small">ไม่พบชื่อเพิ่มเติม</div>`;
  };
  function glStat(g) {
    const d = stats[g[0]];
    if (!g[1]) return `<span class="muted">ยังไม่ได้ใส่คำแปล</span>`;
    if (!d) return `<span class="muted">—</span>`;
    return `<a href="#" class="gl-find" data-o="${esc(g[0])}" title="ค้นหาข้อความที่มีคำนี้">🔍 ${d.n} ที่</a>` + (d.miss.length ? ` <span class="warns">⚠ ไม่ตรง ${d.miss.length}</span>` : "");
  }
  const readInputs = () => {
    for (const tr of $$("#glBody tr[data-i]")) {
      const g = items[+tr.dataset.i];
      g[0] = $(".gl-o", tr).value.trim(); g[1] = $(".gl-t", tr).value.trim(); g[2] = $(".gl-n", tr).value.trim();
    }
  };
  draw();
  $("#glFilter").oninput = () => { readInputs(); draw(); };
  // คัดลอก / Export เฉพาะคำที่แสดงอยู่ (ตามช่องค้นหา) รวมที่พิมพ์แล้วแต่ยังไม่กดบันทึก
  const glOut = async (save_path) => {
    readInputs();
    const list = shown();
    if (!list.length) { toast("ไม่มีคำให้คัดลอก / Export", "err"); return null; }
    return api("/api/glossary_export", { items: list, fmt: $("#glFmt").value, note: $("#glNote").checked, save_path });
  };
  $("#glCopy").onclick = async () => {
    try {
      const x = await glOut(); if (!x) return;
      await copyText(x.text);
      toast(`คัดลอกสมุดคำแล้ว ${x.count} คำ`, "ok");
    } catch (e) { toast(e.message, "err"); }
  };
  $("#glExport").onclick = async () => {
    try {
      const ext = { txt: "txt", table: "csv", json: "json" }[$("#glFmt").value];
      const def = await api("/api/export_default_path", { name: safeName(S.proj.title) + "_สมุดคำ." + ext });
      let path = (await api("/api/pick", { kind: "save", start: def.path })).path;
      if (!path) {
        if (S.mode === "window" || navigator.userAgent.includes("Windows")) return;  // ผู้ใช้กดยกเลิก
        path = def.path;
      }
      const x = await glOut(path); if (!x) return;
      toast(`บันทึกสมุดคำ ${x.count} คำแล้ว: ${x.path}`, "ok", 6000);
    } catch (e) { toast(e.message, "err"); }
  };
  // Import: รวมเข้ากับรายการในหน้าต่าง (คำเดิม = ใช้คำแปลใหม่ ช่องว่างไม่ลบของเดิม) ให้ดูก่อน แล้วค่อยกดบันทึก
  $("#glImport").onclick = () => { $("#glImBox").classList.toggle("hidden"); if (!$("#glImBox").classList.contains("hidden")) $("#glImText").focus(); };
  const glMerge = async (req) => {
    try {
      const x = await api("/api/glossary_parse", req);
      if (!x.items.length) { toast("ไม่พบคำที่นำเข้าได้ ต้องเป็นแบบ ต้นฉบับ = คำแปล บรรทัดละคำ", "err", 8000); return; }
      readInputs();
      const at = new Map(items.map((g) => [g[0], g]));
      let add = 0, upd = 0;
      for (const [o, t, n] of x.items) {
        const g = at.get(o);
        if (!g) { items.push([o, t, n]); add++; continue; }
        if ((t && t !== g[1]) || (n && n !== (g[2] || ""))) upd++;
        if (t) g[1] = t;
        if (n) g[2] = n;
      }
      items = items.filter((g) => g[0]);
      $("#glFilter").value = ""; $("#glImText").value = ""; $("#glImBox").classList.add("hidden");
      draw();
      toast(`นำเข้าแล้ว: เพิ่ม ${add} คำ · เปลี่ยน ${upd} คำ · เหมือนเดิม ${x.items.length - add - upd} คำ`
        + (x.skipped ? ` · อ่านไม่ได้ ${x.skipped} บรรทัด` : "") + (add || upd ? "\nกด 💾 บันทึก เพื่อใช้กับทั้งเกม" : ""), x.skipped ? "err" : "ok", 9000);
    } catch (e) { toast(e.message, "err", 8000); }
  };
  $("#glImGo").onclick = () => $("#glImText").value.trim() ? glMerge({ content: $("#glImText").value }) : toast("ยังไม่ได้วางข้อความ", "err");
  $("#glImFile").onclick = async () => {
    try {
      const p = (await api("/api/pick", { kind: "file" })).path;
      if (p) await glMerge({ path: p });
      else if (S.mode !== "window" && !navigator.userAgent.includes("Windows")) pickLocalFile((content, fmt) => glMerge({ content, fmt }));
    } catch (e) { toast(e.message, "err", 8000); }
  };
  $("#glAdd").onclick = () => {
    readInputs(); $("#glFilter").value = ""; items.push(["", "", ""]); draw();
    const rows = $$("#glBody tr[data-i]"); const last = rows[rows.length - 1]; if (last) $(".gl-o", last).focus();
  };
  $("#glAddAll").onclick = () => {
    readInputs();
    const have = new Set(items.map((g) => g[0]));
    for (const c of cands) if (c.src === "ตัวละคร" && !have.has(c.o)) items.push([c.o, c.th || "", ""]);
    draw();
  };
  $("#glBody").addEventListener("click", (ev) => {
    const f = ev.target.closest(".gl-find");
    if (f) {
      ev.preventDefault();
      closeModal();
      $("#searchInput").value = f.dataset.o;
      onSearch();
      return;
    }
    const d = ev.target.closest(".gl-del"); if (!d) return;
    readInputs(); items.splice(+d.closest("tr").dataset.i, 1); draw();
  });
  $("#glCands").addEventListener("click", (ev) => {
    const row = ev.target.closest(".gl-cand"); if (!row) return;
    readInputs();
    const c = cands.find((x) => x.o === row.dataset.o);
    items.push([c.o, c.th || "", ""]);
    draw();
    const rows = $$("#glBody tr[data-i]"); const last = rows[rows.length - 1];
    if (last) { const t = $(".gl-t", last); t.focus(); last.scrollIntoView({ block: "nearest" }); }
  });
  $("#glCancel").onclick = closeModal;
  async function saveGloss(close) {
    readInputs();
    const clean = items.filter((g) => g[0]);
    const noTh = clean.filter((g) => !g[1]).length;
    try {
      const res = await api("/api/glossary", { items: clean });
      setGlossary(res.glossary);
      items = res.glossary.map((g) => [...g]);
      stats = res.stats || {};
      S.glossMiss = res.miss || [];
      const n = Object.keys(res.changed).length;
      applyChanged(res.changed);
      renderList();
      if (close) closeModal(); else draw();
      toast(`บันทึกสมุดคำแล้ว ${res.glossary.length} คำ` + (n ? ` · แก้คำแปลในเกมให้ตรงแล้ว ${n} ข้อความ` : "")
        + (S.glossMiss.length ? ` · ยังไม่ตรง ${S.glossMiss.length} ข้อความ (เปิด 📖 แล้วกด 🔁 แปลใหม่)` : "")
        + (noTh ? ` · ${noTh} คำยังไม่ได้ใส่คำแปล (ยังไม่ถูกใช้)` : ""), S.glossMiss.length ? "err" : "ok", 8000);
      return true;
    } catch (e) { toast(e.message, "err"); return false; }
  }
  $("#glSave").onclick = () => saveGloss(true);
}

// ------------------------------------------------------------------ 🗣 สรรพนามประจำตัวละคร
const VOICE_FIELDS = ["self", "you", "end", "note"];
const VOICE_SUGGEST = {
  self: ["ผม", "ฉัน", "ข้า", "หนู", "ดิฉัน", "เรา", "กู", "ข้าพเจ้า", "เค้า", "ชั้น", "อั๊ว", "กระผม", "หม่อมฉัน"],
  you: ["เธอ", "เจ้า", "นาย", "คุณ", "แก", "ท่าน", "มึง", "ตัวเอง", "เอ็ง", "พี่", "น้อง", "ลื้อ"],
  end: ["ครับ", "ค่ะ / คะ", "จ้ะ / จ๊ะ", "นะ", "ขอรับ", "เจ้าค่ะ", "วะ", "เว้ย", "ล่ะ", "งับ", "ไม่มี (พูดห้วนๆ)"],
};
function whoOf(e) { const sp = e.sp || ""; return sp.startsWith("[") && sp.endsWith("]") ? sp.slice(1, -1) : sp; }
const NO_SPEAKER = "*";  // บทพูดที่ไม่มีชื่อผู้พูด (บทบรรยาย / ความคิดตัวเอก)
const NO_SPEAKER_TH = "บรรทัดที่ไม่มีชื่อผู้พูด (บทบรรยาย / ความคิดของตัวเอก)";
function voiceKey(e) { return e.t === "msg" ? whoOf(e) || NO_SPEAKER : ""; }
function voiceDesc(d) {
  return [d.self ? `แทนตัวเองว่า "${d.self}"` : "", d.you ? `เรียกคนที่คุยด้วยว่า "${d.you}"` : "",
    d.end ? `คำลงท้าย "${d.end}"` : "", d.note || ""].filter(Boolean).join(" · ");
}
// คำสั่งเรื่องสรรพนามสำหรับ Export (เฉพาะผู้พูดที่อยู่ในชุดนั้น) ตรงกับ core.voice_rules ฝั่งโปรแกรม
function voicePrompt(text, no) {
  const vs = S.voices || {};
  const seen = new Set();
  const rows = [];
  for (const m of text.matchAll(/^<<<(\d+)(?:\|([^>\n]*))?>>>/gm)) {
    const e = S.entries[+m[1]];
    const w = m[2] || (e && e.t === "msg" ? NO_SPEAKER : "");
    if (!w || seen.has(w) || !vs[w]) continue;
    seen.add(w);
    const d = voiceDesc(vs[w]);
    if (d) rows.push(`   - ${w === NO_SPEAKER ? NO_SPEAKER_TH : w}: ${d}`);
  }
  if (!rows.length) return "";
  return `${no}. สรรพนามประจำตัวละคร (ดูจากชื่อผู้พูดใน <<<ตัวเลข|ชื่อผู้พูด>>>) ให้ใช้ตามนี้เป็นค่าเริ่มต้นอย่างสม่ำเสมอ`
    + " แต่เปลี่ยนได้เมื่อฉากต้องการ เช่น โกรธ ทะเลาะ ฉากรุนแรง อาจใช้ แก / กู / มึง หรือพูดกับคนที่สูงกว่าอาจสุภาพขึ้น:\n" + rows.join("\n") + "\n";
}
function faceUrl(f) {
  S.faceUrl = S.faceUrl || {};
  if (!S.faceUrl[f]) {
    S.faceUrl[f] = fetch("/api/face?f=" + encodeURIComponent(f), { headers: { "X-Token": TOKEN } })
      .then(async (r) => (r.ok ? URL.createObjectURL(await r.blob()) : ""))
      .catch(() => "");
  }
  return S.faceUrl[f];
}
async function openVoices() {
  await flushSave();
  let r;
  try { r = await api("/api/voices", {}); } catch (e) { toast(e.message, "err"); return; }
  const before = JSON.stringify(r.voices || {});
  const voices = JSON.parse(before);
  const sps = r.speakers || [];
  const known = new Set(sps.map((x) => x.who));
  // ผู้พูดที่ตั้งไว้แต่ไม่พบในเกมแล้ว ยังแสดงไว้ให้ลบได้
  for (const w of Object.keys(voices)) if (!known.has(w)) sps.push({ who: w, n: 0, done: 0, samples: [], gone: true });
  const st = { q: "", shown: 150 };
  const dl = (k) => `<datalist id="vs_${k}">${VOICE_SUGGEST[k].map((x) => `<option value="${esc(x)}">`).join("")}</datalist>`;
  const body = modal("🗣 สรรพนามประจำตัวละคร", `
    <p class="muted small" style="margin-top:0">ตั้งว่าแต่ละตัวละคร <b>แทนตัวเอง</b> และ <b>เรียกคนอื่น</b> ว่าอะไร เช่น A ใช้ ข้า / เจ้า, B ใช้ ฉัน / เธอ
    · ใช้ตอนแปลอัตโนมัติด้วย AI / Claude และใส่ในคำสั่งตอน Export ให้แชท AI (Google ใช้ไม่ได้)
    · เป็น <b>ค่าเริ่มต้น</b>: AI ยังเปลี่ยนได้ตามฉาก เช่น ฉากโกรธ/รุนแรงอาจใช้ แก หรือกู
    · ชื่อผู้พูดมาจากช่องชื่อ (MZ/ปลั๊กอิน), 【ชื่อ】, ชื่อ「 หรือบรรทัดแรกที่เป็นชื่อ ถ้าเกมไม่มีชื่อ จะแสดงเป็นรูปหน้า</p>
    ${dl("self")}${dl("you")}${dl("end")}
    <div class="gl-head"><b>ผู้พูดในเกม</b> <span class="muted small" id="vCount"></span>
      <input id="vFilter" placeholder="ค้นหา..." spellcheck="false"></div>
    <div class="v-wrap"><table class="gl v-tab"><thead><tr><th></th><th>ผู้พูด</th><th>แทนตัวเอง</th><th>เรียกคนที่คุยด้วย</th><th>คำลงท้าย</th><th>นิสัย / วิธีพูด (บอก AI)</th></tr></thead>
    <tbody id="vBody"></tbody></table><div id="vMore"></div></div>
    <div id="vAfter" class="small" style="margin-top:8px"></div>`,
    `<span class="muted small" id="vInfo" style="margin-right:auto"></span><button class="btn" id="vCancel">ปิด</button><button class="btn primary" id="vSave">💾 บันทึก</button>`, true);
  const readInputs = () => {
    for (const tr of $$("#vBody tr[data-w]")) {
      const w = tr.dataset.w;
      const d = {};
      for (const k of VOICE_FIELDS) d[k] = $(`.v-${k}`, tr).value.trim();
      if (VOICE_FIELDS.some((k) => d[k])) voices[w] = d; else delete voices[w];
    }
  };
  const draw = () => {
    const q = st.q.toLowerCase();
    const list = sps.filter((x) => !q || x.who.toLowerCase().includes(q) || x.samples.some((t) => t.toLowerCase().includes(q))
      || VOICE_FIELDS.some((k) => ((voices[x.who] || {})[k] || "").toLowerCase().includes(q)));
    $("#vBody").innerHTML = list.slice(0, st.shown).map((x) => {
      const d = voices[x.who] || {};
      const face = x.face ? `<div class="v-face" data-f="${esc(x.face[0])}" data-i="${x.face[1]}" title="${esc(x.face[0])} #${x.face[1]}"></div>` : `<div class="v-face none"></div>`;
      const name = x.who === NO_SPEAKER ? `<i>${esc(NO_SPEAKER_TH)}</i>`
        : x.face_only ? `<span class="muted">รูปหน้า</span> ${esc(x.who)}` : `<b>${esc(x.who)}</b>`;
      const meta = x.gone ? `<span class="warns">ไม่พบในเกมแล้ว</span>` : `<a href="#" class="v-find" data-w="${esc(x.who)}" title="ดูบทพูดของตัวละครนี้">🔍 ${x.n} บท</a>`;
      const samp = x.samples.map((t) => esc(t.replace(/\n/g, " "))).join("\n");
      return `<tr data-w="${esc(x.who)}"><td>${face}</td>
        <td class="v-who" title="${samp}">${name}<div class="small">${meta}</div><div class="muted small v-samp">${esc((x.samples[0] || "").replace(/\n/g, " ").slice(0, 40))}</div></td>
        <td><input class="v-self" list="vs_self" value="${esc(d.self || "")}" placeholder="เช่น ข้า" spellcheck="false"></td>
        <td><input class="v-you" list="vs_you" value="${esc(d.you || "")}" placeholder="เช่น เจ้า" spellcheck="false"></td>
        <td><input class="v-end" list="vs_end" value="${esc(d.end || "")}" placeholder="เช่น ค่ะ" spellcheck="false"></td>
        <td><input class="v-note" value="${esc(d.note || "")}" placeholder="เช่น ผู้หญิง สุภาพ / โจรปากหมา" spellcheck="false"></td></tr>`;
    }).join("") || `<tr><td colspan="6" class="muted small" style="padding:10px">${sps.length ? "ไม่พบ" : "ไม่พบชื่อผู้พูดในเกมนี้"}</td></tr>`;
    $("#vMore").innerHTML = list.length > st.shown ? `<button class="btn small" id="vMoreBtn">แสดงเพิ่ม (${list.length - st.shown})</button>` : "";
    $("#vCount").textContent = `(${sps.filter((x) => !x.gone && x.who !== NO_SPEAKER).length} คน · ตั้งแล้ว ${Object.keys(voices).length})`;
    for (const el of $$(".v-face[data-f]", body)) {
      faceUrl(el.dataset.f).then((u) => {
        if (!u) { el.classList.add("none"); return; }
        const i = +el.dataset.i;
        el.style.backgroundImage = `url(${u})`;
        el.style.backgroundPosition = `${(i % 4) * 100 / 3}% ${Math.floor(i / 4) * 100}%`;
      });
    }
  };
  draw();
  $("#vFilter").oninput = () => { readInputs(); st.q = $("#vFilter").value.trim(); st.shown = 150; draw(); };
  body.addEventListener("click", (ev) => {
    if (ev.target.id === "vMoreBtn") { readInputs(); st.shown += 150; draw(); return; }
    const f = ev.target.closest(".v-find");
    if (f) {
      ev.preventDefault();
      readInputs();
      const w = f.dataset.w;
      const ids = S.entries.filter((e) => voiceKey(e) === w).map((e) => e.id);
      closeModal();
      showIdsView(ids, `🗣 ${w === NO_SPEAKER ? NO_SPEAKER_TH : "บทพูดของ " + w}`);
    }
  });
  $("#vCancel").onclick = closeModal;
  $("#vSave").onclick = async () => {
    readInputs();
    const old = JSON.parse(before);
    try {
      const res = await api("/api/voices", { voices });
      S.voices = res.voices || {};
      $("#vCount").textContent = `(${sps.filter((x) => !x.gone && x.who !== NO_SPEAKER).length} คน · ตั้งแล้ว ${Object.keys(S.voices).length})`;
    } catch (e) { toast(e.message, "err"); return; }
    // ตัวละครที่เปลี่ยนสรรพนาม -> บทที่แปลไว้แล้ว อาจอยากแปลใหม่
    const changed = new Set([...Object.keys(old), ...Object.keys(S.voices)].filter((w) => JSON.stringify(old[w] || null) !== JSON.stringify(S.voices[w] || null)));
    const ids = S.entries.filter((e) => e.tr && changed.has(voiceKey(e))).map((e) => e.id);
    S.voiceIds = ids;
    if (!ids.length) { closeModal(); toast(`บันทึกสรรพนามแล้ว (${Object.keys(S.voices).length} ตัวละคร) ใช้ตอนแปลครั้งต่อไป`, "ok", 6000); return; }
    $("#vAfter").innerHTML = `✅ บันทึกแล้ว · ตัวละครที่แก้ มีบทที่แปลไว้แล้ว <b>${ids.length}</b> ข้อความ ซึ่งยังใช้สรรพนามแบบเดิม
      <button class="btn small" id="vRetr">🔁 แปลใหม่ ${ids.length} ข้อความนี้</button> <button class="btn small" id="vExp">📤 Export ให้แชท AI</button>`;
    $("#vRetr").onclick = () => openTranslate("voice");
    $("#vExp").onclick = () => openExport("voice");
  };
}

// ------------------------------------------------------------------ ลากวาง
function bindDrop() {
  let depth = 0;
  const ov = $("#dropOverlay");
  document.addEventListener("dragenter", (e) => { e.preventDefault(); depth++; ov.classList.remove("hidden"); $("#dropzone").classList.add("over"); });
  document.addEventListener("dragleave", (e) => { depth--; if (depth <= 0) { depth = 0; ov.classList.add("hidden"); $("#dropzone").classList.remove("over"); } });
  document.addEventListener("dragover", (e) => { e.preventDefault(); });
  document.addEventListener("drop", async (e) => {
    e.preventDefault();
    depth = 0; ov.classList.add("hidden"); $("#dropzone").classList.remove("over");
    if (S.mode === "window") return; // หน้าต่างโปรแกรมส่ง path เต็มมาทาง nativeDrop
    const items = Array.from(e.dataTransfer.items || []);
    const ent = items[0] && items[0].webkitGetAsEntry ? items[0].webkitGetAsEntry() : null;
    const file = e.dataTransfer.files[0];
    if (ent && ent.isFile && file && /\.(txt|csv|json)$/i.test(file.name) && S.proj) {
      const text = await file.text();
      const fmt = /\.csv$/i.test(file.name) ? "csv" : /\.json$/i.test(file.name) ? "json" : null;
      try { afterImport(await api("/api/import", { content: text, fmt })); } catch (er) { toast(er.message, "err"); }
      return;
    }
    toast(`โหมดเบราว์เซอร์รู้แค่ชื่อโฟลเดอร์ "${file ? file.name : ""}" ไม่รู้ที่อยู่เต็ม\nให้กด "เลือกโฟลเดอร์เกม" หรือวางที่อยู่โฟลเดอร์ในช่อง หรือลากโฟลเดอร์ไปวางบนไฟล์ RPGM_Translator.bat`, "err", 9000);
  });
}
window.nativeDrop = (paths) => {
  if (!paths || !paths.length) { toast("อ่านที่อยู่ของสิ่งที่ลากมาไม่ได้ ลองกด 'เลือกโฟลเดอร์เกม'", "err"); return; }
  openGame(paths[0]);
};

// ------------------------------------------------------------------ ผูกปุ่ม
function bindStatic() {
  bindDrop();
  $("#btnPick").onclick = async () => {
    const r = await api("/api/pick", { kind: "folder" }).catch((e) => ({ error: e.message }));
    if (r.path) openGame(r.path);
    else if (!r.error && S.mode !== "window" && !navigator.userAgent.includes("Windows")) toast("เลือกโฟลเดอร์ไม่ได้ในระบบนี้ ให้วางที่อยู่โฟลเดอร์ในช่องด้านล่าง", "err");
  };
  $("#btnOpenPath").onclick = () => openGame($("#pathInput").value.trim().replace(/^"|"$/g, ""));
  $("#pathInput").addEventListener("keydown", (e) => { if (e.key === "Enter") $("#btnOpenPath").click(); });
  $("#tree").addEventListener("click", onTreeClick);
  $("#tree").addEventListener("mousedown", onTreeMouseDown);
  document.addEventListener("mousemove", onTreeMouseMove);
  document.addEventListener("mouseup", onTreeMouseUp);
  $("#btnCheckAll").onclick = selectAllVisible;
  $("#btnCheckTodo").onclick = selectTodo;
  $("#btnCheckTr").onclick = () => openTranslate("checked");
  $("#btnCheckEx").onclick = () => openExport("checked");
  $("#btnCheckClear").onclick = () => { S.checked.clear(); renderTree(); };
  $("#btnTrView").onclick = () => openTranslate("view");
  $("#btnGRest").onclick = openGoogleRest;
  $("#btnGloss").onclick = openGlossary;
  $("#btnVoice").onclick = () => openVoices();
  $("#btnCheck").onclick = () => openCheck();
  $$(".tab").forEach((b) => (b.onclick = () => {
    setTab(b.dataset.tab);
    const g = S.proj.groups.find((x) => (S.tab === "dialog" ? x.kind !== "other" : x.kind === "other"));
    if (g) showGroup(g.id);
  }));
  $("#sideFilter").addEventListener("input", renderTree);
  const list = $("#list");
  list.addEventListener("input", onListInput);
  list.addEventListener("click", onListClick);
  list.addEventListener("keydown", onListKey);
  list.addEventListener("focusin", onListFocus);
  list.addEventListener("scroll", () => {
    if (S.rendered < S.viewList.length && list.scrollTop + list.clientHeight > list.scrollHeight - 600) renderMore();
  });
  $$("#segFilter button").forEach((b) => (b.onclick = () => {
    $$("#segFilter button").forEach((x) => x.classList.toggle("active", x === b));
    S.filter = b.dataset.f;
    renderList();
  }));
  $("#searchInput").addEventListener("input", onSearch);
  $("#btnSrcEd").onclick = showSrcEdited;
  $("#btnReplace").onclick = () => $("#replaceBar").classList.toggle("hidden");
  $("#btnDoReplace").onclick = doReplace;
  $("#btnExport").onclick = () => openExport();
  $("#btnImport").onclick = openImport;
  $("#btnGoogle").onclick = () => openTranslate();
  $("#btnApply").onclick = openApply;
  $("#jobBadge").onclick = () => jobModal(S.job ? S.job.title : "งาน");
  $("#btnPlay").onclick = () => api("/api/play", {}).then((r) => toast("เปิดเกม: " + r.path, "ok")).catch((e) => toast(e.message, "err", 7000));
  $("#btnMore").onclick = (e) => { e.stopPropagation(); $("#moreMenu").classList.toggle("hidden"); };
  document.addEventListener("click", (e) => { if (!e.target.closest(".menu-wrap")) $("#moreMenu").classList.add("hidden"); });
  $$("#moreMenu button").forEach((b) => (b.onclick = () => onMore(b.dataset.act)));
  $("#modalClose").onclick = closeModal;
  $("#modal").addEventListener("mousedown", (e) => { if (e.target.id === "modal") closeModal(); });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && $("#srcBox")) { closeSrcEdit(); return; }
    if (e.key === "Escape" && $("#histBox")) { closeHistory(); return; }
    if (e.key === "Escape" && e.target.closest && e.target.closest("#chkList textarea")) { e.target.blur(); return; }
    if (e.key === "Escape" && !$("#modal").classList.contains("hidden")) closeModal();
    if (e.key === "s" && e.ctrlKey) { e.preventDefault(); flushSave(); }
    if (e.key === "f" && e.ctrlKey && S.proj) { e.preventDefault(); $("#searchInput").focus(); }
  });
}

init().catch((e) => toast("เริ่มโปรแกรมไม่สำเร็จ: " + e.message, "err", 15000));
