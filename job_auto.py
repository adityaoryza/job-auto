#!/usr/bin/env python3
"""CLI for semi-automated job search and application tracking.

Examples:
    python3 job_auto.py login linkedin
    python3 job_auto.py search --platforms linkedin,jobstreet
    python3 job_auto.py list --status new
    python3 job_auto.py apply --limit 5
    python3 job_auto.py export data/jobs.csv
    python3 job_auto.py --selftest
"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path

# In PyInstaller --windowed (.exe without console), stdout/stderr are None on Windows
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

from jobauto.browser import launch_windows_brave, launch_windows_chrome
from jobauto.config import DATA_DIR, DEFAULT_PROFILE_PATH, EXAMPLE_PROFILE_PATH, IS_FROZEN, AppConfig, FilterConfig, load_config
from jobauto.platforms import ADAPTERS, get_adapter
from jobauto.runner import run_apply, run_search
from jobauto.scoring import evaluate_job
from jobauto.session import has_session, interactive_login
from jobauto.studio import run_desktop_app, run_studio
from jobauto.tracker import VALID_STATUSES, JobTracker


def run_selftest() -> None:
    """Offline self-check of URL builders, scoring filters, and SQLite/CSV tracker."""
    # 1. Platform URL builders (including freshness & early-applicant filters)
    for name in sorted(ADAPTERS):
        adapter = get_adapter(name)
        url = adapter.build_search_url(
            "QA Engineer",
            "Jakarta",
            remote_only=True,
            easy_apply_only=True,
            posted_within_minutes=60,
            early_applicant_only=True,
        )
        assert url.startswith("https://"), f"{name} bad url: {url}"
        if name == "linkedin":
            assert "f_TPR=r3600" in url and "f_EA=true" in url and "sortBy=DD" in url, f"linkedin freshness missing: {url}"

    # 2. Scoring & filtering (word boundary + weighted CV skills)
    flt = FilterConfig(
        must_include_any=["odoo", "erp", "python", "backend"],
        keyword_weights={"odoo": 5, "python": 3, "erp": 3, "backend": 2},
        exclude_title_keywords=["intern", "qa", "java"],
        exclude_companies=["badcorp"],
        allowed_locations=["indonesia", "remote", "singapore"],
        min_score=2,
    )
    ok = evaluate_job("Odoo Developer", "GoodCo", "Remote", "Python PostgreSQL", flt, remote_only=True)
    assert ok.accepted and ok.score == 8, f"expected accepted score=8, got {ok}"

    no_false_erp = evaluate_job("Backend Developer", "eRpay", "Jakarta, Indonesia", "Node.js", flt)
    assert no_false_erp.accepted and no_false_erp.score == 2, f"eRpay should not match erp: {no_false_erp}"

    no_false_java = evaluate_job("JavaScript Backend Developer", "GoodCo", "Indonesia", "Python", flt)
    assert no_false_java.accepted, "javascript should not be blocked by excluded 'java'"

    blocked_title = evaluate_job("QA Intern", "GoodCo", "Remote", "Python", flt)
    assert not blocked_title.accepted, "intern/qa title should be rejected"

    blocked_co = evaluate_job("Python Developer", "BadCorp", "Remote", "Python", flt)
    assert not blocked_co.accepted, "excluded company should be rejected"

    blocked_loc = evaluate_job("Python Developer", "GoodCo", "Riyadh, Saudi Arabia", "Onsite", flt)
    assert not blocked_loc.accepted, "non-allowed location should be rejected"

    # 3. Tracker dedupe, status update, CSV export
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "jobs.db"
        csv_out = Path(tmp) / "jobs.csv"
        tracker = JobTracker(db)
        is_new_1, jid_1 = tracker.upsert_job(
            platform="linkedin",
            external_id="12345",
            title="QA Engineer",
            company="Acme",
            location="Remote",
            url="https://www.linkedin.com/jobs/view/12345/#top",
            easy_apply=True,
            score=2,
            match_reason="matched: qa, automation",
        )
        is_new_2, jid_2 = tracker.upsert_job(
            platform="linkedin",
            external_id="12345",
            title="QA Engineer",
            company="Acme",
            location="Remote",
            url="https://www.linkedin.com/jobs/view/12345/",
            easy_apply=True,
            score=2,
            match_reason="matched: qa, automation",
        )
        assert is_new_1 and not is_new_2 and jid_1 == jid_2, "dedupe failed"
        tracker.update_status(jid_1, "applied", notes="checked")
        fetched = tracker.get_job(jid_1)
        assert fetched is not None and fetched.status == "applied"
        tracker.export_csv(csv_out)
        assert csv_out.is_file() and "Acme" in csv_out.read_text(encoding="utf-8")

    # 4. Example config parses cleanly
    example_cfg = load_config(EXAMPLE_PROFILE_PATH)
    assert isinstance(example_cfg, AppConfig) and example_cfg.search.keywords

    print("selftest OK (adapters, scoring, tracker, config)")


def _cmd_desktop(args: argparse.Namespace) -> int:
    run_desktop_app(
        host=args.host,
        port=args.port,
        config_path=args.config,
        db_path=args.db,
        cdp_url=args.cdp,
    )
    return 0


def _cmd_studio(args: argparse.Namespace) -> int:
    run_studio(
        host=args.host,
        port=args.port,
        config_path=args.config,
        db_path=args.db,
        cdp_url=args.cdp,
    )
    return 0


def _cmd_chrome(args: argparse.Namespace) -> int:
    launch_windows_chrome(port=args.port, profile_name=args.profile)
    return 0


def _cmd_brave(args: argparse.Namespace) -> int:
    launch_windows_brave(port=args.port, profile_name=args.profile)
    return 0


def _cmd_login(args: argparse.Namespace) -> int:
    interactive_login(args.platform, custom_url=args.url)
    return 0


def _cmd_search(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    tracker = JobTracker(args.db)
    platforms = [p.strip().lower() for p in args.platforms.split(",") if p.strip()] if args.platforms else None
    summary = run_search(
        cfg,
        tracker,
        platforms=platforms,
        headed=args.headed,
        cdp_url=args.cdp,
        posted_within_minutes=args.within_minutes,
        early_applicant_only=True if args.early_only else None,
    )
    print(
        f"\nSearch complete: {summary['found']} found, "
        f"{summary['accepted']} matched filters, {summary['new']} new saved, "
        f"{summary['errors']} errors."
    )
    return 0


def _cmd_list(args: argparse.Namespace) -> int:
    tracker = JobTracker(args.db)
    jobs = tracker.list_jobs(status=args.status, platform=args.platform, limit=args.limit)
    if not jobs:
        print("No jobs match the given filters.")
        return 0
    print(f"{'ID':>4}  {'PLAT':<9} {'STATUS':<11} {'SCR':>3}  {'TITLE':<32} {'COMPANY':<20} URL")
    print("-" * 115)
    for j in jobs:
        title = (j.title[:30] + "..") if len(j.title) > 32 else j.title
        comp = (j.company[:18] + "..") if len(j.company) > 20 else j.company
        print(f"{j.id:>4}  {j.platform:<9} {j.status:<11} {j.score:>3}  {title:<32} {comp:<20} {j.url}")
    return 0


def _cmd_apply(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    tracker = JobTracker(args.db)
    counts = run_apply(cfg, tracker, platform=args.platform, job_id=args.id, limit=args.limit, cdp_url=args.cdp)
    print(
        f"\nApply session done: {counts['applied']} applied, "
        f"{counts['skipped']} skipped, {counts['failed']} failed."
    )
    return 0


def _cmd_mark(args: argparse.Namespace) -> int:
    tracker = JobTracker(args.db)
    tracker.update_status(args.id, args.status, notes=args.notes)
    print(f"Updated job #{args.id} -> {args.status}")
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    tracker = JobTracker(args.db)
    stats = tracker.stats()
    print("Tracker summary:")
    for key in (*VALID_STATUSES, "total"):
        print(f"  {key:<12}: {stats.get(key, 0)}")
    print("\nSaved login sessions:")
    for plat in sorted(ADAPTERS):
        state = "connected" if has_session(plat) else "not logged in"
        print(f"  {plat:<12}: {state}")
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    tracker = JobTracker(args.db)
    out = tracker.export_csv(args.output)
    print(f"Exported jobs to {out}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="job_auto.py",
        description="Semi-automated job search & application pre-fill tool (Playwright).",
    )
    parser.add_argument("--selftest", action="store_true", help="Run offline self-check and exit.")
    parser.add_argument("--config", default=str(DEFAULT_PROFILE_PATH), help="Path to profile.json")
    parser.add_argument("--db", default=None, help="Path to SQLite tracker DB (default: data/jobs.db)")
    parser.add_argument(
        "--cdp",
        default=None,
        help="Connect to an existing Chromium/Brave browser via CDP URL (e.g. http://localhost:9222 or env CDP_URL)",
    )

    sub = parser.add_subparsers(dest="command")

    p_desktop = sub.add_parser("desktop", help="Launch Job-Auto Studio as a standalone desktop app window.")
    p_desktop.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    p_desktop.add_argument("--port", type=int, default=8765, help="Port (default: 8765)")
    p_desktop.set_defaults(func=_cmd_desktop)

    p_studio = sub.add_parser("studio", help="Start the local Job-Auto Studio web UI.")
    p_studio.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    p_studio.add_argument("--port", type=int, default=8765, help="Port (default: 8765)")
    p_studio.set_defaults(func=_cmd_studio)

    p_chrome = sub.add_parser("chrome", help="Launch Windows Google Chrome from WSL with CDP enabled.")
    p_chrome.add_argument("--port", type=int, default=9222, help="CDP port (default: 9222)")
    p_chrome.add_argument("--profile", default="chrome-job-auto", help="Profile folder name under C:\\Users\\<you>\\")
    p_chrome.set_defaults(func=_cmd_chrome)

    p_brave = sub.add_parser("brave", help="Launch Windows Brave from WSL with CDP enabled.")
    p_brave.add_argument("--port", type=int, default=9222, help="CDP port (default: 9222)")
    p_brave.add_argument("--profile", default="brave-job-auto", help="Profile folder name under C:\\Users\\<you>\\")
    p_brave.set_defaults(func=_cmd_brave)

    p_login = sub.add_parser("login", help="Log in manually to a platform and save session.")
    p_login.add_argument("platform", choices=sorted(ADAPTERS), help="Target job platform")
    p_login.add_argument("--url", default=None, help="Optional custom login URL")
    p_login.set_defaults(func=_cmd_login)

    p_search = sub.add_parser("search", help="Search platforms and save matching jobs.")
    p_search.add_argument("--platforms", default=None, help="Comma-separated platforms (default: from profile.json)")
    p_search.add_argument("--headed", action="store_true", help="Show browser window during search")
    p_search.add_argument("--within-minutes", type=int, default=None, help="Only jobs posted within N minutes (e.g. 60, 180, 1440)")
    p_search.add_argument("--early-only", action="store_true", help="LinkedIn only: under 10 applicants (f_EA=true)")
    p_search.set_defaults(func=_cmd_search)

    p_list = sub.add_parser("list", help="List tracked jobs.")
    p_list.add_argument("--status", choices=VALID_STATUSES, default=None)
    p_list.add_argument("--platform", choices=sorted(ADAPTERS), default=None)
    p_list.add_argument("--limit", type=int, default=30)
    p_list.set_defaults(func=_cmd_list)

    p_apply = sub.add_parser("apply", help="Open queued jobs, pre-fill forms, and pause for manual review.")
    p_apply.add_argument("--platform", choices=sorted(ADAPTERS), default=None)
    p_apply.add_argument("--id", type=int, default=None, help="Apply to a single job ID")
    p_apply.add_argument("--limit", type=int, default=10, help="Max jobs in this session")
    p_apply.set_defaults(func=_cmd_apply)

    p_mark = sub.add_parser("mark", help="Manually update a job's status.")
    p_mark.add_argument("id", type=int, help="Job ID")
    p_mark.add_argument("status", choices=VALID_STATUSES)
    p_mark.add_argument("--notes", default=None)
    p_mark.set_defaults(func=_cmd_mark)

    p_status = sub.add_parser("status", help="Show tracker counts and saved session status.")
    p_status.set_defaults(func=_cmd_status)

    p_export = sub.add_parser("export", help="Export tracked jobs to CSV.")
    p_export.add_argument("output", nargs="?", default=str(DATA_DIR / "jobs.csv"))
    p_export.set_defaults(func=_cmd_export)

    return parser


def main(argv: list[str] | None = None) -> int:
    raw_argv = sys.argv[1:] if argv is None else argv
    # When double-clicked as a packaged Windows .exe (no CLI args), open Desktop App directly
    if IS_FROZEN and not raw_argv:
        run_desktop_app()
        return 0
    parser = build_parser()
    args = parser.parse_args(raw_argv)
    if args.selftest:
        run_selftest()
        return 0
    if not hasattr(args, "func"):
        parser.print_help()
        return 1
    try:
        return int(args.func(args))
    except FileNotFoundError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
