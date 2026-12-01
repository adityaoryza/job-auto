"""Multi-industry CV PDF text extractor and automatic profile/keyword generator."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any


def extract_pdf_text(pdf_path: Path | str) -> str:
    """Extract plain text from a PDF using pypdf, PyPDF2, or PyMuPDF (fitz)."""
    path = Path(pdf_path)
    if not path.is_file():
        return ""

    # 1. pypdf (primary lightweight pure-Python dependency)
    try:
        import pypdf  # type: ignore

        reader = pypdf.PdfReader(str(path))
        return "\n".join((page.extract_text() or "") for page in reader.pages)
    except Exception:
        pass

    # 2. PyPDF2 fallback
    try:
        import PyPDF2  # type: ignore

        reader = PyPDF2.PdfReader(str(path))
        return "\n".join((page.extract_text() or "") for page in reader.pages)
    except Exception:
        pass

    # 3. PyMuPDF (fitz) fallback
    try:
        import fitz  # type: ignore

        doc = fitz.open(str(path))
        try:
            return "\n".join(page.get_text("text") for page in doc)
        finally:
            doc.close()
    except Exception:
        return ""


# Broad cross-industry catalog: (role_keyword, domain_group, trigger_weights, filter_weights)
ROLE_CATALOG: list[tuple[str, str, dict[str, int], dict[str, int]]] = [
    # Tech & Engineering
    ("Odoo Developer", "tech", {"odoo": 8, "owl framework": 5, "qweb": 5, "peppol": 3}, {"odoo": 5, "erp": 3, "owl": 3, "python": 3}),
    ("Python Developer", "tech", {"python": 5, "django": 4, "fastapi": 4, "flask": 4}, {"python": 4, "backend": 2, "postgresql": 2}),
    ("Backend Engineer", "tech", {"backend": 5, "back-end": 5, "rest api": 4, "microservices": 4, "postgresql": 3, "express.js": 3, "node.js": 3}, {"backend": 3, "back-end": 3, "node.js": 2, "postgresql": 2, "rest api": 2}),
    ("Fullstack Engineer", "tech", {"fullstack": 6, "full-stack": 6, "full stack": 6, "react": 3, "laravel": 3}, {"fullstack": 3, "full-stack": 3, "node": 2, "react": 2, "laravel": 2}),
    ("Frontend Developer", "tech", {"frontend": 6, "front-end": 6, "react.js": 4, "vue.js": 4, "next.js": 4, "tailwind": 3}, {"frontend": 4, "react": 3, "vue": 3, "javascript": 2, "typescript": 2}),
    ("Software Engineer", "tech", {"software engineer": 5, "software developer": 5, "docker": 2, "git": 1}, {"software engineer": 2, "developer": 1, "docker": 2}),
    ("Mobile Developer", "tech", {"flutter": 6, "react native": 6, "kotlin": 5, "swift": 5, "android developer": 6, "ios developer": 6}, {"flutter": 4, "react native": 4, "android": 3, "ios": 3}),
    ("QA Engineer", "tech", {"quality assurance": 6, "qa engineer": 6, "playwright": 5, "selenium": 5, "cypress": 5, "test automation": 5}, {"qa": 4, "quality assurance": 4, "test": 2, "automation": 3}),
    ("Data Analyst", "tech", {"data analyst": 6, "tableau": 4, "power bi": 4, "bigquery": 3, "data visualization": 4}, {"data analyst": 4, "sql": 3, "power bi": 3, "tableau": 3}),
    ("DevOps Engineer", "tech", {"devops": 6, "kubernetes": 5, "terraform": 5, "ci/cd": 4, "aws": 3}, {"devops": 4, "docker": 2, "kubernetes": 3, "cloud": 2}),
    ("UI/UX Designer", "design", {"ui/ux": 6, "ux designer": 6, "ui designer": 6, "figma": 5, "wireframe": 4}, {"ui/ux": 5, "figma": 4, "product design": 3}),
    # Customer Support, Admin & Operations
    ("Customer Service", "support", {"customer service": 7, "customer inquiries": 5, "complaints": 4, "call center": 5, "concentrix": 4}, {"customer service": 5, "customer support": 4, "client support": 3}),
    ("Customer Support", "support", {"customer support": 7, "customer-focused": 5, "customer satisfaction": 4, "helpdesk": 5, "live chat": 4}, {"customer support": 5, "customer service": 4, "communication": 2}),
    ("Admin Support", "ops", {"administrative": 5, "admin": 4, "microsoft word": 3, "microsoft excel": 3, "excel": 2, "data entry": 4}, {"admin": 3, "administrative": 3, "data entry": 3, "operations": 2}),
    # Language, Education & Content
    ("English Translator", "language", {"translation": 7, "translated": 6, "translator": 7, "interpreter": 5, "english to indonesian": 6}, {"translator": 5, "translation": 5, "interpreter": 4, "english": 2}),
    ("English Teacher", "education", {"english education": 7, "teaching assistant": 6, "teaching": 5, "classroom": 4, "kampus mengajar": 5, "lesson": 4}, {"english teacher": 5, "english tutor": 4, "teacher": 4, "teaching": 3}),
    ("Content Creator", "creative", {"content creation": 7, "content creator": 7, "social media": 5, "video editing": 5, "tiktok": 4, "instagram": 4}, {"content creator": 5, "social media": 4, "video editor": 3}),
    ("Content Writer", "creative", {"content writer": 7, "copywriter": 6, "copywriting": 6, "engaging content": 5, "blog": 3, "seo": 4}, {"content writer": 5, "copywriter": 4, "writing": 3}),
    ("Digital Marketing", "marketing", {"digital marketing": 7, "google ads": 5, "meta ads": 5, "seo": 4, "sem": 4, "campaign": 3}, {"digital marketing": 5, "marketing": 3, "social media": 3, "seo": 3}),
    # Business, Finance, HR, Design
    ("Graphic Designer", "design", {"graphic design": 7, "photoshop": 5, "illustrator": 5, "canva": 4}, {"graphic designer": 5, "graphic design": 4, "visual design": 3}),
    ("Video Editor", "creative", {"video editing": 6, "video editor": 7, "premiere": 5, "capcut": 4, "after effects": 5}, {"video editor": 5, "video editing": 4}),
    ("Human Resources", "hr", {"human resources": 7, "recruitment": 6, "talent acquisition": 6, "onboarding": 4, "hris": 5}, {"human resources": 5, "hr": 4, "recruitment": 4, "talent acquisition": 4}),
    ("Accounting Staff", "finance", {"accounting": 7, "accountant": 7, "bookkeeping": 5, "tax": 4, "jurnal": 4, "financial statement": 5}, {"accounting": 5, "accountant": 5, "finance": 3, "tax": 3}),
    ("Finance Staff", "finance", {"financial reporting": 6, "accounts payable": 6, "accounts receivable": 6, "cash flow": 5, "treasury": 5, "general ledger": 6, "finance staff": 7}, {"finance": 4, "accounting": 3, "treasury": 3}),
    ("Business Development", "sales", {"business development": 7, "b2b": 4, "lead generation": 5, "partnership": 4, "account executive": 6}, {"business development": 5, "account executive": 4, "sales": 3}),
]

KNOWN_CITIES: list[tuple[str, str]] = [
    ("yogyakarta", "Yogyakarta"),
    ("jogja", "Yogyakarta"),
    ("sleman", "Yogyakarta"),
    ("jakarta", "Jakarta"),
    ("bandung", "Bandung"),
    ("surabaya", "Surabaya"),
    ("semarang", "Semarang"),
    ("malang", "Malang"),
    ("tangerang", "Tangerang"),
    ("bekasi", "Bekasi"),
    ("depok", "Depok"),
    ("bogor", "Bogor"),
    ("bali", "Bali"),
    ("denpasar", "Bali"),
    ("medan", "Medan"),
    ("makassar", "Makassar"),
    ("batam", "Batam"),
    ("surakarta", "Surakarta"),
    ("solo", "Surakarta"),
    ("singapore", "Singapore"),
    ("kuala lumpur", "Kuala Lumpur"),
]


def _word_hit(text_low: str, phrase: str) -> int:
    esc = re.escape(phrase.lower().strip())
    pre = r"\b" if phrase[0].isalnum() else ""
    suf = r"\b" if phrase[-1].isalnum() else ""
    return len(re.findall(pre + esc + suf, text_low))


def _extract_name(lines: list[str]) -> tuple[str, str, str]:
    skip_tokens = ("curriculum", "resume", "cv", "http", "@", "linkedin", "github", "indonesia", "summary", "profile")
    for line in lines[:8]:
        clean = " ".join(line.split()).strip(" |•-–—")
        if not clean or len(clean) > 48:
            continue
        low = clean.lower()
        if any(tok in low for tok in skip_tokens):
            continue
        if sum(ch.isdigit() for ch in clean) > 0:
            continue
        words = [w for w in clean.split() if re.match(r"^[A-Za-z'.-]+$", w)]
        if 1 <= len(words) <= 5 and len(words) == len(clean.split()):
            full = " ".join(w.title() if w.isupper() else w for w in words)
            first = full.split()[0]
            last = " ".join(full.split()[1:])
            return full, first, last
    return "", "", ""


def build_profile_from_cv_text(
    text: str,
    *,
    resume_path: str = "",
    existing_profile: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Parse CV text and return a complete profile.json dictionary tailored to the candidate."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    joined = "\n".join(lines)
    low = joined.lower()

    full_name, first_name, last_name = _extract_name(lines)

    email_m = re.search(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+", joined)
    email = email_m.group(0) if email_m else ""

    phone = ""
    for pm in re.finditer(r"(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{2,4}\)?[\s.-]?)?\d{3,4}[\s.-]?\d{3,5}", joined):
        digits = re.sub(r"\D", "", pm.group(0))
        if 9 <= len(digits) <= 15 and not (len(digits) == 8 and digits.startswith("20")):
            phone = ("+" + digits) if pm.group(0).strip().startswith("+") else digits
            break

    li_m = re.search(r"(?:https?://)?(?:www\.)?linkedin\.com/in/[a-zA-Z0-9_-]+", joined, re.I)
    linkedin_url = ""
    if li_m:
        raw_li = li_m.group(0)
        linkedin_url = raw_li if raw_li.lower().startswith("http") else "https://www." + raw_li.lstrip("w.")

    gh_m = re.search(r"(?:https?://)?(?:www\.)?github\.com/[a-zA-Z0-9_.-]+", joined, re.I)
    portfolio_url = ""
    if gh_m:
        raw_gh = gh_m.group(0)
        portfolio_url = raw_gh if raw_gh.lower().startswith("http") else "https://" + raw_gh

    # Detect city & country (prefer header lines first)
    header_low = "\n".join(lines[:5]).lower()
    city = ""
    for token, canonical in KNOWN_CITIES:
        if _word_hit(header_low, token) > 0:
            city = canonical
            break
    if not city:
        for token, canonical in KNOWN_CITIES:
            if _word_hit(low, token) > 0:
                city = canonical
                break
    country = "Singapore" if city == "Singapore" else ("Malaysia" if city == "Kuala Lumpur" else "Indonesia")

    # Years of experience & GPA
    exp_m = re.search(r"(\d+(?:\.\d+)?)\s*\+?\s*(?:years?|yrs?|tahun)\b", low)
    years_exp = exp_m.group(1) if exp_m else "1"

    gpa_m = re.search(r"gpa\s*[:\-]?\s*([0-4]\.\d{1,2})", low)
    gpa = gpa_m.group(1) if gpa_m else ""

    # Score roles across ROLE_CATALOG
    scored_roles: list[tuple[int, str, str, dict[str, int]]] = []
    top_section = "\n".join(lines[:20]).lower()
    for role_name, domain, triggers, filter_weights in ROLE_CATALOG:
        pts = 0
        for trig, w in triggers.items():
            hits = _word_hit(low, trig)
            if hits > 0:
                pts += w * min(hits, 3)
                if _word_hit(top_section, trig) > 0:
                    pts += w
        if pts >= 5:
            scored_roles.append((pts, role_name, domain, filter_weights))

    scored_roles.sort(key=lambda x: -x[0])
    chosen = scored_roles[:5]

    if chosen:
        keywords = [r[1] for r in chosen]
        domains = {r[2] for r in chosen}
        merged_weights: dict[str, int] = {}
        for _, _, _, fw in chosen:
            for k, w in fw.items():
                merged_weights[k] = max(merged_weights.get(k, 0), w)
    else:
        keywords = ["Staff", "Associate"]
        domains = {"general"}
        merged_weights = {"staff": 2, "specialist": 2, "associate": 2}

    must_include_any = list(merged_weights.keys())

    # Build domain-aware exclusions
    exclude_titles = ["director", "vp", "vice president", "head of", "principal", "chief"]
    try:
        exp_float = float(years_exp)
    except ValueError:
        exp_float = 1.0
    if exp_float >= 1.5:
        exclude_titles.extend(["intern", "internship", "magang"])
    if exp_float < 4.0:
        exclude_titles.extend(["manager", "team lead", "tech lead", "architect"])
    if "tech" not in domains:
        exclude_titles.extend(["software engineer", "developer", "programmer", "devops", "fullstack", "backend"])
    elif not any("QA" in r[1] for r in chosen):
        exclude_titles.extend(["qa", "quality assurance", "tester"])

    locations = []
    if city and city not in ("Indonesia", "Singapore"):
        locations.append(city)
    locations.extend(["Indonesia", "Remote"])
    if "tech" in domains and "Singapore" not in locations:
        locations.append("Singapore")
    locations = list(dict.fromkeys(locations))[:3]

    allowed_locs = [
        "indonesia", "jakarta", "yogyakarta", "jogja", "sleman", "bandung",
        "surabaya", "tangerang", "bekasi", "semarang", "malang", "bali",
        "remote", "wfh", "work from home", "singapore", "singapura", "malaysia",
    ]
    if city and city.lower() not in allowed_locs:
        allowed_locs.append(city.lower())

    top_roles_str = " & ".join(keywords[:2])
    cover_note = (
        f"Hi team, I am interested in this opportunity and bring relevant experience in {top_roles_str}. "
        f"I have attached my resume for your review and would welcome the chance to discuss how I can contribute."
    )

    base = json_clone(existing_profile) if existing_profile else {}
    cand_old = base.get("candidate", {})

    screening: dict[str, str] = dict(base.get("screening_answers") or {})
    screening["years of experience"] = years_exp
    screening.setdefault("notice period", cand_old.get("notice_period_days") or "30")
    screening.setdefault("english", "Advanced" if "english" in low else "Professional")
    screening.setdefault("relocate", "Yes")
    if gpa:
        screening["gpa"] = gpa

    return {
        "candidate": {
            "full_name": full_name or cand_old.get("full_name", ""),
            "first_name": first_name or cand_old.get("first_name", ""),
            "last_name": last_name or cand_old.get("last_name", ""),
            "email": email or cand_old.get("email", ""),
            "phone": phone or cand_old.get("phone", ""),
            "city": city or cand_old.get("city", ""),
            "country": country or cand_old.get("country", "Indonesia"),
            "linkedin_url": linkedin_url or cand_old.get("linkedin_url", ""),
            "portfolio_url": portfolio_url or cand_old.get("portfolio_url", ""),
            "resume_path": resume_path or cand_old.get("resume_path", ""),
            "resume_by_keyword": cand_old.get("resume_by_keyword") or {},
            "years_of_experience": years_exp,
            "current_salary_idr": cand_old.get("current_salary_idr", ""),
            "expected_salary_idr": cand_old.get("expected_salary_idr", ""),
            "expected_salary_max_idr": cand_old.get("expected_salary_max_idr", ""),
            "notice_period_days": cand_old.get("notice_period_days") or "30",
            "work_authorization": "Yes",
            "cover_note": cover_note,
            "cover_note_by_keyword": cand_old.get("cover_note_by_keyword") or {},
        },
        "search": {
            "keywords": keywords,
            "locations": locations,
            "remote_only": False,
            "easy_apply_only": True,
            "early_applicant_only": False,
            "posted_within_minutes": 1440,
            "max_results_per_query": 20,
            "platforms": ["linkedin", "jobstreet", "glints", "dealls", "kalibrr", "indeed"],
        },
        "filters": {
            "must_include_any": must_include_any,
            "keyword_weights": merged_weights,
            "exclude_title_keywords": list(dict.fromkeys(exclude_titles)),
            "exclude_companies": (base.get("filters") or {}).get("exclude_companies") or [],
            "allowed_locations": allowed_locs,
            "min_score": 2,
        },
        "screening_answers": screening,
    }


def json_clone(obj: dict[str, Any]) -> dict[str, Any]:
    import json

    return json.loads(json.dumps(obj))
