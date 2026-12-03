"""Local web Studio UI server for job-auto (stdlib ThreadingHTTPServer, zero extra deps)."""
from __future__ import annotations

import base64
import datetime
import html
import io
import json
import logging
from logging.handlers import RotatingFileHandler
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import nullcontext
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from . import APP_VERSION
from .ai_helper import analyze_skill_gap, generate_application_text
from .backup import export_workspace_zip, import_workspace_zip
from .cloud_sync import (
    CloudSyncBusy,
    build_google_auth_url,
    cloud_snapshot_filename,
    ensure_valid_access_token,
    exchange_code_for_tokens,
    fetch_google_userinfo,
    find_cloud_snapshots,
    generate_pkce_pair,
    job_sync_key,
    load_cloud_auth,
    load_mobile_requests,
    load_prefs,
    profile_sync_lock,
    record_deletions,
    reachout_key,
    resolve_oauth_credentials,
    save_cloud_auth,
    save_mobile_requests,
    set_prefs,
    stamp_profile_changes,
    sync_with_google_drive,
)
from .browser import (
    DEFAULT_CDP_URL,
    MAX_BACKGROUND_TABS,
    browser_for_cdp,
    check_environment_requirements,
    detect_active_browser,
    ensure_task_cdp,
    is_cdp_alive,
    launch_windows_browser,
    open_context,
    open_task_browser,
    plan_task_window,
    profile_browser_spec,
    resolve_cdp_url,
    set_browser_window_state,
    stop_headless_cdp,
    task_pages,
)
from .company_review import (
    analyze_internal_company_signals,
    company_review_is_fresh,
    compute_company_verdict,
    fetch_company_reviews,
    normalize_company_key,
)
from .config import BUNDLE_DIR, DATA_DIR, DEFAULT_DB_PATH, DEFAULT_PROFILE_PATH, EXAMPLE_PROFILE_PATH, EVIDENCE_DIR, ROOT_DIR, ensure_default_profile, load_config
from .cv_parser import build_profile_from_cv_text, extract_pdf_text
from .notifications import notify_new_jobs_telegram, notify_status_updates_telegram, send_telegram_message
from .platforms import ADAPTERS, get_adapter
from .platforms.base import prefill_common_fields, scan_jd_highlights
from .platforms.intel import extract_deep_intel, fetch_job_intel
from .scoring import compute_preference_bonus, evaluate_job, evaluate_salary_target, extract_salary, extract_work_mode
from .session import auth_path
from .sync_status import (
    SYNCABLE_PORTALS,
    scrape_gmail_hr_updates,
    scrape_linkedin_hiring_posts,
    scrape_linkedin_inbox,
    scrape_portal_applications,
)
from .tracker import VALID_STATUSES, JobTracker, normalize_url, role_company_fingerprint
from .updater import check_for_update, install_update

UI_HTML_PATH = BUNDLE_DIR / "jobauto" / "studio_ui.html"
if not UI_HTML_PATH.is_file():
    UI_HTML_PATH = Path(__file__).resolve().parent / "studio_ui.html"

UI_CSS_PATH = BUNDLE_DIR / "jobauto" / "studio.css"
if not UI_CSS_PATH.is_file():
    UI_CSS_PATH = Path(__file__).resolve().parent / "studio.css"


def _build_file_logger() -> tuple[logging.Logger, Path]:
    log_path = DATA_DIR / "studio.log"
    logger = logging.getLogger("jobauto.studio")
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            handler = RotatingFileHandler(
                log_path,
                maxBytes=2 * 1024 * 1024,
                backupCount=3,
                encoding="utf-8",
            )
            handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", "%Y-%m-%d %H:%M:%S"))
            logger.addHandler(handler)
            logger.propagate = False
        except Exception:
            pass
    return logger, log_path


_STUDIO_FILE_LOGGER, STUDIO_LOG_PATH = _build_file_logger()


def _parse_intel_json(raw: str) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


# Max jobs (and companies) one Enrich run handles; scheduled runs work through the rest over time.
ENRICH_BATCH_MAX = 25

_CLOUD_MUTATING_PATHS = frozenset(
    {
        "/api/profile",
        "/api/profile/filters",
        "/api/profile/qa",
        "/api/profile/create",
        "/api/profile/delete",
        "/api/profile/quick",
        "/api/jobs/intel",
        "/api/jobs/mark",
        "/api/jobs/bulk-mark",
        "/api/jobs/detail",
        "/api/company/block",
        "/api/company/unblock",
        "/api/reachouts/import",
        "/api/company/check",
        "/api/autowatch",
        "/api/sync/schedule",
        "/api/enrich/schedule",
        "/api/tracker/events/seen",
        "/api/resumes/upload",
        "/api/resumes/parse",
        "/api/resumes/delete-rule",
        "/api/backup/import",
        "/api/prefs",
        "/api/reset-db",
    }
)


def _run_initial_cloud_sync(state: "StudioState", profile_id: str | None = None) -> None:
    try:
        pid = profile_id or state.active_profile_id()
        res = sync_with_google_drive(ROOT_DIR, state.cloud_auth_path(pid), profile_id=pid)
        state.log(
            "ok",
            f"Google Drive Sync awal ({pid}) selesai: {res['total_jobs']} job · {res['size_kb']} KB "
            f"(+{res['pulled_new_jobs']} baru, {res['merged_jobs']} merge, +{res['restored_resumes']} CV).",
        )
        state.process_mobile_remote_requests(pid)
    except Exception as exc:
        state.log("warn", f"Google Drive Sync awal gagal: {str(exc).splitlines()[0]}")


class StudioState:
    def __init__(self, config_path: Path | str, db_path: Path | str | None, cdp_url: str | None) -> None:
        self.config_path = Path(config_path)
        self.db_path = db_path
        self.cdp_url = cdp_url
        self.lock = threading.Lock()
        self.logs: list[dict[str, str]] = []
        self.busy: bool = False
        self.current_task: str = ""
        self.progress: dict[str, int] | None = None
        self.stop_event = threading.Event()
        self.active_apply: dict[str, Any] | None = None
        self.auto_watch_minutes: int = 0
        self.auto_watch_platforms: list[str] = ["linkedin", "jobstreet", "glints"]
        self.next_watch_ts: float = 0.0
        self.auto_sync_minutes: int = 0
        self.auto_sync_portals: list[str] = list(SYNCABLE_PORTALS)
        self.auto_sync_gmail: bool = True
        self.auto_sync_linkedin_inbox: bool = True
        self.next_sync_ts: float = 0.0
        self.auto_enrich_minutes: int = 0
        self.next_enrich_ts: float = 0.0
        self.alert_seq: int = 0
        self.last_alert: dict[str, Any] | None = None
        self.sync_alert_seq: int = 0
        self.last_sync_alert: dict[str, Any] | None = None
        self.last_sync_summary: dict[str, Any] | None = None
        self.sync_progress: dict[str, Any] | None = None
        self.auto_sync_after_watch: bool = True
        self.headed_mode: bool = False  # Default False = silent background headless; toggle ON for Developer headed view
        self.last_client_ping: float = 0.0
        self._cv_text_cache: dict[tuple[str, float], str] = {}
        self.cloud_oauth_pending: dict[str, dict[str, str]] = {}
        self._cloud_sync_lock = threading.Lock()
        self._cloud_sync_timer: threading.Timer | None = None
        self._cloud_sync_running: bool = False
        self._cloud_sync_pending: set[str] = set()  # profile ids queued while a sync runs
        self._load_autowatch_from_config()

    def cloud_auth_path(self, profile_id: str | None = None) -> Path:
        pid = (profile_id or self.active_profile_id() or "default").strip().lower()
        if pid == "default":
            return DATA_DIR / "cloud_auth.json"
        return DATA_DIR / f"{pid}_cloud_auth.json"

    def schedule_cloud_auto_sync(self, reason: str = "", delay_sec: float = 8.0) -> bool:
        """Debounced Notion/Docs-style cloud auto-sync scoped to the active profile."""
        pid = self.active_profile_id()
        auth_p = self.cloud_auth_path(pid)
        auth = load_cloud_auth(auth_p)
        if not auth.get("auto_sync") or not (auth.get("refresh_token") or auth.get("access_token")):
            return False

        def _fire() -> None:
            with self._cloud_sync_lock:
                self._cloud_sync_timer = None
            self.trigger_cloud_auto_sync_if_enabled(reason=reason, profile_id=pid)

        with self._cloud_sync_lock:
            if self._cloud_sync_timer is not None:
                try:
                    self._cloud_sync_timer.cancel()
                except Exception:
                    pass
            t = threading.Timer(max(0.5, float(delay_sec)), _fire)
            t.daemon = True
            self._cloud_sync_timer = t
            t.start()
        return True

    def trigger_cloud_auto_sync_if_enabled(self, reason: str = "", profile_id: str | None = None) -> None:
        pid = (profile_id or self.active_profile_id() or "default").strip().lower()
        auth_p = self.cloud_auth_path(pid)
        auth = load_cloud_auth(auth_p)
        if not auth.get("auto_sync") or not (auth.get("refresh_token") or auth.get("access_token")):
            return

        with self._cloud_sync_lock:
            if self._cloud_sync_running:
                self._cloud_sync_pending.add(pid)
                return
            self._cloud_sync_running = True

        def _bg() -> None:
            cur_reason = reason
            cur_pid = pid
            while True:
                try:
                    res = sync_with_google_drive(ROOT_DIR, self.cloud_auth_path(cur_pid), profile_id=cur_pid)
                    tag = f" ({cur_reason})" if cur_reason else ""
                    self.log(
                        "ok",
                        f"Google Drive Auto-Sync{tag} [{cur_pid}] selesai: {res['total_jobs']} job · {res['size_kb']} KB "
                        f"(+{res['pulled_new_jobs']} baru, {res['merged_jobs']} merge).",
                    )
                    if cur_pid == self.active_profile_id():
                        if res.get("changed_local"):
                            self._apply_synced_intervals()
                        self.process_mobile_remote_requests(cur_pid)
                except Exception as exc:
                    self.log("warn", f"Google Drive Auto-Sync dilewati: {str(exc).splitlines()[0]}")
                with self._cloud_sync_lock:
                    if self._cloud_sync_pending:
                        cur_pid = self._cloud_sync_pending.pop()
                        cur_reason = "follow-up"
                        continue
                    self._cloud_sync_running = False
                    break

        threading.Thread(target=_bg, daemon=True).start()

    def _apply_synced_intervals(self) -> None:
        """Adopt auto-watch / auto-sync intervals that a cloud merge changed in the profile (0 = off)."""
        try:
            raw = json.loads(self.config_path.read_text(encoding="utf-8"))
            aw = max(0, int((raw.get("auto_watch") or {}).get("interval_minutes") or 0))
            asy = max(0, int((raw.get("auto_sync_status") or {}).get("interval_minutes") or 0))
            aen = max(0, int((raw.get("auto_enrich") or {}).get("interval_minutes") or 0))
        except Exception:
            return
        with self.lock:
            if aw != self.auto_watch_minutes:
                self.auto_watch_minutes = aw
                self.next_watch_ts = time.time() + aw * 60 if aw else 0.0
            if asy != self.auto_sync_minutes:
                self.auto_sync_minutes = asy
                self.next_sync_ts = time.time() + asy * 60 if asy else 0.0
            if aen != self.auto_enrich_minutes:
                self.auto_enrich_minutes = aen
                self.next_enrich_ts = time.time() + aen * 60 if aen else 0.0

    def process_mobile_remote_requests(self, profile_id: str | None = None) -> bool:
        """Execute pending Mobile Companion remote commands (Sync / Search / Fetch Intel) when Desktop is idle."""
        pid = (profile_id or self.active_profile_id() or "default").strip().lower()
        req = load_mobile_requests(ROOT_DIR, pid)
        if not req:
            return False
        want_sync = bool(req.get("request_sync"))
        want_search = bool(req.get("request_search"))
        intel_urls = [str(u).strip() for u in (req.get("intel_urls") or []) if str(u).strip()]
        company_names = [str(c).strip() for c in (req.get("company_names") or []) if str(c).strip()]
        if not want_sync and not want_search and not intel_urls and not company_names:
            return False

        with self.lock:
            if self.busy:
                return False

        now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
        if want_sync:
            req["request_sync"] = False
            req["last_fulfilled_at"] = now_iso
            req["last_fulfilled_summary"] = "Remote Portal & Gmail Sync dijalankan di Desktop"
            save_mobile_requests(ROOT_DIR, pid, req)
            self.log("info", "📱 Perintah Mobile Companion: menjalankan Sync Portal & Gmail...")
            ok, msg = self.start_sync_status(
                list(SYNCABLE_PORTALS),
                include_gmail=True,
                include_linkedin_inbox=True,
                import_missing=True,
                headed=False,
            )
            if not ok:
                self.log("warn", f"Mobile remote sync ditunda: {msg}")
            return ok

        if want_search:
            kw = str(req.get("search_query") or "").strip()
            req["request_search"] = False
            req["search_query"] = ""
            req["last_fulfilled_at"] = now_iso
            req["last_fulfilled_summary"] = f"Remote Search Jobs{f' ({kw})' if kw else ''} dijalankan di Desktop"
            save_mobile_requests(ROOT_DIR, pid, req)
            plats = list(self.auto_watch_platforms) or ["linkedin", "jobstreet", "glints"]
            self.log("info", f"📱 Perintah Mobile Companion: menjalankan Search Jobs ({', '.join(plats)})...")
            ok, msg = self.start_search(plats, then_sync=False, headed=False)
            if not ok:
                self.log("warn", f"Mobile remote search ditunda: {msg}")
            return ok

        if intel_urls:
            tr = self.tracker()
            norm_targets = {normalize_url(u) for u in intel_urls}
            matched_ids = [
                int(j.id)
                for j in tr.list_jobs(limit=5000)
                if normalize_url(j.url) in norm_targets
            ]
            req["intel_urls"] = []
            req["last_fulfilled_at"] = now_iso
            req["last_fulfilled_summary"] = f"Remote Enrich ({len(matched_ids)} job) dijalankan di Desktop"
            save_mobile_requests(ROOT_DIR, pid, req)
            if matched_ids:
                self.log("info", f"📱 Perintah Mobile Companion: Fetch Intel untuk {len(matched_ids)} lowongan...")
                ok, msg, _ = self.start_batch_intel(job_ids=matched_ids, with_company=True)
                if not ok:
                    self.log("warn", f"Mobile remote Fetch Intel ditunda: {msg}")
                return ok
            self.schedule_cloud_auto_sync("mobile-intel-clear", delay_sec=2.0)
            return True

        if company_names:
            target_co = company_names[0]
            remaining_co = company_names[1:]
            req["company_names"] = remaining_co
            req["last_fulfilled_at"] = now_iso
            req["last_fulfilled_summary"] = f"Remote Check Company ({target_co}) dijalankan di Desktop"
            save_mobile_requests(ROOT_DIR, pid, req)
            self.log("info", f"Remote Mobile Companion: memeriksa review perusahaan {target_co}...")

            def _bg_co() -> None:
                try:
                    self.run_company_check(target_co, external=True)
                    self.schedule_cloud_auto_sync("mobile-company-check", delay_sec=2.0)
                except Exception as exc:
                    self.log("warn", f"Remote Check Company gagal ({target_co}): {exc}")

            threading.Thread(target=_bg_co, daemon=True).start()
            return True
        return False

    def run_company_check(
        self,
        company: str,
        *,
        job_id: int | None = None,
        external: bool = True,
        force: bool = False,
    ) -> dict[str, Any]:
        """Run Layer 1 (instant JD/history) + optional Layer 2 (public reviews via Chrome CDP) & cache in SQLite.

        External results are cached per company for COMPANY_REVIEW_TTL_DAYS; repeats within the TTL
        reuse the cached sources/profile (offline) unless force=True.
        """
        tr = self.tracker()
        job_obj = tr.get_job(int(job_id)) if job_id else None
        comp_name = (company or (job_obj.company if job_obj else "") or "").strip()
        if not comp_name:
            return {"ok": False, "error": "Company name is required"}
        ckey = normalize_company_key(comp_name)
        all_jobs = tr.list_jobs(limit=2000)
        hist = [
            {
                "title": j.title,
                "salary": j.salary,
                "status": j.status,
                "portal_stage": j.portal_stage,
                "applied_at": j.applied_at,
                "updated_at": j.updated_at,
            }
            for j in all_jobs
            if normalize_company_key(j.company) == ckey
        ]
        job_d = (
            {
                "description": job_obj.description,
                "salary": job_obj.salary,
                "work_mode": job_obj.work_mode,
                "intel_json": job_obj.intel_json,
            }
            if job_obj
            else None
        )
        cached = tr.get_company_review(ckey)
        if external and not force and company_review_is_fresh(cached):
            external = False

        if not external:
            greens, reds, delta = analyze_internal_company_signals(comp_name, job_dict=job_d, company_history_jobs=hist)
            base_sources = list((cached or {}).get("sources") or [])
            sal_est = (cached or {}).get("salary_estimate")
            if not sal_est:
                for h in hist:
                    if str(h.get("salary") or "").strip():
                        sal_est = {"range": str(h["salary"]).strip(), "source": f"Other listing ({str(h.get('title') or 'same company')[:36]})", "url": ""}
                        break
            res = compute_company_verdict(
                comp_name,
                sources=base_sources,
                green_flags=greens,
                red_flags=reds,
                internal_delta=delta,
                salary_estimate=sal_est,
            )
            if cached and cached.get("checked_at"):
                res["checked_at"] = cached["checked_at"]
            if cached and cached.get("profile"):
                res["profile"] = cached["profile"]
            res["cached"] = bool(cached and cached.get("has_external"))
            return {"ok": True, "review": res}

        hp_pid = self.active_profile_id()
        hp_browser = self.task_browser_name()
        cdp, started_headless = ensure_task_cdp(
            self.cdp_url,
            browser=hp_browser,
            headed=self.headed_mode,
            profile_id=hp_pid,
        )
        if not cdp:
            greens, reds, delta = analyze_internal_company_signals(comp_name, job_dict=job_d, company_history_jobs=hist)
            res = compute_company_verdict(comp_name, sources=[], green_flags=greens, red_flags=reds, internal_delta=delta)
            tr.save_company_review(ckey, res["company"], res)
            return {"ok": True, "review": res, "note": "Browser CDP offline — internal JD & history signals only."}

        company_url = ""
        if job_obj and job_obj.intel_json:
            company_url = str(_parse_intel_json(job_obj.intel_json).get("company_url") or "")
        try:
            with open_task_browser(cdp, headed=self.headed_mode, spawned=started_headless) as tp:
                res = fetch_company_reviews(
                    tp.new_page(), comp_name, job_dict=job_d, company_history_jobs=hist, company_url=company_url
                )
        finally:
            if started_headless:
                stop_headless_cdp(hp_browser, profile_id=hp_pid)

        tr.save_company_review(ckey, res["company"], res)
        self.log("ok", f"Company check ({res['company']}): {res['verdict'].upper()} · score {res['score']}/100 ({len(res['sources'])} source)")
        return {"ok": True, "review": res}

    def _load_autowatch_from_config(self) -> None:
        if not self.config_path.is_file():
            return
        try:
            raw = json.loads(self.config_path.read_text(encoding="utf-8"))
            aw = raw.get("auto_watch") if isinstance(raw, dict) else None
            if isinstance(aw, dict):
                mins = max(0, int(aw.get("interval_minutes") or 0))
                plats = [str(p).lower() for p in (aw.get("platforms") or []) if str(p).lower() in ADAPTERS]
                if plats:
                    self.auto_watch_platforms = plats
                if mins > 0:
                    self.auto_watch_minutes = mins
                    self.next_watch_ts = time.time() + mins * 60
            asy = raw.get("auto_sync_status") if isinstance(raw, dict) else None
            if isinstance(asy, dict):
                s_mins = max(0, int(asy.get("interval_minutes") or 0))
                s_plats = [str(p).lower() for p in (asy.get("portals") or []) if str(p).lower() in SYNCABLE_PORTALS]
                if s_plats:
                    self.auto_sync_portals = s_plats
                self.auto_sync_gmail = bool(asy.get("include_gmail", True))
                self.auto_sync_linkedin_inbox = bool(asy.get("include_linkedin_inbox", True))
                if s_mins > 0:
                    self.auto_sync_minutes = s_mins
                    self.next_sync_ts = time.time() + s_mins * 60
            aen = raw.get("auto_enrich") if isinstance(raw, dict) else None
            if isinstance(aen, dict):
                e_mins = max(0, int(aen.get("interval_minutes") or 0))
                if e_mins > 0:
                    self.auto_enrich_minutes = e_mins
                    self.next_enrich_ts = time.time() + e_mins * 60
        except Exception:
            pass

    def _save_autowatch_to_config(self) -> None:
        if not self.config_path.is_file():
            return
        try:
            raw = json.loads(self.config_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                raw["auto_watch"] = {
                    "interval_minutes": self.auto_watch_minutes,
                    "platforms": list(self.auto_watch_platforms),
                }
                raw["auto_sync_status"] = {
                    "interval_minutes": self.auto_sync_minutes,
                    "portals": list(self.auto_sync_portals),
                    "include_gmail": self.auto_sync_gmail,
                    "include_linkedin_inbox": self.auto_sync_linkedin_inbox,
                }
                raw["auto_enrich"] = {"interval_minutes": self.auto_enrich_minutes}
                self.config_path.write_text(json.dumps(raw, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    def _reachouts_path(self) -> Path:
        pid = self.active_profile_id()
        return DATA_DIR / f"{pid}_reachouts.json"

    def load_reachouts(self) -> list[dict[str, Any]]:
        p = self._reachouts_path()
        if not p.is_file():
            return []
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def save_reachouts(self, items: list[dict[str, Any]]) -> None:
        p = self._reachouts_path()
        try:
            # Preserve tracked_job_id / tracked_status across re-syncs
            prev = self.load_reachouts()
            prev_by_id: dict[str, dict[str, Any]] = {}
            prev_by_sender: dict[str, dict[str, Any]] = {}
            for old in prev:
                if old.get("tracked_job_id"):
                    if old.get("id"):
                        prev_by_id[str(old["id"])] = old
                    skey = str(old.get("sender") or "").strip().lower()
                    if skey:
                        prev_by_sender[skey] = old
            # Also cross-check tracker DB for reachout-* external IDs or matching URLs
            db_by_ext: dict[str, tuple[int, str]] = {}
            db_by_url: dict[str, tuple[int, str]] = {}
            try:
                for j in self.tracker().list_jobs(limit=1000):
                    if str(j.external_id or "").startswith("reachout-"):
                        db_by_ext[str(j.external_id)] = (j.id, j.status)
                    if j.url and "/messaging/thread/" in j.url:
                        db_by_url[j.url.rstrip("/")] = (j.id, j.status)
            except Exception:
                pass

            merged: list[dict[str, Any]] = []
            for it in items[:60]:
                rec = dict(it)
                if not rec.get("tracked_job_id"):
                    rid = str(rec.get("id") or "")
                    skey = str(rec.get("sender") or "").strip().lower()
                    hit = prev_by_id.get(rid) or prev_by_sender.get(skey)
                    if hit and hit.get("tracked_job_id"):
                        rec["tracked_job_id"] = hit["tracked_job_id"]
                        rec["tracked_status"] = hit.get("tracked_status") or "shortlisted"
                    else:
                        u_norm = str(rec.get("url") or "").rstrip("/")
                        db_hit = db_by_ext.get(f"reachout-{rid}") or db_by_url.get(u_norm)
                        if db_hit:
                            rec["tracked_job_id"] = db_hit[0]
                            rec["tracked_status"] = db_hit[1]
                merged.append(rec)

            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(merged, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    def get_cv_text(self, cfg: Any, job_title: str = "") -> str:
        rpath = cfg.candidate.resolved_resume_path(job_title)
        if not rpath or not rpath.is_file():
            return ""
        try:
            key = (str(rpath), rpath.stat().st_mtime)
            if key not in self._cv_text_cache:
                self._cv_text_cache[key] = extract_pdf_text(rpath) if rpath.suffix.lower() == ".pdf" else ""
            return self._cv_text_cache[key]
        except Exception:
            return ""

    def configure_autowatch(self, interval_minutes: int, platforms: list[str] | None = None) -> None:
        mins = max(0, int(interval_minutes))
        with self.lock:
            self.auto_watch_minutes = mins
            if platforms:
                self.auto_watch_platforms = [p for p in platforms if p in ADAPTERS]
            self.next_watch_ts = (time.time() + mins * 60) if mins > 0 else 0.0
        self._save_autowatch_to_config()
        if mins > 0:
            self.log("ok", f"Auto-watch aktif setiap {mins} menit ({', '.join(self.auto_watch_platforms)}).")
        else:
            self.log("info", "Auto-watch dimatikan.")

    def configure_auto_sync_status(
        self,
        interval_minutes: int,
        *,
        portals: list[str] | None = None,
        include_gmail: bool | None = None,
        include_linkedin_inbox: bool | None = None,
    ) -> None:
        mins = max(0, min(1440, int(interval_minutes)))
        with self.lock:
            self.auto_sync_minutes = mins
            if portals is not None:
                clean = [p for p in portals if p in SYNCABLE_PORTALS]
                if clean:
                    self.auto_sync_portals = clean
            if include_gmail is not None:
                self.auto_sync_gmail = bool(include_gmail)
            if include_linkedin_inbox is not None:
                self.auto_sync_linkedin_inbox = bool(include_linkedin_inbox)
            self.next_sync_ts = (time.time() + mins * 60) if mins > 0 else 0.0
        self._save_autowatch_to_config()
        if mins > 0:
            self.log("ok", f"Background Auto-Sync Status aktif setiap {mins} menit (background minimized).")
        else:
            self.log("info", "Background Auto-Sync Status dimatikan.")

    # ---------------- Phone alerts: Web Push to the Web Companion (+ Telegram where configured) ----------------

    def _push_keys(self) -> tuple[Any, str] | None:
        try:
            from .webpush import load_or_create_vapid
        except ImportError:  # cryptography missing: Telegram still works
            return None
        return load_or_create_vapid(ROOT_DIR / "data" / "webpush_vapid.pem")

    def publish_push_key(self, profile_id: str | None = None) -> None:
        """Expose this Desktop's VAPID public key to the Web Companion through the synced prefs."""
        keys = self._push_keys()
        if keys:
            set_prefs(ROOT_DIR, profile_id or self.active_profile_id(), {"push_vapid_public": keys[1]})

    def notify_phone(self, title: str, body: str, *, tab: str = "today", tag: str = "", urgent: bool = False) -> None:
        """Web Push to every Web Companion device subscribed for the active profile (background thread)."""
        pid = self.active_profile_id()

        def _send() -> None:
            keys = self._push_keys()
            if not keys:
                return
            from .webpush import send_push

            subs = {k: e.get("v") for k, e in load_prefs(ROOT_DIR, pid).items() if k.startswith("push_sub.") and e.get("v")}
            payload = {"title": title[:120], "body": body[:300], "tag": tag or tab, "url": f"./?tab={tab}"}
            gone: dict[str, None] = {}
            sent = 0
            for key, raw in subs.items():
                try:
                    res = send_push(json.loads(raw), payload, keys[0], keys[1], urgent=urgent)
                except Exception as exc:
                    res = str(exc)
                if res == "ok":
                    sent += 1
                elif res == "gone":
                    gone[key] = None
                else:
                    self.log("warn", f"Push ke HP gagal ({key[9:17]}): {res}")
            if gone:  # expired subscriptions: remove on every device
                set_prefs(ROOT_DIR, pid, gone)
                self.schedule_cloud_auto_sync("push-cleanup", delay_sec=5.0)
            if sent:
                self.log("info", f"Notifikasi HP terkirim ke {sent} perangkat: {title}")

        if any(k.startswith("push_sub.") for k in load_prefs(ROOT_DIR, pid)):
            threading.Thread(target=_send, daemon=True).start()

    def check_interview_reminders(self) -> None:
        """Remind 24h and 1h before each scheduled interview, once per (job, time, window)."""
        pid = self.active_profile_id()
        sent_path = ROOT_DIR / "data" / f"reminders_sent_{pid}.json"
        try:
            sent = set(json.loads(sent_path.read_text(encoding="utf-8")))
        except Exception:
            sent = set()
        now = datetime.datetime.now(datetime.timezone.utc)
        fresh: list[str] = []
        cfg = load_config(self.config_path) if self.config_path.is_file() else None
        for j in self.tracker().list_upcoming_interviews(limit=20):
            try:
                at = datetime.datetime.fromisoformat(str(j.interview_at).replace("Z", "+00:00"))
            except ValueError:
                continue
            if at.tzinfo is None:
                at = at.astimezone()  # naive datetime-local from the UI: the user's local time
            left_h = (at - now).total_seconds() / 3600
            window = "1h" if 0 < left_h <= 1 else "24h" if 1 < left_h <= 24 else ""
            key = f"{j.id}|{j.interview_at}|{window}"
            if not window or key in sent:
                continue
            when = at.astimezone().strftime("%a %d %b %H:%M")
            title = f"Interview {'1 jam lagi' if window == '1h' else 'besok'}: {j.company}"
            body = f"{j.title} · {when}" + (f" · {j.interview_link}" if j.interview_link else "")
            self.notify_phone(title, body, tab="tracker", tag=f"iv-{j.id}", urgent=True)
            if cfg and cfg.telegram.get("enabled"):
                send_telegram_message(
                    str(cfg.telegram.get("bot_token") or ""),
                    str(cfg.telegram.get("chat_id") or ""),
                    f"<b>{html.escape(title)}</b>\n{html.escape(body)}",
                )
            fresh.append(key)
        if fresh:
            sent_path.parent.mkdir(parents=True, exist_ok=True)
            sent_path.write_text(json.dumps(sorted(sent | set(fresh))[-500:]), encoding="utf-8")

    def configure_auto_enrich(self, interval_minutes: int) -> None:
        mins = max(0, min(1440, int(interval_minutes)))
        with self.lock:
            self.auto_enrich_minutes = mins
            self.next_enrich_ts = (time.time() + mins * 60) if mins > 0 else 0.0
        self._save_autowatch_to_config()
        if mins > 0:
            self.log("ok", f"Auto-Enrich (Intel + Company Check) aktif setiap {mins} menit, maks {ENRICH_BATCH_MAX} lowongan per putaran.")
        else:
            self.log("info", "Auto-Enrich dimatikan.")

    def start_autowatch_daemon(self) -> None:
        # Startup bidirectional pull+merge from Google Drive (3s after launch) so multi-device changes appear immediately
        self.schedule_cloud_auto_sync("startup", delay_sec=3.0)

        try:
            self.publish_push_key()
        except Exception as exc:
            self.log("warn", f"Kunci notifikasi HP gagal dibuat: {exc}")

        def _loop() -> None:
            last_remote_poll: dict[str, float] = {}
            last_reminder_check = 0.0
            while True:
                time.sleep(5)
                should_watch = False
                should_sync = False
                plats: list[str] = []
                mins = 0
                s_mins = 0
                s_plats: list[str] = []
                s_gmail = True
                s_li = True
                should_enrich = False
                now_ts = time.time()
                if now_ts - last_reminder_check >= 60:
                    last_reminder_check = now_ts
                    try:
                        self.check_interview_reminders()
                    except Exception as exc:
                        self.log("warn", f"Pengingat interview dilewati: {str(exc).splitlines()[0]}")
                with self.lock:
                    is_busy = self.busy
                    if self.auto_watch_minutes > 0 and not is_busy and now_ts >= self.next_watch_ts:
                        mins = self.auto_watch_minutes
                        plats = list(self.auto_watch_platforms) or ["linkedin"]
                        self.next_watch_ts = now_ts + mins * 60
                        should_watch = True
                    elif self.auto_sync_minutes > 0 and not is_busy and now_ts >= self.next_sync_ts:
                        s_mins = self.auto_sync_minutes
                        s_plats = list(self.auto_sync_portals) or list(SYNCABLE_PORTALS)
                        s_gmail = self.auto_sync_gmail
                        s_li = self.auto_sync_linkedin_inbox
                        self.next_sync_ts = now_ts + s_mins * 60
                        should_sync = True
                    elif self.auto_enrich_minutes > 0 and not is_busy and now_ts >= self.next_enrich_ts:
                        self.next_enrich_ts = now_ts + self.auto_enrich_minutes * 60
                        should_enrich = True
                if should_watch:
                    self.log("info", f"Auto-watch menjalankan scan terjadwal ({mins}m)...")
                    self.start_search(
                        plats,
                        posted_within_minutes=max(60, mins * 2),
                        early_applicant_only=True,
                        then_sync=self.auto_sync_after_watch,
                    )
                elif should_sync:
                    self.log("info", f"Background Auto-Sync menjalankan cek status terjadwal ({s_mins}m)...")
                    self.start_sync_status(
                        s_plats,
                        include_gmail=s_gmail,
                        include_linkedin_inbox=s_li,
                        import_missing=True,
                        headed=False,
                    )
                elif should_enrich:
                    ok_e, msg_e, _ = self.start_batch_intel(scope="all", with_company=True, limit=ENRICH_BATCH_MAX)
                    if ok_e:  # nothing left to enrich is the normal case: stay quiet
                        self.log("info", f"Auto-Enrich terjadwal: {msg_e}")
                elif not is_busy:
                    # Poll every profile that has cloud auth on this device: active every 15s, others every 60s.
                    # Change detection compares the Drive file version with the one we last uploaded/merged
                    # (immune to clock skew); a second same-name file also triggers a merge.
                    active_pid = self.active_profile_id()
                    for pid in self.cloud_poll_profile_ids():
                        auth_p = self.cloud_auth_path(pid)
                        if now_ts - last_remote_poll.get(pid, 0.0) < (15.0 if pid == active_pid else 60.0):
                            continue
                        last_remote_poll[pid] = now_ts
                        try:
                            auth = load_cloud_auth(auth_p)
                            if not auth.get("auto_sync") or not (auth.get("refresh_token") or auth.get("access_token")):
                                continue
                            tok, _ = ensure_valid_access_token(auth_p)
                            files = find_cloud_snapshots(tok, filename=cloud_snapshot_filename(pid))
                            rem_ver = str((files[0] if files else {}).get("version") or "")
                            if len(files) > 1 or (rem_ver and rem_ver != str(auth.get("last_remote_version") or "")):
                                self.trigger_cloud_auto_sync_if_enabled("remote-change", profile_id=pid)
                        except Exception:
                            pass

        threading.Thread(target=_loop, daemon=True).start()

    def tracker(self) -> JobTracker:
        return JobTracker(self.db_path)

    def log(self, level: str, message: str) -> None:
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        with self.lock:
            self.logs.append({"ts": ts, "level": level, "message": message})
            if len(self.logs) > 250:
                self.logs = self.logs[-250:]
        try:
            lvl_u = (level or "info").upper()
            if lvl_u == "ERROR":
                _STUDIO_FILE_LOGGER.error(message)
            elif lvl_u == "WARN":
                _STUDIO_FILE_LOGGER.warning(message)
            else:
                _STUDIO_FILE_LOGGER.info("[%s] %s", lvl_u, message)
        except Exception:
            pass

    def list_profiles(self) -> list[dict[str, str]]:
        profiles: list[dict[str, str]] = []
        if DEFAULT_PROFILE_PATH.is_file():
            try:
                name = load_config(DEFAULT_PROFILE_PATH).candidate.full_name or "Default"
            except Exception:
                name = "Default"
            profiles.append(
                {
                    "id": "default",
                    "label": name,
                    "config_path": str(DEFAULT_PROFILE_PATH),
                    "db_path": str(DEFAULT_DB_PATH),
                }
            )
        profiles_dir = ROOT_DIR / "profiles"
        if profiles_dir.is_dir():
            for p in sorted(profiles_dir.glob("*.json")):
                try:
                    name = load_config(p).candidate.full_name or p.stem
                except Exception:
                    name = p.stem
                profiles.append(
                    {
                        "id": p.stem,
                        "label": name,
                        "config_path": str(p),
                        "db_path": str(DATA_DIR / f"{p.stem}.db"),
                    }
                )
        return profiles

    def active_profile_id(self) -> str:
        resolved = self.config_path.resolve()
        if resolved == DEFAULT_PROFILE_PATH.resolve():
            return "default"
        return resolved.stem

    def task_browser_name(self) -> str:
        """Browser (chrome/brave) the active profile uses, inferred from its CDP port."""
        return browser_for_cdp(self.cdp_url)

    def active_browser_spec(self, browser: str = "chrome") -> tuple[int, str, str]:
        return profile_browser_spec(self.active_profile_id(), browser)

    def resolve_active_cdp(self, browser: str = "chrome") -> str | None:
        pid = self.active_profile_id()
        _, _, spec_cdp = profile_browser_spec(pid, browser)
        if pid != "default":
            return spec_cdp if is_cdp_alive(spec_cdp, timeout=0.8) else None
        cand = resolve_cdp_url(self.cdp_url)
        return cand if (cand and is_cdp_alive(cand, timeout=0.8)) else None

    def launch_active_browser(self, browser: str = "chrome", *, headless: bool = False) -> str:
        port, prof_name, _ = self.active_browser_spec(browser)
        url = launch_windows_browser(browser, port=port, profile_name=prof_name, headless=headless)
        self.cdp_url = url
        return url

    def switch_profile(self, profile_id: str) -> tuple[bool, str]:
        with self.lock:
            if self.busy:
                return False, f"Sedang berjalan: {self.current_task}"
        target = next((p for p in self.list_profiles() if p["id"] == profile_id), None)
        if not target:
            return False, f"Profile '{profile_id}' tidak ditemukan."
        _, prof_dir, target_cdp = profile_browser_spec(profile_id, "chrome")
        with self.lock:
            self.config_path = Path(target["config_path"])
            self.db_path = Path(target["db_path"])
            self.cdp_url = target_cdp
            self.active_apply = None
            self.last_sync_summary = None
            self.auto_watch_minutes = 0
            self.next_watch_ts = 0.0
            self.auto_sync_minutes = 0
            self.next_sync_ts = 0.0
            self.auto_enrich_minutes = 0
            self.next_enrich_ts = 0.0
        self._load_autowatch_from_config()
        try:
            self.publish_push_key(profile_id)
        except Exception:
            pass  # notifications are optional; never block a profile switch
        self.log("ok", f"Pindah ke profil: {target['label']} ({profile_id} · Chrome: {prof_dir})")
        return True, target["label"]

    def cloud_poll_profile_ids(self) -> list[str]:
        """Profiles with cloud auth on this device whose profile still exists (orphan auth files are ignored)."""
        pids = []
        for auth_p in sorted(DATA_DIR.glob("*cloud_auth.json")):
            pid = "default" if auth_p.name == "cloud_auth.json" else auth_p.name[: -len("_cloud_auth.json")]
            if pid == "default" or (ROOT_DIR / "profiles" / f"{pid}.json").is_file():
                pids.append(pid)
        return pids

    def delete_profile(self, profile_id: str) -> tuple[bool, str]:
        with self.lock:
            if self.busy:
                return False, f"Sedang berjalan: {self.current_task}"
        pid = profile_id.strip()
        if not pid or pid == "default":
            return False, "Profil utama (default) tidak dapat dihapus — kamu bisa ganti CV atau edit isinya langsung."
        target = next((p for p in self.list_profiles() if p["id"] == pid), None)
        if not target:
            return False, f"Profil '{pid}' tidak ditemukan."
        cfg_file = Path(target["config_path"])
        db_file = Path(target["db_path"])
        was_active = self.active_profile_id() == pid
        # Cloud auth + sync sidecars too, else the all-profiles poll resurrects the profile from Drive.
        # The Drive file itself is kept (other devices may still use this profile).
        side_files = [self.cloud_auth_path(pid)] + [
            DATA_DIR / f"{pid}_{kind}.json" for kind in ("tombstones", "prefs", "profile_sync", "reachouts", "mobile_requests")
        ]
        try:
            with profile_sync_lock(pid):  # never race a running sync that would re-create the DB
                for f in [cfg_file, db_file] + side_files:
                    if f.is_file():
                        f.unlink()
        except Exception as exc:
            return False, f"Gagal menghapus profil: {exc}"
        if was_active:
            with self.lock:
                self.config_path = DEFAULT_PROFILE_PATH
                self.db_path = DEFAULT_DB_PATH
                self.active_apply = None
        self.log("warn", f"Profil '{target['label']}' ({pid}) & databasenya dihapus.")
        return True, target["label"]

    def create_profile(
        self,
        label: str,
        *,
        cv_filename: str = "",
        cv_base64: str = "",
    ) -> tuple[bool, str, str]:
        with self.lock:
            if self.busy:
                return False, f"Sedang berjalan: {self.current_task}", ""
        slug = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-") or f"profile-{int(time.time())}"
        if slug == "default":
            slug = "profile-custom"
        profiles_dir = ROOT_DIR / "profiles"
        profiles_dir.mkdir(parents=True, exist_ok=True)
        target_cfg = profiles_dir / f"{slug}.json"
        if target_cfg.exists():
            return False, f"Profil '{slug}' sudah ada.", ""

        base_cfg: dict[str, Any] = {}
        if EXAMPLE_PROFILE_PATH.is_file():
            base_cfg = json.loads(EXAMPLE_PROFILE_PATH.read_text(encoding="utf-8"))
        cand = base_cfg.setdefault("candidate", {})
        cand["full_name"] = label.strip()
        if label.strip():
            parts = label.strip().split()
            cand["first_name"] = parts[0]
            cand["last_name"] = " ".join(parts[1:])

        if cv_base64.strip():
            safe_cv = re.sub(r"[^a-zA-Z0-9._-]+", "-", Path(cv_filename or f"{slug}.pdf").name).strip("-") or f"{slug}.pdf"
            resumes_dir = ROOT_DIR / "resumes"
            resumes_dir.mkdir(parents=True, exist_ok=True)
            dest = resumes_dir / f"{slug}-{safe_cv}"
            dest.write_bytes(base64.b64decode(cv_base64))
            cand["resume_path"] = str(dest)
            if dest.suffix.lower() == ".pdf":
                txt = extract_pdf_text(dest)
                if txt.strip():
                    base_cfg = build_profile_from_cv_text(txt, resume_path=str(dest), existing_profile=base_cfg)
                    if label.strip() and not base_cfg["candidate"].get("full_name"):
                        base_cfg["candidate"]["full_name"] = label.strip()

        target_cfg.write_text(json.dumps(base_cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        with self.lock:
            self.config_path = target_cfg
            self.db_path = DATA_DIR / f"{slug}.db"
            self.active_apply = None
        final_name = base_cfg.get("candidate", {}).get("full_name") or label
        self.log("ok", f"Profil baru '{final_name}' ({slug}) dibuat & diaktifkan.")
        return True, str(final_name), slug

    def snapshot_status(self) -> dict[str, Any]:
        tracker = self.tracker()
        stats = tracker.stats()
        cfg_ok = self.config_path.is_file()
        profile_summary: dict[str, Any] = {}
        resumes_status: list[dict[str, Any]] = []
        if cfg_ok:
            try:
                cfg = load_config(self.config_path)
                profile_summary = {
                    "full_name": cfg.candidate.full_name,
                    "first_name": cfg.candidate.first_name,
                    "last_name": cfg.candidate.last_name,
                    "email": cfg.candidate.email,
                    "phone": cfg.candidate.phone,
                    "city": cfg.candidate.city,
                    "country": cfg.candidate.country,
                    "linkedin_url": cfg.candidate.linkedin_url,
                    "portfolio_url": cfg.candidate.portfolio_url,
                    "years_of_experience": cfg.candidate.years_of_experience,
                    "notice_period_days": cfg.candidate.notice_period_days,
                    "current_salary_idr": cfg.candidate.current_salary_idr,
                    "expected_salary_idr": cfg.candidate.expected_salary_idr,
                    "expected_salary_max_idr": cfg.candidate.expected_salary_max_idr,
                    "cover_note": cfg.candidate.cover_note,
                    "keywords": cfg.search.keywords,
                    "locations": cfg.search.locations,
                    "platforms": cfg.search.platforms,
                    "exclude_title_keywords": cfg.filters.exclude_title_keywords,
                    "exclude_companies": cfg.filters.exclude_companies,
                    "min_score": cfg.filters.min_score,
                    "screening_answers": cfg.screening_answers,
                    "ai": {
                        "provider": cfg.ai.get("provider", "offline"),
                        "model": cfg.ai.get("model", ""),
                        "base_url": cfg.ai.get("base_url", ""),
                        "has_key": bool(cfg.ai.get("api_key")),
                    },
                    "telegram": {
                        "enabled": bool(cfg.telegram.get("enabled", False)),
                        "chat_id": cfg.telegram.get("chat_id", ""),
                        "min_score": int(cfg.telegram.get("min_score", 5)),
                        "has_token": bool(cfg.telegram.get("bot_token")),
                    },
                }
                resumes_status.append(
                    {
                        "slot": "default",
                        "label": "Default CV",
                        "name": Path(cfg.candidate.resume_path).name if cfg.candidate.resume_path else "Not set",
                        "exists": bool(cfg.candidate.resume_path and Path(cfg.candidate.resume_path).is_file()),
                        "path": cfg.candidate.resume_path,
                    }
                )
                for kw, raw in cfg.candidate.resume_by_keyword.items():
                    p = Path(raw)
                    resumes_status.append(
                        {
                            "slot": kw,
                            "label": f"Keyword: {kw}",
                            "name": p.name,
                            "exists": p.is_file(),
                            "path": raw,
                        }
                    )
            except Exception as exc:
                profile_summary = {"error": str(exc)}

        active_pid = self.active_profile_id()
        spec_port, spec_prof_dir, spec_cdp = profile_browser_spec(active_pid, "chrome")
        if active_pid != "default":
            # Strict isolation for additional profiles: only probe this profile's dedicated Chrome/Brave ports
            if is_cdp_alive(spec_cdp, timeout=0.6):
                cdp_alive = True
                target_cdp = spec_cdp
                active_browser = "chrome"
            else:
                _, _, brave_cdp = profile_browser_spec(active_pid, "brave")
                if is_cdp_alive(brave_cdp, timeout=0.5):
                    cdp_alive = True
                    target_cdp = brave_cdp
                    active_browser = "brave"
                else:
                    cdp_alive = False
                    target_cdp = spec_cdp
                    active_browser = None
        elif self.cdp_url and is_cdp_alive(self.cdp_url, timeout=0.6):
            cdp_alive = True
            target_cdp = self.cdp_url
            active_browser = "brave" if ":9223" in target_cdp else "chrome"
        else:
            active_browser, detected_url = detect_active_browser()
            cdp_alive = bool(detected_url)
            target_cdp = detected_url or self.cdp_url or DEFAULT_CDP_URL
        upcoming = [
            {
                "id": j.id,
                "title": j.title,
                "company": j.company,
                "platform": j.platform,
                "interview_at": j.interview_at,
                "interview_link": j.interview_link,
                "hr_name": j.hr_name,
            }
            for j in tracker.list_upcoming_interviews(limit=6)
        ]
        followup_due = [
            {
                "id": j.id,
                "title": j.title,
                "company": j.company,
                "platform": j.platform,
                "url": j.url,
                "score": j.score,
                "days_ago": days,
                "hr_name": j.hr_name,
            }
            for j, days in tracker.list_followup_due(min_days=3, max_days=21, limit=5)
        ]
        env_req = check_environment_requirements(active_pid)
        cv_uploaded = bool(any(r.get("exists") for r in resumes_status))
        profile_ready = bool(
            profile_summary.get("full_name")
            and profile_summary.get("email")
            and profile_summary.get("keywords")
        )
        with self.lock:
            return {
                "version": APP_VERSION,
                "data_dir": str(ROOT_DIR),
                "log_file": str(STUDIO_LOG_PATH),
                "busy": self.busy,
                "current_task": self.current_task,
                "progress": self.progress,
                "cdp_url": target_cdp,
                "cdp_alive": cdp_alive,
                "active_browser": active_browser,
                "browser_profile_dir": spec_prof_dir,
                "browser_port": spec_port,
                "config_exists": cfg_ok,
                "active_profile_id": active_pid,
                "available_profiles": self.list_profiles(),
                "profile": profile_summary,
                "resumes": resumes_status,
                "requirements": {
                    "chrome_installed": env_req["chrome_installed"],
                    "brave_installed": env_req["brave_installed"],
                    "browser_installed": env_req["browser_installed"],
                    "browser_profile_initialized": env_req["browser_profile_initialized"],
                    "cdp_alive": cdp_alive,
                    "cv_uploaded": cv_uploaded,
                    "profile_ready": profile_ready,
                    "has_data": bool(stats.get("total", 0) > 0),
                },
                "stats": stats,
                "upcoming_interviews": upcoming,
                "followup_due": followup_due,
                "platforms": sorted(ADAPTERS),
                "syncable_portals": list(SYNCABLE_PORTALS),
                "last_sync_summary": self.last_sync_summary,
                "sync_progress": self.sync_progress,
                "linkedin_reachouts": self.load_reachouts(),
                "headed_mode": self.headed_mode,
                "auto_watch_minutes": self.auto_watch_minutes,
                "next_watch_in_sec": max(0, int(self.next_watch_ts - time.time())) if self.auto_watch_minutes > 0 else 0,
                "auto_sync_minutes": self.auto_sync_minutes,
                "next_sync_in_sec": max(0, int(self.next_sync_ts - time.time())) if self.auto_sync_minutes > 0 else 0,
                "auto_enrich_minutes": self.auto_enrich_minutes,
                "next_enrich_in_sec": max(0, int(self.next_enrich_ts - time.time())) if self.auto_enrich_minutes > 0 else 0,
                "auto_sync_portals": list(self.auto_sync_portals),
                "auto_sync_gmail": self.auto_sync_gmail,
                "auto_sync_linkedin_inbox": self.auto_sync_linkedin_inbox,
                "unread_events": tracker.count_unread_events(),
                "recent_events": tracker.list_status_events(days=14, limit=25),
                "last_alert": self.last_alert,
                "last_sync_alert": self.last_sync_alert,
                "active_apply": self.active_apply,
                "logs": self.logs[-80:],
            }

    def request_stop(self) -> tuple[bool, str]:
        with self.lock:
            if not self.busy:
                return False, "Tidak ada proses yang sedang berjalan."
            self.stop_event.set()
        self.log("warn", "Stop diminta — berhenti setelah item saat ini selesai...")
        return True, "Stopping..."

    def start_batch_intel(
        self,
        job_ids: list[int] | None = None,
        *,
        limit: int = 10,
        with_company: bool = False,
        scope: str = "actionable",
    ) -> tuple[bool, str, int]:
        """Background throttled batch Enrich: Fetch Intel for selected jobs (or Top N without intel), then,
        with with_company, Company Check for each company involved.

        scope="all" (scheduled Auto-Enrich) picks from every live job, active applications first, and also
        checks companies that have no fresh review even when their jobs already have intel.
        """
        with self.lock:
            if self.busy:
                return False, f"Sedang menjalankan: {self.current_task}", 0

        tr = self.tracker()
        max_n = max(1, min(ENRICH_BATCH_MAX, int(limit or 10)))
        targets = []
        companies: list[tuple[str, int]] = []  # (company, job_id) for Company Check
        if job_ids:
            seen_i: set[int] = set()
            for raw_id in job_ids[:25]:
                jid = int(raw_id)
                if jid in seen_i:
                    continue
                seen_i.add(jid)
                j = tr.get_job(jid)
                if j and j.url and "/messaging/" not in j.url and "?jobauto_sync=" not in j.url:
                    targets.append(j)
        else:
            if scope == "all":
                # Active applications first (offer > interview > applied), then the best-scored queue jobs.
                rank = {"offer": 4, "interview": 3, "applied": 2, "shortlisted": 1, "new": 0}
                cands = [j for j in tr.list_jobs(limit=5000) if j.status in rank]
                cands.sort(key=lambda j: (rank[j.status], j.score, j.id), reverse=True)
            else:
                # Top N actionable (new + shortlisted) ranked by score without intel yet
                cands = tr.list_jobs(status="new", limit=300) + tr.list_jobs(status="shortlisted", limit=100)
                cands.sort(key=lambda j: (j.score, j.id), reverse=True)
            for j in cands:
                if len(targets) >= max_n:
                    break
                if j.intel_json:
                    continue
                if not j.url or "/messaging/" in j.url or "?jobauto_sync=" in j.url:
                    continue
                targets.append(j)

        if with_company:
            seen_co: set[str] = set()
            pool = list(targets)
            if scope == "all" and not job_ids:
                pool += [j for j in cands if j not in targets]
            for j in pool:
                ckey = normalize_company_key(j.company)
                if not ckey or ckey in seen_co:
                    continue
                seen_co.add(ckey)
                # Companies of the intel targets are always (re)scored; others only when their review is stale.
                if j in targets or not company_review_is_fresh(tr.get_company_review(ckey)):
                    companies.append((j.company, int(j.id)))
                if len(companies) >= max_n:
                    break

        if not targets and not companies:
            return False, "Semua lowongan teratas sudah memiliki data Intel (atau tidak memiliki URL halaman publik).", 0

        with self.lock:
            if self.busy:
                return False, f"Sedang menjalankan: {self.current_task}", 0
            self.busy = True
            self.stop_event.clear()
            self.current_task = f"Enriching 0/{len(targets) + len(companies)}..."
            self.progress = {"done": 0, "total": len(targets) + len(companies)}

        def _worker() -> None:
            ok_n = 0
            blocked_n = 0
            err_n = 0
            started_headless = False
            try:
                tr_w = self.tracker()
                worker_pid = self.active_profile_id()
                worker_browser = self.task_browser_name()
                cdp, started_headless = ensure_task_cdp(
                    self.cdp_url, browser=worker_browser, headed=self.headed_mode, profile_id=worker_pid
                )
                if not cdp:
                    raise RuntimeError("Browser CDP tidak tersedia. Klik 'Launch Chrome' terlebih dahulu.")
                self.log("info", f"Memulai Enrich: Intel {len(targets)} lowongan, Company Check {len(companies)} perusahaan (jendela background off-screen, jeda aman)...")
                with open_task_browser(cdp, headed=self.headed_mode, spawned=started_headless) as tp:
                    page = tp.new_page()
                    for idx, job in enumerate(targets, 1):
                        if self.stop_event.is_set():
                            self.log("warn", f"Batch Fetch Intel dihentikan user ({idx - 1}/{len(targets)}).")
                            break
                        with self.lock:
                            self.current_task = f"Fetching Intel {idx}/{len(targets)} · #{job.id} {job.company[:24]}"
                        try:
                            intel_d, jd_snip = fetch_job_intel(page, job.url, timeout_ms=18000)
                            tr_w.update_job_intel(
                                job.id,
                                intel_d,
                                hidden_salary=str(intel_d.get("hidden_salary") or ""),
                                description=jd_snip,
                            )
                            blk = str(intel_d.get("blocked_reason") or "")
                            if blk:
                                blocked_n += 1
                                self.log("warn", f"Intel #{job.id} ({job.company}): terblokir ({blk}), lanjut berikutnya...")
                            else:
                                ok_n += 1
                                tag = intel_d.get("signal_label") or intel_d.get("applicants_text") or (
                                    f"Posted {intel_d['posted_at']}" if intel_d.get("posted_at") else f"JD {len(jd_snip)} chars"
                                )
                                self.log("ok", f"Intel #{job.id} ({job.company}): {tag}")
                        except Exception as exc_j:
                            err_n += 1
                            self.log("warn", f"Intel #{job.id} ({job.company}) dilewati: {str(exc_j).splitlines()[0]}")
                        with self.lock:
                            self.progress = {"done": idx, "total": len(targets)}
                        # Short polite gap between job pages (interruptible by Stop)
                        if idx < len(targets) and self.stop_event.wait(0.6):
                            self.log("warn", f"Batch Fetch Intel dihentikan user ({idx}/{len(targets)}).")
                            break
                if targets:
                    self.log("ok", f"Batch Fetch Intel selesai: {ok_n} berhasil, {blocked_n} terblokir, {err_n} error.")
                # Company Check after the intel window closed: run_company_check opens its own background page.
                co_ok = 0
                for c_idx, (co_name, co_jid) in enumerate(companies, 1):
                    if self.stop_event.is_set():
                        self.log("warn", "Enrich dihentikan user sebelum Company Check selesai.")
                        break
                    with self.lock:
                        self.current_task = f"Company Check {c_idx}/{len(companies)} · {co_name[:28]}"
                    try:
                        if self.run_company_check(co_name, job_id=co_jid, external=True).get("ok"):
                            co_ok += 1
                    except Exception as exc_c:
                        self.log("warn", f"Company Check {co_name} dilewati: {str(exc_c).splitlines()[0]}")
                    with self.lock:
                        self.progress = {"done": len(targets) + c_idx, "total": len(targets) + len(companies)}
                if companies:
                    self.log("ok", f"Company Check selesai: {co_ok}/{len(companies)} perusahaan.")
                if ok_n > 0 or co_ok > 0:
                    self.schedule_cloud_auto_sync("batch-intel", delay_sec=3.0)
            except Exception as exc:
                self.log("error", f"Batch Fetch Intel gagal: {exc}")
            finally:
                if started_headless:
                    stop_headless_cdp(worker_browser, profile_id=worker_pid)
                with self.lock:
                    self.busy = False
                    self.current_task = ""
                    self.progress = None
                    self.stop_event.clear()

        threading.Thread(target=_worker, daemon=True).start()
        return True, f"Enrich {len(targets)} lowongan + {len(companies)} perusahaan di background Chrome...", len(targets)

    def start_search(
        self,
        platforms: list[str],
        *,
        posted_within_minutes: int | None = None,
        early_applicant_only: bool = False,
        parallel_workers: int = 3,
        then_sync: bool = False,
        headed: bool | None = None,
    ) -> tuple[bool, str]:
        with self.lock:
            if self.busy:
                return False, f"Already running: {self.current_task}"
            use_headed = self.headed_mode if headed is None else bool(headed)
            self.busy = True
            self.stop_event.clear()
            self.current_task = f"Searching {', '.join(platforms)}"
            self.progress = {"done": 0, "total": 0}

        def _worker() -> None:
            spawned_headless = False
            try:
                from playwright.sync_api import sync_playwright

                cfg = load_config(self.config_path)
                tracker = self.tracker()
                search_pid = self.active_profile_id()
                search_browser = self.task_browser_name()
                active_cdp, spawned_headless = ensure_task_cdp(
                    self.cdp_url, browser=search_browser, headed=use_headed, profile_id=search_pid
                )
                within = posted_within_minutes if posted_within_minutes is not None else cfg.search.posted_within_minutes
                early = early_applicant_only or cfg.search.early_applicant_only
                max_tabs = 4 if use_headed else MAX_BACKGROUND_TABS
                workers = max(1, min(max_tabs, int(parallel_workers or 1), len(platforms)))
                if not active_cdp:
                    self.log("info", "Menjalankan pencarian di mode headless bawaan (background).")
                else:
                    mode_txt = f"{workers} tab paralel" if workers > 1 else "1 tab serial"
                    vis_txt = "headed" if use_headed else "jendela background off-screen"
                    self.log("info", f"Terhubung ke browser ({vis_txt}) · {mode_txt}")
                if within or early:
                    parts = []
                    if within:
                        parts.append(f"posted <= {within}m")
                    if early:
                        parts.append("under 10 applicants")
                    self.log("info", "Filter freshness aktif: " + ", ".join(parts))

                keywords = cfg.search.keywords or ["Software Engineer"]
                locations = cfg.search.locations or [""]
                # Location-agnostic global boards (e.g. remoteok) only need 1 pass per keyword
                def _locs_for(plat_name: str) -> list[str]:
                    return ["Remote"] if plat_name == "remoteok" else locations

                total_queries = sum(len(keywords) * len(_locs_for(pl)) for pl in platforms)
                with self.lock:
                    self.progress = {"done": 0, "total": total_queries}

                evidence_dir = EVIDENCE_DIR / f"{datetime.date.today().isoformat()}-search"
                evidence_dir.mkdir(parents=True, exist_ok=True)

                stats_lock = threading.Lock()
                counters = {"done": 0, "new": 0, "found": 0, "errors": 0, "stopped": False}
                best_new: list[tuple[int, str, str] | None] = [None]
                new_jobs_batch: list[dict[str, Any]] = []

                def _search_platform(plat: str) -> None:
                    if self.stop_event.is_set():
                        with stats_lock:
                            counters["stopped"] = True
                        return
                    adapter = get_adapter(plat)
                    session_file = auth_path(plat)
                    storage = str(session_file) if (not active_cdp and session_file.is_file()) else None
                    # API-only adapters (RemoteOK) get page=None: no Playwright, no task window.
                    needs_browser = getattr(adapter, "needs_browser", True)
                    with sync_playwright() if needs_browser else nullcontext() as p:
                        with open_context(
                            p,
                            headless=False if active_cdp else True,
                            slow_mo=0,
                            storage_state=storage,
                            cdp_url=active_cdp,
                        ) if needs_browser else nullcontext((None, False)) as (ctx, is_cdp), task_pages(
                            ctx, plan_task_window(headed=use_headed, spawned=spawned_headless, external_cdp=is_cdp)
                        ) if needs_browser else nullcontext() as tp:
                            page = tp.new_page() if tp else None
                            for kw in keywords:
                                if self.stop_event.is_set():
                                    with stats_lock:
                                        counters["stopped"] = True
                                    break
                                for loc in _locs_for(plat):
                                    if self.stop_event.is_set():
                                        with stats_lock:
                                            counters["stopped"] = True
                                        break
                                    label = f"{plat} | {kw} @ {loc or 'any'}"
                                    with stats_lock:
                                        step_idx = counters["done"] + 1
                                    self.log("info", f"[{step_idx}/{total_queries}] Searching {label}...")
                                    listings = None
                                    last_exc: Exception | None = None
                                    for attempt in range(2):
                                        try:
                                            listings = adapter.search(
                                                page,
                                                kw,
                                                loc,
                                                max_results=cfg.search.max_results_per_query,
                                                remote_only=cfg.search.remote_only,
                                                easy_apply_only=cfg.search.easy_apply_only,
                                                posted_within_minutes=within,
                                                early_applicant_only=early,
                                            )
                                            last_exc = None
                                            break
                                        except Exception as exc:
                                            last_exc = exc
                                            exc_low = str(exc).lower()
                                            # Never retry CAPTCHA / anti-bot / login gates
                                            if any(k in exc_low for k in ("captcha", "verification", "login required")):
                                                break
                                            if attempt == 0 and not self.stop_event.is_set():
                                                self.log("warn", f"{label}: retry sekali setelah timeout/error ringan...")
                                                if tp:
                                                    tp.close_page(page)
                                                    page = tp.new_page()
                                    if last_exc is not None or listings is None:
                                        with stats_lock:
                                            counters["errors"] += 1
                                            err_num = counters["errors"]
                                        msg = str(last_exc).splitlines()[0] if last_exc else "Unknown error"
                                        self.log("warn", f"{label}: {msg}")
                                        try:
                                            page.screenshot(
                                                path=str(evidence_dir / f"fail-{plat}-{err_num:02d}.png"),
                                                timeout=6000,
                                            )
                                        except Exception:
                                            pass
                                        if tp:
                                            tp.close_page(page)
                                            page = tp.new_page()
                                    else:
                                        new_c = 0
                                        acc_c = 0
                                        for item in listings:
                                            sal = extract_salary(item.snippet)
                                            wmode = extract_work_mode(item.location, item.snippet)
                                            match = evaluate_job(
                                                item.title,
                                                item.company,
                                                item.location,
                                                item.snippet,
                                                cfg.filters,
                                                remote_only=cfg.search.remote_only,
                                                preferred_city=cfg.candidate.city,
                                                salary_text=sal,
                                                expected_min_idr=cfg.candidate.expected_salary_idr,
                                                expected_max_idr=cfg.candidate.expected_salary_max_idr,
                                            )
                                            if not match.accepted:
                                                continue
                                            acc_c += 1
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
                                                salary=sal,
                                                work_mode=wmode,
                                                description=item.snippet,
                                            )
                                            if is_new:
                                                new_c += 1
                                                with stats_lock:
                                                    if best_new[0] is None or match.score > best_new[0][0]:
                                                        best_new[0] = (match.score, item.title, item.company)
                                                    new_jobs_batch.append(
                                                        {
                                                            "platform": item.platform,
                                                            "title": item.title,
                                                            "company": item.company,
                                                            "score": match.score,
                                                            "salary": sal,
                                                            "url": item.url,
                                                        }
                                                    )
                                        with stats_lock:
                                            counters["found"] += len(listings)
                                            counters["new"] += new_c
                                        self.log("ok", f"{label}: {len(listings)} found, {acc_c} matched, {new_c} new")

                                    with stats_lock:
                                        counters["done"] += 1
                                        done_now = counters["done"]
                                    with self.lock:
                                        self.progress = {"done": done_now, "total": total_queries}

                if workers > 1:
                    with ThreadPoolExecutor(max_workers=workers) as pool:
                        futures = [pool.submit(_search_platform, pl) for pl in platforms]
                        for fut in as_completed(futures):
                            try:
                                fut.result()
                            except Exception as exc:
                                with stats_lock:
                                    counters["errors"] += 1
                                self.log("warn", f"Platform worker error: {exc}")
                else:
                    for pl in platforms:
                        _search_platform(pl)

                total_new = counters["new"]
                total_found = counters["found"]
                errors = counters["errors"]
                done_queries = counters["done"]
                stopped_early = counters["stopped"]

                if total_new > 0 and best_new[0] is not None:
                    with self.lock:
                        self.alert_seq += 1
                        self.last_alert = {
                            "seq": self.alert_seq,
                            "new_count": total_new,
                            "top_score": best_new[0][0],
                            "top_title": best_new[0][1],
                            "top_company": best_new[0][2],
                        }
                    if best_new[0][0] >= int(cfg.telegram.get("min_score", 5) or 5):
                        self.notify_phone(
                            f"{total_new} lowongan baru" + (f" · terbaik {best_new[0][0]}" if total_new > 1 else ""),
                            f"{best_new[0][1]} — {best_new[0][2]}",
                            tab="today",
                            tag="new-jobs",
                        )
                    if cfg.telegram.get("enabled"):
                        tg_ok, tg_msg = notify_new_jobs_telegram(
                            cfg.telegram,
                            new_jobs_batch,
                            profile_name=cfg.candidate.full_name,
                        )
                        if tg_ok:
                            self.log("ok", f"Telegram alert terkirim ({len(new_jobs_batch)} lowongan baru).")
                        elif "min_score" not in tg_msg:
                            self.log("warn", tg_msg)

                prefix = "Search dihentikan" if stopped_early else "Search selesai"
                self.log("ok", f"{prefix}: {total_found} ditemukan, {total_new} baru disimpan, {errors} error ({done_queries}/{total_queries} query).")
                if total_new > 0:
                    self.schedule_cloud_auto_sync("search", delay_sec=5.0)
            except Exception as exc:
                self.log("error", f"Search gagal: {exc}")
            finally:
                if spawned_headless and not then_sync:
                    stop_headless_cdp(search_browser, profile_id=search_pid)
                with self.lock:
                    self.busy = False
                    self.current_task = ""
                    self.progress = None
                    self.stop_event.clear()
                if then_sync and not self.stop_event.is_set():
                    self.log("info", "Auto-watch melanjutkan Sync Status portal, Gmail & LinkedIn Inbox (background)...")
                    sync_ok, _ = self.start_sync_status(
                        list(SYNCABLE_PORTALS),
                        include_gmail=True,
                        include_linkedin_inbox=True,
                        import_missing=True,
                        headed=use_headed,
                        stop_headless_after=spawned_headless,
                        handoff_browser=search_browser,
                        handoff_pid=search_pid,
                    )
                    if spawned_headless and not sync_ok:
                        stop_headless_cdp(search_browser, profile_id=search_pid)  # hand-off failed: release our ref

        threading.Thread(target=_worker, daemon=True).start()
        return True, "Search started"

    def start_sync_status(
        self,
        portals: list[str],
        *,
        include_gmail: bool = True,
        include_linkedin_inbox: bool = True,
        import_missing: bool = True,
        full_history: bool = False,
        headed: bool | None = None,
        stop_headless_after: bool = False,
        handoff_browser: str = "",
        handoff_pid: str = "",
    ) -> tuple[bool, str]:
        clean_portals = [p.lower().strip() for p in portals if p.lower().strip() in SYNCABLE_PORTALS]
        if not clean_portals and not include_gmail and not include_linkedin_inbox:
            return False, "Pilih minimal 1 portal, Gmail, atau LinkedIn Inbox untuk disinkronkan."

        with self.lock:
            if self.busy:
                return False, f"Already running: {self.current_task}"
            use_headed = self.headed_mode if headed is None else bool(headed)
            self.busy = True
            self.stop_event.clear()
            targets_desc = [
                *clean_portals,
                *(["gmail"] if include_gmail else []),
                *(["linkedin-inbox"] if include_linkedin_inbox else []),
            ]
            self.current_task = f"Syncing status ({', '.join(targets_desc)})"
            total_steps = len(targets_desc)
            self.progress = {"done": 0, "total": total_steps}
            self.sync_progress = {
                "active": True,
                "stopping": False,
                "started_at": time.time(),
                "finished_at": None,
                "done": 0,
                "total": total_steps,
                "message": "Preparing Chrome/Brave CDP session...",
                "targets": [
                    {"id": tid, "state": "queued", "detail": "Waiting...", "count": 0}
                    for tid in targets_desc
                ],
            }

        def _update_sync_target(
            target_id: str,
            *,
            state: str | None = None,
            detail: str | None = None,
            count: int | None = None,
            message: str | None = None,
            done_n: int | None = None,
        ) -> None:
            with self.lock:
                sp = self.sync_progress
                if not sp:
                    return
                if message is not None:
                    sp["message"] = message
                if done_n is not None:
                    sp["done"] = done_n
                if self.stop_event.is_set():
                    sp["stopping"] = True
                for t_item in sp.get("targets", []):
                    if t_item["id"] == target_id:
                        if state is not None:
                            t_item["state"] = state
                        if detail is not None:
                            t_item["detail"] = detail
                        if count is not None:
                            t_item["count"] = count
                        break

        def _worker() -> None:
            # Spawn refs to release at the end: one inherited from a chained Search (then_sync)
            # plus the one ensure_task_cdp() hands us when it reuses/spawns a background browser.
            spawn_refs = 0
            spawned_headless = stop_headless_after
            sync_browser = self.task_browser_name()
            sync_pid = self.active_profile_id()
            # The inherited ref belongs to the Search's browser/profile, which may differ from the current one
            inherited = (handoff_browser or sync_browser, handoff_pid or sync_pid) if stop_headless_after else None
            try:
                from playwright.sync_api import sync_playwright

                active_cdp, just_spawned = ensure_task_cdp(
                    self.cdp_url, browser=sync_browser, headed=use_headed, profile_id=sync_pid
                )
                if just_spawned:
                    spawned_headless = True
                    spawn_refs += 1
                if not active_cdp:
                    raise RuntimeError(
                        "Chrome tidak bisa dijalankan. Pastikan Google Chrome terinstall dan kamu sudah login sekali lewat tombol Chrome."
                    )
                vis_txt = "headed" if use_headed else "jendela background off-screen"
                self.log("info", f"Memulai Sync Portal & Gmail ({vis_txt})...")
                with self.lock:
                    if self.sync_progress:
                        self.sync_progress["message"] = f"Connected ({vis_txt}) — scanning {total_steps} source(s)..."

                cfg = load_config(self.config_path) if self.config_path.is_file() else None
                sync_t0 = time.monotonic()
                tracker = self.tracker()
                known_by_plat: dict[str, dict[str, tuple[str, str]]] = {}
                if not full_history:
                    for kj in tracker.list_jobs(limit=5000):
                        if kj.status not in ("applied", "interview", "offer", "rejected", "archived"):
                            continue
                        if "?jobauto_sync=" in (kj.url or ""):
                            continue
                        pmap = known_by_plat.setdefault(kj.platform.lower(), {})
                        val = (kj.status, (kj.portal_stage or "").strip().lower())
                        if kj.external_id:
                            pmap[kj.external_id] = val
                        kfp = role_company_fingerprint(kj.title, kj.company)
                        if kfp:
                            pmap[kfp] = val
                all_records: list[Any] = []
                rec_lock = threading.Lock()
                done_steps = {"n": 0}

                def _sync_one_portal(plat: str) -> None:
                    if self.stop_event.is_set():
                        _update_sync_target(plat, state="skipped", detail="Stopped")
                        return
                    _update_sync_target(plat, state="running", detail="Connecting...", message=f"Scanning {plat}...")
                    try:
                        with sync_playwright() as p:
                            with open_context(p, headless=False, slow_mo=0, cdp_url=active_cdp) as (ctx, is_cdp), task_pages(
                                ctx, plan_task_window(headed=use_headed, spawned=spawned_headless, external_cdp=is_cdp)
                            ) as tp:
                                page = tp.new_page()
                                try:
                                    recs, note = scrape_portal_applications(
                                        page,
                                        plat,
                                        progress_cb=lambda d: _update_sync_target(
                                            plat, state="running", detail=d, message=f"{plat}: {d}"
                                        ),
                                        stop_event=self.stop_event,
                                        known_state=known_by_plat.get(plat),
                                        full_history=full_history,
                                    )
                                    with rec_lock:
                                        all_records.extend(recs)
                                    self.log("info", f"Sync {note}")
                                    is_skipped = "belum login" in note.lower() or "belum didukung" in note.lower()
                                    _update_sync_target(
                                        plat,
                                        state="skipped" if is_skipped else "done",
                                        detail="Belum login" if "belum login" in note.lower() else f"{len(recs)} checked",
                                        count=len(recs),
                                    )
                                finally:
                                    tp.close_page(page)
                    except Exception as exc:
                        msg = str(exc).splitlines()[0]
                        self.log("warn", f"Sync {plat} dilewati: {msg}")
                        _update_sync_target(plat, state="error", detail=msg[:60])
                    finally:
                        with rec_lock:
                            done_steps["n"] += 1
                            dn = done_steps["n"]
                        with self.lock:
                            self.progress = {"done": dn, "total": total_steps}
                        _update_sync_target(plat, done_n=dn)

                if clean_portals:
                    max_w = min(4 if use_headed else MAX_BACKGROUND_TABS, len(clean_portals))
                    with ThreadPoolExecutor(max_workers=max_w) as pool:
                        futs = [pool.submit(_sync_one_portal, pl) for pl in clean_portals]
                        for fut in as_completed(futs):
                            fut.result()

                # Reconcile portal results first so newly imported 'applied' jobs can also be matched in Gmail!
                with self.lock:
                    if self.sync_progress:
                        self.sync_progress["message"] = f"Saving {len(all_records)} portal records..."
                summary = tracker.apply_portal_sync(all_records, import_missing=import_missing)

                # Stage 2: Run Gmail HR Inbox & LinkedIn HR Inbox IN PARALLEL for maximum speed!
                active_jobs_s2 = [
                    j for j in tracker.list_jobs(limit=5000) if j.status in ("applied", "interview", "shortlisted")
                ]
                inbox_res: dict[str, Any] = {"g_recs": [], "li_reachouts": None, "li_updates": []}
                use_quick_gmail = bool((not full_history) and bool(known_by_plat))

                def _run_gmail_sync() -> None:
                    if self.stop_event.is_set():
                        _update_sync_target("gmail", state="skipped", detail="Stopped")
                        return
                    _update_sync_target("gmail", state="running", detail="Scanning Gmail...", message="Scanning Gmail HR Inbox...")
                    try:
                        g_recs: list[Any] = []
                        with sync_playwright() as p:
                            with open_context(p, headless=False, slow_mo=0, cdp_url=active_cdp) as (ctx, is_cdp), task_pages(
                                ctx, plan_task_window(headed=use_headed, spawned=spawned_headless, external_cdp=is_cdp)
                            ) as tp:
                                page = tp.new_page()
                                try:
                                    g_recs, g_note = scrape_gmail_hr_updates(
                                        page,
                                        active_jobs_s2,
                                        progress_cb=lambda d: _update_sync_target(
                                            "gmail", state="running", detail=d, message=f"Gmail: {d}"
                                        ),
                                        stop_event=self.stop_event,
                                        quick_mode=use_quick_gmail,
                                    )
                                    self.log("info", f"Sync {g_note}")
                                    is_skip_g = "belum login" in g_note.lower()
                                    _update_sync_target(
                                        "gmail",
                                        state="skipped" if is_skip_g else "done",
                                        detail="Belum login" if is_skip_g else f"{len(g_recs)} matched",
                                        count=len(g_recs),
                                    )
                                finally:
                                    tp.close_page(page)
                        inbox_res["g_recs"] = g_recs
                    except Exception as exc:
                        err_g = str(exc).splitlines()[0]
                        self.log("warn", f"Sync gmail dilewati: {err_g}")
                        _update_sync_target("gmail", state="error", detail=err_g[:60])
                    finally:
                        with rec_lock:
                            done_steps["n"] += 1
                            dn = done_steps["n"]
                        with self.lock:
                            self.progress = {"done": dn, "total": total_steps}
                        _update_sync_target("gmail", done_n=dn)

                def _run_li_inbox_sync() -> None:
                    if self.stop_event.is_set():
                        _update_sync_target("linkedin-inbox", state="skipped", detail="Stopped")
                        return
                    _update_sync_target(
                        "linkedin-inbox", state="running", detail="Scanning LinkedIn Inbox...", message="Scanning LinkedIn HR Inbox..."
                    )
                    try:
                        li_reachouts: list[dict[str, Any]] = []
                        li_updates: list[Any] = []
                        with sync_playwright() as p:
                            with open_context(p, headless=False, slow_mo=0, cdp_url=active_cdp) as (ctx, is_cdp), task_pages(
                                ctx, plan_task_window(headed=use_headed, spawned=spawned_headless, external_cdp=is_cdp)
                            ) as tp:
                                page = tp.new_page()
                                try:
                                    li_reachouts, li_updates, li_note = scrape_linkedin_inbox(
                                        page,
                                        active_jobs_s2,
                                        progress_cb=lambda d: _update_sync_target(
                                            "linkedin-inbox", state="running", detail=d, message=f"LinkedIn Inbox: {d}"
                                        ),
                                        stop_event=self.stop_event,
                                        quick_mode=use_quick_gmail,
                                    )
                                    self.log("info", f"Sync {li_note}")
                                    is_skip_li = "belum login" in li_note.lower()
                                    _update_sync_target(
                                        "linkedin-inbox",
                                        state="skipped" if is_skip_li else "done",
                                        detail="Belum login" if is_skip_li else f"{len(li_reachouts)} reach-outs",
                                        count=len(li_reachouts),
                                    )
                                finally:
                                    tp.close_page(page)
                        inbox_res["li_reachouts"] = li_reachouts
                        inbox_res["li_updates"] = li_updates
                    except Exception as exc:
                        err_li = str(exc).splitlines()[0]
                        self.log("warn", f"Sync linkedin-inbox dilewati: {err_li}")
                        _update_sync_target("linkedin-inbox", state="error", detail=err_li[:60])
                    finally:
                        with rec_lock:
                            done_steps["n"] += 1
                            dn = done_steps["n"]
                        with self.lock:
                            self.progress = {"done": dn, "total": total_steps}
                        _update_sync_target("linkedin-inbox", done_n=dn)

                s2_tasks = []
                if include_gmail:
                    s2_tasks.append(_run_gmail_sync)
                if include_linkedin_inbox:
                    s2_tasks.append(_run_li_inbox_sync)
                if s2_tasks:
                    with ThreadPoolExecutor(max_workers=len(s2_tasks)) as pool2:
                        futs2 = [pool2.submit(fn) for fn in s2_tasks]
                        for fut2 in as_completed(futs2):
                            fut2.result()

                if inbox_res["g_recs"]:
                    g_sum = tracker.apply_portal_sync(inbox_res["g_recs"], import_missing=False)
                    summary["checked"] = int(summary["checked"]) + int(g_sum["checked"])
                    summary["updated"] = int(summary["updated"]) + int(g_sum["updated"])
                    summary["promoted"] = [*summary["promoted"], *g_sum["promoted"]]
                if inbox_res["li_reachouts"] is not None:
                    self.save_reachouts(inbox_res["li_reachouts"])
                    summary["reachouts"] = len(inbox_res["li_reachouts"])
                if inbox_res["li_updates"]:
                    li_sum = tracker.apply_portal_sync(inbox_res["li_updates"], import_missing=False)
                    summary["checked"] = int(summary["checked"]) + int(li_sum["checked"])
                    summary["updated"] = int(summary["updated"]) + int(li_sum["updated"])
                    summary["promoted"] = [*summary["promoted"], *li_sum["promoted"]]

                elapsed_s = round(time.monotonic() - sync_t0, 1)
                summary["elapsed_sec"] = elapsed_s
                summary["mode"] = "full" if full_history else "quick"

                summary["synced_at"] = datetime.datetime.now().strftime("%H:%M:%S")
                with self.lock:
                    if self.sync_progress:
                        summary["per_target"] = [dict(t) for t in self.sync_progress.get("targets", [])]
                        self.sync_progress["active"] = False
                        self.sync_progress["stopping"] = False
                        self.sync_progress["finished_at"] = time.time()
                        self.sync_progress["message"] = (
                            f"Done: {summary['checked']} checked · {summary['updated']} updated · {summary['imported']} imported"
                        )
                    self.last_sync_summary = summary

                promoted = list(summary.get("promoted") or [])
                for pr in promoted:
                    self.log(
                        "ok",
                        f"Status berubah otomatis: #{pr['job_id']} {pr['title']} ({pr['company']}) "
                        f"{pr['old_status']} -> {pr['new_status']} [{pr['portal_stage']}]",
                    )

                # Fire in-app & browser desktop notification alert whenever real status/stage updates occurred
                recent_unread = tracker.list_status_events(days=1, unread_only=True, limit=10)
                if promoted or (summary.get("updated") and recent_unread):
                    top_items = [
                        {
                            "job_id": ev["job_id"],
                            "company": ev["company"],
                            "title": ev["title"],
                            "old_status": ev["old_status"],
                            "new_status": ev["new_status"],
                            "new_stage": ev["new_stage"],
                        }
                        for ev in (recent_unread[:5] if recent_unread else [])
                    ]
                    if top_items:
                        first_ev = top_items[0]
                        lead = (
                            f"{first_ev['company']}: {first_ev['new_stage'] or first_ev['new_status']}"
                            if len(top_items) == 1
                            else f"{len(recent_unread)} update baru ({first_ev['company']}: {first_ev['new_stage'] or first_ev['new_status']}, ...)"
                        )
                        with self.lock:
                            self.sync_alert_seq += 1
                            self.last_sync_alert = {
                                "seq": self.sync_alert_seq,
                                "count": len(recent_unread),
                                "summary": lead,
                                "items": top_items,
                                "ts": datetime.datetime.now().strftime("%H:%M:%S"),
                            }

                important = [p for p in promoted if p.get("new_status") in ("interview", "offer", "rejected")]
                if important:
                    first = important[0]
                    self.notify_phone(
                        f"Kabar dari HR: {first.get('company') or ''}" + (f" (+{len(important) - 1})" if len(important) > 1 else ""),
                        f"{first.get('title') or ''} · {first.get('portal_stage') or first.get('new_status')}",
                        tab="today",
                        tag="hr-update",
                        urgent=first.get("new_status") in ("interview", "offer"),
                    )
                if promoted and cfg and cfg.telegram.get("enabled"):
                    tg_ok, tg_msg = notify_status_updates_telegram(
                        cfg.telegram,
                        promoted,
                        profile_name=cfg.candidate.full_name,
                    )
                    if tg_ok:
                        self.log("ok", "Notifikasi perubahan status terkirim ke Telegram.")
                    elif "No stage changes" not in tg_msg:
                        self.log("warn", tg_msg)

                self.log(
                    "ok",
                    f"Sync selesai dalam {elapsed_s}s ({'Full' if full_history else 'Quick'}): "
                    f"{summary['checked']} dicek, {summary['updated']} diperbarui, {summary['imported']} lamaran baru di-import.",
                )
                self.trigger_cloud_auto_sync_if_enabled()
            except Exception as exc:
                self.log("error", f"Sync status gagal: {exc}")
                with self.lock:
                    if self.sync_progress:
                        self.sync_progress["active"] = False
                        self.sync_progress["finished_at"] = time.time()
                        self.sync_progress["message"] = f"Error: {str(exc).splitlines()[0]}"
            finally:
                if inherited:
                    stop_headless_cdp(inherited[0], profile_id=inherited[1])
                for _ in range(spawn_refs):
                    stop_headless_cdp(sync_browser, profile_id=sync_pid)
                with self.lock:
                    if self.sync_progress and self.sync_progress.get("active"):
                        self.sync_progress["active"] = False
                        self.sync_progress["finished_at"] = time.time()
                    self.busy = False
                    self.current_task = ""
                    self.progress = None
                    self.stop_event.clear()

        threading.Thread(target=_worker, daemon=True).start()
        return True, "Syncing status..."

    def start_prepare_apply(self, job_id: int) -> tuple[bool, str]:
        tracker = self.tracker()
        job = tracker.get_job(job_id)
        if not job:
            return False, f"Job #{job_id} not found"

        with self.lock:
            if self.busy:
                return False, f"Already running: {self.current_task}"
            self.busy = True
            self.current_task = f"Preparing Job #{job.id}: {job.title}"
            self.active_apply = {
                "job_id": job.id,
                "platform": job.platform,
                "title": job.title,
                "company": job.company,
                "location": job.location,
                "url": job.url,
                "state": "preparing",
                "filled_fields": [],
                "blocker": None,
                "notes": [],
            }

        def _worker() -> None:
            try:
                from playwright.sync_api import sync_playwright

                cfg = load_config(self.config_path)
                adapter = get_adapter(job.platform)
                preferred = "brave" if ":9223" in (self.cdp_url or "") or ":93" in (self.cdp_url or "") else "chrome"
                active_cdp = self.resolve_active_cdp(preferred)
                if not active_cdp or not is_cdp_alive(active_cdp, timeout=1.0):
                    self.log("info", f"Membuka {preferred.title()} khusus profil '{self.active_profile_id()}'...")
                    active_cdp = self.launch_active_browser(preferred, headless=False)
                if not is_cdp_alive(active_cdp, timeout=2.0):
                    raise RuntimeError("Chrome CDP gagal dibuka. Klik 'Launch Chrome' di pojok kanan atas.")

                def _run_prepare(cdp_endpoint: str) -> tuple[object, list[str], dict[str, Any], str]:
                    with sync_playwright() as p:
                        browser = p.chromium.connect_over_cdp(cdp_endpoint)
                        ctx = browser.contexts[0] if browser.contexts else browser.new_context()
                        page = ctx.new_page()
                        set_browser_window_state(ctx, page, "normal")
                        rep = adapter.prepare_application(page, job.url, cfg)
                        hl = scan_jd_highlights(page)
                        intel_d, jd_s = extract_deep_intel(page, job.url)
                        return rep, hl, intel_d, jd_s

                self.log("info", f"Membuka Job #{job.id} ({job.title} @ {job.company}) di browser...")
                try:
                    report, highlights, page_intel, jd_snip = _run_prepare(active_cdp)
                except Exception as first_exc:
                    err_low = str(first_exc).lower()
                    if any(k in err_low for k in ("has been closed", "target closed", "connection closed", "browser closed")):
                        if not is_cdp_alive(active_cdp, timeout=1.0):
                            self.log("warn", "Browser sempat tertutup — menyalakan ulang Chrome & mencoba lagi...")
                            active_cdp = self.launch_active_browser(preferred, headless=False)
                            if is_cdp_alive(active_cdp, timeout=2.0):
                                report, highlights, page_intel, jd_snip = _run_prepare(active_cdp)
                            else:
                                raise RuntimeError("Browser tertutup dan gagal dibuka ulang. Klik 'Launch Chrome' lalu coba lagi.") from first_exc
                        else:
                            raise RuntimeError("Tab/halaman tertutup sebelum form selesai diisi. Klik 'Open & Auto-Fill' lagi.") from first_exc
                    else:
                        raise

                if page_intel:
                    try:
                        tracker.update_job_intel(
                            job.id,
                            page_intel,
                            hidden_salary=str(page_intel.get("hidden_salary") or ""),
                            description=jd_snip,
                        )
                    except Exception:
                        pass

                cv_path = cfg.candidate.resolved_resume_path(job.title)
                cv_name = cv_path.name if cv_path else ""
                tailored_note = cfg.candidate.resolved_cover_note(job.title)

                with self.lock:
                    self.active_apply = {
                        "job_id": job.id,
                        "platform": job.platform,
                        "title": job.title,
                        "company": job.company,
                        "location": job.location,
                        "url": job.url,
                        "state": "ready",
                        "opened_form": report.opened_form,
                        "filled_fields": report.filled_fields,
                        "uploaded_resume": report.uploaded_resume,
                        "cv_used": cv_name,
                        "cover_note": tailored_note,
                        "jd_highlights": highlights,
                        "intel": page_intel,
                        "blocker": report.blocker,
                        "notes": report.notes,
                    }
                if report.blocker:
                    self.log("warn", f"Job #{job.id} butuh tindakan manual: {report.blocker}")
                else:
                    fields_txt = ", ".join(report.filled_fields) if report.filled_fields else "tidak ada field baru"
                    self.log("ok", f"Job #{job.id} siap direview di browser (pre-filled: {fields_txt}). Klik Submit lalu tandai statusnya.")
            except Exception as exc:
                self.log("error", f"Prepare Apply Job #{job.id} gagal: {exc}")
                with self.lock:
                    if self.active_apply:
                        self.active_apply["state"] = "error"
                        self.active_apply["blocker"] = str(exc)
            finally:
                with self.lock:
                    self.busy = False
                    self.current_task = ""

        threading.Thread(target=_worker, daemon=True).start()
        return True, f"Preparing Job #{job.id}"

    def start_reprefill(self) -> tuple[bool, str]:
        with self.lock:
            if self.busy:
                return False, f"Already running: {self.current_task}"
            if not self.active_apply:
                return False, "Tidak ada active apply yang terbuka."
            act = dict(self.active_apply)
            self.busy = True
            self.current_task = f"Re-prefilling Job #{act['job_id']}"

        def _worker() -> None:
            try:
                from playwright.sync_api import sync_playwright

                cfg = load_config(self.config_path)
                active_cdp = self.resolve_active_cdp()
                if not active_cdp:
                    raise RuntimeError("Browser CDP belum aktif.")
                with sync_playwright() as p:
                    browser = p.chromium.connect_over_cdp(active_cdp)
                    ctx = browser.contexts[0] if browser.contexts else None
                    if not ctx or not ctx.pages:
                        raise RuntimeError("Tidak ada tab terbuka di browser.")
                    target_url = str(act.get("url", "")).split("?")[0]
                    page = next((pg for pg in reversed(ctx.pages) if target_url and target_url in pg.url), ctx.pages[-1])
                    filled, uploaded = prefill_common_fields(page, cfg, job_title=str(act.get("title", "")))
                with self.lock:
                    if self.active_apply:
                        merged = list(dict.fromkeys([*(self.active_apply.get("filled_fields") or []), *filled]))
                        self.active_apply["filled_fields"] = merged
                        if uploaded:
                            self.active_apply["uploaded_resume"] = True
                self.log("ok", f"Re-Prefill selesai: {', '.join(filled) if filled else 'tidak ada field kosong baru'}.")
            except Exception as exc:
                self.log("error", f"Re-Prefill gagal: {exc}")
            finally:
                with self.lock:
                    self.busy = False
                    self.current_task = ""

        threading.Thread(target=_worker, daemon=True).start()
        return True, "Re-prefill started"

    def close_tab_async(self, job_url: str) -> None:
        """Close the matching job tab in Chrome/Brave without blocking the UI or closing the last tab."""
        base_url = (job_url or "").split("?")[0].rstrip("/")
        if not base_url:
            return

        def _closer() -> None:
            try:
                from playwright.sync_api import sync_playwright

                active_cdp = self.resolve_active_cdp()
                if not active_cdp:
                    return
                with sync_playwright() as p:
                    browser = p.chromium.connect_over_cdp(active_cdp)
                    for ctx in browser.contexts:
                        if len(ctx.pages) <= 1:
                            continue
                        for pg in list(ctx.pages):
                            if base_url in (pg.url or ""):
                                if len(ctx.pages) > 1:
                                    pg.close(run_before_unload=False)
                                break
            except Exception:
                pass

        threading.Thread(target=_closer, daemon=True).start()


def make_handler(state: StudioState) -> type[BaseHTTPRequestHandler]:
    class StudioHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_json(self, payload: Any, code: int = HTTPStatus.OK) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            try:
                if self.command == "POST" and 200 <= int(code) < 300:
                    req_path = urlparse(self.path).path
                    if req_path in _CLOUD_MUTATING_PATHS and state.schedule_cloud_auto_sync(req_path.replace("/api/", ""), delay_sec=3.0):
                        # Stamp edited profile keys now (sync fires 3s later) so per-key LWW carries the real edit time
                        stamp_profile_changes(ROOT_DIR, state.active_profile_id())
            except Exception:
                pass

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length <= 0:
                return {}
            body = self.rfile.read(length).decode("utf-8")
            return json.loads(body) if body.strip() else {}

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            if path == "/" or path == "/index.html":
                state.last_client_ping = time.time()
                html = UI_HTML_PATH.read_text(encoding="utf-8").replace("__APP_VERSION__", APP_VERSION).encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Content-Length", str(len(html)))
                self.end_headers()
                self.wfile.write(html)
                return

            if path == "/studio.css":
                css = UI_CSS_PATH.read_bytes() if UI_CSS_PATH.is_file() else b""
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/css; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Content-Length", str(len(css)))
                self.end_headers()
                self.wfile.write(css)
                return

            if path == "/api/status":
                state.last_client_ping = time.time()
                self._send_json(state.snapshot_status())
                return

            if path == "/api/company/review":
                qs = parse_qs(parsed.query)
                comp = (qs.get("company") or [""])[0].strip()
                jid_raw = (qs.get("job_id") or [""])[0].strip()
                jid = int(jid_raw) if jid_raw.isdigit() else None
                self._send_json(state.run_company_check(comp, job_id=jid, external=False))
                return

            if path == "/api/company/reviews":
                self._send_json({"ok": True, "reviews": state.tracker().list_company_reviews()})
                return

            if path == "/api/analytics":
                self._send_json(state.tracker().analytics())
                return

            if path == "/api/tracker/events":
                try:
                    days = int((qs.get("days", ["14"])[0] or "14"))
                    limit = int((qs.get("limit", ["50"])[0] or "50"))
                    tr = state.tracker()
                    self._send_json(
                        {
                            "ok": True,
                            "unread": tr.count_unread_events(),
                            "events": tr.list_status_events(days=days, limit=limit),
                        }
                    )
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
                return

            if path == "/api/update/check":
                force = (qs.get("force", ["0"])[0] or "0") == "1"
                self._send_json(check_for_update(force=force))
                return

            if path == "/api/profile":
                if not state.config_path.is_file():
                    self._send_json({"error": "profile.json not found"}, HTTPStatus.NOT_FOUND)
                    return
                raw = json.loads(state.config_path.read_text(encoding="utf-8"))
                self._send_json(raw)
                return

            if path == "/api/jobs":
                status_filter = (qs.get("status", [""])[0] or "").strip() or None
                platform_filter = (qs.get("platform", [""])[0] or "").strip() or None
                query_text = (qs.get("q", [""])[0] or "").strip().lower()
                limit = int(qs.get("limit", ["200"])[0] or "200")
                tr = state.tracker()
                jobs = tr.list_jobs(status=status_filter, platform=platform_filter, limit=limit)
                twins = tr.cross_platform_map()
                exp_min = ""
                exp_max = ""
                pref_city = ""
                if state.config_path.is_file():
                    try:
                        cfg_now = load_config(state.config_path)
                        exp_min = cfg_now.candidate.expected_salary_idr
                        exp_max = cfg_now.candidate.expected_salary_max_idr
                        pref_city = cfg_now.candidate.city
                    except Exception:
                        pass
                items = []
                for j in jobs:
                    if query_text and query_text not in f"{j.title} {j.company} {j.location}".lower():
                        continue
                    sal_target = evaluate_salary_target(j.salary, exp_min, exp_max) if j.salary else {"status": "", "label": "", "delta_pct": 0}
                    eff_score = j.score
                    eff_reason = j.match_reason or ""
                    has_bonus_tag = any(t in eff_reason for t in ("local(+", "remote(+", "salary>target(+", "salary-ok(+"))
                    if not has_bonus_tag and j.status in ("new", "shortlisted"):
                        b_pts, b_tags = compute_preference_bonus(
                            j.location,
                            j.work_mode,
                            j.salary,
                            preferred_city=pref_city,
                            expected_min_idr=exp_min,
                            expected_max_idr=exp_max,
                        )
                        if b_pts > 0:
                            eff_score += b_pts
                            eff_reason = (f"{eff_reason}, " if eff_reason else "matched: ") + ", ".join(b_tags)
                    items.append(
                        {
                            "id": j.id,
                            "platform": j.platform,
                            "title": j.title,
                            "company": j.company,
                            "location": j.location,
                            "url": j.url,
                            "easy_apply": j.easy_apply,
                            "score": eff_score,
                            "match_reason": eff_reason,
                            "status": j.status,
                            "cv_used": j.cv_used,
                            "applied_at": j.applied_at,
                            "salary": j.salary,
                            "salary_target": sal_target,
                            "work_mode": j.work_mode,
                            "cross_platform": twins.get(j.id, []),
                            "notes": j.notes,
                            "interview_at": j.interview_at,
                            "interview_link": j.interview_link,
                            "hr_name": j.hr_name,
                            "portal_stage": j.portal_stage,
                            "last_synced_at": j.last_synced_at,
                            "has_description": bool(j.description),
                            "discovered_at": j.discovered_at,
                            "updated_at": j.updated_at,
                            "intel": _parse_intel_json(j.intel_json),
                        }
                    )
                self._send_json({"jobs": items})
                return

            if path == "/api/jobs/detail":
                try:
                    job_id = int(qs.get("id", ["0"])[0] or "0")
                except ValueError:
                    job_id = 0
                j = state.tracker().get_job(job_id)
                if not j:
                    self._send_json({"ok": False, "error": "Job not found"}, HTTPStatus.NOT_FOUND)
                    return
                cfg_now = load_config(state.config_path) if state.config_path.is_file() else None
                cv_text = state.get_cv_text(cfg_now, j.title) if cfg_now else ""
                gap = analyze_skill_gap(
                    cv_text,
                    j.title,
                    j.description or j.match_reason,
                    keyword_weights=cfg_now.filters.keyword_weights if cfg_now else None,
                )
                sal_target = (
                    evaluate_salary_target(
                        j.salary,
                        cfg_now.candidate.expected_salary_idr if cfg_now else "",
                        cfg_now.candidate.expected_salary_max_idr if cfg_now else "",
                    )
                    if j.salary
                    else {"status": "", "label": "", "delta_pct": 0}
                )
                self._send_json(
                    {
                        "ok": True,
                        "job": {
                            "id": j.id,
                            "platform": j.platform,
                            "title": j.title,
                            "company": j.company,
                            "location": j.location,
                            "url": j.url,
                            "status": j.status,
                            "score": j.score,
                            "match_reason": j.match_reason,
                            "salary": j.salary,
                            "salary_target": sal_target,
                            "work_mode": j.work_mode,
                            "cv_used": j.cv_used,
                            "applied_at": j.applied_at,
                            "discovered_at": j.discovered_at,
                            "notes": j.notes,
                            "description": j.description,
                            "intel": _parse_intel_json(j.intel_json),
                            "interview_at": j.interview_at,
                            "interview_link": j.interview_link,
                            "hr_name": j.hr_name,
                            "portal_stage": j.portal_stage,
                            "last_synced_at": j.last_synced_at,
                            "skill_gap": gap,
                        },
                    }
                )
                return

            if path == "/api/prefs":
                prefs = load_prefs(ROOT_DIR, state.active_profile_id())
                self._send_json({"ok": True, "prefs": {k: e.get("v") for k, e in prefs.items()}})
                return

            if path == "/api/cloud/status":
                auth_p = state.cloud_auth_path()
                auth = load_cloud_auth(auth_p)
                cid, _ = resolve_oauth_credentials(auth)
                port = self.server.server_port
                redirect_uri = f"http://127.0.0.1:{port}/api/auth/google/callback"
                connected = bool(auth.get("refresh_token") or auth.get("access_token"))
                cid_preview = (f"{cid[:12]}...{cid[-18:]}" if len(cid) > 34 else cid) if cid else ""
                self._send_json(
                    {
                        "ok": True,
                        "connected": connected,
                        "email": str(auth.get("email") or ""),
                        "name": str(auth.get("name") or ""),
                        "picture": str(auth.get("picture") or ""),
                        "has_client_id": bool(cid),
                        "client_id_preview": cid_preview,
                        "auto_sync": bool(auth.get("auto_sync", True)),
                        "last_sync_at": str(auth.get("last_sync_at") or ""),
                        "last_sync_summary": auth.get("last_sync_summary") or None,
                        "redirect_uri": redirect_uri,
                    }
                )
                return

            if path == "/api/auth/google/callback":
                import html as _html

                qs = parse_qs(parsed.query)
                err = (qs.get("error") or [""])[0]
                code = (qs.get("code") or [""])[0]
                st_tok = (qs.get("state") or [""])[0]

                def _send_callback_html(ok_flag: bool, title_txt: str, body_txt: str) -> None:
                    accent = "#10b981" if ok_flag else "#ef4444"
                    html_doc = (
                        "<!doctype html><html><head><meta charset='utf-8'>"
                        "<title>Job-Auto Studio · Google Sync</title>"
                        "<style>body{font-family:system-ui,-apple-system,sans-serif;background:#09090b;color:#f4f4f5;"
                        "display:flex;align-items:center;justify-content:center;min-height:100vh;margin:0;padding:20px}"
                        ".card{max-width:440px;background:#18181b;border:1px solid #27272a;border-radius:14px;padding:28px;text-align:center}"
                        f".dot{{width:12px;height:12px;border-radius:999px;background:{accent};display:inline-block;margin-right:8px}}"
                        "h1{font-size:18px;margin:0 0 10px}p{font-size:13px;color:#a1a1aa;line-height:1.6;margin:0 0 18px}"
                        "button{background:#fafafa;color:#09090b;border:none;border-radius:8px;padding:8px 16px;font-weight:600;cursor:pointer}"
                        "</style></head><body><div class='card'>"
                        f"<h1><span class='dot'></span>{_html.escape(title_txt)}</h1>"
                        f"<p>{_html.escape(body_txt)}</p>"
                        "<button onclick='window.close()'>Tutup Tab Ini</button>"
                        "</div></body></html>"
                    )
                    raw_h = html_doc.encode("utf-8")
                    self.send_response(HTTPStatus.OK if ok_flag else HTTPStatus.BAD_REQUEST)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(raw_h)))
                    self.end_headers()
                    self.wfile.write(raw_h)

                if err:
                    state.log("warn", f"Google OAuth dibatalkan: {err}")
                    _send_callback_html(False, "Login Google Dibatalkan", f"Google mengembalikan error: {err}")
                    return
                with state.lock:
                    pending = state.cloud_oauth_pending.pop(st_tok, None)
                if not pending or not code:
                    _send_callback_html(False, "Sesi OAuth Tidak Valid", "State OAuth tidak cocok atau sudah kedaluwarsa. Coba klik 'Sign in with Google' lagi dari Job-Auto Studio.")
                    return
                try:
                    cb_pid = str(pending.get("profile_id") or state.active_profile_id())
                    auth_p = state.cloud_auth_path(cb_pid)
                    auth = load_cloud_auth(auth_p)
                    cid, csec = resolve_oauth_credentials(auth)
                    tok = exchange_code_for_tokens(
                        code=code,
                        client_id=cid,
                        client_secret=csec,
                        redirect_uri=pending["redirect_uri"],
                        code_verifier=pending["code_verifier"],
                    )
                    uinfo = fetch_google_userinfo(str(tok.get("access_token") or ""))
                    auth["access_token"] = str(tok.get("access_token") or "")
                    if tok.get("refresh_token"):
                        auth["refresh_token"] = str(tok["refresh_token"])
                    auth["expires_at"] = int(tok.get("expires_at") or 0)
                    auth["email"] = uinfo.get("email") or ""
                    auth["name"] = uinfo.get("name") or ""
                    auth["picture"] = uinfo.get("picture") or ""
                    auth.setdefault("auto_sync", True)
                    save_cloud_auth(auth_p, auth)
                    state.log("ok", f"Google Drive Cloud Sync terhubung sebagai {auth['email'] or auth['name']}.")
                    # Kick off initial bidirectional pull+merge+push in background
                    threading.Thread(
                        target=lambda p=cb_pid: _run_initial_cloud_sync(state, profile_id=p),
                        daemon=True,
                    ).start()
                    _send_callback_html(
                        True,
                        "Google Drive Sync Terhubung!",
                        f"Akun {auth['email'] or auth['name']} berhasil terhubung ke Google Drive (appDataFolder privat). Data sedang disinkronkan di latar belakang — Anda bisa kembali ke Job-Auto Studio sekarang.",
                    )
                except Exception as exc:
                    state.log("error", f"Google OAuth token exchange gagal: {exc}")
                    _send_callback_html(False, "Gagal Menghubungkan Google", str(exc))
                return

            if path == "/api/backup/export":
                raw = export_workspace_zip(ROOT_DIR)
                fname = f"JobAutoStudio-Backup-{datetime.date.today().isoformat()}.zip"
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Disposition", f"attachment; filename={fname}")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return

            if path == "/api/export.csv":
                tmp_buf = io.StringIO()
                jobs = state.tracker().list_jobs(limit=10000)
                import csv

                writer = csv.writer(tmp_buf)
                writer.writerow(["id", "platform", "status", "score", "title", "company", "location", "work_mode", "salary", "url", "cv_used", "applied_at", "notes"])
                for j in jobs:
                    writer.writerow([j.id, j.platform, j.status, j.score, j.title, j.company, j.location, j.work_mode, j.salary, j.url, j.cv_used, j.applied_at, j.notes])
                raw = tmp_buf.getvalue().encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/csv; charset=utf-8")
                self.send_header("Content-Disposition", "attachment; filename=jobs.csv")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return

            self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            try:
                body = self._read_json()
            except Exception as exc:
                self._send_json({"error": f"Invalid JSON: {exc}"}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/cloud/config":
                auth_p = state.cloud_auth_path()
                auth = load_cloud_auth(auth_p)
                if "client_id" in body:
                    auth["client_id"] = str(body.get("client_id") or "").strip()
                if "client_secret" in body:
                    val = str(body.get("client_secret") or "").strip()
                    if val:
                        auth["client_secret"] = val
                    elif body.get("clear_secret"):
                        auth.pop("client_secret", None)
                if "auto_sync" in body:
                    auth["auto_sync"] = bool(body.get("auto_sync"))
                save_cloud_auth(auth_p, auth)
                cid, _ = resolve_oauth_credentials(auth)
                self._send_json({"ok": True, "has_client_id": bool(cid), "auto_sync": bool(auth.get("auto_sync", True))})
                return

            if path == "/api/cloud/auth/start":
                import secrets as _secrets

                auth_p = state.cloud_auth_path()
                auth = load_cloud_auth(auth_p)
                req_cid = str(body.get("client_id") or "").strip()
                req_csec = str(body.get("client_secret") or "").strip()
                if req_cid:
                    auth["client_id"] = req_cid
                if req_csec:
                    auth["client_secret"] = req_csec
                if req_cid or req_csec:
                    save_cloud_auth(auth_p, auth)
                cid, _ = resolve_oauth_credentials(auth)
                if not cid:
                    self._send_json(
                        {
                            "ok": False,
                            "error": "Masukkan Google OAuth Client ID (Desktop App) terlebih dahulu. Gratis 100% dari Google Cloud Console (APIs & Services → Credentials).",
                        },
                        HTTPStatus.BAD_REQUEST,
                    )
                    return
                verifier, challenge = generate_pkce_pair()
                st_tok = _secrets.token_urlsafe(24)
                port = self.server.server_port
                redirect_uri = f"http://127.0.0.1:{port}/api/auth/google/callback"
                with state.lock:
                    state.cloud_oauth_pending[st_tok] = {
                        "code_verifier": verifier,
                        "redirect_uri": redirect_uri,
                        "profile_id": state.active_profile_id(),
                    }
                auth_url = build_google_auth_url(
                    client_id=cid,
                    redirect_uri=redirect_uri,
                    state=st_tok,
                    code_challenge=challenge,
                )
                self._send_json({"ok": True, "auth_url": auth_url, "redirect_uri": redirect_uri})
                return

            if path == "/api/cloud/sync":
                try:
                    cur_pid = state.active_profile_id()
                    res = sync_with_google_drive(ROOT_DIR, state.cloud_auth_path(cur_pid), profile_id=cur_pid, wait_sec=20.0)
                    state.log(
                        "ok",
                        f"Google Drive Sync selesai: {res['total_jobs']} job · {res['size_kb']} KB "
                        f"(+{res['pulled_new_jobs']} baru, {res['merged_jobs']} merge, +{res['restored_resumes']} CV).",
                    )
                    state.process_mobile_remote_requests(cur_pid)
                    self._send_json(res)
                except CloudSyncBusy as exc:
                    self._send_json({"ok": False, "busy": True, "error": str(exc)}, HTTPStatus.CONFLICT)
                except Exception as exc:
                    state.log("warn", f"Google Drive Sync gagal: {exc}")
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
                return

            if path == "/api/prefs":
                vals = body.get("prefs") if isinstance(body.get("prefs"), dict) else {}
                set_prefs(ROOT_DIR, state.active_profile_id(), {str(k): v for k, v in list(vals.items())[:50]})
                self._send_json({"ok": True})
                return

            if path == "/api/cloud/disconnect":
                auth_p = state.cloud_auth_path()
                auth = load_cloud_auth(auth_p)
                for k in ("access_token", "refresh_token", "expires_at", "email", "name", "picture"):
                    auth.pop(k, None)
                save_cloud_auth(auth_p, auth)
                state.log("info", "Google Drive Cloud Sync diputuskan (data lokal tetap aman).")
                self._send_json({"ok": True})
                return

            if path in ("/api/brave", "/api/browser"):
                browser_name = str(body.get("browser", "chrome")).lower().strip() or "chrome"
                try:
                    url = state.launch_active_browser(browser_name, headless=False)
                    _, prof_dir, _ = state.active_browser_spec(browser_name)
                    state.log("ok", f"{browser_name.title()} CDP siap di {url} (profil: {prof_dir})")
                    self._send_json({"ok": True, "cdp_url": url, "browser": browser_name, "browser_profile_dir": prof_dir})
                except Exception as exc:
                    state.log("error", f"Gagal buka {browser_name.title()}: {exc}")
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
                return

            if path == "/api/browser/open-logins":
                portal_urls = {
                    "linkedin": "https://www.linkedin.com/login",
                    "jobstreet": "https://id.jobstreet.com/id/my-activity/applied-jobs",
                    "glints": "https://glints.com/id/login",
                    "dealls": "https://dealls.com/sign-in",
                    "kalibrr": "https://jobseeker.kalibrr.com/candidate/applications",
                    "indeed": "https://myjobs.indeed.com/applied",
                    "gmail": "https://mail.google.com/mail/u/0/",
                }
                requested = [str(p).lower().strip() for p in (body.get("portals") or list(portal_urls.keys()))]
                targets = [portal_urls[p] for p in requested if p in portal_urls]
                if not targets:
                    self._send_json({"ok": False, "error": "No valid portals"}, HTTPStatus.BAD_REQUEST)
                    return

                try:
                    from playwright.sync_api import sync_playwright

                    preferred = "brave" if ":9223" in (state.cdp_url or "") else "chrome"
                    cdp = state.resolve_active_cdp(preferred)
                    if not cdp or not is_cdp_alive(cdp, timeout=1.0):
                        cdp = state.launch_active_browser(preferred, headless=False)
                    if not is_cdp_alive(cdp, timeout=2.5):
                        raise RuntimeError("Chrome CDP gagal dibuka. Klik 'Launch Chrome' di pojok kanan atas.")
                    with sync_playwright() as p:
                        with open_context(p, headless=False, slow_mo=0, cdp_url=cdp) as (ctx, _):
                            for idx_u, u in enumerate(targets):
                                pg = ctx.new_page()
                                if idx_u == 0:
                                    set_browser_window_state(ctx, pg, "normal")
                                try:
                                    pg.goto(u, wait_until="domcontentloaded", timeout=15000)
                                except Exception:
                                    pass
                    state.log("ok", f"Membuka {len(targets)} tab login portal di Chrome. Silakan login 1x (session tersimpan permanen).")
                    self._send_json({"ok": True, "count": len(targets)})
                except Exception as exc:
                    state.log("error", f"Gagal buka tab login: {exc}")
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
                return

            if path == "/api/profile":
                try:
                    state.config_path.write_text(json.dumps(body, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                    load_config(state.config_path)
                    state.log("ok", "profile.json berhasil disimpan.")
                    self._send_json({"ok": True})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/browser/open-url":
                target_url = str(body.get("url") or "").strip()
                if not target_url or not target_url.lower().startswith(("http://", "https://")):
                    self._send_json({"ok": False, "error": "Invalid URL (must start with http:// or https://)"}, HTTPStatus.BAD_REQUEST)
                    return

                try:
                    from playwright.sync_api import sync_playwright

                    preferred = "brave" if ":9223" in (state.cdp_url or "") else "chrome"
                    cdp = state.resolve_active_cdp(preferred)
                    if not cdp or not is_cdp_alive(cdp, timeout=1.0):
                        cdp = state.launch_active_browser(preferred, headless=False)
                    if not is_cdp_alive(cdp, timeout=2.5):
                        raise RuntimeError("Chrome Job-Auto gagal dibuka. Klik 'Launch Chrome' di pojok kanan atas.")
                    with sync_playwright() as p:
                        browser = p.chromium.connect_over_cdp(cdp)
                        ctx = browser.contexts[0] if browser.contexts else browser.new_context()
                        page = ctx.new_page()
                        set_browser_window_state(ctx, page, "normal")
                        try:
                            page.bring_to_front()
                        except Exception:
                            pass
                        try:
                            page.goto(target_url, wait_until="domcontentloaded", timeout=20000)
                        except Exception:
                            pass
                    # On Windows, best-effort restore Chrome to foreground so the opened tab is immediately visible
                    if os.name == "nt":
                        try:
                            import ctypes

                            user32 = ctypes.windll.user32
                            found: list[int] = []

                            @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
                            def _enum_cb(hwnd: Any, _lp: Any) -> bool:
                                if user32.IsWindowVisible(hwnd):
                                    ln = user32.GetWindowTextLengthW(hwnd)
                                    if ln > 0:
                                        buf = ctypes.create_unicode_buffer(ln + 1)
                                        user32.GetWindowTextW(hwnd, buf, ln + 1)
                                        t_low = buf.value.lower()
                                        if ("google chrome" in t_low or "chrome" in t_low or "brave" in t_low) and "job-auto studio" not in t_low:
                                            found.append(int(hwnd))
                                return True

                            user32.EnumWindows(_enum_cb, 0)
                            if found:
                                user32.ShowWindow(found[0], 9)  # SW_RESTORE
                                user32.SetForegroundWindow(found[0])
                        except Exception:
                            pass
                    self._send_json({"ok": True, "url": target_url})
                except Exception as exc:
                    state.log("warn", f"Gagal membuka tab di Chrome Job-Auto: {exc}")
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
                return

            if path == "/api/hiring-posts":
                try:
                    cfg = load_config(state.config_path) if state.config_path.is_file() else None
                    req_kw = str(body.get("keyword") or "").strip()
                    kw = req_kw or (cfg.search.keywords[0] if cfg and cfg.search.keywords else "")
                    max_posts = max(5, min(25, int(body.get("max_posts") or 15)))
                    hp_pid = state.active_profile_id()
                    hp_browser = state.task_browser_name()
                    cdp, started_headless = ensure_task_cdp(
                        state.cdp_url,
                        browser=hp_browser,
                        headed=state.headed_mode,
                        profile_id=hp_pid,
                    )
                    if not cdp:
                        raise RuntimeError("Browser CDP tidak tersedia. Klik 'Launch Chrome' terlebih dahulu.")
                    try:
                        with open_task_browser(cdp, headed=state.headed_mode, spawned=started_headless) as tp:
                            posts, search_url, msg = scrape_linkedin_hiring_posts(
                                tp.new_page(),
                                kw,
                                max_posts=max_posts,
                            )
                    finally:
                        if started_headless:
                            stop_headless_cdp(hp_browser, profile_id=hp_pid)
                    state.log("ok", f"Hiring Posts Feed: {msg}")
                    self._send_json({"ok": True, "posts": posts, "keyword": kw, "search_url": search_url, "message": msg})
                except Exception as exc:
                    state.log("warn", f"Hiring Posts Feed gagal: {exc}")
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
                return

            if path == "/api/jobs/intel-batch":
                try:
                    raw_ids = body.get("job_ids")
                    job_ids = [int(x) for x in raw_ids] if isinstance(raw_ids, list) and raw_ids else None
                    limit_n = int(body.get("limit") or 10)
                    ok_b, msg_b, queued_n = state.start_batch_intel(
                        job_ids=job_ids,
                        limit=limit_n,
                        with_company=bool(body.get("with_company")),
                        scope="all" if body.get("scope") == "all" else "actionable",
                    )
                    self._send_json(
                        {"ok": ok_b, "message": msg_b, "queued": queued_n},
                        HTTPStatus.OK if ok_b else HTTPStatus.CONFLICT,
                    )
                except Exception as exc:
                    state.log("warn", f"Batch Intel gagal: {exc}")
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
                return

            if path == "/api/company/check":
                comp = str(body.get("company") or "").strip()
                jid = int(body.get("job_id") or 0) or None
                try:
                    out = state.run_company_check(comp, job_id=jid, external=True, force=bool(body.get("force")))
                    self._send_json(out)
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
                return

            if path == "/api/jobs/intel":
                job_id = int(body.get("job_id") or 0)
                tr = state.tracker()
                job = tr.get_job(job_id)
                if not job or not job.url:
                    self._send_json({"ok": False, "error": "Job not found"}, HTTPStatus.NOT_FOUND)
                    return
                if "/messaging/" in job.url or "?jobauto_sync=" in job.url:
                    self._send_json(
                        {
                            "ok": False,
                            "error": "Lowongan ini berasal dari DM LinkedIn / sinkronisasi portal tanpa URL halaman lowongan publik, jadi tidak ada metadata pelamar/JD untuk di-scan.",
                        },
                        HTTPStatus.BAD_REQUEST,
                    )
                    return
                try:
                    hp_pid = state.active_profile_id()
                    hp_browser = state.task_browser_name()
                    cdp, started_headless = ensure_task_cdp(
                        state.cdp_url,
                        browser=hp_browser,
                        headed=state.headed_mode,
                        profile_id=hp_pid,
                    )
                    if not cdp:
                        raise RuntimeError("Browser CDP tidak tersedia. Klik 'Launch Chrome' terlebih dahulu.")
                    try:
                        with open_task_browser(cdp, headed=state.headed_mode, spawned=started_headless) as tp:
                            intel_d, jd_snip = fetch_job_intel(tp.new_page(), job.url, timeout_ms=22000)
                    finally:
                        if started_headless:
                            stop_headless_cdp(hp_browser, profile_id=hp_pid)
                    blocked = str(intel_d.get("blocked_reason") or "")
                    old_desc_len = len(job.description or "")
                    jd_updated = bool(jd_snip and (old_desc_len == 0 or len(jd_snip) > old_desc_len + 30))
                    tr.update_job_intel(
                        job.id,
                        intel_d,
                        hidden_salary=str(intel_d.get("hidden_salary") or ""),
                        description=jd_snip,
                    )
                    found_parts: list[str] = []
                    if intel_d.get("signal_label"):
                        found_parts.append(str(intel_d["signal_label"]))
                    if intel_d.get("applicants_text"):
                        found_parts.append(str(intel_d["applicants_text"]))
                    if intel_d.get("posted_at"):
                        found_parts.append(f"Posted {intel_d['posted_at']}")
                    if intel_d.get("hidden_salary"):
                        found_parts.append(f"Gaji {intel_d['hidden_salary']}")
                    if intel_d.get("hr_active"):
                        found_parts.append(str(intel_d["hr_active"]))
                    if intel_d.get("hiring_manager_name"):
                        found_parts.append(f"HM: {intel_d['hiring_manager_name']}")
                    if jd_updated:
                        found_parts.append(f"JD {len(jd_snip)} karakter")
                    if blocked:
                        summary = f"Terblokir ({blocked})"
                        state.log("warn", f"Intel Job #{job.id}: {summary}")
                    elif found_parts:
                        summary = " · ".join(found_parts)
                        state.log("ok", f"Intel Job #{job.id} diperbarui: {summary}")
                    else:
                        summary = "Halaman terbuka tapi portal tidak menampilkan jumlah pelamar / gaji tersembunyi / Hiring Manager."
                        state.log("info", f"Intel Job #{job.id}: {summary}")
                    self._send_json(
                        {
                            "ok": True,
                            "intel": intel_d,
                            "blocked_reason": blocked,
                            "jd_updated": jd_updated,
                            "summary": summary,
                        }
                    )
                except Exception as exc:
                    state.log("warn", f"Fetch Intel Job #{job_id} gagal: {exc}")
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
                return

            if path == "/api/enrich/schedule":
                try:
                    state.configure_auto_enrich(int(body.get("interval_minutes") or 0))
                    self._send_json(
                        {
                            "ok": True,
                            "auto_enrich_minutes": state.auto_enrich_minutes,
                            "next_enrich_in_sec": max(0, int(state.next_enrich_ts - time.time())) if state.auto_enrich_minutes > 0 else 0,
                        }
                    )
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
                return

            if path == "/api/autowatch":
                mins = int(body.get("interval_minutes") or 0)
                plats = [str(p).lower() for p in (body.get("platforms") or []) if str(p).lower() in ADAPTERS]
                state.configure_autowatch(mins, plats or None)
                self._send_json({"ok": True, "auto_watch_minutes": state.auto_watch_minutes})
                return

            if path == "/api/apply-dock/dismiss":
                with state.lock:
                    state.active_apply = None
                self._send_json({"ok": True})
                return

            if path == "/api/search":
                platforms = [str(p).lower() for p in (body.get("platforms") or []) if str(p).lower() in ADAPTERS]
                if not platforms:
                    self._send_json({"ok": False, "error": "Pilih minimal 1 platform."}, HTTPStatus.BAD_REQUEST)
                    return
                raw_within = body.get("posted_within_minutes")
                within = int(raw_within) if raw_within not in (None, "", 0, "0") else None
                early = bool(body.get("early_applicant_only", False))
                workers = int(body.get("parallel_workers") or 3)
                headed = body.get("headed") if "headed" in body else None
                ok, msg = state.start_search(
                    platforms,
                    posted_within_minutes=within,
                    early_applicant_only=early,
                    parallel_workers=workers,
                    headed=headed,
                )
                self._send_json({"ok": ok, "message": msg}, HTTPStatus.OK if ok else HTTPStatus.CONFLICT)
                return

            if path == "/api/apply/prepare":
                job_id = body.get("job_id")
                if job_id is None:
                    # Pick top shortlisted or new job
                    tracker = state.tracker()
                    queued = tracker.list_jobs(status="shortlisted", limit=1) or tracker.list_jobs(status="new", limit=1)
                    if not queued:
                        self._send_json({"ok": False, "error": "Tidak ada lowongan 'shortlisted' atau 'new'."}, HTTPStatus.NOT_FOUND)
                        return
                    job_id = queued[0].id
                ok, msg = state.start_prepare_apply(int(job_id))
                self._send_json({"ok": ok, "message": msg, "job_id": int(job_id)}, HTTPStatus.OK if ok else HTTPStatus.CONFLICT)
                return

            if path == "/api/ui/mode":
                headed = bool(body.get("headed_mode", False))
                with state.lock:
                    state.headed_mode = headed
                state.log("info", f"Mode browser: {'Show Browser (Headed / Developer)' if headed else 'Background Headless (Default)'}.")
                self._send_json({"ok": True, "headed_mode": headed})
                return

            if path == "/api/sync/status":
                portals = [str(p).lower() for p in (body.get("portals") or list(SYNCABLE_PORTALS))]
                include_gmail = bool(body.get("include_gmail", True))
                include_linkedin_inbox = bool(body.get("include_linkedin_inbox", True))
                import_missing = bool(body.get("import_missing", True))
                full_history = bool(body.get("full_history", False))
                headed = body.get("headed") if "headed" in body else None
                ok, msg = state.start_sync_status(
                    portals,
                    include_gmail=include_gmail,
                    include_linkedin_inbox=include_linkedin_inbox,
                    import_missing=import_missing,
                    full_history=full_history,
                    headed=headed,
                )
                self._send_json({"ok": ok, "message": msg}, HTTPStatus.OK if ok else HTTPStatus.CONFLICT)
                return

            if path == "/api/sync/schedule":
                try:
                    mins = int(body.get("interval_minutes") or 0)
                    raw_p = body.get("portals")
                    plats = [str(p).lower() for p in raw_p if str(p).lower() in SYNCABLE_PORTALS] if isinstance(raw_p, list) else None
                    inc_g = bool(body["include_gmail"]) if "include_gmail" in body else None
                    inc_li = bool(body["include_linkedin_inbox"]) if "include_linkedin_inbox" in body else None
                    state.configure_auto_sync_status(
                        mins,
                        portals=plats,
                        include_gmail=inc_g,
                        include_linkedin_inbox=inc_li,
                    )
                    self._send_json(
                        {
                            "ok": True,
                            "auto_sync_minutes": state.auto_sync_minutes,
                            "next_sync_in_sec": max(0, int(state.next_sync_ts - time.time())) if state.auto_sync_minutes > 0 else 0,
                        }
                    )
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
                return

            if path == "/api/tracker/events/seen":
                try:
                    raw_ids = body.get("event_ids")
                    ev_ids = [int(x) for x in raw_ids] if isinstance(raw_ids, list) and raw_ids else None
                    marked = state.tracker().mark_events_seen(ev_ids)
                    self._send_json({"ok": True, "marked": marked, "unread": state.tracker().count_unread_events()})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
                return

            if path == "/api/tracker/archive-ghosted":
                try:
                    min_days = int(body.get("min_days") or 30)
                    archived = state.tracker().archive_ghosted_applied(min_days=min_days)
                    if archived > 0:
                        state.log("ok", f"{archived} lamaran ghosted (>{min_days} hari) berhasil diarsipkan.")
                        state.trigger_cloud_auto_sync_if_enabled()
                    self._send_json({"ok": True, "archived": archived})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
                return

            if path == "/api/reachouts/import":
                sender = str(body.get("sender") or "").strip()
                snippet = str(body.get("snippet") or "").strip()
                full_msg = str(body.get("full_message") or snippet).strip()
                url = str(body.get("url") or "https://www.linkedin.com/messaging/").strip()
                category = str(body.get("category") or "reachout").strip().lower()
                company = str(body.get("company") or "").strip()
                agency_note = str(body.get("agency_note") or "").strip()
                role = str(body.get("role") or "").strip()
                hr_headline = str(body.get("hr_headline") or "").strip()
                hr_profile_url = str(body.get("hr_profile_url") or "").strip()
                location = str(body.get("location") or "").strip() or "LinkedIn Inbox"
                work_mode = str(body.get("work_mode") or "").strip()
                salary = str(body.get("salary") or "").strip()
                website = str(body.get("company_website") or "").strip()
                if not sender:
                    self._send_json({"ok": False, "error": "Sender is required"}, HTTPStatus.BAD_REQUEST)
                    return
                tracker = state.tracker()
                ext_id = "li-dm-" + re.sub(r"[^a-z0-9]+", "-", f"{sender}-{company or role or snippet[:24]}".lower()).strip("-")[:48]
                final_title = role or f"LinkedIn HR Reach-Out ({sender})"
                final_company = (f"{company} ({agency_note})" if (company and agency_note) else company) or sender
                hr_label = f"{sender} ({hr_headline})" if hr_headline else sender
                note_lines = [f"HR: {hr_label}"]
                if hr_profile_url:
                    note_lines.append(f"HR LinkedIn: {hr_profile_url}")
                if website:
                    note_lines.append(f"Website: {website}")
                note_lines.append(f"DM: {full_msg[:300]}")
                _, job_id = tracker.upsert_job(
                    platform="linkedin",
                    external_id=ext_id,
                    title=final_title,
                    company=final_company,
                    location=location,
                    url=url,
                    easy_apply=False,
                    score=10,
                    match_reason="LinkedIn HR Reach-Out",
                    salary=salary,
                    work_mode=work_mode,
                    description=full_msg[:1500],
                )
                target_status = "interview" if category == "interview" else ("offer" if category == "offer" else "shortlisted")
                tracker.update_status(job_id, target_status, notes=" | ".join(note_lines)[:500])
                tracker.update_job_details(job_id, hr_name=hr_label[:120])
                # Mark this reachout as tracked in the persisted JSON list too
                ro_list = state.load_reachouts()
                ro_id = str(body.get("id") or "")
                changed = False
                for ro in ro_list:
                    if (ro_id and ro.get("id") == ro_id) or (ro.get("sender") == sender and ro.get("url") == url):
                        ro["tracked_job_id"] = job_id
                        ro["tracked_status"] = target_status
                        changed = True
                if changed:
                    state.save_reachouts(ro_list)
                state.log("ok", f"Reach-out LinkedIn ({final_title} @ {final_company}) ditambahkan ke Job Tracker (#{job_id}, {target_status}).")
                self._send_json({"ok": True, "job_id": job_id, "status": target_status, "title": final_title, "company": final_company})
                return

            if path == "/api/search/stop":
                ok, msg = state.request_stop()
                self._send_json({"ok": ok, "message": msg})
                return

            if path == "/api/apply/reprefill":
                ok, msg = state.start_reprefill()
                self._send_json({"ok": ok, "message": msg}, HTTPStatus.OK if ok else HTTPStatus.CONFLICT)
                return

            if path == "/api/jobs/bulk-mark":
                job_ids = body.get("job_ids") or []
                new_status = str(body.get("status", "")).strip().lower()
                if new_status not in VALID_STATUSES:
                    self._send_json({"ok": False, "error": f"Invalid status {new_status}"}, HTTPStatus.BAD_REQUEST)
                    return
                updated = state.tracker().bulk_update_status([int(x) for x in job_ids], new_status)
                state.log("ok", f"{updated} lowongan ditandai sebagai '{new_status}'.")
                self._send_json({"ok": True, "updated": updated})
                return

            if path == "/api/jobs/mark":
                job_id = int(body.get("job_id", 0))
                new_status = str(body.get("status", "")).strip().lower()
                notes = body.get("notes")
                cv_used = body.get("cv_used")
                if new_status not in VALID_STATUSES:
                    self._send_json({"ok": False, "error": f"Invalid status {new_status}"}, HTTPStatus.BAD_REQUEST)
                    return
                with state.lock:
                    closed_url = None
                    if state.active_apply and state.active_apply.get("job_id") == job_id:
                        if not cv_used:
                            cv_used = state.active_apply.get("cv_used") or None
                        closed_url = state.active_apply.get("url")
                state.tracker().update_status(job_id, new_status, notes=notes, cv_used=cv_used)
                with state.lock:
                    if state.active_apply and state.active_apply.get("job_id") == job_id:
                        state.active_apply = None
                if closed_url and new_status in ("applied", "skipped", "failed") and body.get("close_tab", True):
                    state.close_tab_async(str(closed_url))
                state.log("ok", f"Job #{job_id} ditandai sebagai '{new_status}'.")
                self._send_json({"ok": True})
                return

            if path == "/api/jobs/detail":
                try:
                    job_id = int(body.get("job_id") or 0)
                    if job_id <= 0:
                        self._send_json({"ok": False, "error": "Invalid job_id"}, HTTPStatus.BAD_REQUEST)
                        return
                    state.tracker().update_job_details(
                        job_id,
                        notes=body.get("notes") if "notes" in body else None,
                        interview_at=body.get("interview_at") if "interview_at" in body else None,
                        interview_link=body.get("interview_link") if "interview_link" in body else None,
                        hr_name=body.get("hr_name") if "hr_name" in body else None,
                        description=body.get("description") if "description" in body else None,
                        status=body.get("status") if body.get("status") in VALID_STATUSES else None,
                    )
                    state.log("ok", f"Detail Job #{job_id} diperbarui.")
                    self._send_json({"ok": True})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/ai/generate":
                try:
                    job_id = int(body.get("job_id") or 0)
                    mode = str(body.get("mode") or "cover_letter").strip().lower()
                    question = str(body.get("question") or "").strip()
                    jd_override = str(body.get("jd_text") or "").strip()
                    j = state.tracker().get_job(job_id) if job_id > 0 else None
                    cfg_now = load_config(state.config_path)
                    title = j.title if j else str(body.get("title") or "Target Role")
                    comp = j.company if j else str(body.get("company") or "Company")
                    jd_txt = jd_override or (j.description if j and j.description else (j.match_reason if j else ""))
                    cv_txt = state.get_cv_text(cfg_now, title)
                    res = generate_application_text(
                        mode,
                        job_title=title,
                        company=comp,
                        cfg=cfg_now,
                        cv_text=cv_txt,
                        jd_text=jd_txt,
                        question=question,
                        ai_cfg=cfg_now.ai,
                    )
                    self._send_json(res)
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/company/unblock":
                company = str(body.get("company") or "").strip().lower()
                if not company:
                    self._send_json({"ok": False, "error": "Company name required"}, HTTPStatus.BAD_REQUEST)
                    return
                try:
                    cfg_raw = json.loads(state.config_path.read_text(encoding="utf-8"))
                    flt = cfg_raw.setdefault("filters", {})
                    excl = [str(c).strip() for c in (flt.get("exclude_companies") or []) if str(c).strip().lower() != company]
                    flt["exclude_companies"] = excl
                    state.config_path.write_text(json.dumps(cfg_raw, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                    state.log("info", f"Perusahaan '{company}' dihapus dari blacklist.")
                    self._send_json({"ok": True, "exclude_companies": excl})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/profile/filters":
                try:
                    cfg_raw = json.loads(state.config_path.read_text(encoding="utf-8"))
                    srch = cfg_raw.setdefault("search", {})
                    flt = cfg_raw.setdefault("filters", {})
                    if "keywords" in body and isinstance(body["keywords"], list):
                        srch["keywords"] = [str(k).strip() for k in body["keywords"] if str(k).strip()]
                    if "locations" in body and isinstance(body["locations"], list):
                        srch["locations"] = [str(l).strip() for l in body["locations"] if str(l).strip()]
                    if "exclude_title_keywords" in body and isinstance(body["exclude_title_keywords"], list):
                        flt["exclude_title_keywords"] = [str(k).strip().lower() for k in body["exclude_title_keywords"] if str(k).strip()]
                    if "exclude_companies" in body and isinstance(body["exclude_companies"], list):
                        flt["exclude_companies"] = [str(c).strip().lower() for c in body["exclude_companies"] if str(c).strip()]
                    if "min_score" in body:
                        flt["min_score"] = max(0, int(body["min_score"] or 0))
                    if "ai" in body and isinstance(body["ai"], dict):
                        ai_old = cfg_raw.setdefault("ai", {})
                        ai_in = body["ai"]
                        ai_old["provider"] = str(ai_in.get("provider") or ai_old.get("provider") or "offline").strip().lower()
                        ai_old["model"] = str(ai_in.get("model") or "").strip()
                        ai_old["base_url"] = str(ai_in.get("base_url") or "").strip()
                        if str(ai_in.get("api_key") or "").strip():
                            ai_old["api_key"] = str(ai_in["api_key"]).strip()
                        elif ai_in.get("clear_key"):
                            ai_old["api_key"] = ""
                    if "telegram" in body and isinstance(body["telegram"], dict):
                        tg_old = cfg_raw.setdefault("telegram", {})
                        tg_in = body["telegram"]
                        tg_old["enabled"] = bool(tg_in.get("enabled", tg_old.get("enabled", False)))
                        tg_old["chat_id"] = str(tg_in.get("chat_id") or "").strip()
                        tg_old["min_score"] = max(1, int(tg_in.get("min_score") or 5))
                        if str(tg_in.get("bot_token") or "").strip():
                            tg_old["bot_token"] = str(tg_in["bot_token"]).strip()
                        elif tg_in.get("clear_token"):
                            tg_old["bot_token"] = ""
                    state.config_path.write_text(json.dumps(cfg_raw, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                    load_config(state.config_path)
                    state.log("ok", "Pengaturan filter, AI, & notifikasi berhasil disimpan.")
                    self._send_json({"ok": True})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/telegram/test":
                try:
                    cfg_now = load_config(state.config_path)
                    token = str(body.get("bot_token") or cfg_now.telegram.get("bot_token") or "").strip()
                    chat_id = str(body.get("chat_id") or cfg_now.telegram.get("chat_id") or "").strip()
                    ok, msg = send_telegram_message(
                        token,
                        chat_id,
                        f"<b>Job-Auto Studio v{APP_VERSION}</b>\nTelegram alert connected! Profil aktif: <i>{cfg_now.candidate.full_name or 'Default'}</i>.",
                    )
                    state.log("ok" if ok else "warn", msg)
                    self._send_json({"ok": ok, "message": msg}, HTTPStatus.OK if ok else HTTPStatus.BAD_REQUEST)
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/open-data-dir":
                try:
                    ROOT_DIR.mkdir(parents=True, exist_ok=True)
                    if sys.platform == "win32":
                        os.startfile(str(ROOT_DIR))  # type: ignore[attr-defined]
                    elif sys.platform == "darwin":
                        subprocess.Popen(["open", str(ROOT_DIR)])
                    else:
                        subprocess.Popen(["xdg-open", str(ROOT_DIR)])
                    self._send_json({"ok": True, "path": str(ROOT_DIR)})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/backup/import":
                try:
                    b64 = str(body.get("content_base64") or "").strip()
                    if not b64:
                        self._send_json({"ok": False, "error": "File backup ZIP kosong."}, HTTPStatus.BAD_REQUEST)
                        return
                    counts = import_workspace_zip(ROOT_DIR, base64.b64decode(b64))
                    state.log(
                        "ok",
                        f"Backup direstore: {counts['profiles']} profil, {counts['resumes']} CV, {counts['databases']} database.",
                    )
                    self._send_json({"ok": True, "counts": counts})
                except Exception as exc:
                    state.log("error", f"Restore backup gagal: {exc}")
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/company/block":
                company = str(body.get("company") or "").strip()
                if not company:
                    self._send_json({"ok": False, "error": "Company name required"}, HTTPStatus.BAD_REQUEST)
                    return
                try:
                    cfg_raw = json.loads(state.config_path.read_text(encoding="utf-8"))
                    flt = cfg_raw.setdefault("filters", {})
                    excl = [str(c).strip() for c in (flt.get("exclude_companies") or []) if str(c).strip()]
                    if company.lower() not in [c.lower() for c in excl]:
                        excl.append(company.lower())
                        flt["exclude_companies"] = excl
                        state.config_path.write_text(json.dumps(cfg_raw, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                    skipped = state.tracker().skip_company(company)
                    state.log("warn", f"Perusahaan '{company}' diblokir ({skipped} lowongan di-skip).")
                    self._send_json({"ok": True, "skipped": skipped})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/profile/qa":
                q_key = str(body.get("question_key") or "").strip().lower()
                ans = str(body.get("answer") or "").strip()
                if not q_key or not ans:
                    self._send_json({"ok": False, "error": "Question keyword and answer required"}, HTTPStatus.BAD_REQUEST)
                    return
                try:
                    cfg_raw = json.loads(state.config_path.read_text(encoding="utf-8"))
                    qa = cfg_raw.setdefault("screening_answers", {})
                    qa[q_key] = ans
                    state.config_path.write_text(json.dumps(cfg_raw, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                    state.log("ok", f"Q&A baru disimpan: '{q_key}' -> '{ans}'")
                    if body.get("re_prefill") and state.active_apply and not state.busy:
                        state.start_reprefill()
                    self._send_json({"ok": True})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/update/install":
                ok, msg = install_update()
                self._send_json({"ok": ok, "message": msg}, HTTPStatus.OK if ok else HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/profile/create":
                label = str(body.get("label") or "").strip()
                cv_name = str(body.get("cv_filename") or "").strip()
                cv_b64 = str(body.get("cv_base64") or "").strip()
                if not label and not cv_b64:
                    self._send_json({"ok": False, "error": "Isi nama profil atau pilih file CV PDF."}, HTTPStatus.BAD_REQUEST)
                    return
                ok, msg, pid = state.create_profile(label or Path(cv_name).stem, cv_filename=cv_name, cv_base64=cv_b64)
                self._send_json({"ok": ok, "message": msg, "profile_id": pid}, HTTPStatus.OK if ok else HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/profile/switch":
                pid = str(body.get("profile_id") or "").strip()
                ok, msg = state.switch_profile(pid)
                self._send_json({"ok": ok, "message": msg}, HTTPStatus.OK if ok else HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/profile/delete":
                pid = str(body.get("profile_id") or "").strip()
                ok, msg = state.delete_profile(pid)
                self._send_json({"ok": ok, "message": msg}, HTTPStatus.OK if ok else HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/profile/quick":
                try:
                    cfg_raw = json.loads(state.config_path.read_text(encoding="utf-8"))
                    cand = cfg_raw.setdefault("candidate", {})
                    srch = cfg_raw.setdefault("search", {})
                    flt = cfg_raw.setdefault("filters", {})
                    if "full_name" in body:
                        full = str(body["full_name"]).strip()
                        cand["full_name"] = full
                        if full:
                            parts = full.split()
                            cand["first_name"] = parts[0]
                            cand["last_name"] = " ".join(parts[1:])
                    for str_key in ("email", "phone", "city", "linkedin_url", "portfolio_url", "cover_note"):
                        if str_key in body:
                            cand[str_key] = str(body[str_key]).strip()
                    if "current_salary_idr" in body:
                        cand["current_salary_idr"] = re.sub(r"\D", "", str(body["current_salary_idr"]))
                    if "expected_salary_idr" in body:
                        cand["expected_salary_idr"] = re.sub(r"\D", "", str(body["expected_salary_idr"]))
                    if "expected_salary_max_idr" in body:
                        cand["expected_salary_max_idr"] = re.sub(r"\D", "", str(body["expected_salary_max_idr"]))
                    if "notice_period_days" in body:
                        cand["notice_period_days"] = str(body["notice_period_days"]).strip()
                    if "years_of_experience" in body:
                        cand["years_of_experience"] = str(body["years_of_experience"]).strip()
                    if "keywords" in body:
                        srch["keywords"] = [k.strip() for k in body["keywords"] if str(k).strip()]
                    if "locations" in body:
                        srch["locations"] = [l.strip() for l in body["locations"] if str(l).strip()]
                    if "exclude_companies" in body:
                        flt["exclude_companies"] = [c.strip().lower() for c in body["exclude_companies"] if str(c).strip()]
                    if "screening_answers" in body and isinstance(body["screening_answers"], dict):
                        cfg_raw["screening_answers"] = {
                            str(k).strip().lower(): str(v).strip()
                            for k, v in body["screening_answers"].items()
                            if str(k).strip()
                        }
                    state.config_path.write_text(json.dumps(cfg_raw, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                    load_config(state.config_path)
                    state.log("ok", "Pengaturan profil & pencarian berhasil disimpan.")
                    self._send_json({"ok": True})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/resumes/upload":
                try:
                    raw_name = str(body.get("filename") or "resume.pdf").strip()
                    safe_name = re.sub(r"[^a-zA-Z0-9._-]+", "-", Path(raw_name).name).strip("-") or "resume.pdf"
                    b64 = str(body.get("content_base64") or "").strip()
                    slot = str(body.get("slot") or "default").strip().lower()
                    if not b64:
                        self._send_json({"ok": False, "error": "File kosong."}, HTTPStatus.BAD_REQUEST)
                        return
                    file_bytes = base64.b64decode(b64)
                    resumes_dir = ROOT_DIR / "resumes"
                    resumes_dir.mkdir(parents=True, exist_ok=True)
                    dest = resumes_dir / safe_name
                    dest.write_bytes(file_bytes)

                    cfg_raw = json.loads(state.config_path.read_text(encoding="utf-8"))
                    cand = cfg_raw.setdefault("candidate", {})
                    auto_configured = False
                    auto_roles: list[str] = []

                    # Auto-extract CV & generate profile when uploading Default CV onto a fresh/placeholder profile (or when requested)
                    cur_name = str(cand.get("full_name") or "").strip().lower()
                    is_placeholder = cur_name in ("", "your full name")
                    should_auto = bool(body.get("auto_configure")) or (slot == "default" and is_placeholder)

                    if slot == "default":
                        cand["resume_path"] = str(dest)
                        if should_auto and safe_name.lower().endswith(".pdf"):
                            cv_text = extract_pdf_text(dest)
                            if cv_text.strip():
                                cfg_raw = build_profile_from_cv_text(
                                    cv_text,
                                    resume_path=str(dest),
                                    existing_profile=cfg_raw,
                                )
                                auto_configured = True
                                auto_roles = cfg_raw.get("search", {}).get("keywords", [])
                    else:
                        rbk = cand.setdefault("resume_by_keyword", {})
                        for kw in [k.strip().lower() for k in slot.split(",") if k.strip()]:
                            rbk[kw] = str(dest)

                    state.config_path.write_text(json.dumps(cfg_raw, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                    if auto_configured:
                        state.log("ok", f"CV '{safe_name}' dianalisis otomatis -> role: {', '.join(auto_roles)}")
                    else:
                        state.log("ok", f"CV '{safe_name}' berhasil diupload untuk slot '{slot}'.")
                    self._send_json(
                        {
                            "ok": True,
                            "path": str(dest),
                            "name": safe_name,
                            "auto_configured": auto_configured,
                            "detected_keywords": auto_roles,
                        }
                    )
                except Exception as exc:
                    state.log("error", f"Upload CV gagal: {exc}")
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/resumes/parse":
                try:
                    cfg_raw = json.loads(state.config_path.read_text(encoding="utf-8"))
                    resume_str = str(cfg_raw.get("candidate", {}).get("resume_path") or "").strip()
                    if not resume_str:
                        self._send_json({"ok": False, "error": "Upload Default CV PDF terlebih dahulu."}, HTTPStatus.BAD_REQUEST)
                        return
                    rpath = Path(resume_str)
                    if not rpath.is_absolute():
                        rpath = ROOT_DIR / rpath
                    if not rpath.is_file():
                        self._send_json({"ok": False, "error": f"File CV tidak ditemukan: {rpath.name}"}, HTTPStatus.NOT_FOUND)
                        return
                    cv_text = extract_pdf_text(rpath)
                    if not cv_text.strip():
                        self._send_json({"ok": False, "error": "Teks PDF tidak terbaca (mungkin hasil scan gambar)."}, HTTPStatus.BAD_REQUEST)
                        return
                    new_cfg = build_profile_from_cv_text(cv_text, resume_path=str(rpath), existing_profile=cfg_raw)
                    state.config_path.write_text(json.dumps(new_cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                    roles = new_cfg.get("search", {}).get("keywords", [])
                    state.log("ok", f"Profil & keyword diperbarui otomatis dari CV -> {', '.join(roles)}")
                    self._send_json({"ok": True, "detected_keywords": roles, "full_name": new_cfg["candidate"]["full_name"]})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/resumes/delete-rule":
                try:
                    slot = str(body.get("slot") or "").strip().lower()
                    cfg_raw = json.loads(state.config_path.read_text(encoding="utf-8"))
                    rbk = cfg_raw.get("candidate", {}).get("resume_by_keyword", {})
                    if slot in rbk:
                        del rbk[slot]
                        state.config_path.write_text(json.dumps(cfg_raw, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                        state.log("info", f"Rule CV untuk keyword '{slot}' dihapus.")
                    self._send_json({"ok": True})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/reset-db":
                try:
                    import shutil as _shutil

                    scope = str(body.get("scope") or "all").strip().lower()
                    if scope not in ("search", "sync", "all"):
                        scope = "all"
                    tr = state.tracker()
                    db_file = Path(tr.db_path)
                    # Always save an automatic timestamped safety backup before resetting
                    if db_file.is_file():
                        bdir = DATA_DIR / "backups"
                        bdir.mkdir(parents=True, exist_ok=True)
                        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
                        _shutil.copy2(db_file, bdir / f"{db_file.stem}_pre_reset_{scope}_{ts}.db")
                    deleted_n = 0
                    # Tombstones first, so other devices' next cloud sync drops these rows instead of restoring them
                    t_where = {
                        "search": "status IN ('new', 'shortlisted', 'skipped', 'failed')",
                        "sync": "status IN ('applied', 'interview', 'offer', 'rejected', 'archived')",
                    }.get(scope, "1=1")
                    t_pid = state.active_profile_id()
                    with tr._connect() as conn:
                        t_jobs = [job_sync_key(dict(r)) for r in conn.execute(f"SELECT platform, external_id, url FROM jobs WHERE {t_where}")]
                        t_evs = [] if scope == "search" else [r[0] for r in conn.execute("SELECT uuid FROM status_events")]
                        t_revs = [r[0] for r in conn.execute("SELECT company_key FROM company_reviews")] if scope == "all" else []
                    # Scoped tombstones: another device only drops its copy while it still has a status in this set
                    # (a job applied there but still 'new' here survives a search reset)
                    t_statuses = {
                        "search": ["new", "shortlisted", "skipped", "failed"],
                        "sync": ["applied", "interview", "offer", "rejected", "archived"],
                    }.get(scope)
                    record_deletions(ROOT_DIR, t_pid, "job", t_jobs, statuses=t_statuses)
                    record_deletions(ROOT_DIR, t_pid, "event", t_evs)
                    record_deletions(ROOT_DIR, t_pid, "review", t_revs)
                    if scope != "search":
                        record_deletions(ROOT_DIR, t_pid, "reachout", [reachout_key(m) for m in state.load_reachouts()])
                    if scope == "search":
                        with tr._connect() as conn:
                            cur = conn.execute(
                                "DELETE FROM jobs WHERE status IN ('new', 'shortlisted', 'skipped', 'failed')"
                            )
                            deleted_n = int(cur.rowcount or 0)
                        state.log("warn", f"Reset Search Queue selesai ({deleted_n} lowongan search dihapus; riwayat lamaran tetap aman).")
                    elif scope == "sync":
                        with tr._connect() as conn:
                            cur = conn.execute(
                                "DELETE FROM jobs WHERE status IN ('applied', 'interview', 'offer', 'rejected', 'archived')"
                            )
                            deleted_n = int(cur.rowcount or 0)
                            conn.execute("DELETE FROM status_events")
                        # Write [] (not unlink): the empty file is still synced so other devices apply reach-out tombstones
                        state._reachouts_path().write_text("[]", encoding="utf-8")
                        with state.lock:
                            state.last_sync_summary = None
                        state.log("warn", f"Reset Sync Portal & Riwayat Lamaran selesai ({deleted_n} riwayat dihapus; hasil search tetap aman).")
                    else:
                        if db_file.is_file():
                            db_file.unlink()
                        state.tracker()
                        state._reachouts_path().write_text("[]", encoding="utf-8")
                        with state.lock:
                            state.active_apply = None
                            state.last_sync_summary = None
                        state.log("warn", f"Database profil '{state.active_profile_id()}' di-reset penuh (kosong; backup tersimpan di data/backups/).")
                    self._send_json({"ok": True, "scope": scope, "deleted": deleted_n})
                except Exception as exc:
                    state.log("error", f"Reset DB gagal: {exc}")
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
                return

            self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)

    return StudioHandler


def _bind_studio_server(host: str, preferred_port: int, state: StudioState) -> ThreadingHTTPServer:
    """Bind Studio HTTP server with automatic fallback if preferred_port is reserved/in-use (prevents WinError 10013)."""
    handler = make_handler(state)
    candidates = [*range(preferred_port, preferred_port + 25), 0]
    last_err: Exception | None = None
    for p in candidates:
        try:
            return ThreadingHTTPServer((host, p), handler)
        except OSError as exc:
            last_err = exc
            continue
    raise RuntimeError(f"Could not bind local server: {last_err}")


def run_studio(
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    config_path: Path | str = DEFAULT_PROFILE_PATH,
    db_path: Path | str | None = None,
    cdp_url: str | None = None,
) -> None:
    if Path(config_path).resolve() == DEFAULT_PROFILE_PATH.resolve():
        ensure_default_profile(DEFAULT_PROFILE_PATH)
    state = StudioState(config_path=config_path, db_path=db_path, cdp_url=cdp_url)
    state.start_autowatch_daemon()
    server = _bind_studio_server(host, port, state)
    actual_port = server.server_address[1]
    state.log("info", f"Job-Auto Studio aktif di http://{host}:{actual_port}")
    print(f"Job-Auto Studio UI running at: http://{host}:{actual_port}")
    print("Buka URL di atas di browser Windows kamu (tekan Ctrl+C untuk berhenti).")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStudio stopped.")
    finally:
        server.server_close()


def _find_app_shell_exe() -> Path | None:
    if sys.platform == "win32":
        local_app = os.environ.get("LOCALAPPDATA", "")
        candidates = [
            Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
            Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
            Path(local_app) / r"Google\Chrome\Application\chrome.exe",
            Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
            Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
        ]
    else:
        candidates = [
            Path("/mnt/c/Program Files/Google/Chrome/Application/chrome.exe"),
            Path("/mnt/c/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"),
        ]
    for p in candidates:
        if p.is_file():
            return p
    return None


def _is_studio_already_running(url: str) -> bool:
    try:
        with urllib.request.urlopen(url + "/api/status", timeout=0.8) as resp:
            return resp.status == 200
    except Exception:
        return False


def run_desktop_app(
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    config_path: Path | str = DEFAULT_PROFILE_PATH,
    db_path: Path | str | None = None,
    cdp_url: str | None = None,
) -> None:
    """Launch Studio as a standalone frameless desktop app window (Chrome/Edge --app mode)."""
    if Path(config_path).resolve() == DEFAULT_PROFILE_PATH.resolve():
        ensure_default_profile(DEFAULT_PROFILE_PATH)

    state = StudioState(config_path=config_path, db_path=db_path, cdp_url=cdp_url)
    state.start_autowatch_daemon()
    server = _bind_studio_server(host, port, state)
    actual_port = server.server_address[1]
    app_url = f"http://{host}:{actual_port}"
    state.log("info", f"Job-Auto Desktop aktif di {app_url}")
    threading.Thread(target=server.serve_forever, daemon=True).start()

    shell_exe = _find_app_shell_exe()
    if shell_exe:
        if sys.platform == "win32":
            shell_dir = str(Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "JobAutoStudioWindow")
        else:
            win_user = "Public"
            try:
                out = subprocess.check_output(["cmd.exe", "/c", "echo", "%USERNAME%"], stderr=subprocess.DEVNULL, text=True, timeout=4).strip()
                if out and "%" not in out:
                    win_user = out
            except Exception:
                pass
            shell_dir = f"C:\\Users\\{win_user}\\AppData\\Local\\JobAutoStudioWindow"

        t0 = time.monotonic()
        proc = subprocess.Popen(
            [
                str(shell_exe),
                f"--app={app_url}",
                f"--user-data-dir={shell_dir}",
                "--window-size=1320,860",
                "--no-first-run",
                "--no-default-browser-check",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            proc.wait()
            # Chrome/Edge singleton handoff: if another app window was already open on the same
            # --user-data-dir (e.g. during Update & Restart), the launcher process exits in <4s
            # while the new window is still loading. Keep the server alive until the UI stops pinging.
            if (time.monotonic() - t0) < 4.0:
                deadline = time.time() + 25.0
                while True:
                    time.sleep(1.5)
                    now = time.time()
                    if state.last_client_ping > 0:
                        if (now - state.last_client_ping) > 12.0:
                            break
                    elif now > deadline:
                        break
        except KeyboardInterrupt:
            pass
        finally:
            if server is not None:
                server.shutdown()
                server.server_close()
    else:
        webbrowser.open(app_url)
        if server is not None:
            try:
                while True:
                    time.sleep(1)
            except KeyboardInterrupt:
                server.shutdown()
                server.server_close()
