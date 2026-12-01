# Job-Auto Studio

[![CI](https://github.com/adityaoryza/job-auto/actions/workflows/ci.yml/badge.svg)](https://github.com/adityaoryza/job-auto/actions/workflows/ci.yml)
[![Build Windows Desktop App](https://github.com/adityaoryza/job-auto/actions/workflows/build-windows.yml/badge.svg)](https://github.com/adityaoryza/job-auto/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

A local, human-in-the-loop **Job Search & Application Workbench** built with Python and Playwright. Designed for both developers (CLI / WSL2 / Linux) and non-technical users (**standalone Windows 10/11 `.exe` Desktop App** with zero Python setup).

---

## Highlights

- **Smart CV Auto-Setup (Multi-Industry)**: Upload any PDF resume — Job-Auto extracts contact info, experience, and skills across Tech, Customer Support, Translation, Education, Marketing/Content, Admin, Finance, HR, Design, and Sales, automatically generating tailored search keywords and scoring weights.
- **8 Job Sources**: LinkedIn (`linkedin`), JobStreet / Seek (`jobstreet`), Glints (`glints`), Dealls (`dealls`), Kalibrr (`kalibrr`), Indeed (`indeed`), Direct ATS (`ats` — Greenhouse, Lever, Ashby), and RemoteOK (`remoteok`).
- **Freshness & Early-Applicant Targeting**: Filter LinkedIn postings within the last 30m / 1h / 3h / 6h / 24h (`f_TPR=r<seconds>`, `sortBy=DD`) and **Under 10 applicants** (`f_EA=true`), plus recency filters on JobStreet, Indeed, Glints, and Dealls.
- **Salary & Work-Mode Intelligence**: Automatically extracts salary ranges (`IDR`, `USD`, `SGD`, `EUR`) and work arrangements (`Remote`, `Hybrid`, `Onsite`), normalizing currencies for instant **Highest Salary** sorting.
- **Cross-Platform Duplicate Detection**: Fingerprints `(company, role)` across boards so identical listings posted on multiple job sites are flagged and auto-skipped once applied.
- **Human-in-the-Loop Pre-Fill**: Connects to your real Google Chrome / Brave browser via Chrome DevTools Protocol (CDP), routes the right CV PDF & cover note per role, pre-fills multi-step forms, and **always pauses before final Submit** for your review.
- **Multi-Profile & 1-Click Self-Updater**: Create isolated profiles (each with its own SQLite database), track conversion rates by CV & platform in **Insights**, and install new releases in 1 click directly from the app.

---

## Option A — Windows 10/11 Standalone Desktop App (No Python Needed)

1. Download **`JobAutoStudio-Windows-x64.zip`** from [**Latest Releases**](https://github.com/adityaoryza/job-auto/releases/latest).
2. Right-click the ZIP → **Extract All...**.
3. Double-click **`JobAutoStudio.exe`**.
4. In **01 · Browser & Profile**, click **Chrome** to sign in to your job boards once, then upload your **CV PDF** — your profile and target roles will auto-configure automatically.
5. Future updates appear inside the sidebar and install in **1 click** without re-downloading manually.

---

## Option B — Run from Source (Linux / WSL2 / macOS / Windows Python 3.10+)

```bash
git clone https://github.com/adityaoryza/job-auto.git
cd job-auto
pip install -r requirements.txt

# Launch standalone desktop window
python3 job_auto.py desktop

# Or run local web server (http://127.0.0.1:8765)
python3 job_auto.py studio
```

### CLI Commands

```bash
python3 job_auto.py chrome                                             # Open Chrome with CDP (port 9222)
python3 job_auto.py search --platforms linkedin,dealls --within-minutes 180 --early-only
python3 job_auto.py list --status new --limit 30
python3 job_auto.py apply --limit 5
python3 job_auto.py status
python3 job_auto.py export data/jobs.csv
```

---

## Architecture

```text
job-auto/
├── job_auto.py                 # CLI & frozen Desktop App entrypoint
├── jobauto/
│   ├── browser.py              # Cross-platform Chrome/Brave CDP launcher
│   ├── config.py               # Profile, search, filter, and multi-CV routing
│   ├── cv_parser.py            # Multi-industry PDF resume parser & role generator
│   ├── runner.py               # CLI search & apply runner
│   ├── scoring.py              # Word-boundary skill scoring & salary/work-mode extractor
│   ├── studio.py               # Local ThreadingHTTPServer API & Desktop window host
│   ├── studio_ui.html          # Responsive Tailwind CSS Studio frontend
│   ├── tracker.py              # SQLite tracker, cross-platform dedupe & analytics
│   ├── updater.py              # GitHub Releases version check & 1-click self-updater
│   └── platforms/              # LinkedIn, JobStreet, Glints, Dealls, Kalibrr, Indeed, ATS, RemoteOK
└── tests/
    └── test_jobauto.py         # Offline unit test suite
```

## Privacy & Safety

- **100% Local**: Your resumes, `profile.json`, `profiles/`, SQLite database (`data/`), and browser cookies never leave your machine and are excluded via `.gitignore`.
- **Safe Automation**: Never stores passwords, never attempts to bypass CAPTCHAs or anti-bot gates, and never submits an application without explicit human review.

## Running Tests

```bash
python3 job_auto.py --selftest
python3 -m unittest discover -s tests -v
```

## License

[MIT](LICENSE)
