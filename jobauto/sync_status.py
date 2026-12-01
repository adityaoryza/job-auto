"""Automated application status sync from 6 job portals & Gmail via authenticated Chrome/Brave CDP.

Each portal uses a dedicated extractor verified against its live DOM structure, pagination, and tabs.
"""
from __future__ import annotations

import datetime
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
    location: str = ""
    salary: str = ""
    external_id: str = ""
    source: str = "portal"  # 'portal' or 'gmail'
    applied_today: bool = False


_OFFER_PATTERNS = (
    r"\bjob\s+offer\b",
    r"\boffering\s+letter\b",
    r"\boffer\s+letter\b",
    r"\btahap\s+offering\b",
    r"\bhired\b",
    r"\bdirekrut\b",
    r"\bwe\s+are\s+pleased\s+to\s+offer\b",
    r"\bpenawaran\s+kerja\b",
    r"\bditerima\s+bekerja\b",
    r"^\s*offer(?:ing)?\s*$",
)

_INTERVIEW_PATTERNS = (
    r"\binterview(?:ing|ed)?\b",
    r"\bwawancara\b",
    r"\bundangan\s+(?:interview|tes|psikotes|assessment)\b",
    r"\btechnical\s+test\b",
    r"\bcoding\s+(?:test|challenge)\b",
    r"\bassessment\b",
    r"\bskill\s*&\s*psikotes\b",
    r"\bpsikotes\b",
    r"\bonline\s+test\b",
    r"\bschedule\s+(?:a\s+)?(?:call|chat|meeting|interview)\b",
    r"\bnext\s+(?:step|stage|round)\b",
    r"\bproceed\s+to\s+the\s+next\b",
)

_REJECTED_PATTERNS = (
    r"\bnot\s+selected\b",
    r"\bunlikely\s+to\s+progress\b",
    r"\bkecil\s+kemungkinan\b",
    r"\brejected\b",
    r"\bditolak\b",
    r"\btidak\s+sesuai\b",
    r"\bbelum\s+sesuai\b",
    r"\btidak\s+(?:lolos|dilanjutkan|dapat\s+melanjutkan)\b",
    r"\bbelum\s+(?:berhasil|dapat\s+melanjutkan)\b",
    r"\bno\s+longer\s+(?:considering|accepting)\b",
    r"\bnot\s+moving\s+forward\b",
    r"\bregret\s+to\s+inform\b",
    r"\bunfortunately\b",
    r"\bunsuccessful\b",
    r"\bother\s+candidates\b",
    r"\bposition\s+(?:has\s+been\s+)?filled\b",
)

_VIEWED_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"\bresume\s+(?:was\s+)?downloaded\b|\bcv\s+diunduh\b", "Resume downloaded"),
    (
        r"\bapplication\s+(?:was\s+)?viewed\b|\bviewed\s+by\s+employer\b|\btelah\s+melihat\s+lamaranmu\b|\blamaran\s+dilihat\b|\bdilihat\b",
        "Viewed by HR",
    ),
    (r"\bshortlisted\b|\bcv\s+shortlist|\bterpilih\b", "Shortlisted by HR"),
    (r"\bchat\s+dimulai\b|\bterhubung\s+dengan\s+hrd\b|\bemployer\s+contacted\b", "HR Chat Started"),
    (r"\bin\s+review\b|\bunder\s+review\b|\bdalam\s+review\b|\bditinjau\b|\bapplication\s+review\b|\bscreening\b", "In Review"),
    (r"\bjob\s+closed\b|\bclosed\b|\bexpired\b", "Job Closed"),
    (r"\bincomplete\b", "Incomplete"),
    (r"\bapplied\b|\blamaran\s+(?:terkirim|dikirim)\b|\bapplication\s+sent\b|\bsubmitted\b|\btelah\s+membuka\b", "Applied"),
)


def classify_portal_status(raw_text: str) -> tuple[str, str]:
    """Classify raw portal badge text or email subject/snippet into (status, clean_stage_label)."""
    clean = " ".join((raw_text or "").split()).strip()
    low = clean.lower()
    if not low:
        return "applied", "Applied"

    # Rejection check FIRST so "not selected for interview" always maps to rejected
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
    m = re.search(r"/(?:view|job|jobs|opportunities/jobs|applications)/([A-Za-z0-9_-]{4,})", url)
    if m:
        return m.group(1)
    m2 = re.search(r"[?&](?:jk|jobId|currentJobId)=([A-Za-z0-9_-]{4,})", url)
    return m2.group(1) if m2 else ""


def _is_applied_today_text(text: str) -> bool:
    low = (text or "").lower()
    if re.search(
        r"\b(today|just now|hari ini|baru saja|\d+\s*(?:m|min|mins|minute|minutes|h|hr|hrs|hour|hours|jam|menit)\s*(?:ago|lalu)?)\b",
        low,
    ):
        return True
    now = datetime.date.today()
    id_months = ("jan", "feb", "mar", "apr", "mei", "jun", "jul", "agu", "sep", "okt", "nov", "des")
    en_months = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
    m_id = id_months[now.month - 1]
    m_en = en_months[now.month - 1]
    day_s = str(now.day)
    yr_s = str(now.year)
    if yr_s in low and (re.search(rf"\b{day_s}\s+{m_id}\w*\s+{yr_s}\b", low) or re.search(rf"\b(?:{m_id}|{m_en})\w*\s+{day_s}[,\s]+{yr_s}\b", low)):
        return True
    return False


def _company_tokens(company: str) -> str:
    c = (company or "").lower()
    c = re.sub(r"\([^)]*\)", " ", c)
    c = re.sub(
        r"\b(pt|cv|tbk|persero|inc|ltd|pte|llc|co|corp|indonesia|group|global|teknologi|digital|solutions|services|consulting|service|internasional)\b\.?",
        " ",
        c,
    )
    c = re.sub(r"[^a-z0-9]+", " ", c).strip()
    return c


def match_email_to_jobs(
    sender: str,
    subject: str,
    snippet: str,
    active_jobs: list[TrackedJob],
) -> list[SyncedApplication]:
    """Match an HR email row against active applied/interview jobs by company name or brand token."""
    subj_low = (subject or "").lower()
    # Skip job alert digests / promotional recommendations
    if any(noise in subj_low for noise in ("is hiring for", "you may be a fit", "jobs for you", "recommended jobs", "lowongan baru")):
        return []

    combined = f"{sender} {subject} {snippet}".lower()
    combined_compact = re.sub(r"[^a-z0-9]+", "", combined)
    mapped, label = classify_portal_status(f"{subject} {snippet}")
    # Accept decisive HR outcomes AND explicit HR-viewed notifications from portals
    is_viewed_signal = label in ("Viewed by HR", "Resume downloaded", "Shortlisted by HR")
    if mapped not in ("interview", "offer", "rejected") and not is_viewed_signal:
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
                    stage_label=label if is_viewed_signal else (f"Gmail: {subj_short}" if subj_short else f"Gmail: {label}"),
                    external_id=job.external_id,
                    source="gmail",
                )
            )
    return matches


# ---------------- Per-Platform Verified Scrapers ----------------


def _scrape_linkedin(page: Any) -> tuple[list[SyncedApplication], str]:
    """Sync LinkedIn's /jobs-tracker/ across applied, interview, and archived stages."""
    stages = (
        ("https://www.linkedin.com/jobs-tracker/?stage=interview", "interview", "LinkedIn: Interview", 30),
        ("https://www.linkedin.com/jobs-tracker/?stage=applied", "applied", "Applied", 80),
        ("https://www.linkedin.com/jobs-tracker/?stage=archived", "", "Archived", 40),
    )
    records: list[SyncedApplication] = []
    seen_ids: set[str] = set()

    for stage_url, forced_st, default_lbl, max_items in stages:
        page.goto(stage_url, wait_until="domcontentloaded", timeout=25000)
        page.wait_for_timeout(3000)
        cur = (page.url or "").lower()
        if any(m in cur for m in ("/login", "/checkpoint", "/uas/login")):
            return [], "linkedin: belum login di browser, dilewati"

        # Scroll / click 'Show more' up to 3 times to load recent history
        for _ in range(3):
            try:
                page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                page.wait_for_timeout(700)
                more = page.locator("button", has_text=re.compile(r"show more|load more|tampilkan lebih", re.I)).first
                if more.count() > 0 and more.is_visible():
                    more.click(timeout=2000)
                    page.wait_for_timeout(1500)
            except Exception:
                break

        items = page.evaluate(
            """(limit) => {
                const links = Array.from(document.querySelectorAll('a[href*="/jobs/view/"]'));
                const out = [];
                const seen = new Set();
                for (const a of links) {
                    const href = a.getAttribute('href') || '';
                    const m = href.match(/\\/jobs\\/view\\/(\\d+)/);
                    const jid = m ? m[1] : href.split('?')[0];
                    if (!jid || seen.has(jid)) continue;
                    seen.add(jid);
                    // Collect leaf text segments inside the job link so title, company·location, and applied status split cleanly
                    const segs = [];
                    const walker = document.createTreeWalker(a, NodeFilter.SHOW_TEXT);
                    let node;
                    while ((node = walker.nextNode())) {
                        const s = (node.nodeValue || '').trim().replace(/\\s+/g, ' ');
                        if (s && s !== '(Verified job)' && !segs.includes(s)) segs.push(s);
                    }
                    // Also check card container text for status badges like 'Application viewed', 'Not selected'
                    let card = a;
                    for (let i = 0; i < 5 && card.parentElement; i++) {
                        const pt = (card.parentElement.innerText || '').trim();
                        if (pt.length <= 500) card = card.parentElement; else break;
                    }
                    out.push({ href, jid, segs: segs.slice(0, 8), cardText: (card.innerText || '').trim().slice(0, 400) });
                    if (out.length >= limit) break;
                }
                return out;
            }""",
            max_items,
        )

        for it in items or []:
            jid = str(it.get("jid") or "")
            if not jid or jid in seen_ids:
                continue
            seen_ids.add(jid)
            segs = [str(s).strip() for s in (it.get("segs") or []) if str(s).strip()]
            if not segs:
                continue
            title = re.sub(r"\s*\(Verified job\)\s*$", "", segs[0], flags=re.I).strip()[:140]
            company = ""
            location = ""
            meta_parts: list[str] = []
            for s in segs[1:]:
                s_clean = re.sub(r"\s*\(Verified job\)\s*$", "", s, flags=re.I).strip()
                if not s_clean or s_clean.lower() == title.lower():
                    continue
                if not company and (" · " in s_clean or "·" in s_clean):
                    parts = [p.strip() for p in s_clean.split("·", 1)]
                    company = parts[0][:120]
                    location = parts[1][:120] if len(parts) > 1 else ""
                elif not company and not re.match(r"^(applied|posted|reposted|no longer|not selected|application)", s_clean, re.I):
                    company = s_clean[:120]
                else:
                    meta_parts.append(s_clean)
            if not title or not company or company.lower() == title.lower():
                continue
            card_txt = str(it.get("cardText") or "")
            status_chunk = " · ".join(meta_parts) + " " + card_txt
            mapped, stage_lbl = classify_portal_status(status_chunk)
            if forced_st == "interview":
                mapped = "interview"
                stage_lbl = default_lbl
            elif default_lbl == "Archived" and mapped == "applied":
                # On Archived tab, "No longer accepting" or archived items stay archived/rejected only if explicitly rejected
                if stage_lbl == "Applied":
                    stage_lbl = "Archived"
            clean_url = f"https://www.linkedin.com/jobs/view/{jid}/"
            records.append(
                SyncedApplication(
                    platform="linkedin",
                    title=title,
                    company=company,
                    location=location,
                    url=clean_url,
                    raw_status=" · ".join(meta_parts)[:160],
                    mapped_status=mapped,
                    stage_label=stage_lbl,
                    external_id=jid,
                    source="portal",
                    applied_today=_is_applied_today_text(" ".join(meta_parts)),
                )
            )

    return records, f"linkedin: {len(records)} lamaran dicek"


def _scrape_jobstreet(page: Any) -> tuple[list[SyncedApplication], str]:
    """Sync JobStreet's /id/my-activity/applied-jobs across all pagination pages."""
    base = "https://id.jobstreet.com/id/my-activity/applied-jobs"
    page.goto(base, wait_until="domcontentloaded", timeout=25000)
    page.wait_for_timeout(3500)
    cur = (page.url or "").lower()
    if any(m in cur for m in ("/login", "/oauth/authorize")):
        return [], "jobstreet: belum login di browser, dilewati"

    records: list[SyncedApplication] = []
    seen_fps: set[str] = set()

    for page_num in range(1, 6):
        cards = page.evaluate(
            """() => {
                const els = Array.from(document.querySelectorAll('[data-automation^="job-item-"]'));
                return els.map(el => {
                    const a = el.querySelector('a[href*="/job/"]');
                    return {
                        href: a ? (a.getAttribute('href') || '') : '',
                        lines: (el.innerText || '').split('\\n').map(s => s.trim()).filter(Boolean),
                    };
                });
            }"""
        )
        for c in cards or []:
            lines = [str(l).strip() for l in (c.get("lines") or []) if str(l).strip()]
            title = ""
            company = ""
            location = ""
            extra: list[str] = []
            i = 0
            while i < len(lines):
                low = lines[i].lower()
                if low in ("posisi pekerjaan", "job title") and i + 1 < len(lines):
                    title = lines[i + 1]
                    i += 2
                elif low in ("perusahaan", "company") and i + 1 < len(lines):
                    company = lines[i + 1]
                    i += 2
                elif low in ("lokasi", "location") and i + 1 < len(lines):
                    location = lines[i + 1]
                    i += 2
                else:
                    extra.append(lines[i])
                    i += 1
            if not title or not company:
                continue
            fp = role_company_fingerprint(title, company) or re.sub(r"[^a-z0-9]+", "", f"{title}{company}".lower())[:32]
            if fp in seen_fps:
                continue
            seen_fps.add(fp)
            href = str(c.get("href") or "").strip()
            full_url = urljoin("https://id.jobstreet.com", href) if href else f"{base}?jobauto_sync={fp}"
            status_chunk = " · ".join(extra)
            mapped, stage_lbl = classify_portal_status(status_chunk)
            records.append(
                SyncedApplication(
                    platform="jobstreet",
                    title=title[:140],
                    company=company[:120],
                    location=location[:120],
                    url=full_url,
                    raw_status=status_chunk[:160],
                    mapped_status=mapped,
                    stage_label=stage_lbl,
                    external_id=_extract_id_from_url(full_url) or fp,
                    source="portal",
                    applied_today=_is_applied_today_text(status_chunk),
                )
            )

        # Advance to Next page if available
        try:
            nxt = page.locator("a, button", has_text=re.compile(r"^(Next|Berikutnya)$", re.I)).first
            if nxt.count() > 0 and nxt.is_visible() and page_num < 5:
                nxt.click(timeout=3000)
                page.wait_for_timeout(2500)
            else:
                break
        except Exception:
            break

    return records, f"jobstreet: {len(records)} lamaran dicek"


def _scrape_glints(page: Any) -> tuple[list[SyncedApplication], str]:
    """Sync Glints /id/user/applications across all numbered pagination pages."""
    url = "https://glints.com/id/user/applications?status=All&sortBy=Most+Recent"
    page.goto(url, wait_until="domcontentloaded", timeout=25000)
    page.wait_for_timeout(3500)
    if "/login" in (page.url or "").lower():
        return [], "glints: belum login di browser, dilewati"

    records: list[SyncedApplication] = []
    seen_ids: set[str] = set()

    for page_num in range(1, 8):
        items = page.evaluate(
            """() => {
                return Array.from(document.querySelectorAll('a[href*="/user/applications/"]')).map(a => ({
                    href: a.getAttribute('href') || '',
                    lines: (a.innerText || '').split('\\n').map(s => s.trim()).filter(Boolean),
                }));
            }"""
        )
        for it in items or []:
            lines = [str(l).strip() for l in (it.get("lines") or []) if str(l).strip()]
            if len(lines) < 2:
                continue
            href = str(it.get("href") or "").strip()
            full_url = urljoin("https://glints.com", href)
            ext_id = _extract_id_from_url(full_url) or role_company_fingerprint(lines[0], lines[1])
            if not ext_id or ext_id in seen_ids:
                continue
            seen_ids.add(ext_id)
            title = lines[0][:140]
            company = lines[1][:120]
            date_line = lines[2] if len(lines) > 2 else ""
            status_line = " · ".join(lines[3:]) if len(lines) > 3 else date_line
            mapped, stage_lbl = classify_portal_status(status_line)
            records.append(
                SyncedApplication(
                    platform="glints",
                    title=title,
                    company=company,
                    url=full_url,
                    raw_status=status_line[:160],
                    mapped_status=mapped,
                    stage_label=stage_lbl,
                    external_id=ext_id,
                    source="portal",
                    applied_today=_is_applied_today_text(date_line),
                )
            )

        # Click next page number button (page_num + 1)
        next_str = str(page_num + 1)
        try:
            btn = page.locator("button[class*='Paginate']", has_text=re.compile(rf"^{next_str}$")).first
            if btn.count() > 0 and btn.is_visible():
                btn.click(timeout=3000)
                page.wait_for_timeout(2000)
            else:
                break
        except Exception:
            break

    return records, f"glints: {len(records)} lamaran dicek"


def _scrape_dealls(page: Any) -> tuple[list[SyncedApplication], str]:
    """Sync Dealls /loker/applied (uses ONLY the card status header, avoiding timeline noise)."""
    base = "https://dealls.com/loker/applied"
    page.goto(base, wait_until="domcontentloaded", timeout=25000)
    page.wait_for_timeout(3500)
    cur = (page.url or "").lower()
    if any(m in cur for m in ("/sign-in", "/login")):
        return [], "dealls: belum login di browser, dilewati"

    for _ in range(3):
        try:
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            page.wait_for_timeout(800)
        except Exception:
            break

    body_text = page.evaluate("() => (document.body.innerText || '')")
    records: list[SyncedApplication] = []
    seen_fps: set[str] = set()
    status_markers = (
        "job closed", "rejected", "ditolak", "hired", "offering", "user interview",
        "hr interview", "cv shortlisted", "application review", "application received",
        "in review", "shortlisted", "interview", "talent pool",
    )
    chunks = body_text.split("Lihat Kemajuan Lamaran")
    for raw_chunk in chunks[:-1]:
        lines = [l.strip() for l in raw_chunk.splitlines() if l.strip()]
        # Strip trailing helper prompt lines
        lines = [
            l for l in lines
            if not l.startswith("Butuh pembaruan")
            and not l.startswith("Dealls akan")
            and not l.startswith("💡")
            and l != "Kirim tindak lanjut"
        ]
        # Walk backwards to find the status header line that starts this card
        start_idx = -1
        for i in range(len(lines) - 1, max(-1, len(lines) - 10), -1):
            if lines[i].lower() in status_markers:
                start_idx = i
                break
        if start_idx < 0 or start_idx + 2 >= len(lines):
            continue
        card_lines = lines[start_idx:]
        status_badge = card_lines[0]
        title = card_lines[1][:140]
        company = card_lines[2][:120]
        location = card_lines[3][:120] if len(card_lines) > 3 else ""
        salary = next((l for l in card_lines[3:] if "rp" in l.lower() and "tidak" not in l.lower()), "")
        if len(title) < 3 or len(company) < 2:
            continue
        fp = role_company_fingerprint(title, company) or re.sub(r"[^a-z0-9]+", "", f"{title}{company}".lower())[:32]
        if fp in seen_fps:
            continue
        seen_fps.add(fp)
        mapped, stage_lbl = classify_portal_status(status_badge)
        records.append(
            SyncedApplication(
                platform="dealls",
                title=title,
                company=company,
                location=location,
                salary=salary,
                url=f"{base}?jobauto_sync={fp}",
                raw_status=status_badge[:120],
                mapped_status=mapped,
                stage_label=stage_lbl,
                external_id=fp,
                source="portal",
                applied_today=False,
            )
        )

    return records, f"dealls: {len(records)} lamaran dicek"


def _scrape_kalibrr(page: Any) -> tuple[list[SyncedApplication], str]:
    """Sync Kalibrr's /candidate/applications (ACTIVE and INACTIVE tabs)."""
    base = "https://jobseeker.kalibrr.com/candidate/applications"
    page.goto(base, wait_until="domcontentloaded", timeout=25000)
    page.wait_for_timeout(3500)
    cur = (page.url or "").lower()
    if any(m in cur for m in ("/login", "/sign_in")):
        return [], "kalibrr: belum login di browser, dilewati"

    records: list[SyncedApplication] = []
    seen_fps: set[str] = set()

    for tab_idx, tab_name in enumerate(("ACTIVE", "INACTIVE")):
        if tab_idx > 0:
            try:
                tab = page.locator("button, a, div, span", has_text=re.compile(rf"^{tab_name}$", re.I)).first
                if tab.count() > 0 and tab.is_visible():
                    tab.click(timeout=2500)
                    page.wait_for_timeout(2000)
                else:
                    continue
            except Exception:
                continue

        body_text = page.evaluate("() => (document.body.innerText || '')")
        # Parse structured blocks separated by "MESSAGE\nmore_vert" which appears in every Kalibrr application card
        lines = [l.strip() for l in body_text.splitlines() if l.strip()]
        noise = {"mail", "MESSAGE", "more_vert", "CONTINUE", "info", "(CLOSED)", "Hows your application?"}
        for idx, line in enumerate(lines):
            if line != "MESSAGE":
                continue
            # Look backwards for title (skipping 'mail' and '(CLOSED)')
            title = ""
            for b in range(idx - 1, max(-1, idx - 5), -1):
                if lines[b] not in noise and len(lines[b]) >= 3:
                    title = lines[b]
                    break
            # Look forwards after 'more_vert' for company, status, category, applied date
            fwd = [l for l in lines[idx + 1 : idx + 8] if l not in noise]
            if not title or len(fwd) < 2:
                continue
            company = fwd[0][:120]
            status_line = fwd[1]
            age_line = next((l for l in fwd if l.lower().startswith("applied ")), "")
            fp = role_company_fingerprint(title, company) or re.sub(r"[^a-z0-9]+", "", f"{title}{company}".lower())[:32]
            if fp in seen_fps:
                continue
            seen_fps.add(fp)
            mapped, stage_lbl = classify_portal_status(status_line)
            records.append(
                SyncedApplication(
                    platform="kalibrr",
                    title=title[:140],
                    company=company,
                    url=f"{base}?jobauto_sync={fp}",
                    raw_status=status_line[:120],
                    mapped_status=mapped,
                    stage_label=stage_lbl,
                    external_id=fp,
                    source="portal",
                    applied_today=_is_applied_today_text(age_line),
                )
            )

    return records, f"kalibrr: {len(records)} lamaran dicek"


def _scrape_indeed(page: Any) -> tuple[list[SyncedApplication], str]:
    """Sync Indeed's myjobs.indeed.com/applied (parses status-first card layout cleanly)."""
    base = "https://myjobs.indeed.com/applied"
    page.goto(base, wait_until="domcontentloaded", timeout=25000)
    page.wait_for_timeout(3500)
    cur = (page.url or "").lower()
    if any(m in cur for m in ("secure.indeed.com/auth", "/account/login")):
        return [], "indeed: belum login di browser, dilewati"

    for _ in range(2):
        try:
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            page.wait_for_timeout(800)
        except Exception:
            break

    items = page.evaluate(
        """() => {
            const links = Array.from(document.querySelectorAll('a[href*="viewjob"]'));
            const out = [];
            const seen = new Set();
            for (const a of links) {
                const href = a.getAttribute('href') || '';
                if (!href || seen.has(href)) continue;
                seen.add(href);
                const li = a.closest('li, article') || a.parentElement?.parentElement?.parentElement;
                const rawTitle = (a.innerText || '').replace(/job description opens in a new window/ig, '').trim();
                const lines = li ? (li.innerText || '').split('\\n').map(s => s.trim()).filter(s => s && !/job description opens in a new window/i.test(s) && s !== 'Update status') : [];
                out.push({ href, title: rawTitle, lines: lines.slice(0, 10) });
            }
            return out;
        }"""
    )

    records: list[SyncedApplication] = []
    seen_ids: set[str] = set()
    for it in items or []:
        href = str(it.get("href") or "").strip()
        title = " ".join(str(it.get("title") or "").split()).strip()[:140]
        lines = [str(l).strip() for l in (it.get("lines") or []) if str(l).strip()]
        if not title or not lines:
            continue
        ext_id = _extract_id_from_url(href) or re.sub(r"[^a-z0-9]+", "", title.lower())[:24]
        if ext_id in seen_ids:
            continue
        seen_ids.add(ext_id)

        # Find title index inside lines: lines before title are status badges; lines after are company, location, date
        t_idx = next((i for i, l in enumerate(lines) if title.lower() in l.lower()), -1)
        status_pre = " · ".join(lines[:t_idx]) if t_idx > 0 else ""
        after = lines[t_idx + 1 :] if t_idx >= 0 else lines[1:]
        company = after[0][:120] if after else "Unknown"
        location = after[1][:120] if len(after) > 1 and not after[1].lower().startswith("applied on") else ""
        status_post = " · ".join(l for l in after if re.search(r"applied on|not selected|interview|closed|expired|viewed", l, re.I))
        status_chunk = f"{status_pre} · {status_post}".strip(" ·")
        mapped, stage_lbl = classify_portal_status(status_chunk)
        records.append(
            SyncedApplication(
                platform="indeed",
                title=title,
                company=company,
                location=location,
                url=href,
                raw_status=status_chunk[:160],
                mapped_status=mapped,
                stage_label=stage_lbl,
                external_id=ext_id,
                source="portal",
                applied_today=_is_applied_today_text(status_post),
            )
        )

    return records, f"indeed: {len(records)} lamaran dicek"


_PORTAL_SCRAPERS = {
    "linkedin": _scrape_linkedin,
    "jobstreet": _scrape_jobstreet,
    "glints": _scrape_glints,
    "dealls": _scrape_dealls,
    "kalibrr": _scrape_kalibrr,
    "indeed": _scrape_indeed,
}


def scrape_portal_applications(page: Any, platform: str) -> tuple[list[SyncedApplication], str]:
    """Visit a portal's real 'My Applications' page using its verified extractor."""
    fn = _PORTAL_SCRAPERS.get(platform.lower())
    if not fn:
        return [], f"{platform}: sync belum didukung"
    return fn(page)


def scrape_gmail_hr_updates(page: Any, active_jobs: list[TrackedJob]) -> tuple[list[SyncedApplication], str]:
    """Scan authenticated Gmail for real HR replies & portal viewed/interview/rejection emails (excluding job alerts)."""
    if not active_jobs:
        return [], "gmail: belum ada lamaran aktif untuk dicocokkan"

    search_url = (
        "https://mail.google.com/mail/u/0/#search/"
        "-from:jobalerts-noreply@linkedin.com+-subject:%22is+hiring+for%22+-subject:%22You+may+be+a+fit%22+"
        "(interview+OR+wawancara+OR+assessment+OR+psikotes+OR+%22technical+test%22+OR+%22offer+letter%22+"
        "OR+%22job+offer%22+OR+%22not+selected%22+OR+%22unlikely+to+progress%22+OR+unfortunately+"
        "OR+%22telah+melihat+lamaranmu%22+OR+%22application+was+viewed%22+OR+%22resume+was+downloaded%22+"
        "OR+undangan)+newer_than:60d"
    )
    page.goto(search_url, wait_until="domcontentloaded", timeout=25000)
    page.wait_for_timeout(4200)

    cur_url = (page.url or "").lower()
    if "accounts.google.com" in cur_url or "mail.google.com" not in cur_url:
        return [], "gmail: belum login di browser, dilewati"

    rows: list[dict[str, str]] = page.evaluate(
        """() => {
            const trs = Array.from(document.querySelectorAll('tr.zA'));
            return trs.slice(0, 50).map(tr => {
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
