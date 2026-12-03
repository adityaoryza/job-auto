"""Company Due Diligence (Green Flag / Red Flag Checker) for Job-Auto Studio.

Combines:
  Layer 1 (Instant, offline): JD red/green flag scanner + job intel + user's own application history.
  Layer 2 (On-demand via Chrome CDP): Public company reviews (JobStreet Company Reviews + public web snippets).

Never fabricates ratings: when no public reviews are found, clearly marks has_external=False.
"""
from __future__ import annotations

import datetime
import json
import re
import urllib.parse
from typing import Any

COMPANY_REVIEW_TTL_DAYS = 7

# Legal-form / filler tokens ignored when matching company names across portals.
_LEGAL_TOKENS = frozenset(
    "pt cv tbk persero perseroan terbatas inc incorporated ltd limited llc llp pte plc gmbh ag sa bv nv "
    "corp corporation co company sdn bhd pty kk oy ab srl spa the".split()
)
# Too generic to identify a company on their own.
_GENERIC_TOKENS = frozenset(
    "indonesia group global international digital teknologi technology technologies tech solutions solusi "
    "services service consulting systems system bank asia holding holdings mitra indo nusantara jaya".split()
)


def company_name_tokens(name: str) -> list[str]:
    """Lowercase alphanumeric tokens with legal suffixes (PT, Tbk, Inc, Ltd, LLC, Pte, GmbH...) removed."""
    raw = re.sub(r"[^a-z0-9]+", " ", str(name or "").lower().replace("&", " and "))
    return [t for t in raw.split() if t not in _LEGAL_TOKENS]


def company_names_match(a: str, b: str) -> bool:
    """Full normalized-name match: same tokens, same concatenation, or one name's tokens fully
    contained in the other's when the shorter one is still distinctive (not just 'Bank' / 'Group')."""
    ta, tb = company_name_tokens(a), company_name_tokens(b)
    if not ta or not tb:
        return False
    if ta == tb or "".join(ta) == "".join(tb):
        return True
    short, long_ = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    if not set(short) <= set(long_):
        return False
    distinctive = [t for t in short if t not in _GENERIC_TOKENS and len(t) >= 3]
    return bool(distinctive) and (len(short) >= 2 or len(distinctive[0]) >= 5)


def company_review_is_fresh(cached: dict[str, Any] | None, *, ttl_days: int = COMPANY_REVIEW_TTL_DAYS) -> bool:
    """True when a cached external company check is younger than the TTL (repeat checks are free)."""
    if not cached or not cached.get("has_external"):
        return False
    try:
        ts = datetime.datetime.fromisoformat(str(cached.get("checked_at") or "").replace("Z", "+00:00"))
    except ValueError:
        return False
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=datetime.timezone.utc)
    return datetime.datetime.now(datetime.timezone.utc) - ts < datetime.timedelta(days=ttl_days)


def clean_company_name(raw: str) -> str:
    s = re.sub(r"\s+", " ", str(raw or "")).strip(" -|·,;")
    return s


def normalize_company_key(company: str) -> str:
    cleaned = clean_company_name(company or "")
    s = re.sub(r"\b(pt\.?|cv\.?|tbk\.?|persero|indonesia|inc\.?|ltd\.?|llc|corp\.?|co\.?|group)\b", " ", cleaned.lower())
    key = re.sub(r"[^a-z0-9]", "", s)
    return key or re.sub(r"[^a-z0-9]", "", (company or "").lower())


# Global + Indonesian JD & Review Signal Rules (multi-region: US/EU/APAC/ID)
_JD_RED_PATTERNS: list[tuple[str, str, int]] = [
    (
        r"\btahan\s*ijazah\b|\bpenahanan\s*ijazah\b|\bjaminan\s*ijazah\b|\bwithhold\s*(diploma|certificate|passport)\b|\bsurrender\s*(passport|diploma)\b",
        "Document/diploma/passport withholding clause",
        32,
    ),
    (
        r"\bpenalti\s*(resign|keluar|kontrak)\b|\bdenda\s*(resign|kontrak)\b|\b(training|employment)\s*bond\b|\bclawback\s*penalty\b|\bliquidated\s*damages\b",
        "Resignation penalty / employment bond clause",
        25,
    ),
    (
        r"\bbiaya\s*(administrasi|pendaftaran|training|seragam|tes)\b|\btransfer\s*biaya\b|\b(registration|application|processing)\s*fee\b|\bpay\s*to\s*apply\b",
        "Warning: mentions upfront/application fee (potential scam)",
        40,
    ),
    (
        r"\blembur\s*tanpa\s*(upah|bayaran|gaji)\b|\btanpa\s*uang\s*lembur\b|\bunpaid\s*(overtime|training|trial)\b",
        "Unpaid overtime or unpaid trial work",
        18,
    ),
    (
        r"\bstandby\s*24\s*jam\b|\b24/7\s*on[\s-]*call\b|\bunlimited\s*overtime\b",
        "24/7 on-call / extreme hours expectation",
        14,
    ),
    (
        r"\bgaji\s*di\s*bawah\s*umr\b|\bcommission[\s-]*only\b|\bkomisi\s*only\b|\btanpa\s*gaji\s*pokok\b|\bno\s*base\s*salary\b",
        "Commission-only / no base salary",
        18,
    ),
]

_JD_GREEN_PATTERNS: list[tuple[str, str, int]] = [
    (
        r"\b(bpjs|asuransi\s*kesehatan|health\s*insurance|medical\s*(coverage|reimbursement)|dental|vision|401k|pension)\b",
        "Clear health / insurance / retirement benefits",
        8,
    ),
    (
        r"\b(remote|work\s*from\s*(home|anywhere)|wfh|wfa|hybrid|flexible\s*hours)\b",
        "Flexible work arrangement (Remote / Hybrid)",
        8,
    ),
    (
        r"\b(learning\s*budget|training\s*allowance|education\s*stipend|sertifikasi|mentorship|career\s*path)\b",
        "Learning budget / career growth support",
        7,
    ),
    (
        r"\b(thr|bonus\s*tahunan|performance\s*bonus|stock\s*options|equity|esop|rsu|paid\s*time\s*off|pto)\b",
        "Transparent bonus / equity / PTO package",
        6,
    ),
]

_SNIPPET_RED_PATTERNS: list[tuple[str, str, int]] = [
    (
        r"\bgaji\s*(sering\s*)?(telat|terlambat|tidak\s*dibayar|ditahan|dipotong)\b|\b(salary|pay|wages?)\s*(delay|delayed|late|unpaid|withheld)\b",
        "Public reports of delayed or unpaid salary",
        24,
    ),
    (
        r"\btahan\s*ijazah\b|\bpenahanan\s*ijazah\b|\bwithhold\s*(diploma|passport)\b",
        "Public reports of diploma/document withholding",
        26,
    ),
    (
        r"\b(toxic|toksik|micromanag\w*|abusive|hostile\s*work|severe\s*burnout)\b",
        "Public reviews mention toxic culture or micromanagement",
        16,
    ),
    (
        r"\b(penipuan|scam|fake\s*job|loker\s*palsu|bodong|fraudulent)\b",
        "Public warning regarding fake job / scam reports",
        35,
    ),
    (
        r"\b(turnover\s*tinggi|high\s*turnover|sering\s*phk|mass\s*layoffs?|frequent\s*layoffs?)\b",
        "High turnover or repeated layoffs reported",
        12,
    ),
    (
        r"\bpenalti\s*resign\b|\bdenda\s*keluar\b|\bemployment\s*bond\b",
        "Public reviews mention resignation penalty / bond",
        18,
    ),
]

_SNIPPET_GREEN_PATTERNS: list[tuple[str, str, int]] = [
    (
        r"\b(work[\s-]*life\s*balance\s*(bagus|baik|good|great|excellent)|lingkungan\s*(kerja\s*)?(nyaman|suportif|positif|sehat)|great\s*work[\s-]*life)\b",
        "Public reviews praise work-life balance & work environment",
        12,
    ),
    (
        r"\b(gaji\s*(kompetitif|tepat\s*waktu|bagus|sesuai)|competitive\s*(salary|pay|compensation)|great\s*benefits|good\s*benefits)\b",
        "Public reviews note competitive compensation / benefits",
        10,
    ),
    (
        r"\b(kultur\s*bagus|great\s*culture|supportive\s*(team|management|leadership)|rekan\s*kerja\s*baik)\b",
        "Supportive team & management culture noted",
        10,
    ),
]


def _utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def analyze_internal_company_signals(
    company: str,
    *,
    job_dict: dict[str, Any] | None = None,
    company_history_jobs: list[dict[str, Any]] | None = None,
) -> tuple[list[str], list[str], int]:
    """Layer 1 (instant, offline): scan JD, job intel, and user's own DB history for this company."""
    green: list[str] = []
    red: list[str] = []
    delta = 0

    j = job_dict or {}
    desc = str(j.get("description") or "")
    low_desc = desc.lower()
    if low_desc:
        for pat, msg, pen in _JD_RED_PATTERNS:
            if re.search(pat, low_desc):
                red.append(msg)
                delta -= pen
        for pat, msg, bonus in _JD_GREEN_PATTERNS:
            if re.search(pat, low_desc):
                green.append(msg)
                delta += bonus

    if str(j.get("salary") or "").strip():
        green.append(f"Gaji dicantumkan transparan ({str(j['salary']).strip()})")
        delta += 10

    wm = str(j.get("work_mode") or "").strip().lower()
    if wm in ("remote", "hybrid"):
        if not any("fleksibel" in g.lower() for g in green):
            green.append(f"Mode kerja jelas ({wm.capitalize()})")
            delta += 5

    # Inspect Job Intel JSON if available
    intel_raw = j.get("intel_json")
    if intel_raw:
        try:
            intel = json.loads(intel_raw) if isinstance(intel_raw, str) else intel_raw
            if isinstance(intel, dict):
                posted_days = int(intel.get("posted_days") or -1)
                if 0 <= posted_days <= 14:
                    green.append(f"Lowongan masih fresh ({posted_days} hari lalu)")
                    delta += 6
                elif posted_days >= 45:
                    red.append(f"Ghost Risk: lowongan sudah terbuka {posted_days} hari")
                    delta -= 14
                sigs = [str(s) for s in (intel.get("signals") or [])]
                if any("ghost" in s.lower() for s in sigs) and not any("Ghost Risk" in r for r in red):
                    red.append("Terdeteksi Ghost Risk pada Job Intel")
                    delta -= 12
        except Exception:
            pass

    # User's own historical interactions with this company
    hist = company_history_jobs or []
    if hist:
        interviews = sum(1 for h in hist if str(h.get("status") or "") in ("interview", "offer"))
        hr_replied = sum(
            1
            for h in hist
            if any(
                k in str(h.get("portal_stage") or "").lower()
                for k in ("gmail:", "interview", "chat", "shortlist", "viewed")
            )
        )
        now_dt = datetime.datetime.now(datetime.timezone.utc)
        ghosted = 0
        for h in hist:
            if str(h.get("status") or "") == "applied":
                ts = str(h.get("applied_at") or h.get("updated_at") or "").strip()
                if ts:
                    try:
                        dt = datetime.datetime.fromisoformat(ts.replace("Z", "+00:00"))
                        if dt.tzinfo is None:
                            dt = dt.replace(tzinfo=datetime.timezone.utc)
                        if (now_dt - dt).days >= 30:
                            ghosted += 1
                    except Exception:
                        pass
        if interviews > 0:
            green.append(f"Riwayat kamu: pernah dapat undangan Interview/Offer ({interviews}x)")
            delta += 12
        elif hr_replied > 0:
            green.append(f"Riwayat kamu: HR aktif merespons ({hr_replied}x)")
            delta += 6
        if ghosted >= 2:
            red.append(f"Riwayat kamu: {ghosted} lamaran sebelumnya di-ghosting >30 hari")
            delta -= 12

    return green, red, delta


def compute_company_verdict(
    company: str,
    *,
    sources: list[dict[str, Any]] | None = None,
    green_flags: list[str] | None = None,
    red_flags: list[str] | None = None,
    internal_delta: int = 0,
    salary_estimate: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Compute transparent 0-100 score and Green/Mixed/Red/Unknown verdict."""
    srcs = [s for s in (sources or []) if isinstance(s, dict)]
    greens = list(dict.fromkeys(g for g in (green_flags or []) if g))
    reds = list(dict.fromkeys(r for r in (red_flags or []) if r))

    rated_srcs = [s for s in srcs if s.get("rating") is not None]
    avg_rating: float | None = None
    total_reviews = sum(int(s.get("reviews") or 0) for s in srcs)
    if rated_srcs:
        weights = [max(1, int(s.get("reviews") or 1)) for s in rated_srcs]
        avg_rating = round(
            sum(float(s["rating"]) * w for s, w in zip(rated_srcs, weights)) / sum(weights),
            2,
        )

    # Scan external snippets for recurring red/green keywords
    ext_delta = 0
    combined_snips = " ".join(str(s.get("snippet") or "") for s in srcs).lower()
    if combined_snips:
        for pat, msg, pen in _SNIPPET_RED_PATTERNS:
            if re.search(pat, combined_snips) and msg not in reds:
                reds.append(msg)
                ext_delta -= pen
        for pat, msg, bonus in _SNIPPET_GREEN_PATTERNS:
            if re.search(pat, combined_snips) and msg not in greens:
                greens.append(msg)
                ext_delta += bonus

    has_external = bool(srcs)
    # Base score: derived from average star rating if available (3.0★ -> 60, 4.0★ -> 80, 2.0★ -> 40), else neutral 60
    base = int(round((avg_rating / 5.0) * 100)) if avg_rating is not None else 60
    if avg_rating is not None:
        if avg_rating >= 4.0:
            greens.insert(0, f"Rating publik tinggi ({avg_rating}★ dari {len(rated_srcs)} sumber)")
        elif avg_rating <= 2.8:
            reds.insert(0, f"Rating publik rendah ({avg_rating}★)")

    score = max(0, min(100, base + internal_delta + ext_delta))

    if not has_external and not greens and not reds:
        verdict = "unknown"
    elif score >= 70 and not any("scam" in r.lower() or "ijazah" in r.lower() for r in reds):
        verdict = "green"
    elif score <= 45 or any("scam" in r.lower() or "ijazah" in r.lower() for r in reds):
        verdict = "red"
    else:
        verdict = "mixed"

    # Derive salary estimate from external snippets if not already provided from DB
    sal_est = salary_estimate
    if not sal_est:
        for s in srcs:
            found_sal = _extract_salary_from_text(str(s.get("snippet") or ""))
            if found_sal:
                sal_est = {
                    "range": found_sal,
                    "source": str(s.get("name") or "Public review"),
                    "url": str(s.get("url") or ""),
                }
                break

    return {
        "company": clean_company_name(company) or company,
        "company_key": normalize_company_key(company),
        "verdict": verdict,
        "score": score,
        "rating": avg_rating,
        "review_count": total_reviews,
        "salary_estimate": sal_est or None,
        "sources": srcs[:6],
        "green_flags": greens[:8],
        "red_flags": reds[:8],
        "has_external": has_external,
        "checked_at": _utc_now(),
    }


def _extract_salary_from_text(text: str) -> str:
    """Extract a real salary range or figure from public snippets (multi-currency: IDR/Rp, USD/$, SGD, MYR, EUR, GBP)."""
    s = str(text or "")
    patterns = [
        r"(?:Rp\.?|IDR)\s*\d[\d\.,]*(?:\s*(?:jt|juta|rb|k|m))?\s*(?:[-–—~]|s/d|sampai|to)\s*(?:Rp\.?|IDR)?\s*\d[\d\.,]*(?:\s*(?:jt|juta|rb|k|m))?",
        r"(?:Rp\.?|IDR)\s*\d[\d\.,]*\s*(?:jt|juta|million)\b",
        r"(?:USD|US\$|\$|SGD|S\$|MYR|RM|EUR|€|GBP|£|AUD)\s*\d[\d\.,]*\s*[kKmM]?\s*(?:[-–—~]|to)\s*(?:USD|US\$|\$|SGD|S\$|MYR|RM|EUR|€|GBP|£|AUD)?\s*\d[\d\.,]*\s*[kKmM]?",
    ]
    for pat in patterns:
        m = re.search(pat, s, re.I)
        if m:
            found = re.sub(r"\s+", " ", m.group(0)).strip()
            if len(found) >= 5:
                return found[:48]
    return ""


def _extract_rating_from_text(text: str) -> tuple[float | None, int]:
    """Extract star rating (1.0 - 5.0) and optional review count from a snippet or card text."""
    s = str(text or "")
    rating: float | None = None
    m = re.search(r"\b([1-4]\.[0-9]|5\.0)\s*(?:/\s*5|out of 5|stars?|bintang|★)", s, re.I)
    if not m:
        m = re.search(r"(?:rating|nilai|skor)\s*[:\-]?\s*([1-4]\.[0-9]|5\.0)\b", s, re.I)
    if m:
        try:
            val = float(m.group(1))
            if 1.0 <= val <= 5.0:
                rating = round(val, 1)
        except Exception:
            pass

    reviews = 0
    rm = re.search(r"(\d[\d,\.]*)\s*(?:\+?\s*)?(?:reviews?|ulasan)\b", s, re.I)
    if rm:
        try:
            reviews = int(re.sub(r"[^\d]", "", rm.group(1)) or 0)
        except Exception:
            pass
    return rating, reviews


_BREAKDOWN_KEYS = {
    "worklifebalance": "Work/life balance",
    "careerdevelopment": "Career development",
    "careeropportunities": "Career opportunities",
    "benefitsandperks": "Benefits & perks",
    "compensationandbenefits": "Compensation & benefits",
    "management": "Management",
    "seniormanagement": "Senior management",
    "workingenvironment": "Working environment",
    "cultureandvalues": "Culture & values",
    "diversity": "Diversity",
    "diversityandinclusion": "Diversity & inclusion",
}


def _as_rating(v: Any) -> float | None:
    from .platforms.intel import _num

    n = _num(v)
    return round(float(n), 2) if n is not None and 0 < float(n) <= 5 else None


def read_company_profile(blobs: list[Any], ld_blocks: list[str] | None = None, url: str = "") -> dict[str, Any]:
    """Company facts from a company page's embedded JSON + ld+json (defensive key walk).

    Keys: rating, review_count, recommend_pct, rating_breakdown{label: 0-5}, size, industry,
    headquarters, founded, employee_count, url. Verified on Kalibrr (industry/verified/url);
    JobStreet/Glints/LinkedIn company pages could not be fetched from the dev box.
    """
    from .platforms.intel import _company_size, _label, _num, iter_dicts, parse_blobs

    roots = parse_blobs(blobs)
    for raw in ld_blocks or []:
        try:
            roots.append(json.loads(raw))
        except Exception:
            continue
    prof: dict[str, Any] = {}
    breakdown: dict[str, float] = {}

    def put(key: str, val: Any) -> None:
        if val not in (None, "", [], {}) and key not in prof:
            prof[key] = val

    for root in roots:
        for d in iter_dicts(root):
            for k, v in d.items():
                lk = str(k).lower()
                if lk in _BREAKDOWN_KEYS:
                    r = _as_rating(v)
                    if r is not None:
                        breakdown.setdefault(_BREAKDOWN_KEYS[lk], r)
                elif lk in ("overallrating", "averagerating", "ratingvalue", "companyrating"):
                    put("rating", _as_rating(v))
                elif lk in ("numberofreviews", "reviewcount", "reviewscount", "totalreviews", "ratingcount"):
                    n = _num(v)
                    put("review_count", int(n) if isinstance(n, (int, float)) and n >= 0 else None)
                elif lk in ("percentrecommended", "recommendedpercentage", "recommendpercentage", "recommendtofriend"):
                    n = _num(v)
                    put("recommend_pct", n if isinstance(n, (int, float)) and 0 <= n <= 100 else None)
                elif lk in ("companysize", "staffcountrange", "employeecountrange", "size"):
                    sz = _company_size(v)
                    put("size", sz if re.search(r"\d", sz or "") and len(sz) <= 40 else None)
                elif lk in ("staffcount", "employeecount", "numberofemployees"):
                    n = _num(v)
                    if isinstance(v, dict) and n is None:
                        sz = _company_size({"start": v.get("minValue"), "end": v.get("maxValue")})
                        put("size", sz if re.search(r"\d", sz) else None)
                    put("employee_count", int(n) if isinstance(n, (int, float)) and n > 0 else None)
                elif lk in ("industry", "industries", "sector"):
                    lab = _label(v)
                    put("industry", lab[:80] if lab and not lab.startswith("urn:") else None)
                elif lk in ("headquarters", "headquarter", "primarylocation"):
                    if isinstance(v, dict):
                        lab = ", ".join(str(v.get(x)) for x in ("city", "geographicArea", "country") if v.get(x)) or _label(v)
                    else:
                        lab = _label(v)
                    put("headquarters", lab[:80] or None)
                elif lk in ("founded", "yearfounded", "foundedon", "foundingyear", "foundingdate"):
                    yv = _num(v.get("year")) if isinstance(v, dict) else _num(str(v)[:4])
                    put("founded", int(yv) if isinstance(yv, (int, float)) and 1800 <= yv <= 2100 else None)
    if breakdown:
        prof["rating_breakdown"] = breakdown
    if prof and url:
        prof["url"] = url
    return prof


_COMPANY_PAGE_JS = """() => {
  const lds = [...document.querySelectorAll('script[type="application/ld+json"]')].map(s => s.textContent || '').slice(0, 6);
  return { lds, body: (document.body ? document.body.innerText : '').slice(0, 4000) };
}"""


def _read_company_page(page: Any, url: str) -> dict[str, Any]:
    """Open a company page (same portal) and read its embedded data. {} on blocker/login wall."""
    from .platforms.base import detect_blocker
    from .platforms.intel import _BLOBS_JS

    try:
        page.goto(url, wait_until="domcontentloaded", timeout=18000)
        try:
            page.wait_for_selector("#__NEXT_DATA__, script[type='application/ld+json'], code, main", state="attached", timeout=6000)
        except Exception:
            pass
        if detect_blocker(page):
            return {}
        raw = page.evaluate(_BLOBS_JS) or {}
        extra = page.evaluate(_COMPANY_PAGE_JS) or {}
        blobs = [tuple(b) for b in (raw.get("blobs") or []) if isinstance(b, (list, tuple)) and len(b) == 2]
        prof = read_company_profile(blobs, list(extra.get("lds") or []), url)
        if "rating" not in prof:
            rating, reviews = _extract_rating_from_text(str(extra.get("body") or ""))
            if rating is not None:
                prof["rating"] = rating
                if reviews:
                    prof.setdefault("review_count", reviews)
        return prof
    except Exception:
        return {}


def _scrape_jobstreet_company_review(page: Any, company: str) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """Find the company on JobStreet (full normalized-name match), then read its profile page."""
    clean = clean_company_name(company)
    if not clean or len(clean) < 2:
        return None, {}
    q = urllib.parse.quote(clean)
    url = f"https://id.jobstreet.com/id/companies?keyword={q}"
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=18000)
        try:
            page.wait_for_selector('a[href*="/companies/"]', state="attached", timeout=6000)
        except Exception:
            return None, {}
        cards = page.evaluate(
            """() => {
                const out = [];
                for (const a of document.querySelectorAll('a[href*="/companies/"]')) {
                    const href = a.getAttribute('href') || '';
                    const box = a.closest('article, section, li, div[data-testid]') || a;
                    const txt = (box.innerText || a.innerText || '').trim();
                    if (!txt) continue;
                    out.push({
                        href: href.startsWith('http') ? href : ('https://id.jobstreet.com' + href),
                        name: (a.innerText || txt).trim().split('\n')[0].slice(0, 120),
                        text: txt.slice(0, 600),
                    });
                    if (out.length >= 30) break;
                }
                return out;
            }"""
        ) or []
        card = next((c for c in cards if company_names_match(str(c.get("name") or ""), clean)), None)
        if not card:
            return None, {}
        rating, reviews = _extract_rating_from_text(card["text"])
        src = {
            "name": "JobStreet Reviews",
            "rating": rating,
            "reviews": reviews,
            "url": str(card["href"]),
            "snippet": re.sub(r"\s+", " ", str(card["text"]))[:260],
        }
        prof = _read_company_page(page, str(card["href"]))
        if prof.get("rating") is not None:
            src["rating"] = prof["rating"]
            src["reviews"] = int(prof.get("review_count") or reviews or 0)
        if prof:
            prof["source"] = "JobStreet"
        return src, prof
    except Exception:
        return None, {}


def _portal_company_url(company_url: str) -> str:
    """Company page URL worth opening (same-portal company profile), else ''."""
    u = str(company_url or "").split("?")[0]
    if re.match(r"https://(?:[a-z]+\.)?(glints\.com|kalibrr\.[a-z.]+|jobstreet\.com|dealls\.com)/", u):
        return u
    m = re.match(r"(https://www\.linkedin\.com/company/[^/]+)", u)
    return f"{m.group(1)}/about/" if m else ""


def _scrape_public_web_reviews(page: Any, company: str) -> list[dict[str, Any]]:
    """Query public DuckDuckGo HTML results (no CAPTCHA, no API key) for Glassdoor/Indeed/forum reviews."""
    clean = clean_company_name(company)
    if not clean or len(clean) < 2:
        return []
    query = f'"{clean}" (glassdoor OR indeed OR blind OR kununu OR ambitionbox OR jobstreet OR reddit OR review)'
    url = f"https://html.duckduckgo.com/html/?q={urllib.parse.quote(query)}"
    out: list[dict[str, Any]] = []
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=18000)
        try:
            page.wait_for_selector(".result, .no-results", state="attached", timeout=6000)
        except Exception:
            pass
        items = page.evaluate(
            """() => {
                const res = [];
                document.querySelectorAll('.result').forEach(el => {
                    const a = el.querySelector('a.result__a');
                    const sn = el.querySelector('.result__snippet');
                    if (!a) return;
                    res.push({
                        title: (a.innerText || '').trim(),
                        href: a.getAttribute('href') || '',
                        snippet: (sn ? sn.innerText : '').trim(),
                    });
                });
                return res.slice(0, 8);
            }"""
        ) or []
        seen_domains: set[str] = set()
        for it in items:
            href = str(it.get("href") or "")
            if "uddg=" in href:
                try:
                    qs = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
                    if qs.get("uddg"):
                        href = qs["uddg"][0]
                except Exception:
                    pass
            if not href.startswith("http"):
                continue
            dom = urllib.parse.urlparse(href).netloc.lower().replace("www.", "")
            if not dom or dom in seen_domains:
                continue
            title = str(it.get("title") or "")
            snippet = str(it.get("snippet") or "")
            blob = f"{title} {snippet}"
            # Keep relevant review / rating / community discussion results
            if not any(
                k in dom or k in blob.lower()
                for k in ("glassdoor", "indeed", "jobstreet", "jobplanet", "teamblind", "blind", "kununu", "ambitionbox", "trustpilot", "comparably", "reddit", "kaskus", "quora", "review", "ulasan", "salary", "culture", "gaji", "ijazah", "toxic")
            ):
                continue
            seen_domains.add(dom)
            rating, reviews = _extract_rating_from_text(blob)
            label = (
                "Glassdoor"
                if "glassdoor" in dom
                else "Indeed"
                if "indeed" in dom
                else "JobStreet"
                if "jobstreet" in dom
                else "Blind"
                if "teamblind" in dom
                else "Kununu"
                if "kununu" in dom
                else "AmbitionBox"
                if "ambitionbox" in dom
                else "Trustpilot"
                if "trustpilot" in dom
                else "Reddit"
                if "reddit" in dom
                else dom
            )
            out.append(
                {
                    "name": label,
                    "rating": rating,
                    "reviews": reviews,
                    "url": href,
                    "snippet": re.sub(r"\s+", " ", snippet or title)[:240],
                }
            )
            if len(out) >= 4:
                break
    except Exception:
        pass
    return out


def fetch_company_reviews(
    page: Any,
    company: str,
    *,
    job_dict: dict[str, Any] | None = None,
    company_history_jobs: list[dict[str, Any]] | None = None,
    company_url: str = "",
) -> dict[str, Any]:
    """Run full Layer 1 + Layer 2 Company Due Diligence using an open Playwright page.

    Result gains "profile" (see read_company_profile) when a company page could be read.
    """
    greens, reds, internal_delta = analyze_internal_company_signals(
        company, job_dict=job_dict, company_history_jobs=company_history_jobs
    )
    sources: list[dict[str, Any]] = []
    profile: dict[str, Any] = {}
    if page is not None:
        portal_url = _portal_company_url(company_url)
        if portal_url:
            # LinkedIn company pages only yield data when the user's session is logged in;
            # _read_company_page returns {} on the authwall.
            profile = _read_company_page(page, portal_url)
            if profile:
                profile["source"] = urllib.parse.urlparse(portal_url).netloc.replace("www.", "")
                if profile.get("rating") is not None:
                    sources.append(
                        {
                            "name": f"{profile['source']} company page",
                            "rating": profile["rating"],
                            "reviews": int(profile.get("review_count") or 0),
                            "url": portal_url,
                            "snippet": "",
                        }
                    )
        js_src, js_prof = _scrape_jobstreet_company_review(page, company)
        if js_src:
            sources.append(js_src)
        for k, v in js_prof.items():
            profile.setdefault(k, v)
        web_srcs = _scrape_public_web_reviews(page, company)
        for ws in web_srcs:
            if not any(s.get("url") == ws.get("url") for s in sources):
                sources.append(ws)
    sal_est: dict[str, str] | None = None
    for h in (company_history_jobs or []):
        hs = str(h.get("salary") or "").strip()
        if hs:
            sal_est = {"range": hs, "source": f"Other listing ({str(h.get('title') or 'same company')[:36]})", "url": ""}
            break
    res = compute_company_verdict(
        company,
        sources=sources,
        green_flags=greens,
        red_flags=reds,
        internal_delta=internal_delta,
        salary_estimate=sal_est,
    )
    if profile:
        res["profile"] = profile
    return res
