"""LinkedIn Jobs search and Easy Apply pre-fill adapter."""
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
    prefill_common_fields,
)

if TYPE_CHECKING:
    from playwright.sync_api import Page


class LinkedInAdapter(BaseAdapter):
    name = "linkedin"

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
        params: dict[str, str] = {"keywords": keyword}
        if location:
            params["location"] = location
        if remote_only:
            params["f_WT"] = "2"
        if easy_apply_only:
            params["f_AL"] = "true"
        if early_applicant_only:
            params["f_EA"] = "true"
        if posted_within_minutes and posted_within_minutes > 0:
            params["f_TPR"] = f"r{int(posted_within_minutes) * 60}"
            params["sortBy"] = "DD"
        return "https://www.linkedin.com/jobs/search/?" + urlencode(params)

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
        page.goto(url, wait_until="domcontentloaded", timeout=35000)
        try:
            page.wait_for_selector(
                "[componentkey^='job-card-component-ref-'], li[data-occludable-job-id], a[href*='/jobs/view/']",
                timeout=7500,
            )
        except Exception:
            pass  # no cards: blocker check below, else empty result (no blind sleep)

        blocker = detect_blocker(page)
        if blocker:
            raise RuntimeError(blocker)

        # Scroll left results pane to hydrate lazy cards
        try:
            page.evaluate(
                """() => {
                    const panes = document.querySelectorAll('.scaffold-layout__list, main, [role="main"]');
                    for (const el of panes) {
                        if (el && el.scrollHeight > el.clientHeight + 80) el.scrollTop = Math.min(el.scrollHeight, 1400);
                    }
                }"""
            )
            page.wait_for_timeout(700)
        except Exception:
            pass

        # Strategy 1: LinkedIn 2026 /jobs/search-results/ React cards ([componentkey^="job-card-component-ref-"])
        try:
            ck_items = page.evaluate(
                """(limit) => {
                    const out = [];
                    const seen = new Set();
                    const cards = Array.from(document.querySelectorAll('[componentkey^="job-card-component-ref-"]'));
                    for (const card of cards) {
                        const ck = card.getAttribute('componentkey') || '';
                        const m = ck.match(/job-card-component-ref-(\\d+)/);
                        if (!m || seen.has(m[1])) continue;
                        const rawTxt = (card.innerText || '').trim();
                        if (!rawTxt) continue;
                        const lines = rawTxt.split(/\\n+/).map(s => s.trim()).filter(Boolean);
                        if (!lines.length) continue;
                        seen.add(m[1]);
                        let title = lines[0].replace(/^Selected,\\s*/i, '').replace(/\\s*\\(Verified job\\)\\s*$/i, '').trim();
                        let company = '';
                        let loc = '';
                        for (let i = 1; i < lines.length; i++) {
                            const ln = lines[i].replace(/\\s*\\(Verified job\\)\\s*$/i, '').trim();
                            if (!ln || ln.toLowerCase() === title.toLowerCase()) continue;
                            if (!company) {
                                company = ln;
                            } else if (!loc) {
                                loc = ln;
                                break;
                            }
                        }
                        if (title) {
                            out.push({ id: m[1], title, company, loc, txt: rawTxt.slice(0, 320) });
                            if (out.length >= limit) break;
                        }
                    }
                    return out;
                }""",
                max_results,
            )
            if ck_items:
                return [
                    JobListing(
                        platform=self.name,
                        external_id=str(it["id"]),
                        title=str(it["title"]),
                        company=str(it.get("company") or "Unknown"),
                        location=str(it.get("loc") or location),
                        url=f"https://www.linkedin.com/jobs/view/{it['id']}/",
                        easy_apply=("easy apply" in str(it.get("txt", "")).lower()) or easy_apply_only,
                        snippet=str(it.get("txt") or ""),
                    )
                    for it in ck_items
                ]
        except Exception:
            pass

        card_selectors = (
            "li[data-occludable-job-id]",
            "li.scaffold-layout__list-item",
            "li.jobs-search-results__list-item",
            "div[data-job-id]",
            "div.job-card-container",
            "ul.jobs-search__results-list > li",
            "div.base-card",
        )
        cards = None
        for sel in card_selectors:
            loc = page.locator(sel)
            if loc.count() > 0:
                cards = loc
                break
        if cards is None:
            # Resilient fallback: walk up parent container (<=450 chars) so company + location are captured too
            try:
                raw_items = page.evaluate(
                    """(limit) => {
                        const out = [];
                        const seen = new Set();
                        for (const a of document.querySelectorAll("a[href*='/jobs/view/']")) {
                            const href = a.getAttribute('href') || '';
                            const m = href.match(/\\/jobs\\/view\\/(\\d+)/);
                            if (!m || seen.has(m[1])) continue;
                            seen.add(m[1]);
                            let card = a;
                            for (let i = 0; i < 6 && card.parentElement; i++) {
                                const pt = (card.parentElement.innerText || '').trim();
                                if (pt.length <= 450) card = card.parentElement; else break;
                            }
                            const txt = ((card && card.innerText) || a.innerText || '').trim();
                            const lines = txt.split(/\\n+/).map(s => s.trim()).filter(Boolean);
                            const title = (a.innerText || lines[0] || '').trim().split('\\n')[0].trim();
                            let company = '';
                            let loc = '';
                            for (const ln of lines) {
                                if (!ln || ln.toLowerCase() === title.toLowerCase()) continue;
                                if (!company && !/^(promoted|easy apply|full-time|part-time|on-site|remote|hybrid|save|apply)$/i.test(ln)) {
                                    company = ln;
                                } else if (company && !loc) {
                                    loc = ln;
                                    break;
                                }
                            }
                            if (title) out.push({ id: m[1], title, company, loc, txt: txt.slice(0, 300) });
                            if (out.length >= limit) break;
                        }
                        return out;
                    }""",
                    max_results,
                )
                return [
                    JobListing(
                        platform=self.name,
                        external_id=str(it["id"]),
                        title=str(it["title"]),
                        company=str(it.get("company") or "Unknown"),
                        location=str(it.get("loc") or location),
                        url=f"https://www.linkedin.com/jobs/view/{it['id']}/",
                        easy_apply=("easy apply" in str(it.get("txt", "")).lower()) or easy_apply_only,
                        snippet=str(it.get("txt") or ""),
                    )
                    for it in (raw_items or [])
                ]
            except Exception:
                return []

        results: list[JobListing] = []
        total = min(cards.count(), max_results)
        for idx in range(total):
            card = cards.nth(idx)
            try:
                link_loc = card.locator("a[href*='/jobs/view/']").first
                if link_loc.count() == 0:
                    continue
                href = link_loc.get_attribute("href") or ""
                if href.startswith("/"):
                    href = "https://www.linkedin.com" + href
                job_id_match = re.search(r"/jobs/view/(\d+)", href)
                ext_id = job_id_match.group(1) if job_id_match else href.split("?")[0]
                clean_url = (
                    f"https://www.linkedin.com/jobs/view/{ext_id}/"
                    if job_id_match
                    else href.split("?")[0]
                )
                title = extract_text_first(
                    card,
                    (
                        "a.job-card-list__title",
                        "a[href*='/jobs/view/'] strong",
                        "h3.base-search-card__title",
                        "a[href*='/jobs/view/']",
                    ),
                )
                company = extract_text_first(
                    card,
                    (
                        ".job-card-container__primary-description",
                        ".artdeco-entity-lockup__subtitle",
                        "h4.base-search-card__subtitle",
                    ),
                )
                loc_text = extract_text_first(
                    card,
                    (
                        ".job-card-container__metadata-item",
                        ".artdeco-entity-lockup__caption",
                        ".job-search-card__location",
                    ),
                )
                card_text = card.inner_text(timeout=1500)
                easy = "easy apply" in card_text.lower() or easy_apply_only
                if title and clean_url:
                    results.append(
                        JobListing(
                            platform=self.name,
                            external_id=ext_id,
                            title=title,
                            company=company or "Unknown",
                            location=loc_text or location,
                            url=clean_url,
                            easy_apply=easy,
                            snippet=card_text[:300],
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
                "button.jobs-apply-button",
                "button:has-text('Easy Apply')",
                "button:has-text('Apply')",
            ),
        )
        if not clicked:
            return PrefillReport(
                opened_form=False,
                notes=["Could not find Easy Apply / Apply button (may already be applied or closed)."],
            )

        page.wait_for_timeout(1500)
        all_filled: list[str] = []
        uploaded_any = False

        # Step through up to 3 Easy Apply "Next" steps automatically, stopping before Review/Submit
        for step_idx in range(3):
            filled, uploaded = prefill_common_fields(page, config)
            all_filled.extend(filled)
            uploaded_any = uploaded_any or uploaded

            # Stop immediately if Submit or Review button is visible
            submit_vis = False
            for stop_sel in ("button:has-text('Submit application')", "button:has-text('Review')", "button:has-text('Tinjau')"):
                try:
                    loc = page.locator(stop_sel).first
                    if loc.count() > 0 and loc.is_visible(timeout=500):
                        submit_vis = True
                        break
                except Exception:
                    pass
            if submit_vis:
                break

            next_clicked = click_first_visible(
                page,
                (
                    "button[aria-label='Continue to next step']",
                    "button:has-text('Next')",
                    "button:has-text('Berikutnya')",
                ),
                timeout_ms=1500,
            )
            if not next_clicked:
                break
            page.wait_for_timeout(1200)

        return PrefillReport(
            opened_form=True,
            filled_fields=all_filled,
            uploaded_resume=uploaded_any,
            notes=["Paused before Submit. Review steps/questions in Brave and submit manually."],
        )
