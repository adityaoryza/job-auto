"""Automated application status sync from job portals (My Applications) & Gmail via Chrome/Brave CDP."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urljoin

from .tracker import TrackedJob, role_company_fingerprint

SYNCABLE_PORTALS: tuple[str, ...] = ("linkedin", "jobstreet", "glints", "dealls", "kalibrr", "indeed")


@dataclass
class SyncedApplication:
    platform: str
    title: str
    company: str
    url: str
    raw_status: str
    mapped_status: str
    stage_label: str
    external_id: str = ""
    source: str = "portal"  # 'portal' or 'gmail'
    applied_today: bool = False


# Ordered keyword rules: most decisive stage wins
_OFFER_PATTERNS = (
    r"\bjob\s+offer\b",
    r"\boffering\s+letter\b",
    r"\boffer\s+letter\b",
    r"\bhired\b",
    r"\bwe\s+are\s+pleased\s+to\s+offer\b",
    r"\bpenawaran\s+kerja\b",
    r"\bditerima\s+bekerja\b",
    r"\boffer\b",
)

_INTERVIEW_PATTERNS = (
    r"\binterview(?:ing|ed)?\b",
    r"\bwawancara\b",
    r"\bundangan\s+(?:interview|tes|psikotes|assessment)\b",
    r"\btechnical\s+test\b",
    r"\bcoding\s+(?:test|challenge)\b",
    r"\bassessment\b",
    r"\bpsikotes\b",
    r"\bonline\s+test\b",
    r"\bschedule\s+(?:a\s+)?(?:call|chat|meeting|interview)\b",
    r"\bnext\s+(?:step|stage|round)\b",
    r"\bproceed\s+to\s+the\s+next\b",
)

_REJECTED_PATTERNS = (
    r"\bnot\s+selected\b",
    r"\bunlikely\s+to\s+progress\b",
    r"\brejected\b",
    r"\bditolak\b",
    r"\btidak\s+(?:lolos|dilanjutkan|sesuai)\b",
    r"\bbelum\s+(?:berhasil|sesuai|dapat\s+melanjutkan)\b",
    r"\bno\s+longer\s+(?:considering|accepting)\b",
    r"\bnot\s+moving\s+forward\b",
    r"\bregret\s+to\s+inform\b",
    r"\bunfortunately\b",
    r"\bunsuccessful\b",
    r"\bother\s+candidates\b",
    r"\bposition\s+(?:has\s+been\s+)?filled\b",
)

_VIEWED_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"\bresume\s+downloaded\b|\bcv\s+diunduh\b", "Resume downloaded"),
    (r"\bapplication\s+viewed\b|\bviewed\s+by\s+employer\b|\bdilihat\b", "Viewed by HR"),
    (r"\bshortlisted\b|\bterpilih\b", "Shortlisted by HR"),
    (r"\bin\s+review\b|\bunder\s+review\b|\bditinjau\b|\bdalam\s+proses\b|\bscreening\b", "In Review"),
    (r"\bapplied\b|\blamaran\s+terkirim\b|\bsubmitted\b", "Applied"),
)


def classify_portal_status(raw_text: str) -> tuple[str, str]:
    """Classify raw portal badge text or email subject/snippet into (status, clean_stage_label)."""
    clean = " ".join((raw_text or "").split()).strip()
    low = clean.lower()
    if not low:
        return "applied", "Applied"

    # Check rejection BEFORE interview/offer so phrases like "not selected for interview" map to rejected!
    for pat in _REJECTED_PATTERNS:
        if re.search(pat, low):
            return "rejected", _pick_clean_label(clean, "Not selected")

    for pat in _OFFER_PATTERNS:
        if re.search(pat, low):
            return "offer", _pick_clean_label(clean, "Offer")

    for pat in _INTERVIEW_PATTERNS:
        if re.search(pat, low):
            return "interview", _pick_clean_label(clean, "Interview / Test")

    for pat, label in _VIEWED_PATTERNS:
        if re.search(pat, low):
            return "applied", label

    return "applied", _pick_clean_label(clean, "Applied")


def _pick_clean_label(raw: str, fallback: str) -> str:
    txt = " ".join(raw.split()).strip()
    if 2 <= len(txt) <= 44:
        return txt
    return fallback


def _extract_id_from_url(url: str) -> str:
    m = re.search(r"/(?:view|job|jobs|opportunities/jobs)/([A-Za-z0-9_-]{4,})", url)
    if m:
        return m.group(1)
    m2 = re.search(r"[?&](?:jk|jobId|currentJobId)=([A-Za-z0-9_-]{4,})", url)
    return m2.group(1) if m2 else ""


def _company_tokens(company: str) -> str:
    c = (company or "").lower()
    c = re.sub(r"\([^)]*\)", " ", c)
    c = re.sub(r"\b(pt|cv|tbk|persero|inc|ltd|pte|llc|co|corp|indonesia|group|global|teknologi|digital|solutions|services|consulting|service|internasional)\b\.?", " ", c)
    c = re.sub(r"[^a-z0-9]+", " ", c).strip()
    return c


def match_email_to_jobs(
    sender: str,
    subject: str,
    snippet: str,
    active_jobs: list[TrackedJob],
) -> list[SyncedApplication]:
    """Match an HR email row against active applied/interview jobs by company name or brand token."""
    combined = f"{sender} {subject} {snippet}".lower()
    combined_compact = re.sub(r"[^a-z0-9]+", "", combined)
    mapped, label = classify_portal_status(f"{subject} {snippet}")
    # Only emit email updates for decisive HR signals (interview / offer / rejected)
    if mapped not in ("interview", "offer", "rejected"):
        return []

    matches: list[SyncedApplication] = []
    for job in active_jobs:
        if job.status not in ("applied", "interview", "shortlisted"):
            continue
        comp_core = _company_tokens(job.company)
        if len(comp_core) < 3:
            continue
        comp_compact = re.sub(r"[^a-z0-9]+", "", comp_core)
        first_tok = comp_core.split()[0] if comp_core.split() else ""
        is_hit = bool(
            re.search(r"\b" + re.escape(comp_core) + r"\b", combined)
            or (len(comp_compact) >= 5 and comp_compact in combined_compact)
            or (len(first_tok) >= 5 and re.search(r"\b" + re.escape(first_tok) + r"\b", sender.lower()))
        )
        if is_hit:
            subj_short = " ".join(subject.split()).strip()[:46]
            matches.append(
                SyncedApplication(
                    platform=job.platform,
                    title=job.title,
                    company=job.company,
                    url=job.url,
                    raw_status=subject,
                    mapped_status=mapped,
                    stage_label=f"Gmail: {subj_short}" if subj_short else f"Gmail: {label}",
                    external_id=job.external_id,
                    source="gmail",
                )
            )
    return matches


# Portal My-Applications URLs & lightweight DOM extraction specs
PORTAL_MY_APPS: dict[str, dict[str, Any]] = {
    "linkedin": {
        "url": "https://www.linkedin.com/jobs-tracker/",
        "login_markers": ("/login", "/checkpoint", "/uas/login", "sign in"),
        "tabs": (
            ("In Progress", "applied", "In Progress"),
            ("Interview", "interview", "LinkedIn: Interview"),
            ("Applied", "applied", "Applied"),
            ("Archived", "", "Archived"),
        ),
        "card_selectors": (
            "[data-chameleon-result-urn]",
            "li.reusable-search__result-container",
            "ul.reusable-search__entity-result-list > li",
            "div.entity-result",
            "main ul > li",
        ),
        "base_url": "https://www.linkedin.com",
    },
    "jobstreet": {
        "url": "https://id.jobstreet.com/id/my-activity/applied-jobs",
        "login_markers": ("/login", "/oauth/authorize", "sign in to"),
        "card_selectors": (
            "[data-automation='appliedJobCard']",
            "[data-testid='applied-job-card']",
            "article",
            "main section > div",
            "main li",
        ),
        "base_url": "https://id.jobstreet.com",
    },
    "glints": {
        "url": "https://glints.com/id/user/applications",
        "login_markers": ("/login", "masuk ke glints"),
        "card_selectors": (
            "[class*='ApplicationCard']",
            "[class*='application-card']",
            "[data-testid*='application']",
            "main article",
        ),
        "base_url": "https://glints.com",
    },
    "dealls": {
        "url": "https://dealls.com/lamaran-saya",
        "login_markers": ("/sign-in", "/login"),
        "card_selectors": (
            "a[href*='/loker/']",
            "[class*='Application']",
            "main article",
        ),
        "base_url": "https://dealls.com",
    },
    "kalibrr": {
        "url": "https://jobseeker.kalibrr.com/job-board/my-applications/1",
        "login_markers": ("/login", "/sign_in"),
        "card_selectors": (
            "[class*='application']",
            "article",
            "main li",
        ),
        "base_url": "https://www.kalibrr.com",
    },
    "indeed": {
        "url": "https://myjobs.indeed.com/applied",
        "login_markers": ("secure.indeed.com/auth", "/account/login"),
        "card_selectors": (
            "[data-testid*='job']",
            "[class*='AppliedJob']",
            "article",
            "main li",
        ),
        "base_url": "https://id.indeed.com",
    },
}


def _extract_cards_from_page(page: Any, selectors_js: list[str], *, limit: int = 50) -> list[dict[str, Any]]:
    return page.evaluate(
        """([selectors, maxItems]) => {
            let nodes = [];
            for (const sel of selectors) {
                const found = Array.from(document.querySelectorAll(sel)).filter(el => {
                    const t = (el.innerText || '').trim();
                    return t.length >= 20 && !/^(Saved|In Progress|Applied|Interview|Archived)\\s*[·•]?\\s*\\d*$/i.test(t);
                });
                if (found.length > 0) { nodes = found; break; }
            }
            // Universal fallback: locate job links and walk up to their card wrapper
            if (nodes.length === 0) {
                const anchors = Array.from(document.querySelectorAll(
                    'a[href*="/jobs/view/"], a[href*="/job/"], a[href*="/loker/"], a[href*="/opportunities/jobs/"], a[href*="/c/"], a[href*="viewjob"], a[href*="jk="]'
                ));
                const seenNodes = new Set();
                for (const a of anchors) {
                    let cur = a;
                    for (let i = 0; i < 5 && cur && cur.parentElement; i++) {
                        const parent = cur.parentElement;
                        const txt = (parent.innerText || '').trim();
                        if (txt.length >= 25 && txt.length <= 750 && (parent.tagName === 'LI' || parent.tagName === 'ARTICLE' || parent.tagName === 'DIV')) {
                            cur = parent;
                            if (parent.tagName === 'LI' || parent.tagName === 'ARTICLE') break;
                        } else {
                            break;
                        }
                    }
                    if (!seenNodes.has(cur)) { seenNodes.add(cur); nodes.push(cur); }
                }
            }
            const out = [];
            const seen = new Set();
            for (const el of nodes.slice(0, maxItems)) {
                const text = (el.innerText || '').trim();
                if (!text || text.length < 10) continue;
                const a = el.matches('a[href]') ? el : el.querySelector('a[href*="/jobs/"], a[href*="/job/"], a[href*="/loker/"], a[href*="/opportunities/"], a[href*="/c/"], a[href]');
                const href = a ? (a.getAttribute('href') || '') : '';
                const lines = text.split('\\n').map(s => s.trim()).filter(Boolean);
                const key = (href || lines.slice(0, 2).join('|')).slice(0, 140);
                if (seen.has(key)) continue;
                seen.add(key);
                out.push({ href, lines: lines.slice(0, 10), fullText: text.slice(0, 500) });
            }
            return out;
        }""",
        [selectors_js, limit],
    )


def _click_tab_by_text(page: Any, label: str) -> bool:
    """Click a pill/tab button whose visible text starts with label (e.g. 'Applied · 277')."""
    try:
        clicked = page.evaluate(
            """(target) => {
                const low = target.toLowerCase();
                const els = Array.from(document.querySelectorAll('button, a, [role="tab"]'));
                for (const el of els) {
                    const txt = (el.innerText || '').trim().toLowerCase();
                    if (!txt) continue;
                    if (txt === low || txt.startsWith(low + ' ') || txt.startsWith(low + '·') || txt.startsWith(low + '\\n')) {
                        // Skip empty 0-count tabs like "Interview · 0"
                        if (/[·•\\s]0$/.test(txt)) return 'empty';
                        el.click();
                        return 'clicked';
                    }
                }
                return 'missing';
            }""",
            label,
        )
        return clicked == "clicked"
    except Exception:
        return False


def scrape_portal_applications(page: Any, platform: str) -> tuple[list[SyncedApplication], str]:
    """Visit a portal's 'My Applications' page in an authenticated browser tab and extract statuses.

    Returns (records, note_message). Never attempts to bypass login or anti-bot walls.
    """
    spec = PORTAL_MY_APPS.get(platform.lower())
    if not spec:
        return [], f"{platform}: sync belum didukung"

    page.goto(spec["url"], wait_until="domcontentloaded", timeout=25000)
    page.wait_for_timeout(3200)

    cur_url = (page.url or "").lower()
    page_title = (page.title() or "").lower()
    for marker in spec["login_markers"]:
        if marker in cur_url or (marker in page_title and "applied" not in cur_url and "jobs-tracker" not in cur_url):
            return [], f"{platform}: belum login di browser, dilewati"

    selectors_js = list(spec["card_selectors"])
    tabs = spec.get("tabs")
    batches: list[tuple[list[dict[str, Any]], str, str]] = []

    if tabs:
        # Multi-tab tracker (e.g. LinkedIn /jobs-tracker/: In Progress, Interview, Applied, Archived)
        for tab_label, forced_status, default_stage in tabs:
            if not _click_tab_by_text(page, tab_label):
                continue
            page.wait_for_timeout(2400)
            for _ in range(2):
                try:
                    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                    page.wait_for_timeout(800)
                except Exception:
                    break
            items = _extract_cards_from_page(page, selectors_js, limit=40)
            if items:
                batches.append((items, forced_status, default_stage))
    else:
        for _ in range(3):
            try:
                page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                page.wait_for_timeout(900)
            except Exception:
                break
        batches.append((_extract_cards_from_page(page, selectors_js, limit=60), "", ""))

    records: list[SyncedApplication] = []
    base_url = spec["base_url"]
    seen_fps: set[str] = set()
    skip_titles = {
        "applied", "saved", "archived", "my jobs", "all", "in review",
        "in progress", "interview", "job tracker", "find more jobs", "no jobs here",
    }
    for raw_items, forced_status, default_stage in batches:
        for item in raw_items or []:
            lines = [str(l).strip() for l in (item.get("lines") or []) if str(l).strip()]
            if len(lines) < 2:
                continue
            title = lines[0][:140]
            company = lines[1][:120]
            if len(title) < 3 or title.lower() in skip_titles:
                continue
            fp = role_company_fingerprint(title, company) or re.sub(r"[^a-z0-9]+", "", f"{title}{company}".lower())[:32]
            if fp in seen_fps:
                continue
            seen_fps.add(fp)
            href = str(item.get("href") or "").strip()
            sep = "&" if "?" in spec["url"] else "?"
            fallback_url = f"{spec['url']}{sep}jobauto_sync={fp}"
            full_url = urljoin(base_url, href) if href else fallback_url
            if full_url.rstrip("/") == spec["url"].rstrip("/"):
                full_url = fallback_url
            status_chunk = " · ".join(lines[2:]) if len(lines) > 2 else str(item.get("fullText") or "")
            mapped, stage_label = classify_portal_status(status_chunk)
            if forced_status == "interview":
                mapped = "interview"
                stage_label = default_stage or stage_label
            elif default_stage and stage_label == "Applied":
                stage_label = default_stage
            is_today = bool(
                re.search(
                    r"\b(today|just now|hari ini|baru saja|\d+\s*(?:m|min|mins|minute|minutes|h|hr|hrs|hour|hours|jam|menit)\s*(?:ago|lalu)?)\b",
                    status_chunk.lower(),
                )
            )
            records.append(
                SyncedApplication(
                    platform=platform.lower(),
                    title=title,
                    company=company,
                    url=full_url,
                    raw_status=status_chunk[:160],
                    mapped_status=mapped,
                    stage_label=stage_label,
                    external_id=_extract_id_from_url(full_url) or fp,
                    source="portal",
                    applied_today=is_today,
                )
            )

    if not records:
        return [], f"{platform}: 0 lamaran dicek (url: {cur_url[:70]})"
    return records, f"{platform}: {len(records)} lamaran dicek"


def scrape_gmail_hr_updates(page: Any, active_jobs: list[TrackedJob]) -> tuple[list[SyncedApplication], str]:
    """Check authenticated Gmail web search for recent HR interview/offer/rejection emails matching applied jobs."""
    if not active_jobs:
        return [], "gmail: belum ada lamaran aktif untuk dicocokkan"

    search_url = (
        "https://mail.google.com/mail/u/0/#search/"
        "(interview+OR+wawancara+OR+assessment+OR+psikotes+OR+offer+OR+%22not+selected%22+OR+unfortunately+OR+lamaran)+newer_than:30d"
    )
    page.goto(search_url, wait_until="domcontentloaded", timeout=25000)
    page.wait_for_timeout(4000)

    cur_url = (page.url or "").lower()
    if "accounts.google.com" in cur_url or "mail.google.com" not in cur_url:
        return [], "gmail: belum login di browser, dilewati"

    rows: list[dict[str, str]] = page.evaluate(
        """() => {
            const trs = Array.from(document.querySelectorAll('tr.zA'));
            return trs.slice(0, 40).map(tr => {
                const senderEl = tr.querySelector('.yW, .zF, .yP');
                const subjEl = tr.querySelector('.bog, .bqe');
                const snipEl = tr.querySelector('.y2');
                return {
                    sender: senderEl ? (senderEl.innerText || '').trim() : '',
                    subject: subjEl ? (subjEl.innerText || '').trim() : '',
                    snippet: snipEl ? (snipEl.innerText || '').trim() : '',
                };
            }).filter(r => r.subject || r.sender);
        }"""
    )

    records: list[SyncedApplication] = []
    for r in rows or []:
        matched = match_email_to_jobs(
            str(r.get("sender") or ""),
            str(r.get("subject") or ""),
            str(r.get("snippet") or ""),
            active_jobs,
        )
        records.extend(matched)

    return records, f"gmail: {len(rows or [])} email HR dipindai, {len(records)} cocok"
