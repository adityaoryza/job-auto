// Exercises relay/worker.js with an in-memory KV and a mocked Google token endpoint; prints "OK" or throws.
import worker from "../../relay/worker.js";
import assert from "node:assert/strict";

const kv = new Map();
const env = {
  ALLOWED_ORIGIN: "https://app.example",
  GOOGLE_CLIENT_ID: "cid",
  GOOGLE_CLIENT_SECRET: "secret",
  SESSIONS: {
    get: async (k) => (kv.has(k) ? kv.get(k) : null),
    put: async (k, v) => void kv.set(k, v),
    delete: async (k) => void kv.delete(k),
  },
};
let revoked = 0;
globalThis.fetch = async (url, init) => {
  if (String(url).startsWith("https://oauth2.googleapis.com/revoke")) return void revoked++ || new Response("");
  const p = new URLSearchParams(init.body);
  assert.equal(p.get("client_secret"), "secret");
  if (p.get("grant_type") === "authorization_code") {
    return Response.json(p.get("code") === "good" ? { access_token: "at1", expires_in: 3599, refresh_token: "rt1" } : { error: "invalid_grant" });
  }
  return Response.json(p.get("refresh_token") === "rt1" ? { access_token: "at2", expires_in: 3599 } : { error: "invalid_grant" });
};
const call = async (path, body, origin = "https://app.example") =>
  worker.fetch(new Request("https://relay.example" + path, { method: "POST", headers: { Origin: origin, "Content-Type": "application/json" }, body: JSON.stringify(body) }), env);

assert.equal((await call("/exchange", { code: "good" }, "https://evil.example")).status, 403);
assert.equal((await call("/exchange", { code: "bad" })).status, 401);
const ex = await (await call("/exchange", { code: "good" })).json();
assert.equal(ex.access_token, "at1");
assert.match(ex.sid, /^[A-Za-z0-9_-]{43}$/);
assert.ok(![...kv.keys()].some((k) => k.includes(ex.sid)), "KV key must not contain the raw sid");
assert.ok(![...kv.values()].includes(ex.sid));
const r = await call("/refresh", { sid: ex.sid });
assert.equal(r.headers.get("Access-Control-Allow-Origin"), "https://app.example");
assert.equal((await r.json()).access_token, "at2");
assert.equal((await call("/refresh", { sid: "x".repeat(43) })).status, 401);
assert.equal((await (await call("/logout", { sid: ex.sid })).json()).ok, true);
assert.equal(revoked, 1);
assert.equal((await call("/refresh", { sid: ex.sid })).status, 401);
console.log("OK");
