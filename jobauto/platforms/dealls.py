"""Dealls (Indonesia) and RemoteOK (Global Remote) search & pre-fill adapters."""
from __future__ import annotations

import re
from typing import TYPE_CHECKING
from urllib.parse import urlencode

from ..config import AppConfig
from .base import (
    BaseAdapter,
    JobListing,
    PrefillReport,
    click_first_visible,
    detect_blocker,
    extract_text_first,
    goto_and_wait,
    prefill_common_fields,
)

if TYPE_CHECKING:
    from playwright.sync_api import Page


class DeallsAdapter(BaseAdapter):
    name = "dealls"

    def build_search_url(
        self,
        keyword: str,
        location: str,
        *,
        remote_only: bool = False,
        easy_apply_only: bool = True,
        posted_within_minutes: int | None = None,
        early_applicant_only: bool = False,
    ) -> str:
        params: dict[str, str] = {"search": keyword}
        if remote_only or (location and location.lower() == "remote"):
            params["workplaceType"] = "remote"
        if posted_within_minutes and posted_within_minutes > 0:
            params["sortParam"] = "publishedAt"
        return "https://dealls.com/loker?" + urlencode(params)

    def search(
        self,
        page: Page,
        keyword: str,
        location: str,
        *,
        max_results: int = 20,
        remote_only: bool = False,
        easy_apply_only: bool = True,
        posted_within_minutes: int | None = None,
        early_applicant_only: bool = False,
    ) -> list[JobListing]:
        url = self.build_search_url(
            keyword,
            location,
            remote_only=remote_only,
            easy_apply_only=easy_apply_only,
            posted_within_minutes=posted_within_minutes,
            early_applicant_only=early_applicant_only,
        )
        goto_and_wait(page, url, "a[href*='/loker/'][href*='~']")

        # Target actual Dealls job detail links (slug contains '~'), skipping /loker/posisi/* category nav links
        anchors = page.locator("a[href*='/loker/'][href*='~']")
        if anchors.count() == 0:
            anchors = page.locator("a[href*='/loker/']")
        results: list[JobListing] = []
        seen: set[str] = set()
        total = min(anchors.count(), max_results * 3)
        for idx in range(total):
            if len(results) >= max_results:
                break
            card = anchors.nth(idx)
            try:
                href = card.get_attribute("href") or ""
                if not href or href.rstrip("/") == "/loker" or "~" not in href:
                    continue
                if href.startswith("/"):
                    href = "https://dealls.com" + href
                clean_url = href.split("?")[0].rstrip("/")
                if clean_url in seen:
                    continue
                seen.add(clean_url)

                title = extract_text_first(card, ("h2", "h3", "[class*='title' i]"))
                company = extract_text_first(card, ("[class*='company' i]", "[class*='employer' i]", "p", "span"))
                raw_lines = [l.strip() for l in (card.inner_text(timeout=1200) or "").splitlines() if l.strip()]
                snippet = " ".join(raw_lines)[:350]
                if not title and raw_lines:
                    title = raw_lines[0][:90]
                if not title:
                    continue
                slug = clean_url.split("/")[-1]
                _bad_dealls_comp = {
                    "penuh waktu", "full time", "full-time", "part time", "part-time",
                    "kontrak", "contract", "magang", "internship", "freelance",
                    "remote", "hybrid", "onsite", "on-site", "wfh", "wfo", "aktif merekrut",
                }
                if company and company.strip().lower() in _bad_dealls_comp:
                    company = ""
                if not company or company == title:
                    parts = slug.split("~")
                    if len(parts) > 1 and parts[-1].strip():
                        comp_slug = re.sub(r"-\d+$", "", parts[-1].strip())
                        words = [
                            w.upper() if w.lower() in ("pt", "cv", "tbk", "yc", "edts", "gdc", "sg", "it", "ai", "hr") else w.capitalize()
                            for w in comp_slug.split("-")
                            if w
                        ]
                        company = " ".join(words).strip() or "Dealls Employer"
                    else:
                        cand_c = next(
                            (
                                l[:90]
                                for l in raw_lines[1:]
                                if l != title and l.strip().lower() not in _bad_dealls_comp and "rp" not in l.lower()
                            ),
                            "Dealls Employer",
                        )
                        company = cand_c
                loc_found = next(
                    (l for l in raw_lines if "•" in l or any(c in l.lower() for c in ("jakarta", "yogyakarta", "bandung", "surabaya", "remote", "tangerang", "bali", "indonesia"))),
                    location or "Indonesia",
                )
                results.append(
                    JobListing(
                        platform=self.name,
                        external_id=slug,
                        title=title,
                        company=company,
                        location=loc_found[:100],
                        url=clean_url,
                        easy_apply=True,
                        snippet=snippet,
                    )
                )
            except Exception:
                continue
        return results

    def prepare_application(self, page: Page, job_url: str, config: AppConfig) -> PrefillReport:
        page.goto(job_url, timeout=35000)
        page.wait_for_timeout(2000)
        blocker = detect_blocker(page)
        if blocker:
            return PrefillReport(opened_form=False, blocker=blocker)

        clicked = click_first_visible(
            page,
            (
                "button:has-text('Lamar Cepat')",
                "button:has-text('Lamar Sekarang')",
                "button:has-text('Lamar')",
                "button:has-text('Easy Apply')",
                "button:has-text('Apply')",
            ),
            timeout_ms=3500,
        )
        if not clicked:
            return PrefillReport(
                opened_form=False,
                notes=["Tombol Lamar Dealls tidak ditemukan (pastikan sudah login di Chrome)."],
            )
        page.wait_for_timeout(1500)
        filled, uploaded = prefill_common_fields(page, config)
        return PrefillReport(
            opened_form=True,
            filled_fields=filled,
            uploaded_resume=uploaded,
            notes=["Paused before Submit. Cek form Dealls di Chrome lalu klik Submit manual."],
        )


def remoteok_api_listings(
    entries: object, *, max_results: int = 20, posted_within_minutes: int | None = None
) -> list[JobListing]:
    """Map RemoteOK public /api entries (first element is the legal notice) to JobListings."""
    import time as _time

    out: list[JobListing] = []
    cutoff = _time.time() - posted_within_minutes * 60 if posted_within_minutes else 0
    for e in entries if isinstance(entries, list) else []:
        if not isinstance(e, dict) or not e.get("id") or not e.get("position"):
            continue
        if cutoff and float(e.get("epoch") or 0) < cutoff:
            continue
        sal = ""
        if e.get("salary_min"):
            sal = f" USD {e['salary_min']}" + (f" - {e['salary_max']}" if e.get("salary_max") else "") + " / year"
        tags = ", ".join(str(x) for x in (e.get("tags") or [])[:6])
        out.append(
            JobListing(
                platform="remoteok",
                external_id=str(e["id"]),
                title=str(e["position"]).strip(),
                company=str(e.get("company") or "Remote Employer").strip(),
                location="Remote",
                url=str(e.get("url") or f"https://remoteok.com/remote-jobs/{e.get('slug') or e['id']}"),
                easy_apply=False,
                snippet=f"{e['position']} · {e.get('location') or 'Worldwide'} · {tags}{sal} Remote"[:350],
            )
        )
        if len(out) >= max_results:
            break
    return out


class RemoteOkAdapter(BaseAdapter):
    name = "remoteok"
    needs_browser = False  # search() uses the public API; the studio search loop passes page=None

    def build_search_url(
        self,
        keyword: str,
        location: str,
        *,
        remote_only: bool = False,
        easy_apply_only: bool = True,
        posted_within_minutes: int | None = None,
        early_applicant_only: bool = False,
    ) -> str:
        first_token = re.sub(r"[^a-z0-9]+", "-", keyword.lower()).strip("-").split("-")[0] or "dev"
        return f"https://remoteok.com/remote-{first_token}-jobs"

    def search(
        self,
        page: Page,
        keyword: str,
        location: str,
        *,
        max_results: int = 20,
        remote_only: bool = False,
        easy_apply_only: bool = True,
        posted_within_minutes: int | None = None,
        early_applicant_only: bool = False,
    ) -> list[JobListing]:
        # Documented public API first: no browser tab, no rendering (RemoteOK rows are JS-rendered).
        tag = self.build_search_url(keyword, location).rsplit("/remote-", 1)[-1].removesuffix("-jobs")
        try:
            from .intel import _http_json

            entries = _http_json(f"https://remoteok.com/api?tag={tag}")
            if isinstance(entries, list):
                return remoteok_api_listings(entries, max_results=max_results, posted_within_minutes=posted_within_minutes)
        except Exception:
            pass
        if page is None:
            raise RuntimeError("RemoteOK API unavailable (no browser fallback in API-only search)")
        url = self.build_search_url(keyword, location)
        goto_and_wait(page, url, "tr.job:not(.placeholder)")

        rows = page.locator("tr.job:not(.placeholder)")
        results: list[JobListing] = []
        total = min(rows.count(), max_results)
        for idx in range(total):
            row = rows.nth(idx)
            try:
                ext_id = row.get_attribute("data-id") or ""
                href = row.get_attribute("data-url") or ""
                if not href:
                    link = row.locator("a.preventLink").first
                    if link.count() > 0:
                        href = link.get_attribute("href") or ""
                if not href:
                    continue
                if href.startswith("/"):
                    href = "https://remoteok.com" + href
                title = extract_text_first(row, ("h2[itemprop='title']", "h2"))
                company = extract_text_first(row, ("h3[itemprop='name']", "h3"))
                snippet = " ".join((row.inner_text(timeout=1200) or "").split())[:350]
                if title:
                    results.append(
                        JobListing(
                            platform=self.name,
                            external_id=ext_id or href,
                            title=title,
                            company=company or "Remote Employer",
                            location="Remote",
                            url=href,
                            easy_apply=False,
                            snippet=snippet + " Remote",
                        )
                    )
            except Exception:
                continue
        return results

    def prepare_application(self, page: Page, job_url: str, config: AppConfig) -> PrefillReport:
        page.goto(job_url, timeout=35000)
        page.wait_for_timeout(1800)
        click_first_visible(
            page,
            ("a.action-apply", "a:has-text('Apply')", "button:has-text('Apply')"),
            timeout_ms=2500,
        )
        page.wait_for_timeout(1200)
        filled, uploaded = prefill_common_fields(page, config)
        return PrefillReport(
            opened_form=True,
            filled_fields=filled,
            uploaded_resume=uploaded,
            notes=["Opened RemoteOK application page. Review and submit manually."],
        )
