"""Offline unit tests for job-auto (no browser or network required)."""
from __future__ import annotations

import atexit
import os
import shutil
import tempfile

# Tests must never write into the real data/ dir (studio.log, device.json, reset backups):
# jobauto.config resolves ROOT_DIR from JOBAUTO_DATA_DIR at import time, so set it before any jobauto import.
if not os.environ.get("JOBAUTO_TEST_DATA_DIR"):
    os.environ["JOBAUTO_TEST_DATA_DIR"] = os.environ["JOBAUTO_DATA_DIR"] = tempfile.mkdtemp(prefix="jobauto-test-")
    atexit.register(shutil.rmtree, os.environ["JOBAUTO_TEST_DATA_DIR"], True)

import base64
import datetime
import io
import json
import shutil
import tempfile
import threading
import unittest
import urllib.request
import zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path

from jobauto.config import AppConfig, FilterConfig, load_config
from jobauto.cv_parser import build_profile_from_cv_text
from jobauto.platforms import ADAPTERS, get_adapter
from jobauto.platforms.ats import _parse_ats_url, _unwrap_ddg_href
from jobauto.scoring import evaluate_job, evaluate_salary_target, extract_salary, extract_work_mode, parse_salary_idr
from jobauto.studio import StudioState, make_handler
from jobauto.tracker import JobTracker, role_company_fingerprint
from jobauto.updater import _parse_ver

REPO_ROOT = Path(__file__).resolve().parent.parent
EXAMPLE_CONFIG = REPO_ROOT / "profile.example.json"


class TestConfigAndScoring(unittest.TestCase):
    def test_example_config_loads(self) -> None:
        cfg = load_config(EXAMPLE_CONFIG)
        self.assertIsInstance(cfg, AppConfig)
        self.assertTrue(cfg.search.keywords)
        self.assertTrue(bool(cfg.candidate.resolved_cover_note("Any Role")))

    def test_cv_parser_multi_industry(self) -> None:
        tech_cv = """
        Jane Doe
        jane@example.com | +6281234567890 | linkedin.com/in/janedoe | github.com/janedoe | Yogyakarta, Indonesia
        Odoo ERP Developer with 2.5+ years building Odoo v17, OWL framework, Python, PostgreSQL, and REST APIs.
        GPA: 3.90/4.0
        """
        tech_prof = build_profile_from_cv_text(tech_cv, resume_path="resumes/jane.pdf")
        self.assertEqual(tech_prof["candidate"]["full_name"], "Jane Doe")
        self.assertEqual(tech_prof["candidate"]["email"], "jane@example.com")
        self.assertEqual(tech_prof["candidate"]["city"], "Yogyakarta")
        self.assertIn("Odoo Developer", tech_prof["search"]["keywords"])
        self.assertEqual(tech_prof["screening_answers"]["gpa"], "3.90")

        cs_cv = """
        Sarah Example
        sarah@example.com | +628112233445 | linkedin.com/in/sarahexample | Yogyakarta, Indonesia
        Graduate in English Education with experience as Customer Service Agent at Concentrix,
        English to Indonesian translation, teaching assistant, and content creation for social media.
        """
        cs_prof = build_profile_from_cv_text(cs_cv, resume_path="resumes/sarah.pdf")
        self.assertEqual(cs_prof["candidate"]["full_name"], "Sarah Example")
        kws = cs_prof["search"]["keywords"]
        self.assertTrue(any(k in kws for k in ("Customer Service", "English Translator", "English Teacher")))
        # Non-tech profile automatically excludes developer/programmer noise
        self.assertIn("software engineer", cs_prof["filters"]["exclude_title_keywords"])

    def test_weighted_word_boundary_scoring(self) -> None:
        flt = FilterConfig(
            must_include_any=["odoo", "erp", "python", "backend"],
            keyword_weights={"odoo": 5, "python": 3, "erp": 3, "backend": 2},
            exclude_title_keywords=["intern", "qa", "java"],
            exclude_companies=["badcorp"],
            allowed_locations=["indonesia", "remote", "singapore"],
            min_score=2,
        )
        res = evaluate_job("Odoo Developer", "GoodCo", "Remote", "Python PostgreSQL", flt, remote_only=True)
        self.assertTrue(res.accepted)
        self.assertEqual(res.score, 8)

        # Word boundary prevents 'erp' matching company 'eRpay' and 'java' blocking 'JavaScript'
        res_erpay = evaluate_job("JavaScript Backend Developer", "eRpay", "Jakarta, Indonesia", "Node.js", flt)
        self.assertTrue(res_erpay.accepted)
        self.assertEqual(res_erpay.score, 2)

        # Exclusions
        self.assertFalse(evaluate_job("QA Intern", "GoodCo", "Remote", "Python", flt).accepted)
        self.assertFalse(evaluate_job("Python Developer", "BadCorp", "Remote", "Python", flt).accepted)
        self.assertFalse(evaluate_job("Python Developer", "GoodCo", "Riyadh, Saudi Arabia", "Onsite", flt).accepted)

        # Location + salary preference bonus (applied only after min_score passes)
        res_bonus = evaluate_job(
            "Backend Engineer Python",
            "Cyber Olympus",
            "Kab. Sleman, DI Yogyakarta, Indonesia",
            "Python Rp 20-22jt",
            flt,
            preferred_city="Yogyakarta",
            salary_text="Rp 20-22jt",
            expected_min_idr="9000000",
            expected_max_idr="12000000",
        )
        self.assertTrue(res_bonus.accepted)
        self.assertEqual(res_bonus.score, 10)  # python(+3) + backend(+2) + local(+2) + salary>target(+3)
        self.assertIn("local(+2)", res_bonus.reason)
        self.assertIn("salary>target(+3)", res_bonus.reason)

        # Unrelated role must NOT pass min_score via salary/remote bonus
        res_unrelated = evaluate_job(
            "Office Driver",
            "GoodCo",
            "Remote",
            "Rp 20-22jt",
            flt,
            preferred_city="Yogyakarta",
            salary_text="Rp 20-22jt",
            expected_min_idr="9000000",
            expected_max_idr="12000000",
        )
        self.assertFalse(res_unrelated.accepted)

    def test_salary_and_work_mode_extraction(self) -> None:
        self.assertIn("12.000.000", extract_salary("Odoo Dev Rp 12.000.000 - Rp 18.000.000 / bulan"))
        self.assertIn("$4,000", extract_salary("Remote Engineer $4,000 - $6,000 / mo"))
        self.assertEqual(extract_salary("No salary mentioned here"), "")
        self.assertEqual(extract_work_mode("Jakarta", "Work from home / Remote"), "remote")
        self.assertEqual(extract_work_mode("Jakarta (Hybrid)", ""), "hybrid")
        self.assertEqual(extract_work_mode("Yogyakarta", "Onsite WFO"), "onsite")
        self.assertEqual(parse_salary_idr("Rp 5.000.000 - Rp 7.000.000 per month"), (5_000_000, 7_000_000))
        sal_eval = evaluate_salary_target("Rp 5.000.000 - Rp 7.000.000 per month", "9.000.000", "12.000.000")
        self.assertEqual(sal_eval["status"], "below")
        self.assertGreater(_parse_ver("v1.2.1"), _parse_ver("1.2.0"))


class TestPlatformUrls(unittest.TestCase):
    def test_all_adapters_build_valid_urls(self) -> None:
        for name in sorted(ADAPTERS):
            adapter = get_adapter(name)
            url = adapter.build_search_url(
                "Odoo Developer",
                "Jakarta",
                remote_only=True,
                easy_apply_only=True,
                posted_within_minutes=60,
                early_applicant_only=True,
            )
            self.assertTrue(url.startswith("https://"), f"{name}: {url}")
            if name == "linkedin":
                self.assertIn("f_TPR=r3600", url)
                self.assertIn("f_EA=true", url)
                self.assertIn("sortBy=DD", url)
            elif name == "jobstreet":
                self.assertIn("daterange=1", url)
            elif name == "indeed":
                self.assertIn("fromage=1", url)
            elif name == "glints":
                self.assertIn("sortBy=LATEST", url)
            elif name == "ats":
                self.assertIn("greenhouse.io", url)
                self.assertIn("df=d", url)
            elif name == "dealls":
                self.assertIn("dealls.com/loker", url)
                self.assertIn("sortParam=publishedAt", url)
            elif name == "remoteok":
                self.assertIn("remoteok.com/remote-", url)

    def test_ats_url_helpers(self) -> None:
        ddg = "https://duckduckgo.com/l/?uddg=https%3A%2F%2Fboards.greenhouse.io%2Facme%2Fjobs%2F49102"
        clean = _unwrap_ddg_href(ddg)
        self.assertEqual(clean, "https://boards.greenhouse.io/acme/jobs/49102")
        self.assertEqual(_parse_ats_url(clean), ("Acme", "gh-acme-49102"))
        self.assertEqual(
            _parse_ats_url("https://jobs.lever.co/stripe/9f8c12a0-1234-5678"),
            ("Stripe", "lever-stripe-9f8c12a0-123"),
        )


class TestTrackerAndStudioApi(unittest.TestCase):
    def test_tracker_dedupe_lifecycle_and_block(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "jobs.db"
            csv_out = Path(tmp) / "jobs.csv"
            tr = JobTracker(db)

            new1, id1 = tr.upsert_job(
                platform="linkedin",
                external_id="1001",
                title="Odoo Developer",
                company="Acme",
                location="Remote",
                url="https://www.linkedin.com/jobs/view/1001/#top",
                score=8,
            )
            new2, id2 = tr.upsert_job(
                platform="linkedin",
                external_id="1001",
                title="Odoo Developer",
                company="Acme",
                location="Remote",
                url="https://www.linkedin.com/jobs/view/1001/",
                score=8,
            )
            self.assertTrue(new1)
            self.assertFalse(new2)
            self.assertEqual(id1, id2)

            tr.update_status(id1, "applied", notes="sent via studio", cv_used="cv-odoo.pdf")
            job = tr.get_job(id1)
            self.assertIsNotNone(job)
            assert job is not None
            self.assertEqual(job.status, "applied")
            self.assertEqual(job.cv_used, "cv-odoo.pdf")
            self.assertTrue(bool(job.applied_at))
            self.assertEqual(tr.stats()["applied_today"], 1)

            _, id3 = tr.upsert_job(
                platform="glints",
                external_id="2002",
                title="Backend Engineer",
                company="SpamAgency",
                location="Jakarta",
                url="https://glints.com/id/opportunities/jobs/2002",
                score=5,
            )
            self.assertEqual(tr.skip_company("SpamAgency"), 1)
            self.assertEqual(tr.get_job(id3).status, "skipped")

            # Cross-platform twin detection + auto-skip when applied
            self.assertEqual(
                role_company_fingerprint("Jr. Fullstack Developer", "PT. SIGMA GLOBAL TEKNOLOGI (SIGMATECH)"),
                role_company_fingerprint("Jr Fullstack Developer", "PT Sigma Global Teknologi"),
            )
            _, twin_a = tr.upsert_job(
                platform="jobstreet",
                external_id="s1",
                title="Jr. Fullstack Developer",
                company="PT. SIGMA GLOBAL TEKNOLOGI (SIGMATECH)",
                location="Jakarta",
                url="https://id.jobstreet.com/job/9991",
                score=9,
            )
            _, twin_b = tr.upsert_job(
                platform="glints",
                external_id="s2",
                title="Jr Fullstack Developer",
                company="PT Sigma Global Teknologi",
                location="Jakarta",
                url="https://glints.com/id/opportunities/jobs/9992",
                score=9,
            )
            self.assertIn("also on glints", tr.cross_platform_map()[twin_a])
            tr.update_status(twin_a, "applied")
            self.assertEqual(tr.get_job(twin_b).status, "skipped")
            self.assertIn("applied on jobstreet", tr.cross_platform_map()[twin_b])

            tr.export_csv(csv_out)
            csv_text = csv_out.read_text(encoding="utf-8")
            self.assertIn("cv-odoo.pdf", csv_text)
            self.assertIn("Acme", csv_text)

    def test_studio_http_endpoints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "profile.json"
            shutil.copy(EXAMPLE_CONFIG, cfg)
            db = Path(tmp) / "jobs.db"
            tr = JobTracker(db)
            _, jid = tr.upsert_job(
                platform="glints",
                external_id="3003",
                title="Python Developer",
                company="BlockMe",
                location="Remote",
                url="https://example.com/3003",
                score=6,
            )

            st = StudioState(cfg, db, None)
            srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(st))
            port = srv.server_address[1]
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                html = urllib.request.urlopen(f"http://127.0.0.1:{port}/").read().decode("utf-8")
                self.assertIn("Job-Auto Studio", html)

                status = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status").read().decode())
                self.assertEqual(status["stats"]["total"], 1)

                # Block company
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/company/block",
                    data=json.dumps({"company": "BlockMe"}).encode(),
                    headers={"Content-Type": "application/json"},
                )
                res = json.loads(urllib.request.urlopen(req).read().decode())
                self.assertTrue(res["ok"])
                self.assertEqual(tr.get_job(jid).status, "skipped")

                # Quick profile update
                req2 = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/profile/quick",
                    data=json.dumps({"expected_salary_idr": "18000000", "notice_period_days": "14"}).encode(),
                    headers={"Content-Type": "application/json"},
                )
                res2 = json.loads(urllib.request.urlopen(req2).read().decode())
                self.assertTrue(res2["ok"])
                self.assertEqual(json.loads(cfg.read_text(encoding="utf-8"))["candidate"]["expected_salary_idr"], "18000000")

                # Dynamic CV upload (cleaned up after check)
                req3 = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/resumes/upload",
                    data=json.dumps(
                        {
                            "filename": "unittest-dummy.pdf",
                            "content_base64": base64.b64encode(b"%PDF-1.4 dummy").decode(),
                            "slot": "default",
                        }
                    ).encode(),
                    headers={"Content-Type": "application/json"},
                )
                res3 = json.loads(urllib.request.urlopen(req3).read().decode())
                self.assertTrue(res3["ok"])
                Path(res3["path"]).unlink(missing_ok=True)

                # Auto-watch endpoint
                req4 = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/autowatch",
                    data=json.dumps({"interval_minutes": 60, "platforms": ["linkedin", "ats"]}).encode(),
                    headers={"Content-Type": "application/json"},
                )
                res4 = json.loads(urllib.request.urlopen(req4).read().decode())
                self.assertTrue(res4["ok"])
                self.assertEqual(res4["auto_watch_minutes"], 60)

                # Teach Q&A + Analytics endpoints
                req5 = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/profile/qa",
                    data=json.dumps({"question_key": "timezone", "answer": "Flexible"}).encode(),
                    headers={"Content-Type": "application/json"},
                )
                res5 = json.loads(urllib.request.urlopen(req5).read().decode())
                self.assertTrue(res5["ok"])
                self.assertEqual(json.loads(cfg.read_text(encoding="utf-8"))["screening_answers"]["timezone"], "Flexible")

                an = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/analytics").read().decode())
                self.assertIn("by_platform", an)
                self.assertIn("by_cv", an)

                # Job detail GET + POST (interview schedule, notes, JD) + skill gap
                req_det = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/jobs/detail",
                    data=json.dumps(
                        {
                            "job_id": jid,
                            "status": "interview",
                            "interview_at": "2026-12-05T10:00",
                            "hr_name": "Rina HR",
                            "interview_link": "https://meet.google.com/abc-defg-hij",
                            "notes": "Technical round",
                            "description": "Looking for Python, PostgreSQL, Docker, and Kubernetes experience.",
                        }
                    ).encode(),
                    headers={"Content-Type": "application/json"},
                )
                self.assertTrue(json.loads(urllib.request.urlopen(req_det).read().decode())["ok"])
                det = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/jobs/detail?id={jid}").read().decode())
                self.assertEqual(det["job"]["hr_name"], "Rina HR")
                self.assertEqual(det["job"]["interview_at"], "2026-12-05T10:00")
                self.assertIn("skill_gap", det["job"])

                # Offline Smart Writing Assistant endpoint
                req_ai = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/ai/generate",
                    data=json.dumps({"job_id": jid, "mode": "cover_letter"}).encode(),
                    headers={"Content-Type": "application/json"},
                )
                ai_res = json.loads(urllib.request.urlopen(req_ai).read().decode())
                self.assertTrue(ai_res["ok"])
                self.assertEqual(ai_res["engine"], "offline")
                self.assertIn("Python Developer", ai_res["text"])

                # Visual filters + company unblock
                req_flt = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/profile/filters",
                    data=json.dumps({"exclude_title_keywords": ["intern", "sales"], "min_score": 3}).encode(),
                    headers={"Content-Type": "application/json"},
                )
                self.assertTrue(json.loads(urllib.request.urlopen(req_flt).read().decode())["ok"])
                req_unb = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/company/unblock",
                    data=json.dumps({"company": "BlockMe"}).encode(),
                    headers={"Content-Type": "application/json"},
                )
                self.assertTrue(json.loads(urllib.request.urlopen(req_unb).read().decode())["ok"])

                # Test POST /api/reachouts/import end-to-end
                req_ro = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/reachouts/import",
                    data=json.dumps({
                        "sender": "Rachel Odelia",
                        "company": "Sociolla",
                        "role": "Odoo Developer",
                        "location": "Puri, West Jakarta",
                        "work_mode": "onsite",
                        "category": "reachout",
                        "url": "https://www.linkedin.com/messaging/thread/2-test/",
                        "full_message": "Hi, looking for Odoo Developer at Sociolla.",
                    }).encode(),
                    headers={"Content-Type": "application/json"},
                )
                ro_res = json.loads(urllib.request.urlopen(req_ro).read().decode())
                self.assertTrue(ro_res["ok"])
                self.assertGreater(int(ro_res["job_id"]), 0)
                self.assertEqual(ro_res["status"], "shortlisted")
                self.assertEqual(ro_res["company"], "Sociolla")
            finally:
                srv.shutdown()
                srv.server_close()
                srv.server_close()

    def test_v130_salary_target_skill_gap_backup_and_migration(self) -> None:
        from jobauto.ai_helper import analyze_skill_gap, generate_application_text
        from jobauto.backup import export_workspace_zip, import_workspace_zip
        from jobauto.config import migrate_legacy_install_data
        from jobauto.scoring import evaluate_salary_target

        # Salary vs target
        above = evaluate_salary_target("Rp 15 - 20 juta/bulan", "10000000")
        self.assertEqual(above["status"], "above")
        in_r = evaluate_salary_target("Rp 8 - 12 jt", "10000000")
        self.assertEqual(in_r["status"], "in_range")
        below = evaluate_salary_target("Rp 5 - 7 jt", "10000000")
        self.assertEqual(below["status"], "below")

        # Skill gap & offline synthesizer
        gap = analyze_skill_gap(
            "Experienced Python, Odoo, PostgreSQL developer",
            "Senior Python Backend Engineer",
            "Requirements: Python, PostgreSQL, Docker, Kubernetes",
        )
        self.assertIn("python", gap["matched"])
        self.assertIn("postgresql", gap["matched"])
        self.assertIn("docker", gap["missing"])
        cfg = load_config(EXAMPLE_CONFIG)
        dm = generate_application_text("cold_dm", job_title="Odoo Dev", company="Acme", cfg=cfg)
        self.assertTrue(dm["ok"])
        self.assertIn("Acme", dm["text"])

        # Backup export & import roundtrip + path traversal protection
        import io
        import zipfile

        with tempfile.TemporaryDirectory() as src, tempfile.TemporaryDirectory() as dst:
            src_p, dst_p = Path(src), Path(dst)
            (src_p / "profile.json").write_text(json.dumps({"candidate": {"full_name": "Widha Test"}}), encoding="utf-8")
            (src_p / "resumes").mkdir()
            (src_p / "resumes" / "cv.pdf").write_bytes(b"%PDF-1.4")
            (src_p / "data").mkdir()
            (src_p / "data" / "jobs.db").write_bytes(b"sqlite")

            zbytes = export_workspace_zip(src_p)
            # Inject a malicious path traversal entry into a copy to ensure it is skipped
            buf = io.BytesIO(zbytes)
            with zipfile.ZipFile(buf, "a") as zf:
                zf.writestr("../evil.txt", "nope")
                zf.writestr(".auth/secret.json", "nope")
            counts = import_workspace_zip(dst_p, buf.getvalue())
            self.assertEqual(counts["profiles"], 1)
            self.assertEqual(counts["resumes"], 1)
            self.assertEqual(counts["databases"], 1)
            self.assertGreaterEqual(counts["skipped"], 2)
            self.assertFalse((dst_p.parent / "evil.txt").exists())
            self.assertFalse((dst_p / ".auth" / "secret.json").exists())

            # Legacy portable-folder migration into persistent AppData
            with tempfile.TemporaryDirectory() as appdata:
                ad_p = Path(appdata)
                self.assertTrue(migrate_legacy_install_data(src_p, ad_p))
                self.assertTrue((ad_p / "profile.json").is_file())
                self.assertTrue((ad_p / "resumes" / "cv.pdf").is_file())
                self.assertTrue((ad_p / "data" / "jobs.db").is_file())

    def test_v140_portal_and_gmail_status_sync(self) -> None:
        from jobauto.sync_status import SyncedApplication, classify_portal_status, match_email_to_jobs

        # Status classification rules (including tricky rejection phrasing)
        self.assertEqual(classify_portal_status("Application viewed")[0], "applied")
        self.assertEqual(classify_portal_status("Application viewed")[1], "Viewed by HR")
        self.assertEqual(classify_portal_status("Resume downloaded")[1], "Resume downloaded")
        self.assertEqual(classify_portal_status("Undangan Interview Technical Test")[0], "interview")
        self.assertEqual(classify_portal_status("Not selected for interview")[0], "rejected")
        self.assertEqual(classify_portal_status("Unlikely to progress")[0], "rejected")
        self.assertEqual(classify_portal_status("Job Offer Letter")[0], "offer")

        with tempfile.TemporaryDirectory() as tmp:
            tr = JobTracker(Path(tmp) / "sync.db")
            _, j_app = tr.upsert_job(
                platform="linkedin",
                external_id="555",
                title="Senior Python Engineer",
                company="PT Nusantara Cloud",
                location="Remote",
                url="https://www.linkedin.com/jobs/view/555",
                score=10,
            )
            tr.update_status(j_app, "applied")

            _, j_offer = tr.upsert_job(
                platform="glints",
                external_id="777",
                title="Odoo Lead",
                company="BrightERP",
                location="Jakarta",
                url="https://glints.com/id/opportunities/jobs/777",
                score=12,
            )
            tr.update_status(j_offer, "offer")

            # Sync promotes j_app -> interview, does NOT downgrade j_offer, and auto-imports external mobile apply
            recs = [
                SyncedApplication(
                    platform="linkedin",
                    title="Senior Python Engineer",
                    company="Nusantara Cloud",
                    url="https://www.linkedin.com/jobs/view/555",
                    raw_status="Interviewing",
                    mapped_status="interview",
                    stage_label="Interviewing",
                    external_id="555",
                ),
                SyncedApplication(
                    platform="glints",
                    title="Odoo Lead",
                    company="BrightERP",
                    url="https://glints.com/id/opportunities/jobs/777",
                    raw_status="In Review",
                    mapped_status="applied",
                    stage_label="In Review",
                    external_id="777",
                ),
                SyncedApplication(
                    platform="jobstreet",
                    title="Backend Developer",
                    company="AppliedFromPhone Corp",
                    url="https://id.jobstreet.com/job/8888",
                    raw_status="Viewed by employer",
                    mapped_status="applied",
                    stage_label="Viewed by HR",
                    external_id="8888",
                ),
            ]
            res = tr.apply_portal_sync(recs, import_missing=True)
            self.assertEqual(res["imported"], 1)
            self.assertEqual(tr.get_job(j_app).status, "interview")
            self.assertEqual(tr.get_job(j_app).portal_stage, "Interviewing")
            # Historical import must NOT inflate today's Daily Goal (only j_app was applied today)
            self.assertEqual(tr.stats()["applied_today"], 1)
            # Offer must NEVER be downgraded back to applied
            self.assertEqual(tr.get_job(j_offer).status, "offer")

            # Gmail matching test
            active = tr.list_jobs(limit=50)
            email_recs = match_email_to_jobs(
                "talent@appliedfromphone.com",
                "Undangan Interview - AppliedFromPhone Corp",
                "Halo, kami ingin menjadwalkan wawancara teknis minggu ini.",
                active,
            )
            self.assertEqual(len(email_recs), 1)
            self.assertEqual(email_recs[0].mapped_status, "interview")
            res_g = tr.apply_portal_sync(email_recs, import_missing=False)
            self.assertEqual(len(res_g["promoted"]), 1)
            self.assertEqual(res_g["promoted"][0]["new_status"], "interview")

            # LinkedIn Job Alerts digest emails must be ignored, while JobStreet 'telah melihat lamaranmu' is recognized
            digest_recs = match_email_to_jobs(
                "LinkedIn Job Alerts",
                "You may be a fit for AppliedFromPhone Corp's Engineer role",
                "Apply now with resume",
                active,
            )
            self.assertEqual(digest_recs, [])
            viewed_recs = match_email_to_jobs(
                "Lamaran Jobstreet",
                "AppliedFromPhone Corp telah melihat lamaranmu untuk Backend Developer",
                "Lamaranmu telah dilihat",
                active,
            )
            self.assertEqual(len(viewed_recs), 1)
            self.assertEqual(viewed_recs[0].stage_label, "Viewed by HR")

            # Strict brand matching: generic word "central" in PT Central Proteina Prima must NOT match BRI email
            from jobauto.sync_status import parse_applied_date_iso
            import datetime as _dt

            _, j_cpp = tr.upsert_job(
                platform="jobstreet",
                external_id="cpp1",
                title="Odoo & Fullstack Developer",
                company="PT. Central Proteina Prima, Tbk",
                location="Jakarta",
                url="https://id.jobstreet.com/job/cpp1",
                score=8,
            )
            tr.update_status(j_cpp, "applied")
            false_recs = match_email_to_jobs(
                "Central Recruitment BRI",
                "Asesmen Pekerja BRI Tech Role",
                "Undangan online assessment BRI",
                tr.list_jobs(limit=50),
            )
            self.assertEqual(false_recs, [])

            # Applied date parser across all 6 portal date formats
            ref = _dt.date(2026, 12, 1)
            self.assertEqual(parse_applied_date_iso("Applied 4h ago", today=ref), "2026-12-01")
            self.assertEqual(parse_applied_date_iso("1 Des 2026", today=ref), "2026-12-01")
            self.assertEqual(parse_applied_date_iso("Dikirim pada November 18 2026, 2:15 siang", today=ref), "2026-11-18")
            self.assertEqual(parse_applied_date_iso("13 Okt 2026, 23:46 WIB", today=ref), "2026-10-13")
            self.assertEqual(parse_applied_date_iso("applied 28 days ago", today=ref), "2026-11-03")
            self.assertEqual(parse_applied_date_iso("Applied on Indeed on Sep 27", today=ref), "2026-09-27")
            self.assertEqual(parse_applied_date_iso("Nov 27", today=ref), "2026-11-27")

    def test_v180_linkedin_hr_inbox_classifier(self) -> None:
        from jobauto.sync_status import classify_linkedin_message

        # Real recruiter reach-out & interview InMail should be kept
        self.assertEqual(
            classify_linkedin_message("Gabrielle Tirtaboemi", "We're Hiring Junior Odoo Developer for Singapore Company!"),
            (True, "reachout"),
        )
        self.assertEqual(
            classify_linkedin_message("Sabrina H.", "Invitation to Pre-Screening Stage : Odoo Specialist | Arista Group", "InMail"),
            (True, "interview"),
        )
        # LinkedIn promotions, sponsored messages, and personal chats must be filtered out
        self.assertEqual(
            classify_linkedin_message("LinkedIn", "LinkedIn Offer • Try LinkedIn Premium free"),
            (False, ""),
        )
        self.assertEqual(
            classify_linkedin_message("Snowflake", "Sponsored • Exclusive Invite: Build a RAG Chatbot"),
            (False, ""),
        )
        self.assertEqual(
            classify_linkedin_message("Friend", "Nego aja gaji bro"),
            (False, ""),
        )

        # Structured HR Reach-Out detail extraction (Company, Role, Agency, Location, Website)
        from jobauto.sync_status import extract_reachout_details

        d1 = extract_reachout_details(
            "Rachel Odelia",
            "Status is online Active now",
            "Hi Aditya!\nI’m Rachel from Sociolla.\nWe're currently looking for an Odoo Developer (Fully Onsite in Puri, West Jakarta) & I’m impressed with your profile.",
        )
        self.assertEqual(d1["company"], "Sociolla")
        self.assertEqual(d1["role"], "Odoo Developer")
        self.assertEqual(d1["location"], "Puri, West Jakarta")
        self.assertEqual(d1["work_mode"], "onsite")

        d2 = extract_reachout_details(
            "Gabrielle Tirtaboemi",
            "Recruitment Consultant at Glints",
            "Currently I'm assisting our respected clients from Singapore, Glee Trees Pte Ltd in finding talents.\nCompany Website\nhttps://gleematic.com\nLocation: Batam\nAvailable Position\nJunior Odoo Developer",
        )
        self.assertEqual(d2["company"], "Glee Trees Pte Ltd")
        self.assertEqual(d2["agency_note"], "via Glints")
        self.assertEqual(d2["role"], "Junior Odoo Developer")
        self.assertEqual(d2["company_website"], "https://gleematic.com")

        d3 = extract_reachout_details(
            "Krystian Sulewski",
            "Talent Acquisition Specialist",
            "We're building Pixora, an NFT marketplace. We're looking for a Senior Backend Engineer to design and build the backend services.",
        )
        self.assertEqual(d3["company"], "Pixora")
        self.assertEqual(d3["role"], "Senior Backend Engineer")

    def test_linkedin_full_pagination_over_200_and_progress(self) -> None:
        import threading
        from jobauto.sync_status import _is_locator_clickable, _scrape_linkedin

        class _FakeLocator:
            def __init__(
                self,
                visible: bool,
                text: str = "",
                on_click=None,
                enabled: bool = True,
                aria_disabled: str = "",
                cls: str = "btn px-3 disabled:opacity-50 disabled:pointer-events-none",
            ) -> None:
                self._visible = visible
                self._text = text
                self._on_click = on_click
                self._enabled = enabled
                self._aria_disabled = aria_disabled
                self._cls = cls

            @property
            def first(self):
                return self

            def nth(self, _i: int):
                return self

            def count(self) -> int:
                return 1 if self._visible else 0

            def is_visible(self) -> bool:
                return self._visible

            def is_enabled(self) -> bool:
                return self._enabled

            def get_attribute(self, name: str) -> str:
                if name == "aria-disabled":
                    return self._aria_disabled
                if name == "class":
                    return self._cls
                return ""

            def inner_text(self) -> str:
                return self._text

            def scroll_into_view_if_needed(self, timeout: int = 2000) -> None:
                pass

            def click(self, timeout: int = 3500) -> None:
                if self._on_click:
                    self._on_click()

        # Tailwind `disabled:*` utility classes on an enabled button must still be clickable
        self.assertTrue(_is_locator_clickable(_FakeLocator(True, "Next", cls="rounded disabled:opacity-40")))
        self.assertFalse(_is_locator_clickable(_FakeLocator(True, "Next", cls="artdeco-button artdeco-button--disabled")))
        self.assertFalse(_is_locator_clickable(_FakeLocator(True, "Next", aria_disabled="true")))

        class _FakeLinkedInPage:
            def __init__(self, total_pages: int = 25, per_page: int = 10, skeleton_polls: int = 2) -> None:
                self.url = "https://www.linkedin.com/jobs-tracker/"
                self.total_pages = total_pages
                self.per_page = per_page
                self.active_tab = "Applied"
                self.page_idx = 0
                self.skeleton_polls = skeleton_polls
                self._loading_ticks = 0

            def goto(self, url: str, **_kw) -> None:
                self.url = url

            def wait_for_selector(self, _sel: str, timeout: int = 6000) -> None:
                pass

            def wait_for_timeout(self, _ms: int) -> None:
                if self._loading_ticks > 0:
                    self._loading_ticks -= 1

            def locator(self, selector: str, has_text=None):
                if has_text is not None:
                    pat = getattr(has_text, "pattern", str(has_text))
                    if "Applied" in pat:
                        def _click_applied():
                            self.active_tab = "Applied"
                            self.page_idx = 0
                        return _FakeLocator(True, "Applied · 250", on_click=_click_applied)
                    return _FakeLocator(False)
                if "Next" in selector and self.page_idx + 1 < self.total_pages and self._loading_ticks == 0:
                    def _next():
                        self.page_idx += 1
                        # Simulate LinkedIn SPA clearing list into empty loading skeleton before rendering next page
                        self._loading_ticks = self.skeleton_polls
                    return _FakeLocator(True, "Next", on_click=_next)
                return _FakeLocator(False)

            def evaluate(self, script: str):
                if "scrollTo" in script:
                    return None
                if self._loading_ticks > 0:
                    return []
                # Simulate 25 pages of 10 jobs each = 250 jobs total
                start = self.page_idx * self.per_page
                return [
                    {
                        "href": f"/jobs/view/{10000 + start + i}/",
                        "jid": str(10000 + start + i),
                        "segs": [f"Software Engineer {start + i}", f"Acme Corp {start + i} · Jakarta", "Applied 2d ago"],
                        "cardText": f"Software Engineer {start + i}\nAcme Corp {start + i}\nApplied 2d ago",
                    }
                    for i in range(self.per_page)
                ]

        progress_events: list[str] = []
        fake_page = _FakeLinkedInPage(total_pages=25, per_page=10)
        recs, note = _scrape_linkedin(fake_page, progress_cb=progress_events.append)
        self.assertEqual(len(recs), 250)
        self.assertIn("250", note)
        self.assertTrue(any("Applied p.25" in ev for ev in progress_events))

        # Verify Incremental Quick Sync stops early after 2 consecutive unchanged pages (20 instead of 250!)
        all_known = {str(10000 + i): ("applied", "applied") for i in range(250)}
        fake_quick = _FakeLinkedInPage(total_pages=25, per_page=10)
        recs_quick, note_quick = _scrape_linkedin(fake_quick, known_state=all_known, full_history=False)
        self.assertEqual(len(recs_quick), 20)
        self.assertIn("quick", note_quick)

        # Verify Canary Accuracy: if page 2 has even 1 unseen/changed job, Quick Sync does NOT stop early on page 2!
        known_missing_p2 = dict(all_known)
        known_missing_p2.pop("10015")  # 6th job on page 2 is new/changed!
        fake_canary = _FakeLinkedInPage(total_pages=25, per_page=10)
        recs_canary, _ = _scrape_linkedin(fake_canary, known_state=known_missing_p2, full_history=False)
        self.assertEqual(len(recs_canary), 40)  # p1 (unchanged=1) -> p2 (changed -> reset=0) -> p3 (1) -> p4 (2 -> stop!)
        self.assertTrue(any(r.external_id == "10015" for r in recs_canary))

        # Verify full_history=True still scans ALL 25 pages (250 jobs) even when all_known is populated
        fake_full = _FakeLinkedInPage(total_pages=25, per_page=10)
        recs_full, note_full = _scrape_linkedin(fake_full, known_state=all_known, full_history=True)
        self.assertEqual(len(recs_full), 250)
        self.assertNotIn("quick", note_full)

        # Verify stop_event halts pagination early
        stop_ev = threading.Event()
        stop_ev.set()
        fake_page2 = _FakeLinkedInPage(total_pages=25, per_page=10)
        recs_stopped, _ = _scrape_linkedin(fake_page2, stop_event=stop_ev)
        self.assertEqual(len(recs_stopped), 0)

    def test_all_portals_pagination_jobstreet_glints_dealls_kalibrr_indeed_gmail(self) -> None:
        from jobauto.sync_status import (
            _scrape_dealls,
            _scrape_glints,
            _scrape_indeed,
            _scrape_jobstreet,
            _scrape_kalibrr,
            scrape_gmail_hr_updates,
        )
        from jobauto.tracker import TrackedJob

        class _Btn:
            def __init__(self, visible: bool, text: str = "", on_click=None, cls: str = "disabled:opacity-50") -> None:
                self._visible = visible
                self._text = text
                self._on_click = on_click
                self._cls = cls

            @property
            def first(self):
                return self

            def nth(self, _i: int):
                return self

            def count(self) -> int:
                return 1 if self._visible else 0

            def is_visible(self) -> bool:
                return self._visible

            def is_enabled(self) -> bool:
                return True

            def get_attribute(self, name: str) -> str:
                return self._cls if name == "class" else ""

            def inner_text(self) -> str:
                return self._text

            def scroll_into_view_if_needed(self, timeout: int = 2000) -> None:
                pass

            def click(self, timeout: int = 3500) -> None:
                if self._on_click:
                    self._on_click()

        # 1. JobStreet: 4 pages x 25 = 100 jobs with Tailwind disabled:* class on Next button
        class _JsPage:
            url = "https://id.jobstreet.com/id/my-activity/applied-jobs"
            p = 0

            def goto(self, u, **_kw):
                self.url = u

            def wait_for_timeout(self, _ms):
                pass

            def locator(self, sel, has_text=None):
                if self.p < 3 and ("Berikutnya" in sel or "Next" in sel):
                    return _Btn(True, "Berikutnya", on_click=lambda: setattr(self, "p", self.p + 1))
                return _Btn(False)

            def evaluate(self, script):
                if "scrollTo" in script:
                    return None
                base = self.p * 25
                return [
                    {
                        "href": f"/job/{5000 + base + i}",
                        "lines": ["Posisi pekerjaan", f"Backend Dev {base + i}", "Perusahaan", f"PT Maju {base + i}", "Applied 1d ago"],
                    }
                    for i in range(25)
                ]

        js_recs, _ = _scrape_jobstreet(_JsPage())
        self.assertEqual(len(js_recs), 100)

        # 2. Glints: 6 pages x 25 = 150 jobs, with numbered buttons collapsing after page 3 (must use Next arrow!)
        class _GlintsPage:
            url = "https://glints.com/id/user/applications"
            p = 0

            def goto(self, u, **_kw):
                self.url = u

            def wait_for_timeout(self, _ms):
                pass

            def locator(self, sel, has_text=None):
                if has_text is not None:
                    pat = getattr(has_text, "pattern", "")
                    nxt_num = self.p + 2
                    if nxt_num <= 3 and pat == f"^{nxt_num}$":
                        return _Btn(True, str(nxt_num), on_click=lambda: setattr(self, "p", self.p + 1))
                    return _Btn(False)
                if self.p < 5 and "Next" in sel:
                    return _Btn(True, "Next", on_click=lambda: setattr(self, "p", self.p + 1))
                return _Btn(False)

            def evaluate(self, script):
                if "scrollTo" in script:
                    return None
                base = self.p * 25
                return [
                    {
                        "href": f"/id/user/applications/gl-{base + i}",
                        "lines": [f"Fullstack {base + i}", f"Glints Co {base + i}", "1 Des 2026", "In Review"],
                    }
                    for i in range(25)
                ]

        gl_recs, _ = _scrape_glints(_GlintsPage())
        self.assertEqual(len(gl_recs), 150)

        # 3. Dealls: 3 rounds of "Muat lebih banyak" appending cards + stops cleanly when no more changes
        class _DeallsPage:
            url = "https://dealls.com/loker/applied"
            loaded = 1

            def goto(self, u, **_kw):
                self.url = u

            def wait_for_timeout(self, _ms):
                pass

            def locator(self, sel, has_text=None):
                if self.loaded < 3 and "Muat lebih banyak" in sel:
                    return _Btn(True, "Muat lebih banyak", on_click=lambda: setattr(self, "loaded", self.loaded + 1))
                return _Btn(False)

            def evaluate(self, script):
                if "scrollTo" in script:
                    return None
                if "scrollHeight" in script:
                    return [self.loaded * 1000, self.loaded * 500]
                blocks = []
                for i in range(self.loaded * 10):
                    blocks.append(f"Application Review\nOdoo Dev {i}\nPT Dealls {i}\nJakarta\nLihat Kemajuan Lamaran\n1 Des 2026")
                return "\n".join(blocks)

        de_recs, _ = _scrape_dealls(_DeallsPage())
        self.assertEqual(len(de_recs), 30)

        # 4. Kalibrr: ACTIVE + INACTIVE tabs with Load More
        class _KalibrrPage:
            url = "https://jobseeker.kalibrr.com/candidate/applications"
            tab = "ACTIVE"
            loaded = {"ACTIVE": 1, "INACTIVE": 1}

            def goto(self, u, **_kw):
                self.url = u

            def wait_for_timeout(self, _ms):
                pass

            def locator(self, sel, has_text=None):
                if has_text is not None and "INACTIVE" in getattr(has_text, "pattern", ""):
                    return _Btn(True, "INACTIVE", on_click=lambda: setattr(self, "tab", "INACTIVE"))
                if "Load More" in sel and self.loaded[self.tab] < 2:
                    def _more():
                        self.loaded[self.tab] += 1
                    return _Btn(True, "Load More", on_click=_more)
                return _Btn(False)

            def evaluate(self, script):
                if "scrollTo" in script:
                    return None
                n = self.loaded[self.tab] * 5
                if "scrollHeight" in script:
                    return [n * 200, n * 100]
                blocks = []
                for i in range(n):
                    blocks.append(f"{self.tab} Role {i}\nMESSAGE\nmore_vert\nPT Kalibrr {self.tab} {i}\nIn Review\nApplied 3 days ago")
                return "\n".join(blocks)

        ka_recs, _ = _scrape_kalibrr(_KalibrrPage())
        self.assertEqual(len(ka_recs), 20)

        # 5. Indeed: Show more loading 3 batches = 30 jobs
        class _IndeedPage:
            url = "https://myjobs.indeed.com/applied"
            batches = 1

            def goto(self, u, **_kw):
                self.url = u

            def wait_for_timeout(self, _ms):
                pass

            def locator(self, sel, has_text=None):
                if "Show more" in sel and self.batches < 3:
                    return _Btn(True, "Show more", on_click=lambda: setattr(self, "batches", self.batches + 1))
                return _Btn(False)

            def evaluate(self, script):
                if "scrollTo" in script:
                    return None
                return [
                    {
                        "href": f"https://id.indeed.com/viewjob?jk=ind{i:04d}",
                        "title": f"Python Dev {i}",
                        "lines": ["Applied", f"Python Dev {i}", f"Indeed Corp {i}", "Jakarta", "Applied on Indeed on Nov 28"],
                    }
                    for i in range(self.batches * 10)
                ]

        in_recs, _ = _scrape_indeed(_IndeedPage())
        self.assertEqual(len(in_recs), 30)

        # 6. Gmail: 2 pages via 'Older' button matching active job on page 2
        class _GmailPage:
            url = "https://mail.google.com/mail/u/0/#search/test"
            p = 0

            def goto(self, u, **_kw):
                self.url = u

            def wait_for_selector(self, _sel, timeout=9000):
                pass

            def wait_for_timeout(self, _ms):
                pass

            def locator(self, sel, has_text=None):
                if self.p == 0 and "Older" in sel:
                    return _Btn(True, "Older", on_click=lambda: setattr(self, "p", 1))
                return _Btn(False)

            def evaluate(self, _script):
                if self.p == 0:
                    return [{"sender": "HRD", "subject": "Interview Invitation - Unrelated Co", "snippet": "schedule a call"}]
                return [{"sender": "Talent Team", "subject": "Interview Invitation at Sociolla", "snippet": "We would like to schedule an interview"}]

        active = [
            TrackedJob(
                id=1,
                platform="linkedin",
                external_id="123",
                title="Odoo Developer",
                company="Sociolla",
                location="Jakarta",
                url="https://www.linkedin.com/jobs/view/123/",
                salary="",
                work_mode="onsite",
                score=8,
                match_reason="",
                status="applied",
                easy_apply=True,
                notes="",
                discovered_at="2026-12-01T00:00:00+00:00",
                updated_at="2026-12-01T00:00:00+00:00",
            )
        ]
        gm_recs, gm_note = scrape_gmail_hr_updates(_GmailPage(), active)
        self.assertEqual(len(gm_recs), 1)
        self.assertEqual(gm_recs[0].mapped_status, "interview")
        self.assertIn("2 email HR dipindai", gm_note)

    def test_v190_production_build_sha256_local_css_and_version_injection(self) -> None:
        import hashlib
        import threading
        import urllib.request
        from http.server import ThreadingHTTPServer
        from jobauto import APP_VERSION
        from jobauto.studio import StudioState, make_handler
        from jobauto.updater import verify_sha256_manifest

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            # 1. Verify SHA-256 manifest pass & tamper rejection
            sample = td_p / "JobAutoStudio-Windows-x64.zip"
            sample.write_bytes(b"zip-payload-v190")
            good_hash = hashlib.sha256(b"zip-payload-v190").hexdigest()
            ok, _ = verify_sha256_manifest(sample, f"{good_hash}  JobAutoStudio-Windows-x64.zip\n")
            self.assertTrue(ok)
            bad_ok, bad_msg = verify_sha256_manifest(sample, f"{'0' * 64}  JobAutoStudio-Windows-x64.zip\n")
            self.assertFalse(bad_ok)
            self.assertIn("mismatch", bad_msg.lower())

            # 2. Verify /studio.css is served locally and / injects APP_VERSION
            cfg = td_p / "profile.json"
            repo_root = Path(__file__).resolve().parent.parent
            cfg.write_text((repo_root / "profile.example.json").read_text(encoding="utf-8"), encoding="utf-8")
            st = StudioState(config_path=cfg, db_path=td_p / "jobs.db", cdp_url="http://localhost:9999")
            srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(st))
            port = srv.server_address[1]
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as r_html:
                    html = r_html.read().decode("utf-8")
                self.assertIn(f"v{APP_VERSION}", html)
                self.assertNotIn("__APP_VERSION__", html)
                self.assertIn("/studio.css", html)
                self.assertNotIn("cdn.tailwindcss.com", html)

                with urllib.request.urlopen(f"http://127.0.0.1:{port}/studio.css", timeout=5) as r_css:
                    css = r_css.read().decode("utf-8")
                self.assertGreater(len(css), 5000)
            finally:
                srv.shutdown()
                srv.server_close()

    def test_v210_rejected_never_downgraded_and_followup_due(self) -> None:
        from datetime import datetime, timedelta, timezone
        from types import SimpleNamespace

        with tempfile.TemporaryDirectory() as td:
            tr = JobTracker(Path(td) / "jobs.db")
            _, j_rej = tr.upsert_job(
                platform="linkedin",
                external_id="blibli-1",
                title="Senior Software Engineer",
                company="Blibli",
                location="Jakarta",
                url="https://www.linkedin.com/jobs/view/999001",
                easy_apply=True,
                score=8,
                match_reason="odoo",
            )
            tr.update_status(j_rej, "rejected", "Not selected")

            # Portal sync reporting Applied/Archived or old Gmail interview must NOT resurrect rejected jobs
            res = tr.apply_portal_sync(
                [
                    SimpleNamespace(
                        platform="linkedin",
                        external_id="blibli-1",
                        title="Senior Software Engineer",
                        company="Blibli",
                        url="https://www.linkedin.com/jobs/view/999001",
                        mapped_status="applied",
                        stage_label="Archived",
                        source="portal",
                    ),
                    SimpleNamespace(
                        platform="linkedin",
                        external_id="blibli-1",
                        title="Senior Software Engineer",
                        company="Blibli",
                        url="https://www.linkedin.com/jobs/view/999001",
                        mapped_status="interview",
                        stage_label="Gmail: Initial Assessment",
                        source="gmail",
                    ),
                ],
                import_missing=False,
            )
            self.assertEqual(res["promoted"], [])
            self.assertEqual(tr.get_job(j_rej).status, "rejected")

            # Follow-up due returns applied jobs aged 3..21 days only
            now = datetime.now(timezone.utc)
            _, j_due = tr.upsert_job(
                platform="glints",
                external_id="due-1",
                title="Odoo Developer",
                company="Acme Corp",
                location="Remote",
                url="https://glints.com/id/opportunities/jobs/due-1",
                easy_apply=False,
                score=9,
                match_reason="odoo",
            )
            _, j_old = tr.upsert_job(
                platform="glints",
                external_id="old-1",
                title="Odoo Developer",
                company="Old Corp",
                location="Remote",
                url="https://glints.com/id/opportunities/jobs/old-1",
                easy_apply=False,
                score=9,
                match_reason="odoo",
            )
            with tr._connect() as conn:
                conn.execute(
                    "UPDATE jobs SET status='applied', applied_at=? WHERE id=?",
                    ((now - timedelta(days=7)).isoformat(), j_due),
                )
                conn.execute(
                    "UPDATE jobs SET status='applied', applied_at=? WHERE id=?",
                    ((now - timedelta(days=45)).isoformat(), j_old),
                )
            due = tr.list_followup_due(min_days=3, max_days=21, limit=5)
            self.assertEqual([j.id for j, _ in due], [j_due])
            self.assertEqual(due[0][1], 7)

    def test_v220_autowatch_persistence_and_dock_dismiss(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            cfg = td_p / "profile.json"
            cfg.write_text((REPO_ROOT / "profile.example.json").read_text(encoding="utf-8"), encoding="utf-8")

            st1 = StudioState(config_path=cfg, db_path=td_p / "jobs.db", cdp_url="http://localhost:9999")
            st1.configure_autowatch(30, ["linkedin", "glints"])
            self.assertEqual(st1.auto_watch_minutes, 30)

            # New StudioState reading the same profile.json restores auto_watch automatically
            st2 = StudioState(config_path=cfg, db_path=td_p / "jobs.db", cdp_url="http://localhost:9999")
            self.assertEqual(st2.auto_watch_minutes, 30)
            self.assertEqual(st2.auto_watch_platforms, ["linkedin", "glints"])

            # /api/apply-dock/dismiss clears active_apply
            st2.active_apply = {"job_id": 1, "title": "Odoo Dev", "state": "ready"}
            srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(st2))
            port = srv.server_address[1]
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/apply-dock/dismiss",
                    data=b"{}",
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=5) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(body.get("ok"))
                self.assertIsNone(st2.active_apply)

                # /api/browser/open-url rejects non-http URLs cleanly
                bad_req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/browser/open-url",
                    data=json.dumps({"url": "javascript:alert(1)"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx_err:
                    urllib.request.urlopen(bad_req, timeout=5)
                self.assertEqual(ctx_err.exception.code, 400)
            finally:
                srv.shutdown()
                srv.server_close()

    def test_v240_job_intel_parser_and_storage(self) -> None:
        from jobauto.platforms.base import parse_job_intel_payload

        ld_hot = json.dumps(
            {
                "@type": "JobPosting",
                "datePosted": "2026-12-01",
                "baseSalary": {"currency": "IDR", "value": {"minValue": 15000000, "maxValue": 20000000, "unitText": "MONTH"}},
            }
        )
        intel_hot = parse_job_intel_payload(
            body_text="Backend Engineer · Be among the first 25 applicants · HR active 2 hours ago",
            ld_json_blocks=[ld_hot],
            hiring_manager_name="Sarah HR",
            hiring_manager_url="https://www.linkedin.com/in/sarah-hr/",
        )
        self.assertEqual(intel_hot["signal"], "hot")
        self.assertIn("15000000", str(intel_hot["hidden_salary"]))
        self.assertEqual(intel_hot["hiring_manager_name"], "Sarah HR")

        intel_ghost = parse_job_intel_payload(
            body_text="Software Engineer · Reposted 2 months ago · Over 100 applicants",
            ld_json_blocks=[],
        )
        self.assertEqual(intel_ghost["signal"], "ghost")
        self.assertTrue(intel_ghost["reposted"])

        with tempfile.TemporaryDirectory() as td:
            tr = JobTracker(Path(td) / "jobs.db")
            _, jid = tr.upsert_job(
                platform="linkedin",
                external_id="intel-1",
                title="Python Engineer",
                company="Acme",
                location="Remote",
                url="https://www.linkedin.com/jobs/view/777123",
                easy_apply=True,
                score=8,
                match_reason="python",
            )
            tr.update_job_intel(
                jid,
                intel_hot,
                hidden_salary=str(intel_hot["hidden_salary"]),
                description="Python PostgreSQL Odoo",
            )
            saved = tr.get_job(jid)
            self.assertIn("15000000", saved.salary)
            self.assertIn("Odoo", saved.description)
            self.assertIn("Sarah HR", saved.intel_json)

    def test_v244_sync_accuracy_dedup_hiring_posts_and_intel(self) -> None:
        import datetime as _dt
        from jobauto.sync_status import (
            SyncedApplication,
            classify_linkedin_message,
            classify_portal_status,
            extract_reachout_details,
            match_email_to_jobs,
            parse_applied_date_iso,
            parse_hiring_post_item,
        )
        from jobauto.tracker import TrackedJob

        today = _dt.date(2026, 12, 2)
        # 1. Applied date parser must prefer explicit applied clause & never misread "10m" / "24h" as today
        self.assertEqual(parse_applied_date_iso("Dikirim pada November 25 2026, 8:04 malam", today=today), "2026-11-25")
        self.assertEqual(parse_applied_date_iso("Applied 2mo ago · Viewed 2h ago", today=today), "2026-10-03")
        self.assertEqual(parse_applied_date_iso("Rp 10m / month · 24h support", today=today), "")
        self.assertEqual(parse_applied_date_iso("1 Des 2026", today=today), "2026-12-01")

        # 2. Kalibrr "For offer" -> offer
        self.assertEqual(classify_portal_status("For offer")[0], "offer")

        # 3. Strict Gmail matching: "M+ Software" must NOT match Blibli "Software Development Engineer" email,
        #    and "Program Magang" must NOT promote non-intern full-time roles!
        jobs = [
            TrackedJob(
                id=1, platform="linkedin", external_id="m1", title="Odoo Developer", company="M+ Software",
                location="Jakarta", url="https://www.linkedin.com/jobs/view/1/", easy_apply=True, score=5,
                match_reason="", status="applied", notes="", discovered_at="2026-06-05T00:00:00+00:00",
                updated_at="2026-06-05T00:00:00+00:00", applied_at="2026-06-05T00:00:00+00:00",
            ),
            TrackedJob(
                id=2, platform="linkedin", external_id="b1", title="Software Development Engineer (Odoo Developer)",
                company="Blibli", location="Jakarta", url="https://www.linkedin.com/jobs/view/2/", easy_apply=True,
                score=5, match_reason="", status="applied", notes="", discovered_at="2026-09-02T00:00:00+00:00",
                updated_at="2026-09-02T00:00:00+00:00", applied_at="2026-09-02T00:00:00+00:00",
            ),
            TrackedJob(
                id=3, platform="linkedin", external_id="b2", title="Product Manager (ERP)", company="Blibli",
                location="Jakarta", url="https://www.linkedin.com/jobs/view/3/", easy_apply=True, score=5,
                match_reason="", status="applied", notes="", discovered_at="2026-08-01T00:00:00+00:00",
                updated_at="2026-08-01T00:00:00+00:00", applied_at="2026-08-01T00:00:00+00:00",
            ),
        ]
        m_sde = match_email_to_jobs(
            "Blibli Talent", "HR Interview - Software Development Engineer (Odoo)", "Hi, proceed to next step at Blibli", jobs
        )
        self.assertEqual([r.company for r in m_sde], ["Blibli"])
        self.assertEqual([r.title for r in m_sde], ["Software Development Engineer (Odoo Developer)"])

        m_intern = match_email_to_jobs(
            "Blibli", "Undangan Tes Psikologi – Program Magang", "Selamat, anda lolos ke psikotes magang Blibli", jobs
        )
        self.assertEqual(m_intern, [])

        # 4. Reach-out classification & role extraction hardening
        self.assertFalse(classify_linkedin_message("Fitria W.", "Fitria: Hallo, may i ask about internship program in greenie web?", "InMail")[0])
        ro_d = extract_reachout_details(
            "Miranda Trisia",
            "",
            "You: Hi Miranda, Sorry for the late response. Thanks for reaching out. Since the role is remote...",
            "You: Hi Miranda, Sorry for the late response. Thanks for reaching out. Since the role is remote...",
        )
        self.assertEqual(ro_d["role"], "")

        # 5. Hiring post parser filters out job-seekers & parses real hiring posts
        self.assertIsNone(
            parse_hiring_post_item({"author": "John", "text": "Feed post John • 2nd Software Engineer Looking for my next opportunity in backend"}, "Backend")
        )
        hp = parse_hiring_post_item(
            {
                "author": "Raj Batra • 3rd+",
                "author_url": "https://www.linkedin.com/in/rajbatra/",
                "headline": "TA Leader at Chaos Industries",
                "text": "Feed post Raj Batra 8m • Follow Chaos Industries is hiring a Senior Backend Software Engineer (Python / FastAPI) https://lnkd.in/abc",
                "external_url": "https://lnkd.in/abc",
            },
            "Backend Engineer",
        )
        self.assertIsNotNone(hp)
        self.assertEqual(hp["author"], "Raj Batra")
        self.assertEqual(hp["company"], "Chaos Industries")
        self.assertIn("Backend", hp["role"])

        # Additional v2.6.0 checks: filter out "Open to New Opportunities" & "I'm an Odoo developer open to roles",
        # unwrap linkedin safety redirect, extract HR email, and never echo role/city as company
        self.assertIsNone(
            parse_hiring_post_item(
                {"author": "Ahsan", "headline": "Open to Opportunities", "text": "Open to New Opportunities | Software Engineer | Odoo ERP"},
                "Odoo Developer",
            )
        )
        self.assertIsNone(
            parse_hiring_post_item(
                {"author": "Ahmed", "text": "I'm an Odoo developer open to roles in Saudi Arabia / Gulf & Remote. DM me!"},
                "Odoo Developer",
            )
        )
        hp2 = parse_hiring_post_item(
            {
                "author": "Preetvanti Thakkar • 3rd+",
                "headline": "Senior Recruiter at Quantzig",
                "body": "Feed post\nPreetvanti Thakkar • 3rd+\nSenior Recruiter at Quantzig\n16h • Follow\nHappy Tuesday!\nWe're Hiring | Odoo Developer\n- Experience: 3+ Years\nSend CV to hr@quantzig.com",
                "external_url": "https://www.linkedin.com/safety/go/?url=https%3A%2F%2Fcareers.quantzig.com%2Fodoo",
            },
            "Odoo Developer",
        )
        self.assertIsNotNone(hp2)
        self.assertEqual(hp2["company"], "Quantzig")
        self.assertEqual(hp2["emails"], ["hr@quantzig.com"])
        self.assertEqual(hp2["external_url"], "https://careers.quantzig.com/odoo")
        self.assertFalse(hp2["body"].startswith("Preetvanti"))

        # 6. Tracker same-platform dedup + exact applied_at override + longer JD update on intel
        with tempfile.TemporaryDirectory() as td:
            tr = JobTracker(Path(td) / "jobs.db")
            is_new1, j1 = tr.upsert_job(
                platform="glints",
                external_id="app-uuid-1",
                title="Odoo Developer",
                company="PT Matrica Consulting Service",
                location="Jakarta",
                url="https://glints.com/id/user/applications/app-uuid-1",
                easy_apply=True,
                score=6,
                match_reason="odoo",
                description="short snippet",
            )
            self.assertTrue(is_new1)
            is_new2, j2 = tr.upsert_job(
                platform="glints",
                external_id="opp-uuid-2",
                title="Odoo Developer",
                company="PT Matrica Consulting Service",
                location="Jakarta",
                url="https://glints.com/id/opportunities/jobs/odoo-developer/opp-uuid-2",
                easy_apply=True,
                score=6,
                match_reason="odoo",
            )
            self.assertFalse(is_new2)
            self.assertEqual(j1, j2)

            # First mark applied with a wrong sync-time timestamp, then portal sync corrects to 2026-11-25
            tr.update_status(j1, "applied")
            tr.apply_portal_sync(
                [
                    SyncedApplication(
                        platform="glints",
                        title="Odoo Developer",
                        company="PT Matrica Consulting Service",
                        url="https://glints.com/id/user/applications/app-uuid-1",
                        raw_status="Chat Dimulai",
                        mapped_status="applied",
                        stage_label="HR Chat Started",
                        external_id="app-uuid-1",
                        source="portal",
                        applied_date_iso="2026-11-25",
                    )
                ]
            )
            j_after = tr.get_job(j1)
            self.assertEqual(j_after.applied_at, "2026-11-25T00:00:00+00:00")

            # update_job_intel replaces short snippet with longer fetched JD
            long_jd = "Full job description requiring Python, Odoo 17, PostgreSQL, Docker, REST APIs, and Linux administration."
            tr.update_job_intel(j1, {"signal": "hot"}, description=long_jd)
            self.assertEqual(tr.get_job(j1).description, long_jd)

    def test_v250_google_drive_cloud_sync_pkce_and_smart_merge(self) -> None:
        from jobauto.cloud_sync import (
            build_cloud_snapshot,
            build_google_auth_url,
            generate_pkce_pair,
            merge_cloud_snapshot,
        )

        # 1. PKCE & OAuth URL generation
        verifier, challenge = generate_pkce_pair()
        self.assertGreaterEqual(len(verifier), 43)
        self.assertNotIn("=", challenge)
        auth_url = build_google_auth_url(
            client_id="12345.apps.googleusercontent.com",
            redirect_uri="http://127.0.0.1:8765/api/auth/google/callback",
            state="st-abc",
            code_challenge=challenge,
        )
        self.assertIn("drive.appdata", auth_url)
        self.assertIn("code_challenge_method=S256", auth_url)
        self.assertIn("12345.apps.googleusercontent.com", auth_url)

        # 2. Cross-device snapshot build & smart merge (Device A -> Cloud -> Device B)
        with tempfile.TemporaryDirectory() as dev_a_s, tempfile.TemporaryDirectory() as dev_b_s:
            dev_a, dev_b = Path(dev_a_s), Path(dev_b_s)
            (dev_a / "resumes").mkdir(parents=True)
            (dev_a / "data").mkdir(parents=True)
            (dev_a / "resumes" / "my-cv.pdf").write_bytes(b"%PDF-1.4 sample cv")
            (dev_a / "profile.json").write_text(
                json.dumps(
                    {
                        "candidate": {
                            "full_name": "Aditya Test",
                            "resume_path": r"C:\Users\DeviceA\AppData\Local\JobAutoStudio\resumes\my-cv.pdf",
                        },
                        "screening_answers": {"python": "Yes"},
                    }
                ),
                encoding="utf-8",
            )
            (dev_a / "data" / "default_reachouts.json").write_text(
                json.dumps([{"id": "ro-1", "sender": "Rachel", "company": "Sociolla", "tracked_job_id": 10}]),
                encoding="utf-8",
            )
            tr_a = JobTracker(dev_a / "data" / "jobs.db")
            _, j_a1 = tr_a.upsert_job(
                platform="linkedin",
                external_id="li-100",
                title="Odoo Developer",
                company="Acme Corp",
                location="Jakarta",
                url="https://www.linkedin.com/jobs/view/100/",
                easy_apply=True,
                score=8,
                match_reason="odoo",
                description="Full JD from Device A with Python and PostgreSQL",
            )
            tr_a.update_status(j_a1, "interview", notes="User interview scheduled")
            _, j_a2 = tr_a.upsert_job(
                platform="glints",
                external_id="gl-200",
                title="Backend Engineer",
                company="Beta Tech",
                location="Remote",
                url="https://glints.com/id/user/applications/gl-200",
                easy_apply=True,
                score=7,
                match_reason="backend",
            )
            tr_a.update_status(j_a2, "applied")

            snap_bytes, manifest = build_cloud_snapshot(dev_a)
            self.assertEqual(manifest["total_jobs"], 2)
            self.assertEqual(manifest["resumes_packed"], 1)

            # Device B already has job li-100 as 'applied' plus its own local job 'gl-300'
            (dev_b / "data").mkdir(parents=True)
            tr_b = JobTracker(dev_b / "data" / "jobs.db")
            _, j_b1 = tr_b.upsert_job(
                platform="linkedin",
                external_id="li-100",
                title="Odoo Developer",
                company="Acme Corp",
                location="Jakarta",
                url="https://www.linkedin.com/jobs/view/100/",
                easy_apply=True,
                score=8,
                match_reason="odoo",
                description="short",
            )
            tr_b.update_status(j_b1, "applied")
            with tr_b._connect() as conn:  # B's 'applied' edit predates A's interview (per-field LWW clocks)
                conn.execute("UPDATE jobs SET status_ts = 1 WHERE id = ?", (j_b1,))
            tr_b.upsert_job(
                platform="jobstreet",
                external_id="js-300",
                title="Python Developer",
                company="Local Only Co",
                location="Bandung",
                url="https://id.jobstreet.com/id/job/300",
                easy_apply=True,
                score=6,
                match_reason="python",
            )

            merge_res = merge_cloud_snapshot(dev_b, snap_bytes)
            self.assertEqual(merge_res["jobs_inserted"], 1)  # gl-200 pulled from Cloud
            self.assertEqual(merge_res["jobs_updated"], 1)  # li-100 promoted applied -> interview
            self.assertEqual(merge_res["resumes_restored"], 1)
            self.assertTrue((dev_b / "resumes" / "my-cv.pdf").is_file())

            # Device B's profile.json should automatically remap resume_path to Device B's local resumes/ path!
            prof_b = json.loads((dev_b / "profile.json").read_text(encoding="utf-8"))
            self.assertEqual(Path(prof_b["candidate"]["resume_path"]), dev_b / "resumes" / "my-cv.pdf")

            # Device B still keeps its own local job js-300 AND promoted li-100 to interview with Device A's notes
            all_b = {j.external_id: j for j in tr_b.list_jobs(limit=20)}
            self.assertIn("js-300", all_b)
            self.assertIn("gl-200", all_b)
            self.assertEqual(all_b["li-100"].status, "interview")
            self.assertIn("User interview", all_b["li-100"].notes)
            self.assertIn("PostgreSQL", all_b["li-100"].description)

        # Static regression guards: no undefined `lastStatus` in studio_ui.html and no `state.load_config` in studio.py
        import re as _re

        ui_html = (Path(__file__).resolve().parent.parent / "jobauto" / "studio_ui.html").read_text(encoding="utf-8")
        studio_py = (Path(__file__).resolve().parent.parent / "jobauto" / "studio.py").read_text(encoding="utf-8")
        self.assertIsNone(_re.search(r"\blastStatus\b", ui_html))
        self.assertNotIn("state.load_config(", studio_py)

    def test_v270_batch_intel_endpoint_and_filtering(self) -> None:
        from http.server import ThreadingHTTPServer
        import threading as _threading
        import urllib.error
        import urllib.request

        from jobauto.studio import StudioState, make_handler

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_p = root / "profile.json"
            shutil.copy(EXAMPLE_CONFIG, cfg_p)
            db_p = root / "jobs.db"

            state = StudioState(cfg_p, db_p, None)
            tr = state.tracker()

            # 1) Already-enriched job (should be skipped in auto Top-N mode)
            _, j_done = tr.upsert_job(
                platform="linkedin",
                external_id="li-done",
                title="Senior Odoo Dev",
                company="Done Corp",
                location="Jakarta",
                url="https://www.linkedin.com/jobs/view/999001/",
                score=9,
            )
            tr.update_job_intel(j_done, {"signal": "hot", "posted_at": "2026-12-01"})

            # 2) Messaging & synthetic sync URLs (should always be skipped)
            _, j_msg = tr.upsert_job(
                platform="linkedin",
                external_id="li-msg",
                title="Reachout Role",
                company="HR Msg Co",
                location="Remote",
                url="https://www.linkedin.com/messaging/thread/abc123/",
                score=8,
            )
            _, j_sync = tr.upsert_job(
                platform="glints",
                external_id="gl-sync",
                title="Synced Role",
                company="Sync Co",
                location="Jakarta",
                url="https://glints.com/id/opportunities/jobs/123?jobauto_sync=1",
                score=8,
            )

            srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(state))
            port = srv.server_address[1]
            t = _threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                def _post(payload: dict) -> tuple[int, dict]:
                    req = urllib.request.Request(
                        f"http://127.0.0.1:{port}/api/jobs/intel-batch",
                        data=json.dumps(payload).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    try:
                        with urllib.request.urlopen(req, timeout=5) as resp:
                            return resp.status, json.loads(resp.read().decode("utf-8"))
                    except urllib.error.HTTPError as he:
                        return he.code, json.loads(he.read().decode("utf-8"))

                # Auto Top-10 when nothing eligible -> 409 CONFLICT, queued=0
                code, data = _post({"limit": 10})
                self.assertEqual(code, 409)
                self.assertFalse(data["ok"])
                self.assertEqual(data["queued"], 0)

                # Explicit job_ids pointing only to messaging/sync URLs -> 409 CONFLICT, queued=0
                code2, data2 = _post({"job_ids": [j_msg, j_sync]})
                self.assertEqual(code2, 409)
                self.assertFalse(data2["ok"])
                self.assertEqual(data2["queued"], 0)

                # Busy guard -> 409 CONFLICT
                state.busy = True
                state.current_task = "Testing Busy"
                code3, data3 = _post({"limit": 5})
                self.assertEqual(code3, 409)
                self.assertFalse(data3["ok"])
                self.assertIn("Testing Busy", data3["message"])
                state.busy = False
            finally:
                srv.shutdown()
                srv.server_close()

    def test_v280_status_events_autosync_cron_and_archive_ghosted(self) -> None:
        import datetime as _dt
        from http.server import ThreadingHTTPServer
        import threading as _threading
        import urllib.request

        from jobauto.studio import StudioState, make_handler
        from jobauto.sync_status import SyncedApplication

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_p = root / "profile.json"
            shutil.copy(EXAMPLE_CONFIG, cfg_p)
            db_p = root / "jobs.db"

            state = StudioState(cfg_p, db_p, None)
            tr = state.tracker()

            # 1) Create 3 applied jobs: recent, old ghosted (>45d), and old with HR progress (>45d)
            _, j_recent = tr.upsert_job(
                platform="glints",
                external_id="g-rec",
                title="Odoo Developer",
                company="PT Active Co",
                location="Jakarta",
                url="https://glints.com/id/opportunities/jobs/rec-1",
                score=8,
            )
            tr.update_status(j_recent, "applied")

            _, j_ghost = tr.upsert_job(
                platform="linkedin",
                external_id="li-gh",
                title="Backend Engineer",
                company="PT Silent Corp",
                location="Jakarta",
                url="https://www.linkedin.com/jobs/view/999881/",
                score=7,
            )
            tr.update_status(j_ghost, "applied")

            _, j_old_hr = tr.upsert_job(
                platform="glints",
                external_id="g-hr",
                title="Senior Python Dev",
                company="PT Chatting HR",
                location="Remote",
                url="https://glints.com/id/opportunities/jobs/hr-1",
                score=8,
            )
            tr.update_status(j_old_hr, "applied")

            old_iso = (_dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(days=45)).isoformat(timespec="seconds")
            with tr._connect() as conn:
                conn.execute("UPDATE jobs SET applied_at = ?, discovered_at = ? WHERE id IN (?, ?)", (old_iso, old_iso, j_ghost, j_old_hr))
                conn.execute("UPDATE jobs SET portal_stage = 'HR Chat Started' WHERE id = ?", (j_old_hr,))

            # 2) Portal sync moves j_recent -> rejected and updates stage -> logs persistent status_events!
            tr.apply_portal_sync(
                [
                    SyncedApplication(
                        platform="glints",
                        title="Odoo Developer",
                        company="PT Active Co",
                        url="https://glints.com/id/opportunities/jobs/rec-1",
                        raw_status="Belum Sesuai",
                        mapped_status="rejected",
                        stage_label="Belum Sesuai",
                        external_id="g-rec",
                        source="portal",
                    )
                ]
            )
            self.assertEqual(tr.count_unread_events(), 1)
            evs = tr.list_status_events(days=7)
            self.assertEqual(len(evs), 1)
            self.assertEqual(evs[0]["old_status"], "applied")
            self.assertEqual(evs[0]["new_status"], "rejected")
            self.assertEqual(evs[0]["new_stage"], "Belum Sesuai")

            srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(state))
            port = srv.server_address[1]
            t = _threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                # 3) GET /api/tracker/events & POST /api/tracker/events/seen
                ev_res = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/tracker/events").read().decode())
                self.assertTrue(ev_res["ok"])
                self.assertEqual(ev_res["unread"], 1)

                req_seen = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/tracker/events/seen",
                    data=b"{}",
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                seen_res = json.loads(urllib.request.urlopen(req_seen).read().decode())
                self.assertTrue(seen_res["ok"])
                self.assertEqual(seen_res["unread"], 0)

                # 4) POST /api/tracker/archive-ghosted archives ONLY j_ghost (keeps j_old_hr with HR Chat Started!)
                req_arch = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/tracker/archive-ghosted",
                    data=json.dumps({"min_days": 30}).encode(),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                arch_res = json.loads(urllib.request.urlopen(req_arch).read().decode())
                self.assertTrue(arch_res["ok"])
                self.assertEqual(arch_res["archived"], 1)
                self.assertEqual(tr.get_job(j_ghost).status, "archived")
                self.assertEqual(tr.get_job(j_old_hr).status, "applied")

                # 5) POST /api/sync/schedule persists auto_sync_status in profile.json
                req_sch = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/sync/schedule",
                    data=json.dumps({"interval_minutes": 120, "include_gmail": True}).encode(),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                sch_res = json.loads(urllib.request.urlopen(req_sch).read().decode())
                self.assertTrue(sch_res["ok"])
                self.assertEqual(sch_res["auto_sync_minutes"], 120)
                self.assertGreater(sch_res["next_sync_in_sec"], 0)
            finally:
                srv.shutdown()
                srv.server_close()

            # Reload fresh StudioState -> auto_sync_minutes must persist from profile.json!
            state2 = StudioState(cfg_p, db_p, None)
            self.assertEqual(state2.auto_sync_minutes, 120)

    def test_v281_incremental_quick_sync_early_stop_and_accuracy(self) -> None:
        from jobauto.sync_status import SyncedApplication, _page_all_known_unchanged

        known = {
            "li-1": ("applied", "applied"),
            "li-2": ("applied", "applied"),
            "li-3": ("rejected", "not selected"),
            "li-4": ("archived", "applied"),
        }

        # 1) Page where all items are already known with identical status/stage -> True (can early-stop!)
        rec_same = [
            SyncedApplication(platform="linkedin", title="Role 1", company="Co A", url="https://linkedin.com/jobs/view/1", raw_status="Applied", mapped_status="applied", stage_label="Applied", external_id="li-1"),
            SyncedApplication(platform="linkedin", title="Role 4", company="Co D", url="https://linkedin.com/jobs/view/4", raw_status="Applied", mapped_status="applied", stage_label="Applied", external_id="li-4"),
        ]
        self.assertTrue(_page_all_known_unchanged(rec_same, known))

        # 2) Any brand-new job on the page -> MUST return False (never early-stop!)
        rec_new = [
            *rec_same,
            SyncedApplication(platform="linkedin", title="Brand New", company="Co New", url="https://linkedin.com/jobs/view/99", raw_status="Applied", mapped_status="applied", stage_label="Applied", external_id="li-99"),
        ]
        self.assertFalse(_page_all_known_unchanged(rec_new, known))

        # 3) Any status transition (applied -> rejected) -> MUST return False!
        rec_rej = [
            SyncedApplication(platform="linkedin", title="Role 1", company="Co A", url="https://linkedin.com/jobs/view/1", raw_status="No longer considering", mapped_status="rejected", stage_label="Not selected", external_id="li-1"),
        ]
        self.assertFalse(_page_all_known_unchanged(rec_rej, known))

        # 4) Any HR stage progress (Applied -> HR Chat Started) -> MUST return False!
        rec_hr = [
            SyncedApplication(platform="linkedin", title="Role 2", company="Co B", url="https://linkedin.com/jobs/view/2", raw_status="Chat Dimulai", mapped_status="applied", stage_label="HR Chat Started", external_id="li-2"),
        ]
        self.assertFalse(_page_all_known_unchanged(rec_hr, known))

        # 5) Empty known_state (first-time sync) -> MUST return False!
        self.assertFalse(_page_all_known_unchanged(rec_same, {}))
        self.assertFalse(_page_all_known_unchanged(rec_same, None))

    def test_v282_ghost_risk_old_jobs_and_linkedin_archived_status(self) -> None:
        import datetime as _dt
        from jobauto.platforms.base import parse_job_intel_payload
        from jobauto.sync_status import _parse_linkedin_items

        # 1) Old listing (>=45 days) without "reposted" MUST still be flagged Ghost Risk
        old_date = (_dt.date.today() - _dt.timedelta(days=90)).isoformat()
        ld = json.dumps({"@type": "JobPosting", "datePosted": old_date})
        intel = parse_job_intel_payload(body_text="Backend Engineer full description", ld_json_blocks=[ld])
        self.assertEqual(intel["signal"], "ghost")
        self.assertIn("Ghost Risk", str(intel["signal_label"]))
        self.assertGreaterEqual(int(intel["posted_days"]), 89)

        # 2) LinkedIn Archived tab item without rejection text maps directly to 'archived' (not active 'applied')
        arch_recs = _parse_linkedin_items(
            [
                {
                    "jid": "4440001",
                    "segs": ["Software Engineer", "GoTo Group · Jakarta"],
                    "cardText": "Software Engineer\nGoTo Group · Jakarta",
                },
                {
                    "jid": "4440002",
                    "segs": ["Odoo Developer", "PT Reject Co · Jakarta", "No longer considering"],
                    "cardText": "Odoo Developer\nPT Reject Co\nApplication status: No longer considering",
                },
            ],
            seen_ids=set(),
            forced_st="",
            default_lbl="Archived",
        )
        by_id = {r.external_id: r for r in arch_recs}
        self.assertEqual(by_id["4440001"].mapped_status, "archived")
        self.assertEqual(by_id["4440001"].stage_label, "Archived")
        self.assertEqual(by_id["4440002"].mapped_status, "rejected")

    def test_v283_stage_priority_guard_no_pingpong(self) -> None:
        from jobauto.sync_status import SyncedApplication, _page_all_known_unchanged

        with tempfile.TemporaryDirectory() as tmp:
            tr = JobTracker(Path(tmp) / "jobs.db")
            _, jid = tr.upsert_job(
                platform="linkedin",
                external_id="li-bri-1",
                title="BRI IT Specialist",
                company="PT Bank Rakyat Indonesia",
                location="Jakarta",
                url="https://www.linkedin.com/jobs/view/991001/",
                score=8,
            )
            tr.update_status(jid, "applied")

            # 1) Gmail promotes job to interview with rich Gmail stage label
            tr.apply_portal_sync(
                [
                    SyncedApplication(
                        platform="linkedin",
                        title="BRI IT Specialist",
                        company="PT Bank Rakyat Indonesia",
                        url="https://www.linkedin.com/jobs/view/991001/",
                        raw_status="BRI IT Hiring - Online Assessment Information",
                        mapped_status="interview",
                        stage_label="Gmail: BRI IT Hiring - Online Assessment Information",
                        external_id="li-bri-1",
                        source="gmail",
                    )
                ]
            )
            self.assertEqual(tr.get_job(jid).portal_stage, "Gmail: BRI IT Hiring - Online Assessment Information")
            self.assertEqual(tr.count_unread_events(), 1)
            tr.mark_events_seen()

            # 2) Subsequent LinkedIn portal sync sees generic 'Applied' and an older Gmail email sees 'Viewed by HR'
            #    NEITHER may overwrite the richer 'Gmail: BRI IT Hiring...' label or spawn ping-pong status_events!
            tr.apply_portal_sync(
                [
                    SyncedApplication(
                        platform="linkedin",
                        title="BRI IT Specialist",
                        company="PT Bank Rakyat Indonesia",
                        url="https://www.linkedin.com/jobs/view/991001/",
                        raw_status="Applied",
                        mapped_status="applied",
                        stage_label="Applied",
                        external_id="li-bri-1",
                        source="portal",
                    ),
                    SyncedApplication(
                        platform="linkedin",
                        title="BRI IT Specialist",
                        company="PT Bank Rakyat Indonesia",
                        url="https://www.linkedin.com/jobs/view/991001/",
                        raw_status="Application viewed",
                        mapped_status="applied",
                        stage_label="Viewed by HR",
                        external_id="li-bri-1",
                        source="gmail",
                    ),
                ]
            )
            self.assertEqual(tr.get_job(jid).status, "interview")
            self.assertEqual(tr.get_job(jid).portal_stage, "Gmail: BRI IT Hiring - Online Assessment Information")
            self.assertEqual(tr.count_unread_events(), 0)

            # 3) _page_all_known_unchanged treats interview-promoted job seen as 'Applied' on portal as unchanged
            known = {"li-bri-1": ("interview", "gmail: bri it hiring - online assessment information")}
            rec_portal = [
                SyncedApplication(
                    platform="linkedin",
                    title="BRI IT Specialist",
                    company="PT Bank Rakyat Indonesia",
                    url="https://www.linkedin.com/jobs/view/991001/",
                    raw_status="Applied",
                    mapped_status="applied",
                    stage_label="Applied",
                    external_id="li-bri-1",
                    source="portal",
                )
            ]
            self.assertTrue(_page_all_known_unchanged(rec_portal, known))

    def test_v290_complete_cloud_sync_skipped_events_and_debounce(self) -> None:
        from jobauto.cloud_sync import build_cloud_snapshot, merge_cloud_snapshot
        from jobauto.sync_status import SyncedApplication

        with tempfile.TemporaryDirectory() as dev_a_s, tempfile.TemporaryDirectory() as dev_b_s:
            dev_a, dev_b = Path(dev_a_s), Path(dev_b_s)
            (dev_a / "data").mkdir(parents=True)
            (dev_b / "data").mkdir(parents=True)

            tr_a = JobTracker(dev_a / "data" / "jobs.db")
            _, j_skip_a = tr_a.upsert_job(
                platform="dealls",
                external_id="d-skip-1",
                title="Software Engineer",
                company="PT Ultra Sakti",
                location="Jakarta",
                url="https://dealls.com/loker/software-engineer~pt-ultra-sakti",
                score=7,
            )
            tr_a.update_status(j_skip_a, "skipped")

            _, j_iv_a = tr_a.upsert_job(
                platform="jobstreet",
                external_id="js-iv-1",
                title="Odoo Developer",
                company="Sari Tirta Group",
                location="Jakarta",
                url="https://id.jobstreet.com/id/job/999111",
                score=9,
            )
            tr_a.update_status(j_iv_a, "applied")
            tr_a.apply_portal_sync(
                [
                    SyncedApplication(
                        platform="jobstreet",
                        title="Odoo Developer",
                        company="Sari Tirta Group",
                        url="https://id.jobstreet.com/id/job/999111",
                        raw_status="Undangan Tes Online",
                        mapped_status="interview",
                        stage_label="Gmail: Undangan Tes Online",
                        external_id="js-iv-1",
                        source="gmail",
                    )
                ]
            )
            self.assertEqual(tr_a.count_unread_events(), 1)

            # Device B still has d-skip-1 as 'new' with old badge company 'Penuh waktu' and js-iv-1 with generic 'Applied'
            tr_b = JobTracker(dev_b / "data" / "jobs.db")
            tr_b.upsert_job(
                platform="dealls",
                external_id="d-skip-1",
                title="Software Engineer",
                company="Penuh waktu",
                location="Jakarta",
                url="https://dealls.com/loker/software-engineer~pt-ultra-sakti",
                score=7,
            )
            _, j_iv_b = tr_b.upsert_job(
                platform="jobstreet",
                external_id="js-iv-1",
                title="Odoo Developer",
                company="Sari Tirta Group",
                location="Jakarta",
                url="https://id.jobstreet.com/id/job/999111",
                score=9,
            )
            tr_b.update_status(j_iv_b, "applied")
            with tr_b._connect() as conn:  # B is the stale device: its status edit is older than A's
                conn.execute("UPDATE jobs SET status_ts = 1 WHERE id = ?", (j_iv_b,))

            snap_bytes, _ = build_cloud_snapshot(dev_a)
            merge_cloud_snapshot(dev_b, snap_bytes)

            all_b = {j.external_id: j for j in tr_b.list_jobs(limit=20)}
            # 1) skipped beats new, and cleaned company replaces 'Penuh waktu'
            self.assertEqual(all_b["d-skip-1"].status, "skipped")
            self.assertEqual(all_b["d-skip-1"].company, "PT Ultra Sakti")
            # 2) interview + rich Gmail stage preserved
            self.assertEqual(all_b["js-iv-1"].status, "interview")
            self.assertEqual(all_b["js-iv-1"].portal_stage, "Gmail: Undangan Tes Online")
            # 3) status_events synced cleanly (and re-merging produces zero duplicates!)
            self.assertEqual(len(tr_b.list_status_events(days=7)), 1)
            merge_cloud_snapshot(dev_b, snap_bytes)
            self.assertEqual(len(tr_b.list_status_events(days=7)), 1)

            # 4) Synthetic '?jobauto_sync=' JobStreet URL auto-upgrades to real public /id/job/{id} URL on portal sync
            _, j_syn = tr_b.upsert_job(
                platform="jobstreet",
                external_id="saritirtagroup::odoodeveloper",
                title="Odoo Developer / ERP Developer",
                company="Sari Tirta Group",
                location="Jakarta",
                url="https://id.jobstreet.com/id/my-activity/applied-jobs?jobauto_sync=saritirtagroup::odoodeveloper",
                score=8,
            )
            tr_b.update_status(j_syn, "interview")
            tr_b.apply_portal_sync(
                [
                    SyncedApplication(
                        platform="jobstreet",
                        title="Odoo Developer / ERP Developer",
                        company="Sari Tirta Group",
                        url="https://id.jobstreet.com/id/job/95123456",
                        raw_status="Applied",
                        mapped_status="applied",
                        stage_label="Applied",
                        external_id="95123456",
                        source="portal",
                    )
                ]
            )
            self.assertEqual(tr_b.get_job(j_syn).url, "https://id.jobstreet.com/id/job/95123456")
            self.assertEqual(tr_b.get_job(j_syn).status, "interview")

    def test_v2100_multi_profile_isolation_browser_cloud_and_selective_reset(self) -> None:
        from http.server import ThreadingHTTPServer
        import threading as _threading
        import urllib.request
        import zipfile as _zipfile

        from jobauto.browser import profile_browser_spec
        from jobauto.cloud_sync import build_cloud_snapshot, cloud_snapshot_filename
        from unittest import mock

        from jobauto import studio as studio_mod
        from jobauto.studio import StudioState, make_handler

        # 1) Browser profile & CDP port strict isolation
        p_def, dir_def, url_def = profile_browser_spec("default", "chrome")
        p_w, dir_w, url_w = profile_browser_spec("cv-widha-allifa-subyantoro", "chrome")
        self.assertEqual((p_def, dir_def, url_def), (9222, "chrome-job-auto", "http://localhost:9222"))
        self.assertNotEqual(p_w, 9222)
        self.assertNotEqual(p_w, 9223)
        self.assertTrue(9230 <= p_w <= 9299)
        self.assertTrue(dir_w.startswith("chrome-job-auto-"))
        self.assertEqual(profile_browser_spec("cv-widha-allifa-subyantoro", "chrome")[0], p_w)  # deterministic

        # 2) Cloud snapshot filename & strict per-profile packing isolation
        self.assertEqual(cloud_snapshot_filename("default"), "jobauto-cloud-sync-v1.zip")
        self.assertEqual(cloud_snapshot_filename("widha"), "jobauto-cloud-sync-widha.zip")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "profiles").mkdir(parents=True)
            (root / "resumes").mkdir(parents=True)
            (root / "data").mkdir(parents=True)
            (root / "resumes" / "aditya.pdf").write_bytes(b"%PDF-1.4 aditya")
            (root / "resumes" / "widha.pdf").write_bytes(b"%PDF-1.4 widha")
            (root / "profile.json").write_text(
                json.dumps({"candidate": {"full_name": "Aditya", "resume_path": str(root / "resumes" / "aditya.pdf")}}),
                encoding="utf-8",
            )
            (root / "profiles" / "widha.json").write_text(
                json.dumps({"candidate": {"full_name": "Widha", "resume_path": str(root / "resumes" / "widha.pdf")}}),
                encoding="utf-8",
            )
            tr_a = JobTracker(root / "data" / "jobs.db")
            tr_a.upsert_job(platform="linkedin", external_id="a1", title="Odoo Dev", company="Co A", location="Jkt", url="https://linkedin.com/jobs/view/1")
            tr_w = JobTracker(root / "data" / "widha.db")
            tr_w.upsert_job(platform="jobstreet", external_id="w1", title="English Teacher", company="School W", location="Ygy", url="https://id.jobstreet.com/id/job/2")

            snap_a, man_a = build_cloud_snapshot(root, profile_id="default")
            snap_w, man_w = build_cloud_snapshot(root, profile_id="widha")
            self.assertEqual(man_a["total_jobs"], 1)
            self.assertEqual(man_w["total_jobs"], 1)
            with _zipfile.ZipFile(io.BytesIO(snap_a)) as zfa:
                names_a = set(zfa.namelist())
                self.assertIn("resumes/aditya.pdf", names_a)
                self.assertNotIn("resumes/widha.pdf", names_a)
                self.assertNotIn("profiles/widha.json", names_a)
                self.assertNotIn("data/widha_jobs_snapshot.json", names_a)
            with _zipfile.ZipFile(io.BytesIO(snap_w)) as zfw:
                names_w = set(zfw.namelist())
                self.assertIn("resumes/widha.pdf", names_w)
                self.assertIn("profiles/widha.json", names_w)
                self.assertIn("data/widha_jobs_snapshot.json", names_w)
                self.assertNotIn("resumes/aditya.pdf", names_w)
                self.assertNotIn("profile.json", names_w)
                self.assertNotIn("data/jobs_jobs_snapshot.json", names_w)

            # 3) Selective Reset API (scope='search' keeps applied; scope='sync' keeps new; never touches other DB)
            # Point studio's data dir at the temp root so tombstones / reset backups never land in the real data/.
            with mock.patch.multiple(studio_mod, ROOT_DIR=root, DATA_DIR=root / "data"):
                cfg_p = root / "test_prof.json"
                shutil.copy(EXAMPLE_CONFIG, cfg_p)
                db_p = root / "test_reset.db"
                st = StudioState(cfg_p, db_p, None)
                tr_r = st.tracker()
                _, j_new = tr_r.upsert_job(platform="glints", external_id="n1", title="New Job", company="NewCo", location="Jkt", url="https://glints.com/id/opportunities/jobs/n1")
                _, j_app = tr_r.upsert_job(platform="glints", external_id="a1", title="Applied Job", company="AppCo", location="Jkt", url="https://glints.com/id/opportunities/jobs/a1")
                tr_r.update_status(j_app, "applied")

                srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(st))
                port = srv.server_address[1]
                t = _threading.Thread(target=srv.serve_forever, daemon=True)
                t.start()
                try:
                    def _reset(scope: str) -> dict:
                        req = urllib.request.Request(
                            f"http://127.0.0.1:{port}/api/reset-db",
                            data=json.dumps({"scope": scope}).encode(),
                            headers={"Content-Type": "application/json"},
                            method="POST",
                        )
                        return json.loads(urllib.request.urlopen(req, timeout=5).read().decode())

                    # Reset ONLY search queue -> j_new deleted, j_app preserved!
                    r1 = _reset("search")
                    self.assertTrue(r1["ok"])
                    self.assertEqual(r1["deleted"], 1)
                    self.assertIsNone(tr_r.get_job(j_new))
                    self.assertIsNotNone(tr_r.get_job(j_app))

                    # Add another new job, then reset ONLY sync history -> j_app deleted, j_new2 preserved!
                    _, j_new2 = tr_r.upsert_job(platform="glints", external_id="n2", title="New Job 2", company="NewCo2", location="Jkt", url="https://glints.com/id/opportunities/jobs/n2")
                    r2 = _reset("sync")
                    self.assertTrue(r2["ok"])
                    self.assertEqual(r2["deleted"], 1)
                    self.assertIsNone(tr_r.get_job(j_app))
                    self.assertIsNotNone(tr_r.get_job(j_new2))

                    # Reset ALL -> empty active DB, while tr_w (other profile DB) still untouched!
                    r3 = _reset("all")
                    self.assertTrue(r3["ok"])
                    self.assertEqual(len(tr_r.list_jobs(limit=50)), 0)
                    self.assertEqual(len(tr_w.list_jobs(limit=50)), 1)
                finally:
                    srv.shutdown()
                    srv.server_close()

    def test_mobile_companion_handoff_and_heartbeat(self) -> None:
        """Web/Mobile Companion handoff: desktop_heartbeat_at + mobile_requests.json roundtrip per profile."""
        import zipfile
        from jobauto.cloud_sync import (
            build_cloud_snapshot,
            load_mobile_requests,
            merge_cloud_snapshot,
            save_mobile_requests,
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data").mkdir(parents=True)
            (root / "profile.json").write_text(json.dumps({"candidate": {"full_name": "Aditya"}}), encoding="utf-8")

            # 1. Desktop snapshot includes desktop_heartbeat_at
            z_desk, man = build_cloud_snapshot(root, profile_id="default")
            self.assertTrue(man.get("desktop_heartbeat_at"))

            # 2. Simulate Mobile Companion writing data/mobile_requests.json into the ZIP
            buf = io.BytesIO()
            with zipfile.ZipFile(io.BytesIO(z_desk), "r") as zin, zipfile.ZipFile(buf, "w") as zout:
                for info in zin.infolist():
                    zout.writestr(info, zin.read(info))
                zout.writestr(
                    "data/mobile_requests.json",
                    json.dumps(
                        {
                            "intel_urls": ["https://id.jobstreet.com/id/job/94947678"],
                            "request_sync": True,
                            "request_search": True,
                            "search_query": "Odoo Remote",
                            "requested_at": "2026-12-02T07:10:00+00:00",
                        }
                    ),
                )

            # 3. Desktop merges mobile ZIP -> mobile_requests persisted locally & returned in summary
            merged = merge_cloud_snapshot(root, buf.getvalue(), profile_id="default")
            mreq = merged.get("mobile_requests") or {}
            self.assertTrue(mreq.get("request_sync"))
            self.assertTrue(mreq.get("request_search"))
            self.assertEqual(mreq.get("search_query"), "Odoo Remote")
            self.assertEqual(mreq.get("intel_urls"), ["https://id.jobstreet.com/id/job/94947678"])

            # 4. Persisted per profile and re-packed into next Desktop snapshot
            loaded = load_mobile_requests(root, "default")
            self.assertTrue(loaded.get("request_sync"))
            save_mobile_requests(root, "default", {**loaded, "request_sync": False, "request_search": False, "intel_urls": [], "last_fulfilled_at": "2026-12-02T07:12:00+00:00", "last_fulfilled_summary": "Done"})

            # 5. Anti-loop guard: re-merging the OLD mobile ZIP (requested_at=07:10 < last_fulfilled_at=07:12)
            # MUST NOT resurrect request_sync=True!
            remerged = merge_cloud_snapshot(root, buf.getvalue(), profile_id="default")
            mreq_after = remerged.get("mobile_requests") or {}
            self.assertFalse(mreq_after.get("request_sync"))
            self.assertFalse(mreq_after.get("request_search"))
            self.assertEqual(mreq_after.get("intel_urls"), [])

            z_next, _ = build_cloud_snapshot(root, profile_id="default")
            with zipfile.ZipFile(io.BytesIO(z_next), "r") as zf:
                self.assertIn("data/mobile_requests.json", zf.namelist())
                back = json.loads(zf.read("data/mobile_requests.json").decode("utf-8"))
                self.assertFalse(back["request_sync"])
                self.assertEqual(back["last_fulfilled_summary"], "Done")

    def test_v2110_company_due_diligence_and_salary_estimate(self) -> None:
        """v2.11.0: Global+ID green/red flag scanner, salary extraction, SQLite cache, and Cloud Sync merge."""
        import zipfile
        from jobauto.company_review import (
            analyze_internal_company_signals,
            compute_company_verdict,
            normalize_company_key,
        )
        from jobauto.cloud_sync import build_cloud_snapshot, merge_cloud_snapshot

        # 1. Red flag detection (Indonesian + English clauses)
        g_red, r_red, d_red = analyze_internal_company_signals(
            "PT Toxic Example",
            job_dict={"description": "Syarat tahan ijazah asli dan ada penalti resign 12 bulan. Unpaid overtime expected."},
        )
        v_red = compute_company_verdict("PT Toxic Example", green_flags=g_red, red_flags=r_red, internal_delta=d_red)
        self.assertEqual(v_red["verdict"], "red")
        self.assertGreaterEqual(len(v_red["red_flags"]), 2)

        # 2. Green flag + global rating + multi-currency salary extraction from snippets
        g_ok, r_ok, d_ok = analyze_internal_company_signals(
            "Acme Global Tech",
            job_dict={"description": "Full remote, health insurance, learning budget, and performance bonus.", "work_mode": "remote"},
        )
        v_ok = compute_company_verdict(
            "Acme Global Tech",
            sources=[
                {
                    "name": "Glassdoor",
                    "rating": 4.3,
                    "reviews": 120,
                    "url": "https://example.com/glassdoor/acme",
                    "snippet": "Great work-life balance and competitive salary Rp 20 - 30 jt per month.",
                }
            ],
            green_flags=g_ok,
            red_flags=r_ok,
            internal_delta=d_ok,
        )
        self.assertEqual(v_ok["verdict"], "green")
        self.assertEqual(v_ok["rating"], 4.3)
        self.assertIsNotNone(v_ok["salary_estimate"])
        self.assertIn("20", v_ok["salary_estimate"]["range"])

        # 3. SQLite company_reviews cache + Cloud Sync ZIP roundtrip
        with tempfile.TemporaryDirectory() as tmp1, tempfile.TemporaryDirectory() as tmp2:
            r1, r2 = Path(tmp1), Path(tmp2)
            (r1 / "data").mkdir(parents=True)
            (r2 / "data").mkdir(parents=True)
            tr1 = JobTracker(r1 / "data" / "jobs.db")
            ckey = normalize_company_key("Acme Global Tech")
            tr1.save_company_review(ckey, "Acme Global Tech", v_ok)
            zbytes, _ = build_cloud_snapshot(r1, profile_id="default")
            with zipfile.ZipFile(io.BytesIO(zbytes), "r") as zf:
                self.assertIn("data/jobs_company_reviews.json", zf.namelist())
            merge_cloud_snapshot(r2, zbytes, profile_id="default")
            tr2 = JobTracker(r2 / "data" / "jobs.db")
            restored = tr2.get_company_review(ckey)
            self.assertIsNotNone(restored)
            self.assertEqual(restored["verdict"], "green")
            self.assertEqual(restored["rating"], 4.3)


class UnwrapLinkedinRedirectTests(unittest.TestCase):
    def test_only_http_targets_are_unwrapped(self) -> None:
        from jobauto.sync_status import _unwrap_linkedin_redirect

        ok = "https://www.linkedin.com/safety/go/?url=https%3A%2F%2Facme.com%2Fjobs&trk=x"
        self.assertEqual(_unwrap_linkedin_redirect(ok), "https://acme.com/jobs")
        bad = "https://www.linkedin.com/safety/go/?url=javascript%3Aalert(1)"
        self.assertEqual(_unwrap_linkedin_redirect(bad), bad)
        data = "https://www.linkedin.com/safety/go/?url=data%3Atext%2Fhtml%2C%3Cscript%3E"
        self.assertEqual(_unwrap_linkedin_redirect(data), data)


class _FakeDrive:
    """In-memory Drive appDataFolder: enough of files.list/get/update/create/delete for sync_with_google_drive."""

    def __init__(self) -> None:
        self.files: dict[str, dict[str, object]] = {}
        self.seq = 0
        self.uploads: list[str] = []
        self.bump_once: set[str] = set()

    def add(self, name: str, data: bytes) -> str:
        self.seq += 1
        fid = f"f{self.seq}"
        self.files[fid] = {"id": fid, "name": name, "data": data, "version": 1, "modifiedTime": f"2026-12-01T00:00:{self.seq:02d}Z"}
        return fid

    def find(self, _tok: str, filename: str) -> list[dict[str, object]]:
        hits = [dict(f) for f in self.files.values() if f["name"] == filename]
        return sorted(hits, key=lambda f: str(f["modifiedTime"]), reverse=True)

    def download(self, _tok: str, fid: str) -> bytes:
        return bytes(self.files[fid]["data"])  # type: ignore[arg-type]

    def meta(self, _tok: str, fid: str) -> dict[str, object]:
        if fid in self.bump_once:  # another device uploads between our download and our upload
            self.bump_once.discard(fid)
            self.files[fid]["version"] = int(self.files[fid]["version"]) + 1  # type: ignore[arg-type]
        return {"id": fid, "version": str(self.files[fid]["version"])}

    def upload(self, _tok: str, data: bytes, *, existing_file_id: str = "", filename: str = "") -> dict[str, object]:
        self.uploads.append(filename)
        if existing_file_id:
            f = self.files[existing_file_id]
            f["data"], f["version"] = data, int(f["version"]) + 1  # type: ignore[arg-type]
            f["modifiedTime"] = "2026-12-02T00:00:00Z"
            return {"id": existing_file_id, "version": str(f["version"])}
        fid = self.add(filename, data)
        return {"id": fid, "version": "1"}

    def delete(self, _tok: str, fid: str) -> None:
        self.files.pop(fid, None)

    def blobs(self, _tok: str) -> dict[str, str]:
        return {str(f["name"]): fid for fid, f in self.files.items() if str(f["name"]).startswith("resume-")}

    def patch(self):  # noqa: ANN201
        from unittest import mock

        from jobauto import cloud_sync as cs

        return mock.patch.multiple(
            cs,
            ensure_valid_access_token=lambda p: ("tok", cs.load_cloud_auth(p)),
            find_cloud_snapshots=self.find,
            download_cloud_snapshot=self.download,
            get_drive_file_meta=self.meta,
            upload_cloud_snapshot=self.upload,
            delete_drive_file=self.delete,
            list_resume_blobs=self.blobs,
        )


class CloudSyncV2Tests(unittest.TestCase):
    BASE_ROW = {
        "platform": "linkedin",
        "external_id": "li-1",
        "title": "Odoo Developer",
        "company": "Acme",
        "url": "https://www.linkedin.com/jobs/view/1",
        "status": "new",
        "updated_at": "2026-11-01T00:00:00+00:00",
        "discovered_at": "2026-11-01T00:00:00+00:00",
    }

    def test_merge_fixtures_python_and_node_agree(self) -> None:
        import subprocess
        import time as _time

        from jobauto.cloud_sync import merge_jobs_into_db
        from jobauto.tracker import JOB_TS_COLUMNS

        fx_dir = Path(__file__).resolve().parent / "fixtures"
        cases = json.loads((fx_dir / "merge_cases.json").read_text(encoding="utf-8"))
        now_ms = int(_time.time() * 1000)
        future = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=1)).isoformat(timespec="seconds")
        resolve = lambda v: now_ms if v == "NOW" else future if v == "FUTURE" else v  # noqa: E731

        def row(spec: dict | None) -> dict | None:
            if spec is None:
                return None
            r = dict(self.BASE_ROW)
            if not spec.get("_legacy"):
                r.update({c: 0 for c in JOB_TS_COLUMNS})
            r.update({k: resolve(v) for k, v in spec.items() if k != "_legacy"})
            return r

        py_rows: dict[str, dict | None] = {}
        for tc in cases:
            with tempfile.TemporaryDirectory() as td:
                db = Path(td) / "jobs.db"
                local, cloud = row(tc["local"]), row(tc.get("cloud"))
                tombs = [dict(t, deleted_at=resolve(t["deleted_at"])) for t in tc.get("tombstones", [])]
                if local:
                    merge_jobs_into_db(db, [local])
                merge_jobs_into_db(db, [cloud] if cloud else [], tombs)
                got = JobTracker(db)._connect
                with got() as conn:
                    r = conn.execute("SELECT * FROM jobs").fetchone()
                py_rows[tc["name"]] = dict(r) if r else None

        for tc in cases:
            exp, got_row = tc["expect"], py_rows[tc["name"]]
            if exp.get("_absent"):
                self.assertIsNone(got_row, tc["name"])
                continue
            self.assertIsNotNone(got_row, tc["name"])
            for k, v in exp.items():
                self.assertEqual(got_row[k], v, f"python {tc['name']}.{k}")

        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed; JS half of the shared merge fixtures skipped")
        out = subprocess.run([node, str(fx_dir / "run_merge_cases.js")], capture_output=True, text=True, timeout=60, check=True)
        for res in json.loads(out.stdout):
            tc = next(c for c in cases if c["name"] == res["name"])
            if tc["expect"].get("_absent"):
                self.assertIsNone(res["row"], res["name"])
                continue
            for k, v in tc["expect"].items():
                self.assertEqual(res["row"][k], v, f"node {res['name']}.{k}")
            # Python and JS agree on every synced field, not only the asserted ones
            for k in ("status", "portal_stage", "notes", "interview_at", "interview_link", "hr_name", "intel_json") + JOB_TS_COLUMNS:
                self.assertEqual(str(res["row"].get(k) or ""), str(py_rows[res["name"]].get(k) or ""), f"parity {res['name']}.{k}")

    def test_hlc_prefs_lww_and_profile_per_item_merge(self) -> None:
        from jobauto.cloud_sync import (
            build_cloud_snapshot,
            hlc_now,
            hlc_observe,
            load_prefs,
            merge_cloud_snapshot,
            merge_prefs,
            set_prefs,
        )

        a = hlc_now()
        self.assertGreater(hlc_now(), a)
        hlc_observe(a + 10**9)  # a device with a clock far ahead: we must still order after it
        self.assertGreater(hlc_now(), a + 10**9)

        merged = merge_prefs({"lang": {"v": "en", "at": 5, "dev": "a"}, "theme": {"v": "dark", "at": 9, "dev": "a"}},
                             {"lang": {"v": "id", "at": 7, "dev": "b"}, "theme": {"v": "light", "at": 3, "dev": "b"}})
        self.assertEqual((merged["lang"]["v"], merged["theme"]["v"]), ("id", "dark"))

        with tempfile.TemporaryDirectory() as a_s, tempfile.TemporaryDirectory() as b_s:
            dev_a, dev_b = Path(a_s), Path(b_s)
            base = {
                "candidate": {"full_name": "Aditya"},
                "filters": {"exclude_companies": ["badcorp", "spamco"], "keyword_weights": {"odoo": 3}},
                "screening_answers": {"notice period": "30", "relocate": "yes"},
                "ai": {"provider": "openai", "api_key": "sk-secret-A"},
                "auto_watch": {"interval_minutes": 0},
            }
            for d in (dev_a, dev_b):
                (d / "data").mkdir()
                (d / "profile.json").write_text(json.dumps(base), encoding="utf-8")
            # Baseline sync both ways so both devices share clocks
            snap, _ = build_cloud_snapshot(dev_a, profile_id="default")
            merge_cloud_snapshot(dev_b, snap, profile_id="default")

            # A: unblock spamco, delete a Q&A, change auto-watch interval, new theme pref
            pa = json.loads((dev_a / "profile.json").read_text(encoding="utf-8"))
            pa["filters"]["exclude_companies"] = ["badcorp"]
            del pa["screening_answers"]["relocate"]
            pa["auto_watch"]["interval_minutes"] = 30
            (dev_a / "profile.json").write_text(json.dumps(pa), encoding="utf-8")
            set_prefs(dev_a, "default", {"theme": "dark"})
            # B (concurrently): blocks newco, edits a weight and its own API key
            pb = json.loads((dev_b / "profile.json").read_text(encoding="utf-8"))
            pb["filters"]["exclude_companies"].append("newco")
            pb["filters"]["keyword_weights"]["odoo"] = 5
            pb["ai"]["api_key"] = "sk-secret-B"
            (dev_b / "profile.json").write_text(json.dumps(pb), encoding="utf-8")

            snap_a, _ = build_cloud_snapshot(dev_a, profile_id="default")
            with zipfile.ZipFile(io.BytesIO(snap_a)) as zf:
                self.assertNotIn("sk-secret", zf.read("profile.json").decode("utf-8"))  # secrets never leave the device
            merge_cloud_snapshot(dev_b, snap_a, profile_id="default")
            snap_b, _ = build_cloud_snapshot(dev_b, profile_id="default")
            merge_cloud_snapshot(dev_a, snap_b, profile_id="default")

            for d, key in ((dev_a, "sk-secret-A"), (dev_b, "sk-secret-B")):
                p = json.loads((d / "profile.json").read_text(encoding="utf-8"))
                self.assertEqual(sorted(p["filters"]["exclude_companies"]), ["badcorp", "newco"], d)
                self.assertNotIn("relocate", p["screening_answers"])
                self.assertEqual(p["screening_answers"]["notice period"], "30")
                self.assertEqual(p["filters"]["keyword_weights"]["odoo"], 5)
                self.assertEqual(p["auto_watch"]["interval_minutes"], 30)
                self.assertEqual(p["ai"]["api_key"], key)
                self.assertNotIn("_meta", p)
            self.assertEqual(load_prefs(dev_b, "default")["theme"]["v"], "dark")

    def test_tombstones_events_uuid_and_old_schema_migration(self) -> None:
        import sqlite3

        from jobauto.cloud_sync import build_cloud_snapshot, merge_cloud_snapshot, record_deletions
        from jobauto.tracker import event_uuid

        with tempfile.TemporaryDirectory() as a_s, tempfile.TemporaryDirectory() as b_s:
            dev_a, dev_b = Path(a_s), Path(b_s)
            for d in (dev_a, dev_b):
                (d / "data").mkdir()
            tr_a = JobTracker(dev_a / "data" / "jobs.db")
            for ext in ("li-1", "li-2"):
                tr_a.upsert_job(platform="linkedin", external_id=ext, title=f"Dev {ext}", company="Acme",
                                location="Jakarta", url=f"https://www.linkedin.com/jobs/view/{ext}")
            with tr_a._connect() as conn:
                conn.execute("INSERT INTO status_events (job_id, title, company, platform, old_status, new_status, created_at) "
                             "VALUES (1, 'Dev li-1', 'Acme', 'linkedin', 'applied', 'interview', '2026-12-01T10:00:00+00:00')")
            snap, _ = build_cloud_snapshot(dev_a, profile_id="default")
            merge_cloud_snapshot(dev_b, snap, profile_id="default")
            tr_b = JobTracker(dev_b / "data" / "jobs.db")
            self.assertEqual(len(tr_b.list_jobs(limit=10)), 2)
            ev_b = tr_b.list_status_events(days=3650)
            self.assertEqual(len(ev_b), 1)
            merge_cloud_snapshot(dev_b, snap, profile_id="default")  # idempotent by uuid
            self.assertEqual(len(tr_b.list_status_events(days=3650)), 1)

            # A clears li-1 and all events (Reset), B is stale and still has them
            with tr_a._connect() as conn:
                ev_uuid = conn.execute("SELECT uuid FROM status_events").fetchone()["uuid"]
                conn.execute("DELETE FROM jobs WHERE external_id = 'li-1'")
                conn.execute("DELETE FROM status_events")
            record_deletions(dev_a, "default", "job", ["linkedin|li-1"])
            record_deletions(dev_a, "default", "event", [ev_uuid])
            snap_b_stale, _ = build_cloud_snapshot(dev_b, profile_id="default")
            merge_cloud_snapshot(dev_a, snap_b_stale, profile_id="default")  # stale device pushes old rows back
            self.assertEqual({j.external_id for j in tr_a.list_jobs(limit=10)}, {"li-2"})
            self.assertEqual(tr_a.list_status_events(days=3650), [])

            snap_a, _ = build_cloud_snapshot(dev_a, profile_id="default")
            merge_cloud_snapshot(dev_b, snap_a, profile_id="default")
            self.assertEqual({j.external_id for j in tr_b.list_jobs(limit=10)}, {"li-2"})
            self.assertEqual(tr_b.list_status_events(days=3650), [])
            # ...and B's next upload keeps it deleted for every other device
            snap_b, _ = build_cloud_snapshot(dev_b, profile_id="default")
            with zipfile.ZipFile(io.BytesIO(snap_b)) as zf:
                rows = json.loads(zf.read("data/jobs_jobs_snapshot.json"))
                self.assertEqual([r["external_id"] for r in rows], ["li-2"])
                self.assertIn("data/tombstones.json", zf.namelist())

        # Migration on a copy of an old-schema DB (pre-v2: no clocks, no event uuid)
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "old.db"
            conn = sqlite3.connect(db)
            conn.executescript(
                """
                CREATE TABLE jobs (id INTEGER PRIMARY KEY AUTOINCREMENT, platform TEXT NOT NULL, external_id TEXT NOT NULL,
                    title TEXT NOT NULL, company TEXT NOT NULL, location TEXT NOT NULL, url TEXT NOT NULL UNIQUE,
                    easy_apply INTEGER NOT NULL DEFAULT 0, score INTEGER NOT NULL DEFAULT 0, match_reason TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'new', notes TEXT NOT NULL DEFAULT '', discovered_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL, UNIQUE(platform, external_id));
                CREATE TABLE status_events (id INTEGER PRIMARY KEY AUTOINCREMENT, job_id INTEGER NOT NULL,
                    title TEXT NOT NULL DEFAULT '', company TEXT NOT NULL DEFAULT '', platform TEXT NOT NULL DEFAULT '',
                    old_status TEXT NOT NULL DEFAULT '', new_status TEXT NOT NULL DEFAULT '', old_stage TEXT NOT NULL DEFAULT '',
                    new_stage TEXT NOT NULL DEFAULT '', source TEXT NOT NULL DEFAULT 'portal', seen INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL);
                INSERT INTO jobs (platform, external_id, title, company, location, url, status, discovered_at, updated_at)
                    VALUES ('glints', 'g-1', 'QA', 'Beta', 'Bandung', 'https://glints.com/g-1', 'applied',
                            '2026-10-01T00:00:00+00:00', '2026-10-02T00:00:00+00:00');
                INSERT INTO status_events (job_id, title, company, platform, old_status, new_status, created_at)
                    VALUES (1, 'QA', 'Beta', 'glints', 'new', 'applied', '2026-10-02T00:00:00+00:00');
                """
            )
            conn.commit()
            conn.close()
            tr = JobTracker(db)
            JobTracker(db)  # second open: migration is idempotent
            with tr._connect() as c2:
                r = dict(c2.execute("SELECT * FROM jobs").fetchone())
                ev = dict(c2.execute("SELECT * FROM status_events").fetchone())
            self.assertEqual(r["status_ts"], 1790899200000)  # backfilled from updated_at
            self.assertEqual(r["notes_ts"], 1790899200000)
            self.assertEqual(ev["uuid"], event_uuid(ev))
            before = r["status_ts"]
            tr.update_status(1, "interview")
            with tr._connect() as c2:
                self.assertGreater(c2.execute("SELECT status_ts FROM jobs").fetchone()[0], before)  # trigger stamps edits

    def test_drive_sync_version_retry_duplicates_and_resume_dedupe(self) -> None:
        from jobauto.cloud_sync import build_cloud_snapshot, cloud_snapshot_filename, sync_with_google_drive

        drive = _FakeDrive()
        name = cloud_snapshot_filename("default")
        with tempfile.TemporaryDirectory() as a_s, tempfile.TemporaryDirectory() as b_s, tempfile.TemporaryDirectory() as c_s:
            dev_a, dev_b, dev_c = Path(a_s), Path(b_s), Path(c_s)
            for d in (dev_a, dev_b, dev_c):
                (d / "data").mkdir()
                (d / "data" / "cloud_auth.json").write_text(json.dumps({"access_token": "x", "auto_sync": True}), encoding="utf-8")
            (dev_a / "resumes").mkdir()
            (dev_a / "resumes" / "cv.pdf").write_bytes(b"%PDF-1.4 resume A")
            (dev_a / "profile.json").write_text(json.dumps({"candidate": {"resume_path": str(dev_a / "resumes" / "cv.pdf")}}), encoding="utf-8")
            JobTracker(dev_a / "data" / "jobs.db").upsert_job(platform="linkedin", external_id="a-1", title="Dev A", company="Acme",
                                                              location="Jakarta", url="https://www.linkedin.com/jobs/view/a-1")
            # Device C raced the first upload and created a duplicate same-name file holding job c-1
            JobTracker(dev_c / "data" / "jobs.db").upsert_job(platform="glints", external_id="c-1", title="Dev C", company="Cee",
                                                              location="Remote", url="https://glints.com/c-1")
            dup_bytes, _ = build_cloud_snapshot(dev_c, profile_id="default")
            drive.add(name, dup_bytes)

            with drive.patch():
                res = sync_with_google_drive(dev_a, dev_a / "data" / "cloud_auth.json", profile_id="default")
                self.assertTrue(res["ok"])
                self.assertEqual(len(drive.find("t", name)), 1)  # duplicate merged, then removed after upload
                self.assertIn("c-1", {j.external_id for j in JobTracker(dev_a / "data" / "jobs.db").list_jobs(limit=10)})
                self.assertEqual(sum(1 for n in drive.uploads if n.startswith("resume-")), 1)
                self.assertTrue(any(str(f["name"]).startswith("resume-") for f in drive.files.values()))
                with zipfile.ZipFile(io.BytesIO(drive.download("t", drive.find("t", name)[0]["id"]))) as zf:
                    self.assertFalse(any(n.startswith("resumes/") for n in zf.namelist()))  # resumes live outside the ZIP

                # Second sync (after a local edit): same resume content is not uploaded again; a concurrent writer forces one retry
                tr_a = JobTracker(dev_a / "data" / "jobs.db")
                tr_a.update_status(tr_a.list_jobs(limit=1)[0].id, "shortlisted")
                drive.bump_once.add(str(drive.find("t", name)[0]["id"]))
                uploads_before = len(drive.uploads)
                sync_with_google_drive(dev_a, dev_a / "data" / "cloud_auth.json", profile_id="default")
                self.assertEqual(drive.uploads[uploads_before:], [name])
                self.assertEqual(load_json(dev_a / "data" / "cloud_auth.json")["last_remote_version"], str(drive.find("t", name)[0]["version"]))

                # Device B pulls: gets jobs and the resume blob on demand, path localized
                sync_with_google_drive(dev_b, dev_b / "data" / "cloud_auth.json", profile_id="default")
                self.assertEqual((dev_b / "resumes" / "cv.pdf").read_bytes(), b"%PDF-1.4 resume A")
                self.assertEqual({j.external_id for j in JobTracker(dev_b / "data" / "jobs.db").list_jobs(limit=10)}, {"a-1", "c-1"})
                backups = list((dev_a / "data" / "backups").glob("*_pre_sync_v2_*"))
                self.assertTrue(backups)  # one-time safety copy before the first v2 merge

    def test_web_repack_passes_through_unknown_files_prefs_and_tombstones(self) -> None:
        import subprocess

        from jobauto.cloud_sync import build_cloud_snapshot, load_prefs, merge_cloud_snapshot, record_deletions, set_prefs

        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        with tempfile.TemporaryDirectory() as td:
            dev_a = Path(td) / "a"
            (dev_a / "data").mkdir(parents=True)
            (dev_a / "profile.json").write_text(json.dumps({"candidate": {"full_name": "Aditya"}}), encoding="utf-8")
            tr = JobTracker(dev_a / "data" / "jobs.db")
            for ext in ("li-1", "li-2"):
                tr.upsert_job(platform="linkedin", external_id=ext, title=f"Dev {ext}", company="Acme",
                              location="Jakarta", url=f"https://www.linkedin.com/jobs/view/{ext}")
            with tr._connect() as conn:
                conn.execute("DELETE FROM jobs WHERE external_id = 'li-1'")
            record_deletions(dev_a, "default", "job", ["linkedin|li-1"])
            set_prefs(dev_a, "default", {"theme": "dark"})
            snap, _ = build_cloud_snapshot(dev_a, profile_id="default")
            src, out = Path(td) / "in.zip", Path(td) / "out.zip"
            buf = io.BytesIO(snap)
            with zipfile.ZipFile(buf, "a") as zf:
                zf.writestr("data/future_feature.json", '{"keep": true}')
            src.write_bytes(buf.getvalue())
            subprocess.run([node, str(Path(__file__).resolve().parent / "fixtures" / "repack_roundtrip.js"), str(src), str(out)],
                           check=True, capture_output=True, timeout=60)
            with zipfile.ZipFile(src) as zi, zipfile.ZipFile(out) as zo:
                for name in ("data/future_feature.json", "profile.json", "data/tombstones.json"):
                    self.assertEqual(json.loads(zo.read(name)), json.loads(zi.read(name)), name)
                prefs = json.loads(zo.read("data/prefs.json"))
                self.assertEqual((prefs["theme"]["v"], prefs["web.tracker_mode"]["v"]), ("dark", "list"))
                self.assertEqual(json.loads(zo.read("manifest.json"))["device_name"], "JobAuto Web")
            merge_cloud_snapshot(dev_a, out.read_bytes(), profile_id="default")
            jobs = {j.external_id: j for j in tr.list_jobs(limit=10)}
            self.assertEqual(set(jobs), {"li-2"})
            self.assertEqual(jobs["li-2"].notes, "edited on phone")
            self.assertEqual(load_prefs(dev_a, "default")["web.tracker_mode"]["v"], "list")


    @staticmethod
    def _desktop(d: Path, ext: str) -> Path:
        (d / "data").mkdir(parents=True, exist_ok=True)
        auth = d / "data" / "cloud_auth.json"
        auth.write_text(json.dumps({"access_token": "x", "auto_sync": True}), encoding="utf-8")
        JobTracker(d / "data" / "jobs.db").upsert_job(platform="linkedin", external_id=ext, title=f"Dev {ext}", company="Acme",
                                                     location="Jakarta", url=f"https://www.linkedin.com/jobs/view/{ext}")
        return auth

    def test_two_desktops_converge_without_upload_ping_pong(self) -> None:
        from jobauto.cloud_sync import cloud_snapshot_filename, sync_with_google_drive

        drive = _FakeDrive()
        name = cloud_snapshot_filename("default")
        with tempfile.TemporaryDirectory() as a_s, tempfile.TemporaryDirectory() as b_s:
            dev_a, dev_b = Path(a_s), Path(b_s)
            auth_a, auth_b = self._desktop(dev_a, "a-1"), self._desktop(dev_b, "b-1")
            with drive.patch():
                for _ in range(2):  # convergence: each side pulls the other's job once
                    sync_with_google_drive(dev_a, auth_a, profile_id="default")
                    sync_with_google_drive(dev_b, auth_b, profile_id="default")
                settled = len(drive.uploads)
                for _ in range(3):  # what the 15s poll would do forever if every sync re-uploaded
                    sync_with_google_drive(dev_a, auth_a, profile_id="default")
                    sync_with_google_drive(dev_b, auth_b, profile_id="default")
                self.assertEqual(len(drive.uploads), settled)
                live = str(drive.find("t", name)[0]["version"])
                for d in (dev_a, dev_b):
                    self.assertEqual(load_json(d / "data" / "cloud_auth.json")["last_remote_version"], live)
                    self.assertEqual({j.external_id for j in JobTracker(d / "data" / "jobs.db").list_jobs(limit=10)}, {"a-1", "b-1"})
                # A real local edit still uploads
                tr = JobTracker(dev_a / "data" / "jobs.db")
                tr.update_status(next(j.id for j in tr.list_jobs(limit=10) if j.external_id == "b-1"), "applied")
                sync_with_google_drive(dev_a, auth_a, profile_id="default")
                self.assertEqual(len(drive.uploads), settled + 1)

    def test_duplicate_file_edited_meanwhile_is_not_deleted(self) -> None:
        from jobauto.cloud_sync import build_cloud_snapshot, cloud_snapshot_filename, sync_with_google_drive

        drive = _FakeDrive()
        name = cloud_snapshot_filename("default")
        with tempfile.TemporaryDirectory() as a_s, tempfile.TemporaryDirectory() as c_s:
            dev_a, dev_c = Path(a_s), Path(c_s)
            auth_a = self._desktop(dev_a, "a-1")
            self._desktop(dev_c, "c-1")
            extra_id = drive.add(name, build_cloud_snapshot(dev_c, profile_id="default")[0])
            drive.add(name, build_cloud_snapshot(dev_a, profile_id="default")[0])
            drive.bump_once.add(extra_id)  # the phone PATCHes the duplicate after we downloaded it
            with drive.patch():
                sync_with_google_drive(dev_a, auth_a, profile_id="default")
                self.assertIn(extra_id, set(drive.files))
                sync_with_google_drive(dev_a, auth_a, profile_id="default")  # next round merges it, then removes it
                self.assertNotIn(extra_id, drive.files)

    def test_list_resume_blobs_follows_next_page_token(self) -> None:
        from unittest import mock

        from jobauto import cloud_sync as cs

        pages = {"": {"files": [{"id": "1", "name": "resume-a.pdf"}], "nextPageToken": "p2"},
                 "p2": {"files": [{"id": "2", "name": "resume-b.pdf"}]}}
        urls: list[str] = []

        def fake_http(url: str, **_kw: object) -> dict:
            urls.append(url)
            tok = urllib.parse.parse_qs(urllib.parse.urlparse(url).query).get("pageToken", [""])[0]
            return pages[tok]

        with mock.patch.object(cs, "_http_json", fake_http):
            self.assertEqual(cs.list_resume_blobs("tok"), {"resume-a.pdf": "1", "resume-b.pdf": "2"})
        self.assertEqual(len(urls), 2)

    def test_write_json_is_safe_under_concurrent_writers(self) -> None:
        import threading as _threading

        from jobauto.cloud_sync import _write_json

        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "data" / "x_tombstones.json"
            errors: list[BaseException] = []

            def writer(n: int) -> None:
                for i in range(150):
                    try:
                        _write_json(target, [{"n": n, "i": i}])
                    except BaseException as exc:  # noqa: BLE001
                        errors.append(exc)

            threads = [_threading.Thread(target=writer, args=(n,)) for n in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(errors, [])
            self.assertEqual(len(json.loads(target.read_text(encoding="utf-8"))), 1)
            self.assertEqual([p.name for p in target.parent.iterdir()], [target.name])  # no stray temp files

    def test_sync_entry_points_are_single_flight_per_profile(self) -> None:
        import threading as _threading

        from jobauto.cloud_sync import CloudSyncBusy, profile_sync_lock, stamp_profile_changes, sync_with_google_drive

        drive = _FakeDrive()
        with tempfile.TemporaryDirectory() as a_s:
            dev_a = Path(a_s)
            auth_a = self._desktop(dev_a, "a-1")
            (dev_a / "profile.json").write_text(json.dumps({"candidate": {"full_name": "A"}}), encoding="utf-8")
            held, release = _threading.Event(), _threading.Event()

            def holder() -> None:
                with profile_sync_lock("default"):
                    held.set()
                    release.wait(5)

            th = _threading.Thread(target=holder)
            th.start()
            held.wait(5)
            try:
                with drive.patch():
                    with self.assertRaises(CloudSyncBusy):
                        sync_with_google_drive(dev_a, auth_a, profile_id="default", wait_sec=0.2)
                    self.assertEqual(drive.uploads, [])
                stamped = _threading.Event()
                st = _threading.Thread(target=lambda: (stamp_profile_changes(dev_a, "default"), stamped.set()))
                st.start()
                self.assertFalse(stamped.wait(0.3))  # profile stamping waits for the running merge
            finally:
                release.set()
                th.join()
            self.assertTrue(stamped.wait(5))
            st.join()

    def test_reachout_tombstone_applies_when_snapshot_has_no_reachouts_file(self) -> None:
        import os as _os
        import time as _time

        from jobauto.cloud_sync import build_cloud_snapshot, merge_cloud_snapshot, reachout_key, record_deletions

        with tempfile.TemporaryDirectory() as a_s, tempfile.TemporaryDirectory() as b_s:
            dev_a, dev_b = Path(a_s), Path(b_s)
            (dev_a / "data").mkdir()
            msg = {"id": "m-1", "sender": "HR", "url": "https://x/1"}
            ro_p = dev_a / "data" / "default_reachouts.json"
            ro_p.write_text(json.dumps([msg, {"id": "m-2"}]), encoding="utf-8")
            _os.utime(ro_p, (_time.time() - 3600, _time.time() - 3600))
            (dev_b / "data").mkdir()
            record_deletions(dev_b, "default", "reachout", [reachout_key(msg)])
            snap, _ = build_cloud_snapshot(dev_b, profile_id="default")
            with zipfile.ZipFile(io.BytesIO(snap)) as zf:
                self.assertNotIn("data/default_reachouts.json", zf.namelist())
            merge_cloud_snapshot(dev_a, snap, profile_id="default")
            self.assertEqual([m["id"] for m in json.loads(ro_p.read_text(encoding="utf-8"))], ["m-2"])


    @staticmethod
    def _studio_post(port: int, path: str, payload: dict) -> tuple[int, dict]:
        import urllib.error

        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode())
        except urllib.error.HTTPError as he:
            return he.code, json.loads(he.read().decode())

    def test_studio_reset_writes_scoped_job_tombstones_and_keeps_empty_reachouts_file(self) -> None:
        from unittest import mock

        from jobauto import studio as studio_mod
        from jobauto.cloud_sync import load_tombstones

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data").mkdir()
            cfg_p = root / "widha.json"
            shutil.copy(EXAMPLE_CONFIG, cfg_p)
            with mock.patch.object(studio_mod, "ROOT_DIR", root), mock.patch.object(studio_mod, "DATA_DIR", root / "data"):
                st = StudioState(cfg_p, root / "data" / "widha.db", None)
                tr = st.tracker()
                tr.upsert_job(platform="glints", external_id="n1", title="New", company="N", location="J", url="https://glints.com/n1")
                _, j_app = tr.upsert_job(platform="glints", external_id="a1", title="App", company="A", location="J", url="https://glints.com/a1")
                tr.update_status(j_app, "applied")
                ro_p = root / "data" / "widha_reachouts.json"
                ro_p.write_text(json.dumps([{"id": "m-1"}]), encoding="utf-8")
                srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(st))
                threading.Thread(target=srv.serve_forever, daemon=True).start()
                try:
                    port = srv.server_address[1]
                    self.assertTrue(self._studio_post(port, "/api/reset-db", {"scope": "search"})[1]["ok"])
                    jt = {t["key"]: t for t in load_tombstones(root, "widha") if t["kind"] == "job"}
                    self.assertEqual(set(jt), {"glints|n1"})
                    self.assertEqual(jt["glints|n1"]["statuses"], ["failed", "new", "shortlisted", "skipped"])
                    self.assertTrue(self._studio_post(port, "/api/reset-db", {"scope": "sync"})[1]["ok"])
                    jt = {t["key"]: t for t in load_tombstones(root, "widha") if t["kind"] == "job"}
                    self.assertEqual(jt["glints|a1"]["statuses"], ["applied", "archived", "interview", "offer", "rejected"])
                    # The emptied file is still packed, so other devices run the reach-out merge and apply tombstones
                    self.assertEqual(json.loads(ro_p.read_text(encoding="utf-8")), [])
                    self.assertTrue(self._studio_post(port, "/api/reset-db", {"scope": "all"})[1]["ok"])
                    self.assertEqual(json.loads(ro_p.read_text(encoding="utf-8")), [])
                finally:
                    srv.shutdown()
                    srv.server_close()

    def test_delete_profile_removes_cloud_auth_and_sidecars_and_poll_skips_orphans(self) -> None:
        from unittest import mock

        from jobauto import studio as studio_mod

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "data"
            (root / "profiles").mkdir()
            data.mkdir()
            shutil.copy(EXAMPLE_CONFIG, root / "profile.json")
            for pid in ("widha", "widha-2"):
                shutil.copy(EXAMPLE_CONFIG, root / "profiles" / f"{pid}.json")
                for suffix in (".db", "_cloud_auth.json", "_tombstones.json", "_prefs.json", "_profile_sync.json",
                               "_reachouts.json", "_mobile_requests.json"):
                    (data / f"{pid}{suffix}").write_text("{}", encoding="utf-8")
            (data / "cloud_auth.json").write_text("{}", encoding="utf-8")
            (data / "ghost_cloud_auth.json").write_text("{}", encoding="utf-8")  # profile deleted by an older version
            with mock.patch.multiple(studio_mod, ROOT_DIR=root, DATA_DIR=data, DEFAULT_PROFILE_PATH=root / "profile.json",
                                     DEFAULT_DB_PATH=data / "jobs.db"):
                st = StudioState(root / "profile.json", data / "jobs.db", None)
                self.assertEqual(sorted(st.cloud_poll_profile_ids()), ["default", "widha", "widha-2"])
                ok, _ = st.delete_profile("widha")
                self.assertTrue(ok)
                self.assertEqual(sorted(p.name for p in data.iterdir() if p.name.startswith("widha_") or p.name.startswith("widha.")), [])
                self.assertEqual(len([p for p in data.iterdir() if p.name.startswith("widha-2")]), 7)  # other profile untouched
                self.assertEqual(st.cloud_poll_profile_ids(), ["default", "widha-2"])

    def test_manual_cloud_sync_reports_busy_instead_of_racing(self) -> None:
        from unittest import mock

        from jobauto import studio as studio_mod
        from jobauto.cloud_sync import CloudSyncBusy

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_p = root / "profile.json"
            shutil.copy(EXAMPLE_CONFIG, cfg_p)
            seen: dict = {}

            def busy(*_a: object, **kw: object) -> dict:
                seen.update(kw)
                raise CloudSyncBusy("busy")

            st = StudioState(cfg_p, root / "jobs.db", None)
            with mock.patch.object(studio_mod, "sync_with_google_drive", busy):
                srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(st))
                threading.Thread(target=srv.serve_forever, daemon=True).start()
                try:
                    code, res = self._studio_post(srv.server_address[1], "/api/cloud/sync", {})
                finally:
                    srv.shutdown()
                    srv.server_close()
            self.assertEqual(code, 409)
            self.assertFalse(res["ok"])
            self.assertTrue(res.get("busy"))
            self.assertIsNotNone(seen.get("wait_sec"))  # bounded wait, never an unbounded block of the HTTP thread


def load_json(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
