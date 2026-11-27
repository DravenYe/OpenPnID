// Translate a JSON list of interface strings (stdin) with the real translator,
// as the page would show them in English; prints the JSON list of results.
// Used by tests/test_manual.py to hold the English guide to the English page.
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
await new Promise(done => setTimeout(done, 50));
const input = JSON.parse(fs.readFileSync(0, "utf8"));
process.stdout.write(JSON.stringify(input.map(s => I18N.t(s))));
