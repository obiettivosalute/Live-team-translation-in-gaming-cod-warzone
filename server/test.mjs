// Prova locale del Worker con uno spazio KV finto:  node server/test.mjs
import assert from "node:assert/strict";
import worker, { clean } from "./worker.js";

class FakeKV {
  constructor() { this.m = new Map(); }
  async get(k) { return this.m.has(k) ? this.m.get(k) : null; }
  async put(k, v) { this.m.set(k, v); }
  async delete(k) { this.m.delete(k); }
  async list({ prefix }) { return { keys: [...this.m.keys()].filter((k) => k.startsWith(prefix)).map((name) => ({ name })), list_complete: true }; }
}
const env = { RACCOLTA: new FakeKV(), ADMIN_TOKEN: "segreto-di-prova" };
const call = (method, path, body, headers = {}) =>
  worker.fetch(new Request("https://raccolta.example" + path, { method, body: body === undefined ? undefined : typeof body === "string" ? body : JSON.stringify(body), headers: { "cf-connecting-ip": "203.0.113.7", ...headers } }), env);
const auth = { authorization: "Bearer segreto-di-prova" };
const good = { formato: "contributo-1", version: "0.3.0", target: "it", languages: ["en", "it"], extra: "da scartare",
  phrases: [{ dir: "ascolto", lang: "en", source: "Res me", text: "Rianimami", via: "frasario", count: 2, conf: 0.85, ip: "1.2.3.4" }] };

let r = await call("POST", "/", good);
assert.equal(r.status, 200); assert.deepEqual(await r.json(), { ok: true, phrases: 1 });

for (const bad of [{}, { formato: "altro", phrases: [] }, { formato: "contributo-1", phrases: [] }, { formato: "contributo-1", phrases: [{ source: 1, text: "x" }] },
  { formato: "contributo-1", phrases: [{ source: "x".repeat(601), text: "y" }] }])
  assert.equal((await call("POST", "/", bad)).status, 400);
assert.equal((await call("POST", "/", "{non json")).status, 400);
assert.equal((await call("POST", "/", "x".repeat(301 * 1024))).status, 413);

assert.equal((await call("GET", "/lista")).status, 401);
assert.equal((await call("GET", "/lista", undefined, { authorization: "Bearer sbagliato" })).status, 401);
const { keys } = await (await call("GET", "/lista", undefined, auth)).json();
assert.equal(keys.length, 1);
assert.equal((await call("GET", "/" + keys[0])).status, 401);
const saved = await (await call("GET", "/" + keys[0], undefined, auth)).json();
assert.deepEqual(Object.keys(saved).sort(), ["day", "formato", "languages", "phrases", "target", "version"]);
assert.deepEqual(Object.keys(saved.phrases[0]).sort(), ["conf", "count", "dir", "lang", "source", "text", "via"]);
assert.match(saved.day, /^\d{4}-\d{2}-\d{2}$/);
assert.ok(!JSON.stringify([...env.RACCOLTA.m]).includes("203.0.113.7"), "l'indirizzo IP non deve essere salvato");

for (let i = 0; i < 19; i++) assert.equal((await call("POST", "/", good)).status, 200);
assert.equal((await call("POST", "/", good)).status, 429);                                   // ventunesimo invio nell'ora
assert.equal((await call("POST", "/", good, { "cf-connecting-ip": "198.51.100.9" })).status, 200);   // un altro indirizzo passa

assert.equal((await call("DELETE", "/" + keys[0], undefined, auth)).status, 200);
assert.equal((await call("GET", "/" + keys[0], undefined, auth)).status, 404);
assert.equal(clean(null), null);
console.log("server: tutte le prove passate");
