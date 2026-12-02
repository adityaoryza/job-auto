(function () {
  "use strict";

  const Sync = window.JobAutoSync;
  const DRIVE_SCOPES = "https://www.googleapis.com/auth/drive.appdata openid email profile";
  const DRIVE_FILES_URL = "https://www.googleapis.com/drive/v3/files";
  const DRIVE_UPLOAD_URL = "https://www.googleapis.com/upload/drive/v3/files";

  // Exact Desktop PLATFORM_META & STATUS_BADGE_CLS copied from jobauto/studio_ui.html
  const PLATFORM_META = {
    linkedin: {
      label: "LinkedIn",
      svg: '<svg class="h-3.5 w-3.5 shrink-0" viewBox="0 0 24 24" aria-hidden="true"><rect width="24" height="24" rx="4" fill="#0A66C2"/><path fill="#fff" d="M6.94 8.5a1.44 1.44 0 1 1 0-2.88 1.44 1.44 0 0 1 0 2.88ZM5.7 9.8h2.48v8.5H5.7V9.8Zm4.05 0h2.38v1.16h.03c.33-.63 1.14-1.3 2.35-1.3 2.51 0 2.98 1.65 2.98 3.8v4.84h-2.48v-4.29c0-1.02-.02-2.34-1.42-2.34-1.43 0-1.65 1.12-1.65 2.26v4.37H9.75V9.8Z"/></svg>',
    },
    jobstreet: {
      label: "JobStreet",
      svg: '<svg class="h-3.5 w-3.5 shrink-0" viewBox="0 0 24 24" aria-hidden="true"><rect width="24" height="24" rx="4" fill="#E60278"/><circle cx="9.2" cy="11.2" r="3.4" fill="none" stroke="#fff" stroke-width="2.2"/><path fill="#fff" d="M13.5 15.8c1.1.8 2.4 1.2 3.8 1.2 1.2 0 2.2-.3 2.7-.8l-1.2-1.8c-.4.3-1 .5-1.5.5-.9 0-1.7-.3-2.5-.9l-1.3 1.8Z"/><path stroke="#fff" stroke-width="2.2" stroke-linecap="round" d="M11.8 13.8 15 17"/></svg>',
    },
    glints: {
      label: "Glints",
      svg: '<svg class="h-3.5 w-3.5 shrink-0" viewBox="0 0 24 24" aria-hidden="true"><rect width="24" height="24" rx="4" fill="#017EB7"/><path fill="#FFF240" d="M12 4.2 14.2 9l5.2.6-3.9 3.5 1.1 5.1L12 15.6l-4.6 2.6 1.1-5.1-3.9-3.5L9.8 9 12 4.2Z"/></svg>',
    },
    dealls: {
      label: "Dealls",
      svg: '<svg class="h-3.5 w-3.5 shrink-0" viewBox="0 0 24 24" aria-hidden="true"><rect width="24" height="24" rx="4" fill="#6941C6"/><path fill="#fff" d="M7.2 6.2h5.1c3.3 0 5.5 2.2 5.5 5.8s-2.2 5.8-5.5 5.8H7.2V6.2Zm2.6 2.3v7h2.4c1.9 0 3-1.3 3-3.5s-1.1-3.5-3-3.5H9.8Z"/></svg>',
    },
    kalibrr: {
      label: "Kalibrr",
      svg: '<svg class="h-3.5 w-3.5 shrink-0" viewBox="0 0 24 24" aria-hidden="true"><rect width="24" height="24" rx="4" fill="#1A73E8"/><path fill="#fff" d="M7.2 6h2.6v5.1L14.5 6h3.2l-4.9 5.5L18 18h-3.2l-3.8-4.7-1.2 1.3V18H7.2V6Z"/></svg>',
    },
    indeed: {
      label: "Indeed",
      svg: '<svg class="h-3.5 w-3.5 shrink-0" viewBox="0 0 24 24" aria-hidden="true"><rect width="24" height="24" rx="4" fill="#003A9B"/><path fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" d="M7.5 10.2C8.8 7 12.2 5.4 15.8 6.4"/><circle cx="13.2" cy="9.2" r="1.7" fill="#fff"/><path fill="#fff" d="M11.8 11.8h2.8v6.4h-2.8z"/></svg>',
    },
    ats: {
      label: "ATS Direct",
      svg: '<svg class="h-3.5 w-3.5 shrink-0" viewBox="0 0 24 24" aria-hidden="true"><rect width="24" height="24" rx="4" fill="#059669"/><path fill="none" stroke="#fff" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" d="M6.8 12.5 10.4 16l7-7.5"/></svg>',
    },
    remoteok: {
      label: "RemoteOK",
      svg: '<svg class="h-3.5 w-3.5 shrink-0" viewBox="0 0 24 24" aria-hidden="true"><rect width="24" height="24" rx="4" fill="#FF4742"/><circle cx="12" cy="12" r="6" fill="none" stroke="#fff" stroke-width="1.8"/><path fill="none" stroke="#fff" stroke-width="1.6" d="M6.2 12h11.6M12 6a8.5 8.5 0 0 1 0 12M12 6a8.5 8.5 0 0 0 0 12"/></svg>',
    },
  };

  const STATUS_BADGE_CLS = {
    new: "border-zinc-200 bg-zinc-100 text-zinc-700 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-200",
    shortlisted: "border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-800/80 dark:bg-amber-950 dark:text-amber-200",
    applied: "border-zinc-200 bg-zinc-100 text-zinc-700 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-200",
    interview: "border-sky-200 bg-sky-50 text-sky-800 dark:border-sky-800/80 dark:bg-sky-950 dark:text-sky-200",
    offer: "border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-800/80 dark:bg-emerald-950 dark:text-emerald-200",
    rejected: "border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-800/80 dark:bg-rose-950 dark:text-rose-200",
    archived: "border-zinc-200 bg-zinc-100 text-zinc-500 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-400",
    skipped: "border-zinc-200 bg-zinc-100 text-zinc-500 dark:border-zinc-800 dark:bg-zinc-800 dark:text-zinc-400",
  };

  const I18N = {
    id: {
      sec_workflow: "Menu Utama",
      nav_tracker: "My Applications",
      nav_queue: "Today · Apply",
      nav_setup: "Profile & Sync",
      welcome_title: "Hubungkan Google Drive untuk sync dengan Desktop",
      welcome_desc: "Membaca & menggabungkan snapshot appDataFolder privat langsung dari browser. Automasi berjalan di Desktop saat online.",
      sign_in_google: "Sign in with Google",
      try_demo: "Demo Data",
      import_zip: "Buka ZIP Lokal",
      export_zip: "Download ZIP",
      clear_cache: "Hapus Cache",
      stat_active: "Aktif ≤30h",
      stat_interview: "Interview",
      stat_response: "Respon 30h",
      stat_queue: "Antrean Siap",
      remote_title: "Desktop Remote Control",
      remote_sync: "Remote Sync",
      remote_search: "Trigger Search Jobs",
      recent_updates: "Update Status Terbaru",
      mark_read: "Tandai Dibaca",
      save_default: "Simpan Default",
      hide_ghost: "Hide Ghost Risk",
      sync_now: "Sync Sekarang",
      sign_out: "Sign Out",
      active_profile: "Snapshot Profil Aktif",
      oauth_hint: "Otomatis dari konfigurasi deploy. Kosongkan untuk pakai built-in Web Client ID, atau isi custom di bawah.",
      oauth_guide_btn: "Panduan Setup OAuth",
      local_tools: "Cache Offline & ZIP Lokal",
      open_job: "Buka Lowongan",
      queue_intel: "Fetch Intel (Desktop)",
      check_company: "Check Company",
      interview_date: "Jadwal Interview",
      hr_name: "Nama HR / Recruiter",
      interview_link: "Link Meeting / Lokasi",
      notes: "Catatan",
      save_changes: "Simpan Perubahan",
      job_desc: "Deskripsi Lowongan",
    },
    en: {
      sec_workflow: "Main Menu",
      nav_tracker: "My Applications",
      nav_queue: "Today · Apply",
      nav_setup: "Profile & Sync",
      welcome_title: "Connect Google Drive to sync with Desktop",
      welcome_desc: "Reads & merges your private appDataFolder snapshot directly in browser. Automation runs on Desktop when online.",
      sign_in_google: "Sign in with Google",
      try_demo: "Demo Data",
      import_zip: "Open Local ZIP",
      export_zip: "Download ZIP",
      clear_cache: "Clear Cache",
      stat_active: "Active ≤30d",
      stat_interview: "Interview",
      stat_response: "30d Response",
      stat_queue: "Queue Ready",
      remote_title: "Desktop Remote Control",
      remote_sync: "Remote Sync",
      remote_search: "Trigger Search Jobs",
      recent_updates: "Recent Status Updates",
      mark_read: "Mark Read",
      save_default: "Save Default",
      hide_ghost: "Hide Ghost Risk",
      sync_now: "Sync Now",
      sign_out: "Sign Out",
      active_profile: "Active Profile Snapshot",
      oauth_hint: "Auto-configured from deployment. Leave empty to use built-in Web Client ID, or override below.",
      oauth_guide_btn: "OAuth Setup Guide",
      local_tools: "Offline Cache & Local ZIP",
      open_job: "Open Job",
      queue_intel: "Fetch Intel (Desktop)",
      check_company: "Check Company",
      interview_date: "Interview Schedule",
      hr_name: "HR / Recruiter",
      interview_link: "Meeting Link / Location",
      notes: "Notes",
      save_changes: "Save Changes",
      job_desc: "Job Description",
    },
  };

  const VIEW_TITLES = {
    tracker: "My Applications",
    queue: "Queue & Apply",
    setup: "Profile & Sync",
  };

  const state = {
    lang: localStorage.getItem("ja_web_lang") || "id",
    theme: localStorage.getItem("ja_web_theme") || "light",
    activeTab: "tracker",
    trackerMode: localStorage.getItem("ja_web_tracker_mode") || (window.innerWidth < 768 ? "list" : "board"),
    accessToken: "",
    tokenExpiresAt: 0,
    user: null,
    driveFiles: [],
    activeFileId: "",
    activeFileName: "jobauto-cloud-sync-v1.zip",
    profileId: localStorage.getItem("ja_web_profile_id") || "default",
    profileName: "Default",
    originalZipBytes: null,
    manifest: {},
    profile: {},
    jobs: [],
    jobsPath: "data/jobs_jobs_snapshot.json",
    events: [],
    eventsPath: "data/jobs_events_snapshot.json",
    reviewsPath: "data/jobs_company_reviews.json",
    companyReviews: {},
    reachouts: [],
    mobileRequests: {
      intel_urls: [],
      company_names: [],
      request_sync: false,
      request_search: false,
      search_query: "",
      requested_at: "",
      last_fulfilled_at: "",
      last_fulfilled_summary: "",
    },
    dirty: false,
    syncing: false,
    syncTimer: null,
    pollTimer: null,
    selectedJobKey: null,
    deferredInstallPrompt: null,
    filters: {
      trackerStage: "all",
      trackerFocus: "all",
      trackerSearch: "",
      trackerPlatform: "all",
      trackerSort: "updated",
      queueSearch: "",
      queuePlatform: "all",
      queueHideGhost: false,
    },
  };

  const $ = (id) => document.getElementById(id);

  function t(key) {
    return (I18N[state.lang] && I18N[state.lang][key]) || I18N.en[key] || key;
  }

  function esc(s) {
    return String(s || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function platformIconHtml(plat) {
    const key = String(plat || "").toLowerCase();
    const meta = PLATFORM_META[key];
    if (meta && meta.svg) return meta.svg;
    const short = key.slice(0, 2).toUpperCase() || "JB";
    return `<span class="inline-flex h-3.5 w-3.5 shrink-0 items-center justify-center rounded bg-zinc-600 text-[8px] font-bold leading-none text-white">${esc(short)}</span>`;
  }

  function platformBadgeHtml(plat) {
    const key = String(plat || "").toLowerCase();
    const meta = PLATFORM_META[key] || { label: plat || "Other" };
    return `<span class="inline-flex items-center gap-1.5 rounded-md border border-zinc-200 bg-white px-2 py-0.5 text-[11px] font-medium text-zinc-700 shadow-2xs dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-200">${platformIconHtml(key)}<span>${esc(meta.label)}</span></span>`;
  }

  function statusBadgeHtml(label, status) {
    const cls = STATUS_BADGE_CLS[status] || STATUS_BADGE_CLS.applied;
    return `<span class="inline-flex items-center rounded border px-1.5 py-0.5 text-[10.5px] font-medium ${cls}">${esc(label || status || "")}</span>`;
  }

  function applyI18n() {
    document.querySelectorAll("[data-i18n]").forEach((el) => {
      const k = el.getAttribute("data-i18n");
      if (k) el.textContent = t(k);
    });
    if ($("toggleLangBtn")) $("toggleLangBtn").textContent = state.lang.toUpperCase();
  }

  function applyTheme() {
    document.documentElement.classList.toggle("dark", state.theme === "dark");
  }

  let toastTimer = null;
  function showToast(msg) {
    const el = $("toast");
    if (!el) return;
    el.textContent = msg;
    el.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.add("hidden"), 2800);
  }

  function formatLocalTime(iso) {
    if (!iso) return "";
    try {
      const d = new Date(iso);
      if (isNaN(d.getTime())) return String(iso);
      const pad = (n) => String(n).padStart(2, "0");
      return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
    } catch (_) {
      return String(iso).replace("T", " ").slice(0, 16);
    }
  }

  function relativeMinutes(iso) {
    if (!iso) return null;
    const d = new Date(iso);
    if (isNaN(d.getTime())) return null;
    return Math.max(0, Math.round((Date.now() - d.getTime()) / 60000));
  }

  function daysSince(iso) {
    if (!iso) return 9999;
    const d = new Date(iso);
    if (isNaN(d.getTime())) return 9999;
    return Math.floor((Date.now() - d.getTime()) / 86400000);
  }

  function getClientId() {
    const saved = (localStorage.getItem("ja_web_oauth_client_id") || "").trim();
    const cfg = (window.JOBAUTO_WEB_CONFIG && window.JOBAUTO_WEB_CONFIG.googleClientId || "").trim();
    return saved || cfg;
  }

  // ---------------- Sidebar Drawer (Mobile / Half-Screen) ----------------

  function openSidebar() {
    $("sidebar").classList.remove("-translate-x-full");
    $("sidebarBackdrop").classList.remove("hidden");
  }

  function closeSidebar() {
    $("sidebar").classList.add("-translate-x-full");
    $("sidebarBackdrop").classList.add("hidden");
  }

  // ---------------- Offline Cache ----------------

  function cacheKey(pid) {
    return `ja_web_cache_${pid || state.profileId || "default"}`;
  }

  function saveLocalCache() {
    try {
      localStorage.setItem("ja_web_profile_id", state.profileId || "default");
      localStorage.setItem(
        cacheKey(state.profileId),
        JSON.stringify({
          profileId: state.profileId,
          profileName: state.profileName,
          manifest: state.manifest,
          jobs: state.jobs,
          jobsPath: state.jobsPath,
          events: state.events,
          eventsPath: state.eventsPath,
          reviewsPath: state.reviewsPath,
          companyReviews: state.companyReviews,
          mobileRequests: state.mobileRequests,
          savedAt: Sync.utcNowIso(),
        })
      );
    } catch (_) {}
  }

  function loadLocalCache(pid) {
    try {
      const raw = localStorage.getItem(cacheKey(pid));
      if (!raw) return false;
      const p = JSON.parse(raw);
      if (!p || !Array.isArray(p.jobs)) return false;
      state.profileId = p.profileId || pid || "default";
      state.profileName = p.profileName || state.profileId;
      state.manifest = p.manifest || {};
      state.jobs = p.jobs || [];
      state.jobsPath = p.jobsPath || "data/jobs_jobs_snapshot.json";
      state.events = p.events || [];
      state.eventsPath = p.eventsPath || "data/jobs_events_snapshot.json";
      state.reviewsPath = p.reviewsPath || "data/jobs_company_reviews.json";
      state.companyReviews = p.companyReviews && typeof p.companyReviews === "object" ? p.companyReviews : {};
      state.mobileRequests = Sync.mergeMobileRequests(p.mobileRequests, {});
      return true;
    } catch (_) {
      return false;
    }
  }

  // ---------------- Per-Profile Default Filters ----------------

  function filterStorageKey(kind) {
    return `ja_web_def_${kind}_${state.profileId || "default"}`;
  }

  function loadSavedDefaultFilters() {
    try {
      const tr = JSON.parse(localStorage.getItem(filterStorageKey("tracker")) || "null");
      if (tr && typeof tr === "object") {
        state.filters.trackerStage = tr.trackerStage || "all";
        state.filters.trackerFocus = tr.trackerFocus || "all";
        state.filters.trackerPlatform = tr.trackerPlatform || "all";
        state.filters.trackerSort = tr.trackerSort || "updated";
      }
      const q = JSON.parse(localStorage.getItem(filterStorageKey("queue")) || "null");
      if (q && typeof q === "object") {
        state.filters.queuePlatform = q.queuePlatform || "all";
        state.filters.queueHideGhost = Boolean(q.queueHideGhost);
      }
    } catch (_) {}
    if ($("trackerPlatform")) $("trackerPlatform").value = state.filters.trackerPlatform;
    if ($("trackerSort")) $("trackerSort").value = state.filters.trackerSort;
    if ($("queuePlatform")) $("queuePlatform").value = state.filters.queuePlatform;
    if ($("queueHideGhost")) $("queueHideGhost").checked = state.filters.queueHideGhost;
  }

  function saveDefaultFilters(kind) {
    if (kind === "tracker") {
      localStorage.setItem(
        filterStorageKey("tracker"),
        JSON.stringify({
          trackerStage: state.filters.trackerStage,
          trackerFocus: state.filters.trackerFocus,
          trackerPlatform: state.filters.trackerPlatform,
          trackerSort: state.filters.trackerSort,
        })
      );
    } else {
      localStorage.setItem(
        filterStorageKey("queue"),
        JSON.stringify({
          queuePlatform: state.filters.queuePlatform,
          queueHideGhost: state.filters.queueHideGhost,
        })
      );
    }
    showToast(state.lang === "id" ? "Filter default tersimpan untuk profil ini." : "Default filters saved for this profile.");
  }

  // ---------------- Sync Status Pill ----------------

  function setSyncPill(mode, text) {
    const dot = $("syncDot");
    const txt = $("syncPillText");
    if (txt) txt.textContent = text;
    if (!dot) return;
    const map = {
      ok: "h-1.5 w-1.5 rounded-full bg-emerald-500",
      syncing: "h-1.5 w-1.5 rounded-full bg-blue-500",
      dirty: "h-1.5 w-1.5 rounded-full bg-amber-500",
      err: "h-1.5 w-1.5 rounded-full bg-rose-500",
    };
    dot.className = map[mode] || "h-1.5 w-1.5 rounded-full bg-zinc-400";
  }

  // ---------------- Google OAuth (GIS) & Drive REST v3 ----------------

  let tokenClient = null;

  function startGoogleSignIn() {
    const clientId = getClientId();
    if (!clientId) {
      openOAuthGuideModal();
      return;
    }
    if (!window.google || !window.google.accounts || !window.google.accounts.oauth2) {
      showToast("Google Identity Services loading, try again in 2s.");
      return;
    }
    try {
      tokenClient = window.google.accounts.oauth2.initTokenClient({
        client_id: clientId,
        scope: DRIVE_SCOPES,
        callback: async (resp) => {
          if (resp.error) {
            if (/origin_mismatch|redirect_uri_mismatch|invalid_client/i.test(String(resp.error))) {
              openOAuthGuideModal(String(resp.error_description || resp.error));
            } else {
              showToast(`Google Sign-In failed: ${resp.error}`);
            }
            return;
          }
          state.accessToken = resp.access_token;
          state.tokenExpiresAt = Date.now() + Number(resp.expires_in || 3500) * 1000;
          saveSessionToken();
          await fetchUserInfo();
          await refreshDriveSnapshots(true);
          startBackgroundPolling();
        },
      });
      tokenClient.requestAccessToken({ prompt: state.user ? "" : "consent" });
    } catch (err) {
      showToast(`OAuth error: ${err.message || err}`);
    }
  }

  function saveSessionToken() {
    try {
      sessionStorage.setItem(
        "ja_web_oauth_session",
        JSON.stringify({
          accessToken: state.accessToken,
          tokenExpiresAt: state.tokenExpiresAt,
          user: state.user,
        })
      );
    } catch (_) {}
  }

  function restoreSessionToken() {
    try {
      const raw = sessionStorage.getItem("ja_web_oauth_session");
      if (!raw) return false;
      const s = JSON.parse(raw);
      if (s && s.accessToken && Number(s.tokenExpiresAt || 0) > Date.now() + 60000) {
        state.accessToken = s.accessToken;
        state.tokenExpiresAt = Number(s.tokenExpiresAt);
        state.user = s.user || null;
        return true;
      }
    } catch (_) {}
    return false;
  }

  async function fetchUserInfo() {
    if (!state.accessToken) return;
    try {
      const r = await fetch("https://www.googleapis.com/oauth2/v3/userinfo", {
        headers: { Authorization: `Bearer ${state.accessToken}` },
      });
      if (r.ok) {
        state.user = await r.json();
        saveSessionToken();
        renderAccountCard();
      }
    } catch (_) {}
  }

  function hasValidToken() {
    return Boolean(state.accessToken && Date.now() < state.tokenExpiresAt - 60000);
  }

  async function listDriveSnapshots() {
    const params = new URLSearchParams({
      spaces: "appDataFolder",
      q: "name contains 'jobauto-cloud-sync-' and trashed=false",
      fields: "files(id,name,modifiedTime,size)",
      pageSize: "20",
    });
    const r = await fetch(`${DRIVE_FILES_URL}?${params.toString()}`, {
      headers: { Authorization: `Bearer ${state.accessToken}` },
    });
    if (!r.ok) throw new Error(`Drive list HTTP ${r.status}`);
    const data = await r.json();
    const files = (data.files || []).map((f) => {
      let pid = "default";
      if (f.name !== "jobauto-cloud-sync-v1.zip") {
        pid = f.name.replace(/^jobauto-cloud-sync-/, "").replace(/\.zip$/, "") || "default";
      }
      return Object.assign({}, f, { profileId: pid });
    });
    state.driveFiles = files;
    renderProfileSwitcher();
    return files;
  }

  async function downloadDriveFile(fileId) {
    const r = await fetch(`${DRIVE_FILES_URL}/${encodeURIComponent(fileId)}?alt=media`, {
      headers: { Authorization: `Bearer ${state.accessToken}` },
    });
    if (!r.ok) throw new Error(`Drive download HTTP ${r.status}`);
    return new Uint8Array(await r.arrayBuffer());
  }

  async function uploadDriveFile(zipBytes, fileName, existingFileId) {
    const boundary = `ja_web_${Math.random().toString(16).slice(2)}`;
    const meta = { name: fileName, mimeType: "application/zip" };
    if (!existingFileId) meta.parents = ["appDataFolder"];

    const enc = new TextEncoder();
    const part1 = enc.encode(
      `--${boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n${JSON.stringify(meta)}\r\n--${boundary}\r\nContent-Type: application/zip\r\n\r\n`
    );
    const part3 = enc.encode(`\r\n--${boundary}--\r\n`);
    const body = new Uint8Array(part1.length + zipBytes.length + part3.length);
    body.set(part1, 0);
    body.set(zipBytes, part1.length);
    body.set(part3, part1.length + zipBytes.length);

    const url = existingFileId
      ? `${DRIVE_UPLOAD_URL}/${encodeURIComponent(existingFileId)}?uploadType=multipart&fields=id,name,modifiedTime,size`
      : `${DRIVE_UPLOAD_URL}?uploadType=multipart&fields=id,name,modifiedTime,size`;

    const r = await fetch(url, {
      method: existingFileId ? "PATCH" : "POST",
      headers: {
        Authorization: `Bearer ${state.accessToken}`,
        "Content-Type": `multipart/related; boundary=${boundary}`,
      },
      body,
    });
    if (!r.ok) throw new Error(`Drive upload HTTP ${r.status}`);
    return await r.json();
  }

  async function refreshDriveSnapshots(forcePull = false) {
    if (!hasValidToken() || state.syncing) return;
    state.syncing = true;
    setSyncPill("syncing", "Syncing...");
    try {
      const files = await listDriveSnapshots();
      const target = files.find((f) => f.profileId === state.profileId) || files[0];
      if (!target) {
        setSyncPill("ok", "Connected (Empty)");
        showToast("Belum ada backup di Google Drive. Klik Sync di Desktop dulu.");
        return;
      }
      state.activeFileId = target.id;
      state.activeFileName = target.name;
      state.profileId = target.profileId;
      localStorage.setItem("ja_web_profile_id", state.profileId);

      const cloudBytes = await downloadDriveFile(target.id);
      const parsed = await Sync.parseSnapshotZip(window.JSZip, cloudBytes);
      state.originalZipBytes = cloudBytes;
      state.manifest = parsed.manifest || {};
      state.profile = parsed.profile || {};
      state.profileName = parsed.profileName || state.profileId;
      state.jobsPath = parsed.jobsPath;
      state.eventsPath = parsed.eventsPath;
      state.reviewsPath = parsed.reviewsPath;
      state.reachouts = parsed.reachouts || [];

      if (state.dirty && state.jobs.length > 0 && !forcePull) {
        const merged = Sync.mergeJobs(state.jobs, parsed.jobs);
        state.jobs = merged.jobs;
        state.events = Sync.mergeStatusEvents(state.events, parsed.events);
        state.companyReviews = Sync.mergeCompanyReviews(state.companyReviews, parsed.companyReviews);
        state.mobileRequests = Sync.mergeMobileRequests(state.mobileRequests, parsed.mobileRequests);
        await pushCurrentSnapshot();
      } else {
        if (state.dirty && state.jobs.length > 0) {
          const merged = Sync.mergeJobs(state.jobs, parsed.jobs);
          state.jobs = merged.jobs;
          state.events = Sync.mergeStatusEvents(state.events, parsed.events);
          state.companyReviews = Sync.mergeCompanyReviews(state.companyReviews, parsed.companyReviews);
          state.mobileRequests = Sync.mergeMobileRequests(state.mobileRequests, parsed.mobileRequests);
        } else {
          state.jobs = parsed.jobs;
          state.events = parsed.events;
          state.companyReviews = parsed.companyReviews || {};
          state.mobileRequests = parsed.mobileRequests;
        }
        state.dirty = false;
      }

      saveLocalCache();
      loadSavedDefaultFilters();
      setSyncPill("ok", "Synced");
      renderAll();
    } catch (err) {
      setSyncPill("err", "Sync Error");
      showToast(`Sync gagal: ${err.message || err}`);
    } finally {
      state.syncing = false;
    }
  }

  async function pushCurrentSnapshot() {
    if (!hasValidToken()) {
      saveLocalCache();
      setSyncPill("dirty", "Saved Offline");
      return;
    }
    state.syncing = true;
    setSyncPill("syncing", "Saving...");
    try {
      if (state.activeFileId) {
        const latestBytes = await downloadDriveFile(state.activeFileId);
        const parsed = await Sync.parseSnapshotZip(window.JSZip, latestBytes);
        state.originalZipBytes = latestBytes;
        const merged = Sync.mergeJobs(state.jobs, parsed.jobs);
        state.jobs = merged.jobs;
        state.events = Sync.mergeStatusEvents(state.events, parsed.events);
        state.companyReviews = Sync.mergeCompanyReviews(state.companyReviews, parsed.companyReviews);
        state.mobileRequests = Sync.mergeMobileRequests(state.mobileRequests, parsed.mobileRequests);
        state.manifest = Object.assign({}, parsed.manifest || {}, state.manifest || {});
      }
      const { bytes, manifest } = await Sync.repackSnapshotZip(window.JSZip, state.originalZipBytes, state);
      const uploaded = await uploadDriveFile(bytes, state.activeFileName, state.activeFileId);
      state.activeFileId = uploaded.id || state.activeFileId;
      state.originalZipBytes = bytes;
      state.manifest = manifest;
      state.dirty = false;
      saveLocalCache();
      setSyncPill("ok", "Synced");
      renderAll();
    } catch (err) {
      setSyncPill("err", "Push Error");
      showToast(`Gagal simpan ke Drive: ${err.message || err}`);
    } finally {
      state.syncing = false;
    }
  }

  function scheduleAutoSync(delayMs = 4500) {
    state.dirty = true;
    saveLocalCache();
    setSyncPill("dirty", hasValidToken() ? "Saving soon..." : "Saved Offline");
    clearTimeout(state.syncTimer);
    if (hasValidToken()) {
      state.syncTimer = setTimeout(() => pushCurrentSnapshot(), delayMs);
    }
  }

  function startBackgroundPolling() {
    clearInterval(state.pollTimer);
    state.pollTimer = setInterval(async () => {
      if (!hasValidToken() || state.syncing || state.dirty || document.hidden) return;
      try {
        const files = await listDriveSnapshots();
        const cur = files.find((f) => f.id === state.activeFileId);
        if (cur && cur.modifiedTime && state.manifest && state.manifest.synced_at) {
          if (new Date(cur.modifiedTime).getTime() > new Date(state.manifest.synced_at).getTime() + 4000) {
            await refreshDriveSnapshots(false);
          }
        }
      } catch (_) {}
    }, 45000);
  }

  // ---------------- Desktop Remote Commands ----------------

  async function sendRemoteCommandNow(patch, okMsg) {
    if (!hasValidToken()) {
      showToast(
        state.lang === "id"
          ? "Silakan klik Sign in with Google dulu agar perintah bisa dikirim ke Desktop!"
          : "Please Sign in with Google first to send remote commands to Desktop."
      );
      startGoogleSignIn();
      return;
    }
    state.mobileRequests = Sync.mergeMobileRequests(state.mobileRequests, Object.assign({}, patch, { requested_at: Sync.utcNowIso() }));
    state.dirty = true;
    saveLocalCache();
    renderRemoteControl();
    showToast(state.lang === "id" ? "Mengirim perintah ke Google Drive..." : "Sending command to Google Drive...");
    // Wait briefly if another sync is in progress
    let tries = 0;
    while (state.syncing && tries < 20) {
      await new Promise((r) => setTimeout(r, 250));
      tries++;
    }
    await pushCurrentSnapshot();
    if (!state.dirty) {
      showToast(okMsg);
    }
  }

  function triggerRemoteSync() {
    sendRemoteCommandNow(
      { request_sync: true },
      state.lang === "id"
        ? "Perintah Sync Portal terkirim! Desktop akan menjalankan dalam <=20 detik."
        : "Portal Sync command sent! Desktop will execute within <=20s."
    );
  }

  function openRemoteSearchModal() {
    openModal(
      state.lang === "id" ? "Trigger Search Jobs di Desktop" : "Trigger Job Search on Desktop",
      `<p class="mb-2.5">${
        state.lang === "id"
          ? "Desktop akan menjalankan Search Jobs di background (pakai keyword profil, atau isi keyword opsional):"
          : "Desktop will run Job Search in the background (uses profile keywords, or optional custom query):"
      }</p>
      <input id="remoteSearchKwInput" type="text" placeholder="Optional: e.g. Backend Python Remote" value="${esc(
        state.mobileRequests.search_query || ""
      )}" class="h-8 w-full rounded-md border border-zinc-200 bg-white px-2.5 text-xs dark:border-zinc-700 dark:bg-zinc-950" />`,
      [
        { label: "Cancel", cls: "inline-flex h-8 items-center rounded-md border border-zinc-200 bg-white px-3 text-xs font-medium text-zinc-700 hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-200", onClick: closeModal },
        {
          label: state.lang === "id" ? "Kirim ke Desktop" : "Send to Desktop",
          cls: "inline-flex h-8 items-center rounded-md bg-zinc-900 px-3 text-xs font-medium text-white hover:bg-zinc-800 dark:bg-zinc-100 dark:text-zinc-950",
          onClick: () => {
            const kw = ($("remoteSearchKwInput") && $("remoteSearchKwInput").value || "").trim();
            closeModal();
            sendRemoteCommandNow(
              { request_search: true, search_query: kw },
              state.lang === "id"
                ? "Perintah Search Jobs terkirim! Desktop akan menjalankan dalam <=20 detik."
                : "Search Jobs command sent! Desktop will execute within <=20s."
            );
          },
        },
      ]
    );
  }

  function queueRemoteIntel(job) {
    if (!job || !job.url || job.url.includes("?jobauto_sync=")) {
      showToast("Lowongan ini belum punya URL publik (jalankan Sync Portal dulu).");
      return;
    }
    sendRemoteCommandNow(
      { intel_urls: [job.url] },
      state.lang === "id"
        ? "Masuk antrean Fetch Intel Desktop (<=20 detik)!"
        : "Queued for Desktop Fetch Intel (<=20s)!"
    );
    if (state.selectedJobKey) openJobSheet(job);
  }

  function queueRemoteCompanyCheck(job) {
    if (!job || !job.company) return;
    sendRemoteCommandNow(
      { company_names: [job.company] },
      state.lang === "id"
        ? `Check Company (${job.company}) dikirim ke Desktop (<=20 detik)!`
        : `Company check (${job.company}) queued for Desktop (<=20s)!`
    );
    if (state.selectedJobKey) openJobSheet(job);
  }

  function companyVerdictBadgeHtml(review) {
    if (!review || !review.verdict) return "";
    const map = {
      green: { lbl: "Green Flag", cls: "border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-800/80 dark:bg-emerald-950 dark:text-emerald-200" },
      mixed: { lbl: "Mixed · Verify", cls: "border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-800/80 dark:bg-amber-950 dark:text-amber-200" },
      red: { lbl: "Red Flag", cls: "border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-800/80 dark:bg-rose-950 dark:text-rose-200" },
      unknown: { lbl: "Unrated", cls: "border-zinc-200 bg-zinc-100 text-zinc-600 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-300" },
    };
    const m = map[review.verdict] || map.unknown;
    const starSvg = '<svg class="h-3 w-3 shrink-0" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 2l3.09 6.26L22 9.27l-5 4.87 1.18 6.88L12 17.77l-6.18 3.25L7 14.14 2 9.27l6.91-1.01L12 2z"/></svg>';
    const rat = review.rating ? ` <span class="inline-flex items-center gap-0.5 font-mono">${starSvg}${Number(review.rating).toFixed(1)}</span>` : "";
    return `<span class="inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[10.5px] font-medium ${m.cls}"><span>${m.lbl}</span>${rat}</span>`;
  }

  // ---------------- Rendering ----------------

  function renderAll() {
    renderHeader();
    renderAccountCard();
    renderRemoteControl();
    renderStatsAndEvents();
    renderPlatformDropdowns();
    renderTracker();
    renderQueue();
  }

  function renderHeader() {
    const queueCount = state.jobs.filter((j) => j.status === "new" || j.status === "shortlisted").length;
    const trackedCount = state.jobs.filter((j) => !["new", "skipped", "failed"].includes(j.status)).length;
    if ($("railQueueMeta")) $("railQueueMeta").textContent = `${queueCount} ready to apply`;
    if ($("railTrackerMeta")) $("railTrackerMeta").textContent = `${trackedCount} tracked jobs`;
    if ($("welcomeCard")) {
      const showWelcome = state.jobs.length === 0 && !hasValidToken() && state.activeTab !== "setup";
      $("welcomeCard").classList.toggle("hidden", !showWelcome);
      $("welcomeCard").classList.toggle("flex", showWelcome);
    }
    if ($("topSignInBtn")) {
      $("topSignInBtn").classList.toggle("hidden", hasValidToken());
    }
  }

  function renderAccountCard() {
    const connected = hasValidToken();
    const displayName = (state.user && (state.user.name || state.user.email)) || state.profileName || "Not signed in";
    const initials = displayName
      .split(/\s+/)
      .filter(Boolean)
      .slice(0, 2)
      .map((w) => w[0].toUpperCase())
      .join("") || "JA";

    if ($("railUserAvatar")) $("railUserAvatar").textContent = initials;
    if ($("railUserName")) $("railUserName").textContent = state.profileName || displayName;
    if ($("railUserEmail")) $("railUserEmail").textContent = (state.user && state.user.email) || (connected ? "Connected" : "Sign in to sync");

    if ($("accountName")) $("accountName").textContent = state.user ? state.user.name || state.user.email : "Google Drive Cloud Sync";
    if ($("accountEmail")) $("accountEmail").textContent = state.user ? `${state.user.email} · Private appDataFolder` : "Private & Free · appDataFolder";
    if ($("accountBadge")) {
      $("accountBadge").textContent = connected ? "Connected" : "Offline";
      $("accountBadge").className = connected
        ? "rounded border border-emerald-200 bg-emerald-50 px-2 py-0.5 font-mono text-[11px] font-medium text-emerald-700 dark:border-emerald-800/80 dark:bg-emerald-950 dark:text-emerald-200"
        : "rounded border border-zinc-200 bg-zinc-100 px-2 py-0.5 font-mono text-[11px] font-medium text-zinc-600 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-300";
    }
    $("signInBtn").classList.toggle("hidden", connected);
    $("syncNowBtn").classList.toggle("hidden", !connected);
    $("syncNowBtn").classList.toggle("inline-flex", connected);
    $("signOutBtn").classList.toggle("hidden", !connected);
    $("signOutBtn").classList.toggle("inline-flex", connected);

    if ($("lastSyncInfo")) {
      const ts = state.manifest && state.manifest.synced_at;
      const dev = state.manifest && state.manifest.device;
      $("lastSyncInfo").textContent = ts ? `Last sync: ${formatLocalTime(ts)} (${dev || "Desktop"})` : "Not synced yet.";
    }
  }

  function renderProfileSwitcher() {
    const sel = $("profileSwitcher");
    if (!sel) return;
    if (!state.driveFiles.length) {
      sel.innerHTML = `<option value="default">Default (jobauto-cloud-sync-v1.zip)</option>`;
      return;
    }
    sel.innerHTML = state.driveFiles
      .map(
        (f) =>
          `<option value="${esc(f.profileId)}" ${f.profileId === state.profileId ? "selected" : ""}>${esc(
            f.profileId === "default" ? "Default" : f.profileId
          )} (${esc(formatLocalTime(f.modifiedTime))})</option>`
      )
      .join("");
  }

  function renderRemoteControl() {
    const hb =
      state.manifest &&
      (state.manifest.desktop_heartbeat_at ||
        (state.manifest.device !== "JobAuto-Mobile-Web" ? state.manifest.synced_at : ""));
    const mins = relativeMinutes(hb);
    const badge = $("desktopStatusBadge");
    const txt = $("desktopStatusText");
    const railMeta = $("railDesktopMeta");

    if (mins !== null && mins <= 15) {
      badge.className = "inline-flex items-center gap-1 rounded border border-emerald-200 bg-emerald-50 px-1.5 py-0.5 font-mono text-[10px] font-medium text-emerald-700 dark:border-emerald-800/80 dark:bg-emerald-950 dark:text-emerald-200";
      badge.textContent = "Online";
      txt.textContent = `${state.manifest.device || "Desktop"} · ${mins <= 1 ? "just now" : `${mins}m ago`}`;
      if (railMeta) railMeta.textContent = "Desktop online";
    } else if (mins !== null) {
      badge.className = "inline-flex items-center gap-1 rounded border border-zinc-200 bg-white px-1.5 py-0.5 font-mono text-[10px] font-medium text-zinc-600 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-300";
      badge.textContent = "Idle";
      txt.textContent = `Last seen ${formatLocalTime(hb)}`;
      if (railMeta) railMeta.textContent = "Desktop idle";
    } else {
      badge.className = "inline-flex items-center gap-1 rounded border border-zinc-200 bg-white px-1.5 py-0.5 font-mono text-[10px] font-medium text-zinc-600 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-300";
      badge.textContent = "Standby";
      txt.textContent = "Sign in to connect Drive";
      if (railMeta) railMeta.textContent = "Desktop standby";
    }

    const req = state.mobileRequests || {};
    const pendingParts = [];
    if (req.request_sync) pendingParts.push("Sync");
    if (req.request_search) pendingParts.push(req.search_query ? `Search "${req.search_query}"` : "Search");
    if (req.intel_urls && req.intel_urls.length) pendingParts.push(`${req.intel_urls.length} Intel`);
    const qBadge = $("remoteQueueBadge");
    if (pendingParts.length > 0) {
      qBadge.textContent = `Queued: ${pendingParts.join(" + ")}`;
      qBadge.classList.remove("hidden");
    } else {
      qBadge.classList.add("hidden");
    }

    const lf = $("remoteLastFulfilled");
    if (lf) {
      if (req.last_fulfilled_at && req.last_fulfilled_summary) {
        lf.innerHTML = `<svg class="ico ico-sm shrink-0 text-emerald-600 dark:text-emerald-400" viewBox="0 0 24 24"><polyline points="20 6 9 17 4 12"/></svg><span>Desktop (${esc(formatLocalTime(req.last_fulfilled_at))}): ${esc(req.last_fulfilled_summary)}</span>`;
        lf.classList.remove("hidden");
        lf.classList.add("flex");
      } else {
        lf.classList.add("hidden");
        lf.classList.remove("flex");
      }
    }
  }

  function renderStatsAndEvents() {
    const tracked = state.jobs.filter((j) => ["applied", "interview", "offer", "rejected"].includes(j.status));
    const active30 = tracked.filter((j) => daysSince(j.applied_at || j.updated_at) <= 30);
    const interviews = state.jobs.filter((j) => j.status === "interview");
    const queueReady = state.jobs.filter((j) => j.status === "new" || j.status === "shortlisted").length;
    const responded = active30.filter(
      (j) => j.status === "interview" || j.status === "offer" || Sync.cloudStagePriority(j.portal_stage) >= 1
    );
    const rate = active30.length ? Math.round((responded.length / active30.length) * 100) : 0;

    $("statActive").textContent = String(active30.length);
    $("statInterview").textContent = String(interviews.length);
    $("statResponse").textContent = `${rate}%`;
    $("statQueue").textContent = String(queueReady);

    const unread = state.events.filter((e) => !e.seen).length;
    const navBadge = $("navTrackerUnreadBadge");
    if (navBadge) {
      navBadge.textContent = unread > 99 ? "99+" : String(unread);
      navBadge.classList.toggle("hidden", unread === 0);
    }
    if ($("eventsCountPill")) $("eventsCountPill").textContent = String(state.events.length);

    const evList = $("feedEventsList");
    if (!state.events.length) {
      evList.innerHTML = `<div class="px-4 py-4 text-xs text-zinc-500">No recent status updates.</div>`;
      return;
    }
    evList.innerHTML = state.events
      .slice(0, 12)
      .map(
        (ev, idx) => `
        <div data-ev-idx="${idx}" class="flex cursor-pointer flex-col gap-1.5 px-3.5 py-2.5 text-xs transition hover:bg-zinc-50 dark:hover:bg-zinc-800/40 sm:flex-row sm:items-center sm:justify-between sm:gap-3 sm:px-4">
          <div class="flex min-w-0 items-center gap-2">
            <span class="h-1.5 w-1.5 shrink-0 rounded-full ${ev.seen ? "bg-zinc-300 dark:bg-zinc-700" : "bg-blue-500"}"></span>
            ${platformIconHtml(ev.platform)}
            <div class="min-w-0 truncate">
              <span class="font-medium text-zinc-900 dark:text-zinc-100">${esc(ev.title || "")}</span>
              <span class="text-zinc-500"> · ${esc(ev.company || "")}</span>
            </div>
          </div>
          <div class="flex shrink-0 items-center gap-2 pl-6 sm:pl-0">
            ${statusBadgeHtml(ev.new_stage || ev.new_status, ev.new_status)}
            <span class="hidden font-mono text-[10.5px] text-zinc-400 sm:inline">${esc(formatLocalTime(ev.created_at))}</span>
          </div>
        </div>`
      )
      .join("");

    evList.querySelectorAll("[data-ev-idx]").forEach((el) => {
      el.addEventListener("click", () => {
        const ev = state.events[Number(el.getAttribute("data-ev-idx"))];
        if (!ev) return;
        ev.seen = 1;
        const match = state.jobs.find(
          (j) =>
            j.title.toLowerCase() === String(ev.title || "").toLowerCase() &&
            j.company.toLowerCase() === String(ev.company || "").toLowerCase()
        );
        if (match) openJobSheet(match);
        scheduleAutoSync();
        renderStatsAndEvents();
      });
    });
  }

  function renderPlatformDropdowns() {
    const plats = Array.from(new Set(state.jobs.map((j) => String(j.platform || "").toLowerCase()).filter(Boolean))).sort();
    const opts =
      `<option value="all">All platforms</option>` +
      plats.map((p) => `<option value="${esc(p)}">${esc((PLATFORM_META[p] && PLATFORM_META[p].label) || p)}</option>`).join("");
    for (const [id, val] of [
      ["trackerPlatform", state.filters.trackerPlatform],
      ["queuePlatform", state.filters.queuePlatform],
    ]) {
      const sel = $(id);
      if (!sel) continue;
      sel.innerHTML = opts;
      sel.value = plats.includes(val) ? val : "all";
    }
  }

  function renderKanbanCardHtml(j) {
    const key = Sync.jobKey(j);
    const intel = Sync.parseIntel(j.intel_json);
    const coRev = state.companyReviews[Sync.normalizeCompanyKey(j.company)];
    const isQueuedIntel = (state.mobileRequests.intel_urls || []).includes(Sync.normalizeUrl(j.url));
    const ageDays = daysSince(j.applied_at || j.updated_at);
    const ghosted = j.status === "applied" && ageDays >= 30;

    let quickMove = "";
    if (j.status === "applied") {
      quickMove = `<button data-move="interview" data-key="${esc(key)}" type="button" class="rounded border border-zinc-200 bg-zinc-50 px-1.5 py-0.5 text-[10.5px] font-medium text-zinc-700 hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-200">→ Interview</button>`;
    } else if (j.status === "interview") {
      quickMove = `
        <button data-move="archived" data-key="${esc(key)}" type="button" class="rounded border border-zinc-200 bg-zinc-50 px-1.5 py-0.5 text-[10.5px] font-medium text-zinc-600 hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-300">Archive</button>
        <button data-move="offer" data-key="${esc(key)}" type="button" class="rounded border border-zinc-200 bg-zinc-50 px-1.5 py-0.5 text-[10.5px] font-medium text-zinc-700 hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-200">→ Offer</button>`;
    }

    return `
      <div data-job-key="${esc(key)}" class="cursor-pointer rounded-lg border border-zinc-200 bg-white p-3 shadow-2xs transition hover:border-zinc-300 dark:border-zinc-800 dark:bg-zinc-900 dark:hover:border-zinc-700">
        <div class="flex items-center justify-between gap-2">
          <div class="flex min-w-0 items-center gap-1.5 text-[11.5px] text-zinc-500">
            ${platformIconHtml(j.platform)}
            <span class="truncate">${esc(j.company || "Unknown")}</span>
          </div>
          ${j.score ? `<span class="rounded bg-zinc-100 px-1.5 py-0.5 font-mono text-[10px] font-medium text-zinc-600 dark:bg-zinc-800 dark:text-zinc-300">${Number(j.score)}</span>` : ""}
        </div>
        <div class="mt-1 text-[13px] font-semibold leading-snug text-zinc-900 dark:text-zinc-100">${esc(j.title)}</div>
        <div class="mt-2 flex flex-wrap items-center gap-1">
          ${j.portal_stage ? statusBadgeHtml(j.portal_stage, j.status) : ""}
          ${coRev ? companyVerdictBadgeHtml(coRev) : ""}
          ${ghosted ? `<span class="inline-flex items-center rounded border border-rose-200 bg-rose-50 px-1.5 py-0.5 text-[10.5px] font-medium text-rose-700 dark:border-rose-800/80 dark:bg-rose-950 dark:text-rose-200">Ghosted (${ageDays}d)</span>` : ""}
          ${j.interview_at ? `<span class="inline-flex items-center rounded border border-sky-200 bg-sky-50 px-1.5 py-0.5 font-mono text-[10.5px] font-medium text-sky-700 dark:border-sky-800/80 dark:bg-sky-950 dark:text-sky-200">${esc(formatLocalTime(j.interview_at))}</span>` : ""}
          ${j.salary ? `<span class="inline-flex items-center rounded border border-emerald-200 bg-emerald-50 px-1.5 py-0.5 text-[10.5px] font-medium text-emerald-700 dark:border-emerald-800/80 dark:bg-emerald-950 dark:text-emerald-200">${esc(j.salary)}</span>` : ""}
          ${intel && intel.ghostRisk ? `<span class="inline-flex items-center rounded border border-rose-200 bg-rose-50 px-1.5 py-0.5 text-[10.5px] font-medium text-rose-700 dark:border-rose-800/80 dark:bg-rose-950 dark:text-rose-200">Ghost Risk</span>` : ""}
          ${isQueuedIntel ? `<span class="inline-flex items-center rounded border border-amber-200 bg-amber-50 px-1.5 py-0.5 text-[10.5px] font-medium text-amber-800 dark:border-amber-800/80 dark:bg-amber-950 dark:text-amber-200">Intel Queued</span>` : ""}
        </div>
        ${quickMove ? `<div class="mt-2.5 flex flex-wrap gap-1.5" data-stop="1">${quickMove}</div>` : ""}
      </div>`;
  }

  function renderTracker() {
    const baseTracked = state.jobs.filter((j) => !["new", "skipped", "failed"].includes(j.status));
    const focuses = [
      ["all", "All"],
      ["active30", "Active ≤30d"],
      ["hr", "HR Progress"],
      ["upd7", "Updated 7d"],
    ];
    $("trackerFocusPills").innerHTML = focuses
      .map(
        ([k, lbl]) =>
          `<button data-focus="${k}" type="button" class="inline-flex shrink-0 items-center whitespace-nowrap rounded-md border px-2.5 py-1 text-[11.5px] font-medium transition ${
            state.filters.trackerFocus === k
              ? "border-zinc-900 bg-zinc-900 text-white dark:border-zinc-100 dark:bg-zinc-100 dark:text-zinc-950"
              : "border-zinc-200 bg-zinc-50 text-zinc-600 hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-300"
          }">${lbl}</button>`
      )
      .join("");
    $("trackerFocusPills").querySelectorAll("[data-focus]").forEach((b) => {
      b.addEventListener("click", () => {
        state.filters.trackerFocus = b.getAttribute("data-focus");
        renderTracker();
      });
    });

    const stages = ["all", "applied", "interview", "offer", "rejected", "archived", "shortlisted"];
    const counts = { all: baseTracked.length };
    for (const s of stages.slice(1)) counts[s] = state.jobs.filter((j) => j.status === s).length;
    $("trackerStagePills").innerHTML = stages
      .map(
        (s) =>
          `<button data-stage="${s}" type="button" class="inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-md border px-2.5 py-1 text-[11px] font-medium transition ${
            state.filters.trackerStage === s
              ? "border-zinc-800 bg-zinc-800 text-white dark:border-zinc-200 dark:bg-zinc-200 dark:text-zinc-950"
              : "border-zinc-200 bg-white text-zinc-600 hover:bg-zinc-50 dark:border-zinc-800 dark:bg-zinc-900 dark:text-zinc-400"
          }"><span>${s[0].toUpperCase() + s.slice(1)}</span><span class="font-mono opacity-75">${counts[s] || 0}</span></button>`
      )
      .join("");
    $("trackerStagePills").querySelectorAll("[data-stage]").forEach((b) => {
      b.addEventListener("click", () => {
        state.filters.trackerStage = b.getAttribute("data-stage");
        renderTracker();
      });
    });

    const q = state.filters.trackerSearch.trim().toLowerCase();
    let list = baseTracked.filter((j) => {
      if (state.filters.trackerStage !== "all" && j.status !== state.filters.trackerStage) return false;
      if (state.filters.trackerPlatform !== "all" && String(j.platform || "").toLowerCase() !== state.filters.trackerPlatform) return false;
      if (state.filters.trackerFocus === "active30" && daysSince(j.applied_at || j.updated_at) > 30) return false;
      if (state.filters.trackerFocus === "hr" && j.status !== "interview" && j.status !== "offer" && Sync.cloudStagePriority(j.portal_stage) < 1) return false;
      if (state.filters.trackerFocus === "upd7" && daysSince(j.updated_at) > 7) return false;
      if (q) {
        const hay = `${j.title} ${j.company} ${j.portal_stage} ${j.notes} ${j.location}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    if (state.filters.trackerSort === "hr") {
      list.sort((a, b) => Sync.cloudStagePriority(b.portal_stage) - Sync.cloudStagePriority(a.portal_stage) || String(b.updated_at || "").localeCompare(String(a.updated_at || "")));
    } else if (state.filters.trackerSort === "applied") {
      list.sort((a, b) => String(b.applied_at || b.updated_at || "").localeCompare(String(a.applied_at || a.updated_at || "")));
    } else {
      list.sort((a, b) => String(b.updated_at || "").localeCompare(String(a.updated_at || "")));
    }

    $("trackerCountText").textContent = `${list.length} / ${baseTracked.length}`;

    const isBoard = state.trackerMode === "board";
    $("trackerBoardWrap").classList.toggle("hidden", !isBoard);
    $("trackerListWrap").classList.toggle("hidden", isBoard);
    $("modeBoardBtn").className = isBoard
      ? "rounded bg-white px-2.5 text-xs font-medium text-zinc-900 shadow-2xs dark:bg-zinc-800 dark:text-zinc-100"
      : "rounded px-2.5 text-xs font-medium text-zinc-500 hover:text-zinc-800 dark:text-zinc-400";
    $("modeTableBtn").className = !isBoard
      ? "rounded bg-white px-2.5 text-xs font-medium text-zinc-900 shadow-2xs dark:bg-zinc-800 dark:text-zinc-100"
      : "rounded px-2.5 text-xs font-medium text-zinc-500 hover:text-zinc-800 dark:text-zinc-400";

    if (isBoard) {
      const cols = [
        { id: "applied", label: "Applied", dot: "bg-zinc-400" },
        { id: "interview", label: "Interview", dot: "bg-sky-500" },
        { id: "offer", label: "Offer", dot: "bg-emerald-500" },
        { id: "rejected", label: "Rejected", dot: "bg-rose-500" },
      ];
      $("trackerBoardWrap").innerHTML = cols
        .map((c) => {
          const items = list.filter((j) => j.status === c.id);
          return `
            <div class="flex flex-col gap-2.5 rounded-xl border border-zinc-200 bg-zinc-50/70 p-2.5 dark:border-zinc-800 dark:bg-zinc-950/40">
              <div class="flex items-center justify-between px-1">
                <div class="flex items-center gap-1.5 text-xs font-semibold text-zinc-800 dark:text-zinc-200">
                  <span class="h-1.5 w-1.5 rounded-full ${c.dot}"></span>
                  <span>${c.label}</span>
                </div>
                <span class="rounded bg-zinc-200/70 px-1.5 py-0.5 font-mono text-[10.5px] font-medium text-zinc-600 dark:bg-zinc-800 dark:text-zinc-300">${items.length}</span>
              </div>
              <div class="flex flex-col gap-2">
                ${
                  items.length
                    ? items.slice(0, 30).map(renderKanbanCardHtml).join("")
                    : `<div class="rounded-lg border border-dashed border-zinc-200 py-8 text-center text-xs text-zinc-400 dark:border-zinc-800">No jobs</div>`
                }
              </div>
            </div>`;
        })
        .join("");
      bindCardInteractions($("trackerBoardWrap"));
    } else {
      if (!list.length) {
        $("trackerListWrap").innerHTML = `<div class="p-8 text-center text-xs text-zinc-500">No applications match this filter.</div>`;
        return;
      }
      $("trackerListWrap").innerHTML = `<div class="divide-y divide-zinc-100 dark:divide-zinc-800">${list
        .slice(0, 100)
        .map((j) => {
          const key = Sync.jobKey(j);
          const coRev = state.companyReviews[Sync.normalizeCompanyKey(j.company)];
          return `
            <div data-job-key="${esc(key)}" class="flex cursor-pointer flex-col gap-2 px-3.5 py-3 transition hover:bg-zinc-50 dark:hover:bg-zinc-800/40 sm:flex-row sm:items-center sm:justify-between sm:gap-3 sm:px-4">
              <div class="flex min-w-0 flex-1 items-start gap-2.5 sm:items-center">
                <div class="mt-0.5 shrink-0 sm:mt-0">${platformIconHtml(j.platform)}</div>
                <div class="min-w-0 flex-1">
                  <div class="flex items-center justify-between gap-2">
                    <div class="truncate text-[13px] font-semibold text-zinc-900 dark:text-zinc-100">${esc(j.title)}</div>
                    <span class="shrink-0 font-mono text-[10.5px] text-zinc-400 sm:hidden">${esc((j.updated_at || j.applied_at || "").slice(0, 10))}</span>
                  </div>
                  <div class="mt-0.5 truncate text-xs text-zinc-500">${esc(j.company)}${j.location ? ` · ${esc(j.location)}` : ""}</div>
                </div>
              </div>
              <div class="flex flex-wrap items-center gap-1.5 pl-6 sm:shrink-0 sm:justify-end sm:pl-0">
                ${statusBadgeHtml(j.portal_stage || j.status, j.status)}
                ${coRev ? companyVerdictBadgeHtml(coRev) : ""}
                ${j.salary ? `<span class="inline-flex items-center rounded border border-emerald-200 bg-emerald-50 px-1.5 py-0.5 text-[10.5px] font-medium text-emerald-700 dark:border-emerald-800/80 dark:bg-emerald-950 dark:text-emerald-200">${esc(j.salary)}</span>` : ""}
                <span class="hidden font-mono text-[11px] text-zinc-400 sm:inline">${esc(formatLocalTime(j.updated_at || j.applied_at))}</span>
              </div>
            </div>`;
        })
        .join("")}</div>`;
      bindCardInteractions($("trackerListWrap"));
    }
  }

  function renderQueue() {
    const baseQueue = state.jobs.filter((j) => j.status === "new" || j.status === "shortlisted");
    const q = state.filters.queueSearch.trim().toLowerCase();
    const list = baseQueue
      .filter((j) => {
        if (state.filters.queuePlatform !== "all" && String(j.platform || "").toLowerCase() !== state.filters.queuePlatform) return false;
        if (state.filters.queueHideGhost) {
          const intel = Sync.parseIntel(j.intel_json);
          if (intel && intel.ghostRisk) return false;
        }
        if (q) {
          const hay = `${j.title} ${j.company} ${j.location} ${j.match_reason}`.toLowerCase();
          if (!hay.includes(q)) return false;
        }
        return true;
      })
      .sort((a, b) => (b.status === "shortlisted" ? 1 : 0) - (a.status === "shortlisted" ? 1 : 0) || Number(b.score || 0) - Number(a.score || 0));

    $("queueCountText").textContent = `${list.length} / ${baseQueue.length} jobs in queue`;
    const wrap = $("queueJobList");
    if (!list.length) {
      wrap.innerHTML = `<div class="p-8 text-center text-xs text-zinc-500">Queue empty. Click <b>Trigger Search Jobs</b> to search from Desktop.</div>`;
      return;
    }

    wrap.innerHTML = `<div class="divide-y divide-zinc-100 dark:divide-zinc-800">${list
      .slice(0, 100)
      .map((j) => {
        const key = Sync.jobKey(j);
        const intel = Sync.parseIntel(j.intel_json);
        const isQueuedIntel = (state.mobileRequests.intel_urls || []).includes(Sync.normalizeUrl(j.url));
        return `
          <div data-job-key="${esc(key)}" class="flex cursor-pointer flex-col gap-2 px-4 py-3 transition hover:bg-zinc-50 dark:hover:bg-zinc-800/40 sm:flex-row sm:items-center sm:justify-between">
            <div class="min-w-0 flex-1">
              <div class="flex flex-wrap items-center gap-1.5">
                ${platformIconHtml(j.platform)}
                <span class="text-[13px] font-semibold text-zinc-900 dark:text-zinc-100">${esc(j.title)}</span>
                ${j.status === "shortlisted" ? statusBadgeHtml("Shortlisted", "shortlisted") : ""}
                ${j.score ? `<span class="rounded bg-zinc-100 px-1.5 py-0.5 font-mono text-[10px] font-medium text-zinc-600 dark:bg-zinc-800 dark:text-zinc-300">${Number(j.score)}</span>` : ""}
                ${intel && intel.ghostRisk ? `<span class="rounded border border-rose-200 bg-rose-50 px-1.5 py-0.5 text-[10px] font-medium text-rose-700 dark:border-rose-800 dark:bg-rose-950 dark:text-rose-200">Ghost Risk</span>` : ""}
                ${isQueuedIntel ? `<span class="rounded border border-amber-200 bg-amber-50 px-1.5 py-0.5 text-[10px] font-medium text-amber-800 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-200">Intel Queued</span>` : ""}
              </div>
              <div class="mt-0.5 truncate text-xs text-zinc-500">
                ${esc(j.company)}${j.location ? ` · ${esc(j.location)}` : ""}${j.salary ? ` · ${esc(j.salary)}` : ""}
              </div>
            </div>
            <div class="flex shrink-0 items-center gap-1.5" data-stop="1">
              <button data-act="shortlist" data-key="${esc(key)}" type="button" class="inline-flex h-7 items-center rounded-md border border-zinc-200 bg-white px-2.5 text-xs font-medium text-zinc-700 hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-200">Shortlist</button>
              <button data-act="intel" data-key="${esc(key)}" type="button" class="inline-flex h-7 items-center rounded-md border border-zinc-200 bg-white px-2.5 text-xs font-medium text-zinc-700 hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-200">Intel</button>
              <button data-act="skip" data-key="${esc(key)}" type="button" class="inline-flex h-7 items-center rounded-md border border-zinc-200 bg-white px-2 text-xs font-medium text-zinc-500 hover:bg-rose-50 hover:text-rose-700 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-400">Skip</button>
              <a href="${esc(j.url)}" target="_blank" rel="noopener noreferrer" class="inline-flex h-7 items-center rounded-md bg-zinc-900 px-2.5 text-xs font-medium text-white hover:bg-zinc-800 dark:bg-zinc-100 dark:text-zinc-950">Open &nearr;</a>
            </div>
          </div>`;
      })
      .join("")}</div>`;
    bindCardInteractions(wrap);
  }

  function bindCardInteractions(container) {
    container.querySelectorAll("[data-job-key]").forEach((card) => {
      card.addEventListener("click", (e) => {
        if (e.target.closest("[data-stop]")) return;
        const key = card.getAttribute("data-job-key");
        const job = state.jobs.find((j) => Sync.jobKey(j) === key);
        if (job) openJobSheet(job);
      });
    });
    container.querySelectorAll("[data-move]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const targetStatus = btn.getAttribute("data-move");
        const key = btn.getAttribute("data-key");
        const job = state.jobs.find((j) => Sync.jobKey(j) === key);
        if (!job) return;
        job.status = targetStatus;
        job.updated_at = Sync.utcNowIso();
        job._mobile_edited = true;
        showToast(`Moved to ${targetStatus}`);
        scheduleAutoSync(2000);
        renderAll();
      });
    });
    container.querySelectorAll("[data-act]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const act = btn.getAttribute("data-act");
        const key = btn.getAttribute("data-key");
        const job = state.jobs.find((j) => Sync.jobKey(j) === key);
        if (!job) return;
        if (act === "shortlist") {
          job.status = "shortlisted";
          job.updated_at = Sync.utcNowIso();
          job._mobile_edited = true;
          showToast("Added to Shortlisted");
          scheduleAutoSync(2000);
          renderAll();
        } else if (act === "skip") {
          job.status = "skipped";
          job.updated_at = Sync.utcNowIso();
          job._mobile_edited = true;
          showToast("Skipped job");
          scheduleAutoSync(2000);
          renderAll();
        } else if (act === "intel") {
          queueRemoteIntel(job);
        }
      });
    });
  }

  // ---------------- Detail Slide-Over Drawer ----------------

  function openJobSheet(job) {
    state.selectedJobKey = Sync.jobKey(job);
    $("sheetTitle").textContent = job.title || "";
    $("sheetCompany").textContent = `${job.company || ""}${job.location ? ` · ${job.location}` : ""}`;
    $("sheetBadges").innerHTML = [
      platformBadgeHtml(job.platform),
      job.portal_stage ? statusBadgeHtml(job.portal_stage, job.status) : statusBadgeHtml(job.status, job.status),
      job.salary ? `<span class="inline-flex items-center rounded border border-emerald-200 bg-emerald-50 px-1.5 py-0.5 text-[10.5px] font-medium text-emerald-700 dark:border-emerald-800/80 dark:bg-emerald-950 dark:text-emerald-200">${esc(job.salary)}</span>` : "",
    ].join("");
    $("sheetOpenLink").href = job.url || "#";
    $("sheetStatusSelect").value = job.status || "new";
    $("sheetInterviewAt").value = (job.interview_at || "").slice(0, 16);
    $("sheetInterviewLink").value = job.interview_link || "";
    $("sheetHrName").value = job.hr_name || "";
    $("sheetNotes").value = job.notes || "";
    $("sheetDesc").textContent = job.description || "No job description saved yet.";

    const intel = Sync.parseIntel(job.intel_json);
    const intelBox = $("sheetIntelBox");
    if (intel) {
      const parts = [];
      if (intel.applicants_count) parts.push(`Applicants: <b>${esc(intel.applicants_count)}</b>`);
      if (intel.posted_text) parts.push(`Posted: <b>${esc(intel.posted_text)}</b>`);
      if (intel.ghostRisk) parts.push(`<span class="font-semibold text-rose-600">Ghost Risk</span>`);
      const sigs = Array.isArray(intel.signals) && intel.signals.length
        ? `<div class="mt-2 flex flex-wrap gap-1">${intel.signals.map((s) => `<span class="rounded border border-zinc-200 bg-white px-1.5 py-0.5 text-[10.5px] text-zinc-700 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-300">${esc(s)}</span>`).join("")}</div>`
        : "";
      intelBox.innerHTML = `<div class="mb-1 font-semibold text-zinc-800 dark:text-zinc-200">Job Intel Report</div><div class="text-zinc-600 dark:text-zinc-400">${parts.join(" · ") || "Intel data available."}</div>${sigs}`;
    } else {
      const isQueued = (state.mobileRequests.intel_urls || []).includes(Sync.normalizeUrl(job.url));
      intelBox.innerHTML = `<div class="mb-1 font-semibold text-zinc-800 dark:text-zinc-200">Job Intel Report</div><div class="text-zinc-500">${
        isQueued ? "Queued for Desktop Fetch Intel." : "No Intel yet. Click Fetch Intel (Desktop) above."
      }</div>`;
    }

    // Company Due Diligence card (exact Desktop parity, monochrome SVGs, zero emojis)
    const coKey = Sync.normalizeCompanyKey(job.company);
    const coRev = state.companyReviews[coKey];
    const coBox = $("sheetCompanyBox");
    const chkSvg = '<svg class="ico ico-sm mt-0.5 text-emerald-600 dark:text-emerald-400" viewBox="0 0 24 24"><polyline points="20 6 9 17 4 12"/></svg>';
    const warnSvg = '<svg class="ico ico-sm mt-0.5 text-rose-600 dark:text-rose-300" viewBox="0 0 24 24"><path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>';
    if (coRev) {
      const parts = [];
      if (coRev.salary_estimate && coRev.salary_estimate.range) {
        parts.push(`<div class="mt-2 flex items-center justify-between gap-2 rounded-md border border-emerald-200 bg-emerald-50 px-2.5 py-1.5 text-[11px] dark:border-emerald-800/80 dark:bg-emerald-950"><span class="font-medium text-emerald-800 dark:text-emerald-200">Est. Salary: <span class="font-mono font-semibold">${esc(coRev.salary_estimate.range)}</span></span><span class="truncate text-[10.5px] text-emerald-700 dark:text-emerald-300">${esc(coRev.salary_estimate.source || "")}</span></div>`);
      }
      if ((coRev.green_flags || []).length) {
        parts.push(`<div class="mt-2 flex flex-col gap-1">${coRev.green_flags.map((g) => `<div class="flex items-start gap-1.5 text-zinc-700 dark:text-zinc-300">${chkSvg}<span>${esc(g)}</span></div>`).join("")}</div>`);
      }
      if ((coRev.red_flags || []).length) {
        parts.push(`<div class="mt-2 flex flex-col gap-1">${coRev.red_flags.map((r) => `<div class="flex items-start gap-1.5 text-rose-700 dark:text-rose-300">${warnSvg}<span>${esc(r)}</span></div>`).join("")}</div>`);
      }
      if ((coRev.sources || []).length) {
        parts.push(`<div class="mt-2 flex flex-col gap-1.5">${coRev.sources.map((s) => `<a href="${esc(s.url)}" target="_blank" rel="noopener noreferrer" class="flex items-center justify-between gap-2 rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-[11px] hover:border-zinc-300 dark:border-zinc-800 dark:bg-zinc-900"><div class="min-w-0"><div class="font-medium text-zinc-800 dark:text-zinc-200">${esc(s.name)}${s.rating ? ` · ${Number(s.rating).toFixed(1)}/5` : ""}</div><div class="truncate text-[10.5px] text-zinc-500">${esc(s.snippet || s.url)}</div></div><span class="shrink-0 font-mono text-zinc-400">&nearr;</span></a>`).join("")}</div>`);
      }
      coBox.innerHTML = `<div class="flex flex-wrap items-center justify-between gap-2"><div class="flex items-center gap-2"><span class="font-semibold text-zinc-800 dark:text-zinc-200">Company Due Diligence</span>${companyVerdictBadgeHtml(coRev)}</div><span class="font-mono text-[10.5px] text-zinc-400">Score ${Number(coRev.score || 0)}/100</span></div>${parts.join("")}`;
    } else {
      const coQueued = (state.mobileRequests.company_names || []).some((n) => n.toLowerCase() === String(job.company || "").toLowerCase());
      coBox.innerHTML = `<div class="mb-1 font-semibold text-zinc-800 dark:text-zinc-200">Company Due Diligence</div><div class="text-zinc-500">${
        coQueued ? "Queued for Desktop Company Check." : "Not checked yet. Click Check Company above to scan public reviews & salary range."
      }</div>`;
    }

    $("detailSheet").classList.remove("hidden");
  }

  function closeJobSheet() {
    $("detailSheet").classList.add("hidden");
    state.selectedJobKey = null;
  }

  function saveJobSheet() {
    const job = state.jobs.find((j) => Sync.jobKey(j) === state.selectedJobKey);
    if (!job) return;
    job.status = $("sheetStatusSelect").value;
    job.interview_at = $("sheetInterviewAt").value;
    job.interview_link = $("sheetInterviewLink").value.trim();
    job.hr_name = $("sheetHrName").value.trim();
    job.notes = $("sheetNotes").value;
    job.updated_at = Sync.utcNowIso();
    job._mobile_edited = true;
    closeJobSheet();
    showToast("Saved & syncing...");
    scheduleAutoSync(2000);
    renderAll();
  }

  // ---------------- Modal Helper ----------------

  function openModal(title, bodyHtml, buttons) {
    $("modalTitle").textContent = title;
    $("modalBody").innerHTML = bodyHtml;
    const footer = $("modalFooter");
    footer.innerHTML = "";
    for (const b of buttons || []) {
      const el = document.createElement("button");
      el.type = "button";
      el.className = b.cls;
      el.textContent = b.label;
      el.addEventListener("click", b.onClick);
      footer.appendChild(el);
    }
    $("appModal").classList.remove("hidden");
    $("appModal").classList.add("flex");
  }

  function closeModal() {
    $("appModal").classList.add("hidden");
    $("appModal").classList.remove("flex");
  }

  function openOAuthGuideModal(errDetail = "") {
    const origin = window.location.origin;
    openModal(
      "Google OAuth Web Client ID",
      `${errDetail ? `<div class="mb-2.5 rounded border border-rose-200 bg-rose-50 px-2 py-1 font-mono text-[11px] text-rose-700 dark:border-rose-800 dark:bg-rose-950 dark:text-rose-200">${esc(errDetail)}</div>` : ""}
      <ol class="mb-3 list-decimal space-y-1.5 pl-4">
        <li>Open <b>Google Cloud Console → Credentials</b> in the <b>same Project as Desktop</b>.</li>
        <li>Create <b>OAuth client ID → Web application</b>.</li>
        <li>Add Authorized JavaScript origin: <code class="rounded bg-zinc-100 px-1.5 py-0.5 font-mono text-[11px] dark:bg-zinc-800">${esc(origin)}</code></li>
      </ol>
      <input id="modalClientIdInput" type="text" placeholder="xxxx.apps.googleusercontent.com" value="${esc(getClientId())}" class="h-8 w-full rounded-md border border-zinc-200 bg-white px-2.5 font-mono text-xs dark:border-zinc-700 dark:bg-zinc-950" />`,
      [
        {
          label: "Copy Origin",
          cls: "inline-flex h-8 items-center rounded-md border border-zinc-200 bg-white px-2.5 text-xs font-medium text-zinc-700 hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-200",
          onClick: () => {
            navigator.clipboard && navigator.clipboard.writeText(origin);
            showToast(`Copied ${origin}`);
          },
        },
        {
          label: "Save & Sign In",
          cls: "inline-flex h-8 items-center rounded-md bg-zinc-900 px-3 text-xs font-medium text-white hover:bg-zinc-800 dark:bg-zinc-100 dark:text-zinc-950",
          onClick: () => {
            const val = ($("modalClientIdInput") && $("modalClientIdInput").value || "").trim();
            localStorage.setItem("ja_web_oauth_client_id", val);
            if ($("oauthClientIdInput")) $("oauthClientIdInput").value = val;
            closeModal();
            startGoogleSignIn();
          },
        },
      ]
    );
  }

  // ---------------- Local ZIP Import/Export & Fictional Demo Data ----------------

  async function importLocalZip(file) {
    try {
      const buf = new Uint8Array(await file.arrayBuffer());
      const parsed = await Sync.parseSnapshotZip(window.JSZip, buf);
      state.originalZipBytes = buf;
      state.manifest = parsed.manifest || {};
      state.profile = parsed.profile || {};
      state.profileId = parsed.profileId || "default";
      state.profileName = parsed.profileName || state.profileId;
      state.jobs = parsed.jobs;
      state.jobsPath = parsed.jobsPath;
      state.events = parsed.events;
      state.eventsPath = parsed.eventsPath;
      state.mobileRequests = parsed.mobileRequests;
      saveLocalCache();
      setSyncPill("ok", "Local ZIP");
      showToast(`Loaded ${state.jobs.length} jobs from ${file.name}`);
      renderAll();
    } catch (err) {
      showToast(`Failed to read ZIP: ${err.message || err}`);
    }
  }

  async function exportCurrentZip() {
    try {
      const { bytes } = await Sync.repackSnapshotZip(window.JSZip, state.originalZipBytes, state);
      const blob = new Blob([bytes], { type: "application/zip" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = state.activeFileName || "jobauto-cloud-sync-v1.zip";
      a.click();
      URL.revokeObjectURL(a.href);
    } catch (err) {
      showToast(`Export failed: ${err.message || err}`);
    }
  }

  function loadDemoData() {
    const now = Sync.utcNowIso();
    state.profileId = "demo";
    state.profileName = "Demo Candidate";
    state.manifest = { profile_id: "demo", device: "Demo-Desktop", synced_at: now, desktop_heartbeat_at: now };
    state.jobs = [
      {
        platform: "jobstreet",
        external_id: "demo-1001",
        title: "Senior Backend Engineer (Python)",
        company: "Acme Cloud Systems",
        location: "Jakarta (Hybrid)",
        salary: "Rp 20–28jt",
        url: "https://example.com/jobs/demo-1001",
        score: 94,
        status: "interview",
        portal_stage: "Gmail: Technical Interview Invitation",
        applied_at: now,
        updated_at: now,
        interview_at: "2026-12-05T10:00",
        interview_link: "https://meet.example.com/demo-room",
        hr_name: "Alex (Recruiter)",
        notes: "Sample interview note: review API design & system architecture.",
        intel_json: JSON.stringify({ applicants_count: "28", posted_text: "3 days ago", posted_days: 3, signals: ["Active Hiring", "Fast Response"] }),
      },
      {
        platform: "linkedin",
        external_id: "demo-1002",
        title: "Fullstack Software Engineer",
        company: "Northstar FinTech",
        location: "Remote",
        salary: "Rp 18–25jt",
        url: "https://example.com/jobs/demo-1002",
        score: 89,
        status: "applied",
        portal_stage: "Viewed by HR",
        applied_at: now,
        updated_at: now,
        notes: "Sample note: portfolio link sent.",
        intel_json: JSON.stringify({ applicants_count: "64", posted_text: "8 days ago", posted_days: 8, signals: ["Verified Employer"] }),
      },
      {
        platform: "glints",
        external_id: "demo-1003",
        title: "Product Engineer (TypeScript)",
        company: "KopiKoding Labs",
        location: "Remote",
        salary: "Rp 15–22jt",
        url: "https://example.com/jobs/demo-1003",
        score: 91,
        status: "new",
        discovered_at: now,
        updated_at: now,
        intel_json: JSON.stringify({ applicants_count: "11", posted_text: "2 days ago", posted_days: 2, signals: ["Low Competition", "Remote"] }),
      },
    ];
    state.events = [
      {
        title: "Senior Backend Engineer (Python)",
        company: "Acme Cloud Systems",
        platform: "jobstreet",
        old_status: "applied",
        new_status: "interview",
        new_stage: "Gmail: Technical Interview Invitation",
        seen: 0,
        created_at: now,
      },
    ];
    state.companyReviews = {
      acmecloudsystems: {
        company: "Acme Cloud Systems",
        company_key: "acmecloudsystems",
        verdict: "green",
        score: 84,
        rating: 4.2,
        review_count: 48,
        has_external: true,
        salary_estimate: { range: "Rp 18–26 jt", source: "Glassdoor", url: "https://example.com/reviews/acme" },
        green_flags: ["Public reviews praise work-life balance & work environment", "Transparent salary & hybrid policy"],
        red_flags: [],
        sources: [{ name: "Glassdoor", rating: 4.2, reviews: 48, url: "https://example.com/reviews/acme", snippet: "Great engineering culture and competitive compensation." }],
        checked_at: now,
      },
    };
    saveLocalCache();
    setSyncPill("ok", "Demo Mode");
    showToast("Demo data loaded");
    renderAll();
  }

  // ---------------- Tab Navigation & Event Wiring ----------------

  function switchTab(tab) {
    state.activeTab = tab;
    if ($("viewTitle")) $("viewTitle").textContent = VIEW_TITLES[tab] || "Job-Auto";
    document.querySelectorAll(".tab-view").forEach((el) => {
      el.classList.toggle("hidden", el.id !== `view-${tab}`);
    });
    document.querySelectorAll(".nav-btn").forEach((btn) => {
      btn.classList.toggle("nav-active", btn.getAttribute("data-tab") === tab);
    });
    document.querySelectorAll(".mob-nav-btn").forEach((btn) => {
      const act = btn.getAttribute("data-tab") === tab;
      btn.className = act
        ? "mob-nav-btn flex flex-col items-center justify-center gap-0.5 py-2 text-[11px] font-semibold text-zinc-950 dark:text-zinc-100"
        : "mob-nav-btn flex flex-col items-center justify-center gap-0.5 py-2 text-[11px] font-medium text-zinc-500 dark:text-zinc-400";
    });
    closeSidebar();
    renderHeader();
  }

  function wireEvents() {
    $("openSidebarBtn").addEventListener("click", openSidebar);
    $("sidebarBackdrop").addEventListener("click", closeSidebar);

    document.querySelectorAll("[data-tab]").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.getAttribute("data-tab")));
    });
    $("sideAccountBtn").addEventListener("click", () => switchTab("setup"));

    $("syncPill").addEventListener("click", () => {
      if (hasValidToken()) {
        if (state.dirty) pushCurrentSnapshot();
        else refreshDriveSnapshots(false);
      } else {
        switchTab("setup");
      }
    });

    $("topSignInBtn").addEventListener("click", startGoogleSignIn);
    $("heroSignInBtn").addEventListener("click", startGoogleSignIn);
    $("signInBtn").addEventListener("click", startGoogleSignIn);
    $("syncNowBtn").addEventListener("click", () => (state.dirty ? pushCurrentSnapshot() : refreshDriveSnapshots(false)));
    $("signOutBtn").addEventListener("click", () => {
      state.accessToken = "";
      state.tokenExpiresAt = 0;
      state.user = null;
      try { sessionStorage.removeItem("ja_web_oauth_session"); } catch (_) {}
      clearInterval(state.pollTimer);
      setSyncPill("", "Offline");
      renderAll();
      showToast("Signed out");
    });

    $("topRemoteSyncBtn").addEventListener("click", triggerRemoteSync);
    $("sideRemoteSyncBtn").addEventListener("click", triggerRemoteSync);
    $("remoteSyncBtn").addEventListener("click", triggerRemoteSync);
    $("sideRemoteSearchBtn").addEventListener("click", openRemoteSearchModal);
    $("remoteSearchBtn").addEventListener("click", openRemoteSearchModal);
    $("queueRemoteSearchBtn").addEventListener("click", openRemoteSearchModal);

    $("heroDemoBtn").addEventListener("click", loadDemoData);
    $("loadDemoBtn").addEventListener("click", loadDemoData);
    $("heroImportBtn").addEventListener("click", () => $("zipFileInput").click());
    $("importZipBtn").addEventListener("click", () => $("zipFileInput").click());
    $("exportZipBtn").addEventListener("click", exportCurrentZip);
    $("zipFileInput").addEventListener("change", (e) => {
      const f = e.target.files && e.target.files[0];
      if (f) importLocalZip(f);
      e.target.value = "";
    });
    $("clearCacheBtn").addEventListener("click", () => {
      localStorage.removeItem(cacheKey(state.profileId));
      state.jobs = [];
      state.events = [];
      state.dirty = false;
      renderAll();
      showToast("Local cache cleared");
    });

    $("profileSwitcher").addEventListener("change", async (e) => {
      state.profileId = e.target.value || "default";
      localStorage.setItem("ja_web_profile_id", state.profileId);
      if (hasValidToken()) await refreshDriveSnapshots(true);
      else if (loadLocalCache(state.profileId)) renderAll();
    });

    $("markAllSeenBtn").addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      state.events.forEach((ev) => (ev.seen = 1));
      scheduleAutoSync();
      renderStatsAndEvents();
      showToast("Marked all read");
    });

    $("modeBoardBtn").addEventListener("click", () => {
      state.trackerMode = "board";
      localStorage.setItem("ja_web_tracker_mode", "board");
      renderTracker();
    });
    $("modeTableBtn").addEventListener("click", () => {
      state.trackerMode = "list";
      localStorage.setItem("ja_web_tracker_mode", "list");
      renderTracker();
    });

    $("trackerSearch").addEventListener("input", (e) => {
      state.filters.trackerSearch = e.target.value;
      renderTracker();
    });
    $("trackerPlatform").addEventListener("change", (e) => {
      state.filters.trackerPlatform = e.target.value;
      renderTracker();
    });
    $("trackerSort").addEventListener("change", (e) => {
      state.filters.trackerSort = e.target.value;
      renderTracker();
    });
    $("saveTrackerDefaultBtn").addEventListener("click", () => saveDefaultFilters("tracker"));

    $("queueSearch").addEventListener("input", (e) => {
      state.filters.queueSearch = e.target.value;
      renderQueue();
    });
    $("queuePlatform").addEventListener("change", (e) => {
      state.filters.queuePlatform = e.target.value;
      renderQueue();
    });
    $("queueHideGhost").addEventListener("change", (e) => {
      state.filters.queueHideGhost = e.target.checked;
      renderQueue();
    });
    $("saveQueueDefaultBtn").addEventListener("click", () => saveDefaultFilters("queue"));

    $("closeSheetBtn").addEventListener("click", closeJobSheet);
    $("detailSheet").addEventListener("click", (e) => {
      if (e.target === $("detailSheet")) closeJobSheet();
    });
    $("sheetSaveBtn").addEventListener("click", saveJobSheet);
    $("sheetQueueIntelBtn").addEventListener("click", () => {
      const job = state.jobs.find((j) => Sync.jobKey(j) === state.selectedJobKey);
      if (job) queueRemoteIntel(job);
    });
    $("sheetCheckCompanyBtn").addEventListener("click", () => {
      const job = state.jobs.find((j) => Sync.jobKey(j) === state.selectedJobKey);
      if (job) queueRemoteCompanyCheck(job);
    });

    $("toggleThemeBtn").addEventListener("click", () => {
      state.theme = state.theme === "dark" ? "light" : "dark";
      localStorage.setItem("ja_web_theme", state.theme);
      applyTheme();
    });
    $("toggleLangBtn").addEventListener("click", () => {
      state.lang = state.lang === "id" ? "en" : "id";
      localStorage.setItem("ja_web_lang", state.lang);
      applyI18n();
      renderAll();
    });

    $("oauthClientIdInput").value = (localStorage.getItem("ja_web_oauth_client_id") || "").trim();
    $("saveOAuthBtn").addEventListener("click", () => {
      const v = $("oauthClientIdInput").value.trim();
      if (v) localStorage.setItem("ja_web_oauth_client_id", v);
      else localStorage.removeItem("ja_web_oauth_client_id");
      showToast(v ? "Custom Web Client ID saved" : "Using built-in Web Client ID");
    });
    $("openOAuthGuideBtn").addEventListener("click", () => openOAuthGuideModal());
    $("modalCloseBtn").addEventListener("click", closeModal);
    $("appModal").addEventListener("click", (e) => {
      if (e.target === $("appModal")) closeModal();
    });

    window.addEventListener("beforeinstallprompt", (e) => {
      e.preventDefault();
      state.deferredInstallPrompt = e;
      $("installPwaBtn").classList.remove("hidden");
      $("installPwaBtn").classList.add("inline-flex");
    });
    $("installPwaBtn").addEventListener("click", async () => {
      if (!state.deferredInstallPrompt) return;
      state.deferredInstallPrompt.prompt();
      await state.deferredInstallPrompt.userChoice;
      state.deferredInstallPrompt = null;
      $("installPwaBtn").classList.add("hidden");
    });

    document.addEventListener("keydown", (e) => {
      if (e.key !== "Escape") return;
      if (!$("appModal").classList.contains("hidden")) closeModal();
      else if (!$("detailSheet").classList.contains("hidden")) closeJobSheet();
      else if (!$("sidebarBackdrop").classList.contains("hidden")) closeSidebar();
    });

    document.addEventListener("visibilitychange", () => {
      if (!document.hidden && hasValidToken() && !state.dirty) {
        refreshDriveSnapshots(false);
      }
    });
  }

  function boot() {
    applyTheme();
    applyI18n();
    wireEvents();
    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.register("./sw.js").catch(() => {});
    }
    if (loadLocalCache(state.profileId)) {
      loadSavedDefaultFilters();
      setSyncPill("", "Cached");
    }
    renderAll();
    if (restoreSessionToken()) {
      refreshDriveSnapshots(false);
      startBackgroundPolling();
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();
