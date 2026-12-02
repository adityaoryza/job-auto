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

  /**
   * Smart-merge cloudJobs into localJobs using the exact same rules as jobauto/cloud_sync.py.
   * Returns { jobs, stats: { inserted, updated, keptLocal } }.
   */
  function mergeJobs(localJobs, cloudJobs) {
    const result = (localJobs || []).map((j) => Object.assign({}, j));
    const stats = { inserted: 0, updated: 0, keptLocal: 0 };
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

      const fp = roleCompanyFingerprint(title, company);
      const loc =
        byExt.get(`${plat}|${ext}`) ||
        byUrl.get(url) ||
        (fp ? byFp.get(`${plat}|${fp}`) : null);

      if (!loc) {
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
        result.push(newRow);
        indexRow(newRow);
        stats.inserted += 1;
        continue;
      }

      const lSt = String(loc.status || "new");
      const cSt = String(c.status || "new");
      const lRank = STAGE_RANK[lSt] ?? 1;
      const cRank = STAGE_RANK[cSt] ?? 1;
      const lUpd = String(loc.updated_at || "");
      const cUpd = String(c.updated_at || "");

      let winSt;
      if (cRank > lRank) winSt = cSt;
      else if (lRank > cRank) winSt = lSt;
      else winSt = cUpd > lUpd ? cSt : lSt;

      // Allow explicit manual demotion if one side was edited MORE recently by the user on mobile/desktop
      // ONLY when the newer timestamp is strictly newer AND status changed on an active job
      if (cUpd > lUpd && c._mobile_edited) {
        winSt = cSt;
      } else if (lUpd > cUpd && loc._mobile_edited) {
        winSt = lSt;
      }

      const winApplied = pickBestAppliedAt(loc.applied_at, c.applied_at);
      const lNotes = String(loc.notes || "");
      const cNotes = String(c.notes || "");
      const winNotes =
        cUpd > lUpd && cNotes !== lNotes
          ? cNotes
          : cNotes.length > lNotes.length
          ? cNotes
          : lNotes;

      const lDesc = String(loc.description || "");
      const cDesc = String(c.description || "");
      const winDesc = cDesc.length > lDesc.length ? cDesc : lDesc;
      const winSal = String(loc.salary || "") || String(c.salary || "");
      const winMode = String(loc.work_mode || "") || String(c.work_mode || "");
      const winIvAt =
        cUpd > lUpd && c.interview_at
          ? String(c.interview_at)
          : String(loc.interview_at || "") || String(c.interview_at || "");
      const winIvLink =
        cUpd > lUpd && c.interview_link
          ? String(c.interview_link)
          : String(loc.interview_link || "") || String(c.interview_link || "");
      const winHr =
        cUpd > lUpd && c.hr_name
          ? String(c.hr_name)
          : String(loc.hr_name || "") || String(c.hr_name || "");
      const winCv = String(loc.cv_used || "") || String(c.cv_used || "");

      const lStg = String(loc.portal_stage || "");
      const cStg = String(c.portal_stage || "");
      const lpStg = cloudStagePriority(lStg);
      const cpStg = cloudStagePriority(cStg);
      let winStage;
      if (cpStg > lpStg) winStage = cStg;
      else if (lpStg > cpStg) winStage = lStg;
      else winStage = cUpd > lUpd && cStg ? cStg : lStg || cStg;

      const lComp = String(loc.company || "");
      let winComp;
      if (
        GENERIC_COMPANY_BADGES.has(lComp.trim().toLowerCase()) &&
        !GENERIC_COMPANY_BADGES.has(company.trim().toLowerCase())
      ) {
        winComp = company;
      } else if (
        cUpd > lUpd &&
        company &&
        !GENERIC_COMPANY_BADGES.has(company.trim().toLowerCase()) &&
        lComp !== company
      ) {
        winComp = company;
      } else {
        winComp = lComp || company;
      }

      // Upgrade synthetic JobStreet URL if cloud has real URL
      const lUrl = String(loc.url || "");
      const winUrl =
        lUrl.includes("?jobauto_sync=") && url && !url.includes("?jobauto_sync=")
          ? url
          : lUrl || url;

      const lIntel = String(loc.intel_json || "");
      const cIntel = String(c.intel_json || "");
      const winIntel = cIntel.length > lIntel.length ? cIntel : lIntel;
      const winUpd = (cUpd > lUpd ? cUpd : lUpd) || now;

      const changed =
        winSt !== lSt ||
        winComp !== lComp ||
        winUrl !== lUrl ||
        winApplied !== String(loc.applied_at || "") ||
        winNotes !== lNotes ||
        winDesc !== lDesc ||
        winSal !== String(loc.salary || "") ||
        winMode !== String(loc.work_mode || "") ||
        winIvAt !== String(loc.interview_at || "") ||
        winIvLink !== String(loc.interview_link || "") ||
        winHr !== String(loc.hr_name || "") ||
        winCv !== String(loc.cv_used || "") ||
        winStage !== lStg ||
        winIntel !== lIntel;

      if (changed) {
        loc.status = winSt;
        loc.company = winComp;
        loc.url = winUrl;
        loc.applied_at = winApplied;
        loc.notes = winNotes;
        loc.description = winDesc.slice(0, 4000);
        loc.salary = winSal;
        loc.work_mode = winMode;
        loc.interview_at = winIvAt;
        loc.interview_link = winIvLink;
        loc.hr_name = winHr;
        loc.cv_used = winCv;
        loc.portal_stage = winStage;
        loc.intel_json = winIntel;
        loc.updated_at = winUpd;
        stats.updated += 1;
      } else {
        stats.keptLocal += 1;
      }
    }

    return { jobs: result, stats };
  }

  function mergeStatusEvents(localEvents, cloudEvents) {
    const out = [];
    const seen = new Set();
    const all = [...(localEvents || []), ...(cloudEvents || [])];
    for (const ev of all) {
      if (!ev || typeof ev !== "object") continue;
      const sig = [
        String(ev.platform || "").toLowerCase(),
        String(ev.company || "").toLowerCase(),
        String(ev.title || "").toLowerCase(),
        String(ev.old_status || ""),
        String(ev.new_status || ""),
        String(ev.new_stage || ""),
        String(ev.created_at || "").slice(0, 16),
      ].join("|");
      if (seen.has(sig)) continue;
      seen.add(sig);
      out.push(Object.assign({}, ev));
    }
    out.sort((a, b) => String(b.created_at || "").localeCompare(String(a.created_at || "")));
    return out.slice(0, 200);
  }

  function normalizeCompanyKey(company) {
    let s = String(company || "").toLowerCase();
    s = s.replace(/\b(pt\.?|cv\.?|tbk\.?|persero|indonesia|inc\.?|ltd\.?|llc|corp\.?|co\.?|group)\b/g, " ");
    const k = s.replace(/[^a-z0-9]/g, "");
    return k || String(company || "").toLowerCase().replace(/[^a-z0-9]/g, "");
  }

  function mergeCompanyReviews(localMap, cloudMap) {
    const out = Object.assign({}, localMap && typeof localMap === "object" ? localMap : {});
    if (!cloudMap || typeof cloudMap !== "object") return out;
    for (const [k, c] of Object.entries(cloudMap)) {
      if (!c || typeof c !== "object") continue;
      const key = String(k || c.company_key || "").toLowerCase();
      if (!key) continue;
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

    const dbStem = jobsPath.replace(/^data\//, "").replace(/_jobs_snapshot\.json$/, "");
    const manifest = Object.assign({}, state.manifest || {}, {
      format_version: 1,
      profile_id: state.profileId || (state.manifest && state.manifest.profile_id) || "default",
      device: "JobAuto-Mobile-Web",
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

  return {
    STAGE_RANK,
    utcNowIso,
    normalizeUrl,
    normalizeCompanyKey,
    roleCompanyFingerprint,
    cloudStagePriority,
    pickBestAppliedAt,
    jobKey,
    mergeJobs,
    mergeStatusEvents,
    mergeCompanyReviews,
    mergeMobileRequests,
    parseIntel,
    parseSnapshotZip,
    repackSnapshotZip,
  };
});
