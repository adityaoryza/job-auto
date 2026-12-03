"""Deep job intel: per-platform readers of data the job page itself already ships to the browser.

Layered on top of base.extract_page_intel (kept as the fallback). Sources, all passive:
  - embedded state in the HTML (__NEXT_DATA__, window.SEEK_REDUX_DATA, __APOLLO_STATE__,
    window._initialData, LinkedIn <code> JSON blobs),
  - same-site JSON responses the page's own scripts fetch while it loads (page.on('response')),
  - documented public APIs: RemoteOK /api, Greenhouse / Lever / Ashby public job-board APIs.
No private API calls, no evasion. New keys are documented in base.py (intel payload table).

Verified against real public pages (fixtures in tests/fixtures): Dealls, Kalibrr, RemoteOK,
Greenhouse, Lever, Ashby. JobStreet, Glints, LinkedIn and Indeed could not be fetched from the dev
box (Cloudflare / login walls): those readers walk the JSON for known key names and tolerate absence.
"""
from __future__ import annotations

import datetime as _dt
import html as _html
import json
import re
import threading
import time
import urllib.request
from collections import OrderedDict
from typing import TYPE_CHECKING, Any, Callable, Iterator
from urllib.parse import urlparse

from .base import classify_intel_signal, detect_blocker, extract_page_intel

if TYPE_CHECKING:
    from playwright.sync_api import Page

# Something useful is on the page once one of these exists (SSR data, JD container, LinkedIn blob).
INTEL_READY_SELECTOR = ", ".join(
    (
        "script[type='application/ld+json']",
        "#__NEXT_DATA__",
        ".jobs-description__content",
        "#job-details",
        "[data-automation='jobAdDetails']",
        "#jobDescriptionText",
        "code[id^='bpr-guid']",
    )
)

# SPA job pages where embedded data lands before the JD is rendered: wait for the JD itself.
_JD_READY_SELECTORS = {
    "linkedin": ".jobs-description__content, #job-details, .show-more-less-html__markup, .description__text",
    "jobstreet": "[data-automation='jobAdDetails']",
    "indeed": "#jobDescriptionText",
}

_STATE_MARKERS = (
    "SEEK_REDUX_DATA",
    "__APOLLO_STATE__",
    "_initialData",
    'providerData["mosaic-provider-jobcards"]',
    "__INITIAL_STATE__",
)

_BLOBS_JS = """() => {
  const out = []; let total = 0; const LIMIT = 4000000;
  const push = (kind, t) => { if (!t || total + t.length > LIMIT) return; total += t.length; out.push([kind, t]); };
  const nd = document.getElementById('__NEXT_DATA__');
  if (nd) push('next', nd.textContent || '');
  const markers = /SEEK_REDUX_DATA|__APOLLO_STATE__|_initialData|mosaic-provider-jobcards|__INITIAL_STATE__/;
  for (const s of document.querySelectorAll('script:not([src])')) {
    if (s.id === '__NEXT_DATA__' || s.type === 'application/ld+json') continue;
    const t = s.textContent || '';
    if (t.length > 60 && markers.test(t.slice(0, 4000))) push('script', t);
  }
  for (const c of document.querySelectorAll('code')) {
    const t = (c.textContent || '').trim();
    if (t.length > 40 && t[0] === '{' && /listedAt|JobPosting|jobPosting|staffCount/.test(t)) push('code', t);
  }
  let companyUrl = '';
  const ca = document.querySelector(
    'a[data-automation="advertiser-name"], a[href*="/companies/"], a[href*="/company/"], a[href*="/c/"][href$="/jobs"], a[href*="/cmp/"]'
  );
  if (ca && ca.href) companyUrl = ca.href.split('?')[0];
  return { blobs: out, companyUrl };
}"""


# ----------------------------------------------------------------------------------------------
# Small JSON / date helpers
# ----------------------------------------------------------------------------------------------


# UI string tables / SEO blocks: their keys ("industry", "size"...) are labels, not data.
_SKIP_SUBTREES = frozenset(("_nextI18Next", "initialI18nStore", "i18n", "translations", "messages", "footerMetadata", "seoConfig"))


def iter_dicts(obj: Any, *, max_nodes: int = 250000) -> Iterator[dict[str, Any]]:
    """Breadth-first walk yielding every dict (top-level first, bounded, i18n tables skipped)."""
    queue: list[Any] = [obj]
    seen = 0
    while queue and seen < max_nodes:
        cur = queue.pop(0)
        seen += 1
        if isinstance(cur, dict):
            yield cur
            queue.extend(v for k, v in cur.items() if isinstance(v, (dict, list)) and k not in _SKIP_SUBTREES)
        elif isinstance(cur, list):
            queue.extend(v for v in cur if isinstance(v, (dict, list)))


def _get(d: Any, *path: Any) -> Any:
    for key in path:
        if isinstance(d, dict):
            d = d.get(key)
        elif isinstance(d, list) and isinstance(key, int) and -len(d) <= key < len(d):
            d = d[key]
        else:
            return None
    return d


def _first(d: dict[str, Any], *keys: str) -> Any:
    for k in keys:
        v = d.get(k)
        if v not in (None, "", [], {}):
            return v
    return None


def _label(v: Any) -> str:
    """String value of a scalar or of a {label|name|text|description|localizedName} object."""
    if isinstance(v, dict):
        v = _first(v, "label", "displayText", "localizedName", "name", "text", "description", "value")
    if isinstance(v, list):
        return ", ".join(x for x in (_label(i) for i in v) if x)
    return "" if v is None or isinstance(v, (dict, bool)) else str(v).strip()


def _num(v: Any) -> float | None:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, dict):
        v = _first(v, "value", "count", "amount")
    try:
        f = float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return None
    return int(f) if f.is_integer() else f


def to_datetime(v: Any) -> _dt.datetime | None:
    """Parse ISO strings, epoch seconds or epoch milliseconds into an aware UTC datetime."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, dict):
        v = _first(v, "dateTimeUtc", "dateTime", "value", "date")
    if isinstance(v, (int, float)):
        if v <= 0:
            return None
        sec = v / 1000.0 if v > 1e11 else float(v)
        return _dt.datetime.fromtimestamp(sec, tz=_dt.timezone.utc)
    s = str(v).strip()
    if s.isdigit():
        return to_datetime(int(s))
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2}))?)?[^+\-Z]*(Z|[+-]\d{2}:?\d{2})?", s)
    if not m:
        return None
    y, mo, d, hh, mm, ss, tz = m.groups()
    try:
        out = _dt.datetime(int(y), int(mo), int(d), int(hh or 0), int(mm or 0), int(ss or 0), tzinfo=_dt.timezone.utc)
    except ValueError:
        return None
    if tz and tz != "Z":
        sign = 1 if tz[0] == "+" else -1
        digits = tz[1:].replace(":", "")
        out -= sign * _dt.timedelta(hours=int(digits[:2]), minutes=int(digits[2:4] or 0))
    return out


def _iso_date(v: Any) -> str:
    d = to_datetime(v)
    return d.date().isoformat() if d else ""


def _iso_dt(v: Any) -> str:
    d = to_datetime(v)
    return d.isoformat(timespec="seconds") if d else ""


def _pretty_enum(v: Any) -> str:
    """'fullTime' / 'FULL_TIME' / 'full-time' -> 'Full time'."""
    raw = _label(v)
    words = re.sub(r"([a-z])([A-Z])", r"\1 \2", raw).replace("_", " ").replace("-", " ").split()
    return " ".join(words).capitalize() if words else ""


def _workplace(v: Any) -> str:
    low = _label(v).lower().replace("_", "").replace("-", "").replace(" ", "")
    if not low:
        return ""
    if "remote" in low or low in ("wfh", "workfromhome", "2"):
        return "Remote"
    if "hybrid" in low or low == "3":
        return "Hybrid"
    if "onsite" in low or "office" in low or low in ("wfo", "1"):
        return "On-site"
    return _label(v)[:24]


def _company_size(v: Any) -> str:
    if isinstance(v, dict):
        lo, hi = _num(_first(v, "start", "min", "from")), _num(_first(v, "end", "max", "to"))
        if lo is not None and hi is not None:
            return f"{lo}-{hi}"
        if lo is not None:
            return f"{lo}+"
        return _label(v)
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return str(v)
    return _label(v)


def _clean(d: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in d.items() if v not in (None, "", [], {})}


# ----------------------------------------------------------------------------------------------
# Blob extraction (browser JS above; Python mirror for fixtures/tests)
# ----------------------------------------------------------------------------------------------


def blobs_from_html(html_text: str) -> list[tuple[str, str]]:
    """Same selection as _BLOBS_JS, from raw HTML (used by tests)."""
    out: list[tuple[str, str]] = []
    m = re.search(r'<script[^>]*id="__NEXT_DATA__"[^>]*>(.*?)</script>', html_text, re.S)
    if m:
        out.append(("next", m.group(1)))
    for sm in re.finditer(r"<script(?![^>]*\bsrc=)([^>]*)>(.*?)</script>", html_text, re.S):
        attrs, body = sm.group(1), sm.group(2)
        if "__NEXT_DATA__" in attrs or "ld+json" in attrs:
            continue
        if len(body) > 60 and any(mk in body[:4000] for mk in ("SEEK_REDUX_DATA", "__APOLLO_STATE__", "_initialData", "mosaic-provider-jobcards", "__INITIAL_STATE__")):
            out.append(("script", body))
    for cm in re.finditer(r"<code[^>]*>(.*?)</code>", html_text, re.S):
        body = _html.unescape(cm.group(1)).strip()
        if len(body) > 40 and body.startswith("{") and re.search(r"listedAt|JobPosting|jobPosting|staffCount", body):
            out.append(("code", body))
    return out


def ld_json_from_html(html_text: str) -> list[str]:
    return [m.group(1) for m in re.finditer(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', html_text, re.S)]


def _decode_after(text: str, marker: str) -> Any:
    idx = text.find(marker)
    if idx < 0:
        return None
    start = text.find("{", idx + len(marker))
    if start < 0 or start - idx > len(marker) + 40:
        return None
    chunk = text[start:]
    dec = json.JSONDecoder()
    for candidate in (chunk, re.sub(r"(?<=[:\[,])\s*undefined\b", "null", chunk)):
        try:
            return dec.raw_decode(candidate)[0]
        except ValueError:
            continue
    return None


def parse_blobs(blobs: list[tuple[str, str]] | list[list[str]]) -> list[Any]:
    """Decode extracted blobs into JSON roots (skips anything that doesn't parse)."""
    roots: list[Any] = []
    for kind, text in blobs:
        if kind in ("next", "code"):
            try:
                roots.append(json.loads(text))
            except ValueError:
                continue
        else:
            for marker in _STATE_MARKERS:
                obj = _decode_after(text, marker)
                if obj is not None:
                    roots.append(obj)
    return roots


# ----------------------------------------------------------------------------------------------
# Per-platform readers. Each returns a dict of deep keys (see base.py table); {} when nothing found.
# ----------------------------------------------------------------------------------------------


def detect_platform(url: str) -> str:
    host = (urlparse(url or "").hostname or "").lower()
    for key, marks in (
        ("linkedin", ("linkedin.com",)),
        ("jobstreet", ("jobstreet.", "seek.com", "jobsdb.")),
        ("glints", ("glints.com",)),
        ("kalibrr", ("kalibrr.",)),
        ("dealls", ("dealls.com",)),
        ("indeed", ("indeed.",)),
        ("remoteok", ("remoteok.",)),
        ("greenhouse", ("greenhouse.io",)),
        ("lever", ("lever.co",)),
        ("ashby", ("ashbyhq.com",)),
    ):
        if any(mk in host for mk in marks):
            return key
    return ""


def read_dealls(roots: list[Any], url: str = "") -> dict[str, Any]:
    """Dealls Next.js react-query state (verified on a public job page)."""
    job = None
    for root in roots:
        for d in iter_dicts(root):
            qh = d.get("queryHash")
            if isinstance(qh, str) and "/job/slug" in qh:
                job = _get(d, "state", "data")
                break
        if job:
            break
    if not isinstance(job, dict):
        return {}
    sal = job.get("salaryRange") if isinstance(job.get("salaryRange"), dict) else {}
    comp = job.get("company") if isinstance(job.get("company"), dict) else {}
    out = {
        "applicants_num": _num(job.get("applicantCount")) or _num(_get(job, "stats", "applicantCount")),
        "views": _num(_get(job, "stats", "viewCount")),
        "listed_at": _iso_date(job.get("publishedAt")),
        "original_listed_at": _iso_date(job.get("createdAt")),
        "updated_at": _iso_date(job.get("updatedAtByEmployer") or job.get("latestUpdatedAt")),
        "recruiter_last_active": _iso_dt(job.get("lastActivelyHiringAt")),
        "urgently_hiring": True if job.get("urgentlyNeeded") is True else None,
        "workplace_type": _workplace(job.get("workplaceType")),
        "employment_type": ", ".join(_pretty_enum(x) for x in job.get("employmentTypes") or [] if x),
        "salary_min": _num(sal.get("start")),
        "salary_max": _num(sal.get("end")),
        "salary_currency": "IDR" if sal else "",
        "salary_period": "month" if sal else "",
        "job_status": "closed" if job.get("closed") is True else str(job.get("status") or ""),
        "company_size": _company_size(comp.get("size")),
        "company_industry": _label(comp.get("sector")),
        "company_verified": comp.get("verified") if isinstance(comp.get("verified"), bool) else None,
        "company_url": f"https://dealls.com/karir/{comp['slug']}" if comp.get("slug") else "",
    }
    return _clean(out)


_KALIBRR_LEVELS = {
    100: "Internship / OJT",
    200: "Entry level / Junior",
    300: "Associate / Supervisor",
    400: "Mid-Senior / Manager",
    500: "Director / Executive",
}


def read_kalibrr(roots: list[Any], url: str = "") -> dict[str, Any]:
    """Kalibrr Next.js pageProps.job (verified on a public job page)."""
    job = None
    for root in roots:
        cand = _get(root, "props", "pageProps", "job")
        if isinstance(cand, dict):
            job = cand
            break
    if not job:
        return {}
    comp = job.get("company") if isinstance(job.get("company"), dict) else {}
    level = _num(job.get("workExperience"))
    wfh, hybrid = job.get("isWorkFromHome"), job.get("isHybrid")
    out = {
        "listed_at": _iso_date(job.get("activationDate") or job.get("createdAt")),
        "updated_at": _iso_date(job.get("updatedAt")),
        "expires_at": _iso_date(job.get("applicationEndDate")),
        "recruiter_last_active": _iso_dt(comp.get("recruiterLastActive") or job.get("esRecruiterLastSeen")),
        # 0 means "no data yet" on fresh listings, not "never responds".
        "employer_response_rate": round(float(job["responseRate"]), 1) if (_num(job.get("responseRate")) or 0) > 0 else None,
        "salary_min": _num(job.get("baseSalary")),
        "salary_max": _num(job.get("maximumSalary")),
        "salary_currency": str(job.get("salaryCurrency") or ""),
        "salary_period": str(job.get("salaryInterval") or ""),
        "salary_visible": job.get("salaryShown") if isinstance(job.get("salaryShown"), bool) and job.get("baseSalary") else None,
        "employment_type": _label(job.get("tenure")),
        "workplace_type": "Remote" if wfh is True else ("Hybrid" if hybrid is True else ("On-site" if wfh is False else "")),
        "seniority": _KALIBRR_LEVELS.get(int(level)) if isinstance(level, int) else "",
        "education": "Bachelor's degree" if _num(job.get("educationLevelMin") or job.get("educationLevel")) == 550 else "",
        "openings": _num(job.get("numberOfOpenings")),
        "job_status": "active" if job.get("active") is True else ("closed" if job.get("active") is False else ""),
        "company_industry": _label(comp.get("industry")),
        "company_verified": comp.get("verified") if isinstance(comp.get("verified"), bool) else None,
        "company_url": f"https://www.kalibrr.com/id-ID/c/{comp['code']}/jobs" if comp.get("code") else "",
    }
    return _clean(out)


def _apollo_resolve(store: dict[str, Any], v: Any) -> Any:
    if isinstance(v, dict):
        ref = v.get("__ref") or (v.get("id") if v.get("type") == "id" else None)
        if isinstance(ref, str) and ref in store:
            return store[ref]
    return v


def read_glints(roots: list[Any], url: str = "") -> dict[str, Any]:
    """Glints Next.js + Apollo cache. UNVERIFIED (Cloudflare from dev box): defensive key walk."""
    url_id = (urlparse(url).path.rstrip("/").split("/") or [""])[-1]
    store: dict[str, Any] = {}
    job: dict[str, Any] | None = None
    for root in roots:
        for d in iter_dicts(root):
            for k, v in d.items():
                if isinstance(k, str) and ":" in k and isinstance(v, dict):
                    store[k] = v
    candidates = [v for k, v in store.items() if k.startswith("Job:")]
    for root in roots:
        candidates.extend(d for d in iter_dicts(root) if d.get("__typename") == "Job" or ("salaries" in d and "title" in d))
    for c in candidates:
        if url_id and str(c.get("id") or "") == url_id:
            job = c
            break
    if job is None and candidates:
        job = candidates[0]
    if not job:
        return {}
    sal_list = _apollo_resolve(store, job.get("salaries")) or []
    sal = _apollo_resolve(store, sal_list[0]) if isinstance(sal_list, list) and sal_list else {}
    sal = sal if isinstance(sal, dict) else {}
    comp = _apollo_resolve(store, job.get("company"))
    comp = comp if isinstance(comp, dict) else {}
    show = job.get("shouldShowSalary")
    out = {
        "listed_at": _iso_date(_first(job, "createdAt", "publishedAt")),
        "updated_at": _iso_date(job.get("updatedAt")),
        "expires_at": _iso_date(_first(job, "expiryDate", "closedAt")),
        "employment_type": _pretty_enum(job.get("type")),
        "workplace_type": _workplace(_first(job, "workArrangementOption", "workArrangement")),
        "min_experience_years": _num(job.get("minYearsOfExperience")),
        "education": _label(job.get("educationLevel")).replace("_", " ").title(),
        "salary_min": _num(_first(sal, "minAmount", "min")),
        "salary_max": _num(_first(sal, "maxAmount", "max")),
        "salary_currency": _label(_first(sal, "CurrencyCode", "currencyCode", "currency")),
        "salary_period": _label(sal.get("salaryMode")).lower(),
        "salary_visible": show if isinstance(show, bool) and sal else None,
        "applicants_num": _num(_first(job, "applicantCount", "applicationCount", "numberOfApplicants")),
        "recruiter_last_active": _iso_dt(_first(job, "lastActiveAt", "recruiterLastActiveAt", "hiringManagerLastActiveAt")),
        "job_status": _label(job.get("status")).lower(),
        "company_size": _company_size(_first(comp, "size", "companySize")),
        "company_industry": _label(_apollo_resolve(store, comp.get("industry"))),
        "company_verified": comp.get("isVerified") if isinstance(comp.get("isVerified"), bool) else None,
    }
    return _clean(out)


def read_jobstreet(roots: list[Any], url: str = "") -> dict[str, Any]:
    """SEEK / JobStreet window.SEEK_REDUX_DATA. UNVERIFIED (Cloudflare from dev box): defensive."""
    job = None
    profile: dict[str, Any] = {}
    for root in roots:
        cand = _get(root, "jobdetails", "result", "job")
        if isinstance(cand, dict):
            job = cand
            profile = _get(root, "jobdetails", "result", "companyProfile") or {}
            break
    if job is None:
        for root in roots:
            for d in iter_dicts(root):
                if "advertiser" in d and "listedAt" in d:
                    job = d
                    break
            if job:
                break
    if not job:
        return {}
    classes = job.get("classifications") or []
    cls = ""
    if isinstance(classes, list) and classes and isinstance(classes[0], dict):
        cls = " > ".join(x for x in (_label(classes[0].get("classification") or classes[0].get("label")), _label(classes[0].get("subClassification"))) if x)
    overview = profile.get("overview") if isinstance(profile, dict) else {}
    overview = overview if isinstance(overview, dict) else {}
    rating = _get(profile, "reviewsSummary", "overallRating") or {}
    out = {
        "listed_at": _iso_date(job.get("listedAt")),
        "expires_at": _iso_date(job.get("expiresAt")),
        "salary_text": _label(job.get("salary")),
        "employment_type": _label(_first(job, "workTypes", "workType")),
        "workplace_type": _workplace(_first(job, "workArrangements", "workArrangement")),
        "classification": cls,
        "advertiser": _label(job.get("advertiser")),
        "applicants_num": _num(_first(job, "applicantCount", "applicationVolume")),
        "job_status": "expired" if job.get("isExpired") is True else str(job.get("status") or "").lower(),
        "company_size": _label(_get(overview, "size")),
        "company_industry": _label(overview.get("industry")),
        "company_rating": _num(_get(rating, "value")),
        "company_review_count": _num(_get(rating, "numberOfReviews")),
    }
    return _clean(out)


def _profile_name(d: dict[str, Any]) -> str:
    return " ".join(str(d.get(k) or "").strip() for k in ("firstName", "lastName")).strip() or _label(d.get("name") or d.get("title"))


def read_linkedin(roots: list[Any], url: str = "") -> dict[str, Any]:
    """LinkedIn voyager JSON (<code> blobs / captured responses). UNVERIFIED (needs login): defensive."""
    m = re.search(r"/jobs/view/(\d+)|currentJobId=(\d+)", url or "")
    jid = (m.group(1) or m.group(2)) if m else ""
    job: dict[str, Any] | None = None
    company: dict[str, Any] = {}
    team: list[dict[str, str]] = []
    for root in roots:
        for d in iter_dicts(root):
            if "listedAt" in d and ("applies" in d or "jobState" in d or "originalListedAt" in d):
                urn = str(d.get("entityUrn") or d.get("jobPostingUrn") or d.get("dashEntityUrn") or "")
                if job is None or (jid and jid in urn):
                    job = d
            if not company and ("staffCount" in d or "staffCountRange" in d):
                company = d
            for k, v in d.items():
                if isinstance(k, str) and ("hiringteam" in k.lower() or "jobposter" in k.lower()):
                    for p in iter_dicts(v):
                        if p.get("firstName") or (p.get("name") and p.get("navigationUrl")):
                            entry = {
                                "name": _profile_name(p)[:80],
                                "title": _label(p.get("occupation") or p.get("headline"))[:120],
                                "url": str(p.get("navigationUrl") or (f"https://www.linkedin.com/in/{p['publicIdentifier']}/" if p.get("publicIdentifier") else ""))[:240],
                            }
                            if entry["name"] and entry not in team:
                                team.append(entry)
    if not job and not company:
        return {}
    job = job or {}
    wp = job.get("workplaceTypesResolutionResults")
    wp_label = ""
    if isinstance(wp, dict):
        wp_label = ", ".join(_label(v) for v in wp.values() if isinstance(v, dict))
    if not wp_label and job.get("workRemoteAllowed") is True:
        wp_label = "Remote"
    listed, original = job.get("listedAt"), job.get("originalListedAt")
    industries = company.get("industries") or company.get("companyIndustries")
    out = {
        "listed_at": _iso_date(listed),
        "original_listed_at": _iso_date(original),
        "expires_at": _iso_date(job.get("expireAt")),
        "applicants_num": _num(job.get("applies")),
        "views": _num(job.get("views")),
        "reposted": True if job.get("repostedJob") is True else None,
        "workplace_type": _workplace(wp_label) if wp_label else "",
        "seniority": _label(_first(job, "formattedExperienceLevel", "experienceLevel")).replace("_", " ").title(),
        "employment_type": _label(_first(job, "formattedEmploymentStatus", "employmentStatus")).replace("_", " ").title(),
        "job_status": _label(job.get("jobState")).lower(),
        "company_size": _company_size(company.get("staffCountRange")) or _company_size(company.get("staffCount")),
        "company_industry": _label(industries if isinstance(industries, list) else ""),
        "hiring_team": team[:5],
    }
    if isinstance(out["employment_type"], str) and out["employment_type"].startswith("Urn:"):
        out["employment_type"] = ""
    return _clean(out)


def read_indeed(roots: list[Any], url: str = "") -> dict[str, Any]:
    """Indeed window._initialData / mosaic provider data. UNVERIFIED (Cloudflare): defensive walk."""
    found: dict[str, Any] = {}
    for root in roots:
        for d in iter_dicts(root):
            if "companyReviewModel" in d and isinstance(d["companyReviewModel"], dict):
                rm = d["companyReviewModel"]
                found.setdefault("company_rating", _num(_get(rm, "ratingsModel", "rating")))
                found.setdefault("company_review_count", _num(_get(rm, "ratingsModel", "count")))
            if "urgentlyHiring" in d and d.get("urgentlyHiring") is True:
                found["urgently_hiring"] = True
            for key in ("employerResponsiveness", "responsiveEmployerText", "employerResponsiveCardText"):
                if _label(d.get(key)):
                    found.setdefault("employer_responsiveness", _label(d.get(key))[:80])
            if "hiringInsightsModel" in d and isinstance(d["hiringInsightsModel"], dict):
                hi = d["hiringInsightsModel"]
                age = _label(_first(hi, "age", "jobAge"))
                if age:
                    found.setdefault("job_age_text", age[:40])
                if hi.get("urgentlyHiringModel"):
                    found["urgently_hiring"] = True
            if "ratingValue" in d and "ratingCount" in d:
                found.setdefault("company_rating", _num(d.get("ratingValue")))
                found.setdefault("company_review_count", _num(d.get("ratingCount")))
    return _clean(found)


# ----------------------------------------------------------------------------------------------
# Public API readers (RemoteOK, Greenhouse, Lever, Ashby)
# ----------------------------------------------------------------------------------------------

_API_CACHE: OrderedDict[str, tuple[float, Any, int]] = OrderedDict()  # url -> (fetched_at, data, raw bytes); LRU
_API_LOCK = threading.Lock()
_API_TTL_SEC = 900.0
_API_CACHE_MAX = 32
_API_CACHE_MAX_BYTES = 6_000_000  # total raw JSON kept; a single response above this is used once, not kept


def _http_json(url: str, timeout: float = 10.0) -> Any:
    """GET a public JSON API with a 15-minute in-process cache. Raises on network/parse errors."""
    now = time.monotonic()
    with _API_LOCK:
        hit = _API_CACHE.get(url)
        if hit and now - hit[0] < _API_TTL_SEC:
            _API_CACHE.move_to_end(url)
            return hit[1]
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "Job-Auto-Studio"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - fixed https hosts only
        raw = resp.read(8_000_000)
    data = json.loads(raw.decode("utf-8", "replace"))
    with _API_LOCK:
        for k in [k for k, e in _API_CACHE.items() if now - e[0] >= _API_TTL_SEC]:
            del _API_CACHE[k]
        if len(raw) <= _API_CACHE_MAX_BYTES:
            _API_CACHE[url] = (now, data, len(raw))
            _API_CACHE.move_to_end(url)
            while len(_API_CACHE) > _API_CACHE_MAX or sum(e[2] for e in _API_CACHE.values()) > _API_CACHE_MAX_BYTES:
                _API_CACHE.popitem(last=False)
    return data


def _money(lo: Any, hi: Any, cur: Any, period: Any) -> dict[str, Any]:
    return {
        "salary_min": _num(lo),
        "salary_max": _num(hi),
        "salary_currency": str(cur or "").upper(),
        "salary_period": str(period or "").lower(),
    }


def read_public_api(url: str, fetch: Callable[[str], Any] | None = None) -> dict[str, Any]:
    """Documented public job APIs for RemoteOK / Greenhouse / Lever / Ashby postings."""
    fetch = fetch or _http_json
    plat = detect_platform(url)
    parts = [p for p in urlparse(url).path.split("/") if p]
    try:
        if plat == "remoteok":
            m = re.search(r"-(\d+)/?$", urlparse(url).path)
            if not m:
                return {}
            for e in fetch("https://remoteok.com/api") or []:
                if isinstance(e, dict) and str(e.get("id")) == m.group(1):
                    return _clean(
                        {
                            "listed_at": _iso_date(e.get("date") or e.get("epoch")),
                            "workplace_type": "Remote",
                            "tags": [str(t) for t in (e.get("tags") or [])][:8],
                            **(_money(e.get("salary_min"), e.get("salary_max"), "USD", "year") if e.get("salary_min") else {}),
                        }
                    )
            return {}
        if plat == "greenhouse" and len(parts) >= 3 and parts[1] == "jobs":
            d = fetch(f"https://boards-api.greenhouse.io/v1/boards/{parts[0]}/jobs/{parts[2]}?pay_transparency=true") or {}
            pay = (d.get("pay_input_ranges") or [{}])[0] or {}
            money = (
                _money(pay["min_cents"] / 100, (pay.get("max_cents") or 0) / 100 or None, pay.get("currency_type"), "year")
                if pay.get("min_cents")
                else {}
            )
            return _clean(
                {
                    "listed_at": _iso_date(d.get("first_published") or d.get("updated_at")),
                    "original_listed_at": _iso_date(d.get("first_published")),
                    "updated_at": _iso_date(d.get("updated_at")),
                    "expires_at": _iso_date(d.get("application_deadline")),
                    "department": _label(d.get("departments")),
                    "workplace_type": _workplace(_label(d.get("location"))) if "remote" in _label(d.get("location")).lower() else "",
                    **money,
                }
            )
        if plat == "lever" and len(parts) >= 2:
            d = fetch(f"https://api.lever.co/v0/postings/{parts[0]}/{parts[1]}") or {}
            cats = d.get("categories") or {}
            sr = d.get("salaryRange") or {}
            period = str(sr.get("interval") or "").replace("per-", "").split("-")[0]
            return _clean(
                {
                    "listed_at": _iso_date(d.get("createdAt")),
                    "employment_type": _label(cats.get("commitment")),
                    "department": " / ".join(x for x in (_label(cats.get("department")), _label(cats.get("team"))) if x),
                    "workplace_type": _workplace(d.get("workplaceType")),
                    **(_money(sr.get("min"), sr.get("max"), sr.get("currency"), period) if sr else {}),
                }
            )
        if plat == "ashby" and len(parts) >= 2:
            board = fetch(f"https://api.ashbyhq.com/posting-api/job-board/{parts[0]}?includeCompensation=true") or {}
            for j in board.get("jobs") or []:
                if str(j.get("id")) != parts[1]:
                    continue
                comp = j.get("compensation") or {}
                sal = next(
                    (
                        c
                        for tier in comp.get("compensationTiers") or []
                        for c in tier.get("components") or []
                        if c.get("compensationType") == "Salary"
                    ),
                    {},
                )
                period = {"1 YEAR": "year", "1 MONTH": "month", "1 HOUR": "hour"}.get(str(sal.get("interval") or ""), "")
                return _clean(
                    {
                        "listed_at": _iso_date(j.get("publishedAt")),
                        "employment_type": _label(j.get("employmentType")),
                        "department": " / ".join(x for x in (_label(j.get("department")), _label(j.get("team"))) if x),
                        "workplace_type": _workplace(j.get("workplaceType")) or ("Remote" if j.get("isRemote") else ""),
                        "salary_text": _label(comp.get("scrapeableCompensationSalarySummary")),
                        **(_money(sal.get("minValue"), sal.get("maxValue"), sal.get("currencyCode"), period) if sal else {}),
                    }
                )
            return {}
    except Exception:
        return {}
    return {}


_READERS: dict[str, Callable[[list[Any], str], dict[str, Any]]] = {
    "dealls": read_dealls,
    "kalibrr": read_kalibrr,
    "glints": read_glints,
    "jobstreet": read_jobstreet,
    "linkedin": read_linkedin,
    "indeed": read_indeed,
}


def parse_deep_intel(
    url: str,
    blobs: list[tuple[str, str]] | list[list[str]] | None = None,
    captured_json: list[Any] | None = None,
    *,
    api_fetch: Callable[[str], Any] | None = None,
    use_api: bool = True,
) -> dict[str, Any]:
    """Run the platform reader on embedded blobs + captured JSON (+ public API). Pure given inputs."""
    plat = detect_platform(url)
    deep: dict[str, Any] = {}
    sources: list[str] = []
    roots = parse_blobs(blobs or [])
    reader = _READERS.get(plat)
    if reader:
        if roots:
            got = reader(roots, url)
            if got:
                deep.update(got)
                sources.append("embedded")
        if captured_json:
            got = reader(list(captured_json), url)
            for k, v in got.items():
                deep.setdefault(k, v)
            if got:
                sources.append("responses")
    if use_api and plat in ("remoteok", "greenhouse", "lever", "ashby"):
        got = read_public_api(url, api_fetch)
        for k, v in got.items():
            deep.setdefault(k, v)
        if got:
            sources.append("public_api")
    if deep:
        deep["source_platform"] = "ats" if plat in ("greenhouse", "lever", "ashby") else plat
        deep["deep_sources"] = sources
    return deep


# ----------------------------------------------------------------------------------------------
# Merge + insights
# ----------------------------------------------------------------------------------------------


def _days_between(a: str, b: _dt.date) -> int | None:
    try:
        return (b - _dt.date.fromisoformat(a[:10])).days
    except (TypeError, ValueError):
        return None


def _rel_age(iso_dt: str, now: _dt.datetime) -> str:
    d = to_datetime(iso_dt)
    if not d:
        return ""
    secs = max(0, int((now - d).total_seconds()))
    if secs < 3600:
        return f"{max(1, secs // 60)} min ago"
    if secs < 86400:
        h = secs // 3600
        return f"{h} hour{'s' if h > 1 else ''} ago"
    days = secs // 86400
    return f"{days} day{'s' if days > 1 else ''} ago"


def _fmt_money(v: Any) -> str:
    n = _num(v)
    if n is None:
        return ""
    return f"{n:,.0f}".replace(",", ".") if n >= 1000 else str(n)


def salary_summary(intel: dict[str, Any]) -> str:
    lo, hi = intel.get("salary_min"), intel.get("salary_max")
    if lo is None and hi is None:
        return str(intel.get("salary_text") or "")
    cur = str(intel.get("salary_currency") or "").strip()
    rng = _fmt_money(lo) if (hi is None or hi == lo) else f"{_fmt_money(lo)} - {_fmt_money(hi)}"
    per = str(intel.get("salary_period") or "").strip()
    return " ".join(x for x in (cur, rng) if x) + (f" / {per}" if per else "")


def _insight_pairs(intel: dict[str, Any], today: _dt.date, now: _dt.datetime) -> list[tuple[str, dict[str, Any], str]]:
    """(code, raw params, English text) per insight; the UI renders code+params live in its own language."""
    out: list[tuple[str, dict[str, Any], str]] = []
    listed = str(intel.get("listed_at") or intel.get("posted_at") or "")
    original = str(intel.get("original_listed_at") or "")
    age = _days_between(listed, today) if listed else None
    if original and listed:
        gap = _days_between(original, _dt.date.fromisoformat(listed[:10]))
        if gap is not None and gap >= 3:
            out.append(("reposted_gap", {"days": gap, "original": original[:10], "listed": listed[:10]},
                        f"Reposted: first listed {gap} days before the current listing ({original[:10]})"))
    elif intel.get("reposted"):
        out.append(("reposted", {}, "Reposted listing"))
    if age is not None and age >= 0:
        out.append(("posted", {"at": listed}, "Posted today" if age == 0 else f"Posted {age} day{'s' if age != 1 else ''} ago"))
    apps = _num(intel.get("applicants_num"))
    if apps:
        per_day = apps / max(1, age if age is not None and age >= 0 else 1)
        level = "high" if per_day >= 20 else ("moderate" if per_day >= 5 else "low")
        out.append(("applicant_pressure", {"applicants": int(apps), "listed": listed, "per_day": round(per_day, 1), "level": level},
                    f"Applicant pressure {level}: ~{per_day:.1f}/day ({apps:.0f} applicants)" if per_day < 1 else f"Applicant pressure {level}: ~{per_day:.0f}/day ({apps:.0f} applicants)"))
        views = _num(intel.get("views"))
        if views and views >= apps:
            out.append(("views", {"views": int(views), "applicants": int(apps)}, f"{views:.0f} views, {apps / views * 100:.0f}% of viewers applied"))
    sal = salary_summary(intel)
    if sal and intel.get("salary_visible") is False:
        out.append(("salary_hidden", {"salary": sal}, f"Salary hidden on page but known: {sal}"))
    elif sal and not intel.get("hidden_salary"):
        out.append(("salary", {"salary": sal}, f"Salary: {sal}"))
    rla = str(intel.get("recruiter_last_active") or "")
    if rla:
        rel = _rel_age(rla, now)
        if rel:
            out.append(("recruiter_active", {"at": rla}, f"Recruiter last active {rel}"))
    rate = _num(intel.get("employer_response_rate"))
    if rate is not None:
        out.append(("response_rate", {"rate": round(rate)}, f"Employer responds to ~{rate:.0f}% of applications"))
    if intel.get("employer_responsiveness"):
        txt = str(intel["employer_responsiveness"])
        out.append(("responsiveness", {"text": txt}, txt))
    if intel.get("urgently_hiring"):
        out.append(("urgent", {}, "Urgently hiring"))
    exp = str(intel.get("expires_at") or intel.get("valid_through") or "")
    since_exp = _days_between(exp, today) if exp else None  # negative = days remaining
    if since_exp is not None and -14 <= since_exp <= 0:
        out.append(("expires", {"at": exp}, f"Closes in {-since_exp} day{'s' if since_exp != -1 else ''} ({exp[:10]})"))
    elif since_exp is not None and since_exp > 0:
        out.append(("expires", {"at": exp}, f"Listing expired {since_exp} days ago"))
    size = str(intel.get("company_size") or "")
    industry = str(intel.get("company_industry") or "")
    comp_bits = [x for x in (size if not size or "employee" in size.lower() else f"{size} employees", industry) if x]
    if comp_bits:
        out.append(("company", {"size": size, "industry": industry}, "Company: " + " · ".join(comp_bits)))
    rating = _num(intel.get("company_rating"))
    if rating:
        cnt = _num(intel.get("company_review_count"))
        out.append(("rating", {"rating": rating, "reviews": int(cnt) if cnt else 0},
                    f"Company rated {rating}/5" + (f" ({cnt:.0f} reviews)" if cnt else "")))
    return out[:10]


def derive_insights(intel: dict[str, Any], *, today: _dt.date | None = None, now: _dt.datetime | None = None) -> list[str]:
    """Human-readable English insights (CSV / old clients); deterministic, no network."""
    return [txt for _, _, txt in _insight_pairs(intel, today or _dt.date.today(), now or _dt.datetime.now(_dt.timezone.utc))]


def derive_insight_items(intel: dict[str, Any], *, today: _dt.date | None = None, now: _dt.datetime | None = None) -> list[dict[str, Any]]:
    """Structured insights [{code, params}] with raw values (ISO dates, numbers) so the UI localizes live."""
    pairs = _insight_pairs(intel, today or _dt.date.today(), now or _dt.datetime.now(_dt.timezone.utc))
    return [{"code": code, "params": params} for code, params, _ in pairs]


def merge_deep_intel(base: dict[str, Any], deep: dict[str, Any], *, today: _dt.date | None = None) -> dict[str, Any]:
    """Add deep keys to the classic payload, fill empty classic keys, recompute signal + insights."""
    today = today or _dt.date.today()
    for k, v in deep.items():
        if k not in base or k in ("reposted",):
            if v not in (None, "", [], {}):
                base[k] = v if k != "reposted" else bool(v or base.get("reposted"))
    if not base.get("posted_at") and deep.get("listed_at"):
        base["posted_at"] = deep["listed_at"]
        base["posted_days"] = -1
    if not base.get("valid_through") and deep.get("expires_at"):
        base["valid_through"] = deep["expires_at"]
    if not base.get("employment_type") and deep.get("employment_type"):
        base["employment_type"] = str(deep["employment_type"])[:48]
    apps = _num(deep.get("applicants_num"))
    if apps and not int(base.get("applicants_num") or 0):
        base["applicants_num"] = int(apps)
        base["applicants_text"] = f"{int(apps)} applicants"
    if not base.get("hr_active") and deep.get("recruiter_last_active"):
        rel = _rel_age(str(deep["recruiter_last_active"]), _dt.datetime.now(_dt.timezone.utc))
        if rel:
            base["hr_active"] = f"Recruiter active {rel}"
    if not base.get("hidden_salary") and deep.get("salary_visible") is False:
        base["hidden_salary"] = salary_summary(deep)
    if base.get("posted_at") and int(base.get("posted_days", -1)) < 0:
        d = _days_between(str(base["posted_at"]), today)
        if d is not None:
            base["posted_days"] = max(0, d)
    classify_intel_signal(base)
    base["insights"] = derive_insights(base, today=today)
    base["insight_items"] = derive_insight_items(base, today=today)
    return base


# ----------------------------------------------------------------------------------------------
# Page-level entry points
# ----------------------------------------------------------------------------------------------


def _site(host: str) -> str:
    return ".".join((host or "").lower().split(".")[-2:])


class JsonResponseCapture:
    """Passively keep same-site JSON responses the page fetches while it loads (bounded)."""

    MAX_ITEMS = 16
    MAX_BYTES = 800_000
    HINTS = ("job", "graphql", "voyager", "posting", "company", "viewjob", "apollo")

    def __init__(self, page: Any, url: str) -> None:
        self.page = page
        self.site = _site(urlparse(url).hostname or "")
        self._resps: list[Any] = []
        self._on = self._handle
        page.on("response", self._on)

    def _handle(self, resp: Any) -> None:
        try:
            if len(self._resps) >= self.MAX_ITEMS or resp.status != 200:
                return
            if "json" not in (resp.headers.get("content-type") or ""):
                return
            u = resp.url
            if _site(urlparse(u).hostname or "") != self.site or not any(h in u.lower() for h in self.HINTS):
                return
            self._resps.append(resp)
        except Exception:
            return

    def stop(self) -> None:
        try:
            self.page.remove_listener("response", self._on)
        except Exception:
            pass

    def payloads(self) -> list[Any]:
        out: list[Any] = []
        for r in self._resps:
            try:
                body = r.body()
                if len(body) <= self.MAX_BYTES:
                    out.append(json.loads(body))
            except Exception:
                continue
        return out


def extract_deep_intel(page: Page, url: str = "", *, captured: list[Any] | None = None) -> tuple[dict[str, Any], str]:
    """extract_page_intel + per-platform deep readers on the already-open page (no navigation)."""
    intel, jd = extract_page_intel(page)
    if not intel or intel.get("blocked_reason"):
        return intel, jd
    target = url or page.url
    try:
        raw = page.evaluate(_BLOBS_JS) or {}
    except Exception:
        raw = {}
    blobs = [tuple(b) for b in (raw.get("blobs") or []) if isinstance(b, (list, tuple)) and len(b) == 2]
    deep = parse_deep_intel(target, blobs, captured)
    if raw.get("companyUrl") and not deep.get("company_url"):
        deep["company_url"] = str(raw["companyUrl"])[:240]
    return merge_deep_intel(intel, deep), jd


def fetch_job_intel(page: Page, url: str, *, timeout_ms: int = 22000, ready_ms: int = 7000) -> tuple[dict[str, Any], str]:
    """Navigate (DOMContentLoaded), wait for job data instead of sleeping, then read deep intel."""
    cap = JsonResponseCapture(page, url)
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
        try:
            ready = _JD_READY_SELECTORS.get(detect_platform(url), INTEL_READY_SELECTOR)
            page.wait_for_selector(ready, state="attached", timeout=ready_ms)
        except Exception:
            if detect_blocker(page) is None:
                page.wait_for_timeout(500)  # last chance for slow hydration; blockers return at once
        # Short settle so the page's own JSON fetches (e.g. LinkedIn voyager) can land.
        page.wait_for_timeout(400)
        captured = cap.payloads()
    finally:
        cap.stop()
    return extract_deep_intel(page, url, captured=captured)
