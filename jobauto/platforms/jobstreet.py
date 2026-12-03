"""JobStreet / Seek search and Quick Apply pre-fill adapter."""
from __future__ import annotations

import math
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


class JobStreetAdapter(BaseAdapter):
    name = "jobstreet"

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
        kw_slug = re.sub(r"[^a-z0-9]+", "-", keyword.lower()).strip("-") or "jobs"
        base = f"https://id.jobstreet.com/id/{kw_slug}-jobs"
        if location and location.lower() not in ("indonesia", "remote"):
            loc_slug = re.sub(r"[^a-z0-9]+", "-", location.lower()).strip("-")
            if loc_slug:
                base = f"{base}/in-{loc_slug}"
        params: dict[str, str] = {}
        if remote_only or (location and location.lower() == "remote"):
            params["workarrangement"] = "3"
        else:
            params["keywords"] = keyword
        if posted_within_minutes and posted_within_minutes > 0:
            days = max(1, math.ceil(posted_within_minutes / 1440))
            params["daterange"] = str(days)
            params["sortmode"] = "ListedDate"
        return f"{base}?{urlencode(params)}"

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
        goto_and_wait(
            page,
            url,
            "article[data-card-type='JobCard'], article[data-automation='normalJob'], [data-automation='searchZeroResults']",
        )

        cards = page.locator("article[data-card-type='JobCard'], article[data-automation='normalJob']")
        if cards.count() == 0:
            cards = page.locator("article")

        results: list[JobListing] = []
        total = min(cards.count(), max_results)
        for idx in range(total):
            card = cards.nth(idx)
            try:
                link_loc = card.locator("a[data-automation='jobTitle'], a[href*='/job/']").first
                if link_loc.count() == 0:
                    continue
                href = link_loc.get_attribute("href") or ""
                if href.startswith("/"):
                    href = "https://id.jobstreet.com" + href
                job_id_match = re.search(r"/job/(\d+)", href)
                ext_id = job_id_match.group(1) if job_id_match else href.split("?")[0]
                clean_url = href.split("?")[0]

                title = extract_text_first(
                    card, ("a[data-automation='jobTitle']", "h3", "a[href*='/job/']")
                )
                company = extract_text_first(
                    card, ("a[data-automation='jobCompany']", "[data-automation='jobCompany']")
                )
                loc_text = extract_text_first(
                    card, ("a[data-automation='jobLocation']", "[data-automation='jobLocation']")
                )
                snippet = card.inner_text(timeout=1500)[:300]
                if title and clean_url:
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
                "a[data-automation='job-detail-apply']",
                "button[data-automation='job-detail-apply']",
                "a:has-text('Quick apply')",
                "a:has-text('Lamar cepat')",
                "button:has-text('Apply')",
            ),
        )
        if not clicked:
            return PrefillReport(
                opened_form=False,
                notes=["Could not find Apply button on JobStreet page."],
            )

        page.wait_for_timeout(2000)
        blocker = detect_blocker(page)
        if blocker:
            return PrefillReport(opened_form=False, blocker=blocker)

        filled, uploaded = prefill_common_fields(page, config)
        return PrefillReport(
            opened_form=True,
            filled_fields=filled,
            uploaded_resume=uploaded,
            notes=["Paused before Submit. Review JobStreet application form and submit manually."],
        )
