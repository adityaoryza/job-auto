# Changelog

All notable changes to **Job-Auto Studio** are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [2.12.3] - 2026-12-03

### Improved
- **Desktop Studio UX, Accessibility & i18n Polish (`jobauto/studio_ui.html`):** Refined navigation rail contrast, inline scan panel disclosure, segmented control active states, checkbox focus rings, collapsed-by-default Dev OAuth disclosure, localized Kanban "Load more" and saving states, and custom `<select>` handling for hidden legacy options.

## [2.12.2] - 2026-12-03

### Added
- **Expanded Sort Controls (Desktop Studio & Web Companion):** Added full sorting options for Applications (`Oldest applied`, `Furthest stage`, `Best score`, `Company A–Z`, `Title A–Z`) and Job Queue (`Best match`, `Newest found`, `Recently posted`, `Fewest applicants`, `Company A–Z`, `Title A–Z`) with EN/ID i18n parity across `jobauto/studio_ui.html`, `web/index.html`, and `web/app.js`, plus updated Service Worker cache (`jobauto-companion-v11`).

## [2.12.1] - 2026-12-03

### Fixed
- **Windows Concurrent JSON Write Safety (`jobauto/cloud_sync.py`):** Added per-path write lock and bounded `PermissionError` retry around `os.replace()` in `_write_json()` so concurrent writers never hit Windows NTFS `Access is denied` errors.
- **CI Test Portability (`tests/test_background_intel.py`):** Mocked `playwright.sync_api` via `sys.modules` in `_close_with_windows()` so unit tests pass cleanly in CI environments without `playwright` installed.

## [2.12.0] - 2026-12-03

### Added
- **Background HTTP Intel Engine (`jobauto/platforms/intel.py`) & Expanded Platform Extraction:** Added dedicated background intel extraction with fixture-backed parsers across Greenhouse, Lever, Ashby, RemoteOK, Dealls, Kalibrr, Glints, Indeed, JobStreet, and LinkedIn (`tests/test_background_intel.py` + `tests/fixtures/*`).
- **Cross-Engine Cloud Sync Parity & Roundtrip Test Suite:** Hardened bidirectional Google Drive merge logic across Desktop (`cloud_sync.py`) and Web Companion (`web/sync-engine.js`) with shared fixture tests (`merge_cases.json`, `run_merge_cases.js`, `repack_roundtrip.js`).

### Improved
- **Browser CDP Resilience (`jobauto/browser.py`) & Company Due Diligence (`jobauto/company_review.py`):** Improved CDP recovery, profile session handling, and company review/salary extraction reliability.
- **Desktop Studio & Web Companion UI Upgrades:** Polished components, accessibility, and sync workflows across `studio_ui.html`, `studio.py`, `web/app.js`, and `web/index.html` (`74` unit tests passing).

## [2.11.1] - 2026-12-03

### Improved
- **Desktop Studio & Web Companion UI/UX & Accessibility Polish**: Updated `studio.css`, `studio.input.css`, `studio_ui.html`, and `web/` with WCAG-compliant placeholder contrast (`>=4.5:1`), refined typography/spacing, and enhanced Web Companion components.
- **Offline-First PWA Assets**: Vendored `web/vendor/jszip.min.js` locally (zero external CDN dependency for ZIP parsing/sync) and added dedicated maskable PWA icons (`icon-maskable-192.png`, `icon-maskable-512.png`) with updated Service Worker & manifest.

### Fixed
- **Security Hardening (`_unwrap_linkedin_redirect`)**: Restricted LinkedIn redirect unwrapping strictly to `http://` and `https://` targets (ignoring `javascript:` / `data:` payloads), backed by unit test coverage.

## [2.11.0] - 2026-12-02

### Added
- **Company Due Diligence (Green Flag / Red Flag Checker & Estimated Salary Range)**:
  - **Layer 1 (Instant, offline, global + Indonesian rules):** Automatically scans Job Descriptions, Job Intel, and your own historical outcomes with that company for green flags (transparent salary, remote/hybrid, health/benefits, learning budget, responsive HR) and red flags (diploma/passport withholding, resignation penalties/bonds, upfront fee scams, unpaid overtime, ghosting).
  - **Layer 2 (1-click `Check Company` via Chrome CDP):** Queries public review sources globally (Glassdoor, Indeed, Blind, Kununu, AmbitionBox, JobStreet Reviews, Reddit, Trustpilot) with real clickable source links and honest `has_external` transparency (never fabricates ratings).
  - **Estimated Company Salary Range:** Surfaces real salary ranges found either from other listings at the same company in your DB or extracted from public review snippets (multi-currency: IDR/Rp, USD, SGD, MYR, EUR, GBP).
  - **Cross-Device Cache & Remote Trigger:** Cached per company in SQLite (`company_reviews`), synced automatically via Google Drive to the **Web / Mobile Companion**, and triggerable remotely from your phone (`Check Company`).

### Improved
- **Mobile Companion Full Responsive & Zero-Slop Audit**: Verified across `360×740`, `390×844`, `768×1024`, and `1440×900` with crisp Desktop `studio.css` parity, monochrome SVG icons (zero emojis), iPhone notch/home-indicator safe-area padding, iOS `16px` anti-zoom inputs, and balanced 2-column mobile filter grids.

## [2.10.3] - 2026-12-02

### Fixed
- **Fixed Infinite Remote Sync Loop (`_merge_mobile_requests` Anti-Loop Guard)**: Previously, pulling the cloud snapshot right after fulfilling a Mobile Companion `request_sync` command could OR the older cloud `request_sync: true` back on top of the fulfilled local state, causing Desktop to re-trigger Portal Sync in a loop. Both Desktop (`cloud_sync.py`) and Web Companion (`sync-engine.js`) now enforce `last_fulfilled_at >= requested_at` so completed remote commands can never resurrect.

## [2.10.2] - 2026-12-02

### Improved
- **Web Companion Exact Desktop UI Parity**: Refactored `/web` to reuse Desktop `studio.css`, exact Quiet Neutral Graphite dark/light theme, exact `PLATFORM_META` SVG icons, 4-column Kanban Board / List toggle, and slide-over Detail Drawer (zero AI-slop styling).
- **Faster & More Reliable Mobile → Desktop Remote Control (20s)**:
  - Web Companion now persists OAuth session across reloads (`sessionStorage`), immediately uploads remote Sync/Search/Intel triggers to Google Drive, and prompts sign-in if the session expired.
  - Desktop Remote Command Poller now checks every **20s** with timezone-aware ISO datetime comparison and also fulfills pending mobile commands on manual `Sync Now`.

## [2.10.1] - 2026-12-02

### Added
- **Web / Mobile Companion PWA & Desktop Remote Control (`https://adityaoryza.github.io/job-auto/`)**:
  - **Desktop Online Heartbeat (`desktop_heartbeat_at`)**: Cloud snapshots now include a live Desktop heartbeat so the Mobile/Web Companion app displays whether your Desktop is currently online/idle.
  - **45-Second Lightweight Remote Command Poller (`data/mobile_requests.json`)**: When Desktop is running with Google Drive Auto-Sync enabled, it checks Drive snapshot `modifiedTime` every 45s (zero bandwidth when unchanged) and automatically executes remote commands sent from your phone — **Trigger Portal Sync**, **Trigger Search Jobs**, or **Queue Fetch Intel** — then pushes the fresh results right back to Google Drive.

### Fixed
- **Quick Sync Synthetic URL Guard**: Quick Sync's `known_by_plat` early-stop cache now skips jobs whose URL still contains `?jobauto_sync=`, ensuring older synced JobStreet entries always upgrade to real public `/id/job/{id}` URLs on the very first sync.

## [2.10.0] - 2026-12-02

### Added
- **Full Multi-User / Per-Profile Isolation (Manage 2+ People Safely on One PC)**:
  - **Isolated Chrome Sessions & CDP Ports per Profile**: `default` keeps `chrome-job-auto:9222`, while every additional profile gets its own dedicated `chrome-job-auto-<profile>` user-data-dir and deterministic CDP port (`9230–9299`) with strict isolation (never falls back to port `9222`), so 2+ people stay logged into their own LinkedIn, JobStreet, Glints, Kalibrr, and Gmail accounts simultaneously without cross-contamination.
  - **Isolated Google Drive Cloud Sync per Profile**: Each profile gets its own `cloud_auth` file (`data/<profile>_cloud_auth.json`), its own Drive snapshot filename (`jobauto-cloud-sync-<profile>.zip`), its own `Auto-Sync` toggle, and packs strictly its own config, DB, status events, reach-outs, and CVs.
  - **Isolated Per-Profile Schedules & UI Preferences**: Switching profiles automatically reloads that profile's own `Auto-Watch` & `Background Auto-Sync Cron` schedules, checked Sync Sources, Tracker Focus pill, `Hide Ghost Risk`, and Daily Goal.
- **Selective Database Reset (`Search Queue Only` | `Portal Sync & History Only` | `All Data in Active Profile`)**:
  - Upgraded the Reset modal with 3 granular reset scopes so you can clear unapplied search results without touching application history — or reset portal sync/history without touching your search queue. Always creates a timestamped safety backup in `data/backups/` first and never touches other profiles.
- **Native Desktop Right-Click Context Menu (`#ctxMenu`)**:
  - Right-click any **Kanban card**, **Tracker table row**, **Queue job row**, **Recent Status Update**, or **Hiring Post card** for instant desktop actions (`Open & Auto-Fill`, `Open Detail`, `Open in Chrome`, `Fetch Intel / Full JD`, `Move to Applied/Interview/Offer/Rejected/Archive`, `Copy Link`, `Copy Role & Company`, `Block Company`).
- **Customizable Saved Default Filters per Profile (`Save Default` / `Simpan Default`)**:
  - Save your exact preferred filter & sort setup independently for **Queue** and **Tracker** per profile — automatically restored on launch and whenever switching profiles.

## [2.9.0] - 2026-12-02

### Added
- **Seamless Notion-Style Google Drive Auto-Sync (Startup Pull + Debounced Change Sync)**:
  - Automatically pulls & merges changes from Google Drive 3 seconds after launching Studio (so switching laptops/PCs always starts up-to-date).
  - Automatically syncs changes in the background (with an 8-second debounce that collapses bursts of rapid edits into 1 clean upload) after **every** mutation: manual status updates (`✓ Submitted`, Kanban drag, Skip, Archive), job notes/interview schedule edits, `Run Search`, `Fetch Intel` / `Enrich Top 10`, Profile/Q&A/Filter edits, CV upload/delete, reach-out import, and schedule changes.
  - Serialized background sync queue guarantees zero overlapping Drive uploads and zero dropped edits.

### Fixed
- **Real Public URLs for Synced JobStreet Applications (Enables `Fetch Intel`, `Open Job` & Full JD Preview)**: `_scrape_jobstreet()` now reads exact numeric JobStreet job IDs directly from SEEK's Apollo cache (`https://id.jobstreet.com/id/job/{id}`), and `apply_portal_sync()` automatically upgrades any existing synthetic `?jobauto_sync=` JobStreet URLs to their real public job URLs on the next sync!
- **100% Complete Cross-Device Cloud Merge**:
  - `skipped` status now beats `new` during cross-device merge (skipping a job on Device A no longer resurrects it as `new` from Device B).
  - Cleaned company names (e.g. Dealls fixes) and `status_events` (Recent Status Updates history) now pack & dedupe-merge cleanly across devices.
  - Applied Stage Priority Guard inside `merge_jobs_into_db()` so richer stage labels (`Gmail: ...`, `Interview`, `HR Chat Started`) never downgrade to `Applied` across devices.

## [2.8.3] - 2026-12-02

### Added & Optimized
- **Stage Priority Guard & Gmail Per-Job Deduplication (Zero False Notification Spam)**:
  - `apply_portal_sync()` now protects richer stage labels (`Gmail: ...`, `Interview`, `HR Chat Started`, `Not selected`) from ever being overwritten downwards by generic portal labels (`Applied`, `Viewed by HR`) — eliminating ping-pong events during Background Auto-Sync Cron.
  - `scrape_gmail_hr_updates()` deduplicates multiple matching emails per job, keeping only the highest-status / newest email.
- **Even Faster Quick Sync (`~35–45s`)**:
  - LinkedIn `Applied` quick-stop no longer resets on jobs already promoted to `interview` via Gmail, LinkedIn `Archived` caps to page 1 in Quick mode, and LinkedIn Inbox scans the top 20 recent threads in Quick mode (`~8–10s` instead of `20s`).
  - **Auto-Uncheck "Belum Login" Portals**: Any portal detected as not logged in (e.g. Dealls) is automatically unchecked & persisted for faster future syncs (can be re-checked anytime after logging in).
- **`Hide Ghost Risk` Queue Filter**: Added a persistent `Hide Ghost Risk` / `Sembunyikan Ghost Risk` checkbox next to `Hide below target salary` to filter out stale listings (`≥45 days` old or reposted).

## [2.8.2] - 2026-12-02

### Fixed
- **Dealls Company Name Extraction**: Filtered out employment-type & work-mode badges (`Penuh waktu`, `Kontrak`, `Magang`, `Remote`, `Hybrid`, etc.) when scraping Dealls job cards so the real employer name (including clean fallback from the `~company-slug` URL) is always saved.
- **Automatic `Ghost Risk` Signal on Old Listings (`≥45 days`)**: `parse_job_intel_payload()` now flags any listing posted 45+ days ago as `Ghost Risk (Nd)` even when the portal doesn't explicitly say `"reposted"`.
- **LinkedIn `Archived` Tab Status Mapping**: Non-rejected items from LinkedIn's `Archived` tab now map directly to `status='archived'` instead of landing in active `applied` without an applied date, and `archive_ghosted_applied()` also cleans up any legacy `portal_stage='Archived'` rows.

## [2.8.1] - 2026-12-02

### Changed & Optimized
- **6x–8x Faster Incremental Quick Sync (Default + Background Auto-Sync Cron)**:
  - Paginated portals (LinkedIn, JobStreet, Glints) now stop early once 2 consecutive pages consist solely of unchanged, already-synced history — cutting LinkedIn from ~29 pages (~3m25s) down to ~2–3 pages (~15–20s) without missing any new application, rejection, interview, or HR stage change.
  - Added an optional **`Full History` / `Riwayat Penuh`** checkbox inside Sync Sources whenever you want a deep full-archive sweep (first-time sync automatically runs full history).
  - Parallelized **Gmail HR Inbox** and **LinkedIn HR Inbox** in Stage 2 (plus 4 parallel portal workers in Stage 1), replaced fixed 3.2s sleeps with dynamic selector waits (`_wait_for_ready`), and persisted checked Sync Sources in `localStorage`.
- **Filter-Aware `Enrich Top 10`**: Clicking `Enrich Top 10` now strictly enriches up to 10 un-enriched jobs from your **currently active Queue filter & sort** (e.g. `Odoo Developer`) instead of scanning global top-10 jobs outside the filter.
- **Cleaner User-Facing Cloud Sync Copy**: Replaced developer jargon (`100% Free · No Server` / `appDataFolder`) with clear user-friendly wording (`Private & Free` / `Privat & Gratis`).

## [2.8.0] - 2026-12-02

### Added
- **Background Auto-Sync Status Cron (`Auto-Sync: 30m / 1h / 2h / 4h / 6h`)**: Independently schedule automatic background status checks across Portals + Gmail + LinkedIn Inbox in silent minimized Chrome, persisted in `profile.json`, with live countdown badge and instant in-app + browser Desktop Notifications whenever an application status or HR stage changes.
- **Persistent "Recent Status Updates" Feed (`status_events` SQLite table)**: Every status transition (`applied → interview`, `applied → rejected`, or HR stage movement like `HR Chat Started` / `Viewed by HR`) is persisted in SQLite, displayed in a clean clickable updates feed above the Kanban board with an unread badge on the sidebar `My Applications` tab and 1-click `Mark all read`.
- **Quick Focus Pills & Progress-First Sorting**: 1-click pills (`All`, `Active ≤30d`, `HR Progress`, `Updated 7d`) with live counts, plus new `Sort: Recently updated` and `Sort: HR Progress first` options and `Updated` badges on recently changed Kanban cards.
- **1-Click `Archive >30d (N)` & 30-Day Active Response Rate**: Safely bulk-archive stale `applied` jobs older than 30 days with no HR progress (2-click safety confirmation, preserves active HR threads) and see your active 30-day response rate right alongside overall response rate.

### Fixed
- **Local Timezone Display for Cloud Sync & Job Intel**: Formatted Google Drive `Last sync`, Job Intel `Checked`, and Status Update timestamps in the user's exact local browser timezone (e.g. WIB) instead of raw UTC.

## [2.7.0] - 2026-12-02

### Added
- **Batch `Fetch Intel` (`Enrich Top 10` & Bulk `Fetch Intel (N)`)**: No need to click `Fetch Intel` one-by-one anymore!
  - **1-Click `Enrich Top 10`** button in the Queue header automatically scans the top 10 highest-scoring un-enriched jobs (`new` / `shortlisted`) in a single minimized background Chrome tab with a safe 1.4s inter-page throttle.
  - **Bulk `Fetch Intel (N)`** button in the multi-select bulk action bar lets you check any specific jobs (up to 25 at a time) and enrich them all in one click.
  - **Live Progress Bar + Inline `Stop` Button**: Shows real-time per-job progress (`Fetching Intel 3/10 · #40 PT Nisson`), refreshes the Queue list badges live as each job completes, safely skips CAPTCHA/error pages without aborting the batch, and stops cleanly whenever you click `Stop`.
  - **100% EN / ID i18n Parity**: All Batch Intel controls and labels switch cleanly between English and Bahasa Indonesia.

## [2.6.1] - 2026-12-02

### Fixed
- **Stale Job Intel Grid Flash on Drawer Switch**: Cleared `#jdIntelGrid` & `#jdIntelChecked` whenever opening a job without intel and right before starting a `Fetch Intel` scan (plus guarded against race conditions if you switch jobs mid-scan), so another job's old intel data never flashes inside a new job's card.
- **Visible Intel Badges on Queue List View**: Expanded Queue row `intelPill` rendering to display `Posted YYYY-MM-DD (Xd)`, `Applicants`, `HR Active`, `HM: Name`, and `✓ Intel` directly in the main list view — not just `Early` / `Ghost Risk`.

## [2.6.0] - 2026-12-02

### Added
- **Clean In-App Preview / Reader for Both Job Listings & Hiring Posts (Zero Redirect Needed)**:
  - **Slide-Over Hiring Post Reader (`#feedPreviewDrawer`)**: Click any Hiring Post card (or `Preview`) to read the full expanded post text in clean formatted paragraphs & bullet lists right inside Studio, complete with extracted HR emails (1-click Copy), unwrapped apply links, DM Author shortcut, and persistent `✓ Tracked #ID` state.
  - **Formatted Job Description Reader (`#jdReaderCard`)**: Upgraded Job Detail Drawer with a clean formatted JD Reader (paragraphs, section headings, bullet points, matched CV skills highlighted, clickable email copy chips, and a 1-click `Fetch Full JD` button when the snippet is short).

### Fixed
- **Higher-Precision LinkedIn Hiring Posts Extraction**: Automatically clicks `…more` buttons before scraping so full posts are captured (with newlines preserved), filters out job-seeker posts (`"Open to New Opportunities"`, `"I'm an Odoo developer open to roles..."`), strips duplicated LinkedIn author/Follow headers, unwraps `linkedin.com/safety/go/` redirects into clean career URLs, extracts HR emails & company pages properly, and prevents cities/role names from showing as Company.

## [2.5.3] - 2026-12-02

### Fixed
- **Unified Chrome Job-Auto Profile for `Sign in with Google`**: `startGoogleCloudAuth()` now opens the Google OAuth consent screen directly inside the same **Chrome Job-Auto** browser profile (via `/api/browser/open-url`) where your Gmail & job portals are already logged in — eliminating the need to sign in to Google all over again in a separate browser profile.
- **Full EN / ID Localization for Google Drive Cloud Sync Card**: Localized all Cloud Sync headings, descriptions, badges, buttons, and setup steps into both Pure English (`EN`) and Pure Bahasa Indonesia (`ID`) with 100% key parity.

## [2.5.2] - 2026-12-02

### Fixed
- **`Hiring Posts Feed` & `Follow-Up HR` Silent Click Bug (`ReferenceError: lastStatus`)**: Fixed 3 references to undefined `lastStatus` (now `lastStatusSnapshot`) in `studio_ui.html` and fixed `state.load_config()` → `load_config(state.config_path)` inside `POST /api/hiring-posts` in `studio.py` so clicking `Hiring Posts Feed` immediately opens the inline panel and scans LinkedIn hiring posts.
- **`Fetch Intel` Relative Posted Date Extraction**: Added fallback extraction of visible relative posting dates (e.g. `"3 days ago"`, `"13 hours ago"`, `"2 weeks ago"`) in `parse_job_intel_payload()` when a portal omits `ld+json` `datePosted`.

## [2.5.1] - 2026-12-02

### Changed
- **Natural Left-to-Right Kanban Progression**: Reordered Job Tracker Kanban columns to **`Applied` → `Interview` → `Offer` → `Rejected`** so positive pipeline movement flows naturally left to right.
- **1-Click Built-In Google Drive Cloud Sync**: Added build-time injection of `JOBAUTO_GOOGLE_CLIENT_ID` & `JOBAUTO_GOOGLE_CLIENT_SECRET` via GitHub Actions Secrets (`jobauto/_cloud_defaults.py`, gitignored) so Windows users get instant **1-Click `Sign in with Google`** with zero setup while keeping the public repo clean.

## [2.5.0] - 2026-12-02

### Added
- **Backendless, Zero-Cost Google Drive Cloud Sync (`jobauto/cloud_sync.py`)**:
  - Added 100% serverless multi-device sync using Google OAuth 2.0 + PKCE (`S256`) on loopback (`http://127.0.0.1:8765/api/auth/google/callback`) storing a single private encrypted-in-transit archive inside the user's own hidden Google Drive `appDataFolder` (`drive.appdata` non-sensitive scope — zero backend servers, zero fees, 100% private).
  - Implemented row-level bidirectional **Smart Merge** across devices (`Pull → Merge → Pack → Push`): merges SQLite jobs by `(platform, external_id / url / fingerprint)` preserving highest pipeline stage and exact platform `applied_at` dates, automatically remaps CV paths between different PCs, merges `*_reachouts.json` with `tracked_job_id`, and supports optional Auto-Sync right after Portal Sync.
  - Added **Google Drive Cloud Sync** card in `Profile & Setup` (`Sign in with Google`, `Sync Now`, `Disconnect`, `Auto-Sync after Portal Sync`, and 1-time Desktop OAuth Client ID setup helper).
- **`Archive` Status for Completed / Past Applications (`archived`)**: Added `Archive` button on active `Offer` and `Interview` Kanban cards (and `Archived (Past / Closed)` in Job Detail status dropdown) so historical accepted/past jobs (e.g. from prior years) move cleanly out of your active pipeline and are **never re-promoted** during future Portal/Gmail syncs.
- **Instant `Run Search` Feedback**: Clicking `Run Search` now immediately activates the button spinner and surfaces the live scan progress bar right away.

## [2.4.4] - 2026-12-02

### Added
- **Inline LinkedIn `Hiring Posts Feed` Scraper & Panel (`POST /api/hiring-posts`)**: Clicking `Hiring Posts Feed` now actively scans LinkedIn Content Search in background minimized Chrome, filters out job-seeker posts, and renders structured hiring post cards directly inside `Scan Jobs` (Author, Headline, Post snippet, `DM Author ↗`, `Apply Link ↗`, `+ Track`, and `Open in Chrome ↗`).
- **Transparent `Job Intel Report` Card in Job Detail Drawer**: `Fetch Intel` now displays live step-by-step scanning progress, a dedicated structured report grid (`Signal`, `Applicants`, `Posted`, `Hidden Salary`, `HR Activity`, `Hiring Manager DM`, `Last Checked`), explicit blocker/non-job URL diagnostics, and automatic JD replacement when a fuller description is fetched (refreshing Skill Match % immediately).

### Fixed
- **Exact Platform `applied_at` Dates**: Hardened `parse_applied_date_iso()` (preferring explicit `applied/dilamar/dikirim` clauses, absolute dates before relative, and requiring `ago|lalu` for `m/h` tokens so `"10m"` / `"24h"` never match as today) and updated `JobTracker.apply_portal_sync()` to overwrite inaccurate sync-time timestamps with the exact date scraped from each portal.
- **Strict Gmail HR Matching & Role Disambiguation**: Expanded `_GENERIC_BRAND_WORDS` (e.g. `software`, `system`, `data`, `engineering`) and preserved 1-character leading tokens (fixing `"M+ Software"` false matches), skipped `"Program Magang"` emails for non-intern roles, and disambiguated multi-application companies by title overlap instead of promoting every role at once.
- **Same-Platform Deduplication (`Glints` & `Indeed`)**: Deduplicated `upsert_job()` and `apply_portal_sync()` by `(platform, role_company_fingerprint)` so already-applied Glints jobs and synthetic Indeed placeholder `jk` IDs never reappear as duplicate `new` cards.
- **LinkedIn 2026 Search & Dealls Search Scrapers**: Updated `LinkedInAdapter` to read LinkedIn's new `[componentkey^="job-card-component-ref-"]` cards (fixing `1 found` and `"Unknown"` company) and filtered `DeallsAdapter` to job detail links (`a[href*='/loker/'][href*='~']`) instead of category nav links.
- **Kalibrr `For offer` Stage, Reach-Out False Positives & Persistent `✓ Tracked` Flag**: Mapped Kalibrr `"For offer"` to `offer`, preserved `tracked_job_id` across LinkedIn Inbox re-syncs in `save_reachouts()`, filtered out peer internship inquiries (`"may i ask"`), and blocked conversational text from leaking into reach-out `role` extraction.
- **Windows Chrome Foreground Restore**: Added Win32 `ShowWindow`/`SetForegroundWindow` restore on `/api/browser/open-url` plus a confirmation toast so clicking external links or `Open in Chrome ↗` visibly surfaces the Chrome window.

## [2.4.3] - 2026-12-02

### Fixed
- **`Fetch Intel` Crash (`ensure_task_cdp` unexpected `log_cb`)**: Removed the invalid `log_cb` keyword argument when calling `ensure_task_cdp()` inside `POST /api/jobs/intel`.

## [2.4.2] - 2026-12-02

### Changed
- **Role-Aware `Find Tech Lead` / `Find Manager`**: Automatically adapts the Job Detail Drawer manager-search button to `Find Tech Lead` (`Engineering Manager OR Tech Lead OR CTO`) for tech roles and `Find Manager` (`Hiring Manager OR Head OR Manager`) for non-IT roles, and removed the tech-specific fallback in `Hiring Posts Feed ↗`.

## [2.4.1] - 2026-12-02

### Added
- **LinkedIn `Hiring Posts Feed ↗` Shortcut**: Added a 1-click button in the Scan bar that opens recent `"hiring" / "looking for"` LinkedIn feed posts matching your primary target role (sorted newest, past week) directly in Job-Auto Chrome — surfacing unadvertised roles not listed on the Jobs tab.
- **`Find Tech Lead` & Auto-Portfolio in Follow-Up DM**: Added a `Find Tech Lead` button (`Engineering Manager OR Tech Lead OR CTO`) in the Job Detail Drawer and automatically included your `portfolio_url` inside `Follow-Up HR` DMs when configured.

## [2.4.0] - 2026-12-02

### Added
- **Hidden Job Intelligence (Passive & On-Demand `Fetch Intel`)**:
  - Added `extract_page_intel()` and `parse_job_intel_payload()` to extract SEO `ld+json` `JobPosting` metadata (`baseSalary`, `datePosted`, `validThrough`), applicant counts, `Reposted` flags, `HR active` status, and LinkedIn `Meet the hiring team` manager profiles with zero extra requests during `Open & Auto-Fill` or on-demand via `POST /api/jobs/intel` (`Fetch Intel` button in Job Detail Drawer).
  - Added additive `intel_json` SQLite storage with automatic backfill of hidden salaries and JD snippets, plus automatic **`Early / Active HR`** vs **`Ghost Risk`** signal badges and direct **`DM Hiring Manager ↗`** links.

## [2.3.2] - 2026-12-02

### Added
- **Smart Location & Salary-Target Ranking Bonus**: Added `compute_preference_bonus()` to `evaluate_job()` and live `/api/jobs` ranking — awarding `+2` for jobs in your preferred city (`local(+2)`) or Remote (`remote(+2)`), `+3` for salaries above your target (`salary>target(+3)`), and `+1` for salaries in range (`salary-ok(+1)`), applied strictly after skill `min_score` passes so high-value local/remote roles automatically rise to the top of `Today · Apply`.

## [2.3.1] - 2026-12-02

### Changed
- **Custom Monochrome Brand Identity for Windows App & Installer**: Replaced the default Inno Setup CD-box artwork and generic executable icon with a custom obsidian monochrome `JA` icon (`assets/app.ico`) and wizard banners (`assets/wizard_large.bmp`, `assets/wizard_small.bmp`) featuring subtle `by Aditya Oryza · adityaoryza.my.id` branding and installer footer watermark.

## [2.3.0] - 2026-12-02

### Added
- **1-Click Windows Installer (`JobAutoStudio-Setup.exe`)**: Added a modern 3-step Inno Setup 6 installer (`installer.iss`) built automatically in GitHub Actions alongside the portable ZIP and `SHA256SUMS.txt` — installs cleanly per-user (no Admin UAC prompt), creates Desktop & Start Menu shortcuts, registers clean Windows uninstall, and links publisher/support metadata to `https://adityaoryza.my.id`.
- **Subtle Sidebar Website Link**: Added a quiet `adityaoryza.my.id ↗` link at the bottom of the Studio sidebar.

## [2.2.5] - 2026-12-01

### Changed
- **Generic Form Placeholders**: Replaced personal/specific placeholder examples (`6.500.000`, `9.000.000`, `Yogyakarta`, `Odoo`, `+62812...`) in `Profile & Setup` inputs with neutral generic examples suitable for all users.

## [2.2.4] - 2026-12-01

### Fixed
- **Accurate Playwright-Bound Loading Spinners**: Made `/api/browser/open-url` (`Open Job`, `Find HR`, `Reply HR Chat`, `Follow-Up HR`) and `/api/browser/open-logins` await actual Chrome tab opening & page load, and wired `prepareApply` / `reprefillActive` to poll until Playwright finishes pre-filling in Chrome — so loading spinners stay accurate until Chrome is truly ready, plus wired `Refresh` icon spinner.
- **Browser Connection Card Alignment**: Fixed the `Single portal` collapsible section inside `Browser Connection (CDP)` so expanded portal buttons align flush-left across the full card width instead of floating right with dead space on the left.

## [2.2.3] - 2026-12-01

### Added
- **Universal Button Loading, Copy Confirmation & Tactile Micro-Interactions**:
  - Added `withBtnLoading()` and `flashBtnSuccess()` across every async and copy button (`Save Profile`, `Save Filters`, `Save Details & Re-Analyze`, `Generate`, `Prepare & Pre-Fill`, `Open & Auto-Fill`, `Launch Chrome`, `Open All Login Tabs`, `Re-Fill Form`, `Save & Fill`, `Send Test`, `Copy Text`, `Copy Logs`, dock snippet buttons, and external `Open Job` / `Find HR` / `Follow-Up HR` actions) — preserving button width with zero layout shift, smooth SVG spinners, double-click prevention, and crisp `✓ Saved` / `✓ Copied` feedback.
  - Added subtle active-press scale feedback (`scale(0.98)`) across all enabled buttons.

### Fixed
- **Dark Mode Native Controls (`color-scheme: dark`)**: Set `color-scheme: light` / `dark` on `html` so native `datetime-local` calendar pickers, calendar icons, `<select>` popups, and scrollbars render cleanly in Dark Mode instead of blinding white.
- **Unified Job Detail Drawer Primary Buttons**: Updated `Prepare & Pre-Fill`, `Generate`, and `Save Details & Re-Analyze` from legacy blue to crisp monochrome matching the rest of the Studio.

## [2.2.2] - 2026-12-01

### Fixed
- **Profile & Filter Save-Sync Bugs**:
  - Removed the stale hidden `qpBlocked` field from `Save Profile & Settings` so saving Candidate Profile no longer wipes out `Blocked Companies`.
  - Auto-committed any pending text typed in `Exclude Title Keywords` / `Blocked Companies` inputs (e.g. typing `Doodex` and clicking `Save Filters` directly) and auto-saved immediately on every `Add` / `Block` / `×` chip click.
  - Stopped `Save Filters` and `Save Telegram/AI` from resetting `quickFormLoaded` and overwriting unsaved edits in the Candidate Profile card.

## [2.2.1] - 2026-12-01

### Fixed
- **Open All External Links Inside the Logged-In Job-Auto Chrome**: Added `POST /api/browser/open-url` and a global link interceptor so clicking `Open Job`, `Find HR`, `Reply HR Chat ↗`, `Follow-Up HR ↗`, `Open URL`, or any job link opens directly inside the same logged-in Job-Auto Chrome CDP window instead of the OS default browser (eliminating repeated logins).

## [2.2.0] - 2026-12-01

### Added
- **Dismissible & View-Aware `Applying Now` Dock**: Added a `×` close button (`POST /api/apply-dock/dismiss`) and automatic 1-line compact collapse when switching to `My Applications` or `Profile & Setup` (with a `Back to Apply` shortcut).
- **Persistent Auto-Watch Settings**: Saved `auto_watch` interval & platforms to `profile.json` so scheduled scans survive app restarts and updates instead of resetting to `Off`.
- **1-Click `Reset Filter` in Empty Queue State**: Added a `Reset Filter` button next to `Scan New Jobs` whenever strict filters or `Shortlisted` produce 0 results.

### Changed
- **Action-First `My Applications` Kanban & Compact Sync Bar**: Removed the empty `Shortlisted` column from the tracker Kanban and KPI strip (4 clean localized KPIs: `Applied`, `Interview`, `Offer`, `Response Rate`), reordered Kanban columns to **`Interview` → `Offer` → `Applied` → `Rejected`** with `max-h-[560px]` per-column scroll, and collapsed the 8 portal checkboxes inside `Sources (8 portals + Gmail & LinkedIn Inbox) ▾`.
- **Capped Priority Follow-Up Banner**: Limited the top `Upcoming Interviews / HR` banner to 6 visible items with a `+N more` / `Show less` toggle so it never pushes the job queue off-screen.
- **1-Click `Offline` Browser Badge & Full EN/ID Polish**: Clicking the `Offline` badge in `Profile & Setup` now launches Chrome directly, and remaining shortcut/empty-state strings are fully localized.

## [2.1.2] - 2026-12-01

### Changed
- **Cleaner 1:1 Sidebar Navigation**: Removed the redundant `Quick Filter` / `Pipeline` list from the left sidebar (where 4 separate items all routed to the same `My Applications` view and duplicated existing counts), keeping the sidebar focused strictly on the 3 primary views (`Today · Apply`, `My Applications`, `Profile & Setup`), `Daily Goal`, and account switcher.

## [2.1.1] - 2026-12-01

### Fixed
- **Auto-Relaunch Chrome When Previous CDP Endpoint Closed**: Fixed `start_prepare_apply()` and `open-login-tabs` so that when `self.cdp_url` is already stored from an earlier session but Chrome was later closed, Job-Auto checks `is_cdp_alive()` first and automatically relaunches Chrome instead of failing with `Chrome CDP gagal dibuka`.

## [2.1.0] - 2026-12-01

### Added
- **Cross-Platform Already-Applied Guard**: `Today · Apply` now automatically hides `New` jobs that you have already applied to (`Applied` / `Interview` / `Offer`) on another portal (with count surfaced in the noise indicator), eliminating duplicate cross-portal applications.
- **1-Click HR Follow-Up Queue (Applied 3–21 Days)**: Added `list_followup_due()` to surface warm recent applications right in the top priority banner with a 1-click `Follow-Up HR ↗` button that copies a personalized follow-up DM and opens LinkedIn HR search for that company.

### Fixed
- **Prevent Portal/Gmail Sync from Resurrecting Rejected Jobs**: Fixed a status transition bug in `sync_portal_applications()` where `rejected` jobs were downgraded back to `applied` during LinkedIn sync and then re-promoted to fake `interview`s by older Gmail assessment emails.
- **Auto-Reconnect Chrome During `Open & Auto-Fill`**: `start_prepare_apply()` now detects closed browser/CDP sessions, automatically relaunches Chrome/Brave once and retries form pre-fill instead of failing with raw `Target page, context or browser has been closed` errors.
- **Complete EN / ID Language Consistency**: Wired all new v2.0+ UI labels (`Open Scan Panel`, `More filters`, `Submitted & Next`, `Reply HR Chat`, `Follow-Up HR`, noise counters) into `I18N` so English and Bahasa Indonesia modes stay 100% consistent.

## [2.0.1] - 2026-12-01

### Fixed
- **Job Row Alignment in `Today · Apply`**: Removed a stray closing `</div>` in the queue job row template that pushed job titles to the center and wrapped platform/action buttons onto a second line.
- **Indonesian Multi-Dot Salary Parsing (`Hide below target salary`)**: Fixed `parse_salary_idr` regex so strings with two thousand-separators (e.g. `Rp 5.000.000 - Rp 7.000.000 per month`) parse accurately instead of returning `(0, 0)`, ensuring `Hide below target salary` properly filters under-budget roles.

## [2.0.0] - 2026-12-01

### Changed
- **Focused 3-Menu Daily Workflow (`Today · Apply`, `My Applications`, `Profile & Setup`)**:
  - Consolidated the 5-tab sidebar (`Setup`, `Search`, `Queue`, `Tracker`, `Insights`) into 3 intent-driven menus so users immediately know where to act without jumping across disconnected views.
  - Embedded **Scan New Jobs** directly inside an inline collapsible bar at the top of `Today · Apply` and folded **Analytics & CV Insights** into an expandable section inside `My Applications`.
- **Actionable-Only Queue & Smart Noise Reduction**:
  - Defaulted `Today · Apply` strictly to unapplied actionable jobs (`New + Shortlisted`) instead of mixing `Applied`, `Interview`, and `Rejected` records into the main list; removed the noisy `All jobs` mixed bucket from the sidebar pipeline.
  - Added on-by-default **Deduplicate** (`title + company` normalization with `+N dup` indicator) and **Hide below-target salary** filters with a live hidden-noise counter so duplicate cross-postings and under-budget roles stay out of the way.
- **Priority Follow-Up Banner & Human-Readable Actions**:
  - Upgraded the top banner in `Today · Apply` to surface both **Upcoming Interviews** and **Unread / Untracked LinkedIn HR Reach-Outs** (`Reply HR Chat ↗` / `Balas Chat HR ↗`) so warm recruiter leads are never buried under cold job listings.
  - Replaced abstract jargon (`Prepare`, `Apply Next`, bare score numbers) with clear action labels (`Open & Auto-Fill` / `Buka & Isi Form`, `Apply Top Match (#1)` / `Lamar Teratas (#1)`, `Match <score>`, `✓ Submitted & Next` / `✓ Sudah Submit & Lanjut`).

## [1.9.2] - 2026-12-01

### Changed
- **Distilled UI & Progressive Disclosure Across Setup, Search, and Queue**:
  - **Setup & Profile**: Distilled 7 sprawling cards (~30 simultaneous inputs) into a compact Browser + CV top row, 6 core Candidate Profile fields upfront (`Full Name`, `Email`, `Phone`, `Target Roles`, `Locations`, `Expected Salary`), and clean collapsible accordions for secondary pre-fill fields, `Filters & Blacklist`, and `Optional Integrations & Backup` (eliminating duplicate `Blocked Companies` inputs).
  - **Search & Queue**: Consolidated Search into one primary action bar with collapsible advanced scan options; streamlined Queue into a single filter row with contextual row actions (hiding `Prepare` and noisy icon clutter on already-processed/rejected jobs); collapsed `Activity Log` by default while keeping the live 1-line status preview.
- **Dark Mode Contrast & CSS Cache-Busting Fix**: Added `?v=__APP_VERSION__` + `Cache-Control: no-cache` on `/studio.css` so app updates never load stale cached stylesheets (fixing white stage pills in Dark Mode), unified all primary action buttons to crisp monochrome, and enforced dark surface/border styles across all inputs, selects, and badges.

## [1.9.1] - 2026-12-01

### Changed
- **Refined, Quieter Linear-Inspired UI (Light & Dark)**: Removed rainbow Kanban column top bars (replaced with subtle 6px status dots), unified the 5 rainbow KPI cards into one crisp typographic metric strip, replaced loud violet/purple stage pills across cards and tables with semantic neutral/muted badges, removed the blue dark-mode radial glow in favor of true neutral graphite (`#111317` / `#171a21`), toned down checked portal filter pills & checkboxes to monochrome, and aligned the `Sync All Portals + Gmail` button cleanly on the header row.

## [1.9.0] - 2026-12-01

### Added
- **Offline Local Tailwind CSS Bundle (`jobauto/studio.css`)**: Replaced the runtime `cdn.tailwindcss.com` script with a precompiled, minified 46 KB local stylesheet served at `/studio.css` and bundled inside `JobAutoStudio.exe` for instant startup and full offline reliability.
- **Reproducible Pinned Builds & SHA-256 Auto-Updater Verification**: Added `requirements-build.txt` for deterministic Windows EXE builds, generated `SHA256SUMS.txt` on every GitHub Release, and verified ZIP integrity in `jobauto/updater.py` before applying 1-click updates.
- **Automated CI Quality Gates & Release Notes**: Added `scripts/check_release.py` (inline JS `node --check`, version consistency across all files/tags, `CHANGELOG.md` presence, CSS bundle check), `ruff` critical lint gate in CI, dynamic `APP_VERSION` injection into the UI, `scripts/extract_release_notes.py` for automatic GitHub Release notes, persistent rotating log file (`data/studio.log`, 2 MB x 3), and an optional Windows Code Signing hook in `build-windows.yml`.

## [1.8.6] - 2026-12-01

### Fixed
- **SPA Loading Skeleton Race Breaking Page 2+ on LinkedIn, JobStreet, and Glints**: Fixed `_wait_for_dom_change()` treating the transient empty loading state `(0, "", "")` between pages as "next page ready", which caused LinkedIn (`Applied:10/2p`), JobStreet (`25`), and Glints (`25`) to read 0 cards on page 2 and stop early. `_wait_for_dom_change()` now ignores empty counts (`cur_sig[0] <= 0`) and waits up to 12s until real cards render before advancing.

## [1.8.5] - 2026-12-01

### Fixed
- **Pagination & Loop Robustness Across All Portals**:
  - **LinkedIn**: Added active-page next-sibling selector (`li.artdeco-pagination__indicator--number.active + li button`) for language-agnostic pagination.
  - **Dealls & Kalibrr**: Fixed potential infinite loop when a pagination/load-more click produces no DOM change; added English card splitter support (`View Application Progress`) for Dealls.
  - **Indeed**: Reduced DOM evaluation calls per poll tick from 3–5x to 1x for faster, cleaner pagination.
  - Added full multi-portal pagination regression tests covering LinkedIn (250 jobs / 25 pages), JobStreet (100 jobs / 4 pages), Glints (150 jobs / 6 pages including collapsed `...` pagination), Dealls, Kalibrr (`ACTIVE` + `INACTIVE`), Indeed, and Gmail `Older` pagination.

## [1.8.4] - 2026-12-01

### Fixed
- **Pagination Stopped at Page 1 on LinkedIn, JobStreet, and Glints**: Fixed `_is_locator_clickable()` falsely treating enabled buttons with Tailwind utility classes (e.g. `disabled:opacity-50`) as disabled, which stopped LinkedIn at 10, JobStreet at 25, and Glints at 25. Also prioritized bottom pagination `Next` buttons (`prefer_last=True`) over header/sidebar buttons, added JS `el.click()` fallback for minimized background Chrome, added per-tab page counts in LinkedIn sync logs, and added `wait_for_selector("tr.zA")` for Gmail HR Inbox.

## [1.8.3] - 2026-12-01

### Added
- **Live Sync Progress Panel & Tactile Button UX**: Added an inline live progress panel directly inside `04 · Job Tracker` showing real-time shimmer progress bar, elapsed timer, per-portal live status chips (`Waiting`, spinning `Running` with page/count detail, `✓ Done`, `Skipped`, `Error`), inline **Stop** button, and adaptive 1s polling while busy. Upgraded all action buttons (`Sync All Portals + Gmail`, `Run Search`, `Apply Next`, `Refresh`, Kanban stage transitions, table stage dropdown, `+ Track`, filter Clear/Reset, and global press/focus feedback) with loading spinners and disabled states during in-flight requests.

### Fixed
- **Full History Fetching Across All Portals (200+ LinkedIn & Other Portals)**: Replaced brittle fixed sleeps with condition-based DOM-change waiting (`_wait_for_dom_change`) and 2-page stagnation tolerance so slow page transitions or cross-tab overlaps never abort pagination early. Raised pagination/scroll limits across **LinkedIn** (100 Applied pages + classic `/my-items/` fallback + `Show more`/numbered pagination), **JobStreet** (100 pages), **Glints** (100 pages + collapsed `...` arrow fallback), **Dealls** (full scroll + Load More), **Kalibrr** (full scroll + Load More/Next on `ACTIVE`/`INACTIVE`), **Indeed** (full scroll + Show More/Next), **Gmail HR Inbox** (5 pages, 120d window), and **LinkedIn HR Inbox** (100 threads across all tabs), and raised active job matching limit to 5,000.

## [1.8.2] - 2026-12-01

### Fixed
- **`+ Track` Button on LinkedIn HR Reach-Outs**: Fixed two bugs in `POST /api/reachouts/import` (`upsert_job()` tuple order `(is_new, job_id)` and calling `tracker.update_status()` instead of non-existent `set_status()`). Tracked reach-outs now immediately appear in the Job Tracker Kanban board (`Shortlisted` / `Interview`), toast confirmation, and turn into a clickable green **`✓ Tracked #ID`** button that opens the Job Detail Drawer.

## [1.8.1] - 2026-12-01

### Added
- **Full-Dataset Pagination in `03 · Queue & Apply`**: Raised fetch limit to 2,000 jobs (eliminating the 200-job cap) and added a proper pagination bar with numbered pages, Prev/Next navigation, and configurable page size (`15 / 25 / 50 / 100` per page).
- **Rich LinkedIn HR Reach-Out Intelligence**: Automatically inspects top HR reach-out threads inside `/messaging/` to extract the exact **Hiring Company** (including client + agency attribution like `Glee Trees Pte Ltd (via Glints)`), **Target Role**, **HR Headline & Direct Profile URL (`/in/...`)**, **Location / Work Mode / Salary**, **Company Website**, **Full Opening Message**, and **Exact Thread URL**, plus 1-click research buttons (`HR Profile`, `Company`, `Reviews`, `Website`, `Open Chat`, `+ Track`).
- **Guaranteed CDP Auto-Minimize for Background Chrome**: Uses Chrome DevTools Protocol `Browser.setWindowBounds(windowState="minimized")` whenever Search or Sync runs in default Background Mode (even if Chrome was already open from earlier login), and automatically restores `normal` when opening Login Tabs or `Prepare & Apply`.

## [1.8.0] - 2026-12-01

### Added
- **LinkedIn HR Inbox & Recruiter Reach-Out Sync (Read-Only)**: Automatically scans `linkedin.com/messaging/` (`Focused`, `InMail`, and `Jobs` filter views) alongside Portal & Gmail Sync:
  - Filters out LinkedIn promos, sponsored messages, and personal chats while surfacing genuine HR reach-outs, InMails, and interview/pre-screening messages.
  - Displays a dedicated **`LinkedIn HR Inbox & Recruiter Reach-Outs`** panel in `04 · Job Tracker` (persisted per profile) with unread highlights, category badges (`Reach-Out`, `Interview / Screening`, `Offer`), 1-click **`Open Chat`**, and 1-click **`+ Track`** (`POST /api/reachouts/import`).
  - Auto-matches HR DM status updates onto existing tracked jobs in `Job Tracker`.
  - Fully localized in both **EN** and **ID**.

## [1.7.0] - 2026-12-01

### Added
- **100% Pure English (`EN`) & Pure Bahasa Indonesia (`ID`) UI Language Switcher**: Eliminated all mixed Indonesian/English copy across Studio UI and added a 1-click **`EN` / `ID`** toggle in the sidebar footer (persisted in `localStorage`) covering all navigation tabs, forms, modals, filters, Kanban columns, tooltips, and checklists.
- **First-Time Setup & Requirements Checklist Banner**: Automatically appears for fresh installations and verifies all 4 real prerequisites live: (1) Chrome/Brave installed & CDP readiness, (2) CV PDF uploaded & Candidate Profile complete, (3) One-Time Sign In to all Job Portals & Gmail inside Job-Auto Chrome (`Open Login Tabs` + `I've Signed In`), and (4) First Job Search or Portal Sync. Auto-hides once complete and can be reopened anytime from `01 · Browser & Profile`.

### Fixed
- **Duplicate Setup Cards Removed**: Cleaned up duplicated configuration cards in `01 · Browser & Profile` so every DOM ID is unique.
- **Resilient LinkedIn Search Extraction**: Added a DOM link-based fallback extractor in `LinkedInAdapter` so LinkedIn searches still capture job cards even if LinkedIn renames `<li>` container classes.

## [1.6.2] - 2026-12-01

### Added
- **Periodic Auto-Update Check (Every 15 Minutes)**: Studio now periodically checks GitHub Releases every 15 minutes in the background (rate-limit-free) so the `Update available` banner pops up automatically even when left open all day.

### Fixed
- **Background Minimized Chrome (Fixes Headless CAPTCHA Blocks)**: Replaced `--headless=new` with a real normal Chrome window launched minimized (`--start-minimized` + `SW_SHOWMINNOACTIVE` — never steals focus or covers your screen) so sites like Indeed, Dealls, and Glints don't immediately gate `HeadlessChrome`, and if a site ever asks for verification/login you can click the minimized Chrome icon directly. Also stops immediately without retrying when a CAPTCHA is detected.

## [1.6.1] - 2026-12-01

### Improved
- **Full History Pagination Sync**: Increased pagination caps across LinkedIn (up to 30 pages / ~600 applications across `Applied`, `Interview`, and `Archived`), JobStreet (up to 24 pages), and Glints (up to 24 pages) with automatic stop when reaching the final page.

## [1.6.0] - 2026-12-01

### Added
- **Default Background Headless Mode (`--headless=new`) + Developer `Show Browser (Headed)` Toggle**: Search and Portal/Gmail Sync now run silently in the background by default using your saved `chrome-job-auto` profile (preserving cookies, `localStorage`, and `IndexedDB` with zero visible popups). Flip `Show Browser (Headed)` ON anytime to watch live tabs, and `Prepare & Apply` auto-opens visible Chrome when needed.
- **Scalable Job Tracker for 1,000+ Applications**: Independent fixed-height scrollable Kanban columns with per-column `Load +20 more` pagination, plus a **Board / Compact Table** view toggle (25/page pagination), platform/date/staleness filters, and sorting.
- **Real Applied Dates & Ghosted (>30d) Detection**: Parses exact Indonesian & English absolute/relative applied dates from all 6 portals (`1 Des 2026`, `13 Okt 2026`, `Sep 27`, `applied 28 days ago`, etc.) and flags `Follow up (7–29d)` vs **`Ghosted (30d+)`** applications.
- **Elegant Semi-Dark Midnight Slate Theme**: Replaced flat pitch-black dark mode with a layered cool-slate graphite palette (`#141923` canvas, `#1c2432` elevated cards, `#212a3a` nested Kanban cards, translucent hairline borders).

### Fixed
- **Strict Gmail Company Matching**: Prevented false-positive email matches on generic Indonesian corporate words (e.g. `"Central"`, `"Prima"`, `"Bank"` no longer cross-match unrelated emails like BRI onto PT Central Proteina Prima).

## [1.5.0] - 2026-12-01

### Added
- **Delete Profile**: Added safe profile deletion (with custom confirmation modal, automatic switch back to `default`, and isolated DB cleanup) right inside the sidebar Account Switcher.

### Fixed
- **Verified Per-Portal Sync Extractors (All 6 Portals + Gmail)**: Rewrote each portal's sync parser against its live DOM & pagination:
  - **LinkedIn**: Direct `/jobs-tracker/?stage=applied|interview|archived` extraction (fixed `(Verified job)` duplicate title bug).
  - **JobStreet**: `[data-automation^="job-item-"]` key-value extractor across all pagination pages.
  - **Glints**: Numbered pagination (`Paginate` buttons) to fetch all 90-day applications instead of only page 1.
  - **Dealls**: Switched to real `/loker/applied` URL and header-only status parsing (no false matches on timeline labels).
  - **Kalibrr**: Switched to real `/candidate/applications` (`ACTIVE` & `INACTIVE` tabs).
  - **Indeed**: Status-first `viewjob` card parser cleanly separating status, title, company, and location.
  - **Gmail HR Inbox**: Filtered out LinkedIn Job Alert digests so real HR replies, interview invitations, and `"telah melihat lamaranmu"` notifications match accurately.

## [1.4.4] - 2026-12-01

### Fixed
- **LinkedIn New `/jobs-tracker/` Multi-Tab Sync**: Automatically switches from the default `Saved` tab into `In Progress`, `Interview`, `Applied`, and `Archived` tabs on LinkedIn's new Job Tracker page to sync active applications, interviews, and rejections.
- **Kalibrr Real Applications URL**: Updated Kalibrr sync URL directly to `jobseeker.kalibrr.com/job-board/my-applications/1`.

## [1.4.3] - 2026-12-01

### Fixed
- **Seamless `Update & Restart` (Zero `ERR_CONNECTION_REFUSED`)**: Fixed Chrome/Edge `--user-data-dir` singleton handoff race where restarting `JobAutoStudio.exe` while the old window was still open caused the new server to exit prematurely; the old window now closes cleanly and the new server stays alive via UI heartbeat.

## [1.4.2] - 2026-12-01

### Added
- **1-Click `Copy Logs` Diagnostics Button**: Copy full timestamped Activity Log plus version, browser CDP status, stats, and sync summary directly from the Activity Log header.

### Fixed
- **LinkedIn Search Selectors**: Updated logged-in LinkedIn Jobs card selectors (`li[data-occludable-job-id]`, `li.scaffold-layout__list-item`, `div[data-job-id]`) with SPA hydration wait so LinkedIn stops returning 0 results.
- **Universal Anchor-Driven Portal Sync & Smarter Gmail Matching**: Added universal job-link fallback extraction + diagnostic URL logging in `sync_status.py`, plus compact brand-token matching for HR emails in Gmail.
- **Faster RemoteOK Scans**: Deduplicated redundant per-location queries for location-agnostic RemoteOK searches.

## [1.4.1] - 2026-12-01

### Fixed
- **More Accurate Portal Status Sync**: Added automatic scrolling on *My Applications* pages to load full history, unique fallback URLs for React `onClick` cards without `<a href>`, and broader LinkedIn/JobStreet card selectors.
- **Accurate Daily Goal Count**: Historical applications auto-imported from portals no longer inflate today's `Daily Goal` counter unless applied today.

## [1.4.0] - 2026-12-01

### Added
- **Automated Portal & Gmail Status Sync**: 1-click **Sync All Portals + Gmail** inside **04 · Job Tracker** checks your authenticated *My Applications* pages (LinkedIn, JobStreet, Glints, Dealls, Kalibrr, Indeed) plus HR reply emails in Gmail via Chrome/Brave CDP.
- **Zero-Manual Stage Progression**: Automatically moves jobs to `Interview`, `Offer`, or `Rejected`, stamps live HR activity pills (`Viewed by HR`, `Resume downloaded`, `In Review`, `Gmail: ...`), auto-imports applications made outside the app, and sends Telegram alerts on stage changes.
- **Auto-Sync with Auto-Watch**: Scheduled Auto-Watch cycles now automatically run Portal + Gmail Status Sync right after scanning new jobs.

## [1.3.0] - 2026-12-01

### Added
- **04 · Job Tracker (Kanban Pipeline Dashboard)**: Dedicated drag-and-drop Kanban board (`Shortlisted` → `Applied` → `Interview` → `Offer` / `Rejected`) with funnel KPI cards, response rate metric, and 1-click stage advancement.
- **Persistent Windows AppData Storage**: Packaged Windows `.exe` now stores user data (`profile.json`, `profiles/`, `resumes/`, `data/`) in `%LOCALAPPDATA%\JobAutoStudio` with automatic legacy data migration — reinstalling or extracting a new version never wipes existing data.
- **Parallel Multi-Tab Search (`1x–4x`) + Smart Retry**: Run multiple job boards concurrently across CDP tabs with automatic transient retry and orphan-tab cleanup.
- **Crisp Offline Inline SVG Platform Logos**: Replaced external favicon images with crisp vector SVG brand marks (0ms load, Retina-sharp, 100% offline).
- **Slide-Over Job Detail Drawer & CV Skill Gap**: Click any job to inspect Matched vs Missing Skills, save private notes, schedule interviews (`datetime`, Zoom/Meet link, HR name), and add to **Google Calendar** in 1 click.
- **Smart Writing Assistant (Offline + BYOK Gemini / OpenAI / Ollama)**: Generate tailored Cover Letters, HR Cold DMs, and Screening Q&A answers directly inside the Job Detail drawer.
- **Salary vs Target Badges**: Automatically highlights `Above target`, `In target range`, or `Below target` against your expected monthly salary.
- **Visual Filter & Blacklist Manager, Telegram Auto-Watch Alerts, & 1-Click Backup/Restore ZIP** in **01 · Browser & Profile** (zero JSON editing needed).

## [1.2.2] - 2026-12-01

### Fixed
- **Zero-Rate-Limit Auto-Update Check**: Switched release version checks from unauthenticated `api.github.com` (60 req/hr IP limit) to `github.com/.../releases/latest` HEAD redirect resolution with REST API fallback, plus clearer error messages in the Studio toast.

## [1.2.1] - 2026-12-01

### Added
- **Official Platform Icons**: Replaced plain text platform labels with official brand favicons (with brand-colored monogram fallbacks) across Search platform chips, Queue rows, Review Dock, and Insights.
- **Repository Documentation**: Added `CHANGELOG.md` and `CONTRIBUTING.md`, plus GitHub repository topics and metadata.

## [1.2.0] - 2026-12-01

### Added
- **+ Add New Profile** modal right in the sidebar Account Switcher (create multiple isolated profiles with separate SQLite databases).
- **1-Click Self-Updater**: Automatic GitHub Release version check with an in-app **Update & Restart** button (Windows `.exe` silent batch swap without Mark-of-the-Web prompts, plus `git pull` for source installs).
- **Multi-Industry Smart CV Auto-Setup**: PDF resume parser supporting Tech, Customer Service, Translation, Education, Marketing/Content, Admin, Finance, HR, Design, and Sales.
- **Salary & Work-Mode Intelligence**: Automatic `IDR`/`USD`/`SGD`/`EUR` salary extraction, currency-normalized Highest Salary sorting, and `Remote`/`Hybrid`/`Onsite` filters.
- **Cross-Platform Duplicate Detection**: Fingerprints `(company, role)` across boards and auto-skips duplicates once applied.
- **Insights Tab & Follow-Up Reminders**: Conversion analytics by CV and platform, plus `>7d` follow-up reminders and HR Cold DM helper.

### Fixed
- Eliminated false-positive role detection (e.g., `"Finance Staff"`) on software engineering resumes.
- Replaced native `prompt()` dialogs with a custom Daily Goal modal (`zero` vanilla browser popups).

## [1.1.1] - 2026-12-01

### Fixed
- Eliminated flashing PowerShell console windows every 2.5 seconds on Windows `.exe` by switching browser status polling to pure HTTP CDP checks and adding `CREATE_NO_WINDOW`.
- Fixed `[WinError 10013]` socket permission errors on Windows by auto-falling back across local ports (`8765..8789`, then ephemeral port `0`).
- Guarded `sys.stdout`/`sys.stderr` when running as a PyInstaller `--windowed` executable.

## [1.1.0] - 2026-12-01

### Added
- Responsive Tailwind CSS Studio UI with half-screen adaptive layout (`xl:` drawer breakpoint) and zero-overflow card list.
- Standalone Windows Desktop App (`JobAutoStudio.exe`) built via GitHub Actions with version metadata and `--selftest` smoke check.

## [1.0.0] - 2026-12-01

### Added
- Initial release of Job-Auto Studio with CLI and local web studio across 8 job boards (LinkedIn, JobStreet, Glints, Dealls, Kalibrr, Indeed, Direct ATS, RemoteOK).
- Human-in-the-loop Chrome/Brave CDP pre-fill that always pauses before final submission.
