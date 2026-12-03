"""Automated application status sync from 6 job portals & Gmail via authenticated Chrome/Brave CDP.

Each portal uses a dedicated extractor verified against its live DOM structure, pagination, and tabs.
"""
from __future__ import annotations

import datetime
import re
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import quote_plus, urljoin

from .scoring import extract_salary, extract_work_mode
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
    applied_date_iso: str = ""  # Exact YYYY-MM-DD parsed from portal card, when available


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
    r"\bfor\s+offer\b",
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
    # Rounds named by web/sync-engine.js interviewRound (shown as the round chip on interview cards)
    r"\bpsycho(?:logical|metric)\w*\b",
    r"\btake[\s-]?home\b",
    r"\bcase\s+study\b|\bstudi\s+kasus\b",
    r"\bmcu\b|\bmedical\s+check",
    r"\bphone\s+screen\w*\b|\brecruiter\s+(?:call|screen\w*)\b|\bscreening\s+call\b",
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
    r"\bno\s+longer\s+considering\b",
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


_MONTH_MAP: dict[str, int] = {
    "jan": 1, "january": 1, "januari": 1,
    "feb": 2, "february": 2, "februari": 2,
    "mar": 3, "march": 3, "maret": 3,
    "apr": 4, "april": 4,
    "may": 5, "mei": 5,
    "jun": 6, "june": 6, "juni": 6,
    "jul": 7, "july": 7, "juli": 7,
    "aug": 8, "august": 8, "agu": 8, "agustus": 8, "agt": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "okt": 10, "oktober": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12, "des": 12, "desember": 12,
}


def _parse_single_date_clause(low: str, ref: datetime.date) -> str:
    """Parse a single normalized lowercase text chunk into YYYY-MM-DD (preferring explicit dates)."""
    if not low:
        return ""

    # 1. Explicit ISO YYYY-MM-DD
    m_iso = re.search(r"\b(202[0-9]|203[0-5])-(\d{2})-(\d{2})\b", low)
    if m_iso:
        try:
            return datetime.date(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))).isoformat()
        except ValueError:
            pass

    # 2. Absolute date: "1 Des 2026", "13 Okt 2026", "22 October 2025"
    m_dmy = re.search(r"\b(\d{1,2})\s+([a-z]+)\s+(\d{4})\b", low)
    if m_dmy:
        day, mon_s, yr = int(m_dmy.group(1)), m_dmy.group(2), int(m_dmy.group(3))
        mon = _MONTH_MAP.get(mon_s)
        if mon and 1 <= day <= 31 and 2020 <= yr <= 2035:
            try:
                return datetime.date(yr, mon, day).isoformat()
            except ValueError:
                pass

    # 3. Absolute date: "Desember 1 2026", "November 25 2026", "Sep 27, 2026"
    m_mdy = re.search(r"\b([a-z]+)\s+(\d{1,2}),?\s+(\d{4})\b", low)
    if m_mdy:
        mon_s, day, yr = m_mdy.group(1), int(m_mdy.group(2)), int(m_mdy.group(3))
        mon = _MONTH_MAP.get(mon_s)
        if mon and 1 <= day <= 31 and 2020 <= yr <= 2035:
            try:
                return datetime.date(yr, mon, day).isoformat()
            except ValueError:
                pass

    # 4. Numeric DD/MM/YYYY or DD-MM-YYYY
    m_num = re.search(r"\b(\d{1,2})[/-](\d{1,2})[/-](202[0-9]|203[0-5])\b", low)
    if m_num:
        d1, d2, yr = int(m_num.group(1)), int(m_num.group(2)), int(m_num.group(3))
        day, mon = (d1, d2) if 1 <= d2 <= 12 else (d2, d1)
        if 1 <= mon <= 12 and 1 <= day <= 31:
            try:
                return datetime.date(yr, mon, day).isoformat()
            except ValueError:
                pass

    # 5. Month + Day without year (Indeed: "Applied on Indeed on Sep 27", LinkedIn Inbox: "Nov 27", "Jun 14")
    m_md = re.search(r"\b(?:on|pada)\s+([a-z]+)\s+(\d{1,2})\b", low) or re.match(r"^([a-z]+)\s+(\d{1,2})$", low)
    if m_md:
        mon_s, day = m_md.group(1), int(m_md.group(2))
        mon = _MONTH_MAP.get(mon_s)
        if mon and 1 <= day <= 31:
            yr = ref.year
            try:
                dt = datetime.date(yr, mon, day)
                if dt > ref + datetime.timedelta(days=2):
                    dt = datetime.date(yr - 1, mon, day)
                return dt.isoformat()
            except ValueError:
                pass

    # 6. Relative days/weeks/months/years: "applied 28 days ago", "Applied 3d ago", "Applied 2w ago", "1mo ago"
    m_rel = re.search(
        r"(?:applied\s+|dilamar\s+|dikirim\s+)?(?:about\s+|over\s+|almost\s+|sekitar\s+)?(\d+|a|an|se)\s*(d|day|days|hari|w|wk|wks|week|weeks|minggu|mo|mos|month|months|bulan|y|yr|yrs|year|years|tahun)\s*(?:ago|lalu)\b",
        low,
    )
    if m_rel:
        n_raw, unit = m_rel.group(1), m_rel.group(2)
        n = 1 if n_raw in ("a", "an", "se") else int(n_raw)
        if unit.startswith(("d", "hari")):
            delta_days = n
        elif unit.startswith(("w", "minggu")):
            delta_days = n * 7
        elif unit.startswith(("mo", "bulan")):
            delta_days = n * 30
        else:
            delta_days = n * 365
        return (ref - datetime.timedelta(days=delta_days)).isoformat()

    # 7. Yesterday / kemarin
    if re.search(r"\b(yesterday|kemarin)\b", low):
        return (ref - datetime.timedelta(days=1)).isoformat()

    # 8. Explicit "today / just now / X minutes or hours ago" (require ago|lalu for numeric m/h to avoid matching "10m" or "24h")
    if re.search(
        r"\b(today|just now|hari ini|baru saja|\d+\s*(?:m|min|mins|minute|minutes|h|hr|hrs|hour|hours|jam|menit)\s+(?:ago|lalu)|(?:a|an)\s+(?:minute|hour)\s+ago)\b",
        low,
    ):
        return ref.isoformat()

    # 9. Standalone time-of-day only like "2:30 PM" or "14:20" (today in LinkedIn Messaging)
    if re.match(r"^\d{1,2}:\d{2}(?:\s*(?:am|pm))?$", low):
        return ref.isoformat()

    return ""


def parse_applied_date_iso(text: str, *, today: datetime.date | None = None) -> str:
    """Parse real applied date (ID/EN absolute or relative) into 'YYYY-MM-DD' ISO format."""
    if not text:
        return ""
    ref = today or datetime.date.today()
    low = " ".join(text.lower().split())

    # First, if the card contains an explicit "applied / dilamar / dikirim" clause, parse THAT clause
    # so unrelated timestamps like "Viewed 2h ago" or "HR active 5m ago" cannot override the real apply date.
    m_app_clause = re.search(
        r"\b(?:applied(?:\s+on(?:\s+\w+)?)?|dilamar(?:\s+pada)?|dikirim(?:\s+pada)?|melamar(?:\s+pada)?)\s+([^·|\n]{3,65})",
        low,
    )
    if m_app_clause:
        iso = _parse_single_date_clause(m_app_clause.group(0), ref)
        if iso:
            return iso

    return _parse_single_date_clause(low, ref)


def _is_applied_today_text(text: str) -> bool:
    iso = parse_applied_date_iso(text)
    return bool(iso and iso == datetime.date.today().isoformat())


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


_GENERIC_BRAND_WORDS = {
    "central", "prima", "karya", "mitra", "bank", "surya", "jaya", "putra", "indo", "asia",
    "pacific", "nusantara", "media", "utama", "abadi", "sukses", "makmur", "sari", "mulia",
    "sentosa", "perkasa", "sejahtera", "bintang", "mandiri", "sistem", "sarana", "cipta",
    "graha", "buana", "citra", "duta", "mega", "multi", "panca", "tri", "eka", "dwi",
    "recruitment", "talent", "career", "careers", "human", "resource", "resources", "people",
    "indonesia", "international", "holding", "capital", "venture", "ventures", "studio", "labs", "tech",
    "software", "system", "systems", "data", "cloud", "network", "web", "mobile", "engineering",
    "engineer", "developer", "finance", "management", "commerce", "retail", "logistics", "energy",
    "health", "platform", "project", "program", "agency", "design", "creative", "partner", "partners",
    "academy", "institute", "university", "school", "digital", "solutions", "services", "consulting",
    "technology", "technologies", "information", "business", "enterprise", "consulting", "staffing",
}

_TITLE_STOPWORDS = {
    "and", "the", "for", "with", "of", "in", "at", "to", "a", "an", "or", "by", "on", "via",
    "pt", "tbk", "full", "time", "part", "remote", "hybrid", "onsite", "contract", "based",
    "junior", "senior", "middle", "mid", "staff", "lead", "level", "entry", "specialist",
}


def _title_overlap_score(title: str, email_text: str) -> int:
    tokens = [w for w in re.findall(r"[a-z0-9]+", (title or "").lower()) if len(w) >= 3 and w not in _TITLE_STOPWORDS]
    if not tokens:
        return 0
    hits = 0
    for tok in set(tokens):
        if re.search(r"\b" + re.escape(tok) + r"\b", email_text):
            hits += 1
    return hits


def match_email_to_jobs(
    sender: str,
    subject: str,
    snippet: str,
    active_jobs: list[TrackedJob],
) -> list[SyncedApplication]:
    """Match an HR email row against active applied/interview jobs with strict company + role matching."""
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

    email_is_intern = bool(re.search(r"\b(magang|intern|internship|kampus\s+merdeka)\b", f"{subject} {snippet}", re.I))

    raw_hits_by_company: dict[str, list[TrackedJob]] = {}
    for job in active_jobs:
        if job.status not in ("applied", "interview", "shortlisted"):
            continue
        comp_core = _company_tokens(job.company)
        # Preserve 1-char leading tokens (e.g. "m" in "M+ Software") so they never collapse into a generic word!
        all_words = [w for w in comp_core.split() if w]
        sig_words = [w for w in all_words if len(w) >= 2]
        if not sig_words or len(comp_core) < 4:
            continue
        comp_compact = re.sub(r"[^a-z0-9]+", "", comp_core)
        if len(all_words) == 1:
            # Single-word company name must be a distinctive brand (not generic like "software", "central", "bank")
            only_w = all_words[0]
            is_hit = (
                len(only_w) >= 5
                and only_w not in _GENERIC_BRAND_WORDS
                and bool(re.search(r"\b" + re.escape(only_w) + r"\b", combined))
            )
        else:
            # Multi-word company (including "M+ Software" -> "m software"): require full normalized phrase or compact brand
            is_hit = bool(
                re.search(r"\b" + re.escape(comp_core) + r"\b", combined)
                or (len(comp_compact) >= 6 and comp_compact in combined_compact)
            )
        if not is_hit:
            continue

        # If the email is explicitly for an Internship / Program Magang, do NOT promote non-intern full-time roles
        if email_is_intern and not re.search(r"\b(magang|intern|internship|trainee|graduate|bootcamp|pioneer)\b", job.title or "", re.I):
            continue

        raw_hits_by_company.setdefault(comp_core, []).append(job)

    matches: list[SyncedApplication] = []
    subj_short = " ".join(subject.split()).strip()[:46]
    email_role_text = f"{subject} {snippet}".lower()

    for _comp_key, cand_jobs in raw_hits_by_company.items():
        if len(cand_jobs) > 1:
            scored = [(_title_overlap_score(j.title, email_role_text), j) for j in cand_jobs]
            best_ov = max(s for s, _ in scored)
            if best_ov > 0:
                chosen = [j for s, j in scored if s == best_ov]
            else:
                # Generic email for a company with multiple applications: only match the most recently applied active job
                cand_sorted = sorted(
                    cand_jobs,
                    key=lambda j: (j.applied_at or j.discovered_at or "", j.id),
                    reverse=True,
                )
                chosen = [cand_sorted[0]]
        else:
            chosen = cand_jobs

        for job in chosen:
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


def _is_stopped(stop_event: Any) -> bool:
    return bool(stop_event is not None and callable(getattr(stop_event, "is_set", None)) and stop_event.is_set())


def _report_progress(progress_cb: Callable[[str], None] | None, detail: str) -> None:
    if progress_cb:
        try:
            progress_cb(detail)
        except Exception:
            pass


def _wait_for_dom_change(
    page: Any,
    snapshot_fn: Callable[[], Any],
    prev_sig: Any,
    *,
    timeout_ms: int = 12000,
    poll_ms: int = 350,
    require_nonempty: bool = True,
) -> bool:
    """Wait until snapshot_fn() differs from prev_sig AND is non-empty (ignores SPA loading skeletons)."""
    elapsed = 0
    while elapsed < timeout_ms:
        page.wait_for_timeout(poll_ms)
        elapsed += poll_ms
        try:
            cur_sig = snapshot_fn()
            if require_nonempty and isinstance(cur_sig, (tuple, list)) and cur_sig:
                first_val = cur_sig[0]
                if isinstance(first_val, (int, float)) and first_val <= 0:
                    continue
            if cur_sig != prev_sig:
                # Settle briefly after new cards appear so all card text & pagination controls finish hydrating
                page.wait_for_timeout(380)
                return True
        except Exception:
            pass
    return False


def _wait_for_ready(page: Any, selector: str, *, timeout_ms: int = 3200, settle_ms: int = 350) -> None:
    """Wait dynamically for a portal's primary card selector instead of sleeping a blind 3.2s."""
    try:
        page.wait_for_selector(selector, timeout=timeout_ms)
        if settle_ms > 0:
            page.wait_for_timeout(settle_ms)
    except Exception:
        page.wait_for_timeout(min(900, timeout_ms))


def _page_all_known_unchanged(
    page_recs: list[SyncedApplication],
    known_state: dict[str, tuple[str, str]] | None,
) -> bool:
    """Return True iff every record on a page already exists in DB with the same status & stage."""
    if not known_state or not page_recs:
        return False
    generic_stages = {"", "applied", "lamaran terkirim", "archived", "synced"}
    for rec in page_recs:
        fp = role_company_fingerprint(rec.title, rec.company)
        hit = (known_state.get(rec.external_id) if rec.external_id else None) or (known_state.get(fp) if fp else None)
        if not hit:
            return False
        known_st, known_stage = hit
        if known_st in ("archived", "offer", "rejected"):
            continue
        # A job already promoted to 'interview' (e.g. via Gmail) still appears as 'Applied' on portal Applied tabs
        if known_st == "interview" and rec.mapped_status == "applied":
            continue
        if rec.mapped_status != known_st:
            return False
        st_lbl = (rec.stage_label or "").strip().lower()
        if st_lbl not in generic_stages and st_lbl != (known_stage or "").strip().lower():
            return False
    return True


_DISABLED_CLASS_RE = re.compile(
    r"(?:^|\s)(?:disabled|is-disabled|artdeco-button--disabled|btn-disabled|pagination-disabled)(?:\s|$)",
    re.I,
)


def _is_locator_clickable(loc: Any) -> bool:
    """Return True if locator is visible, enabled, and not disabled (safe with Tailwind `disabled:*` classes)."""
    try:
        if loc.count() <= 0 or not loc.is_visible():
            return False
        if not loc.is_enabled():
            return False
        aria_dis = (loc.get_attribute("aria-disabled") or "").strip().lower()
        if aria_dis == "true":
            return False
        cls = (loc.get_attribute("class") or "").strip()
        if cls and _DISABLED_CLASS_RE.search(cls):
            return False
        return True
    except Exception:
        return False


def _click_locator_reliable(cand: Any) -> bool:
    """Click a locator reliably even in minimized background Chrome (falls back to DOM el.click())."""
    try:
        cand.scroll_into_view_if_needed(timeout=2000)
    except Exception:
        pass
    try:
        cand.click(timeout=3500)
        return True
    except Exception:
        try:
            cand.evaluate("el => el.click()")
            return True
        except Exception:
            return False


def _click_first_clickable(page: Any, selectors: tuple[str, ...], *, prefer_last: bool = False) -> bool:
    """Click a visible, enabled element matching any selector in order."""
    for sel in selectors:
        try:
            loc = page.locator(sel)
            cnt = min(loc.count(), 8)
            if cnt <= 0:
                continue
            indices = range(cnt - 1, -1, -1) if prefer_last else range(cnt)
            for idx in indices:
                cand = loc.nth(idx)
                if _is_locator_clickable(cand) and _click_locator_reliable(cand):
                    return True
        except Exception:
            continue
    return False


def _scroll_all_containers_to_bottom(page: Any) -> None:
    """Scroll window and any scrollable list containers to trigger lazy-loaded cards."""
    try:
        page.evaluate(
            """() => {
                window.scrollTo(0, document.body.scrollHeight);
                const containers = document.querySelectorAll(
                    'main, [role="main"], .scaffold-layout__list, [class*="jobs-tracker"], [class*="applications"]'
                );
                for (const el of containers) {
                    if (el && el.scrollHeight > el.clientHeight + 40) {
                        el.scrollTop = el.scrollHeight;
                    }
                }
            }"""
        )
    except Exception:
        pass


def _extract_linkedin_cards_on_page(page: Any) -> list[dict[str, Any]]:
    return (
        page.evaluate(
            """() => {
                const links = Array.from(document.querySelectorAll('a[href*="/jobs/view/"]'));
                const out = [];
                const seen = new Set();
                for (const a of links) {
                    const href = a.getAttribute('href') || '';
                    const m = href.match(/\\/jobs\\/view\\/(\\d+)/);
                    const jid = m ? m[1] : href.split('?')[0];
                    if (!jid || seen.has(jid)) continue;
                    seen.add(jid);
                    const segs = [];
                    const walker = document.createTreeWalker(a, NodeFilter.SHOW_TEXT);
                    let node;
                    while ((node = walker.nextNode())) {
                        const s = (node.nodeValue || '').trim().replace(/\\s+/g, ' ');
                        if (s && s !== '(Verified job)' && !segs.includes(s)) segs.push(s);
                    }
                    let card = a;
                    for (let i = 0; i < 5 && card.parentElement; i++) {
                        const pt = (card.parentElement.innerText || '').trim();
                        if (pt.length <= 550) card = card.parentElement; else break;
                    }
                    out.push({ href, jid, segs: segs.slice(0, 8), cardText: (card.innerText || '').trim().slice(0, 450) });
                }
                return out;
            }"""
        )
        or []
    )


def _parse_linkedin_items(
    items: list[dict[str, Any]],
    *,
    seen_ids: set[str],
    forced_st: str,
    default_lbl: str,
) -> list[SyncedApplication]:
    added: list[SyncedApplication] = []
    for it in items:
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
            elif not company and not re.match(r"^(applied|posted|reposted|no longer|not selected|application|resume)", s_clean, re.I):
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
        elif default_lbl == "Archived" and mapped == "applied" and not re.search(
            r"viewed|downloaded|chat|review|shortlist", stage_lbl or "", re.I
        ):
            mapped = "archived"
            stage_lbl = "Archived"
        clean_url = f"https://www.linkedin.com/jobs/view/{jid}/"
        applied_meta = " ".join(meta_parts) + " " + card_txt
        app_iso = parse_applied_date_iso(applied_meta)
        added.append(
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
                applied_today=bool(app_iso == datetime.date.today().isoformat()),
                applied_date_iso=app_iso,
            )
        )
    return added


def _advance_linkedin_page(page: Any, next_page_num: int, prev_sig: tuple[Any, ...]) -> bool:
    """Advance LinkedIn /jobs-tracker/ or /my-items/ via Next pagination, numbered page, or Load More."""
    # Prefer pagination Next button (prefer_last=True avoids header/carousel Next buttons above the job list)
    clicked = _click_first_clickable(
        page,
        (
            "button.artdeco-pagination__button--next",
            "li.artdeco-pagination__indicator--number.active + li button",
            "button[aria-label*='View next page' i]",
            "button[aria-label*='Next' i]",
            "a[aria-label*='Next' i]",
            "button[aria-label*='Berikutnya' i]",
            "button:has-text('Next')",
            "a:has-text('Next')",
            "button:has-text('Berikutnya')",
            "a:has-text('Berikutnya')",
        ),
        prefer_last=True,
    )
    if not clicked:
        try:
            num_btn = page.locator(
                "nav[aria-label*='pagination' i] button, ul.artdeco-pagination__pages button, [class*='pagination'] button",
                has_text=re.compile(rf"^{next_page_num}$"),
            ).first
            if _is_locator_clickable(num_btn):
                clicked = _click_locator_reliable(num_btn)
        except Exception:
            clicked = False
    if not clicked:
        clicked = _click_first_clickable(
            page,
            (
                "main button:has-text('Show more results')",
                "main button:has-text('Show more')",
                "main button:has-text('Load more')",
                "main button:has-text('Lihat lainnya')",
                "main button:has-text('Muat lebih banyak')",
            ),
            prefer_last=True,
        )

    if not clicked:
        return False

    def _sig() -> tuple[Any, ...]:
        ids = [str(it.get("jid") or "") for it in _extract_linkedin_cards_on_page(page)]
        return (len(ids), ids[0] if ids else "", ids[-1] if ids else "")

    return _wait_for_dom_change(page, _sig, prev_sig, timeout_ms=12000, poll_ms=350)


def _scrape_linkedin(
    page: Any,
    *,
    progress_cb: Callable[[str], None] | None = None,
    stop_event: Any = None,
    known_state: dict[str, tuple[str, str]] | None = None,
    full_history: bool = False,
) -> tuple[list[SyncedApplication], str]:
    """Sync LinkedIn applications from /jobs-tracker/ (incremental early-stop in quick mode, full pages in full_history)."""
    _report_progress(progress_cb, "Opening LinkedIn Jobs Tracker...")
    page.goto("https://www.linkedin.com/jobs-tracker/", wait_until="domcontentloaded", timeout=25000)
    _wait_for_ready(page, 'a[href*="/jobs/view/"], label', timeout_ms=3200, settle_ms=400)
    cur = (page.url or "").lower()
    if any(m in cur for m in ("/login", "/checkpoint", "/uas/login")):
        return [], "linkedin: belum login di browser, dilewati"

    stages = (
        ("Interview", r"^(Interview|Wawancara)\b", "interview", "LinkedIn: Interview", 20),
        ("Applied", r"^(Applied|Dilamar)\b", "applied", "Applied", 100),
        ("Archived", r"^(Archived|Diarsipkan)\b", "", "Archived", 50),
    )
    records: list[SyncedApplication] = []
    seen_ids: set[str] = set()
    tab_stats: list[str] = []

    for tab_label, tab_regex, forced_st, default_lbl, max_pages in stages:
        if _is_stopped(stop_event):
            break
        # Click the stage pill: prefer <label> (verified LinkedIn /jobs-tracker/ DOM), fallback to main tabs
        try:
            pill = page.locator("label", has_text=re.compile(tab_regex, re.I)).first
            if pill.count() == 0 or not pill.is_visible():
                pill = page.locator("main button, main a, [role='tab']", has_text=re.compile(tab_regex, re.I)).first
            if pill.count() == 0 or not pill.is_visible():
                continue
            pill_txt = (pill.inner_text() or "").strip()
            if re.search(r"[·•\s]0$", pill_txt):
                continue
            if not _click_locator_reliable(pill):
                continue
            _wait_for_ready(page, 'a[href*="/jobs/view/"]', timeout_ms=4500, settle_ms=350)
        except Exception:
            continue

        stagnant_pages = 0
        unchanged_pages = 0
        stopped_quick = False
        pages_visited = 0
        tab_before = len(records)
        allow_quick_stop = bool((not full_history) and known_state and tab_label != "Interview")
        eff_max_pages = 1 if (allow_quick_stop and tab_label == "Archived") else max_pages
        for p_idx in range(eff_max_pages):
            if _is_stopped(stop_event):
                break
            pages_visited = p_idx + 1
            _scroll_all_containers_to_bottom(page)
            page.wait_for_timeout(350)

            items = _extract_linkedin_cards_on_page(page)
            page_ids = [str(it.get("jid") or "") for it in items]
            page_sig = (len(page_ids), page_ids[0] if page_ids else "", page_ids[-1] if page_ids else "")

            added = _parse_linkedin_items(items, seen_ids=seen_ids, forced_st=forced_st, default_lbl=default_lbl)
            records.extend(added)
            _report_progress(progress_cb, f"{tab_label} p.{pages_visited} · {len(records)} found")

            if allow_quick_stop and _page_all_known_unchanged(added, known_state):
                unchanged_pages += 1
                if unchanged_pages >= 2:
                    stopped_quick = True
                    break
            else:
                unchanged_pages = 0

            if not added and p_idx > 0:
                stagnant_pages += 1
                if stagnant_pages >= 2:
                    break
            else:
                stagnant_pages = 0

            if p_idx + 1 < eff_max_pages:
                if not _advance_linkedin_page(page, p_idx + 2, page_sig):
                    break

        tab_added = len(records) - tab_before
        if pages_visited:
            q_tag = " quick" if (stopped_quick or (allow_quick_stop and tab_label == "Archived")) else ""
            tab_stats.append(f"{tab_label}:{tab_added}/{pages_visited}p{q_tag}")

    # Fallback: if /jobs-tracker/ yielded 0 (e.g. account still on classic /my-items/ UI), try classic Applied Jobs
    if not records and not _is_stopped(stop_event):
        try:
            _report_progress(progress_cb, "Trying classic LinkedIn Applied Jobs...")
            page.goto("https://www.linkedin.com/my-items/saved-jobs/?cardType=APPLIED", wait_until="domcontentloaded", timeout=25000)
            _wait_for_ready(page, "li.reusable-search__result-container, .entity-result, [data-chameleon-result-urn]", timeout_ms=7000)
            stagnant_pages = 0
            for p_idx in range(100):
                if _is_stopped(stop_event):
                    break
                _scroll_all_containers_to_bottom(page)
                page.wait_for_timeout(700)
                items = _extract_linkedin_cards_on_page(page)
                page_ids = [str(it.get("jid") or "") for it in items]
                page_sig = (len(page_ids), page_ids[0] if page_ids else "", page_ids[-1] if page_ids else "")
                added = _parse_linkedin_items(items, seen_ids=seen_ids, forced_st="applied", default_lbl="Applied")
                records.extend(added)
                _report_progress(progress_cb, f"Applied p.{p_idx + 1} · {len(records)} found")
                if not added and p_idx > 0:
                    stagnant_pages += 1
                    if stagnant_pages >= 2:
                        break
                else:
                    stagnant_pages = 0
                if not _advance_linkedin_page(page, p_idx + 2, page_sig):
                    break
        except Exception:
            pass

    detail_suffix = f" ({', '.join(tab_stats)})" if tab_stats else ""
    return records, f"linkedin: {len(records)} lamaran dicek{detail_suffix}"


def _scrape_jobstreet(
    page: Any,
    *,
    progress_cb: Callable[[str], None] | None = None,
    stop_event: Any = None,
    known_state: dict[str, tuple[str, str]] | None = None,
    full_history: bool = False,
) -> tuple[list[SyncedApplication], str]:
    """Sync JobStreet's /id/my-activity/applied-jobs (incremental early-stop in quick mode)."""
    _report_progress(progress_cb, "Opening JobStreet Applied Jobs...")
    base = "https://id.jobstreet.com/id/my-activity/applied-jobs"
    page.goto(base, wait_until="domcontentloaded", timeout=25000)
    _wait_for_ready(page, '[data-automation^="job-item-"]', timeout_ms=3200, settle_ms=350)
    cur = (page.url or "").lower()
    if any(m in cur for m in ("/login", "/oauth/authorize")):
        return [], "jobstreet: belum login di browser, dilewati"

    records: list[SyncedApplication] = []
    seen_fps: set[str] = set()
    stagnant_pages = 0
    unchanged_pages = 0

    def _read_cards() -> list[dict[str, Any]]:
        return (
            page.evaluate(
                """() => {
                    // Build lookup from JobStreet Apollo cache (contains exact public numeric Job IDs!)
                    const apolloMap = new Map();
                    try {
                        const c = window.__APOLLO_CLIENT__ && window.__APOLLO_CLIENT__.cache && window.__APOLLO_CLIENT__.cache.extract();
                        if (c && typeof c === 'object') {
                            for (const [k, v] of Object.entries(c)) {
                                if (!k.startsWith('Job:') || !v || !v.id || !v.title) continue;
                                const advRef = v.advertiser && v.advertiser.__ref;
                                const adv = advRef ? c[advRef] : v.advertiser;
                                let comp = '';
                                if (adv && typeof adv === 'object') {
                                    const nk = Object.keys(adv).find(x => x === 'name' || x.startsWith('name(') || x === 'description');
                                    if (nk) comp = String(adv[nk] || '').trim();
                                }
                                const tLow = String(v.title || '').trim().toLowerCase();
                                const cLow = comp.toLowerCase();
                                if (tLow && cLow) apolloMap.set(tLow + '||' + cLow, String(v.id));
                                if (tLow && !apolloMap.has(tLow)) apolloMap.set(tLow, String(v.id));
                            }
                        }
                    } catch (_e) {}
                    const els = Array.from(document.querySelectorAll('[data-automation^="job-item-"]'));
                    return els.map(el => {
                        const a = el.querySelector('a[href*="/job/"]');
                        const lines = (el.innerText || '').split('\\n').map(s => s.trim()).filter(Boolean);
                        let href = a ? (a.getAttribute('href') || '') : '';
                        let jobId = '';
                        if (!href && apolloMap.size > 0) {
                            let t = '', comp = '';
                            for (let i = 0; i < lines.length; i++) {
                                const low = lines[i].toLowerCase();
                                if ((low === 'posisi pekerjaan' || low === 'job title') && i + 1 < lines.length) t = lines[i + 1].trim().toLowerCase();
                                else if ((low === 'perusahaan' || low === 'company') && i + 1 < lines.length) comp = lines[i + 1].trim().toLowerCase();
                            }
                            jobId = (t && comp && apolloMap.get(t + '||' + comp)) || (t && apolloMap.get(t)) || '';
                            if (jobId) href = '/id/job/' + jobId;
                        }
                        return { href, jobId, lines };
                    });
                }"""
            )
            or []
        )

    for page_num in range(1, 101):
        if _is_stopped(stop_event):
            break
        _scroll_all_containers_to_bottom(page)
        page.wait_for_timeout(600)
        before_js = len(records)
        cards = _read_cards()
        page_sig = (
            len(cards),
            "|".join(cards[0].get("lines", [])[:3]) if cards else "",
            "|".join(cards[-1].get("lines", [])[:3]) if cards else "",
        )
        for c in cards:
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
            app_iso = parse_applied_date_iso(status_chunk)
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
                    applied_today=bool(app_iso == datetime.date.today().isoformat()),
                    applied_date_iso=app_iso,
                )
            )

        _report_progress(progress_cb, f"p.{page_num} · {len(records)} found")

        page_added = records[before_js:]
        if (not full_history) and known_state and _page_all_known_unchanged(page_added, known_state):
            unchanged_pages += 1
            if unchanged_pages >= 2:
                break
        else:
            unchanged_pages = 0

        if len(records) == before_js and page_num > 1:
            stagnant_pages += 1
            if stagnant_pages >= 2:
                break
        else:
            stagnant_pages = 0

        if page_num >= 100:
            break
        clicked = _click_first_clickable(
            page,
            (
                "a[rel='next']",
                "a[aria-label*='Next' i]",
                "button[aria-label*='Next' i]",
                "a[aria-label*='Berikutnya' i]",
                "button[aria-label*='Berikutnya' i]",
                "a:has-text('Next')",
                "button:has-text('Next')",
                "a:has-text('Berikutnya')",
                "button:has-text('Berikutnya')",
                "a:has-text('Selanjutnya')",
                "button:has-text('Selanjutnya')",
            ),
            prefer_last=True,
        )
        if not clicked:
            break

        def _js_sig() -> tuple[Any, ...]:
            c2 = _read_cards()
            return (
                len(c2),
                "|".join(c2[0].get("lines", [])[:3]) if c2 else "",
                "|".join(c2[-1].get("lines", [])[:3]) if c2 else "",
            )

        if not _wait_for_dom_change(page, _js_sig, page_sig, timeout_ms=12000, poll_ms=350):
            break

    return records, f"jobstreet: {len(records)} lamaran dicek"


def _scrape_glints(
    page: Any,
    *,
    progress_cb: Callable[[str], None] | None = None,
    stop_event: Any = None,
    known_state: dict[str, tuple[str, str]] | None = None,
    full_history: bool = False,
) -> tuple[list[SyncedApplication], str]:
    """Sync Glints /id/user/applications (incremental early-stop in quick mode)."""
    _report_progress(progress_cb, "Opening Glints Applications...")
    url = "https://glints.com/id/user/applications?status=All&sortBy=Most+Recent"
    page.goto(url, wait_until="domcontentloaded", timeout=25000)
    _wait_for_ready(page, 'a[href*="/user/applications/"]', timeout_ms=3200, settle_ms=350)
    if "/login" in (page.url or "").lower():
        return [], "glints: belum login di browser, dilewati"

    records: list[SyncedApplication] = []
    seen_ids: set[str] = set()
    stagnant_pages = 0
    unchanged_pages = 0

    def _read_glints() -> list[dict[str, Any]]:
        return (
            page.evaluate(
                """() => {
                    return Array.from(document.querySelectorAll('a[href*="/user/applications/"]')).map(a => ({
                        href: a.getAttribute('href') || '',
                        lines: (a.innerText || '').split('\\n').map(s => s.trim()).filter(Boolean),
                    }));
                }"""
            )
            or []
        )

    for page_num in range(1, 101):
        if _is_stopped(stop_event):
            break
        _scroll_all_containers_to_bottom(page)
        page.wait_for_timeout(600)
        before_gl = len(records)
        items = _read_glints()
        page_sig = (
            len(items),
            str(items[0].get("href") or "") if items else "",
            str(items[-1].get("href") or "") if items else "",
        )
        for it in items:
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
            rest_lines = lines[2:]
            date_line = next(
                (l for l in rest_lines if re.search(r"\b(dikirim|dilamar|applied|jan|feb|mar|apr|mei|may|jun|jul|agu|aug|sep|okt|oct|nov|des|dec)\b", l, re.I)),
                rest_lines[0] if rest_lines else "",
            )
            status_line = " · ".join(l for l in rest_lines if l != date_line) or date_line
            mapped, stage_lbl = classify_portal_status(status_line)
            app_iso = parse_applied_date_iso(date_line) or parse_applied_date_iso(" ".join(rest_lines))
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
                    applied_today=bool(app_iso == datetime.date.today().isoformat()),
                    applied_date_iso=app_iso,
                )
            )

        _report_progress(progress_cb, f"p.{page_num} · {len(records)} found")

        page_added = records[before_gl:]
        if (not full_history) and known_state and _page_all_known_unchanged(page_added, known_state):
            unchanged_pages += 1
            if unchanged_pages >= 2:
                break
        else:
            unchanged_pages = 0

        if len(records) == before_gl and page_num > 1:
            stagnant_pages += 1
            if stagnant_pages >= 2:
                break
        else:
            stagnant_pages = 0

        if page_num >= 100:
            break
        # Click next page number button (page_num + 1), or fallback to Next arrow button when collapsed with '...'
        next_str = str(page_num + 1)
        clicked = False
        try:
            btn = page.locator("button[class*='Paginate'], nav button, [class*='Pagination'] button", has_text=re.compile(rf"^{next_str}$")).first
            if _is_locator_clickable(btn):
                clicked = _click_locator_reliable(btn)
        except Exception:
            clicked = False

        if not clicked:
            clicked = _click_first_clickable(
                page,
                (
                    "button[aria-label*='Next' i]",
                    "a[aria-label*='Next' i]",
                    "button[class*='Next' i]",
                    "button:has-text('Next')",
                    "button:has-text('Berikutnya')",
                ),
            )
        if not clicked:
            break

        def _gl_sig() -> tuple[Any, ...]:
            i2 = _read_glints()
            return (
                len(i2),
                str(i2[0].get("href") or "") if i2 else "",
                str(i2[-1].get("href") or "") if i2 else "",
            )

        if not _wait_for_dom_change(page, _gl_sig, page_sig, timeout_ms=12000, poll_ms=350):
            break

    return records, f"glints: {len(records)} lamaran dicek"


def _scrape_dealls(
    page: Any,
    *,
    progress_cb: Callable[[str], None] | None = None,
    stop_event: Any = None,
    known_state: dict[str, tuple[str, str]] | None = None,
    full_history: bool = False,
) -> tuple[list[SyncedApplication], str]:
    """Sync ALL Dealls /loker/applied cards (full scroll + Load More / pagination)."""
    _report_progress(progress_cb, "Opening Dealls Applied Jobs...")
    base = "https://dealls.com/loker/applied"
    page.goto(base, wait_until="domcontentloaded", timeout=25000)
    _wait_for_ready(page, 'a[href*="/loker/"], main', timeout_ms=2600, settle_ms=300)
    cur = (page.url or "").lower()
    if any(m in cur for m in ("/sign-in", "/login")):
        return [], "dealls: belum login di browser, dilewati"

    records: list[SyncedApplication] = []
    seen_fps: set[str] = set()
    status_markers = (
        "job closed", "rejected", "ditolak", "hired", "offering", "user interview",
        "hr interview", "cv shortlisted", "application review", "application received",
        "in review", "shortlisted", "interview", "talent pool",
    )

    def _parse_body(body_text: str) -> int:
        added_n = 0
        chunks = re.split(
            r"Lihat Kemajuan Lamaran|View Application Progress|See Application Progress",
            body_text,
            flags=re.I,
        )
        for idx_ch, raw_chunk in enumerate(chunks[:-1]):
            next_timeline = chunks[idx_ch + 1][:260] if idx_ch + 1 < len(chunks) else ""
            app_iso = parse_applied_date_iso(next_timeline)
            lines = [l.strip() for l in raw_chunk.splitlines() if l.strip()]
            lines = [
                l for l in lines
                if not l.startswith("Butuh pembaruan")
                and not l.startswith("Dealls akan")
                and not l.startswith("💡")
                and l != "Kirim tindak lanjut"
            ]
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
                    applied_today=bool(app_iso == datetime.date.today().isoformat()),
                    applied_date_iso=app_iso,
                )
            )
            added_n += 1
        return added_n

    stagnant = 0
    for rnd in range(60):
        if _is_stopped(stop_event):
            break
        body_text = page.evaluate("() => (document.body.innerText || '')") or ""
        added_n = _parse_body(body_text)
        _report_progress(progress_cb, f"page {rnd + 1} · {len(records)} found")

        prev_h = page.evaluate("() => [document.body.scrollHeight, (document.body.innerText || '').length]")
        _scroll_all_containers_to_bottom(page)
        clicked = _click_first_clickable(
            page,
            (
                "button:has-text('Muat lebih banyak')",
                "button:has-text('Lihat lebih banyak')",
                "button:has-text('Lihat lainnya')",
                "button:has-text('Load more')",
                "button:has-text('Show more')",
                "button[aria-label*='Next' i]",
                "a[aria-label*='Next' i]",
                "button:has-text('Next')",
                "button:has-text('Berikutnya')",
            ),
        )
        changed = _wait_for_dom_change(
            page,
            lambda: page.evaluate("() => [document.body.scrollHeight, (document.body.innerText || '').length]"),
            prev_h,
            timeout_ms=4500 if clicked else 1800,
            poll_ms=350,
        )
        if not changed:
            stagnant += 1
            if stagnant >= 2 or (not clicked and added_n == 0 and rnd > 0):
                break
        else:
            stagnant = 0

    return records, f"dealls: {len(records)} lamaran dicek"


def _scrape_kalibrr(
    page: Any,
    *,
    progress_cb: Callable[[str], None] | None = None,
    stop_event: Any = None,
    known_state: dict[str, tuple[str, str]] | None = None,
    full_history: bool = False,
) -> tuple[list[SyncedApplication], str]:
    """Sync ALL Kalibrr /candidate/applications (ACTIVE and INACTIVE tabs with full scroll/pagination)."""
    _report_progress(progress_cb, "Opening Kalibrr Applications...")
    base = "https://jobseeker.kalibrr.com/candidate/applications"
    page.goto(base, wait_until="domcontentloaded", timeout=25000)
    _wait_for_ready(page, "button:has-text('MESSAGE'), main", timeout_ms=3200, settle_ms=350)
    cur = (page.url or "").lower()
    if any(m in cur for m in ("/login", "/sign_in")):
        return [], "kalibrr: belum login di browser, dilewati"

    records: list[SyncedApplication] = []
    seen_fps: set[str] = set()
    noise = {"mail", "MESSAGE", "more_vert", "CONTINUE", "info", "(CLOSED)", "Hows your application?"}

    def _parse_kalibrr_body(body_text: str) -> int:
        added_n = 0
        lines = [l.strip() for l in body_text.splitlines() if l.strip()]
        for idx, line in enumerate(lines):
            if line != "MESSAGE":
                continue
            title = ""
            for b in range(idx - 1, max(-1, idx - 5), -1):
                if lines[b] not in noise and len(lines[b]) >= 3:
                    title = lines[b]
                    break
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
            app_iso = parse_applied_date_iso(age_line)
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
                    applied_today=bool(app_iso == datetime.date.today().isoformat()),
                    applied_date_iso=app_iso,
                )
            )
            added_n += 1
        return added_n

    for tab_idx, tab_name in enumerate(("ACTIVE", "INACTIVE")):
        if _is_stopped(stop_event):
            break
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

        stagnant = 0
        for rnd in range(50):
            if _is_stopped(stop_event):
                break
            body_text = page.evaluate("() => (document.body.innerText || '')") or ""
            _parse_kalibrr_body(body_text)
            _report_progress(progress_cb, f"{tab_name} p.{rnd + 1} · {len(records)} found")

            prev_sig = page.evaluate("() => [document.body.scrollHeight, (document.body.innerText || '').length]")
            _scroll_all_containers_to_bottom(page)
            clicked = _click_first_clickable(
                page,
                (
                    "button:has-text('Load More')",
                    "button:has-text('Load more')",
                    "button:has-text('Show more')",
                    "button[aria-label*='Next' i]",
                    "a[aria-label*='Next' i]",
                    "button:has-text('Next')",
                    "a:has-text('Next')",
                ),
            )
            changed = _wait_for_dom_change(
                page,
                lambda: page.evaluate("() => [document.body.scrollHeight, (document.body.innerText || '').length]"),
                prev_sig,
                timeout_ms=4500 if clicked else 1600,
                poll_ms=350,
            )
            if not changed:
                stagnant += 1
                if stagnant >= 2:
                    break
            else:
                stagnant = 0

    return records, f"kalibrr: {len(records)} lamaran dicek"


def _scrape_indeed(
    page: Any,
    *,
    progress_cb: Callable[[str], None] | None = None,
    stop_event: Any = None,
    known_state: dict[str, tuple[str, str]] | None = None,
    full_history: bool = False,
) -> tuple[list[SyncedApplication], str]:
    """Sync ALL Indeed myjobs.indeed.com/applied cards (full scroll + Show More / Next pagination)."""
    _report_progress(progress_cb, "Opening Indeed Applied Jobs...")
    base = "https://myjobs.indeed.com/applied"
    page.goto(base, wait_until="domcontentloaded", timeout=25000)
    _wait_for_ready(page, 'a[href*="viewjob"], main', timeout_ms=2800, settle_ms=350)
    cur = (page.url or "").lower()
    if any(m in cur for m in ("secure.indeed.com/auth", "/account/login")):
        return [], "indeed: belum login di browser, dilewati"

    records: list[SyncedApplication] = []
    seen_ids: set[str] = set()

    def _read_indeed() -> list[dict[str, Any]]:
        return (
            page.evaluate(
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
            or []
        )

    stagnant = 0
    for rnd in range(60):
        if _is_stopped(stop_event):
            break
        _scroll_all_containers_to_bottom(page)
        page.wait_for_timeout(600)
        items = _read_indeed()
        page_sig = (
            len(items),
            str(items[0].get("href") or "") if items else "",
            str(items[-1].get("href") or "") if items else "",
        )
        before_in = len(records)
        for it in items:
            href = str(it.get("href") or "").strip()
            title = " ".join(str(it.get("title") or "").split()).strip()[:140]
            lines = [str(l).strip() for l in (it.get("lines") or []) if str(l).strip()]
            if not title or not lines:
                continue
            ext_id = _extract_id_from_url(href) or re.sub(r"[^a-z0-9]+", "", title.lower())[:24]
            if ext_id in seen_ids:
                continue
            seen_ids.add(ext_id)

            t_idx = next((i for i, l in enumerate(lines) if title.lower() in l.lower()), -1)
            status_pre = " · ".join(lines[:t_idx]) if t_idx > 0 else ""
            after = lines[t_idx + 1 :] if t_idx >= 0 else lines[1:]
            company = after[0][:120] if after else "Unknown"
            location = after[1][:120] if len(after) > 1 and not after[1].lower().startswith("applied on") else ""
            status_post = " · ".join(l for l in after if re.search(r"applied on|not selected|interview|closed|expired|viewed", l, re.I))
            status_chunk = f"{status_pre} · {status_post}".strip(" ·")
            mapped, stage_lbl = classify_portal_status(status_chunk)
            app_iso = parse_applied_date_iso(status_post)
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
                    applied_today=bool(app_iso == datetime.date.today().isoformat()),
                    applied_date_iso=app_iso,
                )
            )

        _report_progress(progress_cb, f"p.{rnd + 1} · {len(records)} found")

        if len(records) == before_in and rnd > 0:
            stagnant += 1
            if stagnant >= 2:
                break
        else:
            stagnant = 0

        clicked = _click_first_clickable(
            page,
            (
                "button:has-text('Show more')",
                "button:has-text('See more')",
                "button:has-text('Load more')",
                "a[data-testid='pagination-page-next']",
                "a[aria-label*='Next' i]",
                "button[aria-label*='Next' i]",
                "a:has-text('Next')",
                "button:has-text('Next')",
            ),
        )
        def _in_sig() -> tuple[Any, ...]:
            i2 = _read_indeed()
            return (
                len(i2),
                str(i2[0].get("href") or "") if i2 else "",
                str(i2[-1].get("href") or "") if i2 else "",
            )

        if not clicked:
            # Check if scrolling loaded more items automatically
            changed = _wait_for_dom_change(page, _in_sig, page_sig, timeout_ms=1500, poll_ms=400)
            if not changed:
                break
        else:
            if not _wait_for_dom_change(page, _in_sig, page_sig, timeout_ms=7000, poll_ms=350):
                break

    return records, f"indeed: {len(records)} lamaran dicek"


_PORTAL_SCRAPERS = {
    "linkedin": _scrape_linkedin,
    "jobstreet": _scrape_jobstreet,
    "glints": _scrape_glints,
    "dealls": _scrape_dealls,
    "kalibrr": _scrape_kalibrr,
    "indeed": _scrape_indeed,
}


def scrape_portal_applications(
    page: Any,
    platform: str,
    *,
    progress_cb: Callable[[str], None] | None = None,
    stop_event: Any = None,
    known_state: dict[str, tuple[str, str]] | None = None,
    full_history: bool = False,
) -> tuple[list[SyncedApplication], str]:
    """Visit a portal's real 'My Applications' page using its verified extractor."""
    fn = _PORTAL_SCRAPERS.get(platform.lower())
    if not fn:
        return [], f"{platform}: sync belum didukung"
    return fn(
        page,
        progress_cb=progress_cb,
        stop_event=stop_event,
        known_state=known_state,
        full_history=full_history,
    )


def scrape_gmail_hr_updates(
    page: Any,
    active_jobs: list[TrackedJob],
    *,
    progress_cb: Callable[[str], None] | None = None,
    stop_event: Any = None,
    quick_mode: bool = False,
) -> tuple[list[SyncedApplication], str]:
    """Scan authenticated Gmail across multiple pages for real HR replies & portal viewed/interview/rejection emails."""
    if not active_jobs:
        return [], "gmail: belum ada lamaran aktif untuk dicocokkan"

    _report_progress(progress_cb, "Opening Gmail HR search...")
    window_days = "30d" if quick_mode else "120d"
    max_gmail_pages = 2 if quick_mode else 5
    search_url = (
        "https://mail.google.com/mail/u/0/#search/"
        "-from:jobalerts-noreply@linkedin.com+-subject:%22is+hiring+for%22+-subject:%22You+may+be+a+fit%22+"
        "(interview+OR+wawancara+OR+assessment+OR+psikotes+OR+%22technical+test%22+OR+%22offer+letter%22+"
        "OR+%22job+offer%22+OR+%22not+selected%22+OR+%22unlikely+to+progress%22+OR+unfortunately+"
        "OR+%22telah+melihat+lamaranmu%22+OR+%22application+was+viewed%22+OR+%22resume+was+downloaded%22+"
        f"OR+undangan)+newer_than:{window_days}"
    )
    page.goto(search_url, wait_until="domcontentloaded", timeout=25000)
    try:
        page.wait_for_selector("tr.zA", timeout=9000)
    except Exception:
        pass  # empty result / not logged in: checked below, no blind extra sleep

    cur_url = (page.url or "").lower()
    if "accounts.google.com" in cur_url or "mail.google.com" not in cur_url:
        return [], "gmail: belum login di browser, dilewati"

    def _read_gmail_rows() -> list[dict[str, str]]:
        return (
            page.evaluate(
                """() => {
                    const trs = Array.from(document.querySelectorAll('tr.zA'));
                    return trs.slice(0, 60).map(tr => {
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
            or []
        )

    all_rows: list[dict[str, str]] = []
    seen_row_keys: set[str] = set()
    for p_idx in range(max_gmail_pages):
        if _is_stopped(stop_event):
            break
        rows = _read_gmail_rows()
        page_sig = (
            len(rows),
            f"{rows[0].get('sender', '')}|{rows[0].get('subject', '')}" if rows else "",
            f"{rows[-1].get('sender', '')}|{rows[-1].get('subject', '')}" if rows else "",
        )
        added_here = 0
        for r in rows:
            k = f"{r.get('sender', '')}|{r.get('subject', '')}|{str(r.get('snippet', ''))[:40]}"
            if k in seen_row_keys:
                continue
            seen_row_keys.add(k)
            all_rows.append(r)
            added_here += 1
        _report_progress(progress_cb, f"p.{p_idx + 1} · {len(all_rows)} emails")
        if added_here == 0 and p_idx > 0:
            break
        if p_idx + 1 < max_gmail_pages:
            clicked = _click_first_clickable(
                page,
                (
                    "div[aria-label='Older']",
                    "button[aria-label='Older']",
                    "div[aria-label='Lebih lama']",
                    "button[aria-label='Lebih lama']",
                ),
            )
            if not clicked:
                break

            def _gm_sig() -> tuple[Any, ...]:
                r2 = _read_gmail_rows()
                return (
                    len(r2),
                    f"{r2[0].get('sender', '')}|{r2[0].get('subject', '')}" if r2 else "",
                    f"{r2[-1].get('sender', '')}|{r2[-1].get('subject', '')}" if r2 else "",
                )

            if not _wait_for_dom_change(page, _gm_sig, page_sig, timeout_ms=5500, poll_ms=350):
                break

    # Deduplicate matched Gmail updates per job: Gmail returns newest-first, so keep the highest status
    # (offer > rejected > interview > applied) and break ties by newest email (first seen) to prevent stage ping-pong!
    _gm_rank = {"applied": 1, "interview": 2, "rejected": 3, "offer": 4}
    best_by_job: dict[tuple[str, str], SyncedApplication] = {}
    ordered_keys: list[tuple[str, str]] = []
    for r in all_rows:
        matched = match_email_to_jobs(
            str(r.get("sender") or ""),
            str(r.get("subject") or ""),
            str(r.get("snippet") or ""),
            active_jobs,
        )
        for rec in matched:
            jkey = (rec.platform, rec.external_id or rec.url)
            prev = best_by_job.get(jkey)
            if prev is None:
                best_by_job[jkey] = rec
                ordered_keys.append(jkey)
            elif _gm_rank.get(rec.mapped_status, 0) > _gm_rank.get(prev.mapped_status, 0):
                best_by_job[jkey] = rec

    records = [best_by_job[k] for k in ordered_keys]
    return records, f"gmail: {len(all_rows)} email HR dipindai, {len(records)} cocok"


# ===== LINKEDIN HR INBOX & RECRUITER REACH-OUTS (READ-ONLY) =====
_LI_NOISE_SENDERS = {"linkedin", "linkedin news", "linkedin learning", "linkedin marketing"}
_LI_SPONSORED_PREFIXES = ("sponsored •", "sponsored ·", "sponsored ", "linkedin offer •", "linkedin offer ·", "linkedin offer")
_LI_RECRUIT_SIGNALS = (
    "we're hiring", "we are hiring", "currently hiring", "hiring for", "open role", "open position",
    "job opening", "job opportunity", "career opportunity", "opportunity", "recruiter", "talent acquisition",
    "human resources", "hr ", "interview", "wawancara", "pre-screening", "prescreening", "screening",
    "assessment", "technical test", "coding test", "psikotes", "offering", "offer letter",
    "next steps", "thanks for applying", "thank you for applying", "terima kasih telah melamar",
    "lowongan", "kandidat", "candidate", "we're looking for", "we are looking for", "looking for a",
    "reach out", "reaching out", "an associate of mine", "contacting you", "further information",
    "shortlisted", "application", "lamaran", "resume", "cv", "expected salary", "kisaran gaji",
    "penawaran gaji", "remote job", "full-time", "part-time", "contract role", "freelance project",
)


def classify_linkedin_message(sender: str, snippet: str, source_tab: str = "Focused") -> tuple[bool, str]:
    """Return (is_hr_relevant, category) where category is interview|offer|rejected|reachout."""
    s_low = (sender or "").strip().lower()
    txt = " ".join((snippet or "").split()).strip()
    low = txt.lower()
    if not s_low or not low:
        return False, ""
    if s_low in _LI_NOISE_SENDERS:
        return False, ""
    if any(low.startswith(pref) for pref in _LI_SPONSORED_PREFIXES):
        return False, ""

    # Determine recruiting relevance
    has_signal = any(sig in low for sig in _LI_RECRUIT_SIGNALS)
    is_special_tab = source_tab in ("InMail", "Jobs")
    # Skip peer/student questions asking the user for advice/info when no strong hiring signal exists
    if re.search(r"\b(may i ask|can i ask|boleh tanya|mau tanya|tanya soal|izin bertanya)\b", low) and not has_signal:
        return False, ""
    if not has_signal and not is_special_tab:
        return False, ""
    # Even inside InMail, skip generic greetings/questions that don't look like hiring/outreach
    if is_special_tab and not has_signal:
        if not any(w in low for w in ("hiring", "open role", "open position", "job opening", "recruiter", "talent acquisition", "interview", "opportunity", "lowongan")):
            return False, ""

    # Classify stage
    if any(p in low for p in ("offer letter", "job offer", "offering letter", "formal offer", "pleased to offer")):
        return True, "offer"
    if any(p in low for p in ("unfortunately", "not moving forward", "not selected", "tidak dapat melanjutkan", "belum sesuai")):
        return True, "rejected"
    if any(
        p in low
        for p in (
            "interview",
            "wawancara",
            "pre-screening",
            "prescreening",
            "assessment",
            "technical test",
            "coding test",
            "psikotes",
            "next steps",
            "invitation to",
            "schedule a call",
            "shortlisted",
            "undangan",
        )
    ):
        return True, "interview"
    return True, "reachout"


def _clean_entity(val: str) -> str:
    s = " ".join((val or "").split()).strip(" ,.;:-–—|•()[]")
    s = re.sub(r"\s+(?:and|or|in|for|with|who|that|where|which)\b.*$", "", s, flags=re.I).strip(" ,.;:-–—|")
    return s[:70]


def extract_reachout_details(
    sender: str,
    headline: str = "",
    first_message: str = "",
    snippet: str = "",
) -> dict[str, str]:
    """Extract structured Company, Role, HR Headline, Location, Work Mode, Salary & Website from a LinkedIn HR DM."""
    # Clean LinkedIn online/connection boilerplate out of headline
    hl = " ".join((headline or "").split())
    hl = re.sub(r"Status is (?:online|reachable|offline)", "", hl, flags=re.I)
    hl = re.sub(r"Active now|Active \d+\w* ago", "", hl, flags=re.I)
    hl = re.sub(r"\d+(?:st|nd|rd|th)\s+degree connection\s*·?\s*\d*(?:st|nd|rd|th)?", "", hl, flags=re.I)
    if sender:
        hl = re.sub(re.escape(sender), "", hl, flags=re.I)
    hl = " ".join(hl.split()).strip(" ·-|")[:120]

    body = (first_message or "").strip()
    full_text = f"{snippet}\n{body}".strip()

    # 1. Extract HR's own employer from headline (e.g. "Recruitment Consultant at Glints")
    hr_company = ""
    m_hl_comp = re.search(r"(?:\bat\b|@|\bdi\b)\s+([A-Z][A-Za-z0-9&.,' -]{1,45})", hl)
    if m_hl_comp:
        hr_company = _clean_entity(m_hl_comp.group(1))

    # 2. Extract target/hiring Company from message text
    company = ""
    comp_patterns = (
        r"(?:our\s+(?:respected\s+)?clients?(?:\s+from\s+[A-Za-z ]+)?\s*,?\s*|client\s+)([A-Z][A-Za-z0-9&'()-]+(?:\s+[A-Z][A-Za-z0-9&'()-]+){0,4}(?:\s+(?:Pte\.?\s*Ltd\.?|Tbk\.?|Inc\.?|Corp\.?|Group|Global))?)",
        r"(?:I['’]m|I am|[Tt]his is|[Mm]y name is|[Ss]aya)\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?\s+(?:from|at|dari|di)\s+([A-Z][A-Za-z0-9&'-]+(?:\s+[A-Z][A-Za-z0-9&'-]+){0,3})",
        r"(?:[Ww]e['’]re|[Ww]e are)\s+building\s+([A-Z][A-Za-z0-9&-]{2,35})",
        r"\|\s*([A-Z][A-Za-z0-9&' -]{2,45})(?:\s*$|\n)",
        r"^\[([A-Z][A-Za-z0-9& ]{2,35})(?:\s*[-–|])",
        r"\b(PT\.?\s+[A-Z][A-Za-z0-9&'-]+(?:\s+[A-Z][A-Za-z0-9&'-]+){0,4}(?:\s+Tbk\.?)?)",
    )
    for pat in comp_patterns:
        m = re.search(pat, full_text, re.M)
        if m:
            cand = _clean_entity(m.group(1).split(".")[0])
            if cand and cand.lower() not in ("linkedin", "indonesia", "singapore", "jakarta", "remote", "batam"):
                company = cand
                break
    if not company and hr_company:
        company = hr_company
    if company and hr_company and hr_company.lower() not in company.lower() and company.lower() not in hr_company.lower():
        # Preserve agency context if HR is an agency recruiting for a client
        agency_note = f"via {hr_company}"
    else:
        agency_note = ""

    # 3. Extract Role / Position (disallow sentence-ending punctuation inside role so conversational text never leaks in)
    role = ""
    role_patterns = (
        r"(?:available\s+position|open\s+(?:role|position)|posisi)\s*[:\-\n]+\s*([A-Z][A-Za-z0-9/+#& -]{2,55})",
        r"(?:we['’]re|we are)\s+(?:currently\s+)?(?:looking\s+for|hiring|seeking)\s+(?:an\s+|a\s+)?([A-Z][A-Za-z0-9/+#& -]{2,55}?)(?=\s*(?:\(|to\s+|for\s+|at\s+|in\s+|&|,|\.|!|\?|\n|$))",
        r"\bhiring\s+(?:an\s+|a\s+)?([A-Z][A-Za-z0-9/+#& -]{2,55}?)(?=\s*(?:\(|to\s+|for\s+|at\s+|in\s+|&|,|\.|!|\?|\n|$))",
        r"for\s+(?:our|the|this)\s+([A-Z][A-Za-z0-9/+#& -]{2,55}?)\s+(?:job|role|position|opening)\b",
        r"(?:stage|invitation[^:\n]*)\s*:\s*([^|.\n]{3,55})",
    )
    _bad_role_re = re.compile(
        r"^(?:talents?|candidates?|people|you|someone|late\b|delay|response|reply|update|message|reaching|connecting|opportunity|invitation|time|follow|quick|short|sorry|thank|thanks|next|this|that|your|my|our)",
        re.I,
    )
    for pat in role_patterns:
        m = re.search(pat, full_text, re.I)
        if m:
            cand = _clean_entity(m.group(1))
            if len(cand) >= 3 and not _bad_role_re.match(cand) and "." not in cand:
                role = cand
                break

    # 4. Extract Location & Work Mode
    work_mode = extract_work_mode(full_text) or ""
    location = ""
    loc_patterns = (
        r"(?:location|lokasi|placement|penempatan|based\s+in|onsite\s+in|wfo\s+(?:at|in)|hybrid\s+in)\s*[:\-]?\s*([A-Z][A-Za-z0-9, .\-]{2,55}?)(?=\s*(?:\)|\n|\.|!|\*\*|\b(?:if|and|so|please|we|our|you)\b|$))",
    )
    for pat in loc_patterns:
        m = re.search(pat, full_text, re.I)
        if m:
            location = " ".join(m.group(1).split()).strip(" ,.-")[:60]
            break
    if not location and work_mode == "remote":
        location = "Remote"

    # 5. Extract Company Website (non-LinkedIn URL) & Salary
    website = ""
    for m_url in re.finditer(r"https?://[^\s<>)\"']+", full_text):
        u = m_url.group(0).rstrip(".,;:")
        if "linkedin.com" not in u.lower():
            website = u
            break
    salary = extract_salary(full_text) or ""

    return {
        "company": company,
        "hr_company": hr_company,
        "agency_note": agency_note,
        "role": role,
        "hr_headline": hl,
        "location": location,
        "work_mode": work_mode,
        "salary": salary,
        "company_website": website,
    }


def match_linkedin_messages_to_jobs(
    messages: list[dict[str, Any]],
    active_jobs: list[TrackedJob],
) -> list[SyncedApplication]:
    """Match LinkedIn HR messages with status updates (interview/offer/rejected) onto tracked jobs."""
    updates: list[SyncedApplication] = []
    if not messages or not active_jobs:
        return updates
    for m in messages:
        cat = str(m.get("category") or "")
        if cat not in ("interview", "offer", "rejected"):
            continue
        sender = str(m.get("sender") or "")
        snippet = str(m.get("snippet") or "")
        matched = match_email_to_jobs(sender, snippet[:120], snippet, active_jobs)
        for rec in matched:
            rec.source = "linkedin_inbox"
            rec.stage_label = f"LinkedIn DM ({sender}): {snippet[:75]}"
            updates.append(rec)
    return updates


def scrape_linkedin_inbox(
    page: Any,
    active_jobs: list[TrackedJob],
    max_threads: int = 100,
    *,
    progress_cb: Callable[[str], None] | None = None,
    stop_event: Any = None,
    quick_mode: bool = False,
) -> tuple[list[dict[str, Any]], list[SyncedApplication], str]:
    """Read-only scan of LinkedIn Messaging (Focused + InMail + Jobs pills) for HR reach-outs & status replies."""
    eff_max_threads = min(max_threads, 20) if quick_mode else max_threads
    max_scroll_rounds = 3 if quick_mode else 15
    _report_progress(progress_cb, "Opening LinkedIn Messaging...")
    page.goto("https://www.linkedin.com/messaging/", wait_until="domcontentloaded", timeout=35000)
    try:
        page.wait_for_selector("li.msg-conversation-listitem", timeout=9000)
    except Exception:
        pass  # login wall / empty inbox: checked below, no blind extra sleep

    cur_url = (page.url or "").lower()
    if any(k in cur_url for k in ("/login", "/checkpoint", "/authwall")):
        return [], [], "linkedin-inbox: belum login di browser, dilewati"

    def _collect_visible(tab_name: str, do_scroll: bool = True) -> list[dict[str, Any]]:
        if do_scroll:
            prev_cnt = 0
            stagnant_scrolls = 0
            for _ in range(max_scroll_rounds):
                if _is_stopped(stop_event):
                    break
                try:
                    cur_cnt = int(
                        page.evaluate(
                            """() => {
                                const ul = document.querySelector('ul.msg-conversations-container__conversations-list');
                                if (ul) ul.scrollTop = ul.scrollHeight;
                                return document.querySelectorAll('li.msg-conversation-listitem, .msg-conversations-container__convo-item').length;
                            }"""
                        )
                        or 0
                    )
                    if cur_cnt >= eff_max_threads:
                        break
                    if cur_cnt <= prev_cnt:
                        stagnant_scrolls += 1
                        if stagnant_scrolls >= 2:
                            break
                    else:
                        stagnant_scrolls = 0
                        prev_cnt = cur_cnt
                    page.wait_for_timeout(450 if quick_mode else 650)
                except Exception:
                    break
        rows = page.evaluate(
            """(limit) => {
                const items = Array.from(document.querySelectorAll('li.msg-conversation-listitem, .msg-conversations-container__convo-item'));
                return items.slice(0, limit).map(li => {
                    const nameEl = li.querySelector('.msg-conversation-listitem__participant-names, .msg-conversation-card__participant-names, h3');
                    const timeEl = li.querySelector('time, .msg-conversation-listitem__time-stamp, .msg-conversation-card__time-stamp');
                    const snipEl = li.querySelector('.msg-conversation-card__message-snippet, .msg-conversation-listitem__message-snippet, p');
                    const unreadEl = li.querySelector('.notification-badge, .msg-conversation-card__unread-count, [class*="unread-count"]');
                    const name = nameEl ? (nameEl.innerText || '').trim().replace(/\\s+/g, ' ') : '';
                    const time = timeEl ? (timeEl.innerText || '').trim().replace(/\\s+/g, ' ') : '';
                    const snippet = snipEl ? (snipEl.innerText || '').trim().replace(/\\s+/g, ' ') : '';
                    const unread = !!unreadEl || /unread/i.test(li.className || '');
                    return { name, time, snippet, unread };
                }).filter(r => r.name && r.snippet);
            }""",
            eff_max_threads,
        )
        out: list[dict[str, Any]] = []
        for r in rows or []:
            out.append({**r, "tab": tab_name})
        return out

    raw_all: list[dict[str, Any]] = []
    raw_all.extend(_collect_visible("Focused", do_scroll=True))
    _report_progress(progress_cb, f"Focused · {len(raw_all)} threads")

    # Also inspect InMail & Jobs filter pills if visible
    for pill in ("InMail", "Jobs"):
        if _is_stopped(stop_event):
            break
        try:
            btn = page.locator(f"button:has-text('{pill}')").first
            if btn.count() > 0 and btn.is_visible(timeout=800):
                btn.click()
                page.wait_for_timeout(1300)
                raw_all.extend(_collect_visible(pill, do_scroll=True))
                _report_progress(progress_cb, f"{pill} · {len(raw_all)} threads")
                btn.click()
                page.wait_for_timeout(600)
        except Exception:
            continue

    seen_keys: set[str] = set()
    reachouts: list[dict[str, Any]] = []
    total_scanned = 0
    for r in raw_all:
        sender = str(r.get("name") or "").strip()[:100]
        snippet = str(r.get("snippet") or "").strip()[:260]
        time_lbl = str(r.get("time") or "").strip()[:40]
        tab = str(r.get("tab") or "Focused")
        key = f"{sender.lower()}|{snippet[:55].lower()}"
        if key in seen_keys:
            continue
        seen_keys.add(key)
        total_scanned += 1

        ok, cat = classify_linkedin_message(sender, snippet, tab)
        if not ok:
            continue

        date_iso = parse_applied_date_iso(time_lbl)
        reachouts.append(
            {
                "id": re.sub(r"[^a-z0-9]+", "-", f"{sender}-{time_lbl}".lower()).strip("-")[:48] or str(total_scanned),
                "sender": sender,
                "snippet": snippet,
                "time_label": time_lbl,
                "date_iso": date_iso,
                "unread": bool(r.get("unread")),
                "source_tab": tab,
                "category": cat,
                "url": f"https://www.linkedin.com/messaging/?searchTerm={quote_plus(sender)}",
            }
        )

    # Sort unread first, then newest date_iso
    reachouts.sort(key=lambda x: (1 if x["unread"] else 0, x["date_iso"] or "0000-00-00"), reverse=True)

    # Enrich top HR reach-out threads right inside the already-loaded /messaging/ SPA
    # to capture exact thread URL, HR profile link (/in/...), HR headline, full opening message,
    # and structured company + role + location + website!
    for item in reachouts[:10]:
        first_body = ""
        hl_raw = ""
        hr_profile_url = ""
        thread_url = item["url"]
        try:
            li = page.locator("li.msg-conversation-listitem").filter(has_text=item["sender"]).first
            if li.count() > 0 and li.is_visible(timeout=900):
                li.click()
                page.wait_for_timeout(950)
                detail = page.evaluate(
                    """() => {
                        const profLink = document.querySelector(
                            '.msg-thread__link-to-profile, .msg-title-bar a[href*="/in/"], .msg-s-profile-card a[href*="/in/"], .msg-s-event-listitem a[href*="/in/"]'
                        );
                        const sub = document.querySelector(
                            '.msg-entity-lockup__entity-info, .msg-s-profile-card__headline, .msg-title-bar__subtitle'
                        );
                        const card = document.querySelector('.msg-s-profile-card, [class*="profile-card"]');
                        const bodies = Array.from(document.querySelectorAll('.msg-s-event-listitem__body'))
                            .map(e => (e.innerText || '').trim())
                            .filter(Boolean);
                        return {
                            threadUrl: location.href,
                            hrProfileUrl: profLink ? profLink.href : '',
                            sub: sub ? (sub.innerText || '').trim() : '',
                            card: card ? (card.innerText || '').trim().slice(0, 220) : '',
                            firstBody: bodies[0] ? bodies[0].slice(0, 1200) : '',
                            allBodies: bodies.slice(0, 3).join('\\n---\\n').slice(0, 1600),
                        };
                    }"""
                )
                if detail:
                    if "/messaging/thread/" in str(detail.get("threadUrl") or ""):
                        thread_url = str(detail["threadUrl"])
                    hr_profile_url = str(detail.get("hrProfileUrl") or "")
                    sub_t = str(detail.get("sub") or "").strip()
                    card_t = str(detail.get("card") or "").strip()
                    hl_raw = sub_t if (sub_t and "status is" not in sub_t.lower()) else card_t
                    first_body = str(detail.get("firstBody") or detail.get("allBodies") or "")
        except Exception:
            pass

        parsed = extract_reachout_details(item["sender"], hl_raw, first_body, item["snippet"])
        comp = parsed["company"]
        item["url"] = thread_url
        item["hr_profile_url"] = hr_profile_url
        item["hr_headline"] = parsed["hr_headline"]
        item["company"] = comp
        item["hr_company"] = parsed["hr_company"]
        item["agency_note"] = parsed["agency_note"]
        item["role"] = parsed["role"]
        item["location"] = parsed["location"]
        item["work_mode"] = parsed["work_mode"]
        item["salary"] = parsed["salary"]
        item["company_website"] = parsed["company_website"]
        item["full_message"] = first_body[:1000] if first_body else item["snippet"]
        item["company_linkedin_url"] = (
            f"https://www.linkedin.com/search/results/companies/?keywords={quote_plus(comp)}" if comp else ""
        )
        item["company_review_url"] = (
            f"https://www.google.com/search?q={quote_plus(comp + ' review gaji glassdoor')}" if comp else ""
        )

    matched_updates = match_linkedin_messages_to_jobs(reachouts, active_jobs)
    summary = f"linkedin-inbox: {total_scanned} pesan dipindai, {len(reachouts)} HR reach-out, {len(matched_updates)} cocok lamaran"
    return reachouts, matched_updates, summary


# ===== LINKEDIN HIRING POSTS FEED SCRAPER (READ-ONLY) =====
_SEEKER_POST_PATTERNS = (
    r"\blooking\s+for\s+(?:my\s+next|a\s+new)\s+(?:opportunity|role|chapter|job|position)\b",
    r"\bopen\s+to\s+work\b",
    r"\bopen\s+to\s+(?:new\s+)?(?:opportunities|roles|positions)\b",
    r"\bopen\s+to\s+roles\s+in\b",
    r"\bseeking\s+(?:a\s+)?new\s+(?:opportunity|role|position)\b",
    r"\bactively\s+(?:looking|seeking)\b",
    r"\bi['’]?m\s+(?:an?\s+[a-z0-9/ +-]{2,35}\s+)?(?:open\s+to|actively\s+looking)\b",
    r"\bavailable\s+for\s+(?:new\s+)?(?:roles|opportunities|projects|work)\b",
    r"\bsaya\s+sedang\s+mencari\s+(?:pekerjaan|kesempatan)\b",
)

_HIRING_POST_SIGNALS = (
    "is hiring", "are hiring", "we're hiring", "we’re hiring", "we are hiring", "currently hiring",
    "hiring a ", "hiring an ", "hiring for", "hiring -", "hiring –", "hiring |", "hiring:",
    "open role", "open position", "job opening", "join our team", "dm me", "send your cv",
    "send your resume", "apply here", "apply now", "lowongan", "sedang membuka", "dibutuhkan",
    "loker", "kirim cv", "rekrutmen",
)

_BAD_COMPANY_VALUES = {
    "dubai", "bangalore", "bengaluru", "jakarta", "singapore", "india", "indonesia", "remote",
    "batam", "surabaya", "bandung", "yogyakarta", "hyderabad", "pune", "mumbai", "chennai",
    "open to opportunities", "open to work", "linkedin", "linkedin poster", "hiring",
}


def _unwrap_linkedin_redirect(url: str) -> str:
    u = (url or "").strip()
    if "linkedin.com/safety/go/" in u:
        from urllib.parse import parse_qs, unquote, urlparse

        q = parse_qs(urlparse(u).query)
        target = (q.get("url") or [""])[0]
        target = unquote(target).strip() if target else ""
        # Only accept http(s) targets; a javascript:/data: payload keeps the original LinkedIn URL.
        if urlparse(target).scheme.lower() in ("http", "https"):
            return target
    return u


def _clean_hiring_post_body(raw_body: str) -> str:
    """Strip LinkedIn feed card header/footer boilerplate while preserving readable paragraph breaks."""
    txt = (raw_body or "").replace("\r\n", "\n").strip()
    txt = re.sub(r"^Feed\s+post\s*", "", txt, flags=re.I).strip()
    # Strip header up to Follow / Connect / Following button text
    m_hdr = re.search(r"(?:^|\n|\s[•·]\s)(?:Follow|Following|Connect)\s*(?:\n|\s+)", txt[:360])
    if m_hdr:
        txt = txt[m_hdr.end() :].strip()
    # Strip trailing LinkedIn engagement chrome ("Like", "Comment", "Repost", "Send", "…more")
    txt = re.split(r"\n(?:Like|Suka)\n(?:Comment|Komentar)\b", txt, maxsplit=1)[0]
    txt = re.sub(r"\n?\d+\s+(?:reactions?|comments?|reposts?)\b.*$", "", txt, flags=re.I | re.S).strip()
    txt = re.sub(r"\s*(?:…\s*more|\.\.\.\s*more|see more|lihat selengkapnya)\s*$", "", txt, flags=re.I).strip()
    # Collapse excessive blank lines while keeping paragraph structure
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in txt.split("\n")]
    out_lines: list[str] = []
    prev_empty = False
    for ln in lines:
        if not ln:
            if not prev_empty and out_lines:
                out_lines.append("")
            prev_empty = True
        else:
            out_lines.append(ln)
            prev_empty = False
    return "\n".join(out_lines).strip()


def parse_hiring_post_item(raw: dict[str, Any], keyword: str = "") -> dict[str, Any] | None:
    """Clean & classify a raw LinkedIn content search post into a structured hiring post dict."""
    raw_body = str(raw.get("body") or raw.get("text") or "").strip()
    body_clean = _clean_hiring_post_body(raw_body)
    text_flat = " ".join(body_clean.split()).strip()
    if len(text_flat) < 35:
        return None
    full_low = f"{raw.get('headline') or ''} {text_flat}".lower()
    if any(re.search(p, full_low) for p in _SEEKER_POST_PATTERNS):
        return None
    if not any(sig in text_flat.lower() for sig in _HIRING_POST_SIGNALS):
        return None

    author = str(raw.get("author") or "").strip()
    author = re.sub(r"\s*[•·]\s*(?:1st|2nd|3rd\+?|Following|Follow).*$", "", author, flags=re.I).strip()[:90]
    headline = str(raw.get("headline") or "").strip()
    headline = re.sub(r"\s*[•·]\s*(?:1st|2nd|3rd\+?|Following|Follow).*$", "", headline, flags=re.I).strip()[:130]
    if not author and headline:
        author = headline[:90]
    time_label = str(raw.get("time_label") or "").strip()[:30]

    details = extract_reachout_details(author, headline, body_clean, text_flat[:260])
    role = (details.get("role") or keyword or "").strip()[:100]

    # Prefer HR's employer from headline or company page name; avoid cities/role echoes
    company = ""
    for cand in (details.get("hr_company"), details.get("company"), raw.get("company_page")):
        c = str(cand or "").strip()
        if not c:
            continue
        c_low = c.lower()
        if c_low in _BAD_COMPANY_VALUES or (role and c_low == role.lower()):
            continue
        if len(c) > 60:
            c = c.split("&")[0].split("|")[0].strip()[:60]
        company = c
        break

    loc = str(details.get("location") or "").strip()
    if re.search(r"\b(not available|this role|applicable|required)\b", loc, re.I):
        loc = ""

    ext_url = _unwrap_linkedin_redirect(str(raw.get("external_url") or details.get("company_website") or ""))
    post_url = str(raw.get("post_url") or "").strip()
    author_url = str(raw.get("author_url") or "").strip()

    # Extract any direct HR / recruiter email mentioned in the post
    emails = sorted({m.group(0) for m in re.finditer(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", body_clean)})

    pid = re.sub(r"[^a-z0-9]+", "-", f"{author}-{text_flat[:32]}".lower()).strip("-")[:54] or "post"
    return {
        "id": pid,
        "author": author or "LinkedIn Poster",
        "headline": details.get("hr_headline") or (headline if headline != author else ""),
        "author_url": author_url,
        "post_url": post_url or author_url,
        "external_url": ext_url,
        "emails": emails[:3],
        "time_label": time_label,
        "body": body_clean[:3200],
        "snippet": text_flat[:240],
        "role": role,
        "company": company[:90],
        "location": loc[:80],
        "work_mode": details.get("work_mode") or "",
        "salary": details.get("salary") or "",
        "keyword": keyword,
    }


def scrape_linkedin_hiring_posts(
    page: Any,
    keyword: str,
    *,
    max_posts: int = 15,
    progress_cb: Callable[[str], None] | None = None,
    stop_event: Any = None,
) -> tuple[list[dict[str, Any]], str, str]:
    """Read-only scrape of LinkedIn Feed posts where HR/founders announce open roles (expands full text)."""
    kw = (keyword or "").strip()
    query = f'("we are hiring" OR "we\'re hiring" OR "is hiring" OR "lowongan") "{kw}"' if kw else '"we are hiring" OR "open position"'

    def _build_url(date_filter: str) -> str:
        return (
            "https://www.linkedin.com/search/results/content/?"
            f"keywords={quote_plus(query)}&datePosted=%22{date_filter}%22&sortBy=%22date_posted%22"
        )

    posts: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    used_url = _build_url("past-week")

    for date_filter in ("past-week", "past-month"):
        if _is_stopped(stop_event):
            break
        used_url = _build_url(date_filter)
        _report_progress(progress_cb, f"Searching LinkedIn posts ({date_filter})...")
        page.goto(used_url, wait_until="domcontentloaded", timeout=30000)
        try:
            page.wait_for_selector(
                'div.feed-shared-update-v2, li.reusable-search__result-container, [role="listitem"]', timeout=9000
            )
            page.wait_for_timeout(500)  # let the first posts finish hydrating
        except Exception:
            pass
        cur = (page.url or "").lower()
        if any(m in cur for m in ("/login", "/checkpoint", "/authwall")):
            return [], used_url, "LinkedIn belum login di Chrome. Klik 'Open Login Tabs' dan login LinkedIn dulu."

        # Scroll twice to load more feed posts
        for _ in range(2):
            _scroll_all_containers_to_bottom(page)
            page.wait_for_timeout(900)

        # Expand "…more" / "see more" buttons inside visible posts so full details are readable in-app
        try:
            page.evaluate(
                """() => {
                    const btns = Array.from(document.querySelectorAll('button, span[role="button"]'));
                    let clicked = 0;
                    for (const b of btns) {
                        const t = (b.innerText || '').trim().toLowerCase();
                        if ((t === '…more' || t === '...more' || t === 'more' || t === 'see more' || t === 'lihat selengkapnya') && b.offsetParent) {
                            try { b.click(); clicked++; } catch (e) {}
                            if (clicked >= 15) break;
                        }
                    }
                }"""
            )
            page.wait_for_timeout(700)
        except Exception:
            pass

        raw_items = (
            page.evaluate(
                """(limit) => {
                    const els = Array.from(document.querySelectorAll(
                        '[role="listitem"], div.feed-shared-update-v2, li.reusable-search__result-container, article'
                    ));
                    const out = [];
                    const seen = new Set();
                    for (const el of els) {
                        const rawTxt = (el.innerText || '').trim();
                        if (rawTxt.length < 55 || rawTxt.length > 8000) continue;
                        const lines = rawTxt.split('\\n').map(s => s.trim()).filter(Boolean);
                        const sig = rawTxt.slice(0, 90);
                        if (seen.has(sig)) continue;
                        seen.add(sig);

                        const inLinks = Array.from(el.querySelectorAll('a[href*="/in/"], a[href*="/company/"]'));
                        let author = '';
                        let authorUrl = '';
                        let companyPage = '';
                        for (const a of inLinks) {
                            const h = (a.href || '').split('?')[0];
                            const t = (a.innerText || '').replace(/\\s+/g, ' ').trim();
                            if (h.includes('/company/') && t && !companyPage) {
                                companyPage = t.replace(/\\s*\\d[\\d,.]*\\s*followers?.*$/i, '').trim();
                            }
                            if (!authorUrl && h) authorUrl = h;
                            if (t && t.length >= 2 && !author) {
                                author = t.replace(/\\s*\\d[\\d,.]*\\s*followers?.*$/i, '').trim();
                                authorUrl = h;
                                break;
                            }
                        }
                        const postLinkEl = el.querySelector('a[href*="/feed/update/"], a[href*="/posts/"]');
                        let postUrl = postLinkEl ? (postLinkEl.href || '').split('?')[0] : '';
                        const urn = el.getAttribute('data-urn') || '';
                        if (!postUrl && urn && urn.includes('activity')) {
                            postUrl = 'https://www.linkedin.com/feed/update/' + urn + '/';
                        }
                        let extUrl = '';
                        for (const a of el.querySelectorAll('a[href^="http"]')) {
                            const h = a.href || '';
                            if (/lnkd\\.in\\/|safety\\/go|greenhouse|lever|ashby|workday|jobs\\.|careers|apply|glints|jobstreet|dealls|kalibrr/i.test(h)) {
                                extUrl = h;
                                break;
                            }
                        }
                        let timeLabel = '';
                        let headline = '';
                        for (const ln of lines.slice(0, 8)) {
                            if (/^\\d+[mhwd]$|^\\d+\\s*(?:m|h|d|w|mo|yr|min|hr|day|week|month)\\b/i.test(ln.replace(/[•·].*/, '').trim())) {
                                timeLabel = ln.replace(/[•·].*/, '').trim();
                            } else if (!headline && ln.length >= 10 && ln !== 'Feed post' && (!author || !ln.includes(author.split('•')[0].trim()))) {
                                headline = ln;
                            }
                        }
                        out.push({
                            author,
                            author_url: authorUrl,
                            company_page: companyPage,
                            post_url: postUrl,
                            external_url: extUrl,
                            headline,
                            time_label: timeLabel,
                            text: rawTxt.slice(0, 4000),
                            body: rawTxt.slice(0, 4000),
                        });
                        if (out.length >= limit * 3) break;
                    }
                    return out;
                }""",
                max_posts,
            )
            or []
        )
        for raw in raw_items:
            parsed = parse_hiring_post_item(raw, keyword=kw)
            if parsed and parsed["id"] not in seen_ids:
                seen_ids.add(parsed["id"])
                posts.append(parsed)
                if len(posts) >= max_posts:
                    break
        if posts:
            break

    msg = f"Ditemukan {len(posts)} hiring post LinkedIn untuk '{kw or 'hiring'}'."
    return posts, used_url, msg
