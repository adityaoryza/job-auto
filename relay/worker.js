// Job-Auto token relay (Cloudflare Worker).
//
// Why: the Web Companion runs entirely in the browser, and Google's browser-only token flow gives a
// 1-hour access token with no refresh token. iOS blocks the hidden re-auth, so the phone gets signed
// out. This relay does the Authorization Code exchange with the OAuth client secret, keeps the
// refresh token server-side in KV, and hands the browser only an opaque session id that can mint
// fresh 1-hour access tokens. The refresh token never reaches the browser.
//
// Routes (POST, JSON):
//   /exchange {code}  -> {sid, access_token, expires_in}   (GIS initCodeClient popup code, redirect "postmessage")
//   /refresh  {sid}   -> {access_token, expires_in}
//   /logout   {sid}   -> {ok}                               (deletes the session and revokes the grant)
//
// Bindings (wrangler.toml / dashboard): KV namespace SESSIONS; vars ALLOWED_ORIGIN, GOOGLE_CLIENT_ID;
// secret GOOGLE_CLIENT_SECRET.

const TOKEN_URL = "https://oauth2.googleapis.com/token";
const REVOKE_URL = "https://oauth2.googleapis.com/revoke";
const SESSION_TTL_SEC = 180 * 24 * 3600; // idle sessions expire after 180 days; each refresh extends it

export default {
  async fetch(request, env) {
    const origin = request.headers.get("Origin") || "";
    const allowed = String(env.ALLOWED_ORIGIN || "").split(",").map((s) => s.trim()).filter(Boolean);
    const cors = {
      "Access-Control-Allow-Origin": allowed.includes(origin) ? origin : allowed[0] || "null",
      "Access-Control-Allow-Methods": "POST, OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type",
      "Access-Control-Max-Age": "86400",
      Vary: "Origin",
    };
    const reply = (obj, status = 200) =>
      new Response(JSON.stringify(obj), { status, headers: { ...cors, "Content-Type": "application/json", "Cache-Control": "no-store" } });

    if (request.method === "OPTIONS") return new Response(null, { status: 204, headers: cors });
    if (request.method !== "POST") return reply({ error: "method_not_allowed" }, 405);
    if (!allowed.includes(origin)) return reply({ error: "origin_not_allowed" }, 403);

    let body;
    try {
      body = await request.json();
    } catch (_) {
      return reply({ error: "bad_json" }, 400);
    }
    const path = new URL(request.url).pathname;

    if (path === "/exchange") {
      const code = String(body.code || "");
      if (!code || code.length > 2048) return reply({ error: "missing_code" }, 400);
      const tok = await googleToken(env, { grant_type: "authorization_code", code, redirect_uri: "postmessage" });
      if (!tok.access_token) return reply({ error: tok.error || "exchange_failed" }, 401);
      if (!tok.refresh_token) {
        // Google only returns a refresh token on first consent: the web app must retry with prompt=consent.
        return reply({ access_token: tok.access_token, expires_in: tok.expires_in, error: "no_refresh_token" });
      }
      const sid = randomId();
      await env.SESSIONS.put(await keyFor(sid), tok.refresh_token, { expirationTtl: SESSION_TTL_SEC });
      return reply({ sid, access_token: tok.access_token, expires_in: tok.expires_in });
    }

    if (path === "/refresh" || path === "/logout") {
      const sid = String(body.sid || "");
      if (!/^[A-Za-z0-9_-]{43}$/.test(sid)) return reply({ error: "bad_session" }, 400);
      const key = await keyFor(sid);
      const refresh = await env.SESSIONS.get(key);
      if (!refresh) return reply({ error: "session_expired" }, 401);
      if (path === "/logout") {
        await env.SESSIONS.delete(key);
        await fetch(`${REVOKE_URL}?token=${encodeURIComponent(refresh)}`, { method: "POST" }).catch(() => {});
        return reply({ ok: true });
      }
      const tok = await googleToken(env, { grant_type: "refresh_token", refresh_token: refresh });
      if (!tok.access_token) {
        if (tok.error === "invalid_grant") await env.SESSIONS.delete(key); // revoked or expired at Google
        return reply({ error: tok.error || "refresh_failed" }, 401);
      }
      await env.SESSIONS.put(key, refresh, { expirationTtl: SESSION_TTL_SEC });
      return reply({ access_token: tok.access_token, expires_in: tok.expires_in });
    }

    return reply({ error: "not_found" }, 404);
  },
};

async function googleToken(env, params) {
  const res = await fetch(TOKEN_URL, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({ client_id: env.GOOGLE_CLIENT_ID, client_secret: env.GOOGLE_CLIENT_SECRET, ...params }),
  });
  try {
    return await res.json();
  } catch (_) {
    return { error: `http_${res.status}` };
  }
}

function randomId() {
  const b = crypto.getRandomValues(new Uint8Array(32));
  return btoa(String.fromCharCode(...b)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

// KV keys are a hash of the session id, so a KV listing alone can't be replayed as sessions.
async function keyFor(sid) {
  const h = new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(sid)));
  return "s:" + Array.from(h, (x) => x.toString(16).padStart(2, "0")).join("");
}
