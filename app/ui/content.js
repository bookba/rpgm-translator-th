"use strict";
// ======================================================================
//  🛡 ตรวจเนื้อหาสุ่มเสี่ยง (โหลดเฉพาะเวอร์ชันแยก ดู app/content.py)
// ======================================================================
const Content = { map: new Map(), res: null, timer: 0, seq: 0, done: 0 };

function contentApply(r) {
  Content.res = r;
  Content.kinds = Object.fromEntries(r.kinds.map((k) => [k.id, k]));
  Content.map = new Map(r.items.map((x) => [x.id, x.hits]));
  const bad = r.items.filter((x) => x.hits.some((h) => Content.kinds[h[0]].sev === "bad")).length;
  $("#btnContent").innerHTML = "🛡 ตรวจเนื้อหา" + (r.items.length ? ` <span class="${bad ? "badge-bad" : "badge-warn"}">${r.items.length}</span>` : "");
  $$("#list .row").forEach((row) => Content.row(S.entries[+row.dataset.id], row));
}
async function contentCall(body) {
  const seq = ++Content.seq, proj = S.proj;
  const r = await api("/api/content", body);
  if (seq > Content.done && proj === S.proj) { Content.done = seq; contentApply(r); }  // คำตอบเก่ามาทีหลังไม่ทับของใหม่
  return r;
}
function contentHits(hits) {
  return hits.map(([k, words, side]) => {
    const c = Content.kinds[k];
    const where = side === "t" ? " (ในคำแปล)" : side === "o" ? " (ในต้นฉบับ)" : "";
    return `<div class="ct-hit ${c.sev}" title="${esc(c.tip)}">${c.sev === "bad" ? "⛔" : "⚠"} ${esc(c.name)}: <b>${esc(words.join(", "))}</b>${where}</div>`;
  }).join("");
}
// ป้ายใต้ข้อความในรายการหลัก
Content.row = (e, row) => {
  const old = $(".ct-tags", row);
  if (old) old.remove();
  const hits = Content.map.get(e.id);
  if (!hits) return;
  const d = document.createElement("div");
  d.className = "ct-tags small";
  d.innerHTML = contentHits(hits);
  $(".orig", row).appendChild(d);
};
Content.loaded = () => { Content.map = new Map(); Content.res = null; contentCall({}).catch((e) => toast("ตรวจเนื้อหาไม่ได้: " + e.message, "err")); };
Content.changed = () => {
  clearTimeout(Content.timer);
  Content.timer = setTimeout(() => { if (S.proj) contentCall({}).catch(() => {}); }, 1500);
};

async function openContent() {
  await flushSave();
  const st = { kind: "", f: "all", shown: 200 };
  const body = modal("🛡 ตรวจเนื้อหาสุ่มเสี่ยง", `<p class="muted">กำลังตรวจ...</p>`, "", true);
  try { await contentCall({}); } catch (e) { toast(e.message, "err"); closeModal(); return; }
  if (!body.isConnected) return;
  body.innerHTML = `
    <div class="muted small">ตรวจจากรายการคำทั้งในต้นฉบับและคำแปล ทำงานในเครื่อง ไม่ส่งข้อความออกไปไหน และไม่แก้ข้อความให้ · เนื้อหาที่สื่อเป็นนัยโดยไม่มีคำตรงๆ จะตรวจไม่เจอ</div>
    <div id="ctSeg" class="seg ct-seg"></div>
    <div id="ctKinds" class="chk-kinds"></div>
    <div id="ctActs" class="chk-acts"></div>
    <details id="ctCfg" class="ct-cfg"><summary>⚙ เลือกชนิดที่ตรวจ / เพิ่มคำ / ยกเว้นคำ</summary>
      <div id="ctOff" class="opts"></div>
      <div class="ct-two"><label>คำที่ให้ตรวจเพิ่ม (บรรทัดละคำ)<textarea id="ctWords" rows="4" spellcheck="false"></textarea></label>
      <label>คำที่ไม่ต้องเตือน (บรรทัดละคำ)<textarea id="ctAllow" rows="4" spellcheck="false"></textarea></label></div>
      <button class="btn primary" id="ctSave">บันทึกแล้วตรวจใหม่</button></details>
    <div id="ctList"></div>`;
  // ตัวกรอง: ทั้งหมด / ยังไม่แปล / แปลแล้ว (นับเฉพาะข้อความที่พบ)
  const FILTERS = { all: ["ทั้งหมด", () => true], todo: ["ยังไม่แปล", (x) => !S.entries[x.id].tr], done: ["แปลแล้ว", (x) => !!S.entries[x.id].tr] };
  const pool = () => Content.res.items.filter(FILTERS[st.f][1]);
  const sel = () => pool().filter((x) => !st.kind || x.hits.some((h) => h[0] === st.kind));
  const fillCfg = () => {
    const r = Content.res;
    $("#ctOff", body).innerHTML = r.kinds.filter((k) => k.id !== "custom").map((k) => `<label title="${esc(k.tip)}"><input type="checkbox" data-kind="${k.id}" ${r.off.includes(k.id) ? "" : "checked"}> ${esc(k.name)}</label>`).join("");
    $("#ctWords", body).value = r.words.join("\n");
    $("#ctAllow", body).value = r.allow.join("\n");
  };
  const render = () => {
    const r = Content.res, cnt = {}, items = pool();
    $("#ctSeg", body).innerHTML = Object.entries(FILTERS).map(([k, [n, fn]]) => `<button data-f="${k}" class="${st.f === k ? "active" : ""}">${n} ${r.items.filter(fn).length}</button>`).join("");
    for (const x of items) for (const h of x.hits) cnt[h[0]] = (cnt[h[0]] || 0) + 1;
    if (st.kind && !cnt[st.kind]) st.kind = "";
    const hidden = r.hidden.length ? ` <span class="muted small">(ซ่อนที่กด 👌 ไว้ ${r.hidden.length} ข้อความ · <a href="#" id="ctUnhide">แสดงอีกครั้ง</a>)</span>` : "";
    $("#ctKinds", body).innerHTML = (!r.items.length ? `<p class="ok-big">✅ ไม่พบคำสุ่มเสี่ยงตามรายการคำ</p>`
      : !items.length ? `<p class="muted">ไม่มีข้อความที่พบในกลุ่ม "${FILTERS[st.f][0]}"</p>`
      : `<button class="chip-k ${st.kind ? "" : "on"}" data-k="">ทุกชนิด <b>${items.length}</b></button>` + r.kinds.filter((k) => cnt[k.id]).map((k) =>
        `<button class="chip-k sev-${k.sev} ${st.kind === k.id ? "on" : ""}" data-k="${k.id}" title="${esc(k.tip)}">${k.sev === "bad" ? "⛔" : "⚠"} ${esc(k.name)} <b>${cnt[k.id]}</b></button>`).join("")) + hidden;
    const cur = sel();
    $("#ctActs", body).innerHTML = !cur.length ? "" : `<div class="muted small">${st.kind ? esc(Content.kinds[st.kind].tip) : "⛔ = เสี่ยงสูง ควรเปิดดูทุกข้อความ · ⚠ = ควรรู้ไว้ · กดหัวข้อด้านบนเพื่อดูทีละชนิด"}</div>
      <div class="btn-row"><button class="btn" id="ctOpen">📝 เปิดในรายการหลัก (${cur.length})</button>
      <button class="btn" id="ctReport" title="บันทึกข้อความที่แสดงอยู่เป็นไฟล์ .csv เปิดใน Excel ได้">📄 บันทึกรายงาน (${cur.length})</button></div>`;
    $("#ctList", body).innerHTML = !cur.length ? "" : `<table class="issues chk"><thead><tr><th>#</th><th>ต้นฉบับ</th><th>คำแปล</th><th>ที่พบ</th><th></th></tr></thead><tbody>
      ${cur.slice(0, st.shown).map((x) => { const e = S.entries[x.id]; return `<tr>
        <td class="muted small">${e.id}<br>${esc(S.groups[e.g].name)}${e.s ? " › " + esc(e.s) : ""}</td>
        <td class="chk-txt">${hlCodes(e.o)}</td><td class="chk-txt">${e.tr ? hlCodes(e.tr) : `<span class="muted">ยังไม่แปล</span>`}</td>
        <td class="small">${contentHits(x.hits)}</td>
        <td class="nowrap"><button class="btn small" data-go="${e.id}">ไปดู</button><br><button class="btn small" data-ok="${e.id}" title="ตรวจแล้วไม่เป็นไร ซ่อนไว้ (ถ้าข้อความเปลี่ยนจะเตือนใหม่)">👌</button></td></tr>`; }).join("")}
      </tbody></table>${cur.length > st.shown ? `<button class="btn" id="ctMore">แสดงเพิ่ม (${cur.length - st.shown})</button>` : ""}`;
  };
  const lines = (id) => $(id, body).value.split("\n");
  const act = async (req, cfg) => {
    try { await contentCall(req); if (body.isConnected) { render(); if (cfg) fillCfg(); } } catch (e) { toast(e.message, "err"); }
  };
  body.addEventListener("click", async (ev) => {
    const t = ev.target.closest("button, a");
    if (!t) return;
    if (t.dataset.f) { st.f = t.dataset.f; st.shown = 200; render(); return; }
    if (t.dataset.k !== undefined) { st.kind = t.dataset.k; st.shown = 200; render(); return; }
    if (t.dataset.go) { closeModal(); gotoIssue({ first: +t.dataset.go }); return; }
    if (t.dataset.ok) { await act({ ok: [+t.dataset.ok], on: true }); return; }
    if (t.id === "ctUnhide") { ev.preventDefault(); await act({ ok: Content.res.hidden, on: false }); return; }
    if (t.id === "ctMore") { st.shown += 300; render(); return; }
    if (t.id === "ctSave") {
      await act({ cfg: { off: $$("#ctOff input", body).filter((x) => !x.checked).map((x) => x.dataset.kind), words: lines("#ctWords"), allow: lines("#ctAllow") } }, true);
      return;
    }
    if (t.id === "ctOpen") {
      const ids = sel().map((x) => x.id);
      closeModal();
      showIdsView(ids, `🛡 เนื้อหาสุ่มเสี่ยง: ${st.kind ? Content.kinds[st.kind].name : "ทุกชนิด"}${st.f === "all" ? "" : ` (${FILTERS[st.f][0]})`}`);
      return;
    }
    if (t.id === "ctReport") {
      try {
        const r = await api("/api/content_report", { ids: sel().map((x) => x.id) });
        toast(`บันทึกรายงาน ${r.count} ข้อความแล้วที่\n${r.path}`, "ok", 9000);
        api("/api/openpath", { path: r.dir }).catch(() => {});
      } catch (e) { toast(e.message, "err"); }
    }
  });
  fillCfg();
  render();
}

// ปุ่มบนแถบเครื่องมือ + เมนู + ชื่อเวอร์ชัน
$("#btnCheck").insertAdjacentHTML("afterend", `<button class="btn" id="btnContent" title="หาข้อความที่มีเนื้อหาสุ่มเสี่ยง (ทางเพศ ผู้เยาว์ ความรุนแรง ยาเสพติด ศาสนา/การเมือง ฯลฯ)">🛡 ตรวจเนื้อหา</button>`);
$("#btnContent").onclick = openContent;
$$(".brand").forEach((b) => b.insertAdjacentHTML("beforeend", ` <span class="ct-ed">🛡 ตรวจเนื้อหา</span>`));
window.ContentHook = Content;
if (S.proj) Content.loaded();  // เปิดเกมไปแล้วก่อนไฟล์นี้โหลดเสร็จ
