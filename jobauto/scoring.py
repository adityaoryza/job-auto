"""Job filtering and weighted keyword relevance scoring with word-boundary matching."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .config import FilterConfig


@dataclass
class MatchResult:
    accepted: bool
    score: int
    reason: str


SALARY_RE = re.compile(
    r"(?:(?:idr|rp\.?|sgd|usd|eur|\$|€)\s*[\d.,]+(?:\s*(?:jt|juta|rb|ribu|k|m|mio))?"
    r"(?:\s*[-–—to/]+\s*(?:idr|rp\.?|sgd|usd|eur|\$|€)?\s*[\d.,]+(?:\s*(?:jt|juta|rb|ribu|k|m|mio))?)?"
    r"(?:\s*(?:/\s*(?:bln|bulan|mo|month|yr|year)|per\s*(?:bulan|month|year)))?)",
    re.IGNORECASE,
)


def extract_salary(text: str) -> str:
    """Extract a clean salary range or amount from job card text, if present."""
    if not text:
        return ""
    for match in SALARY_RE.finditer(text):
        val = " ".join(match.group(0).split()).strip(" -–—/")
        # Must contain at least one digit and avoid tiny false numbers like '$1'
        digits = re.sub(r"\D", "", val)
        if len(digits) >= 2:
            return val[:48]
    return ""


def extract_work_mode(location: str, snippet: str = "") -> str:
    """Classify work arrangement as 'remote', 'hybrid', 'onsite', or ''."""
    combined = f"{location} {snippet}".lower()
    if re.search(r"\b(remote|wfh|work from home|kerja dari rumah)\b", combined):
        return "remote"
    if re.search(r"\b(hybrid|hibrida)\b", combined):
        return "hybrid"
    if re.search(r"\b(on-?site|onsite|wfo|work from office|di kantor)\b", combined):
        return "onsite"
    return ""


def parse_salary_idr(salary_text: str) -> tuple[int, int]:
    """Normalize a salary string (IDR/USD/SGD/EUR) to approximate monthly (min_idr, max_idr)."""
    if not salary_text:
        return 0, 0
    s = salary_text.lower()
    mult = 1
    if "usd" in s or "$" in s:
        mult = 16000
    elif "sgd" in s:
        mult = 12000
    elif "eur" in s or "€" in s:
        mult = 17500

    is_yearly = bool(re.search(r"/\s*(?:yr|year)|per\s*year|annual", s))
    raw_matches = list(re.finditer(r"(\d+(?:[.,]\d+)*)\s*(?:(jt|juta|mio|rb|ribu|k|m)\b)?", s))
    shared_unit = next(((m.group(2) or "").lower() for m in raw_matches if m.group(2)), "")

    nums: list[float] = []
    for m in raw_matches:
        raw_num = m.group(1)
        unit = (m.group(2) or "").lower()
        if not unit and shared_unit and not re.match(r"^\d{1,3}(?:[.,]\d{3})+$", raw_num):
            # Inherit shared range unit for patterns like "Rp 8 - 12 jt" or "Rp 3,5-4jt"
            unit = shared_unit
        if unit in ("jt", "juta", "m", "mio"):
            val = float(raw_num.replace(",", ".")) * 1_000_000
        elif unit in ("rb", "ribu", "k"):
            val = float(raw_num.replace(",", ".")) * 1_000
        else:
            # Handle Indonesian thousand dots like 5.000.000 or 200.000
            if re.match(r"^\d{1,3}(?:\.\d{3})+$", raw_num):
                val = float(raw_num.replace(".", ""))
            elif re.match(r"^\d{1,3}(?:,\d{3})+$", raw_num):
                val = float(raw_num.replace(",", ""))
            else:
                val = float(raw_num.replace(",", "."))
        val *= mult
        if is_yearly:
            val /= 12.0
        if val >= 500_000:
            nums.append(val)

    if not nums:
        return 0, 0
    return int(min(nums)), int(max(nums))


def evaluate_salary_target(
    salary_text: str,
    expected_min_idr: str | int = "",
    expected_max_idr: str | int = "",
) -> dict[str, object]:
    """Compare extracted job salary against candidate's expected monthly IDR salary."""
    min_idr, max_idr = parse_salary_idr(salary_text)
    try:
        exp_min = int(re.sub(r"\D", "", str(expected_min_idr or "")) or "0")
    except ValueError:
        exp_min = 0
    try:
        exp_max = int(re.sub(r"\D", "", str(expected_max_idr or "")) or "0")
    except ValueError:
        exp_max = 0

    if min_idr <= 0 or exp_min <= 0:
        return {"status": "", "label": "", "delta_pct": 0, "min_idr": min_idr, "max_idr": max_idr}

    ref_high = max(exp_min, exp_max)
    if min_idr >= ref_high:
        pct = round(((min_idr - exp_min) / exp_min) * 100)
        return {
            "status": "above",
            "label": f"Above target (+{pct}%)" if pct > 0 else "Meets target",
            "delta_pct": pct,
            "min_idr": min_idr,
            "max_idr": max_idr,
        }
    if max_idr >= exp_min:
        return {
            "status": "in_range",
            "label": "In target range",
            "delta_pct": 0,
            "min_idr": min_idr,
            "max_idr": max_idr,
        }
    pct = round(((max_idr - exp_min) / exp_min) * 100)
    return {
        "status": "below",
        "label": f"Below target ({pct}%)",
        "delta_pct": pct,
        "min_idr": min_idr,
        "max_idr": max_idr,
    }


def _contains_term(text: str, term: str) -> bool:
    """Match term using word boundaries for alphanumeric edges to prevent false positives (e.g. erp in eRpay)."""
    cleaned = term.strip().lower()
    if not cleaned:
        return False
    escaped = re.escape(cleaned)
    prefix = r"\b" if cleaned[0].isalnum() else ""
    suffix = r"\b" if cleaned[-1].isalnum() else ""
    return bool(re.search(prefix + escaped + suffix, text))


def compute_preference_bonus(
    location: str,
    work_mode: str = "",
    salary_text: str = "",
    *,
    preferred_city: str = "",
    expected_min_idr: str | int = "",
    expected_max_idr: str | int = "",
) -> tuple[int, list[str]]:
    """Compute additive ranking bonus for preferred city / remote and target salary match."""
    bonus = 0
    tags: list[str] = []
    loc_l = (location or "").lower()
    city_l = (preferred_city or "").strip().lower()
    mode_l = (work_mode or "").strip().lower()

    if city_l and _contains_term(loc_l, city_l):
        bonus += 2
        tags.append("local(+2)")
    elif mode_l == "remote" or _contains_term(loc_l, "remote") or _contains_term(loc_l, "wfh"):
        bonus += 2
        tags.append("remote(+2)")

    if salary_text and expected_min_idr:
        sal_eval = evaluate_salary_target(salary_text, expected_min_idr, expected_max_idr)
        st = str(sal_eval.get("status") or "")
        if st == "above":
            bonus += 3
            tags.append("salary>target(+3)")
        elif st == "in_range":
            bonus += 1
            tags.append("salary-ok(+1)")

    return bonus, tags


def evaluate_job(
    title: str,
    company: str,
    location: str,
    snippet: str,
    filters: FilterConfig,
    remote_only: bool = False,
    *,
    preferred_city: str = "",
    salary_text: str = "",
    expected_min_idr: str | int = "",
    expected_max_idr: str | int = "",
) -> MatchResult:
    title_l = title.lower()
    company_l = company.lower()
    loc_text = f"{location} {snippet}".lower()
    # Exclude company name from skill matching so e.g. 'eRpay' never matches 'erp'
    skill_text = f"{title} {snippet}".lower()

    for blocked_company in filters.exclude_companies:
        if blocked_company and blocked_company in company_l:
            return MatchResult(False, 0, f"excluded company: {blocked_company}")

    for blocked_kw in filters.exclude_title_keywords:
        if blocked_kw and _contains_term(title_l, blocked_kw):
            return MatchResult(False, 0, f"excluded title keyword: {blocked_kw}")

    if remote_only and not (_contains_term(loc_text, "remote") or _contains_term(loc_text, "wfh")):
        return MatchResult(False, 0, "not remote")

    if filters.allowed_locations:
        if not any(_contains_term(loc_text, allowed) for allowed in filters.allowed_locations):
            return MatchResult(False, 0, f"location outside allowed list: {location}")

    if not filters.must_include_any and not filters.keyword_weights:
        return MatchResult(True, 1, "matched (no include filter)")

    weighted_terms: dict[str, int] = {}
    for kw in filters.must_include_any:
        weighted_terms[kw] = filters.keyword_weights.get(kw, 1)
    for kw, weight in filters.keyword_weights.items():
        weighted_terms[kw] = weight

    hits: list[tuple[int, str]] = []
    score = 0
    for kw, weight in weighted_terms.items():
        if _contains_term(skill_text, kw):
            score += weight
            hits.append((weight, kw))

    if score < filters.min_score:
        return MatchResult(False, score, f"score {score} < min_score {filters.min_score}")

    hits.sort(key=lambda x: (-x[0], x[1]))
    top_hits = [f"{kw}(+{w})" if w > 1 else kw for w, kw in hits[:6]]

    if preferred_city or salary_text:
        wmode = extract_work_mode(location, snippet)
        bonus, bonus_tags = compute_preference_bonus(
            location,
            wmode,
            salary_text,
            preferred_city=preferred_city,
            expected_min_idr=expected_min_idr,
            expected_max_idr=expected_max_idr,
        )
        score += bonus
        top_hits.extend(bonus_tags)

    return MatchResult(True, score, "matched: " + ", ".join(top_hits))
