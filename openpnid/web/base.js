// 页面在哪个前缀下：单独启动在根上，挂进套件后在 /m/<模块>/ 下。
// 页面里写死的 "/api/..." 靠这里补上前缀；套件页面里嵌着时隐藏模块自己的语言键，
// 语言由外壳统一切换。
(function () {
  const m = /^\/m\/[^/]+/.exec(location.pathname);
  const base = m ? m[0] : "";
  window.APP_BASE = base;
  window.APP_EMBEDDED = window.self !== window.top;
  if (base) {
    const native = window.fetch.bind(window);
    window.fetch = (url, ...rest) => native(
      typeof url === "string" && url.startsWith("/api/") ? base + url : url, ...rest);
  }
  if (window.APP_EMBEDDED) {
    // 外壳顶栏已经有品牌、使用说明和语言键，模块里不再重复
    const css = document.createElement("style");
    css.textContent = "[data-lang-toggle], #menubar .brand, a[href='/help'] {display:none !important}" +
                      "[data-suite-only]{display:revert !important}";
    document.head.appendChild(css);
  }
  // 只在套件里才有意义的按钮：单独启动时藏起来
  const only = document.createElement("style");
  only.textContent = "[data-suite-only]{display:none}";
  document.head.appendChild(only);
  // 把建模页里当前的图送进隔离模块。建模页的按钮和外壳的总览都走这里。
  // 返回 {ok, cancelled?, error?}；失败会自己弹出原因。
  window.suiteStem = no => String(no || "drawing").trim().replace(/[^\w\u4e00-\u9fff]+/g, "_");
  window.sendDrawingToIsolation = async () => {
    const state = await (await fetch("/m/isolation/api/state")).json();
    const edited = (state.plan?.isolation_points || []).some(p => p.origin === "manual");
    if (edited && !confirm("隔离模块里已经有手工编辑的隔离点，换成这张图会丢掉它们。继续？"))
      return { ok: false, cancelled: true };
    const drawing = await (await fetch("/m/modeler/api/drawing")).json();
    const stem = window.suiteStem(drawing.drawing_no);
    const body = new FormData();
    // 文件名主干要和 SVG 一致，隔离模块靠它认配套的底图
    body.append("file", new File([await (await fetch("/m/modeler/api/export.xml")).blob()], `${stem}-OpenPnID.xml`));
    body.append("svg", new File([await (await fetch("/m/modeler/api/export.svg")).blob()], `${stem}-OpenPnID.svg`));
    body.append("mode", "replace");
    const r = await (await fetch("/m/isolation/api/drawing", { method: "POST", body })).json();
    if (!r.ok) alert(`这张图还不能用于隔离计算：\n\n${r.error}`);
    return r;
  };
  // 让外壳切到另一个模块。单独启动时没有外壳，什么也不做并返回 false。
  // focus 是到了以后要定位的对象 {id, tag}，由对方模块自己去找。
  window.openModule = (id, reload = false, focus = null) => {
    if (!window.APP_EMBEDDED) return false;
    window.parent.postMessage({ type: "open-module", id, reload, focus }, location.origin);
    return true;
  };
})();
