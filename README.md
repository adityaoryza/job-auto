# Job-Auto Studio

Semi-automated job search, weighted CV matching, and human-in-the-loop application workbench built with **Python 3.10+** and **Playwright** (zero extra runtime dependencies).

## Features

- **5 Job Board Adapters**: LinkedIn (`linkedin`), JobStreet / Seek (`jobstreet`), Glints (`glints`), Kalibrr (`kalibrr`), and Indeed (`indeed`).
- **Freshness & Early-Applicant Filters**: Filter LinkedIn jobs posted within the last 30m / 1h / 3h / 6h / 24h (`f_TPR=r<seconds>`, `sortBy=DD`) and **Under 10 applicants** (`f_EA=true`), plus recency filters for JobStreet, Indeed, and Glints.
- **Weighted Word-Boundary Scoring**: Ranks jobs by your core CV skills with regex word boundaries (preventing false positives such as matching `erp` inside a company name) and location/company exclusions.
- **Dynamic Multi-CV & Cover Note Routing**: Automatically uploads the right resume PDF and selects the tailored cover note based on job title keywords (e.g., Odoo/ERP CV vs. Backend/Fullstack CV).
- **Local Studio Web UI**: Clean, responsive light/dark workbench (`http://127.0.0.1:8765`) with:
  - One-click **Launch Chrome / Brave (CDP)** from WSL2
  - Dynamic PDF upload & CV keyword routing
  - Live search progress bar & **Stop Search**
  - Quick filter presets, bulk actions, keyboard shortcuts (`j`/`k`/`p`/`s`/`/`), and one-click **Block Company**
  - Active Review Dock with JD highlights, **Re-Prefill**, one-click copy cheat sheet, inline notes, and automatic tab cleanup
  - Full application lifecycle tracker (`new`, `shortlisted`, `applied`, `interview`, `offer`, `rejected`, `skipped`, `failed`), daily goal counter, and CSV export
- **Human-in-the-Loop by Design**: Never stores passwords, never bypasses CAPTCHAs or anti-bot gates, and **always pauses before final Submit** for manual review.

## Quickstart

### 1. Install dependencies

```bash
pip install -r requirements.txt
playwright install chromium
```

### 2. Configure your profile

```bash
cp profile.example.json profile.json
mkdir -p resumes
```

Edit `profile.json` with your details, keywords, weights, and filters — or launch the Studio UI and configure/upload your CVs directly from the browser.

### 3. Launch Job-Auto Studio UI

```bash
python3 job_auto.py studio
```

Open **http://127.0.0.1:8765** in your browser:
1. **01 · Browser & Profile** — Click **Launch Chrome** (port `9222`) or **Brave** (port `9223`), log in once to your job boards, and upload your CV PDFs.
2. **02 · Search Jobs** — Select platforms, freshness window, and click **Run Search**.
3. **03 · Queue & Apply** — Filter matches, click **Prepare** (or **Apply Next**), review the pre-filled form in Chrome, click **Submit** manually, and record the outcome.

## CLI Reference

```bash
# Launch Windows Chrome or Brave with CDP from WSL2
python3 job_auto.py chrome
python3 job_auto.py brave

# Start local Studio Web UI
python3 job_auto.py studio --port 8765

# Search from CLI (auto-detects active Chrome/Brave CDP)
python3 job_auto.py search --platforms linkedin,jobstreet --within-minutes 180 --early-only

# Inspect queue and tracker summary
python3 job_auto.py list --status new --limit 30
python3 job_auto.py status

# Terminal-based semi-automated apply session
python3 job_auto.py apply --limit 5

# Export tracker to CSV
python3 job_auto.py export data/jobs.csv
```

## Project Structure

```text
job-auto/
├── job_auto.py                 # CLI entrypoint
├── jobauto/
│   ├── browser.py              # Windows Chrome/Brave CDP launcher & context manager
│   ├── config.py               # Profile, search, filter, and CV/cover-note routing
│   ├── runner.py               # CLI search & apply orchestration
│   ├── scoring.py              # Word-boundary weighted relevance scoring
│   ├── session.py              # Manual interactive login (storage_state mode 600)
│   ├── studio.py               # Local ThreadingHTTPServer API for Studio UI
│   ├── studio_ui.html          # Single-file responsive Studio frontend
│   ├── tracker.py              # SQLite job tracker with deduplication & CSV export
│   └── platforms/
│       ├── base.py             # Shared pre-fill, label/select matching, JD highlights
│       ├── linkedin.py         # LinkedIn Jobs + multi-step Easy Apply pre-fill
│       ├── jobstreet.py        # JobStreet / Seek adapter
│       ├── glints.py           # Glints & Kalibrr adapters
│       └── indeed.py           # Indeed adapter
├── tests/
│   └── test_jobauto.py         # Offline unit test suite
├── .github/workflows/ci.yml    # GitHub Actions CI (Python 3.10–3.12)
├── profile.example.json        # Sanitized configuration template
├── pyproject.toml              # Package metadata & script entrypoint
├── requirements.txt
└── LICENSE
```

## Testing

```bash
python3 job_auto.py --selftest
python3 -m unittest discover -s tests -v
```

## Privacy & Safety

- `.auth/`, `profile.json`, `resumes/`, `data/`, `evidence/`, `*.pdf`, and `.env*` are git-ignored by default so personal data and live browser sessions are never committed.
- Failed search pages capture screenshots under `evidence/<date>-search/` for selector debugging.

## License

[MIT](LICENSE)
