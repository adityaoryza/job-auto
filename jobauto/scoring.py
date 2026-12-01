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


def _contains_term(text: str, term: str) -> bool:
    """Match term using word boundaries for alphanumeric edges to prevent false positives (e.g. erp in eRpay)."""
    cleaned = term.strip().lower()
    if not cleaned:
        return False
    escaped = re.escape(cleaned)
    prefix = r"\b" if cleaned[0].isalnum() else ""
    suffix = r"\b" if cleaned[-1].isalnum() else ""
    return bool(re.search(prefix + escaped + suffix, text))


def evaluate_job(
    title: str,
    company: str,
    location: str,
    snippet: str,
    filters: FilterConfig,
    remote_only: bool = False,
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
    return MatchResult(True, score, "matched: " + ", ".join(top_hits))
