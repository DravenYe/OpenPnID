// Runs the real translator outside a browser and checks the sentences it builds.
import assert from "node:assert/strict";
import fs from "node:fs";

const quiet = () => {};
Object.assign(globalThis, {
  window: globalThis, alert: quiet, confirm: quiet, prompt: quiet,
  location: { search: "?lang=en" },
  localStorage: { getItem: () => "en", setItem: quiet },
  document: { readyState: "loading", addEventListener: quiet, documentElement: { style: {} },
              querySelectorAll: () => [] },
});
globalThis.fetch = async () => ({ json: async () =>
  JSON.parse(fs.readFileSync("openpnid/web/i18n-en.json", "utf8")) });
(0, eval)(fs.readFileSync("openpnid/web/i18n.js", "utf8"));
await new Promise(done => setTimeout(done, 50));   // the dictionary loads on start

const t = I18N.t;
assert.equal(t("还有 3 项，其中 2 项影响连接；已回答 5 条"), "3 left, 2 affect connections; 5 answered");
assert.equal(t("这头离 V-1 只有 2，可能是没画到"), "This end is 2 from V-1, perhaps a drawing slip");
assert.equal(t("移动 P-101"), "Move P-101");
assert.equal(t("用户的方案名字"), "用户的方案名字");
assert.equal(t("直通阀（通用）"), "Straightway Valve");
assert.equal(t("移动运输"), "Mobile transport");
assert.equal(t("不是管线，删掉：open@289,319"), "Not a pipe, remove: open@289,319");
assert.equal(t("P-101A（CentrifugalPump）"), "P-101A (CentrifugalPump)");
const repeated = Array(3).fill("能量释放确认「泄压排净」缺少必填项「排放/放空点位号」——切断了不等于没有能量").join("、");
assert.equal(t(repeated).match(/lacks required item/g).length, 3);
const started = Date.now();
t(Array(400).fill("这是一句词典里没有的话，").join(""));
assert.ok(Date.now() - started < 1000);
