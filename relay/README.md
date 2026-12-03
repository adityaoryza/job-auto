# Token relay (keeps the Web Companion signed in)

Without this relay, Google's browser-only sign-in lasts 1 hour, and iOS blocks the silent renewal.
With it, the phone stays signed in until you sign out. An idle session expires after 180 days.
The refresh token lives only in this Worker's KV; the browser holds an opaque session id.

One-time setup (free Cloudflare account):

1. In Google Cloud Console, open the same **Web application** OAuth client the Web Companion uses.
   Copy its **Client secret**. Under *Authorized JavaScript origins*, the Web Companion origin must already be listed.
2. `cd relay && npx wrangler login`
3. `npx wrangler kv namespace create SESSIONS`. Paste the printed id into `wrangler.toml`.
4. In `wrangler.toml`, set `ALLOWED_ORIGIN` (for example `https://<user>.github.io`) and `GOOGLE_CLIENT_ID`.
5. `npx wrangler secret put GOOGLE_CLIENT_SECRET` and paste the secret. Never commit it.
6. `npx wrangler deploy`. Note the `https://jobauto-token-relay.<account>.workers.dev` URL.
7. In GitHub, go to repo **Settings → Secrets → Actions** and add `JOBAUTO_TOKEN_RELAY_URL` with that URL.
   Re-run the "Deploy Web" workflow.
8. On the phone, sign out of the Web Companion once, then sign in again.

When `tokenRelayUrl` is empty, the Web Companion falls back to the 1-hour browser sign-in.
Tests: `node tests/fixtures/run_relay_cases.mjs`.
