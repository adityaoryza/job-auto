// Web companion round-trip: parse a Desktop snapshot ZIP, apply a web edit + pref, repack, write it back.
// Usage: node repack_roundtrip.js <in.zip> <out.zip>
"use strict";
const path = require("path");
const fs = require("fs");
const JSZip = require(path.join(__dirname, "..", "..", "web", "vendor", "jszip.min.js"));
const Sync = require(path.join(__dirname, "..", "..", "web", "sync-engine.js"));

(async () => {
  const parsed = await Sync.parseSnapshotZip(JSZip, fs.readFileSync(process.argv[2]));
  const state = Object.assign({}, parsed, { deviceId: "web-test", deviceName: "JobAuto Web" });
  state.jobs = Sync.mergeJobs(parsed.jobs, [], parsed.tombstones).jobs;
  const job = state.jobs.find((j) => j.external_id === "li-2");
  Sync.touchJob(job, { notes: "edited on phone" });
  state.prefs = Sync.mergePrefs(parsed.prefs, { "web.tracker_mode": { v: "list", at: Sync.hlcNow(), dev: "web-test" } });
  const { bytes } = await Sync.repackSnapshotZip(JSZip, fs.readFileSync(process.argv[2]), state);
  fs.writeFileSync(process.argv[3], bytes);
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
