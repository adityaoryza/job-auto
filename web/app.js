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
      nav_tracker: "Lamaran Saya",
      nav_queue: "Hari Ini · Lamar",
      nav_setup: "Profil & Sync",
      welcome_title: "Hubungkan Google Drive untuk sync dengan Desktop",
      welcome_desc: "Membaca & menggabungkan snapshot appDataFolder privat langsung dari browser. Otomasi berjalan di Desktop saat online.",
      sign_in_google: "Masuk dengan Google",
      try_demo: "Data Demo",
      import_zip: "Buka ZIP Lokal",
      export_zip: "Unduh ZIP",
      clear_cache: "Hapus Cache",
      stat_active: "Aktif ≤30h",
      stat_interview: "Wawancara",
      stat_response: "Respons 30h",
      stat_queue: "Antrean Siap",
      remote_title: "Kontrol Jarak Jauh Desktop",
      remote_sync: "Sync Jarak Jauh",
      remote_search: "Cari Lowongan di Desktop",
      recent_updates: "Pembaruan Terbaru",
      mark_read: "Tandai Dibaca",
      save_default: "Jadikan Default",
      hide_ghost: "Sembunyikan Risiko Ghost",
      sync_now: "Sync Sekarang",
      sign_out: "Keluar",
      active_profile: "Snapshot Profil Aktif",
      oauth_hint: "Otomatis dari konfigurasi deploy. Kosongkan untuk pakai Web Client ID bawaan, atau isi kustom di bawah.",
      oauth_guide_btn: "Panduan Setup OAuth",
      local_tools: "Cache Offline & ZIP Lokal",
      open_job: "Buka Lowongan",
      queue_intel: "Ambil Intel (Desktop)",
      check_company: "Cek Perusahaan",
      interview_date: "Jadwal Wawancara",
      hr_name: "Nama HR / Rekruter",
      interview_link: "Link Meeting / Lokasi",
      notes: "Catatan",
      save_changes: "Simpan Perubahan",
      job_desc: "Deskripsi Lowongan",
      view_tracker: "Lamaran Saya",
      view_queue: "Antrean",
      view_setup: "Profil & Sync",
      mob_tracker: "Lamaran",
      mob_queue: "Antrean",
      mob_setup: "Sync",
      desktop_remote: "Remote Desktop",
      btn_sync: "Sync",
      btn_search: "Cari",
      install_pwa: "Pasang Aplikasi",
      aria_lang: "Ganti bahasa (EN / ID)",
      aria_theme: "Ganti tema terang / gelap",
      aria_menu: "Buka menu",
      aria_close: "Tutup",
      sign_in_short: "Masuk",
      ph_tracker_search: "Cari peran, perusahaan, catatan",
      aria_tracker_search: "Filter lamaran",
      ph_queue_search: "Cari peran, perusahaan, lokasi",
      aria_queue_search: "Filter antrean",
      aria_platform: "Filter platform",
      aria_sort: "Urutkan",
      aria_status: "Status lamaran",
      sort_updated: "Terakhir diperbarui",
      sort_hr: "Progres HR",
      sort_applied: "Terbaru dilamar",
      sort_applied_asc: "Terlama dilamar",
      sort_stage: "Tahap terjauh",
      sort_score: "Skor tertinggi",
      sort_company: "Perusahaan A–Z",
      sort_title: "Judul A–Z",
      sort_match: "Paling cocok",
      sort_newest: "Terbaru ditemukan",
      sort_posted: "Baru diposting",
      sort_applicants: "Pelamar paling sedikit",
      mode_board: "Papan",
      mode_list: "Daftar",
      all_platforms: "Semua platform",
      st_all: "Semua",
      st_new: "Baru",
      st_shortlisted: "Shortlist",
      st_applied: "Dilamar",
      st_interview: "Wawancara",
      st_offer: "Tawaran",
      st_rejected: "Ditolak",
      st_archived: "Diarsipkan",
      st_skipped: "Dilewati",
      f_active30: "Aktif ≤30h",
      f_hr: "Progres HR",
      f_upd7: "Diperbarui 7h",
      setup_desktop_hint: "Perintah berjalan otomatis saat Desktop online (≤20 detik).",
      oauth_title: "Google OAuth Web Client ID",
      ph_oauth: "Otomatis (bawaan) atau tempel Client ID kustom...",
      save: "Simpan",
      ph_hr: "Nama...",
      ph_notes: "Persiapan wawancara, ekspektasi gaji...",
      ph_remote_kw: "Opsional: mis. Backend Python Remote",
      not_synced: "Belum pernah sync.",
      last_sync: "Sync terakhir: {ts} ({dev})",
      not_signed_in: "Belum masuk",
      sign_in_to_sync: "Masuk untuk sync",
      drive_sync: "Google Drive Sync",
      connected: "Terhubung",
      offline: "Offline",
      drive_cloud_sync: "Google Drive Cloud Sync",
      private_free: "Privat & Gratis · appDataFolder",
      private_appdata: "appDataFolder privat",
      default_profile: "Default",
      rail_ready: "{n} siap dilamar",
      rail_tracked: "{n} lamaran dipantau",
      rail_tracker_default: "Lamaran & balasan HR",
      desk_online: "Online",
      desk_idle: "Idle",
      desk_standby: "Siaga",
      desk_just_now: "baru saja",
      desk_mins_ago: "{n} mnt lalu",
      desk_last_seen: "Terakhir aktif {ts}",
      desk_sign_in: "Masuk untuk menghubungkan Drive",
      rail_desk_online: "Desktop online",
      rail_desk_idle: "Desktop idle",
      rail_desk_standby: "Desktop siaga",
      queued: "Antrean: {list}",
      q_sync: "Sync",
      q_search: "Cari",
      q_intel: "{n} Intel",
      no_updates: "Belum ada pembaruan status.",
      no_jobs: "Kosong",
      no_match: "Tidak ada lamaran yang cocok dengan filter ini.",
      queue_count: "{n} / {total} lowongan di antrean",
      queue_empty: "Antrean kosong. Pakai Cari Lowongan di Desktop untuk mencari dari Desktop.",
      act_shortlist: "Shortlist",
      act_intel: "Intel",
      act_skip: "Lewati",
      act_open: "Buka",
      unknown_company: "Tidak diketahui",
      badge_ghosted: "Ghosting ({n}h)",
      badge_ghost_risk: "Risiko Ghost",
      badge_intel_queued: "Intel Diantrekan",
      move_interview: "Wawancara",
      move_archive: "Arsipkan",
      move_offer: "Tawaran",
      toast_moved: "Dipindah ke {s}",
      toast_updated_from: "Diperbarui dari {d}",
      toast_shortlisted: "Ditambahkan ke Shortlist",
      toast_skipped: "Lowongan dilewati",
      intel_title: "Laporan Intel Lowongan",
      intel_insights: "Wawasan",
      ins_reposted_gap: "Diposting ulang: pertama tayang {n} hari sebelum lowongan saat ini ({date})",
      ins_reposted: "Lowongan diposting ulang",
      ins_posted: "Diposting {rel}",
      ins_pressure: "Persaingan pelamar {level}: ~{rate}/hari ({n} pelamar)",
      ins_level_high: "tinggi",
      ins_level_moderate: "sedang",
      ins_level_low: "rendah",
      ins_views: "{views} kali dilihat, {pct}% yang melihat melamar",
      ins_salary_hidden: "Gaji disembunyikan di halaman tapi diketahui: {salary}",
      ins_salary: "Gaji: {salary}",
      ins_recruiter: "Rekruter terakhir aktif {rel}",
      ins_response: "Perusahaan membalas ~{rate}% lamaran",
      ins_urgent: "Butuh segera",
      ins_closes: "Ditutup {rel} ({date})",
      ins_expired: "Lowongan kedaluwarsa {rel}",
      ins_company: "Perusahaan: {bits}",
      ins_employees: "{size} karyawan",
      ins_rating: "Rating perusahaan {rating}/5",
      ins_rating_reviews: "Rating perusahaan {rating}/5 ({n} ulasan)",
      intel_g_timing: "Waktu",
      intel_g_demand: "Peminat",
      intel_g_pay: "Gaji",
      intel_g_role: "Peran",
      intel_g_company: "Perusahaan",
      intel_listed: "Dipasang",
      intel_first_listed: "Pertama dipasang",
      intel_updated: "Diperbarui",
      intel_expires: "Ditutup",
      intel_job_age: "Usia di portal",
      intel_recruiter_active: "Rekruter aktif",
      intel_status: "Status",
      intel_signal: "Sinyal",
      intel_views: "Dilihat",
      intel_per_day: "Pelamar / hari",
      intel_openings: "Posisi dibuka",
      intel_urgent: "Butuh segera",
      intel_early: "Pelamar awal",
      intel_yes: "Ya",
      intel_salary: "Gaji",
      intel_salary_hidden: "Disembunyikan di halaman",
      intel_employment: "Tipe",
      intel_workplace: "Tempat kerja",
      intel_seniority: "Level",
      intel_experience: "Pengalaman",
      intel_years: "{n}+ tahun",
      intel_education: "Pendidikan",
      intel_department: "Departemen",
      intel_classification: "Kategori",
      intel_tags: "Tag",
      intel_size: "Ukuran",
      intel_industry: "Industri",
      intel_rating: "Rating",
      intel_reviews: "Ulasan",
      intel_verified: "Terverifikasi",
      intel_response: "Tingkat respons",
      intel_responsiveness: "Responsivitas",
      intel_advertiser: "Pengiklan",
      intel_company_page: "Halaman perusahaan",
      intel_open: "Buka",
      intel_open_profile: "Buka profil",
      intel_hiring_team: "Tim rekrutmen",
      intel_from: "Sumber: {src}",
      intel_src_embedded: "data halaman",
      intel_src_responses: "respons API portal",
      intel_src_public_api: "API publik",
      intel_reposted: "Diposting ulang",
      intel_hidden_sal_chip: "Gaji tersembunyi {s}",
      intel_applicants_n: "{n} pelamar",
      co_checked: "Dicek {t}",
      co_recommend: "Merekomendasikan",
      co_hq: "Kantor pusat",
      co_founded: "Didirikan",
      co_employees: "Karyawan",
      co_breakdown: "Rincian rating",
      co_profile: "Profil perusahaan",
      intel_applicants: "Pelamar",
      intel_posted: "Diposting",
      intel_available: "Data intel tersedia.",
      intel_queued: "Masuk antrean Ambil Intel di Desktop.",
      intel_none: "Belum ada intel. Klik Ambil Intel (Desktop) di atas.",
      co_title: "Cek Reputasi Perusahaan",
      co_salary: "Estimasi Gaji",
      co_score: "Skor {n}/100",
      co_queued: "Masuk antrean Cek Perusahaan di Desktop.",
      co_none: "Belum dicek. Klik Cek Perusahaan di atas untuk memindai ulasan publik & kisaran gaji.",
      v_green: "Aman",
      v_mixed: "Campuran · Cek",
      v_red: "Waspada",
      v_unknown: "Belum Dinilai",
      no_desc: "Belum ada deskripsi lowongan.",
      toast_saved_syncing: "Tersimpan & sedang sync...",
      cancel: "Batal",
      pill_syncing: "Sinkronisasi...",
      pill_saving: "Menyimpan...",
      pill_synced: "Tersinkron",
      pill_empty: "Terhubung (Kosong)",
      pill_sync_error: "Gagal Sync",
      pill_push_error: "Gagal Simpan",
      pill_saved_offline: "Tersimpan Offline",
      pill_saving_soon: "Segera disimpan...",
      pill_cached: "Cache",
      pill_offline: "Offline",
      pill_demo: "Mode Demo",
      pill_zip: "ZIP Lokal",
      pill_reconnect: "Hubungkan Ulang",
      toast_no_backup: "Belum ada backup di Google Drive. Klik Sync di Desktop dulu.",
      toast_sync_failed: "Sync gagal: {e}",
      toast_push_failed: "Gagal simpan ke Drive: {e}",
      toast_gis_loading: "Google Identity Services masih dimuat, coba lagi dalam 2 detik.",
      toast_signin_failed: "Masuk Google gagal: {e}",
      toast_oauth_error: "Error OAuth: {e}",
      toast_no_public_url: "Lowongan ini belum punya URL publik (jalankan Sync Portal dulu).",
      toast_copied: "Disalin: {s}",
      toast_client_saved: "Web Client ID kustom tersimpan",
      toast_client_builtin: "Memakai Web Client ID bawaan",
      toast_zip_loaded: "{n} lowongan dimuat dari {f}",
      toast_zip_failed: "Gagal membaca ZIP: {e}",
      toast_export_failed: "Ekspor gagal: {e}",
      toast_demo_loaded: "Data demo dimuat",
      toast_signed_out: "Berhasil keluar",
      toast_cache_cleared: "Cache lokal dihapus",
      toast_marked_read: "Semua ditandai dibaca",
      toast_reconnect: "Sesi Google berakhir. Hubungkan ulang untuk lanjut sync. Perubahanmu tetap tersimpan.",
      btn_reconnect: "Hubungkan Ulang",
      toast_update: "Versi baru tersedia",
      btn_reload: "Muat Ulang",
      dp_pick: "Pilih tanggal & jam",
      dp_today: "Hari ini",
      dp_clear: "Hapus",
      dp_done: "Selesai",
      dp_time: "Jam",
      dp_prev: "Bulan sebelumnya",
      dp_next: "Bulan berikutnya",
      toast_local_paused: "Sync Drive dijeda di mode ini. Pakai Kembali ke Google Drive untuk melanjutkan.",
      err_drive_busy: "File Drive terus berubah, coba lagi sebentar lagi.",
      err_auth: "Sesi Google berakhir",
      banner_demo: "Mode demo: data contoh, tidak ada yang disinkronkan ke Google Drive.",
      banner_zip: "Mode ZIP lokal: perubahan hanya di perangkat ini sampai kamu Unduh ZIP.",
      banner_back: "Kembali ke Google Drive",
      cf_demo_title: "Muat data demo?",
      cf_zip_title: "Buka ZIP lokal?",
      cf_local_body: "Sync Google Drive dijeda selama data ini tampil, jadi tidak akan pernah diunggah. Pakai Kembali ke Google Drive untuk kembali.",
      cf_unsynced: "Perubahan yang belum tersinkron akan hilang.",
      cf_continue: "Lanjutkan",
      cf_profile_title: "Ganti profil?",
      cf_profile_body: "Perubahanmu belum bisa disimpan ke Drive. Mengganti profil akan membuangnya.",
      cf_profile_ok: "Buang & Ganti",
      cf_clear_title: "Hapus cache lokal?",
      cf_clear_body: "Menghapus lowongan profil ini yang tersimpan di perangkat ini. Data di Google Drive tidak terpengaruh.",
      cf_signout_title: "Keluar dari Google?",
      cf_signout_body: "Sync berhenti sampai kamu masuk lagi.",
      cf_signout_clear: "Hapus juga cache lowongan di perangkat ini",
      oauth_step1: "Buka <b>Google Cloud Console{chev}Credentials</b> di <b>Project yang sama dengan Desktop</b>.",
      oauth_step2: "Buat <b>OAuth client ID{chev}Web application</b>.",
      oauth_step3: "Tambahkan Authorized JavaScript origin:",
      copy_origin: "Salin Origin",
      save_sign_in: "Simpan & Masuk",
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
      recent_updates: "Recent Updates",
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
      view_tracker: "My Applications",
      view_queue: "Queue",
      view_setup: "Profile & Sync",
      mob_tracker: "Applications",
      mob_queue: "Queue",
      mob_setup: "Sync",
      desktop_remote: "Desktop Remote",
      btn_sync: "Sync",
      btn_search: "Search",
      install_pwa: "Install App",
      aria_lang: "Switch language (EN / ID)",
      aria_theme: "Toggle light / dark theme",
      aria_menu: "Open menu",
      aria_close: "Close",
      sign_in_short: "Sign in",
      ph_tracker_search: "Search role, company, notes",
      aria_tracker_search: "Filter applications",
      ph_queue_search: "Search role, company, location",
      aria_queue_search: "Filter queue",
      aria_platform: "Platform filter",
      aria_sort: "Sort order",
      aria_status: "Application status",
      sort_updated: "Recently updated",
      sort_hr: "HR Progress",
      sort_applied: "Newest applied",
      sort_applied_asc: "Oldest applied",
      sort_stage: "Furthest stage",
      sort_score: "Best score",
      sort_company: "Company A–Z",
      sort_title: "Title A–Z",
      sort_match: "Best match",
      sort_newest: "Newest found",
      sort_posted: "Recently posted",
      sort_applicants: "Fewest applicants",
      mode_board: "Board",
      mode_list: "List",
      all_platforms: "All platforms",
      st_all: "All",
      st_new: "New",
      st_shortlisted: "Shortlisted",
      st_applied: "Applied",
      st_interview: "Interview",
      st_offer: "Offer",
      st_rejected: "Rejected",
      st_archived: "Archived",
      st_skipped: "Skipped",
      f_active30: "Active ≤30d",
      f_hr: "HR Progress",
      f_upd7: "Updated 7d",
      setup_desktop_hint: "Triggers run automatically when Desktop is online (≤20s).",
      oauth_title: "Google OAuth Web Client ID",
      ph_oauth: "Auto (built-in) or paste custom Client ID...",
      save: "Save",
      ph_hr: "Name...",
      ph_notes: "Interview prep, salary expectations...",
      ph_remote_kw: "Optional: e.g. Backend Python Remote",
      not_synced: "Not synced yet.",
      last_sync: "Last sync: {ts} ({dev})",
      not_signed_in: "Not signed in",
      sign_in_to_sync: "Sign in to sync",
      drive_sync: "Google Drive Sync",
      connected: "Connected",
      offline: "Offline",
      drive_cloud_sync: "Google Drive Cloud Sync",
      private_free: "Private & Free · appDataFolder",
      private_appdata: "Private appDataFolder",
      default_profile: "Default",
      rail_ready: "{n} ready to apply",
      rail_tracked: "{n} tracked jobs",
      rail_tracker_default: "Applied & HR replies",
      desk_online: "Online",
      desk_idle: "Idle",
      desk_standby: "Standby",
      desk_just_now: "just now",
      desk_mins_ago: "{n}m ago",
      desk_last_seen: "Last seen {ts}",
      desk_sign_in: "Sign in to connect Drive",
      rail_desk_online: "Desktop online",
      rail_desk_idle: "Desktop idle",
      rail_desk_standby: "Desktop standby",
      queued: "Queued: {list}",
      q_sync: "Sync",
      q_search: "Search",
      q_intel: "{n} Intel",
      no_updates: "No recent status updates.",
      no_jobs: "No jobs",
      no_match: "No applications match this filter.",
      queue_count: "{n} / {total} jobs in queue",
      queue_empty: "Queue empty. Use Trigger Search Jobs to search from Desktop.",
      act_shortlist: "Shortlist",
      act_intel: "Intel",
      act_skip: "Skip",
      act_open: "Open",
      unknown_company: "Unknown",
      badge_ghosted: "Ghosted ({n}d)",
      badge_ghost_risk: "Ghost Risk",
      badge_intel_queued: "Intel Queued",
      move_interview: "Interview",
      move_archive: "Archive",
      move_offer: "Offer",
      toast_moved: "Moved to {s}",
      toast_updated_from: "Updated from {d}",
      toast_shortlisted: "Added to Shortlisted",
      toast_skipped: "Skipped job",
      intel_title: "Job Intel Report",
      intel_insights: "Insights",
      ins_reposted_gap: "Reposted: first listed {n} days before the current listing ({date})",
      ins_reposted: "Reposted listing",
      ins_posted: "Posted {rel}",
      ins_pressure: "Applicant pressure {level}: ~{rate}/day ({n} applicants)",
      ins_level_high: "high",
      ins_level_moderate: "moderate",
      ins_level_low: "low",
      ins_views: "{views} views, {pct}% of viewers applied",
      ins_salary_hidden: "Salary hidden on page but known: {salary}",
      ins_salary: "Salary: {salary}",
      ins_recruiter: "Recruiter last active {rel}",
      ins_response: "Employer responds to ~{rate}% of applications",
      ins_urgent: "Urgently hiring",
      ins_closes: "Closes {rel} ({date})",
      ins_expired: "Listing expired {rel}",
      ins_company: "Company: {bits}",
      ins_employees: "{size} employees",
      ins_rating: "Company rated {rating}/5",
      ins_rating_reviews: "Company rated {rating}/5 ({n} reviews)",
      intel_g_timing: "Timing",
      intel_g_demand: "Demand",
      intel_g_pay: "Pay",
      intel_g_role: "Role",
      intel_g_company: "Company",
      intel_listed: "Listed",
      intel_first_listed: "First listed",
      intel_updated: "Updated",
      intel_expires: "Closes",
      intel_job_age: "Portal age",
      intel_recruiter_active: "Recruiter active",
      intel_status: "Status",
      intel_signal: "Signal",
      intel_views: "Views",
      intel_per_day: "Applicants / day",
      intel_openings: "Openings",
      intel_urgent: "Urgently hiring",
      intel_early: "Early applicant",
      intel_yes: "Yes",
      intel_salary: "Salary",
      intel_salary_hidden: "Hidden on page",
      intel_employment: "Type",
      intel_workplace: "Workplace",
      intel_seniority: "Seniority",
      intel_experience: "Experience",
      intel_years: "{n}+ years",
      intel_education: "Education",
      intel_department: "Department",
      intel_classification: "Category",
      intel_tags: "Tags",
      intel_size: "Size",
      intel_industry: "Industry",
      intel_rating: "Rating",
      intel_reviews: "Reviews",
      intel_verified: "Verified",
      intel_response: "Response rate",
      intel_responsiveness: "Responsiveness",
      intel_advertiser: "Advertiser",
      intel_company_page: "Company page",
      intel_open: "Open",
      intel_open_profile: "Open profile",
      intel_hiring_team: "Hiring team",
      intel_from: "From: {src}",
      intel_src_embedded: "page data",
      intel_src_responses: "portal API responses",
      intel_src_public_api: "public API",
      intel_reposted: "Reposted",
      intel_hidden_sal_chip: "Hidden salary {s}",
      intel_applicants_n: "{n} applicants",
      co_checked: "Checked {t}",
      co_recommend: "Recommend",
      co_hq: "Headquarters",
      co_founded: "Founded",
      co_employees: "Employees",
      co_breakdown: "Rating breakdown",
      co_profile: "Company profile",
      intel_applicants: "Applicants",
      intel_posted: "Posted",
      intel_available: "Intel data available.",
      intel_queued: "Queued for Desktop Fetch Intel.",
      intel_none: "No Intel yet. Click Fetch Intel (Desktop) above.",
      co_title: "Company Due Diligence",
      co_salary: "Est. Salary",
      co_score: "Score {n}/100",
      co_queued: "Queued for Desktop Company Check.",
      co_none: "Not checked yet. Click Check Company above to scan public reviews & salary range.",
      v_green: "Green Flag",
      v_mixed: "Mixed · Verify",
      v_red: "Red Flag",
      v_unknown: "Unrated",
      no_desc: "No job description saved yet.",
      toast_saved_syncing: "Saved & syncing...",
      cancel: "Cancel",
      pill_syncing: "Syncing...",
      pill_saving: "Saving...",
      pill_synced: "Synced",
      pill_empty: "Connected (Empty)",
      pill_sync_error: "Sync Error",
      pill_push_error: "Push Error",
      pill_saved_offline: "Saved Offline",
      pill_saving_soon: "Saving soon...",
      pill_cached: "Cached",
      pill_offline: "Offline",
      pill_demo: "Demo Mode",
      pill_zip: "Local ZIP",
      pill_reconnect: "Reconnect Google",
      toast_no_backup: "No backup on Google Drive yet. Run Sync on Desktop first.",
      toast_sync_failed: "Sync failed: {e}",
      toast_push_failed: "Couldn't save to Drive: {e}",
      toast_gis_loading: "Google Identity Services loading, try again in 2s.",
      toast_signin_failed: "Google Sign-In failed: {e}",
      toast_oauth_error: "OAuth error: {e}",
      toast_no_public_url: "This job has no public URL yet (run Portal Sync first).",
      toast_copied: "Copied {s}",
      toast_client_saved: "Custom Web Client ID saved",
      toast_client_builtin: "Using built-in Web Client ID",
      toast_zip_loaded: "Loaded {n} jobs from {f}",
      toast_zip_failed: "Failed to read ZIP: {e}",
      toast_export_failed: "Export failed: {e}",
      toast_demo_loaded: "Demo data loaded",
      toast_signed_out: "Signed out",
      toast_cache_cleared: "Local cache cleared",
      toast_marked_read: "Marked all read",
      toast_reconnect: "Google session expired. Reconnect to keep syncing. Your edits are kept.",
      btn_reconnect: "Reconnect",
      toast_update: "New version available",
      btn_reload: "Reload",
      dp_pick: "Pick date & time",
      dp_today: "Today",
      dp_clear: "Clear",
      dp_done: "Done",
      dp_time: "Time",
      dp_prev: "Previous month",
      dp_next: "Next month",
      toast_local_paused: "Drive sync is paused in this mode. Use Back to Google Drive to resume.",
      err_drive_busy: "Drive file kept changing, try again shortly.",
      err_auth: "Google session expired",
      banner_demo: "Demo mode: sample data, nothing syncs to Google Drive.",
      banner_zip: "Local ZIP mode: edits stay on this device until you Download ZIP.",
      banner_back: "Back to Google Drive",
      cf_demo_title: "Load demo data?",
      cf_zip_title: "Open local ZIP?",
      cf_local_body: "Google Drive sync pauses while this data is shown, so it is never uploaded. Use Back to Google Drive to return.",
      cf_unsynced: "Unsynced edits will be lost.",
      cf_continue: "Continue",
      cf_profile_title: "Switch profile?",
      cf_profile_body: "Your edits couldn't be saved to Drive. Switching profiles discards them.",
      cf_profile_ok: "Discard & Switch",
      cf_clear_title: "Clear local cache?",
      cf_clear_body: "Removes this profile's cached jobs from this device. Data on Google Drive is not affected.",
      cf_signout_title: "Sign out of Google?",
      cf_signout_body: "Syncing stops until you sign in again.",
      cf_signout_clear: "Also clear cached jobs on this device",
      oauth_step1: "Open <b>Google Cloud Console{chev}Credentials</b> in the <b>same Project as Desktop</b>.",
      oauth_step2: "Create <b>OAuth client ID{chev}Web application</b>.",
      oauth_step3: "Add Authorized JavaScript origin:",
      copy_origin: "Copy Origin",
      save_sign_in: "Save & Sign In",
    },
  };

  // Per-install id (device-local, never synced) used by the sync engine for LWW tie-breaks and "updated from".
  function webDeviceId() {
    let d = localStorage.getItem("ja_web_device_id");
    if (!d) {
      d = (window.crypto && crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}${Math.random()}`).replace(/[^a-z0-9]/gi, "");
      localStorage.setItem("ja_web_device_id", d);
    }
    return d;
  }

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
    deviceId: webDeviceId(),
    deviceName: "JobAuto Web",
    tombstones: [],
    prefs: {},
    remoteVersion: "",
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
    // "drive" | "demo" | "zip" — only "drive" may ever upload to Google Drive.
    source: "drive",
    needsReconnect: false,
    dirty: false,
    syncing: 0,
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
      queueSort: "match",
    },
  };

  const $ = (id) => document.getElementById(id);

  function t(key) {
    return (I18N[state.lang] && I18N[state.lang][key]) || I18N.en[key] || key;
  }

  // t() with {placeholder} substitution.
  function tf(key, vars) {
    return t(key).replace(/\{(\w+)\}/g, (_, k) => (vars && vars[k] != null ? String(vars[k]) : ""));
  }

  function statusLabel(status) {
    return I18N.en[`st_${status}`] ? t(`st_${status}`) : String(status || "");
  }

  // Lucide icons (stroke = currentColor via svg.ico) used where text glyphs used to stand in for icons.
  const ICON = {
    arrowRight: '<svg class="ico ico-sm" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14"/><path d="m12 5 7 7-7 7"/></svg>',
    chevRight: '<svg class="ico ico-sm ico-inline" viewBox="0 0 24 24" aria-hidden="true"><path d="m9 18 6-6-6-6"/></svg>',
    external: '<svg class="ico ico-sm" viewBox="0 0 24 24" aria-hidden="true"><path d="M7 7h10v10"/><path d="M7 17 17 7"/></svg>',
    chevDown: '<svg class="ico ico-sm" viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>',
    check: '<svg class="ico ico-sm" viewBox="0 0 24 24" aria-hidden="true"><path d="M20 6 9 17l-5-5"/></svg>',
    calendar: '<svg class="ico ico-sm" viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/></svg>',
    chevLeft: '<svg class="ico ico-sm" viewBox="0 0 24 24" aria-hidden="true"><path d="m15 18-6-6 6-6"/></svg>',
    trend: '<svg class="ico ico-sm" viewBox="0 0 24 24" aria-hidden="true"><path d="M22 7 13.5 15.5 8.5 10.5 2 17"/><path d="M16 7h6v6"/></svg>',
    clock: '<svg class="ico ico-sm" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/></svg>',
    users: '<svg class="ico ico-sm" viewBox="0 0 24 24" aria-hidden="true"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></svg>',
    eye: '<svg class="ico ico-sm" viewBox="0 0 24 24" aria-hidden="true"><path d="M2.062 12.348a1 1 0 0 1 0-.696 10.75 10.75 0 0 1 19.876 0 1 1 0 0 1 0 .696 10.75 10.75 0 0 1-19.876 0"/><circle cx="12" cy="12" r="3"/></svg>',
    wallet: '<svg class="ico ico-sm" viewBox="0 0 24 24" aria-hidden="true"><path d="M19 7V4a1 1 0 0 0-1-1H5a2 2 0 0 0 0 4h15a1 1 0 0 1 1 1v4h-3a2 2 0 0 0 0 4h3a1 1 0 0 0 1-1v-2a1 1 0 0 0-1-1"/><path d="M3 5v14a2 2 0 0 0 2 2h15a1 1 0 0 0 1-1v-4"/></svg>',
    building: '<svg class="ico ico-sm" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 22V4a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v18Z"/><path d="M6 12H4a2 2 0 0 0-2 2v6a2 2 0 0 0 2 2h2"/><path d="M18 9h2a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-2"/><path d="M10 6h4"/><path d="M10 10h4"/><path d="M10 14h4"/><path d="M10 18h4"/></svg>',
    star: '<svg class="ico ico-sm" viewBox="0 0 24 24" aria-hidden="true"><path d="M11.525 2.295a.53.53 0 0 1 .95 0l2.31 4.679a2.123 2.123 0 0 0 1.595 1.16l5.166.756a.53.53 0 0 1 .294.904l-3.736 3.638a2.123 2.123 0 0 0-.611 1.878l.882 5.14a.53.53 0 0 1-.771.56l-4.618-2.428a2.122 2.122 0 0 0-1.973 0L6.396 21.01a.53.53 0 0 1-.77-.56l.881-5.139a2.122 2.122 0 0 0-.611-1.879L2.16 9.795a.53.53 0 0 1 .294-.906l5.165-.755a2.122 2.122 0 0 0 1.597-1.16z"/></svg>',
    zap: '<svg class="ico ico-sm" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 14a1 1 0 0 1-.78-1.63l9.9-10.2a.5.5 0 0 1 .86.46l-1.92 6.02A1 1 0 0 0 13 10h7a1 1 0 0 1 .78 1.63l-9.9 10.2a.5.5 0 0 1-.86-.46l1.92-6.02A1 1 0 0 0 11 14z"/></svg>',
    repeat: '<svg class="ico ico-sm" viewBox="0 0 24 24" aria-hidden="true"><path d="m17 2 4 4-4 4"/><path d="M3 11v-1a4 4 0 0 1 4-4h14"/><path d="m7 22-4-4 4-4"/><path d="M21 13v1a4 4 0 0 1-4 4H3"/></svg>',
    info: '<svg class="ico ico-sm" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="M12 16v-4"/><path d="M12 8h.01"/></svg>',
    badgeCheck: '<svg class="ico ico-sm" viewBox="0 0 24 24" aria-hidden="true"><path d="M3.85 8.62a4 4 0 0 1 4.78-4.77 4 4 0 0 1 6.74 0 4 4 0 0 1 4.78 4.78 4 4 0 0 1 0 6.74 4 4 0 0 1-4.77 4.78 4 4 0 0 1-6.75 0 4 4 0 0 1-4.78-4.77 4 4 0 0 1 0-6.76Z"/><path d="m9 12 2 2 4-4"/></svg>',
  };

  function esc(s) {
    return String(s || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  // Only http(s) links may reach an href; anything else (javascript:, data:, ...) becomes "#".
  function safeUrl(url) {
    if (!url) return "#";
    try {
      const u = new URL(String(url || ""), window.location.href);
      return u.protocol === "http:" || u.protocol === "https:" ? u.href : "#";
    } catch (_) {
      return "#";
    }
  }

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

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
    const text = !label || label === status ? statusLabel(status) : label;
    return `<span class="inline-flex items-center rounded border px-1.5 py-0.5 text-[11px] font-medium ${cls}">${esc(text)}</span>`;
  }

  function applyI18n() {
    document.documentElement.lang = state.lang;
    document.querySelectorAll("[data-i18n]").forEach((el) => {
      const k = el.getAttribute("data-i18n");
      if (k) el.textContent = t(k);
    });
    document.querySelectorAll("[data-i18n-aria]").forEach((el) => {
      const v = t(el.getAttribute("data-i18n-aria"));
      el.setAttribute("aria-label", v);
      if (el.hasAttribute("data-tip")) el.setAttribute("data-tip", v);
    });
    document.querySelectorAll("[data-i18n-ph]").forEach((el) => {
      el.placeholder = t(el.getAttribute("data-i18n-ph"));
    });
    const dt = $("sheetInterviewAt");
    if (dt && dt.syncTrigger) dt.syncTrigger();
    if ($("toggleLangBtn")) $("toggleLangBtn").textContent = state.lang.toUpperCase();
    if ($("viewTitle")) $("viewTitle").textContent = t(`view_${state.activeTab}`);
    if (lastPill) setSyncPill(lastPill[0], lastPill[1]);
  }

  function applyTheme() {
    document.documentElement.classList.toggle("dark", state.theme === "dark");
  }

  let toastTimer = null;
  // opts: { error: bool (announced assertively), action: { label, onClick }, duration: ms }
  function showToast(msg, opts = {}) {
    const el = $("toast");
    if (!el) return;
    el.setAttribute("role", opts.error ? "alert" : "status");
    el.setAttribute("aria-live", opts.error ? "assertive" : "polite");
    el.textContent = msg;
    if (opts.action) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "ml-2 font-semibold underline";
      b.textContent = opts.action.label;
      b.addEventListener("click", () => {
        el.classList.add("hidden");
        opts.action.onClick();
      });
      el.appendChild(b);
    }
    el.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.add("hidden"), opts.duration || (opts.action ? 9000 : 2800));
  }

  // ---------------- Dialog Layers (focus save/trap/restore, Escape = topmost only) ----------------

  const layers = [];
  const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), summary, [tabindex]:not([tabindex="-1"])';

  function focusablesIn(el) {
    return Array.from(el.querySelectorAll(FOCUSABLE)).filter((x) => x.getClientRects().length > 0);
  }

  function pushLayer(el, close) {
    if (layers.some((l) => l.el === el)) return;
    layers.push({ el, close, restore: document.activeElement });
    const first = focusablesIn(el)[0];
    if (first) first.focus();
  }

  function popLayer(el) {
    const i = layers.findIndex((l) => l.el === el);
    if (i < 0) return;
    const [l] = layers.splice(i, 1);
    if (l.restore && typeof l.restore.focus === "function" && document.contains(l.restore)) l.restore.focus();
  }

  function trapTab(e) {
    const top = layers[layers.length - 1];
    if (!top || e.key !== "Tab") return;
    const f = focusablesIn(top.el);
    if (!f.length) return e.preventDefault();
    const first = f[0];
    const last = f[f.length - 1];
    if (!top.el.contains(document.activeElement)) {
      e.preventDefault();
      first.focus();
    } else if (e.shiftKey && document.activeElement === first) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault();
      first.focus();
    }
  }

  // ---------------- Custom Select / Date Picker / Tooltip ----------------
  // The real <select>/<input> stays hidden as the source of truth; app code keeps reading/writing .value and listening to "change".

  const isPhone = () => window.matchMedia("(max-width: 639px)").matches;

  // Re-sync the visible trigger whenever app code assigns .value programmatically.
  function hookValue(el, after) {
    const d = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), "value");
    Object.defineProperty(el, "value", {
      configurable: true,
      get() { return d.get.call(this); },
      set(v) { d.set.call(this, v); after(); },
    });
  }

  let openPop = null;

  function closePopover() {
    if (openPop) openPop.close();
  }

  // Desktop: anchored popover that flips above when there is no room below. Phone: bottom sheet.
  function placePopover(pop, anchor) {
    pop.classList.toggle("cs-sheet", isPhone());
    if (isPhone()) return;
    const r = anchor.getBoundingClientRect();
    pop.style.minWidth = `${Math.max(r.width, 160)}px`;
    pop.style.left = `${Math.max(8, Math.min(r.left, window.innerWidth - pop.offsetWidth - 8))}px`;
    const below = window.innerHeight - r.bottom - 12;
    const above = r.top - 12;
    if (pop.scrollHeight > below && above > below) {
      pop.style.top = "";
      pop.style.bottom = `${window.innerHeight - r.top + 4}px`;
      pop.style.maxHeight = `${above}px`;
    } else {
      pop.style.bottom = "";
      pop.style.top = `${r.bottom + 4}px`;
      pop.style.maxHeight = `${below}px`;
    }
  }

  function openPopover(anchor, pop) {
    closePopover();
    const backdrop = document.createElement("div");
    backdrop.className = "cs-backdrop";
    document.body.append(backdrop, pop);
    placePopover(pop, anchor);
    anchor.setAttribute("aria-expanded", "true");
    const onDown = (e) => {
      if (!pop.contains(e.target) && !anchor.contains(e.target)) entry.close();
    };
    const onScroll = (e) => {
      if (!pop.contains(e.target)) entry.close();
    };
    const entry = {
      pop,
      close() {
        if (openPop !== entry) return;
        openPop = null;
        document.removeEventListener("pointerdown", onDown, true);
        window.removeEventListener("scroll", onScroll, true);
        window.removeEventListener("resize", entry.close);
        backdrop.remove();
        pop.remove();
        anchor.setAttribute("aria-expanded", "false");
        popLayer(pop);
      },
    };
    openPop = entry;
    document.addEventListener("pointerdown", onDown, true);
    window.addEventListener("scroll", onScroll, true);
    window.addEventListener("resize", entry.close);
    pushLayer(pop, entry.close);
    return entry;
  }

  function enhanceSelect(sel) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.id = `${sel.id}Btn`;
    btn.className = `${sel.className.replace("ui-select", "")} cs-trigger`;
    btn.setAttribute("aria-haspopup", "listbox");
    btn.setAttribute("aria-expanded", "false");
    btn.innerHTML = `<span class="cs-label truncate"></span>${ICON.chevDown}`;
    sel.after(btn);
    sel.hidden = true;
    sel.tabIndex = -1;
    const lbl = document.querySelector(`label[for="${sel.id}"]`);
    if (lbl) lbl.htmlFor = btn.id;
    const sync = () => {
      const o = sel.options[sel.selectedIndex];
      const txt = o ? o.textContent : "";
      btn.querySelector(".cs-label").textContent = txt;
      btn.disabled = sel.disabled;
      const name = sel.getAttribute("aria-label") || (lbl ? lbl.textContent.trim() : "");
      btn.setAttribute("aria-label", name ? `${name}: ${txt}` : txt);
    };
    hookValue(sel, sync);
    new MutationObserver(sync).observe(sel, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ["aria-label", "disabled"] });
    sel.addEventListener("change", sync);
    btn.addEventListener("click", () => (openPop && openPop.pop.dataset.for === sel.id ? closePopover() : openListbox(sel, btn)));
    btn.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        openListbox(sel, btn);
      }
    });
    sync();
  }

  function openListbox(sel, btn) {
    const opts = Array.from(sel.options);
    const pop = document.createElement("div");
    pop.className = "cs-pop";
    pop.dataset.for = sel.id;
    const list = document.createElement("div");
    list.id = `${sel.id}List`;
    list.className = "cs-list";
    list.tabIndex = 0;
    list.setAttribute("role", "listbox");
    list.setAttribute("aria-label", sel.getAttribute("aria-label") || btn.getAttribute("aria-label"));
    list.innerHTML = opts
      .map((o, i) => `<div role="option" id="${list.id}-${i}" class="cs-opt" aria-selected="${o.selected}"${o.disabled ? ' aria-disabled="true"' : ""}><span class="truncate">${esc(o.textContent)}</span>${ICON.check}</div>`)
      .join("");
    // Shown only when the list opens as a phone bottom sheet (CSS).
    const head = document.createElement("div");
    head.className = "cs-sheet-head";
    head.setAttribute("aria-hidden", "true");
    const lbl = document.querySelector(`label[for="${btn.id}"]`);
    head.textContent = sel.getAttribute("aria-label") || (lbl ? lbl.textContent.trim() : "");
    pop.append(head, list);
    btn.setAttribute("aria-controls", list.id);
    const items = Array.from(list.children);
    let active = Math.max(0, sel.selectedIndex);
    const setActive = (i, scroll = true) => {
      active = Math.max(0, Math.min(items.length - 1, i));
      items.forEach((el, j) => el.classList.toggle("is-active", j === active));
      list.setAttribute("aria-activedescendant", items[active].id);
      if (scroll) items[active].scrollIntoView({ block: "nearest" });
    };
    const entry = openPopover(btn, pop);
    const choose = (i) => {
      if (opts[i].disabled) return;
      const changed = sel.selectedIndex !== i;
      sel.selectedIndex = i;
      entry.close();
      if (changed) sel.dispatchEvent(new Event("change", { bubbles: true }));
    };
    items.forEach((el, i) => {
      el.addEventListener("click", () => choose(i));
      el.addEventListener("pointermove", () => active !== i && setActive(i, false));
    });
    let typed = "";
    let typedAt = 0;
    list.addEventListener("keydown", (e) => {
      const k = e.key;
      if (k === "ArrowDown") setActive(active + 1);
      else if (k === "ArrowUp") setActive(active - 1);
      else if (k === "Home") setActive(0);
      else if (k === "End") setActive(items.length - 1);
      else if (k === "Enter" || k === " ") choose(active);
      else if (k === "Tab") return entry.close();
      else if (k.length === 1 && /\S/.test(k)) {
        typed = Date.now() - typedAt > 600 ? k.toLowerCase() : typed + k.toLowerCase();
        typedAt = Date.now();
        const n = opts.length;
        for (let s = 1; s <= n; s++) {
          const j = (active + s - (typed.length > 1 ? 1 : 0)) % n;
          if (opts[j].textContent.trim().toLowerCase().startsWith(typed)) {
            setActive(j);
            break;
          }
        }
      } else return;
      e.preventDefault();
    });
    list.focus();
    setActive(active);
  }

  // Hidden input keeps the datetime-local format "YYYY-MM-DDTHH:MM".
  function enhanceDate(input) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.id = `${input.id}Btn`;
    btn.className = "cs-trigger h-8 w-full rounded-md border border-zinc-200 bg-white px-2.5 text-xs dark:border-zinc-700 dark:bg-zinc-950";
    btn.setAttribute("aria-haspopup", "dialog");
    btn.setAttribute("aria-expanded", "false");
    btn.innerHTML = `<span class="cs-label truncate"></span>${ICON.calendar}`;
    input.after(btn);
    const lbl = document.querySelector(`label[for="${input.id}"]`);
    if (lbl) lbl.htmlFor = btn.id;
    const sync = () => {
      const d = parseLocalDt(input.value);
      const span = btn.querySelector(".cs-label");
      span.textContent = d ? d.toLocaleString(locale(), { dateStyle: "medium", timeStyle: "short" }) : t("dp_pick");
      span.classList.toggle("cs-placeholder", !d);
      const name = lbl ? lbl.textContent.trim() : "";
      btn.setAttribute("aria-label", `${name}: ${span.textContent}`);
    };
    hookValue(input, sync);
    input.syncTrigger = sync;
    btn.addEventListener("click", () => (openPop && openPop.pop.dataset.for === input.id ? closePopover() : openDatePicker(input, btn)));
    sync();
  }

  const locale = () => (state.lang === "id" ? "id-ID" : "en-US");
  const pad2 = (n) => String(n).padStart(2, "0");
  const ymd = (d) => `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;

  function parseLocalDt(v) {
    const m = /^(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2}))?/.exec(String(v || ""));
    return m ? new Date(+m[1], +m[2] - 1, +m[3], +(m[4] || 0), +(m[5] || 0)) : null;
  }

  function openDatePicker(input, btn) {
    const cur = parseLocalDt(input.value);
    let picked = cur ? ymd(cur) : "";
    let time = cur ? `${pad2(cur.getHours())}:${pad2(cur.getMinutes())}` : "09:00";
    let focusDay = cur ? new Date(cur.getFullYear(), cur.getMonth(), cur.getDate()) : new Date(new Date().setHours(0, 0, 0, 0));
    const pop = document.createElement("div");
    pop.className = "cs-pop cs-dp";
    pop.dataset.for = input.id;
    pop.setAttribute("role", "dialog");
    pop.setAttribute("aria-label", btn.getAttribute("aria-label"));
    const commit = () => {
      input.value = picked ? `${picked}T${time}` : "";
    };
    const render = (focusGrid) => {
      const y = focusDay.getFullYear();
      const mo = focusDay.getMonth();
      const start = new Date(y, mo, 1);
      start.setDate(1 - ((start.getDay() + 6) % 7)); // weeks start Monday
      const todayKey = ymd(new Date());
      const wk = Array.from({ length: 7 }, (_, i) => new Date(2024, 0, 1 + i).toLocaleDateString(locale(), { weekday: "short" }));
      let cells = "";
      for (let i = 0; i < 42; i++) {
        const d = new Date(start.getFullYear(), start.getMonth(), start.getDate() + i);
        const key = ymd(d);
        const cls = ["cs-day", d.getMonth() !== mo ? "is-out" : "", key === picked ? "is-picked" : "", key === todayKey ? "is-today" : ""].join(" ");
        cells += `<button type="button" class="${cls}" data-day="${key}" tabindex="${key === ymd(focusDay) ? 0 : -1}" aria-pressed="${key === picked}"${key === todayKey ? ' aria-current="date"' : ""} aria-label="${esc(d.toLocaleDateString(locale(), { dateStyle: "full" }))}">${d.getDate()}</button>`;
      }
      pop.innerHTML = `
        <div class="cs-dp-head">
          <button type="button" class="cs-icon-btn" data-nav="-1" aria-label="${esc(t("dp_prev"))}">${ICON.chevLeft}</button>
          <div class="cs-dp-title" aria-live="polite">${esc(focusDay.toLocaleDateString(locale(), { month: "long", year: "numeric" }))}</div>
          <button type="button" class="cs-icon-btn" data-nav="1" aria-label="${esc(t("dp_next"))}">${ICON.chevRight.replace(" ico-inline", "")}</button>
        </div>
        <div class="cs-dp-week" aria-hidden="true">${wk.map((w) => `<span>${esc(w)}</span>`).join("")}</div>
        <div class="cs-dp-grid">${cells}</div>
        <label class="cs-dp-time"><span>${esc(t("dp_time"))}</span><input type="text" inputmode="numeric" maxlength="5" placeholder="HH:MM" value="${esc(time)}" aria-label="${esc(t("dp_time"))} (HH:MM)" /></label>
        <div class="cs-dp-foot">
          <button type="button" class="cs-text-btn" data-act="today">${esc(t("dp_today"))}</button>
          <button type="button" class="cs-text-btn" data-act="clear">${esc(t("dp_clear"))}</button>
          <button type="button" class="cs-primary-btn" data-act="done">${esc(t("dp_done"))}</button>
        </div>`;
      if (focusGrid) pop.querySelector('.cs-day[tabindex="0"]').focus();
    };
    const moveTo = (d) => {
      focusDay = d;
      render(true);
    };
    pop.addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      if (b.dataset.nav) {
        focusDay = new Date(focusDay.getFullYear(), focusDay.getMonth() + Number(b.dataset.nav), 1);
        render(false);
        pop.querySelector(`[data-nav="${b.dataset.nav}"]`).focus();
      } else if (b.dataset.day) {
        picked = b.dataset.day;
        focusDay = parseLocalDt(picked);
        commit();
        render(true);
      } else if (b.dataset.act === "today") {
        const n = new Date();
        picked = ymd(n);
        moveTo(new Date(n.getFullYear(), n.getMonth(), n.getDate()));
        commit();
      } else if (b.dataset.act === "clear") {
        picked = "";
        commit();
        entry.close();
      } else if (b.dataset.act === "done") entry.close();
    });
    pop.addEventListener("change", (e) => {
      if (!e.target.matches(".cs-dp-time input")) return;
      const m = /^([01]?\d|2[0-3]):?([0-5]\d)$/.exec(e.target.value.trim());
      if (m) {
        time = `${pad2(m[1])}:${m[2]}`;
        if (picked) commit();
      }
      e.target.value = time;
    });
    pop.addEventListener("keydown", (e) => {
      // Time box: ArrowUp/Down step 15 minutes (wraps over midnight).
      if (e.target.matches(".cs-dp-time input") && (e.key === "ArrowUp" || e.key === "ArrowDown")) {
        e.preventDefault();
        const [hh, mm] = time.split(":").map(Number);
        const step = e.key === "ArrowUp" ? 15 : -15;
        const mins = (((Math.round((hh * 60 + mm) / 15) * 15 + step) % 1440) + 1440) % 1440;
        time = `${pad2(Math.floor(mins / 60))}:${pad2(mins % 60)}`;
        e.target.value = time;
        if (picked) commit();
        return;
      }
      if (!e.target.classList.contains("cs-day")) return;
      const d = focusDay;
      const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 }[e.key];
      if (step) moveTo(new Date(d.getFullYear(), d.getMonth(), d.getDate() + step));
      else if (e.key === "PageUp" || e.key === "PageDown") moveTo(new Date(d.getFullYear(), d.getMonth() + (e.key === "PageUp" ? -1 : 1), Math.min(d.getDate(), 28)));
      else if (e.key === "Home") moveTo(new Date(d.getFullYear(), d.getMonth(), d.getDate() - ((d.getDay() + 6) % 7)));
      else if (e.key === "End") moveTo(new Date(d.getFullYear(), d.getMonth(), d.getDate() + (6 - ((d.getDay() + 6) % 7))));
      else return;
      e.preventDefault();
    });
    render(false);
    const entry = openPopover(btn, pop);
    pop.querySelector('.cs-day[tabindex="0"]').focus();
  }

  // Hover (mouse only, delayed) or keyboard focus; touch users get the same text via aria-label.
  function initTooltips() {
    const tip = document.createElement("div");
    tip.id = "uiTip";
    tip.className = "ui-tip";
    tip.setAttribute("role", "tooltip");
    tip.hidden = true;
    document.body.append(tip);
    let timer = 0;
    let cur = null;
    const show = (el) => {
      cur = el;
      tip.textContent = el.getAttribute("data-tip");
      tip.hidden = false;
      el.setAttribute("aria-describedby", "uiTip");
      const r = el.getBoundingClientRect();
      const left = Math.max(8, Math.min(r.left + r.width / 2 - tip.offsetWidth / 2, window.innerWidth - tip.offsetWidth - 8));
      const top = r.top - tip.offsetHeight - 6 < 8 ? r.bottom + 6 : r.top - tip.offsetHeight - 6;
      tip.style.left = `${left}px`;
      tip.style.top = `${top}px`;
    };
    const hide = () => {
      clearTimeout(timer);
      if (cur) cur.removeAttribute("aria-describedby");
      cur = null;
      tip.hidden = true;
    };
    const tipEl = (e) => (e.target instanceof Element ? e.target.closest("[data-tip]") : null);
    document.addEventListener("pointerover", (e) => {
      const el = tipEl(e);
      if (!el || e.pointerType !== "mouse" || el === cur) return;
      clearTimeout(timer);
      timer = setTimeout(() => show(el), 450);
    });
    document.addEventListener("pointerout", (e) => {
      const el = tipEl(e);
      if (el && !el.contains(e.relatedTarget)) hide();
    });
    document.addEventListener("focusin", (e) => {
      const el = tipEl(e);
      if (el && el.matches(":focus-visible")) show(el);
    });
    document.addEventListener("focusout", hide);
    document.addEventListener("pointerdown", hide, true);
    window.addEventListener("scroll", hide, true);
    document.addEventListener("keydown", (e) => e.key === "Escape" && cur && hide(), true);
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

  const desktopMq = window.matchMedia("(min-width: 1280px)");

  // Off-canvas drawer on <xl: keep it out of the tab order / AT tree while closed.
  function syncSidebarA11y() {
    const open = !$("sidebar").classList.contains("-translate-x-full");
    $("sidebar").inert = !desktopMq.matches && !open;
    $("openSidebarBtn").setAttribute("aria-expanded", String(open && !desktopMq.matches));
  }

  function openSidebar() {
    $("sidebar").classList.remove("-translate-x-full");
    $("sidebarBackdrop").classList.remove("hidden");
    syncSidebarA11y();
    pushLayer($("sidebar"), closeSidebar);
  }

  function closeSidebar() {
    $("sidebar").classList.add("-translate-x-full");
    $("sidebarBackdrop").classList.add("hidden");
    syncSidebarA11y();
    popLayer($("sidebar"));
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
          tombstones: state.tombstones,
          prefs: state.prefs,
          remoteVersion: state.remoteVersion,
          source: state.source,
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
      state.tombstones = Sync.mergeTombstones(p.tombstones);
      state.prefs = Sync.mergePrefs(p.prefs, {});
      state.remoteVersion = String(p.remoteVersion || "");
      state.source = p.source === "demo" || p.source === "zip" ? p.source : "drive";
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
        state.filters.queueSort = q.queueSort || "match";
      }
    } catch (_) {}
    if ($("trackerPlatform")) $("trackerPlatform").value = state.filters.trackerPlatform;
    if ($("trackerSort")) $("trackerSort").value = state.filters.trackerSort;
    if ($("queuePlatform")) $("queuePlatform").value = state.filters.queuePlatform;
    if ($("queueHideGhost")) $("queueHideGhost").checked = state.filters.queueHideGhost;
    if ($("queueSort")) $("queueSort").value = state.filters.queueSort;
  }

  // ---------------- Synced Preferences (shared with Desktop via data/prefs.json, per-key LWW) ----------------
  // Same key as Desktop where the meaning matches (lang, theme, hide_ghost); web.* where it does not.

  function setPref(name, value) {
    state.prefs[name] = { v: value == null ? null : String(value), at: Sync.hlcNow(), dev: state.deviceId };
    scheduleAutoSync();
  }

  function applySyncedPrefs() {
    const p = (n) => (state.prefs[n] ? state.prefs[n].v : null);
    let rerender = false;
    if ((p("lang") === "id" || p("lang") === "en") && p("lang") !== state.lang) {
      state.lang = p("lang");
      localStorage.setItem("ja_web_lang", state.lang);
      applyI18n();
      rerender = true;
    }
    if ((p("theme") === "dark" || p("theme") === "light") && p("theme") !== state.theme) {
      state.theme = p("theme");
      localStorage.setItem("ja_web_theme", state.theme);
      applyTheme();
    }
    const mode = p("web.tracker_mode");
    if ((mode === "board" || mode === "list") && mode !== state.trackerMode) {
      state.trackerMode = mode;
      localStorage.setItem("ja_web_tracker_mode", mode);
      rerender = true;
    }
    let filtersChanged = false;
    for (const kind of ["tracker", "queue"]) {
      const v = p(`web.${kind}_default_filter`);
      if (v && v !== localStorage.getItem(filterStorageKey(kind))) {
        localStorage.setItem(filterStorageKey(kind), v);
        filtersChanged = true;
      }
    }
    if (filtersChanged) loadSavedDefaultFilters();
    const hg = p("hide_ghost");
    if ((hg === "1" || hg === "0") && (hg === "1") !== Boolean(state.filters.queueHideGhost)) {
      state.filters.queueHideGhost = hg === "1";
      if ($("queueHideGhost")) $("queueHideGhost").checked = state.filters.queueHideGhost;
      filtersChanged = true;
    }
    if (rerender || filtersChanged) renderAll();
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
      setPref("web.tracker_default_filter", localStorage.getItem(filterStorageKey("tracker")));
    } else {
      localStorage.setItem(
        filterStorageKey("queue"),
        JSON.stringify({
          queuePlatform: state.filters.queuePlatform,
          queueHideGhost: state.filters.queueHideGhost,
          queueSort: state.filters.queueSort,
        })
      );
      setPref("web.queue_default_filter", localStorage.getItem(filterStorageKey("queue")));
      setPref("hide_ghost", state.filters.queueHideGhost ? "1" : "0");
    }
    showToast(state.lang === "id" ? "Filter default tersimpan untuk profil ini." : "Default filters saved for this profile.");
  }

  // ---------------- Sync Status Pill ----------------

  let lastPill = null;
  // textKey is an I18N key so the pill re-translates on language switch.
  function setSyncPill(mode, textKey) {
    lastPill = [mode, textKey];
    // Demo/ZIP mode is already spelled out in the banner; narrow screens show the dot only (text stays for screen readers).
    $("syncPill").classList.toggle("is-local", textKey === "pill_demo" || textKey === "pill_zip");
    const dot = $("syncDot");
    const txt = $("syncPillText");
    if (txt) txt.textContent = t(textKey);
    if (!dot) return;
    const map = {
      ok: "h-1.5 w-1.5 rounded-full bg-emerald-500",
      syncing: "h-1.5 w-1.5 rounded-full bg-blue-500",
      dirty: "h-1.5 w-1.5 rounded-full bg-amber-500",
      err: "h-1.5 w-1.5 rounded-full bg-rose-500",
    };
    dot.className = map[mode] || "h-1.5 w-1.5 rounded-full bg-zinc-400";
  }

  function localModePillKey() {
    return state.source === "demo" ? "pill_demo" : "pill_zip";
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
      showToast(t("toast_gis_loading"));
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
              showToast(tf("toast_signin_failed", { e: resp.error }), { error: true });
            }
            return;
          }
          state.accessToken = resp.access_token;
          state.tokenExpiresAt = Date.now() + Number(resp.expires_in || 3500) * 1000;
          state.needsReconnect = false;
          // Signing in is an explicit "use Drive" choice: leave demo/ZIP mode without merging its data.
          if (state.source !== "drive") leaveLocalMode();
          saveSessionToken();
          await fetchUserInfo();
          await refreshDriveSnapshots();
          startBackgroundPolling();
        },
      });
      tokenClient.requestAccessToken({ prompt: state.user ? "" : "consent" });
    } catch (err) {
      showToast(tf("toast_oauth_error", { e: err.message || err }), { error: true });
    }
  }

  // Silent token renewal (no consent prompt). Resolves true when a fresh token was obtained.
  let silentAuthPromise = null;
  function silentReauth() {
    if (silentAuthPromise) return silentAuthPromise;
    silentAuthPromise = new Promise((resolve) => {
      const clientId = getClientId();
      if (!clientId || !window.google || !window.google.accounts || !window.google.accounts.oauth2) return resolve(false);
      const timer = setTimeout(() => resolve(false), 15000);
      const done = (ok) => {
        clearTimeout(timer);
        resolve(ok);
      };
      try {
        window.google.accounts.oauth2
          .initTokenClient({
            client_id: clientId,
            scope: DRIVE_SCOPES,
            hint: (state.user && state.user.email) || undefined,
            callback: (resp) => {
              if (resp.error || !resp.access_token) return done(false);
              state.accessToken = resp.access_token;
              state.tokenExpiresAt = Date.now() + Number(resp.expires_in || 3500) * 1000;
              state.needsReconnect = false;
              saveSessionToken();
              done(true);
            },
            error_callback: () => done(false),
          })
          .requestAccessToken({ prompt: "" });
      } catch (_) {
        done(false);
      }
    }).finally(() => {
      silentAuthPromise = null;
    });
    return silentAuthPromise;
  }

  // Valid token, or a silently renewed one for a previously signed-in user. Otherwise flag reconnect.
  async function ensureToken() {
    if (hasValidToken()) return true;
    if (!state.user && !state.accessToken) return false;
    if (await silentReauth()) return true;
    markNeedsReconnect();
    return false;
  }

  function markNeedsReconnect() {
    state.needsReconnect = true;
    setSyncPill("err", "pill_reconnect");
    showToast(t("toast_reconnect"), { error: true, action: { label: t("btn_reconnect"), onClick: startGoogleSignIn } });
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
        signal: timeoutSignal(),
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

  function timeoutSignal() {
    return typeof AbortSignal !== "undefined" && AbortSignal.timeout ? AbortSignal.timeout(20000) : undefined;
  }

  // Drive fetch: auth header, 20s timeout, one retry on network error/5xx (never for POST: it could
  // create a duplicate file), one silent token renewal on 401.
  async function driveFetch(url, opts = {}, label = "Drive") {
    const method = opts.method || "GET";
    let renewed = false;
    for (let attempt = 0; ; attempt++) {
      let r;
      try {
        r = await fetch(url, Object.assign({}, opts, {
          headers: Object.assign({}, opts.headers, { Authorization: `Bearer ${state.accessToken}` }),
          signal: timeoutSignal(),
        }));
      } catch (err) {
        if (attempt === 0 && method !== "POST") {
          await sleep(1000);
          continue;
        }
        throw err;
      }
      if (r.status === 401) {
        if (!renewed && (await silentReauth())) {
          renewed = true;
          continue;
        }
        const e = new Error(t("err_auth"));
        e.auth = true;
        throw e;
      }
      if (r.status >= 500 && attempt === 0 && method !== "POST") {
        await sleep(1000);
        continue;
      }
      if (!r.ok) throw new Error(`${label} HTTP ${r.status}`);
      return r;
    }
  }

  async function listDriveSnapshots() {
    const params = new URLSearchParams({
      spaces: "appDataFolder",
      q: "name contains 'jobauto-cloud-sync-' and trashed=false",
      fields: "files(id,name,modifiedTime,size,version)",
      orderBy: "modifiedTime desc",
      pageSize: "20",
    });
    const r = await driveFetch(`${DRIVE_FILES_URL}?${params.toString()}`, {}, "Drive list");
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
    const r = await driveFetch(`${DRIVE_FILES_URL}/${encodeURIComponent(fileId)}?alt=media`, {}, "Drive download");
    return new Uint8Array(await r.arrayBuffer());
  }

  async function driveFileVersion(fileId) {
    const r = await driveFetch(`${DRIVE_FILES_URL}/${encodeURIComponent(fileId)}?fields=version,modifiedTime`, {}, "Drive metadata");
    const m = await r.json();
    return String(m.version || m.modifiedTime || "");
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
      ? `${DRIVE_UPLOAD_URL}/${encodeURIComponent(existingFileId)}?uploadType=multipart&fields=id,name,modifiedTime,size,version`
      : `${DRIVE_UPLOAD_URL}?uploadType=multipart&fields=id,name,modifiedTime,size,version`;

    const r = await driveFetch(
      url,
      {
        method: existingFileId ? "PATCH" : "POST",
        headers: { "Content-Type": `multipart/related; boundary=${boundary}` },
        body,
      },
      "Drive upload"
    );
    return await r.json();
  }

  // Each sync run owns an id; finally-blocks only clear the flag they set.
  let syncSeq = 0;
  function beginSync() {
    state.syncing = ++syncSeq;
    renderSyncBusy();
    return state.syncing;
  }

  function endSync(id) {
    if (state.syncing === id) state.syncing = 0;
    renderSyncBusy();
  }

  function renderSyncBusy() {
    const busy = Boolean(state.syncing);
    $("syncPill").setAttribute("aria-busy", String(busy));
    $("syncNowBtn").setAttribute("aria-busy", String(busy));
    $("syncNowBtn").disabled = busy;
  }

  async function waitForSync() {
    while (state.syncing) await sleep(200);
  }

  function handleSyncError(err, pillKey, toastKey) {
    if (err && err.auth) return markNeedsReconnect();
    setSyncPill("err", navigator.onLine === false ? "pill_offline" : pillKey);
    showToast(tf(toastKey, { e: (err && err.message) || err }), { error: true });
  }

  async function refreshDriveSnapshots() {
    if (state.source !== "drive" || state.syncing || !(await ensureToken())) return;
    const run = beginSync();
    let needPush = false;
    setSyncPill("syncing", "pill_syncing");
    try {
      const files = await listDriveSnapshots();
      const prevProfileId = state.profileId;
      const target = files.find((f) => f.profileId === state.profileId) || files[0];
      if (!target) {
        setSyncPill("ok", "pill_empty");
        showToast(t("toast_no_backup"));
        return;
      }
      state.activeFileId = target.id;
      state.activeFileName = target.name;
      state.profileId = target.profileId;
      localStorage.setItem("ja_web_profile_id", state.profileId);

      const prevVersion = prevProfileId === target.profileId ? state.remoteVersion : "";
      const cloudBytes = await downloadDriveFile(target.id);
      const parsed = await Sync.parseSnapshotZip(window.JSZip, cloudBytes);
      state.remoteVersion = String(target.version || "");
      state.originalZipBytes = cloudBytes;
      state.manifest = parsed.manifest || {};
      state.profile = parsed.profile || {};
      state.profileName = parsed.profileName || state.profileId;
      state.jobsPath = parsed.jobsPath;
      state.eventsPath = parsed.eventsPath;
      state.reviewsPath = parsed.reviewsPath;
      state.reachouts = parsed.reachouts || [];

      // Merge local edits only into the same profile's snapshot; never mix profiles.
      const sameProfile = prevProfileId === target.profileId;
      state.tombstones = Sync.mergeTombstones(sameProfile ? state.tombstones : [], parsed.tombstones);
      state.prefs = Sync.mergePrefs(sameProfile ? state.prefs : {}, parsed.prefs);
      if (state.dirty && state.jobs.length > 0 && sameProfile) {
        const merged = Sync.mergeJobs(state.jobs, parsed.jobs, state.tombstones);
        state.jobs = merged.jobs;
        state.events = Sync.mergeStatusEvents(state.events, parsed.events, state.tombstones);
        state.companyReviews = Sync.mergeCompanyReviews(state.companyReviews, parsed.companyReviews, state.tombstones);
        state.mobileRequests = Sync.mergeMobileRequests(state.mobileRequests, parsed.mobileRequests);
        needPush = true;
      } else {
        state.jobs = parsed.jobs;
        state.events = parsed.events;
        state.companyReviews = parsed.companyReviews || {};
        state.mobileRequests = parsed.mobileRequests;
        state.dirty = false;
      }
      const m = parsed.manifest || {};
      if (prevVersion && prevVersion !== state.remoteVersion && m.device_id !== state.deviceId) {
        showToast(tf("toast_updated_from", { d: m.device_name || m.device || "Desktop" }));
      }

      saveLocalCache();
      loadSavedDefaultFilters();
      applySyncedPrefs();
      setSyncPill(needPush ? "dirty" : "ok", needPush ? "pill_saving_soon" : "pill_synced");
      renderAll();
    } catch (err) {
      handleSyncError(err, "pill_sync_error", "toast_sync_failed");
    } finally {
      endSync(run);
    }
    if (needPush) await pushCurrentSnapshot();
  }

  // Single-flight: a push requested while one runs is queued and runs once afterwards;
  // every caller's promise settles only after the queued run.
  let pushChain = null;
  let pushPending = false;
  function pushCurrentSnapshot() {
    if (pushChain) {
      pushPending = true;
      return pushChain;
    }
    pushChain = (async () => {
      do {
        pushPending = false;
        await pushOnce();
      } while (pushPending && state.dirty);
    })().finally(() => {
      pushChain = null;
    });
    return pushChain;
  }

  async function pushOnce() {
    if (state.source !== "drive") {
      saveLocalCache();
      setSyncPill("dirty", localModePillKey());
      return;
    }
    await waitForSync();
    if (!(await ensureToken())) {
      saveLocalCache();
      if (!state.needsReconnect) setSyncPill("dirty", "pill_saved_offline");
      return;
    }
    const run = beginSync();
    setSyncPill("syncing", "pill_saving");
    try {
      let uploadedOk = false;
      // Re-download + re-merge if Desktop changed the file between our download and upload (max 3 tries).
      for (let attempt = 0; attempt < 3 && !uploadedOk; attempt++) {
        let baseVersion = "";
        if (state.activeFileId) {
          baseVersion = await driveFileVersion(state.activeFileId);
          const latestBytes = await downloadDriveFile(state.activeFileId);
          const parsed = await Sync.parseSnapshotZip(window.JSZip, latestBytes);
          state.originalZipBytes = latestBytes;
          state.tombstones = Sync.mergeTombstones(state.tombstones, parsed.tombstones);
          state.prefs = Sync.mergePrefs(state.prefs, parsed.prefs);
          const merged = Sync.mergeJobs(state.jobs, parsed.jobs, state.tombstones);
          state.jobs = merged.jobs;
          state.events = Sync.mergeStatusEvents(state.events, parsed.events, state.tombstones);
          state.companyReviews = Sync.mergeCompanyReviews(state.companyReviews, parsed.companyReviews, state.tombstones);
          state.mobileRequests = Sync.mergeMobileRequests(state.mobileRequests, parsed.mobileRequests);
          // Fresh download wins (resume_blobs, job_counts, heartbeat); repackSnapshotZip re-applies this device's own fields
          state.manifest = Object.assign({}, state.manifest || {}, parsed.manifest || {});
        }
        const { bytes, manifest } = await Sync.repackSnapshotZip(window.JSZip, state.originalZipBytes, state);
        if (state.activeFileId && baseVersion && (await driveFileVersion(state.activeFileId)) !== baseVersion) continue;
        const uploaded = await uploadDriveFile(bytes, state.activeFileName, state.activeFileId);
        state.activeFileId = uploaded.id || state.activeFileId;
        state.remoteVersion = String(uploaded.version || "");
        state.originalZipBytes = bytes;
        state.manifest = manifest;
        uploadedOk = true;
      }
      if (!uploadedOk) throw new Error(t("err_drive_busy"));
      state.dirty = false;
      saveLocalCache();
      applySyncedPrefs();
      setSyncPill("ok", "pill_synced");
      renderAll();
    } catch (err) {
      saveLocalCache();
      handleSyncError(err, "pill_push_error", "toast_push_failed");
    } finally {
      endSync(run);
    }
  }

  function scheduleAutoSync(delayMs = 2000) {
    state.dirty = true;
    saveLocalCache();
    clearTimeout(state.syncTimer);
    if (state.source !== "drive") {
      setSyncPill("dirty", localModePillKey());
      return;
    }
    const canSync = hasValidToken() || Boolean(state.user);
    if (!state.needsReconnect) setSyncPill("dirty", canSync ? "pill_saving_soon" : "pill_saved_offline");
    if (canSync && !state.needsReconnect) {
      state.syncTimer = setTimeout(() => pushCurrentSnapshot(), delayMs);
    }
  }

  // Manual sync (pill / Sync Now): push pending edits, else pull.
  function manualSync() {
    if (state.source !== "drive") return showToast(t("toast_local_paused"));
    if (state.needsReconnect || (!hasValidToken() && state.user)) return startGoogleSignIn();
    if (!hasValidToken()) return switchTab("setup");
    if (state.dirty) pushCurrentSnapshot();
    else refreshDriveSnapshots();
  }

  // Cheap remote-change check: list metadata only, full pull only when the Drive version moved.
  async function pollRemoteOnce() {
    if (state.source !== "drive" || !hasValidToken() || state.syncing || state.dirty) return;
    try {
      const files = await listDriveSnapshots();
      const cur = files.find((f) => f.profileId === state.profileId);
      if (cur && String(cur.version || "") !== state.remoteVersion) await refreshDriveSnapshots();
    } catch (_) {}
  }

  let pollGen = 0;
  function startBackgroundPolling() {
    clearTimeout(state.pollTimer);
    if (state.source !== "drive") return;
    const gen = ++pollGen; // a restart retires any tick still awaiting
    const tick = async () => {
      if (state.source !== "drive" || gen !== pollGen) return;
      await pollRemoteOnce();
      if (gen === pollGen) state.pollTimer = setTimeout(tick, document.hidden ? 60000 : 15000);
    };
    state.pollTimer = setTimeout(tick, document.hidden ? 60000 : 15000);
  }

  // ---------------- Desktop Remote Commands ----------------

  async function sendRemoteCommandNow(patch, okMsg) {
    if (state.source !== "drive") {
      showToast(t("toast_local_paused"));
      return;
    }
    if (!hasValidToken() && !state.user) {
      showToast(
        state.lang === "id"
          ? "Silakan klik Masuk dengan Google dulu agar perintah bisa dikirim ke Desktop!"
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
      <input id="remoteSearchKwInput" type="text" aria-label="${esc(t("remote_search"))}" placeholder="${esc(t("ph_remote_kw"))}" value="${esc(
        state.mobileRequests.search_query || ""
      )}" class="h-8 w-full rounded-md border border-zinc-200 bg-white px-2.5 text-xs dark:border-zinc-700 dark:bg-zinc-950" />`,
      [
        { label: t("cancel"), cls: "inline-flex h-8 items-center rounded-md border border-zinc-200 bg-white px-3 text-xs font-medium text-zinc-700 hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-200", onClick: closeModal },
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
      showToast(t("toast_no_public_url"));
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
      green: { lbl: t("v_green"), cls: "border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-800/80 dark:bg-emerald-950 dark:text-emerald-200" },
      mixed: { lbl: t("v_mixed"), cls: "border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-800/80 dark:bg-amber-950 dark:text-amber-200" },
      red: { lbl: t("v_red"), cls: "border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-800/80 dark:bg-rose-950 dark:text-rose-200" },
      unknown: { lbl: t("v_unknown"), cls: "border-zinc-200 bg-zinc-100 text-zinc-600 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-300" },
    };
    const m = map[review.verdict] || map.unknown;
    const starSvg = '<svg class="h-3 w-3 shrink-0" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 2l3.09 6.26L22 9.27l-5 4.87 1.18 6.88L12 17.77l-6.18 3.25L7 14.14 2 9.27l6.91-1.01L12 2z"/></svg>';
    const rat = review.rating ? ` <span class="inline-flex items-center gap-0.5 font-mono">${starSvg}${Number(review.rating).toFixed(1)}</span>` : "";
    return `<span class="inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[11px] font-medium ${m.cls}"><span>${esc(m.lbl)}</span>${rat}</span>`;
  }

  // ---------------- Deep intel / company profile (parity with the desktop drawer) ----------------
  // "3 days ago" / "in 2 days" in the UI language; the absolute value rides in the custom tooltip.
  function relTime(iso) {
    const d = new Date(iso);
    if (!iso || Number.isNaN(d.getTime())) return "";
    const secs = (d.getTime() - Date.now()) / 1000;
    const a = Math.abs(secs);
    const [n, unit] = a < 3600 ? [secs / 60, "minute"] : a < 86400 ? [secs / 3600, "hour"] : a < 86400 * 45 ? [secs / 86400, "day"] : a < 86400 * 365 ? [secs / 2592000, "month"] : [secs / 31536000, "year"];
    return new Intl.RelativeTimeFormat(state.lang, { numeric: "auto" }).format(Math.round(n), unit);
  }
  function timeHtml(iso) {
    const rel = relTime(iso);
    if (!rel) return esc(iso);
    const abs = String(iso).length <= 10 ? String(iso) : formatLocalTime(iso);
    return `<time datetime="${esc(iso)}" data-tip="${esc(abs)}">${esc(rel)}</time>`;
  }
  const numOrNull = (v) => (v === null || v === undefined || v === "" || !Number.isFinite(Number(v)) ? null : Number(v));
  const fmtNum = (v) => Number(v).toLocaleString(locale(), { maximumFractionDigits: 1 });

  // Same display format as the desktop fmtSalary: "Rp 5–6,5jt", "$80k–160k/yr"; unparseable strings come back unchanged.
  function fmtSalary(raw) {
    const src = String(raw || "").trim();
    if (!src) return "";
    const s = src.toLowerCase();
    const cur = /\b(rp|idr)/.test(s) ? "IDR" : /\bsgd\b/.test(s) ? "SGD" : /\busd\b/.test(s) || s.includes("$") ? "USD" : "";
    if (!cur) return src;
    const per = /\b(year|yr|annum|tahun)\b/.test(s) ? "/yr" : "";
    const toks = [...s.matchAll(/(\d+(?:[.,]\d+)*)\s*(jt|juta|k|rb)?/g)]
      .map((m) => {
        const tk = m[1];
        let n;
        if (/^\d{1,3}(\.\d{3})+$/.test(tk)) n = Number(tk.replace(/\./g, ""));
        else if (/^\d{1,3}(,\d{3})+$/.test(tk)) n = Number(tk.replace(/,/g, ""));
        else n = Number(tk.replace(",", "."));
        return { n, suf: m[2] || "" };
      })
      .filter((x) => Number.isFinite(x.n) && x.n > 0);
    if (!toks.length || toks.length > 2) return src;
    const lastSuf = toks[toks.length - 1].suf;
    const mult = (suf) => (suf === "jt" || suf === "juta" ? 1e6 : suf === "k" || suf === "rb" ? 1e3 : 1);
    const vals = toks.map((x) => x.n * mult(x.suf || (x.n < 1000 ? lastSuf : "")));
    const [lo, hi] = [vals[0], vals[vals.length - 1]];
    const dec = (v, sep) => String(Math.round(v * 10) / 10).replace(".", sep);
    if (cur === "IDR") {
      if (hi < 1e5) return src;
      const f = (v) => dec(v / 1e6, ",");
      return `Rp ${lo === hi ? f(lo) : `${f(lo)}–${f(hi)}`}jt${per}`;
    }
    const f = (v) => (v >= 1000 ? `${dec(v / 1e3, ".")}k` : dec(v, "."));
    return `${cur === "USD" ? "$" : "SGD "}${lo === hi ? f(lo) : `${f(lo)}–${f(hi)}`}${per}`;
  }
  function intelSalary(intel) {
    const lo = numOrNull(intel.salary_min);
    const hi = numOrNull(intel.salary_max);
    if (lo === null && hi === null) return intel.salary_text ? fmtSalary(intel.salary_text) : "";
    const per = String(intel.salary_period || "").toLowerCase();
    const raw = `${intel.salary_currency || ""} ${lo ?? hi}${hi !== null && lo !== null && hi !== lo ? ` - ${hi}` : ""}${per === "year" ? " per year" : ""}`.trim();
    return fmtSalary(raw) + (per === "hour" ? "/hr" : "");
  }
  const intelSalaryHiddenKnown = (intel) => intel.salary_visible === false && (numOrNull(intel.salary_min) !== null || numOrNull(intel.salary_max) !== null || !!intel.salary_text);
  const CHIP = "inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[11px] font-medium";
  const CHIP_AMBER = "border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-800/70 dark:bg-amber-950 dark:text-amber-200";
  const CHIP_ZINC = "border-zinc-200 bg-zinc-100 text-zinc-700 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-200";
  const CHIP_VIOLET = "border-violet-200 bg-violet-50 text-violet-700 dark:border-violet-800/70 dark:bg-violet-950 dark:text-violet-200";
  const LINK_CLS = "inline-flex items-center gap-0.5 underline decoration-zinc-300 underline-offset-2 hover:text-zinc-950 dark:decoration-zinc-600 dark:hover:text-white";
  function insightIcon(txt) {
    const s = String(txt);
    if (/^Reposted/i.test(s)) return ICON.repeat;
    if (/Applicant pressure/i.test(s)) return ICON.trend;
    if (/views/i.test(s)) return ICON.eye;
    if (/salary/i.test(s)) return ICON.wallet;
    if (/Recruiter|respond|response/i.test(s)) return ICON.users;
    if (/Urgent/i.test(s)) return ICON.zap;
    if (/rated/i.test(s)) return ICON.star;
    if (/^Company/i.test(s)) return ICON.building;
    if (/Posted|Closes|expired/i.test(s)) return ICON.clock;
    return ICON.info;
  }
  const kvRow = (k, v) =>
    v === "" || v === null || v === undefined || v === false
      ? ""
      : `<div class="flex items-baseline justify-between gap-3"><dt class="shrink-0 text-zinc-500">${esc(t(k))}</dt><dd class="flex min-w-0 flex-wrap items-center justify-end gap-1 text-right font-medium text-zinc-800 dark:text-zinc-100">${v}</dd></div>`;
  const kvHead = (k) => `<h4 class="mb-1.5 text-[11px] font-semibold text-zinc-500">${esc(t(k))}</h4>`;

  // insight_items [{code, params}] (platforms/intel.py) -> UI-language sentence; relative times computed now, not at scrape time.
  const INSIGHT_ICON = { reposted_gap: 'repeat', reposted: 'repeat', posted: 'clock', applicant_pressure: 'trend', views: 'eye', salary_hidden: 'wallet', salary: 'wallet', recruiter_active: 'users', response_rate: 'users', responsiveness: 'users', urgent: 'zap', expires: 'clock', company: 'building', rating: 'star' };
  const insDate = (iso) => { const d = new Date(String(iso).slice(0, 10) + 'T00:00:00'); return Number.isNaN(d.getTime()) ? String(iso) : d.toLocaleDateString(locale(), { day: 'numeric', month: 'short', year: 'numeric' }); };
  // Date-only values count calendar days ("today", "2 days ago") instead of hours since UTC midnight.
  function insRel(iso) {
    if (String(iso).length > 10) return relTime(iso);
    const d = new Date(String(iso) + 'T00:00:00');
    if (Number.isNaN(d.getTime())) return '';
    return new Intl.RelativeTimeFormat(state.lang, { numeric: 'auto' }).format(Math.round((d.getTime() - new Date().setHours(0, 0, 0, 0)) / 864e5), 'day');
  }
  function insightText(it) {
    const p = it.params || {};
    switch (it.code) {
      case 'reposted_gap': return tf('ins_reposted_gap', { n: fmtNum(p.days), date: insDate(p.original) });
      case 'reposted': return tf('ins_reposted');
      case 'posted': return tf('ins_posted', { rel: insRel(p.at) });
      case 'applicant_pressure': {
        const ms = p.listed ? new Date(String(p.listed).slice(0, 10) + 'T00:00:00').getTime() : NaN;
        const perDay = Number.isFinite(ms) ? p.applicants / Math.max(1, Math.floor((Date.now() - ms) / 864e5)) : Number(p.per_day);
        const level = Number.isFinite(ms) ? (perDay >= 20 ? 'high' : perDay >= 5 ? 'moderate' : 'low') : p.level;
        return tf('ins_pressure', { level: tf('ins_level_' + level), rate: perDay < 1 ? fmtNum(perDay) : fmtNum(Math.round(perDay)), n: fmtNum(p.applicants) });
      }
      case 'views': return tf('ins_views', { views: fmtNum(p.views), pct: Math.round(p.applicants / p.views * 100) });
      case 'salary_hidden': return tf('ins_salary_hidden', { salary: fmtSalary(p.salary) });
      case 'salary': return tf('ins_salary', { salary: fmtSalary(p.salary) });
      case 'recruiter_active': return tf('ins_recruiter', { rel: insRel(p.at) });
      case 'response_rate': return tf('ins_response', { rate: fmtNum(p.rate) });
      case 'responsiveness': return String(p.text || '');
      case 'urgent': return tf('ins_urgent');
      case 'expires': {
        const past = new Date(String(p.at).slice(0, 10) + 'T23:59:59').getTime() < Date.now();
        return past ? tf('ins_expired', { rel: insRel(p.at) }) : tf('ins_closes', { rel: insRel(p.at), date: insDate(p.at) });
      }
      case 'company': {
        const size = String(p.size || '');
        const bits = [size && (/employee/i.test(size) ? size : tf('ins_employees', { size })), p.industry].filter(Boolean);
        return tf('ins_company', { bits: bits.join(' · ') });
      }
      case 'rating': return p.reviews ? tf('ins_rating_reviews', { rating: fmtNum(p.rating), n: fmtNum(p.reviews) }) : tf('ins_rating', { rating: fmtNum(p.rating) });
      default: return '';
    }
  }
  // Structured items when present; old payloads only carry English insight strings.
  function insightRows(intel) {
    const items = Array.isArray(intel.insight_items) ? intel.insight_items.filter(x => x && x.code) : [];
    if (items.length) return items.map(it => [ICON[INSIGHT_ICON[it.code]] || ICON.info, insightText(it)]).filter(([, s]) => s);
    return (Array.isArray(intel.insights) ? intel.insights.filter(Boolean) : []).map(s => [insightIcon(s), s]);
  }

  // Deep intel (jobauto/platforms/base.py key table): insights list + grouped key/value rows; empty rows dropped.
  function intelDetailHtml(intel) {
    const txt = (v) => (v === null || v === undefined || v === "" ? "" : esc(String(v)));
    const chip = (label, cls) => `<span class="${CHIP} ${cls}">${esc(label)}</span>`;
    const listed = intel.listed_at || intel.posted_at || "";
    const listedMs = listed ? new Date(listed).getTime() : NaN;
    const ageDays = Number.isFinite(listedMs) ? Math.max(1, (Date.now() - listedMs) / 864e5) : null;
    const apps = numOrNull(intel.applicants_num) || null;
    const sal = intelSalary(intel) || (intel.hidden_salary ? fmtSalary(intel.hidden_salary) : "");
    const salHidden = intelSalaryHiddenKnown(intel) || (!intel.salary_min && !!intel.hidden_salary);
    const rating = numOrNull(intel.company_rating);
    const rate = numOrNull(intel.employer_response_rate);
    const exp = numOrNull(intel.min_experience_years);
    const repostChip = intel.reposted ? chip(t("intel_reposted"), CHIP_AMBER) : "";
    const groups = [
      ["intel_g_timing", [
        kvRow("intel_listed", listed ? timeHtml(listed) + (intel.original_listed_at ? "" : repostChip) : txt(intel.posted_text)),
        kvRow("intel_first_listed", intel.original_listed_at && timeHtml(intel.original_listed_at) + repostChip),
        kvRow("intel_updated", intel.updated_at && timeHtml(intel.updated_at)),
        kvRow("intel_expires", (intel.expires_at || intel.valid_through) && timeHtml(intel.expires_at || intel.valid_through)),
        kvRow("intel_job_age", txt(intel.job_age_text)),
        kvRow("intel_recruiter_active", intel.recruiter_last_active ? timeHtml(intel.recruiter_last_active) : txt(intel.hr_active)),
        kvRow("intel_status", intel.job_status && String(intel.job_status).toLowerCase() !== "active" ? txt(intel.job_status) : ""),
      ]],
      ["intel_g_demand", [
        kvRow("intel_signal", intel.ghostRisk ? `<span class="text-rose-600 dark:text-rose-300">${esc(t("badge_ghost_risk"))}</span>` : txt(intel.signal_label)),
        kvRow("intel_applicants", apps ? fmtNum(apps) : txt(intel.applicants_text || intel.applicants_count)),
        kvRow("intel_views", numOrNull(intel.views) ? fmtNum(intel.views) : ""),
        kvRow("intel_per_day", apps && ageDays ? fmtNum(apps / ageDays) : ""),
        kvRow("intel_openings", numOrNull(intel.openings) ? fmtNum(intel.openings) : ""),
        kvRow("intel_urgent", intel.urgently_hiring ? `<span class="inline-flex items-center gap-1 text-amber-700 dark:text-amber-300">${ICON.zap}${esc(t("intel_yes"))}</span>` : ""),
        kvRow("intel_early", intel.early_applicant ? esc(t("intel_yes")) : ""),
      ]],
      ["intel_g_pay", [
        kvRow("intel_salary", sal && `<span class="font-mono">${esc(sal)}</span>${salHidden ? chip(t("intel_salary_hidden"), CHIP_VIOLET) : ""}`),
        kvRow("intel_employment", txt(intel.employment_type)),
      ]],
      ["intel_g_role", [
        kvRow("intel_workplace", txt(intel.workplace_type)),
        kvRow("intel_seniority", txt(intel.seniority)),
        kvRow("intel_experience", exp !== null ? esc(tf("intel_years", { n: fmtNum(exp) })) : ""),
        kvRow("intel_education", txt(intel.education)),
        kvRow("intel_department", txt(intel.department)),
        kvRow("intel_classification", txt(intel.classification)),
        kvRow("intel_tags", Array.isArray(intel.tags) && intel.tags.length ? esc(intel.tags.slice(0, 6).join(", ")) : ""),
      ]],
      ["intel_g_company", [
        kvRow("intel_size", txt(intel.company_size)),
        kvRow("intel_industry", txt(intel.company_industry)),
        kvRow("intel_rating", rating ? `<span class="inline-flex items-center gap-1"><span class="text-amber-500">${ICON.star}</span><span class="font-mono">${rating.toFixed(1)}</span></span>` : ""),
        kvRow("intel_reviews", numOrNull(intel.company_review_count) ? fmtNum(intel.company_review_count) : ""),
        kvRow("intel_verified", intel.company_verified ? `<span class="inline-flex items-center gap-1 text-sky-700 dark:text-sky-300">${ICON.badgeCheck}${esc(t("intel_yes"))}</span>` : ""),
        kvRow("intel_response", rate !== null ? `${Math.round(rate)}%` : ""),
        kvRow("intel_responsiveness", txt(intel.employer_responsiveness)),
        kvRow("intel_advertiser", txt(intel.advertiser)),
        kvRow("intel_company_page", intel.company_url && safeUrl(intel.company_url) !== "#" ? `<a href="${esc(safeUrl(intel.company_url))}" target="_blank" rel="noopener noreferrer" class="${LINK_CLS}">${esc(t("intel_open"))}${ICON.external}</a>` : ""),
      ]],
    ]
      .map(([k, rows]) => [k, rows.filter(Boolean)])
      .filter(([, rows]) => rows.length);
    const parts = [];
    const ins = insightRows(intel);
    if (ins.length) {
      parts.push(`<section>${kvHead("intel_insights")}<ul class="flex flex-col gap-1.5">${ins.map(([ico, x]) => `<li class="flex items-start gap-2 leading-snug text-zinc-700 dark:text-zinc-300"><span class="mt-px shrink-0 text-zinc-500">${ico}</span><span>${esc(x)}</span></li>`).join("")}</ul></section>`);
    }
    if (groups.length) {
      parts.push(`<div class="grid grid-cols-1 gap-x-6 gap-y-3 sm:grid-cols-2">${groups.map(([k, rows]) => `<section class="min-w-0">${kvHead(k)}<dl class="flex flex-col gap-1">${rows.join("")}</dl></section>`).join("")}</div>`);
    }
    const team = Array.isArray(intel.hiring_team) && intel.hiring_team.length ? intel.hiring_team : intel.hiring_manager_name ? [{ name: intel.hiring_manager_name, url: intel.hiring_manager_url }] : [];
    if (team.length) {
      parts.push(`<section>${kvHead("intel_hiring_team")}<ul class="flex flex-col gap-1">${team.slice(0, 5).map((m) => {
        const name = esc(m.name || t("intel_open_profile"));
        const nm = m.url && safeUrl(m.url) !== "#"
          ? `<a href="${esc(safeUrl(m.url))}" target="_blank" rel="noopener noreferrer" class="${LINK_CLS} font-medium text-zinc-800 dark:text-zinc-100">${name}${ICON.external}</a>`
          : `<span class="font-medium text-zinc-800 dark:text-zinc-100">${name}</span>`;
        return `<li class="flex min-w-0 items-baseline gap-2">${nm}${m.title ? `<span class="min-w-0 truncate text-zinc-500">${esc(m.title)}</span>` : ""}</li>`;
      }).join("")}</ul></section>`);
    }
    const srcs = Array.isArray(intel.deep_sources) ? intel.deep_sources : [];
    if (srcs.length) {
      parts.push(`<div class="text-[11px] text-zinc-500">${esc(tf("intel_from", { src: srcs.map((x) => (I18N.en["intel_src_" + x] ? t("intel_src_" + x) : x)).join(", ") }))}</div>`);
    }
    return parts.length ? parts.join('<div class="border-t border-zinc-200 dark:border-zinc-800"></div>') : `<div class="text-zinc-500">${esc(t("intel_available"))}</div>`;
  }

  // Up to two decision signals for list cards (reposted, hidden-but-known salary, applicant count).
  function intelCardChipsHtml(intel, job) {
    if (!intel) return "";
    const out = [];
    if (intel.reposted && !intel.ghostRisk) out.push(`<span class="${CHIP} ${CHIP_AMBER}">${esc(t("intel_reposted"))}</span>`);
    if (!job.salary && intelSalaryHiddenKnown(intel)) out.push(`<span class="${CHIP} font-mono ${CHIP_VIOLET}">${esc(tf("intel_hidden_sal_chip", { s: intelSalary(intel) }))}</span>`);
    const n = numOrNull(intel.applicants_num);
    if (n) out.push(`<span class="${CHIP} ${CHIP_ZINC}"><span class="text-zinc-500">${ICON.users}</span>${esc(tf("intel_applicants_n", { n: fmtNum(n) }))}</span>`);
    return out.slice(0, 2).join("");
  }

  // read_company_profile shape: rating, review_count, recommend_pct, rating_breakdown{label: 0-5}, size,
  // industry, headquarters, founded, employee_count, url, source.
  function companyProfileHtml(p) {
    if (!p || typeof p !== "object") return "";
    const rating = numOrNull(p.rating);
    const rec = numOrNull(p.recommend_pct);
    const facts = [
      kvRow("intel_rating", rating ? `<span class="inline-flex items-center gap-1"><span class="text-amber-500">${ICON.star}</span><span class="font-mono">${rating.toFixed(1)}</span>${numOrNull(p.review_count) ? `<span class="font-normal text-zinc-500">(${esc(fmtNum(p.review_count))})</span>` : ""}</span>` : ""),
      kvRow("co_recommend", rec !== null ? `${Math.round(rec)}%` : ""),
      kvRow("intel_size", p.size ? esc(p.size) : ""),
      kvRow("co_employees", numOrNull(p.employee_count) ? esc(fmtNum(p.employee_count)) : ""),
      kvRow("intel_industry", p.industry ? esc(p.industry) : ""),
      kvRow("co_hq", p.headquarters ? esc(p.headquarters) : ""),
      kvRow("co_founded", numOrNull(p.founded) ? esc(String(p.founded)) : ""),
      kvRow("intel_company_page", p.url && safeUrl(p.url) !== "#" ? `<a href="${esc(safeUrl(p.url))}" target="_blank" rel="noopener noreferrer" class="${LINK_CLS}">${esc(p.source || t("intel_open"))}${ICON.external}</a>` : ""),
    ].filter(Boolean);
    const bd = p.rating_breakdown && typeof p.rating_breakdown === "object" ? Object.entries(p.rating_breakdown).filter(([, v]) => numOrNull(v) !== null) : [];
    const bars = bd
      .map(([label, v]) => {
        const n = Math.max(0, Math.min(5, Number(v)));
        return `<div class="grid grid-cols-[minmax(0,1fr)_4.5rem_1.75rem] items-center gap-2"><span class="truncate text-zinc-600 dark:text-zinc-400" data-tip="${esc(label)}">${esc(label)}</span><span class="h-1.5 overflow-hidden rounded-full bg-zinc-200 dark:bg-zinc-800" aria-hidden="true"><span class="block h-full rounded-full bg-amber-500" style="width:${((n / 5) * 100).toFixed(0)}%"></span></span><span class="text-right font-mono text-zinc-700 dark:text-zinc-300"><span class="sr-only">${esc(label)}: </span>${n.toFixed(1)}<span class="sr-only"> / 5</span></span></div>`;
      })
      .join("");
    if (!facts.length && !bars) return "";
    return `<div class="mt-2 grid grid-cols-1 gap-x-6 gap-y-3 border-t border-zinc-200 pt-2.5 dark:border-zinc-800 sm:grid-cols-2">${facts.length ? `<section class="min-w-0">${kvHead("co_profile")}<dl class="flex flex-col gap-1">${facts.join("")}</dl></section>` : ""}${bars ? `<section class="min-w-0">${kvHead("co_breakdown")}<div class="flex flex-col gap-1.5">${bars}</div></section>` : ""}</div>`;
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
    if ($("railQueueMeta")) $("railQueueMeta").textContent = tf("rail_ready", { n: queueCount });
    if ($("railTrackerMeta")) $("railTrackerMeta").textContent = tf("rail_tracked", { n: trackedCount });
    if ($("welcomeCard")) {
      const showWelcome = state.jobs.length === 0 && !hasValidToken() && state.activeTab !== "setup";
      $("welcomeCard").classList.toggle("hidden", !showWelcome);
      $("welcomeCard").classList.toggle("flex", showWelcome);
    }
    if ($("topSignInBtn")) {
      $("topSignInBtn").classList.toggle("hidden", hasValidToken());
    }
    // Demo / Local ZIP mode banner with the way back to Drive.
    const local = state.source !== "drive";
    $("modeBanner").classList.toggle("hidden", !local);
    $("modeBanner").classList.toggle("flex", local);
    if (local) $("modeBannerText").textContent = t(state.source === "demo" ? "banner_demo" : "banner_zip");
  }

  function renderAccountCard() {
    const connected = hasValidToken();
    const displayName = (state.user && (state.user.name || state.user.email)) || state.profileName || t("not_signed_in");
    const initials = displayName
      .split(/\s+/)
      .filter(Boolean)
      .slice(0, 2)
      .map((w) => w[0].toUpperCase())
      .join("") || "JA";

    if ($("railUserAvatar")) $("railUserAvatar").textContent = initials;
    if ($("railUserName")) $("railUserName").textContent = state.profileName || displayName;
    if ($("railUserEmail")) $("railUserEmail").textContent = (state.user && state.user.email) || (connected ? t("connected") : t("sign_in_to_sync"));

    if ($("accountName")) $("accountName").textContent = state.user ? state.user.name || state.user.email : t("drive_cloud_sync");
    if ($("accountEmail")) $("accountEmail").textContent = state.user ? `${state.user.email} · ${t("private_appdata")}` : t("private_free");
    if ($("accountBadge")) {
      $("accountBadge").textContent = connected ? t("connected") : t("offline");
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
      $("lastSyncInfo").textContent = ts ? tf("last_sync", { ts: formatLocalTime(ts), dev: dev || "Desktop" }) : t("not_synced");
    }
  }

  function renderProfileSwitcher() {
    const sel = $("profileSwitcher");
    if (!sel) return;
    if (!state.driveFiles.length) {
      sel.innerHTML = `<option value="default">${esc(t("default_profile"))} (jobauto-cloud-sync-v1.zip)</option>`;
      return;
    }
    sel.innerHTML = state.driveFiles
      .map(
        (f) =>
          `<option value="${esc(f.profileId)}" ${f.profileId === state.profileId ? "selected" : ""}>${esc(
            f.profileId === "default" ? t("default_profile") : f.profileId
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
      badge.className = "inline-flex items-center gap-1 rounded border border-emerald-200 bg-emerald-50 px-1.5 py-0.5 font-mono text-[11px] font-medium text-emerald-700 dark:border-emerald-800/80 dark:bg-emerald-950 dark:text-emerald-200";
      badge.textContent = t("desk_online");
      txt.textContent = `${state.manifest.device || "Desktop"} · ${mins <= 1 ? t("desk_just_now") : tf("desk_mins_ago", { n: mins })}`;
      if (railMeta) railMeta.textContent = t("rail_desk_online");
    } else if (mins !== null) {
      badge.className = "inline-flex items-center gap-1 rounded border border-zinc-200 bg-white px-1.5 py-0.5 font-mono text-[11px] font-medium text-zinc-600 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-300";
      badge.textContent = t("desk_idle");
      txt.textContent = tf("desk_last_seen", { ts: formatLocalTime(hb) });
      if (railMeta) railMeta.textContent = t("rail_desk_idle");
    } else {
      badge.className = "inline-flex items-center gap-1 rounded border border-zinc-200 bg-white px-1.5 py-0.5 font-mono text-[11px] font-medium text-zinc-600 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-300";
      badge.textContent = t("desk_standby");
      txt.textContent = t("desk_sign_in");
      if (railMeta) railMeta.textContent = t("rail_desk_standby");
    }

    const req = state.mobileRequests || {};
    const pendingParts = [];
    if (req.request_sync) pendingParts.push(t("q_sync"));
    if (req.request_search) pendingParts.push(req.search_query ? `${t("q_search")} "${req.search_query}"` : t("q_search"));
    if (req.intel_urls && req.intel_urls.length) pendingParts.push(tf("q_intel", { n: req.intel_urls.length }));
    const qBadge = $("remoteQueueBadge");
    if (pendingParts.length > 0) {
      qBadge.textContent = tf("queued", { list: pendingParts.join(" + ") });
      qBadge.classList.remove("hidden");
    } else {
      qBadge.classList.add("hidden");
    }

    const lf = $("remoteLastFulfilled");
    if (lf) {
      if (req.last_fulfilled_at && req.last_fulfilled_summary) {
        lf.innerHTML = `<svg class="ico ico-sm shrink-0 text-emerald-600 dark:text-emerald-400" viewBox="0 0 24 24" aria-hidden="true"><polyline points="20 6 9 17 4 12"/></svg><span>Desktop (${esc(formatLocalTime(req.last_fulfilled_at))}): ${esc(req.last_fulfilled_summary)}</span>`;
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
      evList.innerHTML = `<div class="px-4 py-4 text-xs text-zinc-500">${esc(t("no_updates"))}</div>`;
      return;
    }
    evList.innerHTML = state.events
      .slice(0, 12)
      .map(
        (ev, idx) => `
        <div data-ev-idx="${idx}" tabindex="0" role="button" class="flex cursor-pointer flex-col gap-1.5 px-3.5 py-2.5 text-xs transition hover:bg-zinc-50 dark:hover:bg-zinc-800/40 sm:flex-row sm:items-center sm:justify-between sm:gap-3 sm:px-4">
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
            <span class="hidden font-mono text-[11px] text-zinc-400 sm:inline">${esc(formatLocalTime(ev.created_at))}</span>
          </div>
        </div>`
      )
      .join("");

    evList.querySelectorAll("[data-ev-idx]").forEach((el) => {
      el.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          el.click();
        }
      });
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
      `<option value="all">${esc(t("all_platforms"))}</option>` +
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
      quickMove = `<button data-move="interview" data-key="${esc(key)}" type="button" class="inline-flex items-center gap-1 rounded border border-zinc-200 bg-zinc-50 px-1.5 py-0.5 text-[11px] font-medium text-zinc-700 hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-200">${ICON.arrowRight}${esc(t("move_interview"))}</button>`;
    } else if (j.status === "interview") {
      quickMove = `
        <button data-move="archived" data-key="${esc(key)}" type="button" class="rounded border border-zinc-200 bg-zinc-50 px-1.5 py-0.5 text-[11px] font-medium text-zinc-600 hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-300">${esc(t("move_archive"))}</button>
        <button data-move="offer" data-key="${esc(key)}" type="button" class="inline-flex items-center gap-1 rounded border border-zinc-200 bg-zinc-50 px-1.5 py-0.5 text-[11px] font-medium text-zinc-700 hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-200">${ICON.arrowRight}${esc(t("move_offer"))}</button>`;
    }

    return `
      <div data-job-key="${esc(key)}" class="cursor-pointer rounded-lg border border-zinc-200 bg-white p-3 shadow-2xs transition hover:border-zinc-300 dark:border-zinc-800 dark:bg-zinc-900 dark:hover:border-zinc-700">
        <div class="flex items-center justify-between gap-2">
          <div class="flex min-w-0 items-center gap-1.5 text-[11.5px] text-zinc-500">
            ${platformIconHtml(j.platform)}
            <span class="truncate">${esc(j.company || t("unknown_company"))}</span>
          </div>
          ${j.score ? `<span class="rounded bg-zinc-100 px-1.5 py-0.5 font-mono text-[11px] font-medium text-zinc-600 dark:bg-zinc-800 dark:text-zinc-300">${Number(j.score)}</span>` : ""}
        </div>
        <button type="button" class="card-title mt-1 block w-full text-left text-[13px] font-semibold leading-snug text-zinc-900 dark:text-zinc-100">${esc(j.title)}</button>
        <div class="mt-2 flex flex-wrap items-center gap-1">
          ${j.portal_stage ? statusBadgeHtml(j.portal_stage, j.status) : ""}
          ${coRev ? companyVerdictBadgeHtml(coRev) : ""}
          ${ghosted ? `<span class="inline-flex items-center rounded border border-rose-200 bg-rose-50 px-1.5 py-0.5 text-[11px] font-medium text-rose-700 dark:border-rose-800/80 dark:bg-rose-950 dark:text-rose-200">${esc(tf("badge_ghosted", { n: ageDays }))}</span>` : ""}
          ${j.interview_at ? `<span class="inline-flex items-center rounded border border-sky-200 bg-sky-50 px-1.5 py-0.5 font-mono text-[11px] font-medium text-sky-700 dark:border-sky-800/80 dark:bg-sky-950 dark:text-sky-200">${esc(formatLocalTime(j.interview_at))}</span>` : ""}
          ${j.salary ? `<span class="inline-flex items-center rounded border border-emerald-200 bg-emerald-50 px-1.5 py-0.5 text-[11px] font-medium text-emerald-700 dark:border-emerald-800/80 dark:bg-emerald-950 dark:text-emerald-200">${esc(j.salary)}</span>` : ""}
          ${intel && intel.ghostRisk ? `<span class="inline-flex items-center rounded border border-rose-200 bg-rose-50 px-1.5 py-0.5 text-[11px] font-medium text-rose-700 dark:border-rose-800/80 dark:bg-rose-950 dark:text-rose-200">${esc(t("badge_ghost_risk"))}</span>` : ""}
          ${intelCardChipsHtml(intel, j)}
          ${isQueuedIntel ? `<span class="inline-flex items-center rounded border border-amber-200 bg-amber-50 px-1.5 py-0.5 text-[11px] font-medium text-amber-800 dark:border-amber-800/80 dark:bg-amber-950 dark:text-amber-200">${esc(t("badge_intel_queued"))}</span>` : ""}
        </div>
        ${quickMove ? `<div class="mt-2.5 flex flex-wrap gap-1.5" data-stop="1">${quickMove}</div>` : ""}
      </div>`;
  }

  function renderTracker() {
    const baseTracked = state.jobs.filter((j) => !["new", "skipped", "failed"].includes(j.status));
    const focuses = [
      ["all", t("st_all")],
      ["active30", t("f_active30")],
      ["hr", t("f_hr")],
      ["upd7", t("f_upd7")],
    ];
    $("trackerFocusPills").innerHTML = focuses
      .map(
        ([k, lbl]) =>
          `<button data-focus="${k}" type="button" class="inline-flex shrink-0 items-center whitespace-nowrap rounded-md border px-2.5 py-1 text-[11.5px] font-medium transition ${
            state.filters.trackerFocus === k
              ? "border-zinc-900 bg-zinc-900 text-white dark:border-zinc-100 dark:bg-zinc-100 dark:text-zinc-950"
              : "border-zinc-200 bg-zinc-50 text-zinc-600 hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-300"
          }" aria-pressed="${state.filters.trackerFocus === k}">${esc(lbl)}</button>`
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
          }" aria-pressed="${state.filters.trackerStage === s}"><span>${esc(statusLabel(s))}</span><span class="font-mono opacity-75">${counts[s] || 0}</span></button>`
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
      if (q && !matchesQuery(`${j.title} ${j.company} ${j.portal_stage} ${j.notes} ${j.location} ${j.platform} ${j.hr_name || ""} ${j.cv_used || ""}`, q)) return false;
      return true;
    });

    if (state.filters.trackerSort === "hr") {
      list.sort((a, b) => Sync.cloudStagePriority(b.portal_stage) - Sync.cloudStagePriority(a.portal_stage) || String(b.updated_at || "").localeCompare(String(a.updated_at || "")));
    } else if (state.filters.trackerSort === "applied") {
      list.sort((a, b) => String(b.applied_at || b.updated_at || "").localeCompare(String(a.applied_at || a.updated_at || "")));
    } else if (state.filters.trackerSort === "applied_asc") {
      list.sort((a, b) => String(a.applied_at || a.updated_at || "\uffff").localeCompare(String(b.applied_at || b.updated_at || "\uffff")));
    } else if (state.filters.trackerSort === "stage") {
      const rank = { offer: 4, interview: 3, applied: 2, shortlisted: 1, rejected: 0, archived: 0 };
      list.sort((a, b) => (rank[b.status] ?? 0) - (rank[a.status] ?? 0) || Sync.cloudStagePriority(b.portal_stage) - Sync.cloudStagePriority(a.portal_stage) || String(b.updated_at || "").localeCompare(String(a.updated_at || "")));
    } else if (state.filters.trackerSort === "score") {
      list.sort((a, b) => Number(b.score || 0) - Number(a.score || 0));
    } else if (state.filters.trackerSort === "company" || state.filters.trackerSort === "title") {
      const k = state.filters.trackerSort;
      list.sort((a, b) => String(a[k] || "").localeCompare(String(b[k] || "")));
    } else {
      list.sort((a, b) => String(b.updated_at || "").localeCompare(String(a.updated_at || "")));
    }

    $("trackerCountText").textContent = `${list.length} / ${baseTracked.length}`;

    const isBoard = state.trackerMode === "board";
    $("trackerBoardWrap").classList.toggle("hidden", !isBoard);
    $("trackerListWrap").classList.toggle("hidden", isBoard);
    $("modeBoardBtn").className = isBoard
      ? "rounded bg-white px-2.5 text-xs font-medium text-zinc-900 shadow-2xs dark:bg-zinc-800 dark:text-zinc-100"
      : "rounded px-2.5 text-xs font-medium text-zinc-600 hover:text-zinc-900 dark:text-zinc-400";
    $("modeTableBtn").className = !isBoard
      ? "rounded bg-white px-2.5 text-xs font-medium text-zinc-900 shadow-2xs dark:bg-zinc-800 dark:text-zinc-100"
      : "rounded px-2.5 text-xs font-medium text-zinc-600 hover:text-zinc-900 dark:text-zinc-400";

    if (isBoard) {
      const cols = [
        { id: "applied", label: t("st_applied"), dot: "bg-zinc-400" },
        { id: "interview", label: t("st_interview"), dot: "bg-sky-500" },
        { id: "offer", label: t("st_offer"), dot: "bg-emerald-500" },
        { id: "rejected", label: t("st_rejected"), dot: "bg-rose-500" },
      ];
      $("trackerBoardWrap").innerHTML = cols
        .map((c) => {
          const items = list.filter((j) => j.status === c.id);
          return `
            <div class="flex flex-col gap-2">
              <div class="flex items-center justify-between px-1 py-1">
                <div class="flex items-center gap-1.5 text-xs font-semibold text-zinc-800 dark:text-zinc-200">
                  <span class="h-1.5 w-1.5 rounded-full ${c.dot}"></span>
                  <span>${c.label}</span>
                </div>
                <span class="rounded bg-zinc-200/70 px-1.5 py-0.5 font-mono text-[11px] font-medium text-zinc-600 dark:bg-zinc-800 dark:text-zinc-300">${items.length}</span>
              </div>
              <div class="flex flex-col gap-2">
                ${
                  items.length
                    ? items.slice(0, 30).map(renderKanbanCardHtml).join("")
                    : `<div class="rounded-lg border border-dashed border-zinc-200 py-6 text-center text-xs text-zinc-500 dark:border-zinc-800">${esc(t("no_jobs"))}</div>`
                }
              </div>
            </div>`;
        })
        .join("");
      bindCardInteractions($("trackerBoardWrap"));
    } else {
      if (!list.length) {
        $("trackerListWrap").innerHTML = `<div class="p-8 text-center text-xs text-zinc-500">${esc(t("no_match"))}</div>`;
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
                    <button type="button" class="card-title block min-w-0 truncate text-left text-[13px] font-semibold text-zinc-900 dark:text-zinc-100">${esc(j.title)}</button>
                    <span class="shrink-0 font-mono text-[11px] text-zinc-400 sm:hidden">${esc((j.updated_at || j.applied_at || "").slice(0, 10))}</span>
                  </div>
                  <div class="mt-0.5 truncate text-xs text-zinc-500">${esc(j.company)}${j.location ? ` · ${esc(j.location)}` : ""}</div>
                </div>
              </div>
              <div class="flex flex-wrap items-center gap-1.5 pl-6 sm:shrink-0 sm:justify-end sm:pl-0">
                ${statusBadgeHtml(j.portal_stage || j.status, j.status)}
                ${coRev ? companyVerdictBadgeHtml(coRev) : ""}
                ${j.salary ? `<span class="inline-flex items-center rounded border border-emerald-200 bg-emerald-50 px-1.5 py-0.5 text-[11px] font-medium text-emerald-700 dark:border-emerald-800/80 dark:bg-emerald-950 dark:text-emerald-200">${esc(j.salary)}</span>` : ""}
                <span class="hidden font-mono text-[11px] text-zinc-400 sm:inline">${esc(formatLocalTime(j.updated_at || j.applied_at))}</span>
              </div>
            </div>`;
        })
        .join("")}</div>`;
      bindCardInteractions($("trackerListWrap"));
    }
  }

  // "react -senior": every plain word must appear; "-word" excludes.
  function matchesQuery(hay, q) {
    const low = String(hay || "").toLowerCase();
    return String(q || "").toLowerCase().split(/\s+/).filter((w) => w && w !== "-")
      .every((w) => (w.length > 1 && w[0] === "-" ? !low.includes(w.slice(1)) : low.includes(w)));
  }

  function queueComparator(mode) {
    const byMatch = (a, b) => (b.status === "shortlisted" ? 1 : 0) - (a.status === "shortlisted" ? 1 : 0) || Number(b.score || 0) - Number(a.score || 0);
    const intelNum = (j, key) => {
      const it = Sync.parseIntel(j.intel_json);
      const v = it && it[key] !== null && it[key] !== undefined && it[key] !== "" ? Number(it[key]) : NaN;
      return Number.isFinite(v) && v >= 0 && v < 9999 ? v : null;
    };
    if (mode === "posted" || mode === "applicants") {
      const key = mode === "posted" ? "posted_days" : "applicants_num";
      return (a, b) => {
        const va = intelNum(a, key), vb = intelNum(b, key);
        if (va === null || vb === null) return (va === null) - (vb === null) || byMatch(a, b);
        return va - vb || byMatch(a, b);
      };
    }
    if (mode === "newest") return (a, b) => String(b.discovered_at || "").localeCompare(String(a.discovered_at || "")) || byMatch(a, b);
    if (mode === "company" || mode === "title") return (a, b) => String(a[mode] || "").localeCompare(String(b[mode] || "")) || byMatch(a, b);
    return byMatch;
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
        if (q && !matchesQuery(`${j.title} ${j.company} ${j.location} ${j.match_reason} ${j.platform} ${j.salary || ""} ${j.work_mode || ""}`, q)) return false;
        return true;
      })
      .sort(queueComparator(state.filters.queueSort));

    $("queueCountText").textContent = tf("queue_count", { n: list.length, total: baseQueue.length });
    const wrap = $("queueJobList");
    if (!list.length) {
      wrap.innerHTML = `<div class="p-8 text-center text-xs text-zinc-500">${esc(t("queue_empty"))}</div>`;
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
                <button type="button" class="card-title text-left text-[13px] font-semibold text-zinc-900 dark:text-zinc-100">${esc(j.title)}</button>
                ${j.status === "shortlisted" ? statusBadgeHtml("", "shortlisted") : ""}
                ${j.score ? `<span class="rounded bg-zinc-100 px-1.5 py-0.5 font-mono text-[11px] font-medium text-zinc-600 dark:bg-zinc-800 dark:text-zinc-300">${Number(j.score)}</span>` : ""}
                ${intel && intel.ghostRisk ? `<span class="rounded border border-rose-200 bg-rose-50 px-1.5 py-0.5 text-[11px] font-medium text-rose-700 dark:border-rose-800 dark:bg-rose-950 dark:text-rose-200">${esc(t("badge_ghost_risk"))}</span>` : ""}
                ${intelCardChipsHtml(intel, j)}
                ${isQueuedIntel ? `<span class="rounded border border-amber-200 bg-amber-50 px-1.5 py-0.5 text-[11px] font-medium text-amber-800 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-200">${esc(t("badge_intel_queued"))}</span>` : ""}
              </div>
              <div class="mt-0.5 truncate text-xs text-zinc-500">
                ${esc(j.company)}${j.location ? ` · ${esc(j.location)}` : ""}${j.salary ? ` · ${esc(j.salary)}` : ""}
              </div>
            </div>
            <div class="flex shrink-0 items-center gap-1.5" data-stop="1">
              <button data-act="shortlist" data-key="${esc(key)}" type="button" class="inline-flex h-7 items-center rounded-md border border-zinc-200 bg-white px-2.5 text-xs font-medium text-zinc-700 hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-200">${esc(t("act_shortlist"))}</button>
              <button data-act="intel" data-key="${esc(key)}" type="button" class="inline-flex h-7 items-center rounded-md border border-zinc-200 bg-white px-2.5 text-xs font-medium text-zinc-700 hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-200">${esc(t("act_intel"))}</button>
              <button data-act="skip" data-key="${esc(key)}" type="button" class="inline-flex h-7 items-center rounded-md border border-zinc-200 bg-white px-2 text-xs font-medium text-zinc-500 hover:bg-rose-50 hover:text-rose-700 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-400">${esc(t("act_skip"))}</button>
              <a href="${esc(safeUrl(j.url))}" target="_blank" rel="noopener noreferrer" class="inline-flex h-7 items-center gap-1 rounded-md bg-zinc-900 px-2.5 text-xs font-medium text-white hover:bg-zinc-800 dark:bg-zinc-100 dark:text-zinc-950">${esc(t("act_open"))}${ICON.external}</a>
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
        Sync.touchJob(job, { status: targetStatus });
        showToast(tf("toast_moved", { s: statusLabel(targetStatus) }));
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
          Sync.touchJob(job, { status: "shortlisted" });
          showToast(t("toast_shortlisted"));
          scheduleAutoSync(2000);
          renderAll();
        } else if (act === "skip") {
          Sync.touchJob(job, { status: "skipped" });
          showToast(t("toast_skipped"));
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
      job.salary ? `<span class="inline-flex items-center rounded border border-emerald-200 bg-emerald-50 px-1.5 py-0.5 text-[11px] font-medium text-emerald-700 dark:border-emerald-800/80 dark:bg-emerald-950 dark:text-emerald-200">${esc(job.salary)}</span>` : "",
    ].join("");
    $("sheetOpenLink").href = safeUrl(job.url);
    $("sheetStatusSelect").value = job.status || "new";
    $("sheetInterviewAt").value = (job.interview_at || "").slice(0, 16);
    $("sheetInterviewLink").value = job.interview_link || "";
    $("sheetHrName").value = job.hr_name || "";
    $("sheetNotes").value = job.notes || "";
    $("sheetDesc").textContent = job.description || t("no_desc");

    const intel = Sync.parseIntel(job.intel_json);
    const intelBox = $("sheetIntelBox");
    if (intel) {
      intelBox.innerHTML = `<div class="mb-2.5 font-semibold text-zinc-800 dark:text-zinc-200">${esc(t("intel_title"))}</div><div class="flex flex-col gap-3">${intelDetailHtml(intel)}</div>`;
    } else {
      const isQueued = (state.mobileRequests.intel_urls || []).includes(Sync.normalizeUrl(job.url));
      intelBox.innerHTML = `<div class="mb-1 font-semibold text-zinc-800 dark:text-zinc-200">${esc(t("intel_title"))}</div><div class="text-zinc-500">${esc(
        isQueued ? t("intel_queued") : t("intel_none")
      )}</div>`;
    }

    // Company Due Diligence card (exact Desktop parity, monochrome SVGs, zero emojis)
    const coKey = Sync.normalizeCompanyKey(job.company);
    const coRev = state.companyReviews[coKey];
    const coBox = $("sheetCompanyBox");
    const chkSvg = '<svg class="ico ico-sm mt-0.5 text-emerald-600 dark:text-emerald-400" viewBox="0 0 24 24" aria-hidden="true"><polyline points="20 6 9 17 4 12"/></svg>';
    const warnSvg = '<svg class="ico ico-sm mt-0.5 text-rose-600 dark:text-rose-300" viewBox="0 0 24 24" aria-hidden="true"><path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>';
    if (coRev) {
      const parts = [];
      if (coRev.salary_estimate && coRev.salary_estimate.range) {
        parts.push(`<div class="mt-2 flex items-center justify-between gap-2"><span class="font-medium text-emerald-800 dark:text-emerald-200">${esc(t("co_salary"))}: <span class="font-mono font-semibold">${esc(coRev.salary_estimate.range)}</span></span><span class="truncate text-[11px] text-zinc-500">${esc(coRev.salary_estimate.source || "")}</span></div>`);
      }
      parts.push(companyProfileHtml(coRev.profile));
      if ((coRev.green_flags || []).length) {
        parts.push(`<div class="mt-2 flex flex-col gap-1">${coRev.green_flags.map((g) => `<div class="flex items-start gap-1.5 text-zinc-700 dark:text-zinc-300">${chkSvg}<span>${esc(g)}</span></div>`).join("")}</div>`);
      }
      if ((coRev.red_flags || []).length) {
        parts.push(`<div class="mt-2 flex flex-col gap-1">${coRev.red_flags.map((r) => `<div class="flex items-start gap-1.5 text-rose-700 dark:text-rose-300">${warnSvg}<span>${esc(r)}</span></div>`).join("")}</div>`);
      }
      if ((coRev.sources || []).length) {
        parts.push(`<div class="mt-2 divide-y divide-zinc-200 border-t border-zinc-200 dark:divide-zinc-800 dark:border-zinc-800">${coRev.sources.map((s) => `<a href="${esc(safeUrl(s.url))}" target="_blank" rel="noopener noreferrer" class="flex items-center justify-between gap-2 py-2 text-xs hover:text-zinc-950 dark:hover:text-white"><div class="min-w-0"><div class="font-medium text-zinc-800 dark:text-zinc-200">${esc(s.name)}${s.rating ? ` · ${Number(s.rating).toFixed(1)}/5` : ""}</div><div class="truncate text-[11px] text-zinc-500">${esc(s.snippet || s.url)}</div></div><span class="shrink-0 text-zinc-400">${ICON.external}</span></a>`).join("")}</div>`);
      }
      coBox.innerHTML = `<div class="flex flex-wrap items-center justify-between gap-2"><div class="flex items-center gap-2"><span class="font-semibold text-zinc-800 dark:text-zinc-200">${esc(t("co_title"))}</span>${companyVerdictBadgeHtml(coRev)}</div><span class="font-mono text-[11px] text-zinc-500">${esc(tf("co_score", { n: Number(coRev.score || 0) }))}${coRev.checked_at && coRev.has_external ? ` · ${t("co_checked").split("{t}").map(esc).join(timeHtml(coRev.checked_at))}` : ""}</span></div>${parts.join("")}`;
    } else {
      const coQueued = (state.mobileRequests.company_names || []).some((n) => n.toLowerCase() === String(job.company || "").toLowerCase());
      coBox.innerHTML = `<div class="mb-1 font-semibold text-zinc-800 dark:text-zinc-200">${esc(t("co_title"))}</div><div class="text-zinc-500">${esc(
        coQueued ? t("co_queued") : t("co_none")
      )}</div>`;
    }

    $("detailSheet").classList.remove("hidden");
    pushLayer($("detailSheet"), closeJobSheet);
  }

  function closeJobSheet() {
    $("detailSheet").classList.add("hidden");
    state.selectedJobKey = null;
    popLayer($("detailSheet"));
  }

  function saveJobSheet() {
    const job = state.jobs.find((j) => Sync.jobKey(j) === state.selectedJobKey);
    if (!job) return;
    Sync.touchJob(job, {
      status: $("sheetStatusSelect").value,
      interview_at: $("sheetInterviewAt").value,
      interview_link: $("sheetInterviewLink").value.trim(),
      hr_name: $("sheetHrName").value.trim(),
      notes: $("sheetNotes").value,
    });
    const key = state.selectedJobKey;
    closeJobSheet();
    showToast(t("toast_saved_syncing"));
    scheduleAutoSync(2000);
    renderAll();
    // renderAll replaced the card that held focus: refocus its new copy, or the view's search box if it was filtered out.
    const visible = (el) => el && el.offsetParent !== null;
    const title = [...document.querySelectorAll(`[data-job-key="${CSS.escape(key)}"] .card-title`)].find(visible);
    const fallback = ["trackerSearch", "queueSearch"].map($).find(visible);
    if (title || fallback) (title || fallback).focus();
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
    pushLayer($("appModal"), closeModal);
  }

  let modalResolve = null;
  function closeModal() {
    $("appModal").classList.add("hidden");
    $("appModal").classList.remove("flex");
    popLayer($("appModal"));
    // A confirm dialog dismissed via X / backdrop / Escape counts as "cancel".
    if (modalResolve) {
      const r = modalResolve;
      modalResolve = null;
      r(false);
    }
  }

  // Promise-based confirm on the house modal. Resolves true on OK, false on any dismissal.
  function askConfirm(title, bodyHtml, okLabel, danger = false) {
    if (modalResolve) closeModal();
    return new Promise((resolve) => {
      openModal(title, bodyHtml, [
        { label: t("cancel"), cls: "inline-flex h-8 items-center rounded-md border border-zinc-200 bg-white px-3 text-xs font-medium text-zinc-700 hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-200", onClick: closeModal },
        {
          label: okLabel,
          cls: danger
            ? "inline-flex h-8 items-center rounded-md border border-rose-200 bg-rose-50 px-3 text-xs font-medium text-rose-700 hover:bg-rose-100 dark:border-rose-800 dark:bg-rose-950 dark:text-rose-200"
            : "inline-flex h-8 items-center rounded-md bg-zinc-900 px-3 text-xs font-medium text-white hover:bg-zinc-800 dark:bg-zinc-100 dark:text-zinc-950",
          onClick: () => {
            modalResolve = null;
            closeModal();
            resolve(true);
          },
        },
      ]);
      modalResolve = resolve;
    });
  }

  // Before leaving the current Drive data (profile switch, demo, ZIP): wait for any sync,
  // push pending edits, and only if they still can't be saved ask to discard them.
  async function settleEdits(title, bodyHtml, okLabel) {
    await waitForSync();
    if (pushChain) await pushChain;
    if (state.dirty && state.source === "drive" && (hasValidToken() || state.user)) await pushCurrentSnapshot();
    if (!state.dirty || state.source !== "drive") return true;
    return askConfirm(title, bodyHtml, okLabel, true);
  }

  function openOAuthGuideModal(errDetail = "") {
    const origin = window.location.origin;
    openModal(
      t("oauth_title"),
      `${errDetail ? `<div class="mb-2.5 rounded border border-rose-200 bg-rose-50 px-2 py-1 font-mono text-[11px] text-rose-700 dark:border-rose-800 dark:bg-rose-950 dark:text-rose-200">${esc(errDetail)}</div>` : ""}
      <ol class="mb-3 list-decimal space-y-1.5 pl-4">
        <li>${t("oauth_step1").replace("{chev}", ICON.chevRight)}</li>
        <li>${t("oauth_step2").replace("{chev}", ICON.chevRight)}</li>
        <li>${t("oauth_step3")} <code class="rounded bg-zinc-100 px-1.5 py-0.5 font-mono text-[11px] dark:bg-zinc-800">${esc(origin)}</code></li>
      </ol>
      <input id="modalClientIdInput" type="text" aria-label="${esc(t("oauth_title"))}" placeholder="xxxx.apps.googleusercontent.com" value="${esc(getClientId())}" class="h-8 w-full rounded-md border border-zinc-200 bg-white px-2.5 font-mono text-xs dark:border-zinc-700 dark:bg-zinc-950" />`,
      [
        {
          label: t("copy_origin"),
          cls: "inline-flex h-8 items-center rounded-md border border-zinc-200 bg-white px-2.5 text-xs font-medium text-zinc-700 hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-200",
          onClick: () => {
            navigator.clipboard && navigator.clipboard.writeText(origin);
            showToast(tf("toast_copied", { s: origin }));
          },
        },
        {
          label: t("save_sign_in"),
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

  function clearLoadedData() {
    state.jobs = [];
    state.events = [];
    state.companyReviews = {};
    state.manifest = {};
    state.originalZipBytes = null;
    state.mobileRequests = Sync.mergeMobileRequests({}, {});
  }

  // Demo / local ZIP data must never reach Drive: detach from the Drive file and stop all sync.
  function detachFromDrive(kind) {
    state.source = kind;
    state.activeFileId = "";
    state.dirty = false;
    clearTimeout(state.syncTimer);
    clearInterval(state.pollTimer);
  }

  // Back to Drive mode with nothing of the demo/ZIP data left in memory to upload.
  function leaveLocalMode() {
    state.source = "drive";
    state.dirty = false;
    if (state.profileId === "demo") state.profileId = "default";
    clearLoadedData();
  }

  async function returnToDrive() {
    if (!hasValidToken()) return startGoogleSignIn();
    leaveLocalMode();
    renderAll();
    await refreshDriveSnapshots();
    startBackgroundPolling();
  }

  // Confirm (when signed in) before swapping Drive data for demo / ZIP data.
  async function confirmLocalMode(kind) {
    if (state.source !== "drive" || !(hasValidToken() || state.user)) return true;
    const title = t(kind === "demo" ? "cf_demo_title" : "cf_zip_title");
    const body = `<p>${esc(t("cf_local_body"))}</p>`;
    const warn = `<p class="mt-2 font-medium text-rose-700 dark:text-rose-300">${esc(t("cf_unsynced"))}</p>`;
    if (!(await settleEdits(title, body + warn, t("cf_continue")))) return false;
    // settleEdits only asks when edits are still unsaved; otherwise confirm the switch once.
    return state.dirty ? true : askConfirm(title, body, t("cf_continue"));
  }

  async function importLocalZip(file) {
    try {
      const buf = new Uint8Array(await file.arrayBuffer());
      const parsed = await Sync.parseSnapshotZip(window.JSZip, buf);
      detachFromDrive("zip");
      state.activeFileName = file.name || state.activeFileName;
      state.originalZipBytes = buf;
      state.manifest = parsed.manifest || {};
      state.profile = parsed.profile || {};
      state.profileId = parsed.profileId || "default";
      state.profileName = parsed.profileName || state.profileId;
      state.jobs = parsed.jobs;
      state.jobsPath = parsed.jobsPath;
      state.events = parsed.events;
      state.eventsPath = parsed.eventsPath;
      state.reviewsPath = parsed.reviewsPath || state.reviewsPath;
      state.companyReviews = parsed.companyReviews || {};
      state.mobileRequests = parsed.mobileRequests;
      state.tombstones = parsed.tombstones || [];
      state.prefs = parsed.prefs || {};
      saveLocalCache();
      setSyncPill("ok", "pill_zip");
      showToast(tf("toast_zip_loaded", { n: state.jobs.length, f: file.name }));
      renderAll();
    } catch (err) {
      showToast(tf("toast_zip_failed", { e: err.message || err }), { error: true });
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
      showToast(tf("toast_export_failed", { e: err.message || err }), { error: true });
    }
  }

  function loadDemoData() {
    detachFromDrive("demo");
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
    state.mobileRequests = Sync.mergeMobileRequests({}, {});
    state.originalZipBytes = null;
    setSyncPill("ok", "pill_demo");
    showToast(t("toast_demo_loaded"));
    renderAll();
  }

  // ---------------- Tab Navigation & Event Wiring ----------------

  function switchTab(tab) {
    state.activeTab = tab;
    if ($("viewTitle")) $("viewTitle").textContent = t(`view_${tab}`);
    document.querySelectorAll(".tab-view").forEach((el) => {
      el.classList.toggle("hidden", el.id !== `view-${tab}`);
    });
    document.querySelectorAll(".nav-btn").forEach((btn) => {
      btn.classList.toggle("nav-active", btn.getAttribute("data-tab") === tab);
    });
    document.querySelectorAll("[data-tab]").forEach((btn) => {
      if (btn.getAttribute("data-tab") === tab) btn.setAttribute("aria-current", "page");
      else btn.removeAttribute("aria-current");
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
    desktopMq.addEventListener("change", () => {
      if (desktopMq.matches && !$("sidebarBackdrop").classList.contains("hidden")) closeSidebar();
      syncSidebarA11y();
    });

    document.querySelectorAll("[data-tab]").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.getAttribute("data-tab")));
    });
    $("sideAccountBtn").addEventListener("click", () => switchTab("setup"));

    $("syncPill").addEventListener("click", manualSync);
    $("modeBannerBtn").addEventListener("click", returnToDrive);

    $("topSignInBtn").addEventListener("click", startGoogleSignIn);
    $("heroSignInBtn").addEventListener("click", startGoogleSignIn);
    $("signInBtn").addEventListener("click", startGoogleSignIn);
    $("syncNowBtn").addEventListener("click", manualSync);
    $("signOutBtn").addEventListener("click", async () => {
      if (state.dirty && state.source === "drive" && hasValidToken()) await pushCurrentSnapshot();
      const unsaved = state.dirty ? `. ${esc(t("cf_unsynced"))}` : "";
      const body = `<p>${esc(t("cf_signout_body"))}</p>
        <label class="mt-3 flex items-center gap-2 text-zinc-700 dark:text-zinc-300"><input id="signOutClearCache" type="checkbox" /><span>${esc(t("cf_signout_clear"))}${unsaved}</span></label>`;
      if (!(await askConfirm(t("cf_signout_title"), body, t("sign_out"), true))) return;
      const clearLocal = Boolean($("signOutClearCache") && $("signOutClearCache").checked);
      state.accessToken = "";
      state.tokenExpiresAt = 0;
      state.user = null;
      state.needsReconnect = false;
      try { sessionStorage.removeItem("ja_web_oauth_session"); } catch (_) {}
      clearInterval(state.pollTimer);
      clearTimeout(state.syncTimer);
      if (clearLocal) {
        Object.keys(localStorage)
          .filter((k) => k.startsWith("ja_web_cache_"))
          .forEach((k) => localStorage.removeItem(k));
        clearLoadedData();
        state.dirty = false;
      }
      setSyncPill("", "pill_offline");
      renderAll();
      showToast(t(clearLocal ? "toast_cache_cleared" : "toast_signed_out"));
    });

    $("topRemoteSyncBtn").addEventListener("click", triggerRemoteSync);
    $("sideRemoteSyncBtn").addEventListener("click", triggerRemoteSync);
    $("remoteSyncBtn").addEventListener("click", triggerRemoteSync);
    $("sideRemoteSearchBtn").addEventListener("click", openRemoteSearchModal);
    $("remoteSearchBtn").addEventListener("click", openRemoteSearchModal);
    $("queueRemoteSearchBtn").addEventListener("click", openRemoteSearchModal);

    const demoFlow = async () => {
      if (await confirmLocalMode("demo")) loadDemoData();
    };
    const zipFlow = async () => {
      if (await confirmLocalMode("zip")) $("zipFileInput").click();
    };
    $("heroDemoBtn").addEventListener("click", demoFlow);
    $("loadDemoBtn").addEventListener("click", demoFlow);
    $("heroImportBtn").addEventListener("click", zipFlow);
    $("importZipBtn").addEventListener("click", zipFlow);
    $("exportZipBtn").addEventListener("click", exportCurrentZip);
    $("zipFileInput").addEventListener("change", (e) => {
      const f = e.target.files && e.target.files[0];
      if (f) importLocalZip(f);
      e.target.value = "";
    });
    $("clearCacheBtn").addEventListener("click", async () => {
      const warn = state.dirty ? `<p class="mt-2 font-medium text-rose-700 dark:text-rose-300">${esc(t("cf_unsynced"))}</p>` : "";
      if (!(await askConfirm(t("cf_clear_title"), `<p>${esc(t("cf_clear_body"))}</p>${warn}`, t("clear_cache"), true))) return;
      localStorage.removeItem(cacheKey(state.profileId));
      clearTimeout(state.syncTimer);
      if (state.source !== "drive") leaveLocalMode();
      clearLoadedData();
      state.dirty = false;
      setSyncPill("", hasValidToken() ? "pill_empty" : "pill_offline");
      renderAll();
      showToast(t("toast_cache_cleared"));
    });

    $("profileSwitcher").addEventListener("change", async (e) => {
      const next = e.target.value || "default";
      if (next === state.profileId) return;
      // Save (or explicitly discard) this profile's edits before loading another profile.
      if (!(await settleEdits(t("cf_profile_title"), `<p>${esc(t("cf_profile_body"))}</p>`, t("cf_profile_ok")))) {
        e.target.value = state.profileId;
        return;
      }
      clearTimeout(state.syncTimer);
      if (state.source !== "drive") leaveLocalMode();
      state.dirty = false;
      state.profileId = next;
      localStorage.setItem("ja_web_profile_id", state.profileId);
      if (hasValidToken()) await refreshDriveSnapshots();
      else {
        if (!loadLocalCache(state.profileId)) clearLoadedData();
        renderAll();
      }
    });

    $("markAllSeenBtn").addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      state.events.forEach((ev) => (ev.seen = 1));
      scheduleAutoSync();
      renderStatsAndEvents();
      showToast(t("toast_marked_read"));
    });

    $("modeBoardBtn").addEventListener("click", () => {
      state.trackerMode = "board";
      localStorage.setItem("ja_web_tracker_mode", "board");
      setPref("web.tracker_mode", "board");
      renderTracker();
    });
    $("modeTableBtn").addEventListener("click", () => {
      state.trackerMode = "list";
      localStorage.setItem("ja_web_tracker_mode", "list");
      setPref("web.tracker_mode", "list");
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
    $("queueSort").addEventListener("change", (e) => {
      state.filters.queueSort = e.target.value;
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
      setPref("theme", state.theme);
      applyTheme();
    });
    $("toggleLangBtn").addEventListener("click", () => {
      state.lang = state.lang === "id" ? "en" : "id";
      localStorage.setItem("ja_web_lang", state.lang);
      setPref("lang", state.lang);
      applyI18n();
      renderAll();
    });

    $("oauthClientIdInput").value = (localStorage.getItem("ja_web_oauth_client_id") || "").trim();
    $("saveOAuthBtn").addEventListener("click", () => {
      const v = $("oauthClientIdInput").value.trim();
      if (v) localStorage.setItem("ja_web_oauth_client_id", v);
      else localStorage.removeItem("ja_web_oauth_client_id");
      showToast(t(v ? "toast_client_saved" : "toast_client_builtin"));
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
      trapTab(e);
      if (e.key !== "Escape" || !layers.length) return;
      // Escape closes only the topmost layer.
      layers[layers.length - 1].close();
    });

    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) pollRemoteOnce();
    });
    window.addEventListener("focus", () => pollRemoteOnce());

    window.addEventListener("offline", () => setSyncPill("", "pill_offline"));
    window.addEventListener("online", () => {
      if (state.source !== "drive" || !hasValidToken()) return;
      if (state.dirty) pushCurrentSnapshot().then(() => refreshDriveSnapshots());
      else refreshDriveSnapshots();
    });
  }

  function boot() {
    applyTheme();
    applyI18n();
    document.querySelectorAll("select").forEach(enhanceSelect);
    enhanceDate($("sheetInterviewAt"));
    initTooltips();
    wireEvents();
    syncSidebarA11y();
    if ("serviceWorker" in navigator) {
      // sw.js skipWaiting()s, so a new version takes control right away; offer a reload.
      const hadController = Boolean(navigator.serviceWorker.controller);
      navigator.serviceWorker.addEventListener("controllerchange", () => {
        if (hadController) showToast(t("toast_update"), { action: { label: t("btn_reload"), onClick: () => window.location.reload() }, duration: 60000 });
      });
      navigator.serviceWorker.register("./sw.js").catch(() => {});
    }
    if (loadLocalCache(state.profileId)) {
      loadSavedDefaultFilters();
      setSyncPill("", state.source === "drive" ? "pill_cached" : localModePillKey());
    }
    if (navigator.onLine === false) setSyncPill("", "pill_offline");
    renderAll();
    if (restoreSessionToken()) {
      renderAll();
      if (state.source === "drive") {
        refreshDriveSnapshots();
        startBackgroundPolling();
      }
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();
