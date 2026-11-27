// 图上点选的交互回归测试：真实 index.html + 真实后端产出的 state/svg，在 jsdom 里点。
// 由 tests/test_ui.py 调起并传入 fixture 目录；没装 node/jsdom 时那边会自动跳过。
//   用法: node interaction.test.js <fixture 目录>
const fs = require("fs");
const path = require("path");
const { JSDOM } = require("jsdom");

const FIX = process.argv[2];
if (!FIX) { console.error("缺少 fixture 目录参数"); process.exit(2); }
const INDEX = path.resolve(__dirname, "../../web/index.html");

const state = fs.readFileSync(path.join(FIX, "state.json"), "utf8");
const svg = fs.readFileSync(path.join(FIX, "drawing.svg"), "utf8");
const fx = JSON.parse(fs.readFileSync(path.join(FIX, "fixture.json"), "utf8"));
const html = fs.readFileSync(INDEX, "utf8");

const calls = [];
const stateObj = JSON.parse(state);

// 真后端加点后 /api/state 会带上新点，mock 也要照做，否则前端那条
// “点已不存在就清除选中”的保护会把刚加的点判成已删除。
function makeFetch() {
  return (url, opts = {}) => {
    if (url === "/api/state")
      return Promise.resolve({ json: () => Promise.resolve(JSON.parse(JSON.stringify(stateObj))) });
    if (url === "/api/svg")
      return Promise.resolve({ text: () => Promise.resolve(svg) });
    const body = opts.body ? JSON.parse(opts.body) : null;
    calls.push({ url, method: opts.method, body });
    if (url === "/api/point" && opts.method === "POST") {
      const pts = stateObj.plan.isolation_points;
      const p = JSON.parse(JSON.stringify(pts[0]));
      p.point_id = "SV-02";
      p.seq = pts.length + 1;
      p.method = body.method;
      p.ref = { ...p.ref, node_uuid: body.node_uuid ?? null, edge_runtime: body.edge ?? null };
      pts.push(p);
    }
    return Promise.resolve({ json: () => Promise.resolve({ ok: true, point_id: "SV-02" }) });
  };
}

let CONFIRM = true;          // 下一次 confirm() 的答案
const dom = new JSDOM(html, {
  runScripts: "dangerously",
  pretendToBeVisual: true,
  beforeParse(win) {
    win.fetch = makeFetch();
    if (!win.CSS) win.CSS = {};
    win.CSS.escape = (s) => String(s).replace(/[^a-zA-Z0-9_-]/g, (c) => "\\" + c);
    win.Element.prototype.scrollIntoView = function () {};
    win.confirm = () => CONFIRM;
    win.alert = () => {};
    win.prompt = () => "测试方案";
  },
});
const w = dom.window;

const tick = () => new Promise((r) => setTimeout(r, 30));
const $ = (sel) => w.document.querySelector(sel);
const hitNode = (uuid) => $(`#canvas circle.eip-hit[data-uuid="${uuid}"]`);
const hitEdge = (edge) => $(`#canvas line.eip-hit[data-edge="${edge}"]`);
const click = (el) => el.dispatchEvent(new w.MouseEvent("click", { bubbles: true }));
const esc = () =>
  w.document.dispatchEvent(new w.KeyboardEvent("keydown", { key: "Escape", bubbles: true }));

let failures = 0;
function check(name, cond, extra = "") {
  if (cond) console.log(`  ok   ${name}`);
  else { console.log(`  FAIL ${name} ${extra}`); failures++; }
}

(async () => {
  await tick(); await tick();

  console.log("[渲染]");
  check("SVG 已注入画布", !!$("#canvas svg"));
  check("热区已生成", w.document.querySelectorAll("#canvas .eip-hit").length > 30);
  check("已有隔离点在图上有标记", !!$('#canvas .eip-mark[data-point-id="SV-01"]'));
  check("右栏卡片带 point-id", !!$('#right .pt[data-point-id="SV-01"]'));
  check("图上点号与清单一致（不是 1/2/3）",
        /SV-01/.test($('#canvas .eip-mark[data-point-id="SV-01"]').textContent));
  check("提示条显示未选中态", /点图纸上的/.test($("#pickbar").textContent));

  console.log("\n[点空闲对象 = 新加点]");
  calls.length = 0;
  click(hitNode(fx.free));
  await tick();
  const add = calls[0];
  check("发出 POST /api/point", add && add.url === "/api/point" && add.method === "POST",
        JSON.stringify(calls));
  check("用规则集推导的默认措施（不是硬编码）", add && add.body.method === fx.default_node,
        add && add.body.method);
  check("带上点中的对象 uuid", add && add.body.node_uuid === fx.free);
  check("加完自动选中新点", $("#pickbar").textContent.includes("SV-02"));

  console.log("\n[已选中时点另一个对象 = 改位置，不是再加一个]");
  calls.length = 0;
  click(hitNode(fx.occupied));
  await tick();
  const mv = calls[0];
  check("发出 PATCH 而非 POST", mv && mv.method === "PATCH", JSON.stringify(calls));
  check("PATCH 到被选中的点", mv && mv.url.endsWith("/SV-02"));
  check("带上新位置", mv && mv.body.node_uuid === fx.occupied);

  console.log("\n[Esc 取消后点已有点的位置 = 选中它，不重复加点]");
  esc();
  await tick();
  check("Esc 已取消选中", /点图纸上的/.test($("#pickbar").textContent));
  calls.length = 0;
  click(hitNode(fx.occupied));
  await tick();
  check("没有发出任何请求", calls.length === 0, JSON.stringify(calls));
  check("改为选中该处已有的点", $("#pickbar").textContent.includes("SV-01"));
  check("图上标记高亮", $('#canvas .eip-mark[data-point-id="SV-01"]').classList.contains("sel"));
  check("右栏卡片高亮", $('#right .pt[data-point-id="SV-01"]').classList.contains("sel"));

  console.log("\n[措施与位置类型不匹配要拦住]");
  calls.length = 0;
  click(hitEdge(fx.edge));            // 选中的是阀门类措施，却去点管段
  await tick();
  check("不发请求", calls.length === 0, JSON.stringify(calls));
  check("提示该措施要落在图上对象", /图上对象/.test($("#status").textContent),
        $("#status").textContent);

  console.log("\n[未选中时点管段 = 加盲板类措施]");
  esc();
  await tick();
  calls.length = 0;
  click(hitEdge(fx.edge));
  await tick();
  const blind = calls[0];
  check("发出 POST", blind && blind.method === "POST", JSON.stringify(calls));
  check("用管段默认措施", blind && blind.body.method === fx.default_edge,
        blind && blind.body.method);
  check("带上管段两端", blind && Array.isArray(blind.body.edge) && blind.body.edge.length === 2);

  console.log("\n[信息架构：编辑区在主位，提示默认折叠]");
  esc();
  await tick();
  check("状态条给出阻断摘要", /阻断|无阻断项/.test($("#statusbar").textContent));
  check("状态条给出边界覆盖", /已切断/.test($("#statusbar").textContent));
  check("隔离点编辑区独立成区", !!$("#editor .pt[data-point-id]"));
  check("有阻断项时校验详情默认展开", $('#panels [data-key="issues"]').open);
  check("已知盲区默认折叠", !$('#panels [data-key="gaps"]').open);
  check("能量源边界默认折叠", !$('#panels [data-key="boundaries"]').open);

  console.log("\n[填字段不重建编辑区：光标不该被弹走]");
  const field = $('#editor .pt[data-point-id="SV-01"] input[data-field-key="valve_tag"]');
  check("找到必填字段输入框", !!field);
  field.focus();
  field.value = "V-101";
  calls.length = 0;
  field.dispatchEvent(new w.Event("change", { bubbles: true }));
  await tick();
  const same = $('#editor .pt[data-point-id="SV-01"] input[data-field-key="valve_tag"]');
  check("输入框还是同一个 DOM 节点（编辑区没被重建）", same === field);
  check("焦点仍在该输入框", w.document.activeElement === field);
  check("已输入的值还在", field.value === "V-101");
  check("必填红框已消除", !field.classList.contains("miss"));
  check("发出的是 method_detail 的 PATCH",
        calls[0] && calls[0].method === "PATCH" && "method_detail" in calls[0].body,
        JSON.stringify(calls[0]));

  console.log("\n[会毁掉方案的操作要先确认]");
  CONFIRM = false;
  calls.length = 0;
  const scopeSel = $("#scopeSel");
  scopeSel.value = fx.other_scope;
  scopeSel.dispatchEvent(new w.Event("change", { bubbles: true }));
  await tick();
  check("取消换范围时不发请求", calls.length === 0, JSON.stringify(calls));
  check("下拉还原（回到“添加设备”占位）", scopeSel.value === "", scopeSel.value);
  check("已选范围 chip 未变",
        $("#scopeChips").textContent.includes(fx.scope_current),
        $("#scopeChips").textContent.trim());

  calls.length = 0;
  $('#editor .pt[data-point-id="SV-01"] button.danger').dispatchEvent(
    new w.MouseEvent("click", { bubbles: true }));
  await tick();
  check("取消删除时不发请求", calls.length === 0, JSON.stringify(calls));

  CONFIRM = true;
  calls.length = 0;
  scopeSel.value = fx.other_scope;
  scopeSel.dispatchEvent(new w.Event("change", { bubbles: true }));
  await tick();
  check("确认后才真的改范围",
        calls[0] && calls[0].url === "/api/scope", JSON.stringify(calls));
  // 检修范围是多台设备：添加是追加，不是替换掉原来那台
  check("新设备被追加到范围里",
        calls[0] && calls[0].body.tags.includes(fx.other_scope)
        && calls[0].body.tags.includes(fx.scope_current),
        JSON.stringify(calls[0] && calls[0].body));

  console.log(failures ? `\n${failures} 项失败` : "\n全部通过");
  process.exit(failures ? 1 : 0);
})();
