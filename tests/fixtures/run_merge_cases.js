// Runs tests/fixtures/merge_cases.json through web/sync-engine.js mergeJobs and prints the merged rows as JSON.
// Invoked by tests/test_jobauto.py so Python and JS merge rules are checked against the same fixtures.
"use strict";
const path = require("path");
const fs = require("fs");
const Sync = require(path.join(__dirname, "..", "..", "web", "sync-engine.js"));

const cases = JSON.parse(fs.readFileSync(path.join(__dirname, "merge_cases.json"), "utf8"));
const now = Date.now();
const resolve = (v) =>
  v === "NOW" ? now : v === "FUTURE" ? new Date(now + 86400000).toISOString().replace(/\.\d{3}Z$/, "+00:00") : v;
const BASE = {
  platform: "linkedin",
  external_id: "li-1",
  title: "Odoo Developer",
  company: "Acme",
  url: "https://www.linkedin.com/jobs/view/1",
  status: "new",
  updated_at: "2026-11-01T00:00:00+00:00",
  discovered_at: "2026-11-01T00:00:00+00:00",
};

function row(spec) {
  if (!spec) return null;
  const r = Object.assign({}, BASE);
  if (!spec._legacy) for (const c of Sync.TS_COLUMNS) r[c] = 0;
  for (const [k, v] of Object.entries(spec)) if (k !== "_legacy") r[k] = resolve(v);
  return r;
}

const out = cases.map((tc) => {
  const local = row(tc.local);
  const cloud = row(tc.cloud);
  const tombs = (tc.tombstones || []).map((t) => Object.assign({}, t, { deleted_at: resolve(t.deleted_at) }));
  const merged = Sync.mergeJobs(local ? [local] : [], cloud ? [cloud] : [], tombs).jobs;
  return { name: tc.name, row: merged[0] || null };
});
process.stdout.write(JSON.stringify(out));
