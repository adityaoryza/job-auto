"""Glints and Kalibrr search and apply pre-fill adapters."""
from __future__ import annotations

import re
from typing import TYPE_CHECKING
from urllib.parse import quote_plus, urlencode

from ..config import AppConfig
from .base import (
    BaseAdapter,
    JobListing,
    PrefillReport,
    click_first_visible,
    detect_blocker,
    extract_text_first,
    prefill_common_fields,
)

if TYPE_CHECKING:
    from playwright.sync_api import Page


class GlintsAdapter(BaseAdapter):
    name = "glints"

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
        params: dict[str, str] = {"keyword": keyword, "country": "ID"}
        if location and location.lower() not in ("indonesia", "remote"):
            params["locationName"] = location
        if remote_only or location.lower() == "remote":
            params["workArrangement"] = "REMOTE"
        if posted_within_minutes and posted_within_minutes > 0:
            params["sortBy"] = "LATEST"
        return "https://glints.com/id/opportunities/jobs/explore?" + urlencode(params)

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
        )
        page.goto(url, timeout=35000)
        page.wait_for_timeout(2500)

        blocker = detect_blocker(page)
        if blocker:
            raise RuntimeError(blocker)

        cards = page.locator("div[class*='JobCard'], a[href*='/opportunities/jobs/']")
        results: list[JobListing] = []
        seen: set[str] = set()
        total = min(cards.count(), max_results * 2)
        for idx in range(total):
            if len(results) >= max_results:
                break
            card = cards.nth(idx)
            try:
                link_loc = card.locator("a[href*='/opportunities/jobs/']").first
                if link_loc.count() == 0:
                    href = card.get_attribute("href") or ""
                else:
                    href = link_loc.get_attribute("href") or ""
                if "/opportunities/jobs/explore" in href or not href:
                    continue
                if href.startswith("/"):
                    href = "https://glints.com" + href
                clean_url = href.split("?")[0]
                if clean_url in seen:
                    continue
                seen.add(clean_url)

                title = extract_text_first(card, ("h2", "h3", "a[href*='/opportunities/jobs/']"))
                company = extract_text_first(card, ("a[href*='/companies/']", "[class*='Company']"))
                loc_text = extract_text_first(card, ("[class*='Location']",))
                snippet = card.inner_text(timeout=1500)[:300]
                ext_id = clean_url.rstrip("/").split("/")[-1]
                if title:
                    results.append(
                        JobListing(
                            platform=self.name,
                            external_id=ext_id,
                            title=title,
                            company=company or "Unknown",
                            location=loc_text or location,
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
                "button[data-testid*='apply' i]",
                "button:has-text('Apply Now')",
                "button:has-text('Quick Apply')",
                "button:has-text('Lamar Cepat')",
                "button:has-text('Lamar Sekarang')",
                "button:has-text('Lamar')",
                "a:has-text('Apply Now')",
                "a:has-text('Lamar')",
                "button:has-text('Apply')",
            ),
            timeout_ms=4000,
        )
        if not clicked:
            return PrefillReport(
                opened_form=False,
                notes=["Tombol Apply Glints tidak ditemukan (mungkin sudah dilamar, expired, atau butuh login di Chrome)."],
            )
        page.wait_for_timeout(1500)
        filled, uploaded = prefill_common_fields(page, config)
        return PrefillReport(
            opened_form=True,
            filled_fields=filled,
            uploaded_resume=uploaded,
            notes=["Paused before Submit. Review Glints modal/form and submit manually."],
        )


class KalibrrAdapter(BaseAdapter):
    name = "kalibrr"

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
        kw = quote_plus(keyword)
        url = f"https://www.kalibrr.com/id-ID/home/te/{kw}"
        if remote_only or location.lower() == "remote":
            url += "?work_from_home=true"
        return url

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
        )
        page.goto(url, timeout=35000)
        page.wait_for_timeout(2500)

        blocker = detect_blocker(page)
        if blocker:
            raise RuntimeError(blocker)

        links = page.locator("a[href*='/c/'][href*='/jobs/']")
        results: list[JobListing] = []
        seen: set[str] = set()
        total = min(links.count(), max_results * 2)
        for idx in range(total):
            if len(results) >= max_results:
                break
            link = links.nth(idx)
            try:
                href = link.get_attribute("href") or ""
                if not href:
                    continue
                if href.startswith("/"):
                    href = "https://www.kalibrr.com" + href
                clean_url = href.split("?")[0]
                if clean_url in seen:
                    continue
                seen.add(clean_url)
                title = " ".join((link.inner_text(timeout=1500) or "").split())
                if not title:
                    continue
                match = re.search(r"/c/([^/]+)/jobs/(\d+)", clean_url)
                company = match.group(1).replace("-", " ").title() if match else "Unknown"
                ext_id = match.group(2) if match else clean_url
                results.append(
                    JobListing(
                        platform=self.name,
                        external_id=ext_id,
                        title=title,
                        company=company,
                        location=location or "Indonesia",
                        url=clean_url,
                        easy_apply=True,
                        snippet=title,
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
                "button:has-text('Apply Now')",
                "a:has-text('Apply Now')",
                "button:has-text('Lamar')",
                "button:has-text('Apply')",
            ),
        )
        if not clicked:
            return PrefillReport(
                opened_form=False,
                notes=["Could not find Apply button on Kalibrr page."],
            )
        page.wait_for_timeout(1500)
        filled, uploaded = prefill_common_fields(page, config)
        return PrefillReport(
            opened_form=True,
            filled_fields=filled,
            uploaded_resume=uploaded,
            notes=["Paused before Submit. Review Kalibrr application and submit manually."],
        )
