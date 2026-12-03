"""Background browser lifecycle + deep intel parsers (offline: fixtures only, no live network)."""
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

import datetime as dt
import json
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

from jobauto import browser as B
from jobauto.company_review import (
    company_names_match,
    company_review_is_fresh,
    read_company_profile,
)
from jobauto.platforms.dealls import remoteok_api_listings
from jobauto.platforms.intel import (
    blobs_from_html,
    derive_insight_items,
    derive_insights,
    ld_json_from_html,
    merge_deep_intel,
    parse_deep_intel,
    read_public_api,
)

FIX = Path(__file__).parent / "fixtures"
TODAY = dt.date(2026, 12, 3)
NOW = dt.datetime(2026, 12, 3, 6, 0, tzinfo=dt.timezone.utc)


def _deep(name: str, url: str) -> dict:
    return parse_deep_intel(url, blobs_from_html((FIX / name).read_text()), use_api=False)


def _base() -> dict:
    return {
        "applicants_text": "",
        "applicants_num": 0,
        "early_applicant": False,
        "reposted": False,
        "posted_at": "",
        "posted_days": -1,
        "valid_through": "",
        "hr_active": "",
        "hidden_salary": "",
        "employment_type": "",
        "signal": "",
        "signal_label": "",
    }


class LaunchAndWindowPlanTests(unittest.TestCase):
    def test_launch_args_background_vs_headed(self) -> None:
        bg = B.build_launch_args("chrome.exe", port=9222, user_data_dir="C:\\u\\p", background=True)
        self.assertEqual(bg[:3], ["chrome.exe", "--remote-debugging-port=9222", "--user-data-dir=C:\\u\\p"])
        self.assertIn("--window-position=-32000,-32000", bg)
        self.assertIn("--window-size=1366,900", bg)
        for flag in ("--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding", "--disable-background-timer-throttling"):
            self.assertIn(flag, bg)
        self.assertFalse(any("headless" in a or "start-minimized" in a or "disable-extensions" in a for a in bg))
        headed = B.build_launch_args("chrome.exe", port=9222, user_data_dir="x", background=False)
        self.assertFalse(any(a.startswith("--window-position") for a in headed))

    def test_window_plan_decisions(self) -> None:
        self.assertEqual(B.plan_task_window(headed=True, spawned=False), {"mode": "visible", "block": False, "new_page_fallback": True})
        reused = B.plan_task_window(headed=False, spawned=False)
        self.assertEqual((reused["mode"], reused["block"], reused["new_page_fallback"]), ("offscreen", True, False))
        spawned = B.plan_task_window(headed=False, spawned=True)
        self.assertEqual((spawned["mode"], spawned["new_page_fallback"]), ("offscreen", True))
        self.assertEqual(B.plan_task_window(headed=False, spawned=False, external_cdp=False)["mode"], "own")
        self.assertTrue(B.window_is_user_visible({"left": 10, "top": 10, "windowState": "normal"}))
        self.assertFalse(B.window_is_user_visible({"left": -32000, "top": -32000, "windowState": "normal"}))
        self.assertFalse(B.window_is_user_visible({"left": 10, "top": 10, "windowState": "minimized"}))

    def test_browser_for_cdp(self) -> None:
        self.assertEqual(B.browser_for_cdp("http://localhost:9222"), "chrome")
        self.assertEqual(B.browser_for_cdp("http://localhost:9223"), "brave")
        self.assertEqual(B.browser_for_cdp("http://localhost:9345"), "brave")
        self.assertEqual(B.browser_for_cdp("http://localhost:9241"), "chrome")
        self.assertEqual(B.browser_for_cdp(None), "chrome")

    def test_resource_block_predicate(self) -> None:
        for url in (
            "https://media.licdn.com/dms/image/v2/abc/profile",
            "https://cdn.example.com/a/logo.png?w=80",
            "https://fonts.gstatic.com/s/inter/v1/x.woff2",
            "https://www.google-analytics.com/g/collect?v=2",
            "https://www.googletagmanager.com/gtm.js?id=1",
            "https://static.hotjar.com/c/hotjar-1.js",
            "https://connect.facebook.net/en_US/fbevents.js",
            "https://px.ads.linkedin.com/collect",
        ):
            self.assertTrue(B.should_block_url(url), url)
        for url in (
            "https://www.linkedin.com/voyager/api/jobs/jobPostings/1",
            "https://id.jobstreet.com/id/job/94947678",
            "https://challenges.cloudflare.com/turnstile/v0/api.js",
            "https://www.google.com/recaptcha/api.js",
            "https://js.hcaptcha.com/1/api.js",
            "https://glints.com/api/graphql",
            "about:blank",
        ):
            self.assertFalse(B.should_block_url(url), url)


class SpawnRefCountTests(unittest.TestCase):
    def setUp(self) -> None:
        B._SPAWN_REFS.clear()

    def tearDown(self) -> None:
        B._SPAWN_REFS.clear()

    def test_refcount_never_kills_a_browser_in_use(self) -> None:
        alive = {"up": False}

        def fake_launch(*_a, **_k):
            alive["up"] = True
            return "http://localhost:9222"

        with mock.patch.object(B, "is_cdp_alive", side_effect=lambda *_a, **_k: alive["up"]), mock.patch.object(
            B, "launch_windows_browser", side_effect=fake_launch
        ) as launch, mock.patch.object(B, "resolve_cdp_url", return_value=None), mock.patch.object(
            B, "_close_spawned_browser", return_value="closed"
        ) as close, mock.patch.object(B, "_stop_debug_profile") as kill:
            self.assertEqual(B.ensure_task_cdp(browser="chrome"), ("http://localhost:9222", True))
            self.assertEqual(B.ensure_task_cdp(browser="chrome"), ("http://localhost:9222", True))
            self.assertEqual(launch.call_count, 1)
            B.stop_headless_cdp("chrome")
            close.assert_not_called()
            B.stop_headless_cdp("chrome")
            close.assert_called_once()
            B.stop_headless_cdp("chrome")  # extra release: nothing spawned by us -> untouched
            self.assertEqual(close.call_count, 1)
            kill.assert_not_called()

    def test_user_browser_is_reused_and_never_closed(self) -> None:
        with mock.patch.object(B, "is_cdp_alive", return_value=True), mock.patch.object(
            B, "resolve_cdp_url", return_value="http://localhost:9222"
        ), mock.patch.object(B, "launch_windows_browser") as launch, mock.patch.object(B, "_close_spawned_browser") as close:
            self.assertEqual(B.ensure_task_cdp(browser="chrome"), ("http://localhost:9222", False))
            B.stop_headless_cdp("chrome")
            launch.assert_not_called()
            close.assert_not_called()

    def test_brave_profile_uses_brave_port(self) -> None:
        with mock.patch.object(B, "is_cdp_alive", return_value=True), mock.patch.object(B, "launch_windows_browser") as launch:
            url, held = B.ensure_task_cdp(browser="brave", profile_id="alice")
        self.assertEqual(url, B.profile_browser_spec("alice", "brave")[2])
        self.assertFalse(held)
        launch.assert_not_called()

    def test_headed_task_never_gets_the_invisible_background_browser(self) -> None:
        getattr(B, "_USER_OWNED", set()).clear()
        alive = {"up": False}

        def fake_launch(*_a, **_k):
            alive["up"] = True
            return "http://localhost:9222"

        with mock.patch.object(B, "is_cdp_alive", side_effect=lambda *_a, **_k: alive["up"]), mock.patch.object(
            B, "launch_windows_browser", side_effect=fake_launch
        ), mock.patch.object(B, "resolve_cdp_url", return_value=None), mock.patch.object(
            B, "_close_spawned_browser", return_value="closed"
        ) as close, mock.patch.object(B, "_show_spawned_windows", create=True) as show:
            self.assertEqual(B.ensure_task_cdp(browser="chrome"), ("http://localhost:9222", True))
            self.assertEqual(B.ensure_task_cdp(browser="chrome", headed=True), ("http://localhost:9222", True))
            show.assert_called_once_with("http://localhost:9222")  # developer mode: brought on-screen
            B.stop_headless_cdp("chrome")
            B.stop_headless_cdp("chrome")
            close.assert_not_called()  # the user has seen it: it is theirs now, never auto-closed
        getattr(B, "_USER_OWNED", set()).clear()

    def test_slow_launch_does_not_block_other_profiles(self) -> None:
        import threading

        alice = B.profile_browser_spec("alice", "chrome")[2]
        bob = B.profile_browser_spec("bob", "chrome")[2]
        started, release = threading.Event(), threading.Event()
        alive = {alice: False, bob: True}

        def slow_launch(*_a, **_k):
            started.set()
            release.wait(5)
            alive[alice] = True
            return alice

        got: dict[str, object] = {}
        with mock.patch.object(B, "is_cdp_alive", side_effect=lambda u, **_k: alive.get(u, False)), mock.patch.object(
            B, "launch_windows_browser", side_effect=slow_launch
        ):
            t1 = threading.Thread(target=lambda: got.setdefault("alice", B.ensure_task_cdp(profile_id="alice")))
            t1.start()
            self.assertTrue(started.wait(5))
            t2 = threading.Thread(target=lambda: got.setdefault("bob", B.ensure_task_cdp(profile_id="bob")))
            t2.start()
            t2.join(1.0)
            finished_while_launching = not t2.is_alive()
            release.set()
            t1.join(5)
            t2.join(5)
        self.assertTrue(finished_while_launching)
        self.assertEqual(got["bob"], (bob, False))
        self.assertEqual(got["alice"], (alice, True))

    def _close_with_windows(self, bounds_list: list[dict] | None) -> tuple[str, mock.Mock]:
        """Run _close_spawned_browser against a fake CDP browser (bounds_list=None: connecting fails)."""
        sess = mock.Mock()

        def send(method, params=None):
            if method == "Target.getTargets":
                return {"targetInfos": [{"type": "page", "targetId": str(i)} for i in range(len(bounds_list or []))]}
            if method == "Browser.getWindowForTarget":
                return {"windowId": 1, "bounds": bounds_list[int(params["targetId"])]}
            return {}

        sess.send.side_effect = send
        pw = mock.MagicMock()
        if bounds_list is None:
            pw.__enter__.return_value.chromium.connect_over_cdp.side_effect = RuntimeError("cdp down")
        else:
            pw.__enter__.return_value.chromium.connect_over_cdp.return_value.new_browser_cdp_session.return_value = sess
        fake_sync_api = types.ModuleType("playwright.sync_api")
        fake_sync_api.sync_playwright = mock.Mock(return_value=pw)
        fake_pw_pkg = types.ModuleType("playwright")
        fake_pw_pkg.sync_api = fake_sync_api
        with mock.patch.dict(
            sys.modules, {"playwright": fake_pw_pkg, "playwright.sync_api": fake_sync_api}
        ), mock.patch.object(
            B, "is_cdp_alive", return_value=True
        ), mock.patch.object(B, "_stop_debug_profile") as kill:
            out = B._close_spawned_browser("http://localhost:9222", "chrome-job-auto", timeout_sec=0.3)
        return out, kill

    def test_close_keeps_minimized_window_and_never_kills_blind(self) -> None:
        out, kill = self._close_with_windows([{"left": -32000, "top": -32000, "windowState": "normal"},
                                              {"left": 10, "top": 10, "windowState": "minimized"}])
        self.assertEqual(out, "kept")  # pulled on-screen once, then minimized: still the user's
        kill.assert_not_called()
        out, kill = self._close_with_windows(None)
        self.assertEqual(out, "kept")  # could not check visibility: drop the ref, never kill
        kill.assert_not_called()
        out, kill = self._close_with_windows([{"left": -32000, "top": -32000, "windowState": "normal"}])
        self.assertEqual(out, "killed")  # verified invisible but would not exit: fallback kill is fine
        kill.assert_called_once()

    def test_search_to_sync_handoff_releases_the_searchs_browser(self) -> None:
        import tempfile
        import shutil
        import time as _time

        from jobauto import studio as S

        with tempfile.TemporaryDirectory() as td:
            cfg = Path(td) / "profile.json"
            shutil.copy(Path(__file__).resolve().parents[1] / "profile.example.json", cfg)
            st = S.StudioState(cfg, Path(td) / "jobs.db", None)
            with mock.patch.object(S, "ensure_task_cdp", return_value=(None, False)), mock.patch.object(
                S, "stop_headless_cdp"
            ) as stop:
                ok, _ = st.start_sync_status(["linkedin"], stop_headless_after=True, handoff_browser="brave",
                                             handoff_pid="alice")
                self.assertTrue(ok)
                for _ in range(100):
                    if not st.busy:
                        break
                    _time.sleep(0.05)
            stop.assert_called_once_with("brave", profile_id="alice")


class _FakePage:
    def __init__(self, ctx: "_FakeCtx") -> None:
        self.ctx = ctx
        self.closed = False
        self.urls: list[str] = []

    def is_closed(self) -> bool:
        return self.closed

    def close(self, **_k) -> None:
        self.closed = True
        self.ctx.pages.remove(self)

    def goto(self, url: str, **_k) -> None:
        self.urls.append(url)


class _FakeCtx:
    def __init__(self, n_pages: int = 0) -> None:
        self.pages: list[_FakePage] = []
        for _ in range(n_pages):
            self.pages.append(_FakePage(self))
        self.browser = mock.Mock()
        self.browser.new_browser_cdp_session.side_effect = RuntimeError("no CDP in tests")

    def new_page(self) -> _FakePage:
        pg = _FakePage(self)
        self.pages.append(pg)
        return pg

    def new_cdp_session(self, _page):
        raise RuntimeError("no CDP in tests")


class TaskPagesTests(unittest.TestCase):
    def test_visible_never_closes_users_last_tab(self) -> None:
        ctx = _FakeCtx()
        with B.task_pages(ctx, B.plan_task_window(headed=True, spawned=False)) as tp:
            pg = tp.new_page()
        self.assertFalse(pg.closed)
        self.assertEqual(pg.urls, ["about:blank"])

    def test_offscreen_on_user_browser_fails_instead_of_using_users_window(self) -> None:
        ctx = _FakeCtx(n_pages=2)
        with B.task_pages(ctx, B.plan_task_window(headed=False, spawned=False)) as tp:
            with self.assertRaises(RuntimeError):
                tp.new_page()
        self.assertEqual(len(ctx.pages), 2)

    def test_spawned_falls_back_to_plain_page_and_cleans_up(self) -> None:
        ctx = _FakeCtx(n_pages=1)
        with B.task_pages(ctx, B.plan_task_window(headed=False, spawned=True)) as tp:
            pg = tp.new_page()
            self.assertEqual(len(ctx.pages), 2)
        self.assertTrue(pg.closed)
        self.assertEqual(len(ctx.pages), 1)


class DeepIntelParserTests(unittest.TestCase):
    def test_dealls_verified_fixture(self) -> None:
        d = _deep("dealls_job.html", "https://dealls.com/loker/software-engineer-42~pt-ultra-sakti-1")
        self.assertEqual(d["source_platform"], "dealls")
        self.assertEqual(d["applicants_num"], 7)  # not the similar job's 133
        self.assertEqual(d["views"], 1032)
        self.assertEqual(d["listed_at"], "2026-11-11")
        self.assertEqual(d["workplace_type"], "On-site")
        self.assertEqual(d["employment_type"], "Full time")
        self.assertEqual(d["company_size"], "100+")
        self.assertEqual(d["company_industry"], "Manufacturing (Pharmaceutical)")
        self.assertTrue(d["recruiter_last_active"].startswith("2026-12-03T03:53"))

    def test_kalibrr_verified_fixtures(self) -> None:
        d = _deep("kalibrr_job.html", "https://www.kalibrr.com/id-ID/c/dans-multi-pro/jobs/276185/software-quality-assurance-2")
        self.assertEqual(d["listed_at"], "2026-12-01")
        self.assertEqual(d["expires_at"], "2027-01-22")
        self.assertAlmostEqual(d["employer_response_rate"], 60.7)
        self.assertEqual(d["workplace_type"], "Hybrid")
        self.assertEqual(d["company_url"], "https://www.kalibrr.com/id-ID/c/dans-multi-pro/jobs")
        self.assertNotIn("salary_min", d)
        s = _deep("kalibrr_job_salary.html", "https://www.kalibrr.com/id-ID/c/x/jobs/1/y")
        self.assertEqual((s["salary_min"], s["salary_max"], s["salary_currency"], s["salary_period"]), (7000000, 10000000, "IDR", "month"))
        self.assertIs(s["salary_visible"], True)
        self.assertNotIn("employer_response_rate", s)  # 0 = no data

    def test_jobstreet_synthetic_with_js_undefined(self) -> None:
        d = _deep("synthetic_jobstreet_job.html", "https://id.jobstreet.com/id/job/94947678")
        self.assertEqual(d["listed_at"], "2026-11-28")
        self.assertIn("12.000.000", d["salary_text"])
        self.assertEqual(d["classification"], "Information & Communication Technology > Developers/Programmers")
        self.assertEqual(d["advertiser"], "PT Contoh Teknologi")
        self.assertEqual(d["workplace_type"], "Hybrid")
        self.assertEqual((d["company_rating"], d["company_review_count"]), (4.1, 57))

    def test_glints_synthetic_picks_url_job_and_hidden_salary(self) -> None:
        d = _deep("synthetic_glints_job.html", "https://glints.com/id/opportunities/jobs/backend-engineer/3f1c2b7e-0000-4000-8000-000000000001")
        self.assertNotIn("applicants_num", d)  # the similar job's 999 must not leak in
        self.assertEqual((d["salary_min"], d["salary_max"]), (10000000, 15000000))
        self.assertIs(d["salary_visible"], False)
        self.assertEqual(d["min_experience_years"], 2)
        self.assertEqual(d["company_industry"], "Computer Software")
        self.assertEqual(d["workplace_type"], "Hybrid")

    def test_linkedin_synthetic_hiring_team_excludes_viewer(self) -> None:
        d = _deep("synthetic_linkedin_job.html", "https://www.linkedin.com/jobs/view/4012345678/")
        self.assertEqual((d["listed_at"], d["original_listed_at"]), ("2026-11-30", "2026-11-05"))
        self.assertEqual((d["applicants_num"], d["views"]), (184, 2300))
        self.assertTrue(d["reposted"])
        self.assertEqual(d["company_size"], "201-500")
        self.assertEqual([m["name"] for m in d["hiring_team"]], ["Sarah Putri"])

    def test_indeed_synthetic(self) -> None:
        d = _deep("synthetic_indeed_job.html", "https://id.indeed.com/viewjob?jk=abc")
        self.assertEqual((d["company_rating"], d["company_review_count"]), (3.9, 128))
        self.assertTrue(d["urgently_hiring"])
        self.assertIn("responds", d["employer_responsiveness"])

    def test_public_api_readers_from_fixtures(self) -> None:
        payloads = {
            "https://remoteok.com/api": json.loads((FIX / "remoteok_api.json").read_text()),
            "https://boards-api.greenhouse.io/v1/boards/gitlab/jobs/8771512002?pay_transparency=true": json.loads((FIX / "greenhouse_job.json").read_text()),
            "https://api.lever.co/v0/postings/leverdemo/ad208490-4052-4f91-a57e-433f2d1e484b": json.loads((FIX / "lever_posting.json").read_text()),
            "https://api.ashbyhq.com/posting-api/job-board/Ashby?includeCompensation=true": json.loads((FIX / "ashby_board.json").read_text()),
        }
        fetch = payloads.__getitem__
        rok = read_public_api("https://remoteOK.com/remote-jobs/remote-senior-customer-success-manager-health-plans-urrly-1138435", fetch)
        self.assertEqual((rok["salary_min"], rok["salary_currency"], rok["workplace_type"]), (160000, "USD", "Remote"))
        gh = read_public_api("https://job-boards.greenhouse.io/gitlab/jobs/8771512002", fetch)
        self.assertEqual((gh["salary_min"], gh["salary_max"], gh["salary_currency"]), (115200, 162000, "USD"))
        self.assertEqual(gh["original_listed_at"], "2026-10-23")
        self.assertEqual(gh["department"], "Data Engineering")
        lv = read_public_api("https://jobs.lever.co/leverdemo/ad208490-4052-4f91-a57e-433f2d1e484b", fetch)
        self.assertEqual((lv["salary_min"], lv["salary_max"], lv["salary_period"], lv["workplace_type"]), (85000, 175000, "year", "Hybrid"))
        ab = read_public_api("https://jobs.ashbyhq.com/Ashby/7458d4e9-da2e-47bd-98cb-adfda43d42b2", fetch)
        self.assertEqual((ab["salary_min"], ab["salary_max"], ab["salary_currency"], ab["salary_period"]), (150000, 250000, "EUR", "year"))
        self.assertEqual(ab["workplace_type"], "Remote")
        self.assertEqual(read_public_api("https://jobs.lever.co/x/y", lambda _u: (_ for _ in ()).throw(OSError("offline"))), {})

    def test_remoteok_api_listings(self) -> None:
        items = remoteok_api_listings(json.loads((FIX / "remoteok_api.json").read_text()), max_results=5)
        self.assertEqual(len(items), 2)  # legal notice skipped
        self.assertEqual(items[0].platform, "remoteok")
        self.assertIn("USD 160000", items[0].snippet)

    def test_remoteok_search_needs_no_browser(self) -> None:
        from jobauto.platforms.base import BaseAdapter
        from jobauto.platforms.dealls import RemoteOkAdapter

        self.assertTrue(BaseAdapter.needs_browser)
        self.assertFalse(RemoteOkAdapter.needs_browser)
        api = json.loads((FIX / "remoteok_api.json").read_text())
        with mock.patch("jobauto.platforms.intel._http_json", return_value=api):
            items = RemoteOkAdapter().search(None, "python developer", "", max_results=5)
        self.assertEqual(len(items), 2)
        with mock.patch("jobauto.platforms.intel._http_json", side_effect=OSError("offline")):
            with self.assertRaises(RuntimeError):
                RemoteOkAdapter().search(None, "python developer", "")


class MergeAndInsightsTests(unittest.TestCase):
    def test_merge_fills_classic_keys_and_reclassifies(self) -> None:
        deep = _deep("synthetic_linkedin_job.html", "https://www.linkedin.com/jobs/view/4012345678/")
        merged = merge_deep_intel(_base(), deep, today=TODAY)
        self.assertEqual(merged["posted_at"], "2026-11-30")
        self.assertEqual(merged["posted_days"], 3)
        self.assertEqual(merged["applicants_num"], 184)
        self.assertEqual(merged["valid_through"], "2026-12-30")
        self.assertEqual(merged["signal"], "ghost")  # reposted + 100+ applicants
        self.assertTrue(any(i.startswith("Reposted: first listed 25 days") for i in merged["insights"]))
        self.assertTrue(any("Applicant pressure high" in i for i in merged["insights"]))

    def test_hidden_salary_and_existing_values_win(self) -> None:
        base = _base()
        base["employment_type"] = "Contract"
        deep = _deep("synthetic_glints_job.html", "https://glints.com/id/opportunities/jobs/x/3f1c2b7e-0000-4000-8000-000000000001")
        merged = merge_deep_intel(base, deep, today=TODAY)
        self.assertEqual(merged["employment_type"], "Contract")
        self.assertEqual(merged["hidden_salary"], "IDR 10.000.000 - 15.000.000 / month")
        self.assertIn("Salary hidden on page but known: IDR 10.000.000 - 15.000.000 / month", merged["insights"])

    def test_derive_insights_is_deterministic(self) -> None:
        intel = {
            "listed_at": "2026-12-01",
            "applicants_num": 12,
            "recruiter_last_active": "2026-12-03T04:00:00+00:00",
            "employer_response_rate": 60.7,
            "expires_at": "2026-12-08",
            "company_size": "51-200",
            "company_industry": "Software",
            "company_rating": 4.2,
            "company_review_count": 31,
            "urgently_hiring": True,
        }
        self.assertEqual(
            derive_insights(intel, today=TODAY, now=NOW),
            [
                "Posted 2 days ago",
                "Applicant pressure moderate: ~6/day (12 applicants)",
                "Recruiter last active 2 hours ago",
                "Employer responds to ~61% of applications",
                "Urgently hiring",
                "Closes in 5 days (2026-12-08)",
                "Company: 51-200 employees · Software",
                "Company rated 4.2/5 (31 reviews)",
            ],
        )


    def test_derive_insight_items_carry_raw_params(self) -> None:
        intel = {
            "listed_at": "2026-12-01",
            "original_listed_at": "2026-11-06",
            "applicants_num": 120,
            "views": 860,
            "recruiter_last_active": "2026-12-03T01:00:00+00:00",
            "employer_response_rate": 78.4,
            "expires_at": "2026-12-14",
            "salary_visible": False,
            "salary_min": 10000000,
            "salary_max": 15000000,
            "salary_currency": "IDR",
            "salary_period": "month",
            "company_size": "201-500",
            "company_industry": "Financial Services",
            "urgently_hiring": True,
        }
        items = derive_insight_items(intel, today=TODAY, now=NOW)
        by = {i["code"]: i["params"] for i in items}
        self.assertEqual([i["code"] for i in items], [
            "reposted_gap", "posted", "applicant_pressure", "views", "salary_hidden",
            "recruiter_active", "response_rate", "urgent", "expires", "company",
        ])
        self.assertEqual(by["reposted_gap"], {"days": 25, "original": "2026-11-06", "listed": "2026-12-01"})
        self.assertEqual(by["posted"], {"at": "2026-12-01"})  # raw date, not "2 days ago"
        self.assertEqual(by["applicant_pressure"], {"applicants": 120, "listed": "2026-12-01", "per_day": 60.0, "level": "high"})
        self.assertEqual(by["views"], {"views": 860, "applicants": 120})
        self.assertEqual(by["recruiter_active"], {"at": "2026-12-03T01:00:00+00:00"})
        self.assertEqual(by["response_rate"], {"rate": 78})
        self.assertEqual(by["expires"], {"at": "2026-12-14"})
        self.assertEqual(by["company"], {"size": "201-500", "industry": "Financial Services"})
        # English strings stay index-aligned with the structured items.
        self.assertEqual(len(derive_insights(intel, today=TODAY, now=NOW)), len(items))
        merged = merge_deep_intel(_base(), {"listed_at": "2026-12-01", "urgently_hiring": True}, today=TODAY)
        self.assertIn({"code": "urgent", "params": {}}, merged["insight_items"])


class CompanyReviewTests(unittest.TestCase):
    def test_company_name_matching(self) -> None:
        for a, b in (
            ("PT Bank Central Asia Tbk", "Bank Central Asia"),
            ("PT. Tokopedia", "Tokopedia"),
            ("Dans Multi Pro", "PT DansMultiPro"),
            ("Acme Pte. Ltd.", "ACME"),
            ("Siemens GmbH", "Siemens"),
            ("GoTo Gojek Tokopedia", "Gojek Tokopedia"),
        ):
            self.assertTrue(company_names_match(a, b), (a, b))
        for a, b in (
            ("Bank Mandiri", "Bank Rakyat Indonesia"),
            ("PT Digital Indonesia", "Digital Asia Group"),
            ("Bank", "Bank Mandiri"),
            ("Tokopedia", "Shopee"),
            ("", "Tokopedia"),
            ("PT Abadi Jaya", "PT Abadi Makmur"),
        ):
            self.assertFalse(company_names_match(a, b), (a, b))

    def test_company_profile_readers(self) -> None:
        html = (FIX / "synthetic_jobstreet_company.html").read_text()
        prof = read_company_profile(blobs_from_html(html), ld_json_from_html(html), "https://id.jobstreet.com/id/companies/x")
        self.assertEqual((prof["rating"], prof["review_count"], prof["recommend_pct"]), (4.1, 57, 82))
        self.assertEqual(prof["size"], "101-1,000 employees")
        self.assertEqual((prof["industry"], prof["headquarters"], prof["founded"]), ("Information Technology", "Jakarta, Indonesia", 2012))
        self.assertEqual(prof["rating_breakdown"]["Work/life balance"], 3.8)
        self.assertEqual(len(prof["rating_breakdown"]), 6)
        kal = read_company_profile(blobs_from_html((FIX / "kalibrr_company.html").read_text()))
        self.assertEqual(kal["industry"], "Information Technology / IT")
        # Real Dealls company page data; its i18n string table (listed first) must be ignored.
        dl = read_company_profile(blobs_from_html((FIX / "dealls_company.html").read_text()))
        self.assertEqual((dl["industry"], dl["size"]), ("Manufacturing (Pharmaceutical)", "100+"))
        ld = json.dumps(
            {
                "@type": "Organization",
                "aggregateRating": {"ratingValue": "4.2", "reviewCount": "310"},
                "numberOfEmployees": {"minValue": 1001, "maxValue": 5000},
                "foundingDate": "1998-01-01",
            }
        )
        org = read_company_profile([], [ld])
        self.assertEqual((org["rating"], org["review_count"], org["size"], org["founded"]), (4.2, 310, "1001-5000", 1998))

    def test_company_review_ttl(self) -> None:
        now = dt.datetime.now(dt.timezone.utc)
        self.assertTrue(company_review_is_fresh({"has_external": True, "checked_at": (now - dt.timedelta(days=2)).isoformat()}))
        self.assertFalse(company_review_is_fresh({"has_external": True, "checked_at": (now - dt.timedelta(days=9)).isoformat()}))
        self.assertFalse(company_review_is_fresh({"has_external": False, "checked_at": now.isoformat()}))
        self.assertFalse(company_review_is_fresh(None))


class PublicApiCacheTests(unittest.TestCase):
    def test_api_cache_is_bounded_evicts_expired_and_skips_huge_payloads(self) -> None:
        import io

        from jobauto.platforms import intel as I

        def fake_urlopen(req, timeout=0):
            body = b'{"big": "' + b"x" * (I._API_CACHE_MAX_BYTES + 1) + b'"}' if "huge" in req.full_url else b'{"ok": true}'
            return mock.MagicMock(__enter__=lambda s: io.BytesIO(body), __exit__=lambda *a: False)

        clock = {"t": 1000.0}
        I._API_CACHE.clear()
        try:
            with mock.patch.object(I.urllib.request, "urlopen", side_effect=fake_urlopen), mock.patch.object(
                I.time, "monotonic", side_effect=lambda: clock["t"]
            ):
                for i in range(40):
                    I._http_json(f"https://api.example.com/{i}")
                self.assertLessEqual(len(I._API_CACHE), 32)
                self.assertIn("https://api.example.com/39", I._API_CACHE)  # newest kept, oldest evicted
                self.assertNotIn("https://api.example.com/0", I._API_CACHE)
                I._http_json("https://api.example.com/huge")
                self.assertNotIn("https://api.example.com/huge", I._API_CACHE)
                clock["t"] += I._API_TTL_SEC + 1
                I._http_json("https://api.example.com/fresh")
                self.assertEqual(list(I._API_CACHE), ["https://api.example.com/fresh"])  # expired entries dropped
        finally:
            I._API_CACHE.clear()


if __name__ == "__main__":
    unittest.main()


class EnrichSelectionTests(unittest.TestCase):
    """start_batch_intel(with_company=..., scope=...) picks the right jobs and companies."""

    def _state(self, td: str):
        import shutil

        from jobauto import studio as S

        cfg = Path(td) / "profile.json"
        shutil.copy(Path(__file__).resolve().parents[1] / "profile.example.json", cfg)
        return S, S.StudioState(cfg, Path(td) / "jobs.db", None)

    def _run(self, S, st, **kw):
        import time as _time

        checked: list[str] = []
        with mock.patch.object(S, "ensure_task_cdp", return_value=(None, False)), mock.patch.object(
            st, "run_company_check", side_effect=lambda c, **_k: checked.append(c) or {"ok": True}
        ):
            ok, msg, n = st.start_batch_intel(**kw)
            for _ in range(100):
                if not st.busy:
                    break
                _time.sleep(0.05)
        return ok, n, checked

    def test_scope_all_puts_active_applications_first_and_checks_stale_companies(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            S, st = self._state(td)
            tr = st.tracker()
            ids = {}
            for name, status, score in [("Acme", "new", 90), ("Beta", "interview", 10), ("Gamma", "skipped", 99)]:
                _, jid = tr.upsert_job(platform="linkedin", external_id=name, title="Engineer", company=name,
                                       location="Jakarta", url=f"https://example.com/{name}", score=score)
                tr.update_status(jid, status)
                ids[name] = jid
            # Delta already has intel, but its company was never checked: scheduled runs still cover it.
            _, jid = tr.upsert_job(platform="linkedin", external_id="Delta", title="Engineer", company="Delta",
                                   location="Jakarta", url="https://example.com/Delta", score=50)
            tr.update_job_intel(jid, {"applicants_num": 3})

            # No browser (ensure_task_cdp -> None): the worker errors before intel, so only selection is checked.
            ok, n, _ = self._run(S, st, scope="all", with_company=True, limit=25)
            self.assertTrue(ok)
            self.assertEqual(n, 2)  # Beta + Acme; skipped Gamma and already-enriched Delta excluded

            ok_a, n_a, _ = self._run(S, st)  # default scope: queue jobs only
            self.assertTrue(ok_a)
            self.assertEqual(n_a, 1)

    def test_enrich_starts_for_unchecked_companies_even_when_all_jobs_have_intel(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            S, st = self._state(td)
            tr = st.tracker()
            _, jid = tr.upsert_job(platform="linkedin", external_id="x", title="Engineer", company="Acme",
                                   location="Jakarta", url="https://example.com/x", score=5)
            tr.update_job_intel(jid, {"applicants_num": 3})
            # Every job has intel and Acme has no review: Enrich still starts for the company alone.
            ok, n, _ = self._run(S, st, scope="all", with_company=True)
            self.assertTrue(ok)
            self.assertEqual(n, 0)
            ok2, _, _ = self._run(S, st, scope="all", with_company=False)
            self.assertFalse(ok2)


class InterviewRoundTests(unittest.TestCase):
    """web/sync-engine.js interviewRound (desktop UI keeps a copy) maps raw stage text to one round."""

    CASES = {
        "Gmail: Undangan Psikotes Online": "Psikotes",
        "Gmail: BRI IT Hiring - Online Assessment Information": "Assessment",
        "Undangan Interview Technical Test": "Technical test",
        "Invitation: HR Interview with Acme": "HR interview",
        "Phone screen with recruiter": "HR interview",
        "User Interview - Odoo Developer": "User interview",
        "Technical Interview round 2": "Technical interview",
        "Final Interview with Director": "Final interview",
        "Jadwal MCU": "Medical check",
        "Interviewing": "Interview",
        "Applied": "",
    }

    def test_js_rounds(self) -> None:
        import shutil
        import subprocess

        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        engine = Path(__file__).resolve().parents[1] / "web" / "sync-engine.js"
        script = f"const S=require({json.dumps(str(engine))});console.log(JSON.stringify({json.dumps(list(self.CASES))}.map(S.interviewRound)))"
        out = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=30, check=True)
        self.assertEqual(dict(zip(self.CASES, json.loads(out.stdout))), self.CASES)

    def test_desktop_copy_matches_web(self) -> None:
        import re as _re

        root = Path(__file__).resolve().parents[1]
        grab = lambda txt: [l.strip() for l in _re.search(r"const INTERVIEW_ROUNDS = \[(.*?)\];", txt, _re.S).group(1).splitlines() if l.strip()]
        self.assertEqual(grab((root / "jobauto" / "studio_ui.html").read_text(encoding="utf-8")),
                         grab((root / "web" / "sync-engine.js").read_text(encoding="utf-8")))

    def test_every_round_classifies_as_interview(self) -> None:
        from jobauto.sync_status import classify_portal_status

        for text, rnd in self.CASES.items():
            if rnd:
                self.assertEqual(classify_portal_status(text)[0], "interview", text)


try:
    import cryptography  # noqa: F401

    _HAS_CRYPTO = True
except ImportError:  # CI installs no runtime deps
    _HAS_CRYPTO = False


@unittest.skipUnless(_HAS_CRYPTO, "cryptography not installed")
class WebPushTests(unittest.TestCase):
    def test_rfc8291_appendix_a_vector(self) -> None:
        from cryptography.hazmat.primitives.asymmetric import ec

        from jobauto.webpush import b64u, b64u_decode, encrypt_payload

        as_priv = ec.derive_private_key(
            int.from_bytes(b64u_decode("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), "big"), ec.SECP256R1()
        )
        out = encrypt_payload(
            b"When I grow up, I want to be a watermelon",
            "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
            "BTBZMqHH6r4Tts7J_aSIgg",
            as_private=as_priv,
            salt=b64u_decode("DGv6ra1nlYgDCS1FRnbzlw"),
        )
        self.assertEqual(
            b64u(out),
            "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN",
        )

    def test_vapid_jwt_verifies_and_key_is_reused(self) -> None:
        import tempfile

        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

        from jobauto.webpush import b64u_decode, load_or_create_vapid, vapid_header

        with tempfile.TemporaryDirectory() as td:
            kp = Path(td) / "vapid.pem"
            priv, pub = load_or_create_vapid(kp)
            self.assertEqual(load_or_create_vapid(kp)[1], pub)
            hdr = vapid_header("https://fcm.googleapis.com/fcm/send/abc", priv, pub)
            jwt = hdr.split("t=", 1)[1].split(",", 1)[0]
            head, claims, sig = jwt.split(".")
            self.assertEqual(json.loads(b64u_decode(claims))["aud"], "https://fcm.googleapis.com")
            raw = b64u_decode(sig)
            der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
            pub_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), b64u_decode(pub))
            pub_key.verify(der, f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))  # raises if invalid


class InterviewReminderTests(unittest.TestCase):
    def test_reminds_once_per_window(self) -> None:
        import datetime as _dt
        import shutil
        import tempfile

        from jobauto import studio as S

        with tempfile.TemporaryDirectory() as td:
            cfg = Path(td) / "profile.json"
            shutil.copy(Path(__file__).resolve().parents[1] / "profile.example.json", cfg)
            st = S.StudioState(cfg, Path(td) / "jobs.db", None)
            tr = st.tracker()
            _, jid = tr.upsert_job(platform="linkedin", external_id="iv", title="Engineer", company="Acme",
                                   location="Jakarta", url="https://example.com/iv")
            tr.update_status(jid, "interview")
            soon = (_dt.datetime.now(_dt.timezone.utc) + _dt.timedelta(minutes=30)).isoformat(timespec="minutes")
            tr.update_job_details(jid, interview_at=soon)
            with mock.patch.object(S, "ROOT_DIR", Path(td)), mock.patch.object(st, "notify_phone") as push:
                st.check_interview_reminders()
                st.check_interview_reminders()
            push.assert_called_once()
            self.assertIn("1 jam", push.call_args.args[0])
            self.assertTrue(push.call_args.kwargs["urgent"])


class TokenRelayTests(unittest.TestCase):
    def test_relay_worker_cases(self) -> None:
        import shutil
        import subprocess

        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        script = Path(__file__).resolve().parent / "fixtures" / "run_relay_cases.mjs"
        out = subprocess.run([node, str(script)], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), "OK")
