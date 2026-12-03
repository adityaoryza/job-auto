"""Base classes and shared Playwright helpers for job platform adapters."""
from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import TYPE_CHECKING

from ..config import AppConfig

if TYPE_CHECKING:
    from playwright.sync_api import Locator, Page


@dataclass
class JobListing:
    platform: str
    external_id: str
    title: str
    company: str
    location: str
    url: str
    easy_apply: bool = False
    snippet: str = ""


@dataclass
class PrefillReport:
    opened_form: bool
    filled_fields: list[str] = field(default_factory=list)
    uploaded_resume: bool = False
    cv_used: str = ""
    jd_highlights: list[str] = field(default_factory=list)
    blocker: str | None = None
    notes: list[str] = field(default_factory=list)


def scan_jd_highlights(page: Page) -> list[str]:
    """Extract quick JD signals (experience years, work mode, salary mention) for review."""
    highlights: list[str] = []
    try:
        text = (page.locator("body").inner_text(timeout=2500) or "")[:8000]
    except Exception:
        return highlights
    low = text.lower()

    exp_match = re.search(r"(\d+\s*[-–+]\s*\d*\s*(?:years?|yrs?|tahun))", low)
    if exp_match:
        highlights.append("Exp: " + " ".join(exp_match.group(1).split()))

    for mode, label in (
        (r"\b(remote|wfh|work from home)\b", "Remote/WFH"),
        (r"\b(hybrid)\b", "Hybrid"),
        (r"\b(on-?site|onsite|wfo)\b", "Onsite/WFO"),
    ):
        if re.search(mode, low):
            highlights.append(label)
            break

    sal_match = re.search(r"((?:idr|rp\.?|sgd|\$)\s?[\d.,]+(?:\s*(?:jt|juta|m|k))?(?:\s*[-–]\s*(?:idr|rp\.?|sgd|\$)?\s?[\d.,]+(?:\s*(?:jt|juta|m|k))?)?)", text, re.I)
    if sal_match:
        highlights.append("Salary: " + " ".join(sal_match.group(1).split())[:32])

    return highlights[:4]


# ---------------------------------------------------------------------------------------------
# Job intel payload (jobs.intel_json). Keys from parse_job_intel_payload are always present; deep
# keys are added by platforms/intel.py only when a reader found them (absent = unknown).
#
# | key                    | type         | meaning / source                                             |
# |------------------------|--------------|--------------------------------------------------------------|
# | applicants_text/_num   | str / int    | visible text; deep: LinkedIn applies, Dealls/JobStreet count  |
# | early_applicant        | bool         | visible text                                                 |
# | reposted               | bool         | visible text; deep: LinkedIn repostedJob                     |
# | posted_at / posted_days| ISO date/int | ld+json datePosted, visible text; deep listed_at             |
# | valid_through          | ISO date     | ld+json validThrough; deep expires_at                        |
# | hr_active              | str          | visible text; deep recruiter_last_active ("Recruiter active…")|
# | hidden_salary          | str          | ld+json baseSalary; deep salary when salary_visible is False  |
# | employment_type        | str          | ld+json / deep                                               |
# | hiring_manager_name/url| str          | LinkedIn "Meet the hiring team" link                         |
# | signal / signal_label  | str          | "hot" / "ghost" classification (classify_intel_signal)       |
# | checked_at, blocked_reason, jd_chars | str/int | bookkeeping                                     |
# | --- deep keys ---      |              |                                                              |
# | source_platform        | str          | linkedin/jobstreet/glints/kalibrr/dealls/indeed/remoteok/ats |
# | deep_sources           | list[str]    | which readers contributed (e.g. "next_data", "voyager", "api") |
# | listed_at              | ISO date     | current listing date                                         |
# | original_listed_at     | ISO date     | first listing date (LinkedIn originalListedAt, created date) |
# | updated_at             | ISO date     | last employer update                                         |
# | expires_at             | ISO date     | listing expiry / application deadline                        |
# | views                  | int          | LinkedIn views, Dealls viewCount                             |
# | workplace_type         | str          | Remote / Hybrid / On-site                                    |
# | seniority              | str          | LinkedIn experience level, Kalibrr job level                 |
# | salary_min / salary_max| number       | structured salary                                            |
# | salary_currency        | str          | ISO code (IDR, USD...)                                       |
# | salary_period          | str          | month / year / hour                                          |
# | salary_text            | str          | human label (e.g. JobStreet "Rp 8.000.000 – Rp 10.000.000")  |
# | salary_visible         | bool         | False = page hides salary but the data is known              |
# | min_experience_years   | number       | Glints minYearsOfExperience                                  |
# | education              | str          | Glints/Kalibrr education requirement                         |
# | openings               | int          | Kalibrr numberOfOpenings                                     |
# | job_status             | str          | active / closed / expired                                    |
# | urgently_hiring        | bool         | Dealls urgentlyNeeded, Indeed urgently hiring                |
# | recruiter_last_active  | ISO datetime | Kalibrr recruiterLastActive, Dealls lastActivelyHiringAt...  |
# | employer_response_rate | float (0-100)| Kalibrr responseRate                                         |
# | employer_responsiveness| str          | Indeed responsiveness label                                  |
# | job_age_text           | str          | Indeed "Posted 3 days ago" label                             |
# | company_size           | str          | e.g. "51-200", "100+"                                        |
# | company_industry       | str          | sector / industry                                            |
# | company_rating         | float        | Indeed / JobStreet company rating (0-5)                      |
# | company_review_count   | int          | number of company reviews                                    |
# | company_verified       | bool         | portal-verified employer                                     |
# | company_url            | str          | company page on the same portal (used by Company Check)      |
# | department             | str          | ATS department / team                                        |
# | classification         | str          | JobStreet classification > subclassification                |
# | advertiser             | str          | JobStreet advertiser name                                    |
# | tags                   | list[str]    | RemoteOK tags                                                |
# | hiring_team            | list[dict]   | [{name, title, url}] from LinkedIn data                      |
# | insights               | list[str]    | derived human-readable insights (derive_insights)            |
# | insight_items          | list[dict]   | [{code, params}] raw-value insights for live i18n rendering   |
# ---------------------------------------------------------------------------------------------


def classify_intel_signal(intel: dict[str, object]) -> dict[str, object]:
    """(Re)compute signal / signal_label (Hot / Early vs Ghost Risk) from the intel fields in place."""
    intel["signal"] = ""
    intel["signal_label"] = ""
    app_n = int(intel["applicants_num"] or 0)
    p_days = int(intel["posted_days"])
    hr_low = str(intel["hr_active"] or "").lower()
    hr_fresh = bool(hr_low and re.search(r"min|menit|hour|jam|today|hari ini|actively", hr_low))

    if (intel["reposted"] and (app_n >= 100 or p_days >= 30)) or p_days >= 45:
        intel["signal"] = "ghost"
        intel["signal_label"] = f"Ghost Risk ({p_days}d)" if p_days >= 45 and not intel["reposted"] else "Ghost Risk"
    elif intel["early_applicant"] or (0 < app_n <= 25) or hr_fresh or (0 <= p_days <= 2):
        intel["signal"] = "hot"
        intel["signal_label"] = "Early / Active HR"

    return intel


def parse_job_intel_payload(
    *,
    body_text: str = "",
    ld_json_blocks: list[str] | None = None,
    hiring_manager_name: str = "",
    hiring_manager_url: str = "",
) -> dict[str, object]:
    """Parse passive job intelligence from ld+json JobPosting blocks & visible page text."""
    import datetime as _dt
    import json as _json

    intel: dict[str, object] = {
        "applicants_text": "",
        "applicants_num": 0,
        "early_applicant": False,
        "reposted": False,
        "posted_at": "",
        "posted_days": -1,
        "valid_through": "",
        "hr_active": "",
        "hidden_salary": "",
        "employment_type": "",
        "hiring_manager_name": (hiring_manager_name or "").strip()[:80],
        "hiring_manager_url": (hiring_manager_url or "").strip()[:240],
        "signal": "",
        "signal_label": "",
        "checked_at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
        "blocked_reason": "",
    }

    # Layer A: SEO ld+json JobPosting schema (often carries hidden baseSalary & exact datePosted)
    for raw_blk in ld_json_blocks or []:
        try:
            obj = _json.loads(raw_blk)
        except Exception:
            continue
        nodes = obj if isinstance(obj, list) else (obj.get("@graph") if isinstance(obj, dict) and isinstance(obj.get("@graph"), list) else [obj])
        for node in nodes:
            if not isinstance(node, dict):
                continue
            ntype = str(node.get("@type") or "").lower()
            if "jobposting" not in ntype:
                continue
            if not intel["posted_at"] and node.get("datePosted"):
                intel["posted_at"] = str(node.get("datePosted"))[:10]
            if not intel["valid_through"] and node.get("validThrough"):
                intel["valid_through"] = str(node.get("validThrough"))[:10]
            if not intel["employment_type"] and node.get("employmentType"):
                et = node.get("employmentType")
                intel["employment_type"] = (", ".join(str(x) for x in et) if isinstance(et, list) else str(et))[:48]
            base_sal = node.get("baseSalary")
            if not intel["hidden_salary"] and isinstance(base_sal, dict):
                cur = str(base_sal.get("currency") or "IDR").upper()
                val = base_sal.get("value")
                if isinstance(val, dict):
                    lo = val.get("minValue") or val.get("value")
                    hi = val.get("maxValue")
                    unit = str(val.get("unitText") or "MONTH").lower()
                    if lo and hi:
                        intel["hidden_salary"] = f"{cur} {lo} - {hi} / {unit}"
                    elif lo:
                        intel["hidden_salary"] = f"{cur} {lo} / {unit}"
                elif val:
                    intel["hidden_salary"] = f"{cur} {val}"

    # Layer B: Visible DOM text signals (applicants, reposted, HR active)
    text = (body_text or "")[:12000]
    low = text.lower()

    if re.search(r"\b(reposted|diposting ulang)\b", low):
        intel["reposted"] = True

    if re.search(r"be among the first\s+(\d+)\s+applicants|early applicant|jadilah pelamar awal", low):
        intel["early_applicant"] = True

    m_app = re.search(
        r"(over\s+\d+|\d+\+?)\s+(?:people clicked apply|applicants?|pelamar)\b",
        low,
    )
    if m_app:
        raw_num = m_app.group(1)
        digits = re.sub(r"\D", "", raw_num)
        num = int(digits) if digits else 0
        intel["applicants_num"] = num
        intel["applicants_text"] = f"{raw_num.title()} applicants"
    elif intel["early_applicant"]:
        intel["applicants_text"] = "Early applicant (<25)"
        intel["applicants_num"] = 10

    m_hr = re.search(
        r"(hr\s+(?:was\s+)?active\s+[^\n.]{2,28}|actively\s+(?:hiring|recruiting|reviewing)|rekruter\s+aktif\s+[^\n.]{2,28}|aktif\s+\d+\s*(?:menit|jam|hari)\s+lalu)",
        text,
        re.I,
    )
    if m_hr:
        intel["hr_active"] = " ".join(m_hr.group(1).split())[:48]

    # Compute posted_days if datePosted present; otherwise fall back to visible relative text ("3 days ago", "13 hours ago")
    if not intel["posted_at"]:
        m_posted = re.search(
            r"\b(?:posted\s+|reposted\s+)?(\d+)\s*(hour|hours|hr|hrs|jam|day|days|hari|week|weeks|minggu|month|months|bulan)\s*(?:ago|lalu)\b",
            low,
        )
        if m_posted:
            n_val = int(m_posted.group(1))
            unit = m_posted.group(2)
            if unit.startswith(("h", "jam")):
                d_ago = 0
            elif unit.startswith(("d", "hari")):
                d_ago = n_val
            elif unit.startswith(("w", "minggu")):
                d_ago = n_val * 7
            else:
                d_ago = n_val * 30
            intel["posted_days"] = d_ago
            intel["posted_at"] = (_dt.date.today() - _dt.timedelta(days=d_ago)).isoformat()

    if intel["posted_at"] and int(intel["posted_days"]) < 0:
        try:
            pdt = _dt.date.fromisoformat(str(intel["posted_at"])[:10])
            intel["posted_days"] = max(0, (_dt.date.today() - pdt).days)
        except Exception:
            pass

    classify_intel_signal(intel)
    return intel


def extract_page_intel(page: Page) -> tuple[dict[str, object], str]:
    """Passively inspect an already-open job page for ld+json, applicant count, HR active, hiring manager & clean JD."""
    blocker = detect_blocker(page)
    if blocker:
        intel = parse_job_intel_payload(body_text="", ld_json_blocks=[])
        intel["blocked_reason"] = blocker
        return intel, ""
    try:
        raw = page.evaluate(
            """() => {
                const lds = [...document.querySelectorAll('script[type="application/ld+json"]')]
                  .map(s => (s.textContent || '').trim()).filter(Boolean).slice(0, 6);
                const bodyText = (document.body && document.body.innerText ? document.body.innerText : '').slice(0, 14000);
                // Prefer focused Job Description container so Skill Match analyzes real JD instead of navbar chrome
                const jdSelectors = [
                  '.jobs-description__content',
                  '.jobs-box__html-content',
                  '#job-details',
                  '[data-automation="jobAdDetails"]',
                  '#jobDescriptionText',
                  '[class*="JobDescription"]',
                  '[class*="job-description"]',
                  'article',
                  'main',
                ];
                let jdText = '';
                for (const sel of jdSelectors) {
                  const el = document.querySelector(sel);
                  const tx = el ? (el.innerText || '').trim() : '';
                  if (tx.length >= 160) {
                    jdText = tx.slice(0, 3500);
                    break;
                  }
                }
                let hmName = '', hmUrl = '';
                const sec = [...document.querySelectorAll('section, div')].find(el => {
                  const tx = (el.innerText || '').toLowerCase();
                  return tx.length < 700 && (tx.includes('meet the hiring team') || tx.includes('job poster') || tx.includes('hiring manager'));
                });
                if (sec) {
                  const link = sec.querySelector('a[href*="/in/"]');
                  if (link) {
                    hmUrl = link.href || '';
                    hmName = (link.innerText || '').trim().split('\\n')[0].slice(0, 80);
                  }
                }
                return { lds, bodyText, jdText, hmName, hmUrl };
            }"""
        )
    except Exception:
        return {}, ""
    if not isinstance(raw, dict):
        return {}, ""
    body_text = str(raw.get("bodyText") or "")
    jd_text = str(raw.get("jdText") or "")
    intel = parse_job_intel_payload(
        body_text=body_text,
        ld_json_blocks=list(raw.get("lds") or []),
        hiring_manager_name=str(raw.get("hmName") or ""),
        hiring_manager_url=str(raw.get("hmUrl") or ""),
    )
    # Preserve paragraph and bullet newlines so the in-app JD Reader renders cleanly
    raw_jd = (jd_text or body_text).replace("\r\n", "\n")
    jd_lines: list[str] = []
    prev_blank = False
    for ln in raw_jd.split("\n"):
        cleaned_ln = re.sub(r"[ \t]+", " ", ln).strip()
        if not cleaned_ln:
            if not prev_blank and jd_lines:
                jd_lines.append("")
            prev_blank = True
        else:
            jd_lines.append(cleaned_ln)
            prev_blank = False
    jd_snippet = "\n".join(jd_lines).strip()[:3500]
    intel["jd_chars"] = len(jd_snippet)
    return intel, jd_snippet


BLOCKER_PATTERNS = (
    ("captcha", ("captcha", "hcaptcha", "recaptcha", "verify you are human", "cloudflare", "turnstile")),
    ("login_required", ("sign in to continue", "log in to apply", "authwall", "join now to apply")),
)


def detect_blocker(page: Page) -> str | None:
    """Detect login walls or anti-bot/CAPTCHA gates without attempting to bypass them."""
    url_l = page.url.lower()
    if any(tok in url_l for tok in ("/login", "/authwall", "/checkpoint", "/challenge", "captcha")):
        return f"Verification or login required at {page.url}"
    try:
        body_text = (page.locator("body").inner_text(timeout=3000) or "").lower()[:4000]
    except Exception:
        return None
    for label, markers in BLOCKER_PATTERNS:
        if any(m in body_text for m in markers):
            return f"{label} detected on page"
    return None


def goto_and_wait(
    page: Page,
    url: str,
    ready_selector: str,
    *,
    timeout_ms: int = 35000,
    ready_ms: int = 8000,
    settle_ms: int = 250,
) -> bool:
    """Navigate (DOMContentLoaded) and wait for the results selector instead of a fixed sleep.

    Raises RuntimeError at once on a CAPTCHA / login wall (never bypassed). Returns False when the
    selector never appeared (caller treats that as "no results"). settle_ms is a short hydration
    pause only after the selector appeared.
    """
    page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
    try:
        page.wait_for_selector(ready_selector, state="attached", timeout=ready_ms)
        found = True
    except Exception:
        found = False
    blocker = detect_blocker(page)
    if blocker:
        raise RuntimeError(blocker)
    if found and settle_ms > 0:
        page.wait_for_timeout(settle_ms)
    return found


def extract_text_first(root: Locator, selectors: tuple[str, ...]) -> str:
    for sel in selectors:
        try:
            loc = root.locator(sel).first
            if loc.count() > 0:
                text = loc.inner_text(timeout=1500).strip()
                if text:
                    return " ".join(text.split())
        except Exception:
            continue
    return ""


def click_first_visible(page: Page, selectors: tuple[str, ...], timeout_ms: int = 3500) -> str | None:
    for sel in selectors:
        try:
            loc = page.locator(sel).first
            if loc.count() > 0 and loc.is_visible(timeout=timeout_ms):
                loc.click(timeout=timeout_ms)
                return sel
        except Exception:
            continue
    return None


def _try_fill_input(locator: Locator, value: str) -> bool:
    if not value:
        return False
    try:
        if not locator.is_visible(timeout=1000) or not locator.is_editable(timeout=1000):
            return False
        current = locator.input_value(timeout=1000).strip()
        if current:
            return False
        locator.fill(value, timeout=2000)
        return True
    except Exception:
        return False


def _get_field_context(page: Page, locator: Locator) -> str:
    """Collect label, aria-label, placeholder, and name text for an input/select/textarea."""
    parts: list[str] = []
    for attr in ("aria-label", "placeholder", "name", "id"):
        try:
            val = locator.get_attribute(attr, timeout=300)
            if val:
                parts.append(val)
        except Exception:
            pass
    try:
        el_id = locator.get_attribute("id", timeout=300)
        if el_id:
            lbl = page.locator(f"label[for='{el_id}']").first
            if lbl.count() > 0:
                txt = lbl.inner_text(timeout=400).strip()
                if txt:
                    parts.append(txt)
    except Exception:
        pass
    try:
        parent_lbl = locator.locator("xpath=ancestor::label[1]").first
        if parent_lbl.count() > 0:
            txt = parent_lbl.inner_text(timeout=400).strip()
            if txt:
                parts.append(txt)
    except Exception:
        pass
    return " ".join(parts).lower()


def prefill_common_fields(page: Page, config: AppConfig, job_title: str = "") -> tuple[list[str], bool]:
    """Best-effort pre-fill of standard empty inputs, selects, cover notes, and resume upload.

    Never clicks the final Submit button.
    """
    filled: list[str] = []
    uploaded_resume = False
    cand = config.candidate

    field_rules: list[tuple[str, tuple[str, ...], str]] = [
        ("email", ("input[type='email']", "input[name*='email' i]", "input[id*='email' i]"), cand.email),
        ("phone", ("input[type='tel']", "input[name*='phone' i]", "input[id*='phone' i]", "input[name*='mobile' i]"), cand.phone),
        ("first_name", ("input[name*='first' i]", "input[id*='first' i]"), cand.first_name),
        ("last_name", ("input[name*='last' i]", "input[id*='last' i]"), cand.last_name),
        ("full_name", ("input[name='name' i]", "input[name*='fullname' i]", "input[id*='fullname' i]"), cand.full_name),
        ("linkedin", ("input[name*='linkedin' i]", "input[id*='linkedin' i]"), cand.linkedin_url),
        ("portfolio", ("input[name*='portfolio' i]", "input[name*='website' i]", "input[name*='github' i]"), cand.portfolio_url),
        ("city", ("input[name*='city' i]", "input[id*='city' i]"), cand.city),
    ]

    for label, selectors, value in field_rules:
        if not value:
            continue
        for sel in selectors:
            try:
                loc = page.locator(sel).first
                if loc.count() > 0 and _try_fill_input(loc, value):
                    filled.append(label)
                    break
            except Exception:
                continue

    # Combine screening answers with standard candidate fields (current salary checked before generic salary)
    qa_map: dict[str, str] = {}
    if cand.current_salary_idr:
        qa_map["current salary"] = cand.current_salary_idr
        qa_map["present salary"] = cand.current_salary_idr
        qa_map["gaji saat ini"] = cand.current_salary_idr
        qa_map["gaji sekarang"] = cand.current_salary_idr
    if cand.expected_salary_idr:
        qa_map["expected salary"] = cand.expected_salary_idr
        qa_map["desired salary"] = cand.expected_salary_idr
        qa_map["gaji yang diharapkan"] = cand.expected_salary_idr
    qa_map.update(config.screening_answers)
    if cand.expected_salary_idr and "salary" not in qa_map:
        qa_map["salary"] = cand.expected_salary_idr
        qa_map["gaji"] = cand.expected_salary_idr
    if cand.notice_period_days and "notice" not in qa_map:
        qa_map["notice"] = cand.notice_period_days
    if cand.years_of_experience and "experience" not in qa_map:
        qa_map["experience"] = cand.years_of_experience
    if cand.linkedin_url and "linkedin" not in qa_map:
        qa_map["linkedin"] = cand.linkedin_url
    if cand.portfolio_url and "github" not in qa_map:
        qa_map["github"] = cand.portfolio_url

    # Fill text/number inputs and cover-note textareas using <label> + attributes
    try:
        inputs = page.locator("input[type='text'], input[type='number'], textarea")
        count = min(inputs.count(), 30)
        for i in range(count):
            inp = inputs.nth(i)
            try:
                if not inp.is_visible(timeout=400) or not inp.is_editable(timeout=400):
                    continue
                if inp.input_value(timeout=400).strip():
                    continue
                meta = _get_field_context(page, inp)
                if not meta:
                    continue
                tag = inp.evaluate("el => el.tagName.toLowerCase()")
                cover = cand.resolved_cover_note(job_title or page.title())
                if tag == "textarea" and cover and any(
                    k in meta for k in ("cover", "message", "note", "introduce", "summary", "why", "tentang")
                ):
                    inp.fill(cover, timeout=1500)
                    filled.append("cover_note")
                    continue
                for key, answer in qa_map.items():
                    if key in meta and answer:
                        inp.fill(answer, timeout=1500)
                        filled.append(f"qa:{key}")
                        break
            except Exception:
                continue
    except Exception:
        pass

    # Fill <select> dropdowns matching screening_answers
    if qa_map:
        try:
            selects = page.locator("select")
            count = min(selects.count(), 15)
            for i in range(count):
                sel_el = selects.nth(i)
                try:
                    if not sel_el.is_visible(timeout=400):
                        continue
                    meta = _get_field_context(page, sel_el)
                    if not meta:
                        continue
                    for key, answer in qa_map.items():
                        if key in meta and answer:
                            options = sel_el.locator("option").all_inner_texts()
                            match_opt = next((o for o in options if answer.lower() in o.lower()), None)
                            if match_opt:
                                sel_el.select_option(label=match_opt, timeout=1500)
                                filled.append(f"select:{key}")
                            break
                except Exception:
                    continue
        except Exception:
            pass

    # Resume file input (if configured and file exists)
    resume = cand.resolved_resume_path(job_title or page.title())
    if resume:
        try:
            file_inputs = page.locator("input[type='file']")
            if file_inputs.count() > 0:
                file_inputs.first.set_input_files(str(resume), timeout=5000)
                uploaded_resume = True
                filled.append(f"resume:{resume.name}")
        except Exception:
            pass

    return filled, uploaded_resume


class BaseAdapter:
    name: str = ""
    needs_browser: bool = True  # False = search() works with page=None (no task window opened)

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
        raise NotImplementedError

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
        raise NotImplementedError

    def prepare_application(self, page: Page, job_url: str, config: AppConfig) -> PrefillReport:
        raise NotImplementedError
