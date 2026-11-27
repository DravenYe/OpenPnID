// 界面语言。页面代码和后端一直说中文，这里在显示前把文字换掉：
// 词典 i18n-en.json 里有整句，也有带 {} 的句型；{} 里的内容再查一次词典。
// 新增界面文字时往词典加一条，tests/test_i18n.py 会检查有没有漏。
(function () {
  const STORE = "openpnid-lang";
  const CHINESE = /[一-鿿]/;
  const CJK = /[一-鿿（）：，。；]/;   // 全角标点也要换
  const EDGE = /^([\s·,，。:：;；()（）\[\]]*)([\s\S]*?)([\s·,，。:：;；()（）\[\]]*)$/;
  const MARKS = { "，": ", ", "。": ". ", "：": ": ", "；": "; ", "（": " (", "）": ") ",
                  "、": ", ", "「": "“", "」": "”", "！": "! ", "？": "? " };
  const SKIP = new Set(["SCRIPT", "STYLE", "TEXTAREA", "NOSCRIPT"]);
  const ATTRS = ["title", "placeholder", "aria-label", "label"];

  function stored() {
    try { return localStorage.getItem(STORE); } catch (e) { return null; }
  }
  function remember(lang) {
    try { localStorage.setItem(STORE, lang); } catch (e) { /* 隐私模式下只管这一页 */ }
  }

  const asked = new URLSearchParams(location.search).get("lang");
  if (asked === "en" || asked === "zh") remember(asked);
  let lang = asked === "en" || asked === "zh" ? asked : stored() === "en" ? "en" : "zh";

  let exact = new Map(), patterns = [], memo = new Map();
  const missing = new Set();

  // 词典的键抄自源码，里面的 \n、\\ 还是转义写法
  const fromSource = s => s.replace(/\\n/g, "\n").replace(/\\\\/g, "\\");
  const flat = s => s.replace(/\s+/g, " ").trim();

  function load(dictionary) {
    exact = new Map(); patterns = []; memo = new Map();
    for (const [raw, value] of Object.entries(dictionary)) {
      const key = EDGE.exec(flat(fromSource(raw)))[2];
      const text = fromSource(value);
      if (!key.includes("{}")) { exact.set(key, text); continue; }
      patterns.push({ size: key.replace(/\{\}/g, "").length, parts: key.split("{}"), text });
    }
    patterns.sort((a, b) => b.size - a.size);
  }

  // 句型逐段往后找，每个洞至少一个字。不用正则：长句配多个洞时回溯会把页面卡死。
  function holesIn(parts, text) {
    const last = parts[parts.length - 1];
    if (!text.startsWith(parts[0]) || !text.endsWith(last)) return null;
    const end = text.length - last.length, holes = [];
    let at = parts[0].length;
    for (let i = 1; i < parts.length; i++) {
      const next = i === parts.length - 1 ? end : text.indexOf(parts[i], at + 1);
      if (next < 0 || next <= at || next > end) return null;
      const hole = text.slice(at, next);
      // 「{}」里的洞不跨过 」，否则用顿号连起来的几句话会被当成一句
      if (parts[i - 1].endsWith("「") && hole.includes("」")) return null;
      holes.push(hole);
      at = next + parts[i].length;
    }
    return holes;
  }

  function fill(text, holes) {
    let next = 0;
    return text.replace(/\{(\d*)\}/g, (_, at) => t(holes[at ? at - 1 : next++] ?? ""));
  }

  function phrase(core) {
    const key = flat(core);
    if (exact.has(key)) return exact.get(key);
    for (const p of patterns) {
      const holes = holesIn(p.parts, key);
      if (holes) return fill(p.text, holes);
    }
    return null;
  }

  // 整句查不到时拆开查：先按句，再按冒号，最后按逗号
  function bySentence(core) {
    for (const mark of [/([。；！？\n]|\s+·\s+)/, /(：)/, /([，、])/]) {
      const parts = core.split(mark);
      if (parts.length > 2) return parts.map((p, i) => (i % 2 ? MARKS[p] ?? p : t(p))).join("");
    }
    return null;
  }

  const marks = s => s.replace(/[，。：；（）、「」！？]/g, m => MARKS[m]);
  const tidy = s => s.replace(/ {2,}/g, " ").replace(/\( /g, "(").replace(/ +([,.;:)])/g, "$1");

  function t(text) {
    if (lang !== "en" || !text || !CJK.test(text)) return text;
    if (memo.has(text)) return memo.get(text);
    const [, head, core, tail] = EDGE.exec(text);
    let out = phrase(core);
    if (out === null) out = bySentence(core);
    if (out === null) {
      out = marks(core);
      if (CHINESE.test(core)) missing.add(flat(core));
    }
    out = tidy(marks(head) + out + marks(tail));
    // 词典里部分名称去掉了括号，这时句尾多出来的 ) 不要
    if (out.split(")").length > out.split("(").length) out = out.replace(/\)(\s*)$/, "$1");
    if (!/^\s/.test(text)) out = out.trimStart();
    if (!/\s$/.test(text)) out = out.trimEnd();
    memo.set(text, out);
    return out;
  }

  // 每个节点记下原文，切回中文时放回去，不用刷新页面
  const textOf = new WeakMap(), attrsOf = new WeakMap(), valueOf = new WeakMap();
  let observer = null;

  const fixed = el => !el || SKIP.has(el.tagName) || el.closest("svg, [data-no-i18n]");

  function doText(node) {
    if (fixed(node.parentElement)) return;
    const seen = textOf.get(node);
    if (seen && node.data === seen.shown) return;
    if (!CJK.test(node.data)) return;
    const shown = t(node.data);
    if (shown === node.data) return;
    textOf.set(node, { original: node.data, shown });
    node.data = shown;
  }

  // 输入框里预填的默认值（比如规则带来的判据）。只翻页面用 data-i18n-value 标明的，
  // 因为有的页面保存时会把所有输入框的值读走，图纸里的数据不能被翻成英文存回去。
  // 标明的也只翻词典里有整句的，用户改过的值不碰。
  const FIELDS = new Set(["INPUT", "TEXTAREA"]);
  function doValue(el) {
    if (!el.hasAttribute?.("data-i18n-value") || !FIELDS.has(el.tagName)) return;
    const seen = valueOf.get(el), value = el.value;
    if (seen && value === seen.shown) return;
    if (!value || !CJK.test(value) || !exact.has(EDGE.exec(flat(value))[2])) return;
    const shown = t(value);
    if (shown === value) return;
    valueOf.set(el, { original: value, shown });
    el.value = shown;
  }

  function doAttrs(el) {
    if (fixed(el)) return;
    doValue(el);
    const mine = attrsOf.get(el) || {};
    for (const name of ATTRS) {
      const value = el.getAttribute(name);
      if (!value || !CJK.test(value) || mine[name]?.shown === value) continue;
      const shown = t(value);
      mine[name] = { original: value, shown };
      el.setAttribute(name, shown);
    }
    attrsOf.set(el, mine);
  }

  function walk(root) {
    if (root.nodeType === 3) return doText(root);
    if (root.nodeType !== 1 && root.nodeType !== 9) return;
    if (root.nodeType === 1) doAttrs(root);
    const it = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
    for (let n = it.nextNode(); n; n = it.nextNode()) n.nodeType === 3 ? doText(n) : doAttrs(n);
  }

  function restore(root) {
    const it = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
    for (let n = it.nextNode(); n; n = it.nextNode()) {
      if (n.nodeType === 3) {
        const seen = textOf.get(n);
        if (seen && n.data === seen.shown) n.data = seen.original;
        textOf.delete(n);
      } else {
        const kept = valueOf.get(n);
        if (kept && n.value === kept.shown) n.value = kept.original;
        valueOf.delete(n);
        const mine = attrsOf.get(n) || {};
        for (const name in mine)
          if (n.getAttribute(name) === mine[name].shown) n.setAttribute(name, mine[name].original);
        attrsOf.delete(n);
      }
    }
  }

  function watch() {
    observer = new MutationObserver(list => {
      if (lang !== "en") return;
      for (const m of list) {
        if (m.type === "characterData") doText(m.target);
        else if (m.type === "attributes") doAttrs(m.target);
        else m.addedNodes.forEach(walk);
      }
    });
    observer.observe(document.documentElement, { subtree: true, childList: true,
      characterData: true, attributes: true, attributeFilter: ATTRS });
  }

  for (const name of ["alert", "confirm", "prompt"]) {
    const native = window[name].bind(window);
    window[name] = (message, ...rest) => native(t(String(message ?? "")), ...rest);
  }

  async function dictionary() {
    if (exact.size) return;
    load(await (await fetch("/i18n-en.json")).json());
  }

  function paintToggle() {
    document.querySelectorAll("[data-lang-toggle]").forEach(el => {
      el.textContent = lang === "en" ? "中文" : "English";
      el.title = lang === "en" ? "切换到中文" : "Switch to English";
    });
    document.documentElement.lang = lang === "en" ? "en" : "zh-CN";
    // The user guide exists in both languages: the link opens the one the page speaks.
    document.querySelectorAll("a[data-help]").forEach(a => {
      a.setAttribute("href", lang === "en" ? "/help/en" : "/help");
    });
  }

  async function set(next) {
    if (next === lang) return;
    if (next === "en") await dictionary();
    lang = next;
    remember(lang);
    memo = new Map();
    lang === "en" ? walk(document.documentElement) : restore(document.documentElement);
    paintToggle();
    window.dispatchEvent(new CustomEvent("i18n-change", { detail: lang }));
  }

  window.I18N = { t, set, missing, get lang() { return lang; } };

  document.addEventListener("click", ev => {
    if (ev.target.closest?.("[data-lang-toggle]")) set(lang === "en" ? "zh" : "en");
  });

  // 英文模式先遮住页面，等词典到了再显示，免得闪一下中文
  const ready = lang === "en" ? dictionary() : Promise.resolve();
  if (lang === "en") document.documentElement.style.visibility = "hidden";
  const start = async () => {
    try { await ready; } catch (e) { lang = "zh"; }
    if (lang === "en") walk(document.documentElement);
    paintToggle();
    watch();
    document.documentElement.style.visibility = "";
  };
  document.readyState === "loading"
    ? document.addEventListener("DOMContentLoaded", start) : start();
})();
