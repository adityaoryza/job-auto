"""Search and semi-automated application runners with tracing and manual review."""
from __future__ import annotations

import datetime
import os
from pathlib import Path

from .browser import open_context, plan_task_window, resolve_cdp_url, task_pages
from .config import EVIDENCE_DIR, AppConfig
from .platforms import get_adapter
from .scoring import evaluate_job, extract_salary, extract_work_mode
from .session import auth_path
from .tracker import JobTracker, TrackedJob


def _today_evidence_dir(tag: str) -> Path:
    out = EVIDENCE_DIR / f"{datetime.date.today().isoformat()}-{tag}"
    out.mkdir(parents=True, exist_ok=True)
    return out


def run_search(
    config: AppConfig,
    tracker: JobTracker,
    *,
    platforms: list[str] | None = None,
    headed: bool = False,
    cdp_url: str | None = None,
    posted_within_minutes: int | None = None,
    early_applicant_only: bool | None = None,
) -> dict[str, int]:
    """Search configured platforms, score listings, and store new matches in SQLite."""
    from playwright.sync_api import sync_playwright

    target_platforms = platforms or config.search.platforms
    keywords = config.search.keywords or ["Software Engineer"]
    locations = config.search.locations or [""]
    evidence_dir = _today_evidence_dir("search")

    summary = {"found": 0, "accepted": 0, "new": 0, "errors": 0}
    show_browser = headed or bool(os.environ.get("HEADED"))
    active_cdp = resolve_cdp_url(cdp_url)

    with sync_playwright() as p:
        for plat in target_platforms:
            adapter = get_adapter(plat)
            session_file = auth_path(plat)
            storage = str(session_file) if (not active_cdp and session_file.is_file()) else None
            with open_context(
                p,
                headless=not show_browser,
                slow_mo=300 if show_browser else 0,
                storage_state=storage,
                cdp_url=active_cdp,
            ) as (ctx, is_cdp), task_pages(
                ctx, plan_task_window(headed=show_browser, spawned=False, external_cdp=is_cdp)
            ) as tp:
                if not is_cdp:
                    ctx.tracing.start(screenshots=True, snapshots=True)
                page = tp.new_page()
                if not is_cdp and not session_file.is_file():
                    print(f"[{plat}] No saved session found. Searching public pages (run 'login {plat}' for better results).")
                elif is_cdp:
                    print(f"[{plat}] Connected to external browser via CDP ({active_cdp}).")

                for kw in keywords:
                    for loc in locations:
                        if not is_cdp:
                            ctx.tracing.start_chunk()
                        label = f"{plat} | '{kw}' @ '{loc or 'any'}'"
                        within = posted_within_minutes if posted_within_minutes is not None else config.search.posted_within_minutes
                        early = early_applicant_only if early_applicant_only is not None else config.search.early_applicant_only
                        try:
                            listings = adapter.search(
                                page,
                                kw,
                                loc,
                                max_results=config.search.max_results_per_query,
                                remote_only=config.search.remote_only,
                                easy_apply_only=config.search.easy_apply_only,
                                posted_within_minutes=within,
                                early_applicant_only=early,
                            )
                            if not is_cdp:
                                ctx.tracing.stop_chunk()
                            summary["found"] += len(listings)
                            new_count = 0
                            acc_count = 0
                            for item in listings:
                                match = evaluate_job(
                                    item.title,
                                    item.company,
                                    item.location,
                                    item.snippet,
                                    config.filters,
                                    remote_only=config.search.remote_only,
                                )
                                if not match.accepted:
                                    continue
                                acc_count += 1
                                is_new, _ = tracker.upsert_job(
                                    platform=item.platform,
                                    external_id=item.external_id,
                                    title=item.title,
                                    company=item.company,
                                    location=item.location,
                                    url=item.url,
                                    easy_apply=item.easy_apply,
                                    score=match.score,
                                    match_reason=match.reason,
                                    salary=extract_salary(item.snippet),
                                    work_mode=extract_work_mode(item.location, item.snippet),
                                )
                                if is_new:
                                    new_count += 1
                            summary["accepted"] += acc_count
                            summary["new"] += new_count
                            print(f"[OK] {label}: {len(listings)} found, {acc_count} matched, {new_count} new")
                        except Exception as exc:
                            summary["errors"] += 1
                            first_line = str(exc).splitlines()[0]
                            print(f"[WARN] {label}: {first_line}")
                            slug = f"{plat}-{summary['errors']:02d}"
                            try:
                                page.screenshot(path=str(evidence_dir / f"fail-{slug}.png"), timeout=10000)
                            except Exception:
                                pass
                            if not is_cdp:
                                ctx.tracing.stop_chunk(path=str(evidence_dir / f"trace-{slug}.zip"))
                            tp.close_page(page)
                            page = tp.new_page()

    return summary


def run_apply(
    config: AppConfig,
    tracker: JobTracker,
    *,
    platform: str | None = None,
    job_id: int | None = None,
    limit: int = 10,
    cdp_url: str | None = None,
) -> dict[str, int]:
    """Open jobs in a visible browser, pre-fill fields, and pause for manual review & submit."""
    from playwright.sync_api import sync_playwright

    jobs: list[TrackedJob] = []
    if job_id is not None:
        job = tracker.get_job(job_id)
        if not job:
            raise ValueError(f"Job ID {job_id} not found in tracker.")
        jobs = [job]
    else:
        shortlisted = tracker.list_jobs(status="shortlisted", platform=platform, limit=limit)
        remaining = max(0, limit - len(shortlisted))
        new_jobs = tracker.list_jobs(status="new", platform=platform, limit=remaining) if remaining else []
        jobs = shortlisted + new_jobs

    if not jobs:
        print("No queued jobs found (status 'shortlisted' or 'new'). Run 'search' first.")
        return {"applied": 0, "skipped": 0, "failed": 0}

    evidence_dir = _today_evidence_dir("apply")
    counts = {"applied": 0, "skipped": 0, "failed": 0}
    active_cdp = resolve_cdp_url(cdp_url)

    by_platform: dict[str, list[TrackedJob]] = {}
    for j in jobs:
        by_platform.setdefault(j.platform, []).append(j)

    stop_all = False
    with sync_playwright() as p:
        for plat, plat_jobs in by_platform.items():
            if stop_all:
                break
            adapter = get_adapter(plat)
            session_file = auth_path(plat)
            storage = str(session_file) if (not active_cdp and session_file.is_file()) else None
            with open_context(
                p,
                headless=False,
                slow_mo=250,
                storage_state=storage,
                cdp_url=active_cdp,
            ) as (ctx, is_cdp):
                page = ctx.new_page()

                for job in plat_jobs:
                    print("\n" + "=" * 72)
                    print(f"Job #{job.id} [{job.platform}] (score={job.score})")
                    print(f"  Title   : {job.title}")
                    print(f"  Company : {job.company}")
                    print(f"  Location: {job.location}")
                    print(f"  URL     : {job.url}")
                    print("=" * 72)

                    try:
                        report = adapter.prepare_application(page, job.url, config)
                    except Exception as exc:
                        print(f"[ERROR] Failed to prepare application: {exc}")
                        counts["failed"] += 1
                        tracker.update_status(job.id, "failed", notes=str(exc)[:200])
                        continue

                    if report.blocker:
                        print(f"[PAUSED] Blocker detected: {report.blocker}")
                        print("Complete login/verification manually in the browser window if you wish.")
                    if report.filled_fields:
                        print("Pre-filled fields:", ", ".join(report.filled_fields))
                    else:
                        print("Pre-filled fields: none (form may already be filled from your profile or use custom widgets)")
                    for note in report.notes:
                        print("Note:", note)

                    while True:
                        choice = input(
                            "Review & click Submit manually in the browser. "
                            "Mark as [a]pplied / [s]kipped / [f]ailed / [k]eep new / [q]uit: "
                        ).strip().lower()
                        if choice in ("a", "s", "f", "k", "q"):
                            break
                        print("Please enter a, s, f, k, or q.")

                    if choice == "q":
                        stop_all = True
                        break
                    if choice == "a":
                        counts["applied"] += 1
                        try:
                            page.screenshot(path=str(evidence_dir / f"applied-{job.id}.png"), timeout=10000)
                        except Exception:
                            pass
                        tracker.update_status(job.id, "applied", notes="Manually reviewed and submitted")
                        print(f"Marked job #{job.id} as applied.")
                    elif choice == "s":
                        counts["skipped"] += 1
                        tracker.update_status(job.id, "skipped")
                        print(f"Marked job #{job.id} as skipped.")
                    elif choice == "f":
                        counts["failed"] += 1
                        tracker.update_status(job.id, "failed", notes="Marked failed during review")
                        print(f"Marked job #{job.id} as failed.")
                    else:
                        print(f"Left job #{job.id} as '{job.status}'.")

                if is_cdp:
                    page.close(run_before_unload=False)

    return counts
