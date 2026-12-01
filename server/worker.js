// Servizio di raccolta per livetrade-cod: un Cloudflare Worker con uno spazio KV.
//
// Riceve dal programma (solo da chi ha messo la spunta) il testo aggregato di una sessione e lo
// conserva. Non salva indirizzi IP, orari precisi o altro che identifichi chi invia.
//
// Collegamenti da creare nel Worker (vedi server/README.md):
//   RACCOLTA     spazio KV dove finiscono i contributi
//   ADMIN_TOKEN  segreto: chi lo conosce puo' leggere e cancellare i contributi
//
//   POST /                  invio di un contributo (aperto a tutti, con limiti)
//   GET  /lista?cursor=...  elenco delle chiavi            (serve il token)
//   GET  /c/<chiave>        un contributo                   (serve il token)
//   DELETE /c/<chiave>      cancella un contributo          (serve il token)

const MAX_BYTES = 300 * 1024;      // una sessione lunga sta in poche decine di KB
const MAX_PHRASES = 3000;
const MAX_TEXT = 600;              // caratteri per frase
const PER_HOUR = 20;               // invii all'ora dallo stesso indirizzo
const FIELDS = ["dir", "lang", "source", "text", "via"];

const json = (obj, status = 200) =>
  new Response(JSON.stringify(obj), { status, headers: { "content-type": "application/json; charset=utf-8" } });

const short = (v, n) => (typeof v === "string" ? v.slice(0, n) : "");

/** Tiene solo i campi previsti, con tipi e lunghezze controllati. null se non e' un contributo. */
export function clean(body) {
  if (!body || body.formato !== "contributo-1" || !Array.isArray(body.phrases)) return null;
  if (body.phrases.length === 0 || body.phrases.length > MAX_PHRASES) return null;
  const phrases = [];
  for (const p of body.phrases) {
    if (!p || typeof p.source !== "string" || typeof p.text !== "string") return null;
    if (p.source.length > MAX_TEXT || p.text.length > MAX_TEXT) return null;
    const row = {};
    for (const f of FIELDS) row[f] = short(p[f], MAX_TEXT);
    row.lang = row.lang.slice(0, 8);
    row.count = Number.isInteger(p.count) && p.count > 0 ? Math.min(p.count, 10000) : 1;
    row.conf = typeof p.conf === "number" && p.conf >= 0 && p.conf <= 1 ? p.conf : null;
    phrases.push(row);
  }
  return {
    formato: "contributo-1",
    version: short(body.version, 20),
    target: short(body.target, 8),
    languages: Array.isArray(body.languages) ? body.languages.slice(0, 20).map((l) => short(l, 8)) : [],
    phrases,
  };
}

async function sha256(text) {
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

function sameToken(given, expected) {
  if (!expected || given.length !== expected.length) return false;
  let diff = 0;
  for (let i = 0; i < given.length; i++) diff |= given.charCodeAt(i) ^ expected.charCodeAt(i);
  return diff === 0;
}

const authorized = (request, env) =>
  sameToken((request.headers.get("authorization") || "").replace(/^Bearer\s+/i, ""), env.ADMIN_TOKEN || "");

export default {
  async fetch(request, env) {
    const url = new URL(request.url);

    if (request.method === "POST" && url.pathname === "/") {
      if (Number(request.headers.get("content-length") || 0) > MAX_BYTES) return json({ error: "troppo grande" }, 413);
      const raw = await request.text();
      if (raw.length > MAX_BYTES) return json({ error: "troppo grande" }, 413);

      // Limite di invii: si conta su un'impronta dell'indirizzo che cambia ogni ora e scade da sola.
      const hour = new Date().toISOString().slice(0, 13);
      const ip = request.headers.get("cf-connecting-ip") || "sconosciuto";
      const rateKey = "r/" + (await sha256(ip + "|" + hour + "|" + (env.ADMIN_TOKEN || ""))).slice(0, 32);
      const seen = Number((await env.RACCOLTA.get(rateKey)) || 0);
      if (seen >= PER_HOUR) return json({ error: "troppi invii, riprova piu' tardi" }, 429);

      let body;
      try {
        body = JSON.parse(raw);
      } catch {
        return json({ error: "non e' JSON" }, 400);
      }
      const data = clean(body);
      if (!data) return json({ error: "formato non riconosciuto" }, 400);

      await env.RACCOLTA.put(rateKey, String(seen + 1), { expirationTtl: 3600 });
      data.day = hour.slice(0, 10);   // solo il giorno, non l'ora
      const key = "c/" + data.day + "-" + crypto.randomUUID();
      await env.RACCOLTA.put(key, JSON.stringify(data));
      return json({ ok: true, phrases: data.phrases.length });
    }

    if (url.pathname === "/lista" || url.pathname.startsWith("/c/")) {
      if (!authorized(request, env)) return json({ error: "non autorizzato" }, 401);
      if (request.method === "GET" && url.pathname === "/lista") {
        const page = await env.RACCOLTA.list({ prefix: "c/", cursor: url.searchParams.get("cursor") || undefined });
        return json({ keys: page.keys.map((k) => k.name), cursor: page.list_complete ? null : page.cursor });
      }
      const key = decodeURIComponent(url.pathname.slice(1));
      if (request.method === "GET") {
        const value = await env.RACCOLTA.get(key);
        return value === null ? json({ error: "non trovato" }, 404) : new Response(value, { headers: { "content-type": "application/json; charset=utf-8" } });
      }
      if (request.method === "DELETE") {
        await env.RACCOLTA.delete(key);
        return json({ ok: true });
      }
    }

    if (request.method === "GET" && url.pathname === "/") return json({ servizio: "livetrade-cod raccolta", ok: true });
    return json({ error: "non trovato" }, 404);
  },
};
