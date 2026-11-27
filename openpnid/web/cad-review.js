/* The list of what a CAD import could not decide, and the answers to it.

   The list is the work here, so everything hangs off it: an item says what is
   in doubt, clicking it goes to that spot on the sheet with the original CAD
   lines underneath, and its answer rebuilds the sheet at once. Answers are kept
   on the server per sheet, so closing the browser loses nothing. */

let review = null;          // the server's state, null when no CAD sheet is open
let current = null;         // "kind|ref" of the item being answered
let underlay = "";          // the sheet's own lines, as SVG
let boxing = null;          // {tag} while somebody is drawing round equipment
let picked = null;          // the box they drew, waiting for its class and tag
let cadView = "over";       // over, cad, rebuilt
let reviewError = "";
let picked_rows = new Set();    // keys ticked for doing several at once
let linking = null;         // the loose end waiting for the one it joins
let truth = null;           // the score, while checking the sheet against a person
let adding = "valve";       // what a click on an empty spot adds as missed
let truthTab = "symbols";   // symbols or links
let stretch = null;         // the stretch of pipe being judged
let missingFrom = null;     // first object of a connection that was missed
let jobOnly = true;         // with a job chosen: show only what it needs answered

const esc = s => String(s ?? "").replace(/[&<>"]/g,
  c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
const keyOf = r => `${r.kind}|${r.ref}`;
// The rows on show: with a job chosen, only what that job needs answered.
const shown = () => review.scope?.found && jobOnly ? review.items.filter(r => r.job) : review.items;

const GIVEN_LABEL = {
  join: "接到旁边符号", drop: "不是管线，删掉", keep: "看过，不改", tags: "位号",
  classes: "类型", ends: "去向", lines: "管线号", chambers: "壳程/管程", equipment: "框选设备",
  crossings: "交叉", links: "两头相连",
};

function classOptions(kinds, chosen) {
  return catalog.filter(c => kinds.includes(c.kind))
    .sort((a, b) => a.label.localeCompare(b.label, "zh"))
    .map(c => `<option value="${esc(c.key)}"${c.key === chosen ? " selected" : ""}>` +
              `${esc(c.label)}</option>`).join("");
}

/* ---------- opening a file: say what its blocks and layers mean ---------- */

async function cadOpen(file) {
  switchPane("paneCheck");
  $("checkBody").innerHTML = `<p class="hint">正在读 ${esc(file.name)} ……</p>`;
  const body = new FormData();
  body.append("file", file);
  const res = await fetch("/api/cad/open", {method: "POST", body});
  const data = await res.json();
  if (!res.ok) {
    $("checkBody").innerHTML = `<p class="hint">${esc(data.error)}</p>`;
    return;
  }
  drawMapping(data, data.mapping || {});
}

function drawMapping(scan, m) {
  const dlg = $("cadDialog");
  const role = name => m.blocks?.[name]
    || ((m.ignore_blocks || scan.suggested_ignore).includes(name) ? "@ignore" : "")
    || ((m.instrument_blocks || []).includes(name) ? "@instrument" : "");
  const blocks = Object.entries(scan.blocks).sort((a, b) => b[1] - a[1]);
  const layers = Object.entries(scan.layers).map(([name, kinds]) =>
    [name, (kinds.LINE || 0) + (kinds.LWPOLYLINE || 0)]).filter(l => l[1])
    .sort((a, b) => b[1] - a[1]);
  const sheetAt = (m.window || []).join();
  const legendAt = (m.legend || []).join();
  dlg.innerHTML = `
    <h3>${esc(scan.name)}：这张图怎么读</h3>
    ${scan.reused_from ? `<p class="hint">已沿用「${esc(scan.reused_from)}」的读法（这张图的图块有 ${Math.round(scan.fit * 100)}% 它认识），图块、图层和格式都先填好了。
      这张图的图幅和图例要自己选，也请扫一眼有没有对不上的。</p>` : ""}
    ${scan.sheets.length ? `<h4>图幅（找到 ${scan.sheets.length} 张，一次重建一张）</h4>
    <select id="mSheet" style="width:100%">${scan.sheets.map((s, i) =>
      `<option value="${i}"${s.window.join() === sheetAt ? " selected" : ""}>` +
      `${i + 1}. ${esc(s.title)}</option>`).join("")}</select>` : ""}
    ${scan.sheets.length ? `<h4>图例页（这套图自己的符号，从这里读）</h4>
    <select id="mLegend" style="width:100%"><option value="">不用图例</option>${scan.sheets.map((s, i) =>
      `<option value="${i}"${legendAt === s.window.join() || (!m.legend && /图例/.test(s.title)) ? " selected" : ""}>` +
      `${i + 1}. ${esc(s.title)}</option>`).join("")}</select>` : ""}
    <h4>图块是什么</h4>
    <table>${blocks.map(([name, n]) => `<tr><td>${esc(name)}</td><td>${n}</td><td>
      <select data-block="${esc(name)}">
        <option value="">未定（留在线上，进清单）</option>
        <option value="@ignore"${role(name) === "@ignore" ? " selected" : ""}>注释，不读</option>
        <option value="@instrument"${role(name) === "@instrument" ? " selected" : ""}>仪表泡</option>
        <option value="OffPage"${role(name) === "OffPage" ? " selected" : ""}>跨图箭头</option>
        ${classOptions(["piping_component", "equipment"], role(name))}
      </select></td></tr>`).join("")}</table>
    <h4>哪些线型不是管线（信号线、伴热常靠线型区分，看图例）</h4>
    <div class="layers">${Object.entries(scan.linetypes).filter(([, t]) => !t.plain).map(([name, t]) =>
      `<label title="${esc(t.look)}"><input type="checkbox" data-linetype="${esc(name)}"
      ${(m.ignore_linetypes ?? Object.keys(scan.linetypes)).includes(name) ? " checked" : ""}>
      ${esc(name)} <span class="hint">${t.count}</span></label>`).join("")}</div>
    <h4>哪些图层上的线是管线</h4>
    <div class="layers">${layers.map(([name, n]) => `<label><input type="checkbox"
      data-layer="${esc(name)}"${(m.pipe_layers || []).includes(name) ? " checked" : ""}>
      ${esc(name)} <span class="hint">${n}</span></label>`).join("")}</div>
    <h4>图上的约定（看这套图的图例）</h4>
    <div class="field"><span>散线蝴蝶结算</span>
      <select id="mBowtie"><option value="">不识别</option>
        ${classOptions(["piping_component"], m.bowtie)}</select></div>
    <div class="field"><span>8 字盲板算</span>
      <select id="mSpec"><option value="">不识别</option>
        ${classOptions(["piping_component"], m.spectacle)}</select></div>
    <div class="field"><span>管线交叉</span><label><input type="checkbox" id="mCross"
      ${m.broken_crossings ? "checked" : ""}> 图例规定不相连的交叉要断线，所以没断的十字算相连</label></div>
    <div class="field"><span>梯形大小头算</span>
      <select id="mReducer"><option value="">不识别</option>
        ${classOptions(["piping_component"], m.reducer)}</select></div>
    <div class="field"><span>管道等级格式</span><input id="mSpec2" placeholder="如 ^\\d[A-Z]\\d$，留空表示不读" value="${esc(m.spec_pattern ?? "")}"></div>
    <div class="field"><span>位号格式</span><input id="mTag" value="${esc(m.tag_pattern ?? "^[A-Z]{1,3}-[A-Z0-9]+$")}"></div>
    <div class="field"><span>管线号格式</span><input id="mLine" value="${esc(m.line_pattern ?? "^(?P<fluid>[A-Za-z0-9]+)-(?P<no>\\d+)-DN(?P<dn>\\d+)$")}"></div>
    <div class="field"><span>跨图框图号格式</span><input id="mRef" placeholder="留空表示不读跨图框" value="${esc(m.sheet_ref ?? "")}"></div>
    <div class="foot">
      <label><input type="file" id="mFile" accept=".json" hidden>
        <button type="button" id="mLoad">读映射文件…</button></label>
      <span class="rv-err" id="mErr"></span><span class="gap"></span>
      <button type="button" id="mCancel">取消</button>
      <button type="button" id="mGo"><b>开始重建</b></button>
    </div>`;
  $("mLoad").onclick = () => $("mFile").click();
  $("mFile").onchange = async ev => {
    try {
      drawMapping(scan, JSON.parse(await ev.target.files[0].text()));
    } catch (e) {
      $("mErr").textContent = "这不是映射文件：" + e.message;
    }
  };
  $("mCancel").onclick = () => { dlg.close(); refreshCheck(); };
  $("mGo").onclick = async () => {
    const mapping = {...m, blocks: {}, ignore_blocks: [], instrument_blocks: [],
      pipe_layers: [...dlg.querySelectorAll("[data-layer]:checked")].map(e => e.dataset.layer),
      ignore_linetypes: [...dlg.querySelectorAll("[data-linetype]:checked")].map(e => e.dataset.linetype),
      bowtie: $("mBowtie").value || null, spectacle: $("mSpec").value || null, tag_pattern: $("mTag").value,
      line_pattern: $("mLine").value, sheet_ref: $("mRef").value || null,
      reducer: $("mReducer").value || null, broken_crossings: $("mCross").checked, spec_pattern: $("mSpec2").value || null};
    dlg.querySelectorAll("[data-block]").forEach(e => {
      if (e.value === "@ignore") mapping.ignore_blocks.push(e.dataset.block);
      else if (e.value === "@instrument") mapping.instrument_blocks.push(e.dataset.block);
      else if (e.value) mapping.blocks[e.dataset.block] = e.value;
    });
    if ($("mSheet")) mapping.window = scan.sheets[+$("mSheet").value].window;
    // Flow diagrams carry the conditions; the P&IDs among the sheets do not.
    mapping.flow_sheets = scan.sheets.filter(s => /流程图/.test(s.title) && !/仪表/.test(s.title))
      .map(s => s.window);
    if ($("mLegend")) {
      mapping.legend = $("mLegend").value ? scan.sheets[+$("mLegend").value].window : null;
    }
    if (!mapping.pipe_layers.length) {
      $("mErr").textContent = "至少选一个管线图层";
      return;
    }
    $("mGo").disabled = true;
    $("mErr").textContent = "正在重建……";
    const data = await post("/api/cad/run", {mapping});
    if ($("mGo")) $("mGo").disabled = false;
    if (!data) return;
    if (data.error) { $("mErr").textContent = data.error; return; }
    dlg.close();
    underlay = await (await fetch("/api/cad/underlay.svg")).text();
    current = null;
    review = data;
    $("reviewTab").hidden = false;
    switchPane("paneReview");
    selected = null;
    ppmm = null;
    await refresh();
    drawReview();
  };
  if (!dlg.open) dlg.showModal();
}

// A rebuild replaces the drawing, so steps made by hand since the last one go.
async function post(url, body) {
  let res = await fetch(url, {method: "POST", ...J, body: JSON.stringify(body)});
  if (res.status === 409) {
    const {edited} = await res.json();
    if (!confirm(`重建会回到 CAD 文件，图上手工改的 ${edited} 步会丢失。继续吗？`)) return null;
    res = await fetch(url, {method: "POST", ...J, body: JSON.stringify({...body, force: true})});
  }
  return res.json();
}

/* ---------- the list ---------- */

function answerForm(r) {
  const keep = `<button type="button" data-op="keep">看过，不改</button>`;
  switch (r.kind) {
    case "crossing": return `
      <button type="button" data-cross="1">相连</button>
      <button type="button" data-cross="">不相连</button>`;
    case "open_end": return `
      <input type="text" name="value" placeholder="去向，如 去放空总管">
      <button data-op="end">写去向</button>
      <button type="button" data-link>${linking === r.ref ? "点图上另一个线头…" : "和另一个线头相连"}</button>
      ${r.near ? `<button type="button" data-op="join">确实接到旁边符号</button>` : ""}
      <button type="button" data-op="drop">不是管线，删掉</button>`;
    case "stray": return `<button type="button" data-op="drop">确认不要</button>`;
    case "signal_connector": return `
      <button type="button" data-op="drop">是信号线，不画管道</button>
      <button type="button" data-op="keep">是管道，保留</button>`;
    case "no_line": return `
      <input type="text" name="value" placeholder="整条管线号">
      <button data-op="line">填管线号</button>${keep}`;
    case "no_tag": case "ambiguous_tag": return `
      <input type="text" name="value" placeholder="位号">
      <button data-op="tag">填位号</button>${keep}`;
    case "loose_symbol": case "unmapped": case "unconnected": return `
      <select name="value"><option value="">选类型</option>
        ${classOptions(["piping_component"])}</select>
      <button data-op="class">定类型</button>${keep}`;
    case "orphan_tag": return `
      ${r.suggest ? `<select name="class"><option value="">选设备类型</option>
        ${classOptions(["equipment"], r.suggest.class)}</select>
        <button type="button" data-suggest>用候选框</button>` : ""}
      <button type="button" data-box="${esc(r.tag)}">自己框</button>${keep}`;
    case "chambers": return r.nozzles.map(nozzle => `
      <div class="row"><span>接口 ${esc(nozzle.split("@")[1])}</span>
        <select data-line="${esc(nozzle)}"><option value="shell">壳程</option>
          <option value="tube">管程</option></select></div>`).join("") +
      `<button data-op="chambers">分好了</button>`;
    default: return keep;
  }
}

function itemRow(r) {
  const on = keyOf(r) === current;
  const tick = r.bulk ? `<input type="checkbox" data-tick="${esc(keyOf(r))}"
    ${picked_rows.has(keyOf(r)) ? "checked" : ""}> ` : "";
  return `<div class="rv${on ? " on" : ""}" data-key="${esc(keyOf(r))}">
    ${tick}${r.stretch ? `<b>${esc(r.stretch)}</b> ` : ""}${esc(r.detail)} <span class="ref">${esc(r.ref)}</span>
    ${review.scope?.found ? layerBadge(r) : ""}
    ${on ? `<form>${answerForm(r)}</form>` : ""}</div>`;
}

// How far a question is from the equipment the job is for, counted in valves.
function layerBadge(r) {
  if (r.layer === null || r.layer === undefined) return `<span class="layer out">范围外</span>`;
  const ring = r.layer === 0 ? "第一道阀门以内" : `隔 ${r.layer} 道阀门`;
  return `<span class="layer${r.job ? "" : " out"}">${r.job ? ring : `${ring}，这次不需要`}</span>`;
}

function scopePanel() {
  const sc = review.scope;
  const pick = `<div class="tools" id="rvScope">
    <label>检修对象 <select id="rvFocus"><option value="">整张图</option>
      ${review.equipment.map(t => `<option${sc?.tag === t ? " selected" : ""}>${esc(t)}</option>`).join("")}
    </select></label>
    ${sc ? `<label>范围 <select id="rvDepth">
      <option value="0"${sc.depth === 0 ? " selected" : ""}>到第一道阀门</option>
      <option value="1"${sc.depth === 1 ? " selected" : ""}>到第二道阀门（双阀）</option></select></label>` : ""}
    ${sc?.found ? `<label><input type="checkbox" id="rvJobOnly"${jobOnly ? " checked" : ""}>只看这次作业要答的</label>` : ""}
  </div>`;
  if (!sc) return pick;
  if (!sc.found) {
    return pick + `<p class="rv-err">${sc.reason === "unboxed"
      ? `${esc(sc.tag)} 还没框，先框它` : `图上找不到 ${esc(sc.tag)}`}</p>`;
  }
  return pick + `<p class="hint">这次作业要答 ${sc.job} 条（范围内共 ${sc.in_scope} 条，整张图 ${review.items.length} 条）</p>
    ${sc.open ? `<p class="hint">范围里还有 ${sc.open} 处连接没答，答完范围可能变大</p>`
              : `<p class="hint">范围里的连接都答完了</p>`}
    ${sc.leaves_sheet.length ? `<p class="hint">范围出图：${esc(sc.leaves_sheet.join("、"))}</p>` : ""}
    <p class="hint">要答的是：影响连接的问题、能手关的阀门缺的位号，以及介质或出图要靠的管线号（每段一次）。其余名字留着以后答。</p>`;
}

// Several at once, only where that cannot change what connects to what.
function bulkBar(kind, rows) {
  const able = rows.filter(r => r.bulk);
  if (!able.length) {
    return review.kinds[kind]?.group === "link"
      ? `<p class="hint">这类影响连接，要逐条看。键盘：J 下一条，K 上一条。</p>` : "";
  }
  const ticked = able.filter(r => picked_rows.has(keyOf(r))).length;
  const number = kind === "no_line" ? `<input type="text" id="bulkLine" placeholder="整条管线号">
    <button type="button" data-bulk="line">填给选中的</button>` : "";
  const away = kind === "stray"
    ? `<button type="button" data-bulk="drop">选中的不要</button>`
    : `<button type="button" data-bulk="keep">选中的看过</button>`;
  const left = rows.length - able.length;
  return `<div class="tools bulk" data-kind="${kind}">
    <button type="button" data-all="${kind}">全选</button>
    ${kind === "no_line" ? `<button type="button" data-same="1">选同一段</button>` : ""}
    <span class="hint">已选 ${ticked}</span>${number}${away}
    ${left ? `<span class="hint">有 ${left} 条太长，可能是真管线，要逐条看</span>` : ""}</div>`;
}

function bulkAnswers(kind, op, value) {
  // What was ticked, even if the filter hides some of it now: "same stretch" ticks them all.
  return review.items.filter(r => r.kind === kind && r.bulk && picked_rows.has(keyOf(r))).map(r =>
    op === "keep" ? {op, ref: keyOf(r)} : {op, ref: r.ref, value});
}

function step(by) {
  const rows = shown();
  const at = rows.findIndex(r => keyOf(r) === current);
  const next = rows[Math.min(Math.max(at + by, 0), rows.length - 1)];
  if (next) choose(keyOf(next));
}

function givenText(g) {
  const v = g.value;
  if (g.key === "equipment") return `${v.tag || "未命名"}（${v.class}）`;
  if (g.key === "chambers") return `${g.ref}`;
  if (g.key === "ends") return `${g.ref} → ${v.tag}`;
  if (g.key === "links") return g.ref.join(" ＝ ");
  if (g.key === "crossings") return `${g.ref} → ${v ? "相连" : "不相连"}`;
  return v ? `${g.ref} → ${v}` : g.ref;
}

function drawReview() {
  if (!review) return;
  const open = [...document.querySelectorAll("#reviewBody details[open]")]
    .map(d => d.dataset.kind);
  const items = shown();
  $("reviewCount").textContent = review.items.length || "";
  const byKind = {};
  items.forEach(r => (byKind[r.kind] ||= []).push(r));
  const links = items.filter(r => review.kinds[r.kind]?.group === "link").length;
  const group = (name, title) => {
    const kinds = Object.keys(review.kinds).filter(k => review.kinds[k].group === name && byKind[k]);
    return kinds.length ? `<h4>${title}</h4>` + kinds.map(k => {
      const unfolded = open.includes(k) || byKind[k].some(r => keyOf(r) === current);
      return `<details data-kind="${k}"${unfolded ? " open" : ""}>
        <summary>${esc(review.kinds[k].label)}<span class="n">${byKind[k].length}</span></summary>
        ${unfolded ? bulkBar(k, byKind[k]) + byKind[k].map(itemRow).join("") : ""}</details>`;
    }).join("") : "";
  };
  const s = review.stats;
  $("reviewBody").innerHTML = `
    <div class="head"><b>${esc(review.name)}</b>
      <span class="hint">还有 ${items.length} 项，其中 ${links} 项影响连接；已回答 ${review.given.length} 条</span>
      <div class="hint">识别出 符号 ${s.symbols}（按图例 ${s.from_legend}、按蝴蝶结形状 ${s.bowties}、跨图框 ${s.connectors}），管段 ${s.pipes}，T 接 ${s.tees}</div></div>
    ${review.unboxed ? `<p class="rv-err">还有 ${review.unboxed} 台设备没框，这张图还不算读完：
      设备外形会被当成管线，先框设备。</p>` : ""}
    <div class="tools">
      <label><input type="radio" name="cadView" value="over"${cadView === "over" ? " checked" : ""}>叠加</label>
      <label><input type="radio" name="cadView" value="cad"${cadView === "cad" ? " checked" : ""}>CAD 原图</label>
      <label><input type="radio" name="cadView" value="rebuilt"${cadView === "rebuilt" ? " checked" : ""}>重建结果</label>
    </div>
    ${truth ? "" : scopePanel()}
    <div class="tools">
      <button id="rvBox">框选设备</button>
      <button id="rvTruth">${truth ? "回到清单" : "核对标准答案"}</button>
      <a href="${APP_BASE}/api/cad/answers.json">下载校核记录</a>
    </div>
    ${truth ? truthPanel() : ""}
    ${picked ? `<div class="rv on"><b>框出的设备</b><form id="rvEquip">
      <input type="text" name="tag" placeholder="位号" value="${esc(picked.tag || "")}">
      <select name="class"><option value="">选设备类型</option>${classOptions(["equipment"])}</select>
      <button>确定</button><button type="button" id="rvBoxCancel">取消</button></form></div>` : ""}
    ${boxing ? `<p class="hint">在图上拖出设备的范围。Esc 取消。</p>` : ""}
    ${reviewError ? `<div class="rv-err">${esc(reviewError)}</div>` : ""}
    ${review.stale.length ? `<h4>失效的回答（图变了，它们不再指向任何东西）</h4>` + review.stale.map(g =>
      `<div class="rv-given"><span>${esc(GIVEN_LABEL[g.key])} ${esc(g.ref)}</span>
       <button data-withdraw="${esc(JSON.stringify({key: g.key, ref: g.ref}))}">删</button></div>`).join("") : ""}
    ${truth ? "" : group("link", "影响连接，先看这些") || `<p class="hint">影响连接的问题都答完了。</p>`}
    ${truth ? "" : group("name", "只缺名字")}
    ${!truth && review.given.length ? `<details data-kind="given"${open.includes("given") ? " open" : ""}>
      <summary>已回答<span class="n">${review.given.length}</span></summary>
      ${review.given.some(g => g.key === "keep")
        ? `<button type="button" id="rvUnkeep">撤销全部“看过，不改”</button>` : ""}
      ${review.given.map(g => `<div class="rv-given"><span>${esc(GIVEN_LABEL[g.key])}：${esc(givenText(g))}</span>
        <button data-withdraw="${esc(JSON.stringify({key: g.key, ref: g.ref}))}">撤销</button></div>`).join("")}
      </details>` : ""}`;
  reviewDecorate();
}

/* ---------- the sheet under the list ---------- */

function reviewDecorate() {
  const svg = sheetSvg();
  if (!svg || !review) return;
  if (!svg.querySelector("#cadUnderlay") && underlay) {
    svg.insertAdjacentHTML("afterbegin", underlay);
  }
  svg.classList.toggle("cad-on", cadView !== "rebuilt");
  svg.classList.toggle("cad-over", cadView === "over");
  svg.classList.toggle("cad-only", cadView === "cad");
  // A loose end is a question, not a connector: it is marked, not drawn as one.
  const asked = new Set((doc.items || []).filter(i => (i.tag || "").startsWith("待确认-"))
    .map(i => i.id));
  svg.querySelectorAll("g.item").forEach(g =>
    g.classList.toggle("rv-asked", asked.has(g.dataset.item)));
  svg.querySelector("#reviewMarks")?.remove();
  const H = svg.viewBox.baseVal.height;
  if (truth) {
    const dots = truth.status.map(d => `<circle class="t-${d.state}" data-at="${d.at}"
      data-type="${d.type}" data-state="${d.state}" cx="${d.at[0]}" cy="${H - d.at[1]}" r="2.2"/>`)
      .concat(truth.missed.map(m => `<circle class="t-missed" data-at="${m.at}"
        data-type="${m.type}" data-state="missed" cx="${m.at[0]}" cy="${H - m.at[1]}" r="2.2"/>`));
    svg.insertAdjacentHTML("beforeend", `<g id="reviewMarks">${dots.join("")}</g>`);
    showStretch();
    return;
  }
  // Choosing the other end: only ends can be chosen, and a mark of another kind
  // on the same spot must not catch the click.
  const dots = shown().filter(r => r.at && (!linking || r.kind === "open_end")).map(r =>
    `<circle class="${review.kinds[r.kind]?.group || "name"}" data-key="${esc(keyOf(r))}"
      cx="${r.at[0]}" cy="${H - r.at[1]}" r="${keyOf(r) === current ? 2.4 : 1.6}"/>`);
  const now = review.items.find(r => keyOf(r) === current);
  if (now?.at) dots.push(`<circle class="now" cx="${now.at[0]}" cy="${H - now.at[1]}" r="6"/>`);
  if (now?.suggest) {
    const [x0, y0, x1, y1] = now.suggest.box;
    dots.push(`<rect class="suggest" x="${x0}" y="${H - y1}" width="${x1 - x0}" height="${y1 - y0}"/>`);
  }
  svg.insertAdjacentHTML("beforeend", `<g id="reviewMarks">${dots.join("")}</g>`);
}

function goTo(at) {
  const canvas = $("canvas"), svg = sheetSvg();
  if (ppmm === null || ppmm < 4) setZoom(4);
  const H = svg.viewBox.baseVal.height;
  canvas.scrollLeft = 16 + at[0] * ppmm - canvas.clientWidth / 2;
  canvas.scrollTop = 16 + (H - at[1]) * ppmm - canvas.clientHeight / 2;
}

function choose(key) {
  current = key;
  reviewError = "";
  const r = review.items.find(i => keyOf(i) === key);
  switchPane("paneReview");
  drawReview();
  // A suggested box is what is in question, more than where the tag is written.
  const box = r?.suggest?.box;
  const spot = box ? [(box[0] + box[2]) / 2, (box[1] + box[3]) / 2] : r?.at;
  if (spot) goTo(spot);
  document.querySelector(`#reviewBody .rv.on`)?.scrollIntoView({block: "nearest"});
  document.querySelector(`#reviewBody .rv.on input[type=text]`)?.focus();
}

async function send(body) {
  const at = shown().findIndex(r => keyOf(r) === current);
  const data = await post("/api/cad/answer", body);
  if (!data) return;
  if (data.error) {
    reviewError = data.error;
    drawReview();
    return;
  }
  reviewError = "";
  review = data;
  // On to the next one, which now sits where the answered one was.
  const rows = shown();
  const next = current && rows.length ? rows[Math.min(Math.max(at, 0), rows.length - 1)] : null;
  current = next && at >= 0 ? keyOf(next) : null;
  await refresh();
  drawReview();
  const r = review.items.find(i => keyOf(i) === current);
  if (r?.at) goTo(r.at);
}

function answerFrom(form, op) {
  const r = review.items.find(i => keyOf(i) === current);
  const value = form.elements.value?.value?.trim();
  if (op === "keep") return {op, ref: keyOf(r)};
  if (op === "join" || op === "drop") return {op, ref: r.ref};
  if (op === "end") return {op, ref: r.ref, value: {tag: value}};
  if (op === "chambers") {
    const sides = {shell: [], tube: []};
    form.querySelectorAll("[data-line]").forEach(s => sides[s.value].push(s.dataset.line));
    return {op, ref: r.tag, value: sides};
  }
  return {op, ref: r.ref, value};
}

$("reviewBody").addEventListener("click", ev => {
  const t = ev.target;
  if (t.name === "cadView") {
    cadView = t.value;
    reviewDecorate();
    return;
  }
  if (t.dataset.withdraw) return send({withdraw: true, ...JSON.parse(t.dataset.withdraw)});
  if (t.dataset.tick) {
    t.checked ? picked_rows.add(t.dataset.tick) : picked_rows.delete(t.dataset.tick);
    return drawReview();
  }
  if (t.dataset.all) {
    const rows = shown().filter(r => r.kind === t.dataset.all && r.bulk);
    const every = rows.every(r => picked_rows.has(keyOf(r)));
    rows.forEach(r => every ? picked_rows.delete(keyOf(r)) : picked_rows.add(keyOf(r)));
    return drawReview();
  }
  if (t.dataset.same) {
    const here = review.items.find(r => keyOf(r) === current || picked_rows.has(keyOf(r)));
    if (!here?.stretch) {
      reviewError = "先选中一条，再选同一段的";
      return drawReview();
    }
    review.items.filter(r => r.kind === "no_line" && r.stretch === here.stretch)
      .forEach(r => picked_rows.add(keyOf(r)));
    return drawReview();
  }
  if (t.dataset.bulk) {
    const kind = t.closest(".bulk").dataset.kind;
    const value = t.dataset.bulk === "line" ? $("bulkLine").value.trim() : undefined;
    const batch = bulkAnswers(kind, t.dataset.bulk, value);
    if (!batch.length) {
      reviewError = "还没有选";
      return drawReview();
    }
    picked_rows = new Set();
    current = null;
    return send({batch});
  }
  if (t.id === "rvUnkeep") {
    return send({withdraw_many: review.given.filter(g => g.key === "keep")
      .map(g => ({key: g.key, ref: g.ref}))});
  }
  if (t.id === "rvBox") return startBox(null);
  if ("link" in t.dataset) {
    linking = review.items.find(i => keyOf(i) === current).ref;
    return drawReview();
  }
  if ("cross" in t.dataset) {
    const r = review.items.find(i => keyOf(i) === current);
    return send({op: "crossing", ref: r.ref, value: !!t.dataset.cross});
  }
  if (t.id === "rvTruth") return toggleTruth();
  if (t.id === "tDone") return sendTruth({op: "done"});
  if (t.name === "truthTab") {
    truthTab = t.value;
    return drawReview();
  }
  if (t.id === "tMiss") {
    missingFrom = {pick: true};
    return drawReview();
  }
  if (t.dataset.unmiss) return sendTruth({op: "unmissing", at: JSON.parse(t.dataset.unmiss)});
  if ("say" in t.dataset) return sayStretch(t.dataset.say);
  if (t.id === "tBackBtn") {
    ev.preventDefault();
    return $("tBack").click();
  }
  const piece = t.closest("[data-stretch]");
  if (piece && !piece.classList.contains("on")) return chooseStretch(piece.dataset.stretch);
  if (t.id === "rvBoxCancel") { picked = null; return drawReview(); }
  if (t.dataset.box) return startBox(t.dataset.box);
  if ("suggest" in t.dataset) {
    const r = review.items.find(i => keyOf(i) === current);
    return send({op: "equipment", value: {box: r.suggest.box, tag: r.tag,
                                          class: t.closest("form").elements.class.value}});
  }
  if (t.dataset.op && t.type === "button") {
    return send(answerFrom(t.closest("form"), t.dataset.op));
  }
  const row = t.closest(".rv:not(.on)");
  if (row?.dataset.key) choose(row.dataset.key);
});

// Folding a kind open draws its rows; they are not all drawn up front.
$("reviewBody").addEventListener("toggle", ev => {
  const d = ev.target;
  if (d.open && d.dataset.kind && d.dataset.kind !== "given" && !d.querySelector(".rv")) {
    const rows = shown().filter(r => r.kind === d.dataset.kind);
    d.insertAdjacentHTML("beforeend", bulkBar(d.dataset.kind, rows) + rows.map(itemRow).join(""));
  }
}, true);

$("reviewBody").addEventListener("change", async ev => {
  if (ev.target.id === "tAdd") adding = ev.target.value;
  if (ev.target.id === "rvJobOnly") {
    jobOnly = ev.target.checked;
    return drawReview();
  }
  if (ev.target.id === "rvFocus" || ev.target.id === "rvDepth") {
    const data = await post("/api/cad/focus", {tag: $("rvFocus").value,
                                               depth: +($("rvDepth")?.value || 0)});
    if (!data) return;
    if (data.error) {
      reviewError = data.error;
      return drawReview();
    }
    reviewError = "";
    review = data;
    // Start at the nearest question the job needs.
    const first = shown()[0];
    current = null;
    return first && review.scope ? choose(keyOf(first)) : drawReview();
  }
  if (ev.target.id === "tBack") {
    const body = new FormData();
    body.append("file", ev.target.files[0]);
    const data = await (await fetch("/api/cad/package", {method: "POST", body})).json();
    if (data.error) reviewError = data.error;
    else truth = data;
    drawReview();
  }
});

$("reviewBody").addEventListener("submit", ev => {
  ev.preventDefault();
  const form = ev.target;
  if (form.id === "rvEquip") {
    const value = {box: picked.box, class: form.elements.class.value, tag: form.elements.tag.value};
    picked = null;
    return send({op: "equipment", value});
  }
  const op = ev.submitter?.dataset.op || form.querySelector("button:not([type=button])")?.dataset.op;
  if (op) send(answerFrom(form, op));
});

/* ---------- checking the sheet against a person ---------- */

const percent = v => v === null ? "—" : `${Math.round(v * 100)}%`;

function truthPanel() {
  const rows = Object.entries(truth.types).map(([t, r]) => `<tr><td>${esc(truth.types_label[t])}</td>
    <td>${r.right}</td><td>${r.false}</td><td>${r.missed}</td>
    <td>${percent(r.precision)}</td><td>${percent(r.recall)}</td></tr>`).join("");
  const all = truth.total;
  const tabs = `<div class="tools">
    <label><input type="radio" name="truthTab" value="symbols"${truthTab === "symbols" ? " checked" : ""}>符号</label>
    <label><input type="radio" name="truthTab" value="links"${truthTab === "links" ? " checked" : ""}>管线连接</label>
    <a href="${APP_BASE}/api/cad/package">导出给工艺专家</a>
    <label><input type="file" id="tBack" accept=".xlsx" hidden><a href="#" id="tBackBtn">读回核对表</a></label>
  </div>`;
  if (truthTab === "links") return tabs + linksPanel();
  return tabs + `<div id="truthBody">
    <p class="hint">黄点未核对。点一下算对（绿），再点算错（红），再点清除。
      图上空白处点一下，补一个漏掉的（蓝），类型选在这里：</p>
    <select id="tAdd">${Object.entries(truth.types_label).map(([k, v]) =>
      `<option value="${k}"${k === adding ? " selected" : ""}>${esc(v)}</option>`).join("")}</select>
    <table><tr><th></th><th>对</th><th>错</th><th>漏</th><th>精确率</th><th>召回率</th></tr>${rows}
      <tr><td class="big">合计</td><td>${all.right}</td><td>${all.false}</td><td>${all.missed}</td>
      <td class="big">${percent(all.precision)}</td><td class="big">${percent(all.recall)}</td></tr></table>
    ${truth.unchecked ? `<p class="rv-err">还有 ${truth.unchecked} 项没核对，上面的数字还不算数。</p>`
      : truth.done ? `<p class="hint">这张已核对完。</p>`
      : `<button id="tDone">这张核对完了</button>`}
    <p class="hint">这里只数符号，还没有核对管线连接。</p></div>`;
}

function linksPanel() {
  const l = truth.links;
  const row = g => `<div class="rv${g.key === stretch ? " on" : ""}${g.said === "right" ? " good" : ""}${g.said === "wrong" ? " bad" : ""}"
    data-stretch="${esc(g.key)}"><b>${esc(g.no)}</b> ${g.members.map(m =>
      esc(m.tag || truth.types_label[m.type])).join("、")}
    ${g.key === stretch ? `<div class="tools"><button data-say="right">对</button>
      <button data-say="wrong">错</button><button data-say="">清除</button></div>` : ""}</div>`;
  return `<div id="truthBody">
    <p class="hint">一段管线是连续的管子，含 T 接，到阀门、设备等对象为止。点一段，图上标红，看它连的对象对不对。</p>
    <table><tr><th>段数</th><th>对</th><th>错</th><th>未核对</th><th>漏</th><th>精确率</th><th>召回率</th></tr>
      <tr><td>${l.total}</td><td>${l.right}</td><td>${l.wrong}</td><td>${l.unchecked}</td><td>${l.missing}</td>
      <td class="big">${percent(l.precision)}</td><td class="big">${percent(l.recall)}</td></tr></table>
    ${l.unchecked ? `<p class="rv-err">还有 ${l.unchecked} 段没核对，上面的数字还不算数。</p>` : ""}
    <div class="tools"><button id="tMiss">${missingFrom ? "点第二个对象…" : "补一条漏掉的连接"}</button></div>
    ${truth.missing_links.map(m => `<div class="rv-given"><span>漏：${esc(JSON.stringify(m))}</span>
      <button data-unmiss="${esc(JSON.stringify(m))}">删</button></div>`).join("")}
    ${truth.groups.map(row).join("")}</div>`;
}

function showStretch() {
  const svg = sheetSvg();
  if (!svg) return;
  const g = truth?.groups.find(x => x.key === stretch);
  const on = new Set(g ? g.pipes : []);
  svg.querySelectorAll("g.pipeline").forEach(p => p.classList.toggle("rv-now", on.has(p.dataset.pipe)));
}

function chooseStretch(key) {
  stretch = key;
  drawReview();
  showStretch();
  const m = truth.groups.find(x => x.key === key)?.members;
  if (m?.length) goTo([m.reduce((s, q) => s + q.at[0], 0) / m.length,
                       m.reduce((s, q) => s + q.at[1], 0) / m.length]);
}

async function sayStretch(value) {
  const at = truth.groups.findIndex(g => g.key === stretch);
  await sendTruth({op: "group", at: stretch, type: value});
  const next = truth.groups.slice(at + 1).find(g => !g.said);
  if (value && next) chooseStretch(next.key);
}

async function toggleTruth() {
  truth = truth ? null : await (await fetch("/api/cad/truth")).json();
  current = null;
  drawReview();
}

async function sendTruth(body) {
  const res = await fetch("/api/cad/truth", {method: "POST", ...J, body: JSON.stringify(body)});
  const data = await res.json();
  if (!res.ok) {
    reviewError = data.error;
  } else {
    reviewError = "";
    truth = data;
  }
  drawReview();
}

function judge({at, type, state}) {
  const spot = at.split(",").map(Number);
  const next = {unchecked: "right", right: "wrong", false: "clear", missed: "clear"}[state];
  sendTruth({op: next, type, at: spot});
}

/* ---------- drawing round a piece of equipment ---------- */

function startBox(tag) {
  boxing = {tag};
  picked = null;
  $("canvas").classList.add("boxing");
  drawReview();
}

function stopBox() {
  boxing = null;
  $("canvas").classList.remove("boxing");
  document.getElementById("boxRect")?.remove();
}

document.addEventListener("keydown", ev => {
  if (ev.key === "Escape" && boxing) { stopBox(); drawReview(); }
  // Going down the list one at a time is most of the work.
  if (!review || truth || /INPUT|SELECT|TEXTAREA/.test(ev.target.tagName)) return;
  if (!$("paneReview").classList.contains("on")) return;
  if (ev.key === "j") step(1);
  if (ev.key === "k") step(-1);
});

// The editor's own handlers would take this drag for moving something.
$("canvas").addEventListener("mousedown", ev => {
  if (!boxing || ev.button !== 0) return;
  ev.stopPropagation();
  ev.preventDefault();
  const svg = sheetSvg(), H = svg.viewBox.baseVal.height;
  const start = modelPoint(ev);
  svg.insertAdjacentHTML("beforeend", `<rect id="boxRect"/>`);
  const rect = document.getElementById("boxRect");
  const box = p => [Math.min(start.x, p.x), Math.min(start.y, p.y),
                    Math.max(start.x, p.x), Math.max(start.y, p.y)];
  const move = e => {
    const [x0, y0, x1, y1] = box(modelPoint(e));
    rect.setAttribute("x", x0); rect.setAttribute("y", H - y1);
    rect.setAttribute("width", x1 - x0); rect.setAttribute("height", y1 - y0);
  };
  const up = e => {
    window.removeEventListener("mousemove", move, true);
    window.removeEventListener("mouseup", up, true);
    const b = box(modelPoint(e));
    const tag = boxing?.tag;
    stopBox();
    if (b[2] - b[0] > 2 && b[3] - b[1] > 2) picked = {box: b, tag};
    drawReview();
    document.querySelector("#rvEquip select")?.focus();
  };
  window.addEventListener("mousemove", move, true);
  window.addEventListener("mouseup", up, true);
}, true);

$("canvas").addEventListener("click", ev => {
  if (truth) {
    // The sheet is being judged here, so nothing on it is to be selected.
    ev.stopPropagation();
    const dot = ev.target.closest?.("#reviewMarks circle");
    if (truthTab === "links") {
      if (!missingFrom || !dot) return;
      const at = dot.dataset.at.split(",").map(Number);
      if (missingFrom.pick) {
        missingFrom = {at};
        return drawReview();
      }
      const pair = [missingFrom.at, at];
      missingFrom = null;
      return sendTruth({op: "missing", at: pair});
    }
    if (dot) return judge(dot.dataset);
    const p = modelPoint(ev);
    if (p) sendTruth({op: "add", type: adding, at: [+p.x.toFixed(1), +p.y.toFixed(1)]});
    return;
  }
  const key = ev.target.closest?.("#reviewMarks circle")?.dataset.key;
  if (key) {
    ev.stopPropagation();
    if (linking) {
      const other = review.items.find(r => keyOf(r) === key);
      const from = linking;
      linking = null;
      if (other?.kind === "open_end") return send({op: "link", ref: from, value: other.ref});
      reviewError = "要点另一个线头";
      return drawReview();
    }
    choose(key);
  }
}, true);

// A sample or another file replaces the sheet, and the list with it.
const closeReview = () => {
  review = null; current = null; underlay = ""; picked = null;
  $("reviewTab").hidden = true;
  if ($("paneReview").classList.contains("on")) switchPane("paneProps");
};
["loadRef", "loadC01"].forEach(id =>
  $(id).addEventListener("click", closeReview));

// After a reload the server may still hold a sheet under review.
(async () => {
  const data = await (await fetch("/api/cad/review")).json();
  if (!data.open) return;
  review = data;
  underlay = await (await fetch("/api/cad/underlay.svg")).text();
  $("reviewTab").hidden = false;
  drawReview();
})();
