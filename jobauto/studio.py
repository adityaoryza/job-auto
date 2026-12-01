"""Local web Studio UI server for job-auto (stdlib ThreadingHTTPServer, zero extra deps)."""
from __future__ import annotations

import base64
import datetime
import io
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from . import APP_VERSION
from .browser import DEFAULT_CDP_URL, detect_active_browser, is_cdp_alive, launch_windows_browser, open_context, resolve_cdp_url
from .config import BUNDLE_DIR, DATA_DIR, DEFAULT_DB_PATH, DEFAULT_PROFILE_PATH, EXAMPLE_PROFILE_PATH, EVIDENCE_DIR, ROOT_DIR, ensure_default_profile, load_config
from .cv_parser import build_profile_from_cv_text, extract_pdf_text
from .platforms import ADAPTERS, get_adapter
from .platforms.base import prefill_common_fields, scan_jd_highlights
from .scoring import evaluate_job, extract_salary, extract_work_mode
from .session import auth_path
from .tracker import VALID_STATUSES, JobTracker
from .updater import check_for_update, install_update

UI_HTML_PATH = BUNDLE_DIR / "jobauto" / "studio_ui.html"
if not UI_HTML_PATH.is_file():
    UI_HTML_PATH = Path(__file__).resolve().parent / "studio_ui.html"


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
        self.alert_seq: int = 0
        self.last_alert: dict[str, Any] | None = None

    def configure_autowatch(self, interval_minutes: int, platforms: list[str] | None = None) -> None:
        mins = max(0, int(interval_minutes))
        with self.lock:
            self.auto_watch_minutes = mins
            if platforms:
                self.auto_watch_platforms = [p for p in platforms if p in ADAPTERS]
            self.next_watch_ts = (time.time() + mins * 60) if mins > 0 else 0.0
        if mins > 0:
            self.log("ok", f"Auto-watch aktif setiap {mins} menit ({', '.join(self.auto_watch_platforms)}).")
        else:
            self.log("info", "Auto-watch dimatikan.")

    def start_autowatch_daemon(self) -> None:
        def _loop() -> None:
            while True:
                time.sleep(5)
                should_run = False
                plats: list[str] = []
                mins = 0
                with self.lock:
                    if self.auto_watch_minutes > 0 and not self.busy and time.time() >= self.next_watch_ts:
                        mins = self.auto_watch_minutes
                        plats = list(self.auto_watch_platforms) or ["linkedin"]
                        self.next_watch_ts = time.time() + mins * 60
                        should_run = True
                if should_run:
                    self.log("info", f"Auto-watch menjalankan scan terjadwal ({mins}m)...")
                    self.start_search(
                        plats,
                        posted_within_minutes=max(60, mins * 2),
                        early_applicant_only=True,
                    )

        threading.Thread(target=_loop, daemon=True).start()

    def tracker(self) -> JobTracker:
        return JobTracker(self.db_path)

    def log(self, level: str, message: str) -> None:
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        with self.lock:
            self.logs.append({"ts": ts, "level": level, "message": message})
            if len(self.logs) > 250:
                self.logs = self.logs[-250:]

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

    def switch_profile(self, profile_id: str) -> tuple[bool, str]:
        with self.lock:
            if self.busy:
                return False, f"Sedang berjalan: {self.current_task}"
        target = next((p for p in self.list_profiles() if p["id"] == profile_id), None)
        if not target:
            return False, f"Profile '{profile_id}' tidak ditemukan."
        with self.lock:
            self.config_path = Path(target["config_path"])
            self.db_path = Path(target["db_path"])
            self.active_apply = None
        self.log("ok", f"Pindah ke profil: {target['label']} ({profile_id})")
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
                    "exclude_companies": cfg.filters.exclude_companies,
                    "screening_answers": cfg.screening_answers,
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

        if self.cdp_url and is_cdp_alive(self.cdp_url, timeout=0.6):
            cdp_alive = True
            target_cdp = self.cdp_url
            active_browser = "brave" if ":9223" in target_cdp else "chrome"
        else:
            active_browser, detected_url = detect_active_browser()
            cdp_alive = bool(detected_url)
            target_cdp = detected_url or self.cdp_url or DEFAULT_CDP_URL
        with self.lock:
            return {
                "version": APP_VERSION,
                "busy": self.busy,
                "current_task": self.current_task,
                "progress": self.progress,
                "cdp_url": target_cdp,
                "cdp_alive": cdp_alive,
                "active_browser": active_browser,
                "config_exists": cfg_ok,
                "active_profile_id": self.active_profile_id(),
                "available_profiles": self.list_profiles(),
                "profile": profile_summary,
                "resumes": resumes_status,
                "stats": stats,
                "platforms": sorted(ADAPTERS),
                "auto_watch_minutes": self.auto_watch_minutes,
                "next_watch_in_sec": max(0, int(self.next_watch_ts - time.time())) if self.auto_watch_minutes > 0 else 0,
                "last_alert": self.last_alert,
                "active_apply": self.active_apply,
                "logs": self.logs[-80:],
            }

    def request_stop(self) -> tuple[bool, str]:
        with self.lock:
            if not self.busy:
                return False, "Tidak ada proses yang sedang berjalan."
            self.stop_event.set()
        self.log("warn", "Stop diminta — berhenti setelah query saat ini selesai...")
        return True, "Stopping search..."

    def start_search(
        self,
        platforms: list[str],
        *,
        posted_within_minutes: int | None = None,
        early_applicant_only: bool = False,
    ) -> tuple[bool, str]:
        with self.lock:
            if self.busy:
                return False, f"Already running: {self.current_task}"
            self.busy = True
            self.stop_event.clear()
            self.current_task = f"Searching {', '.join(platforms)}"
            self.progress = {"done": 0, "total": 0}

        def _worker() -> None:
            try:
                from playwright.sync_api import sync_playwright

                cfg = load_config(self.config_path)
                tracker = self.tracker()
                active_cdp = resolve_cdp_url(self.cdp_url)
                within = posted_within_minutes if posted_within_minutes is not None else cfg.search.posted_within_minutes
                early = early_applicant_only or cfg.search.early_applicant_only
                if not active_cdp:
                    self.log("warn", "Browser CDP tidak terdeteksi. Menggunakan Chromium bawaan.")
                else:
                    self.log("info", f"Terhubung ke browser via CDP ({active_cdp})")
                if within or early:
                    parts = []
                    if within:
                        parts.append(f"posted <= {within}m")
                    if early:
                        parts.append("under 10 applicants")
                    self.log("info", "Filter freshness aktif: " + ", ".join(parts))

                keywords = cfg.search.keywords or ["Software Engineer"]
                locations = cfg.search.locations or [""]
                total_queries = len(platforms) * len(keywords) * len(locations)
                done_queries = 0
                with self.lock:
                    self.progress = {"done": 0, "total": total_queries}

                evidence_dir = EVIDENCE_DIR / f"{datetime.date.today().isoformat()}-search"
                evidence_dir.mkdir(parents=True, exist_ok=True)
                total_new = 0
                total_found = 0
                errors = 0
                stopped_early = False
                best_new: tuple[int, str, str] | None = None

                with sync_playwright() as p:
                    for plat in platforms:
                        if self.stop_event.is_set():
                            stopped_early = True
                            break
                        adapter = get_adapter(plat)
                        session_file = auth_path(plat)
                        storage = str(session_file) if (not active_cdp and session_file.is_file()) else None
                        with open_context(
                            p,
                            headless=False if active_cdp else True,
                            slow_mo=200 if active_cdp else 0,
                            storage_state=storage,
                            cdp_url=active_cdp,
                        ) as (ctx, is_cdp):
                            page = ctx.new_page()
                            for kw in keywords:
                                if self.stop_event.is_set():
                                    stopped_early = True
                                    break
                                for loc in locations:
                                    if self.stop_event.is_set():
                                        stopped_early = True
                                        break
                                    label = f"{plat} | {kw} @ {loc or 'any'}"
                                    self.log("info", f"[{done_queries + 1}/{total_queries}] Searching {label}...")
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
                                        total_found += len(listings)
                                        new_c = 0
                                        acc_c = 0
                                        for item in listings:
                                            match = evaluate_job(
                                                item.title,
                                                item.company,
                                                item.location,
                                                item.snippet,
                                                cfg.filters,
                                                remote_only=cfg.search.remote_only,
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
                                                salary=extract_salary(item.snippet),
                                                work_mode=extract_work_mode(item.location, item.snippet),
                                            )
                                            if is_new:
                                                new_c += 1
                                                if best_new is None or match.score > best_new[0]:
                                                    best_new = (match.score, item.title, item.company)
                                        total_new += new_c
                                        self.log("ok", f"{label}: {len(listings)} found, {acc_c} matched, {new_c} new")
                                    except Exception as exc:
                                        errors += 1
                                        msg = str(exc).splitlines()[0]
                                        self.log("warn", f"{label}: {msg}")
                                        try:
                                            page.screenshot(
                                                path=str(evidence_dir / f"fail-{plat}-{errors:02d}.png"),
                                                timeout=8000,
                                            )
                                        except Exception:
                                            pass
                                        page.close(run_before_unload=False)
                                        page = ctx.new_page()
                                    done_queries += 1
                                    with self.lock:
                                        self.progress = {"done": done_queries, "total": total_queries}
                            if is_cdp:
                                page.close(run_before_unload=False)

                if total_new > 0 and best_new is not None:
                    with self.lock:
                        self.alert_seq += 1
                        self.last_alert = {
                            "seq": self.alert_seq,
                            "new_count": total_new,
                            "top_score": best_new[0],
                            "top_title": best_new[1],
                            "top_company": best_new[2],
                        }
                prefix = "Search dihentikan" if stopped_early else "Search selesai"
                self.log("ok", f"{prefix}: {total_found} ditemukan, {total_new} baru disimpan, {errors} error ({done_queries}/{total_queries} query).")
            except Exception as exc:
                self.log("error", f"Search gagal: {exc}")
            finally:
                with self.lock:
                    self.busy = False
                    self.current_task = ""
                    self.progress = None
                    self.stop_event.clear()

        threading.Thread(target=_worker, daemon=True).start()
        return True, "Search started"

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
                active_cdp = resolve_cdp_url(self.cdp_url)
                if not active_cdp:
                    raise RuntimeError(
                        "Brave CDP belum aktif. Klik 'Step 1: Launch Brave' dulu supaya tab apply tetap terbuka untuk kamu review."
                    )

                self.log("info", f"Membuka Job #{job.id} ({job.title} @ {job.company}) di browser...")
                with sync_playwright() as p:
                    browser = p.chromium.connect_over_cdp(active_cdp)
                    ctx = browser.contexts[0] if browser.contexts else browser.new_context()
                    page = ctx.new_page()
                    report = adapter.prepare_application(page, job.url, cfg)
                    highlights = scan_jd_highlights(page)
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
                        "blocker": report.blocker,
                        "notes": report.notes,
                    }
                if report.blocker:
                    self.log("warn", f"Job #{job.id} butuh tindakan manual: {report.blocker}")
                else:
                    fields_txt = ", ".join(report.filled_fields) if report.filled_fields else "tidak ada field baru"
                    self.log("ok", f"Job #{job.id} siap direview di Brave (pre-filled: {fields_txt}). Klik Submit di Brave lalu tandai statusnya.")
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
                active_cdp = resolve_cdp_url(self.cdp_url)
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

                active_cdp = resolve_cdp_url(self.cdp_url)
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
                html = UI_HTML_PATH.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html)))
                self.end_headers()
                self.wfile.write(html)
                return

            if path == "/api/status":
                self._send_json(state.snapshot_status())
                return

            if path == "/api/analytics":
                self._send_json(state.tracker().analytics())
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
                items = []
                for j in jobs:
                    if query_text and query_text not in f"{j.title} {j.company} {j.location}".lower():
                        continue
                    items.append(
                        {
                            "id": j.id,
                            "platform": j.platform,
                            "title": j.title,
                            "company": j.company,
                            "location": j.location,
                            "url": j.url,
                            "easy_apply": j.easy_apply,
                            "score": j.score,
                            "match_reason": j.match_reason,
                            "status": j.status,
                            "cv_used": j.cv_used,
                            "applied_at": j.applied_at,
                            "salary": j.salary,
                            "work_mode": j.work_mode,
                            "cross_platform": twins.get(j.id, []),
                            "notes": j.notes,
                            "discovered_at": j.discovered_at,
                        }
                    )
                self._send_json({"jobs": items})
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

            if path in ("/api/brave", "/api/browser"):
                browser_name = str(body.get("browser", "chrome")).lower().strip() or "chrome"
                try:
                    url = launch_windows_browser(browser_name)
                    state.cdp_url = url
                    state.log("ok", f"{browser_name.title()} CDP siap di {url}")
                    self._send_json({"ok": True, "cdp_url": url, "browser": browser_name})
                except Exception as exc:
                    state.log("error", f"Gagal buka {browser_name.title()}: {exc}")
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

            if path == "/api/autowatch":
                mins = int(body.get("interval_minutes") or 0)
                plats = [str(p).lower() for p in (body.get("platforms") or []) if str(p).lower() in ADAPTERS]
                state.configure_autowatch(mins, plats or None)
                self._send_json({"ok": True, "auto_watch_minutes": state.auto_watch_minutes})
                return

            if path == "/api/search":
                platforms = [str(p).lower() for p in (body.get("platforms") or []) if str(p).lower() in ADAPTERS]
                if not platforms:
                    self._send_json({"ok": False, "error": "Pilih minimal 1 platform."}, HTTPStatus.BAD_REQUEST)
                    return
                raw_within = body.get("posted_within_minutes")
                within = int(raw_within) if raw_within not in (None, "", 0, "0") else None
                early = bool(body.get("early_applicant_only", False))
                ok, msg = state.start_search(
                    platforms,
                    posted_within_minutes=within,
                    early_applicant_only=early,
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
                db_file = state.tracker().db_path
                if db_file.is_file():
                    db_file.unlink()
                state.tracker()
                with state.lock:
                    state.active_apply = None
                state.log("warn", "Database lowongan di-reset (kosong).")
                self._send_json({"ok": True})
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
