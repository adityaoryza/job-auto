"""Direct ATS search & pre-fill adapter (Greenhouse, Lever, Ashby via DuckDuckGo)."""
from __future__ import annotations

import re
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, unquote, urlencode, urlparse

from ..config import AppConfig
from .base import (
    BaseAdapter,
    JobListing,
    PrefillReport,
    click_first_visible,
    detect_blocker,
    goto_and_wait,
    prefill_common_fields,
)

if TYPE_CHECKING:
    from playwright.sync_api import Page

ATS_HOSTS = (
    "boards.greenhouse.io",
    "job-boards.greenhouse.io",
    "jobs.lever.co",
    "jobs.ashbyhq.com",
)


def _unwrap_ddg_href(href: str) -> str:
    if "duckduckgo.com/l/?" in href:
        qs = parse_qs(urlparse(href).query)
        if "uddg" in qs and qs["uddg"]:
            return unquote(qs["uddg"][0])
    return href


def _parse_ats_url(url: str) -> tuple[str, str] | None:
    """Return (company_name, external_id) if url is a direct ATS job posting, else None."""
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    if not any(h in host for h in ATS_HOSTS):
        return None
    parts = [p for p in parsed.path.strip("/").split("/") if p]
    if "greenhouse.io" in host and len(parts) >= 3 and parts[1] == "jobs":
        return parts[0].replace("-", " ").title(), f"gh-{parts[0]}-{parts[2]}"
    if ("lever.co" in host or "ashbyhq.com" in host) and len(parts) >= 2:
        if parts[1] in ("apply", "jobs"):
            return None
        return parts[0].replace("-", " ").title(), f"{host.split('.')[1]}-{parts[0]}-{parts[1][:12]}"
    return None


class AtsAdapter(BaseAdapter):
    name = "ats"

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
        sites = "(site:boards.greenhouse.io OR site:job-boards.greenhouse.io OR site:jobs.lever.co OR site:jobs.ashbyhq.com)"
        loc_term = "Remote" if remote_only else location
        query = f'{sites} "{keyword}" {loc_term}'.strip()
        params: dict[str, str] = {"q": query, "ia": "web"}
        if posted_within_minutes and posted_within_minutes > 0:
            if posted_within_minutes <= 1440:
                params["df"] = "d"
            elif posted_within_minutes <= 10080:
                params["df"] = "w"
            else:
                params["df"] = "m"
        return "https://duckduckgo.com/?" + urlencode(params)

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
        goto_and_wait(
            page,
            url,
            "a[href*='greenhouse.io'], a[href*='lever.co'], a[href*='ashbyhq.com'], .no-results, [data-testid='no-results']",
        )

        anchors = page.locator("a[href*='greenhouse.io'], a[href*='lever.co'], a[href*='ashbyhq.com']")
        results: list[JobListing] = []
        seen: set[str] = set()
        total = min(anchors.count(), max_results * 3)
        for idx in range(total):
            if len(results) >= max_results:
                break
            a = anchors.nth(idx)
            try:
                raw_href = a.get_attribute("href") or ""
                clean_url = _unwrap_ddg_href(raw_href).split("?")[0].rstrip("/")
                if not clean_url or clean_url in seen:
                    continue
                meta = _parse_ats_url(clean_url)
                if not meta:
                    continue
                seen.add(clean_url)
                company, ext_id = meta
                raw_title = " ".join((a.inner_text(timeout=1000) or "").split())
                if not raw_title or raw_title.startswith("http"):
                    continue
                # Strip trailing " - Company" or " at Company" common in ATS page titles
                title = re.sub(r"\s+[-|@]\s+.*$", "", raw_title).strip() or raw_title
                snippet = raw_title
                try:
                    art = a.locator("xpath=ancestor::article[1]").first
                    if art.count() > 0:
                        snippet = art.inner_text(timeout=1000)[:350]
                except Exception:
                    pass
                results.append(
                    JobListing(
                        platform=self.name,
                        external_id=ext_id,
                        title=title,
                        company=company,
                        location=location or "Remote",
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
        page.wait_for_timeout(1800)
        blocker = detect_blocker(page)
        if blocker:
            return PrefillReport(opened_form=False, blocker=blocker)

        click_first_visible(
            page,
            (
                "a:has-text('Apply for this job')",
                "button:has-text('Apply for this job')",
                "a[href*='#app']",
                "button:has-text('Apply Now')",
                "button:has-text('Apply')",
            ),
            timeout_ms=2500,
        )
        page.wait_for_timeout(1000)
        filled, uploaded = prefill_common_fields(page, config)
        return PrefillReport(
            opened_form=True,
            filled_fields=filled,
            uploaded_resume=uploaded,
            notes=["ATS 1-page form ready. Review fields in browser and submit manually."],
        )
