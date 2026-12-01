"""Indeed search and Indeed Apply pre-fill adapter."""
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
    prefill_common_fields,
)

if TYPE_CHECKING:
    from playwright.sync_api import Page


class IndeedAdapter(BaseAdapter):
    name = "indeed"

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
        params: dict[str, str] = {"q": keyword}
        if location:
            params["l"] = location
        if remote_only:
            params["sc"] = "0kf:attr(DSQF7);"
        if posted_within_minutes and posted_within_minutes > 0:
            params["fromage"] = str(max(1, math.ceil(posted_within_minutes / 1440)))
            params["sort"] = "date"
        return "https://id.indeed.com/jobs?" + urlencode(params)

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

        cards = page.locator("div.job_seen_beacon, li.css-5lfssm")
        results: list[JobListing] = []
        total = min(cards.count(), max_results)
        for idx in range(total):
            card = cards.nth(idx)
            try:
                link_loc = card.locator("a.jcs-JobTitle, a[data-jk]").first
                if link_loc.count() == 0:
                    continue
                jk = link_loc.get_attribute("data-jk") or ""
                href = link_loc.get_attribute("href") or ""
                if not jk:
                    m = re.search(r"jk=([a-zA-Z0-9]+)", href)
                    jk = m.group(1) if m else ""
                if jk:
                    clean_url = f"https://id.indeed.com/viewjob?jk={jk}"
                elif href.startswith("/"):
                    clean_url = "https://id.indeed.com" + href.split("&")[0]
                else:
                    clean_url = href
                title = extract_text_first(card, ("h2.jobTitle", "a.jcs-JobTitle"))
                company = extract_text_first(card, ("[data-testid='company-name']", ".companyName"))
                loc_text = extract_text_first(card, ("[data-testid='text-location']", ".companyLocation"))
                snippet = card.inner_text(timeout=1500)[:300]
                easy = "easily apply" in snippet.lower() or "lamar dengan mudah" in snippet.lower()
                if title and clean_url:
                    results.append(
                        JobListing(
                            platform=self.name,
                            external_id=jk or clean_url,
                            title=title,
                            company=company or "Unknown",
                            location=loc_text or location,
                            url=clean_url,
                            easy_apply=easy,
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
                "button#indeedApplyButton",
                "button:has-text('Apply now')",
                "button:has-text('Lamar sekarang')",
                "a:has-text('Apply on company site')",
            ),
        )
        if not clicked:
            return PrefillReport(
                opened_form=False,
                notes=["Could not find Apply button on Indeed page."],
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
            notes=["Paused before Submit. Review Indeed application and submit manually."],
        )
