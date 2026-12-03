/* Job-Auto Companion Sync Engine (100% parity with jobauto/cloud_sync.py)
 * Works both in browser (window.JobAutoSync) and Node.js (module.exports) for unit testing.
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.JobAutoSync = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  const STAGE_RANK = {
    new: 0,
    skipped: 1,
    failed: 1,
    shortlisted: 2,
    applied: 3,
    interview: 4,
    offer: 5,
    rejected: 5,
    archived: 6,
  };

  const GENERIC_COMPANY_BADGES = new Set([
    "",
    "unknown",
    "penuh waktu",
    "full time",
    "full-time",
    "part time",
    "part-time",
    "kontrak",
    "contract",
    "magang",
    "internship",
    "remote",
    "hybrid",
    "onsite",
  ]);

  function utcNowIso() {
    return new Date().toISOString().replace(/\.\d{3}Z$/, "+00:00");
  }

  function normalizeUrl(raw) {
    const s = String(raw || "").trim();
    if (!s) return "";
    try {
      const u = new URL(s);
      const dropPrefixes = ["utm_", "trk", "refId", "trackingId", "eBP", "sol", "origin", "ref"];
      const keep = [];
      for (const [k, v] of u.searchParams.entries()) {
        if (k === "jobauto_sync") {
          keep.push([k, v]);
          continue;
        }
        const low = k.toLowerCase();
        if (dropPrefixes.some((p) => low === p.toLowerCase() || low.startsWith(p.toLowerCase()))) {
          continue;
        }
        keep.push([k, v]);
      }
      u.search = "";
      for (const [k, v] of keep) u.searchParams.append(k, v);
      u.hash = "";
      let out = u.toString();
      if (out.endsWith("/") && u.pathname !== "/") out = out.slice(0, -1);
      return out;
    } catch (_) {
      return s;
    }
  }

  function _cleanCompanyTokens(company) {
    let s = String(company || "").toLowerCase();
    s = s.replace(/\b(pt\.?|cv\.?|tbk\.?|persero|indonesia|inc\.?|ltd\.?|llc|corp\.?|co\.?|group)\b/g, " ");
    return s.replace(/[^a-z0-9]/g, "");
  }

  function roleCompanyFingerprint(title, company) {
    const t = String(title || "").toLowerCase().replace(/[^a-z0-9]/g, "");
    const c = _cleanCompanyTokens(company);
    if (!t || !c) return "";
    return `${c}::${t}`;
  }

  function cloudStagePriority(lbl) {
    const low = String(lbl || "").trim().toLowerCase();
    if (!low || ["applied", "lamaran terkirim", "synced", "archived", "submitted"].includes(low)) {
      return 0;
    }
    if (
      [
        "gmail:",
        "linkedin dm",
        "interview",
        "wawancara",
        "assessment",
        "psikotes",
        "undangan",
        "offer",
        "not selected",
        "belum sesuai",
        "rejected",
        "ditolak",
      ].some((k) => low.includes(k))
    ) {
      return 3;
    }
    if (["chat", "shortlist", "seleksi", "test", "tes"].some((k) => low.includes(k))) {
      return 2;
    }
    return 1;
  }

  function pickBestAppliedAt(localTs, cloudTs) {
    const a = String(localTs || "").trim();
    const b = String(cloudTs || "").trim();
    if (!a) return b;
    if (!b) return a;
    const aMid = a.includes("T00:00:00");
    const bMid = b.includes("T00:00:00");
    if (aMid && !bMid) return a;
    if (bMid && !aMid) return b;
    return a < b ? a : b;
  }

  function jobKey(j) {
    const plat = String(j.platform || "").toLowerCase().trim();
    const ext = String(j.external_id || "").trim();
    const url = normalizeUrl(j.url || "");
    return `${plat}|${ext || url}`;
  }

  // ---------------- Sync v2: HLC clock, per-field-group LWW, tombstones, prefs ----------------

  const TS_GROUPS = {
    status_ts: ["status", "portal_stage"],
    notes_ts: ["notes"],
    interview_ts: ["interview_at", "interview_link", "hr_name"],
    intel_ts: ["intel_json"],
  };
  const TS_COLUMNS = Object.keys(TS_GROUPS);
  const TOMBSTONE_TTL_MS = 60 * 86400 * 1000;
  const EVENT_MAX_AGE_DAYS = 365;
  const EVENT_MAX_COUNT = 5000;

  let hlcLast = 0;
  function hlcNow() {
    hlcLast = Math.max(Date.now(), hlcLast + 1);
    return hlcLast;
  }
  function hlcObserve(ts) {
    const v = Number(ts || 0);
    if (Number.isFinite(v) && v > hlcLast) hlcLast = v;
  }

  function isoToMs(raw) {
    const s = String(raw || "").trim();
    if (!s) return 0;
    const t = Date.parse(/[zZ]|[+-]\d\d:\d\d$/.test(s) ? s : s + "Z");
    return Number.isFinite(t) ? t : 0;
  }

  /** Apply a user edit to a job and tick the clock of every field group it changes. */
  function touchJob(job, patch) {
    for (const [col, fields] of Object.entries(TS_GROUPS)) {
      if (fields.some((f) => f in patch && String(patch[f] ?? "") !== String(job[f] ?? ""))) {
        job[col] = Math.max(hlcNow(), Number(job[col] || 0) + 1);
      }
    }
    Object.assign(job, patch);
    job.updated_at = utcNowIso();
    return job;
  }

  function jobSyncKey(r) {
    const plat = String(r.platform || "").toLowerCase().trim();
    const ext = String(r.external_id || "").trim() || normalizeUrl(r.url || "");
    return `${plat}|${ext}`;
  }

  function jobTouchedMs(r) {
    return Math.max(isoToMs(r.updated_at), isoToMs(r.discovered_at), ...TS_COLUMNS.map((c) => Number(r[c] || 0)));
  }

  function tombIndex(tombs, kind) {
    const m = new Map();
    for (const t of tombs || []) if (t && t.kind === kind) m.set(String(t.key), Number(t.deleted_at || 0));
    return m;
  }

  function mergeTombstones(...lists) {
    const cutoff = Date.now() - TOMBSTONE_TTL_MS;
    const best = new Map();
    for (const lst of lists) {
      for (const t of Array.isArray(lst) ? lst : []) {
        if (!t || !t.kind || !t.key) continue;
        const at = Number(t.deleted_at || 0);
        if (at < cutoff) continue;
        const k = `${t.kind}\u0000${t.key}`;
        if (!best.has(k) || at > best.get(k).deleted_at) {
          const e = { kind: String(t.kind), key: String(t.key), deleted_at: at, device: String(t.device || "") };
          // Scoped delete (e.g. reset search queue): receivers only drop rows whose status is listed
          if (Array.isArray(t.statuses)) e.statuses = Array.from(new Set(t.statuses.map(String))).sort();
          best.set(k, e);
        }
      }
    }
    return Array.from(best.values()).sort((a, b) => (a.kind + a.key < b.kind + b.key ? -1 : 1));
  }

  function mergePrefs(local, cloud) {
    const out = {};
    for (const src of [local, cloud]) {
      if (!src || typeof src !== "object") continue;
      for (const [k, e] of Object.entries(src)) {
        if (!e || typeof e !== "object") continue;
        const cur = out[k];
        const at = Number(e.at || 0);
        const dev = String(e.dev || "");
        if (!cur || at > cur.at || (at === cur.at && dev > cur.dev)) out[k] = { v: e.v ?? null, at, dev };
      }
    }
    return out;
  }

  function groupWinner(loc, c, col) {
    if (!(col in c)) return null;
    const tl = Number(loc[col] || 0);
    const tc = Number(c[col] || 0);
    if (tc === tl) return null;
    hlcObserve(tc);
    return tc > tl ? c : loc;
  }

  /** Winning value of every mergeable field (1:1 mirror of cloud_sync.merge_job_fields). */
  function mergeJobFields(loc, c) {
    const lUpd = String(loc.updated_at || "");
    const cUpd = String(c.updated_at || "");
    const newerC = cUpd > lUpd;
    const w = {};

    let src = groupWinner(loc, c, "status_ts");
    if (src) {
      w.status = String(src.status || "new");
      w.portal_stage = String(src.portal_stage || "");
    } else {
      const lSt = String(loc.status || "new");
      const cSt = String(c.status || "new");
      const lRank = STAGE_RANK[lSt] ?? 1;
      const cRank = STAGE_RANK[cSt] ?? 1;
      w.status = cRank > lRank ? cSt : lRank > cRank ? lSt : newerC ? cSt : lSt;
      const lStg = String(loc.portal_stage || "");
      const cStg = String(c.portal_stage || "");
      const lp = cloudStagePriority(lStg);
      const cp = cloudStagePriority(cStg);
      w.portal_stage = cp > lp ? cStg : lp > cp ? lStg : newerC && cStg ? cStg : lStg || cStg;
    }

    src = groupWinner(loc, c, "notes_ts");
    const lNotes = String(loc.notes || "");
    const cNotes = String(c.notes || "");
    if (src) w.notes = String(src.notes || "");
    else w.notes = cNotes.length > lNotes.length || (newerC && cNotes) ? cNotes : lNotes;

    src = groupWinner(loc, c, "interview_ts");
    for (const f of ["interview_at", "interview_link", "hr_name"]) {
      const lv = String(loc[f] || "");
      const cv = String(c[f] || "");
      if (src) w[f] = String(src[f] || "");
      else if (f === "hr_name") w[f] = lv || cv;
      else w[f] = newerC && cv ? cv : lv || cv;
    }

    const lInt = String(loc.intel_json || "");
    const cInt = String(c.intel_json || "");
    if (!lInt || !cInt) w.intel_json = lInt || cInt;
    else {
      src = groupWinner(loc, c, "intel_ts");
      w.intel_json = src ? String(src.intel_json || "") : cInt.length > lInt.length ? cInt : lInt;
    }

    w.applied_at = pickBestAppliedAt(loc.applied_at, c.applied_at);
    const lDesc = String(loc.description || "");
    const cDesc = String(c.description || "");
    w.description = cDesc.length > lDesc.length ? cDesc : lDesc;
    w.salary = String(loc.salary || "") || String(c.salary || "");
    w.work_mode = String(loc.work_mode || "") || String(c.work_mode || "");
    w.cv_used = String(loc.cv_used || "") || String(c.cv_used || "");
    const lComp = String(loc.company || "");
    const company = String(c.company || "").trim();
    if (GENERIC_COMPANY_BADGES.has(lComp.trim().toLowerCase()) && !GENERIC_COMPANY_BADGES.has(company.toLowerCase())) {
      w.company = company;
    } else if (newerC && company && !GENERIC_COMPANY_BADGES.has(company.toLowerCase()) && lComp !== company) {
      w.company = company;
    } else {
      w.company = lComp || company;
    }

    for (const [col, fields] of Object.entries(TS_GROUPS)) {
      let ts = Math.max(Number(loc[col] || 0), Number(c[col] || 0));
      if (fields.some((f) => w[f] !== String(loc[f] || "")) && ts === Number(loc[col] || 0)) ts += 1;
      w[col] = ts;
    }
    w.updated_at = (cUpd > lUpd ? cUpd : lUpd) || utcNowIso();
    return w;
  }

  /**
   * Smart-merge cloudJobs into localJobs using the exact same rules as jobauto/cloud_sync.py.
   * Tombstoned jobs (deleted on any device after their last edit) are dropped from both sides.
   * Returns { jobs, stats: { inserted, updated, keptLocal, deleted } }.
   */
  function mergeJobs(localJobs, cloudJobs, tombstones) {
    const tomb = new Map();
    for (const t of mergeTombstones(tombstones)) if (t.kind === "job") tomb.set(t.key, t);
    const isDead = (r) => {
      const t = tomb.get(jobSyncKey(r));
      if (!t || t.deleted_at < jobTouchedMs(r)) return false;
      return !Array.isArray(t.statuses) || t.statuses.includes(String(r.status || "new"));
    };
    const all = (localJobs || []).map((j) => Object.assign({}, j));
    const result = all.filter((j) => !isDead(j));
    const stats = { inserted: 0, updated: 0, keptLocal: 0, deleted: all.length - result.length };
    if (!Array.isArray(cloudJobs) || cloudJobs.length === 0) {
      return { jobs: result, stats };
    }

    const byExt = new Map();
    const byUrl = new Map();
    const byFp = new Map();

    const indexRow = (r) => {
      const plat = String(r.platform || "").toLowerCase();
      const ext = String(r.external_id || "");
      const u = normalizeUrl(r.url || "");
      const fp = roleCompanyFingerprint(r.title || "", r.company || "");
      if (plat && ext) byExt.set(`${plat}|${ext}`, r);
      if (u) byUrl.set(u, r);
      if (plat && fp) byFp.set(`${plat}|${fp}`, r);
    };

    for (const r of result) indexRow(r);
    const now = utcNowIso();

    for (const c of cloudJobs) {
      const plat = String(c.platform || "").toLowerCase().trim();
      const title = String(c.title || "").trim();
      const company = String(c.company || "").trim();
      const url = normalizeUrl(c.url || "");
      const ext = String(c.external_id || "").trim() || url;
      if (!plat || !title || !url) continue;
      if (isDead(c)) continue;

      const fp = roleCompanyFingerprint(title, company);
      const loc =
        byExt.get(`${plat}|${ext}`) ||
        byUrl.get(url) ||
        (fp ? byFp.get(`${plat}|${fp}`) : null);

      if (!loc) {
        const cUpdMs = isoToMs(c.updated_at);
        const newRow = {
          platform: plat,
          external_id: ext,
          title,
          company,
          location: String(c.location || ""),
          url,
          easy_apply: c.easy_apply ? 1 : 0,
          score: Number(c.score || 0),
          match_reason: String(c.match_reason || ""),
          status: String(c.status || "new"),
          notes: String(c.notes || ""),
          discovered_at: String(c.discovered_at || now),
          updated_at: String(c.updated_at || now),
          cv_used: String(c.cv_used || ""),
          applied_at: String(c.applied_at || ""),
          salary: String(c.salary || ""),
          work_mode: String(c.work_mode || ""),
          description: String(c.description || "").slice(0, 4000),
          interview_at: String(c.interview_at || ""),
          interview_link: String(c.interview_link || ""),
          hr_name: String(c.hr_name || ""),
          portal_stage: String(c.portal_stage || ""),
          last_synced_at: String(c.last_synced_at || ""),
          intel_json: String(c.intel_json || ""),
        };
        for (const col of TS_COLUMNS) newRow[col] = col in c ? Number(c[col] || 0) : cUpdMs;
        result.push(newRow);
        indexRow(newRow);
        stats.inserted += 1;
        continue;
      }

      const w = mergeJobFields(loc, c);
      // Upgrade synthetic JobStreet URL if cloud has real URL
      const lUrl = String(loc.url || "");
      w.url = lUrl.includes("?jobauto_sync=") && url && !url.includes("?jobauto_sync=") ? url : lUrl || url;
      const changedKeys = Object.keys(w).filter(
        (k) => k !== "updated_at" && w[k] !== (TS_COLUMNS.includes(k) ? Number(loc[k] || 0) : String(loc[k] || ""))
      );
      if (changedKeys.length) {
        Object.assign(loc, w);
        if (changedKeys.some((k) => !TS_COLUMNS.includes(k))) stats.updated += 1;
        else stats.keptLocal += 1;
      } else {
        stats.keptLocal += 1;
      }
    }

    return { jobs: result, stats };
  }

  function eventSignature(ev) {
    return [
      String(ev.platform || "").toLowerCase(),
      String(ev.company || "").toLowerCase(),
      String(ev.title || "").toLowerCase(),
      String(ev.old_status || ""),
      String(ev.new_status || ""),
      String(ev.new_stage || ""),
      String(ev.created_at || "").slice(0, 16),
    ].join("|");
  }

  /** Union by uuid (legacy events without one fall back to the minute signature); seen is sticky. */
  function mergeStatusEvents(localEvents, cloudEvents, tombstones) {
    const tomb = tombIndex(tombstones, "event");
    const out = [];
    const byUuid = new Map();
    const seenSig = new Set();
    for (const ev of [...(localEvents || []), ...(cloudEvents || [])]) {
      if (!ev || typeof ev !== "object") continue;
      const uid = String(ev.uuid || "");
      if (uid && tomb.has(uid)) continue;
      if (uid && byUuid.has(uid)) {
        if (ev.seen) byUuid.get(uid).seen = 1;
        continue;
      }
      const sig = eventSignature(ev);
      if (seenSig.has(sig)) continue;
      seenSig.add(sig);
      const copy = Object.assign({}, ev);
      if (uid) byUuid.set(uid, copy);
      out.push(copy);
    }
    const cutoff = new Date(Date.now() - EVENT_MAX_AGE_DAYS * 86400000).toISOString().slice(0, 19);
    out.sort((a, b) => String(b.created_at || "").localeCompare(String(a.created_at || "")));
    return out.filter((e) => !e.created_at || String(e.created_at) >= cutoff).slice(0, EVENT_MAX_COUNT);
  }

  function normalizeCompanyKey(company) {
    let s = String(company || "").toLowerCase();
    s = s.replace(/\b(pt\.?|cv\.?|tbk\.?|persero|indonesia|inc\.?|ltd\.?|llc|corp\.?|co\.?|group)\b/g, " ");
    const k = s.replace(/[^a-z0-9]/g, "");
    return k || String(company || "").toLowerCase().replace(/[^a-z0-9]/g, "");
  }

  function mergeCompanyReviews(localMap, cloudMap, tombstones) {
    const tomb = tombIndex(tombstones, "review");
    const isDead = (k, r) => tomb.has(k) && tomb.get(k) >= isoToMs(r && r.checked_at);
    const out = Object.assign({}, localMap && typeof localMap === "object" ? localMap : {});
    for (const k of Object.keys(out)) if (isDead(k, out[k])) delete out[k];
    if (!cloudMap || typeof cloudMap !== "object") return out;
    for (const [k, c] of Object.entries(cloudMap)) {
      if (!c || typeof c !== "object") continue;
      const key = String(k || c.company_key || "").toLowerCase();
      if (!key || isDead(key, c)) continue;
      const loc = out[key];
      const cTs = String(c.checked_at || "");
      const lTs = String((loc && loc.checked_at) || "");
      if (!loc || (c.has_external && !loc.has_external) || cTs > lTs) {
        out[key] = Object.assign({}, c);
      }
    }
    return out;
  }

  function mergeMobileRequests(localReq, cloudReq) {
    const a = localReq && typeof localReq === "object" ? localReq : {};
    const b = cloudReq && typeof cloudReq === "object" ? cloudReq : {};
    const fulA = String(a.last_fulfilled_at || "");
    const fulB = String(b.last_fulfilled_at || "");
    const lastFulfilledAt = fulA >= fulB ? fulA : fulB;
    const lastFulfilledSummary =
      fulA >= fulB
        ? String(a.last_fulfilled_summary || b.last_fulfilled_summary || "")
        : String(b.last_fulfilled_summary || a.last_fulfilled_summary || "");
    const reqA = String(a.requested_at || "");
    const reqB = String(b.requested_at || "");
    const reqAt = reqA >= reqB ? reqA : reqB;

    // Anti-loop guard: if Desktop already fulfilled at or after requested_at, do not resurrect old flags
    if (lastFulfilledAt && (!reqAt || lastFulfilledAt >= reqAt)) {
      return {
        intel_urls: [],
        company_names: [],
        request_sync: false,
        request_search: false,
        search_query: "",
        requested_at: reqAt,
        last_fulfilled_at: lastFulfilledAt,
        last_fulfilled_summary: lastFulfilledSummary,
      };
    }

    const aActive = Boolean(reqA && (!lastFulfilledAt || reqA > lastFulfilledAt));
    const bActive = Boolean(reqB && (!lastFulfilledAt || reqB > lastFulfilledAt));
    const urlSet = new Set();
    const rawUrls = [...(aActive ? a.intel_urls || [] : []), ...(bActive ? b.intel_urls || [] : [])];
    for (const u of rawUrls) {
      const nu = normalizeUrl(u);
      if (nu) urlSet.add(nu);
    }
    const cSeen = new Set();
    const cNames = [];
    const rawC = [...(aActive ? a.company_names || [] : []), ...(bActive ? b.company_names || [] : [])];
    for (const rc of rawC) {
      const sc = String(rc || "").trim();
      if (sc && !cSeen.has(sc.toLowerCase())) {
        cSeen.add(sc.toLowerCase());
        cNames.push(sc);
      }
    }
    return {
      intel_urls: Array.from(urlSet).slice(0, 50),
      company_names: cNames.slice(0, 25),
      request_sync: Boolean((aActive && a.request_sync) || (bActive && b.request_sync)),
      request_search: Boolean((aActive && a.request_search) || (bActive && b.request_search)),
      search_query: String((aActive && a.search_query) || (bActive && b.search_query) || "").trim(),
      requested_at: reqAt,
      last_fulfilled_at: lastFulfilledAt,
      last_fulfilled_summary: lastFulfilledSummary,
    };
  }

  function parseIntel(intelJson) {
    if (!intelJson) return null;
    try {
      const obj = typeof intelJson === "string" ? JSON.parse(intelJson) : intelJson;
      if (!obj || typeof obj !== "object") return null;
      const postedDays = Number(obj.posted_days ?? -1);
      const signals = Array.isArray(obj.signals) ? obj.signals : [];
      const hasGhostSig = signals.some((s) => /ghost|stale|45d|60d|old/i.test(String(s)));
      const ghostRisk = Boolean(obj.ghost_risk || hasGhostSig || (postedDays >= 45 && postedDays < 9999));
      return Object.assign({}, obj, { ghostRisk, postedDays });
    } catch (_) {
      return null;
    }
  }

  async function parseSnapshotZip(JSZipLib, zipBytes) {
    const zf = await JSZipLib.loadAsync(zipBytes);
    let manifest = {};
    let profile = {};
    let jobs = [];
    let events = [];
    let reachouts = [];
    let companyReviews = {};
    let mobileRequests = { intel_urls: [], company_names: [], request_sync: false, request_search: false, search_query: "", requested_at: "", last_fulfilled_at: "", last_fulfilled_summary: "" };
    let jobsPath = "data/jobs_jobs_snapshot.json";
    let eventsPath = "data/jobs_events_snapshot.json";
    let reviewsPath = "data/jobs_company_reviews.json";
    let profileName = "Default";

    if (zf.file("manifest.json")) {
      try {
        manifest = JSON.parse(await zf.file("manifest.json").async("string"));
      } catch (_) {}
    }

    const profFiles = Object.keys(zf.files).filter(
      (k) => k === "profile.json" || (k.startsWith("profiles/") && k.endsWith(".json"))
    );
    if (profFiles.length > 0) {
      try {
        profile = JSON.parse(await zf.file(profFiles[0]).async("string"));
        profileName =
          (profile.candidate && profile.candidate.full_name) ||
          profile.profile_name ||
          manifest.profile_id ||
          "Default";
      } catch (_) {}
    }

    const jobFiles = Object.keys(zf.files).filter(
      (k) => k.startsWith("data/") && k.endsWith("_jobs_snapshot.json")
    );
    if (jobFiles.length > 0) {
      jobsPath = jobFiles[0];
      try {
        const parsed = JSON.parse(await zf.file(jobsPath).async("string"));
        if (Array.isArray(parsed)) jobs = parsed;
      } catch (_) {}
    }

    const evFiles = Object.keys(zf.files).filter(
      (k) => k.startsWith("data/") && k.endsWith("_events_snapshot.json")
    );
    if (evFiles.length > 0) {
      eventsPath = evFiles[0];
      try {
        const parsed = JSON.parse(await zf.file(eventsPath).async("string"));
        if (Array.isArray(parsed)) events = parsed;
      } catch (_) {}
    } else if (jobsPath) {
      eventsPath = jobsPath.replace("_jobs_snapshot.json", "_events_snapshot.json");
    }

    const roFiles = Object.keys(zf.files).filter(
      (k) => k.startsWith("data/") && k.endsWith("_reachouts.json")
    );
    if (roFiles.length > 0) {
      try {
        const parsed = JSON.parse(await zf.file(roFiles[0]).async("string"));
        if (Array.isArray(parsed)) reachouts = parsed;
      } catch (_) {}
    }

    const crFiles = Object.keys(zf.files).filter(
      (k) => k.startsWith("data/") && k.endsWith("_company_reviews.json")
    );
    if (crFiles.length > 0) {
      reviewsPath = crFiles[0];
      try {
        const parsed = JSON.parse(await zf.file(reviewsPath).async("string"));
        if (parsed && typeof parsed === "object") companyReviews = parsed;
      } catch (_) {}
    } else if (jobsPath) {
      reviewsPath = jobsPath.replace("_jobs_snapshot.json", "_company_reviews.json");
    }

    if (zf.file("data/mobile_requests.json")) {
      try {
        const parsed = JSON.parse(await zf.file("data/mobile_requests.json").async("string"));
        mobileRequests = mergeMobileRequests(parsed, {});
      } catch (_) {}
    }

    let tombstones = [];
    let prefs = {};
    try {
      if (zf.file("data/tombstones.json")) tombstones = mergeTombstones(JSON.parse(await zf.file("data/tombstones.json").async("string")));
    } catch (_) {}
    try {
      if (zf.file("data/prefs.json")) prefs = mergePrefs(JSON.parse(await zf.file("data/prefs.json").async("string")), {});
    } catch (_) {}
    for (const t of tombstones) hlcObserve(t.deleted_at);
    for (const e of Object.values(prefs)) hlcObserve(e.at);

    return {
      manifest,
      profile,
      profileName,
      profileId: String(manifest.profile_id || "default"),
      jobs,
      jobsPath,
      events,
      eventsPath,
      reviewsPath,
      companyReviews,
      reachouts,
      mobileRequests,
      tombstones,
      prefs,
    };
  }

  async function repackSnapshotZip(JSZipLib, originalZipBytes, state) {
    const zf = originalZipBytes ? await JSZipLib.loadAsync(originalZipBytes) : new JSZipLib();
    const jobsPath = state.jobsPath || "data/jobs_jobs_snapshot.json";
    const eventsPath = state.eventsPath || jobsPath.replace("_jobs_snapshot.json", "_events_snapshot.json");

    // Strip internal UI flags before writing clean Desktop-compatible JSON
    const cleanJobs = (state.jobs || []).map((j) => {
      const copy = Object.assign({}, j);
      delete copy._mobile_edited;
      return copy;
    });

    zf.file(jobsPath, JSON.stringify(cleanJobs));
    if (Array.isArray(state.events) && state.events.length > 0) {
      zf.file(eventsPath, JSON.stringify(state.events));
    }
    const reviewsPath = state.reviewsPath || jobsPath.replace("_jobs_snapshot.json", "_company_reviews.json");
    if (state.companyReviews && Object.keys(state.companyReviews).length > 0) {
      zf.file(reviewsPath, JSON.stringify(state.companyReviews));
    }
    const mReq = mergeMobileRequests(state.mobileRequests, {});
    if (mReq.intel_urls.length > 0 || mReq.company_names.length > 0 || mReq.request_sync || mReq.request_search || mReq.last_fulfilled_at) {
      zf.file("data/mobile_requests.json", JSON.stringify(mReq, null, 2));
    } else if (zf.file("data/mobile_requests.json")) {
      zf.remove("data/mobile_requests.json");
    }
    // Every other entry (profile, resumes, reach-outs, unknown future files) passes through untouched.
    const tombs = mergeTombstones(state.tombstones);
    if (tombs.length) zf.file("data/tombstones.json", JSON.stringify(tombs));
    if (state.prefs && Object.keys(state.prefs).length) zf.file("data/prefs.json", JSON.stringify(state.prefs));

    const dbStem = jobsPath.replace(/^data\//, "").replace(/_jobs_snapshot\.json$/, "");
    const manifest = Object.assign({}, state.manifest || {}, {
      format_version: 1,
      sync_version: 2,
      profile_id: state.profileId || (state.manifest && state.manifest.profile_id) || "default",
      device: "JobAuto-Mobile-Web",
      device_id: state.deviceId || "",
      device_name: state.deviceName || "JobAuto-Mobile-Web",
      hlc: hlcNow(),
      synced_at: utcNowIso(),
      total_jobs: cleanJobs.length,
      job_counts: Object.assign({}, (state.manifest && state.manifest.job_counts) || {}, {
        [`${dbStem}.db`]: cleanJobs.length,
      }),
    });
    zf.file("manifest.json", JSON.stringify(manifest, null, 2));

    const bytes = await zf.generateAsync({
      type: "uint8array",
      compression: "DEFLATE",
      compressionOptions: { level: 6 },
    });
    return { bytes, manifest };
  }

  // Canonical hiring round from a raw portal/email stage label ("Gmail: Undangan Psikotes Online" -> "Psikotes").
  // Display-only: portal_stage keeps the raw text. Most specific rounds first; "" when no round is named.
  const INTERVIEW_ROUNDS = [
    ["Medical check", /\b(mcu|medical\s+check(?:[\s-]?up)?|cek\s+kesehatan|tes\s+kesehatan)\b/],
    ["Final interview", /\b(final\s+(?:interview|round|stage)|interview\s+final|wawancara\s+akhir|interview\s+(?:with\s+)?(?:direksi|director|ceo|cto|board)|wawancara\s+direksi)\b/],
    ["Psikotes", /\b(psikotes|psikologi|psycho(?:logical|metric)\w*|tes\s+kepribadian|personality\s+test)\b/],
    ["Technical test", /\b(technical\s+(?:test|assessment|challenge)|tes\s+teknis|coding\s+(?:test|challenge|assessment)|take[\s-]?home|live\s+coding|hackerrank|codility|skill\s+test|tes\s+keahlian|case\s+study|studi\s+kasus)\b/],
    ["Technical interview", /\b(technical\s+interview|interview\s+teknis|wawancara\s+teknis|tech(?:nical)?\s+round)\b/],
    ["User interview", /\b(user\s+interview|interview\s+(?:with\s+)?user|wawancara\s+user|hiring\s+manager|interview\s+(?:with\s+)?(?:the\s+)?(?:team|manager|lead)|panel\s+interview)\b/],
    ["HR interview", /\b(hr\s+interview|interview\s+(?:with\s+)?hr|wawancara\s+hr|recruiter\s+(?:call|screen\w*)|screening\s+call|phone\s+screen\w*|initial\s+interview|first\s+interview|interview\s+awal)\b/],
    ["Assessment", /\b(assessment|online\s+test|tes\s+online|aptitude|tes\s+potensi|tpa|logic\s+test|tes\s+logika)\b/],
    ["Interview", /\b(interview\w*|wawancara)\b/],
  ];
  function interviewRound(label) {
    const low = String(label || "").toLowerCase();
    if (!low) return "";
    for (const [name, re] of INTERVIEW_ROUNDS) if (re.test(low)) return name;
    return "";
  }

  return {
    STAGE_RANK,
    INTERVIEW_ROUNDS,
    interviewRound,
    utcNowIso,
    normalizeUrl,
    normalizeCompanyKey,
    roleCompanyFingerprint,
    cloudStagePriority,
    pickBestAppliedAt,
    jobKey,
    jobSyncKey,
    TS_COLUMNS,
    hlcNow,
    hlcObserve,
    isoToMs,
    touchJob,
    mergeJobFields,
    mergeTombstones,
    mergePrefs,
    mergeJobs,
    mergeStatusEvents,
    mergeCompanyReviews,
    mergeMobileRequests,
    parseIntel,
    parseSnapshotZip,
    repackSnapshotZip,
  };
});
