"""Offline CV-vs-JD skill gap analyzer and optional BYOK AI assistant (Gemini / OpenAI / Ollama)."""
from __future__ import annotations

import json
import re
import urllib.request
from typing import Any

from .config import AppConfig

# Multi-industry skill lexicon for deterministic offline JD-vs-CV matching
SKILL_LEXICON: tuple[str, ...] = (
    # Tech & Engineering
    "python", "odoo", "erp", "django", "fastapi", "flask", "postgresql", "postgres", "mysql",
    "sql", "docker", "kubernetes", "aws", "gcp", "azure", "linux", "git", "ci/cd",
    "javascript", "typescript", "react", "vue", "angular", "next.js", "node.js", "express",
    "golang", "go", "java", "spring", "php", "laravel", "ruby", "rails", "c#", ".net",
    "rest api", "graphql", "microservices", "redis", "rabbitmq", "kafka", "terraform",
    "playwright", "selenium", "cypress", "qa", "automation", "flutter", "react native",
    "swift", "kotlin", "android", "ios", "machine learning", "data analysis", "pandas",
    "tableau", "power bi", "figma", "ui/ux", "tailwind", "html", "css",
    # Customer Service & Ops
    "customer service", "customer support", "zendesk", "freshdesk", "intercom", "live chat",
    "ticketing", "crm", "hubspot", "salesforce", "sla", "escalation", "troubleshooting",
    "helpdesk", "onboarding", "client relations", "telemarketing", "call center",
    # Translation & Teaching
    "translation", "translator", "proofreading", "localization", "subtitling", "copyediting",
    "bilingual", "english", "ielts", "toefl", "tesol", "tefl", "teaching", "curriculum",
    "lesson planning", "classroom management", "tutoring", "edtech", "e-learning",
    # Marketing, Content & Writing
    "copywriting", "content writing", "seo", "sem", "google ads", "meta ads", "social media",
    "digital marketing", "google analytics", "canva", "email marketing", "branding", "pr",
    # Business, Admin, Finance, HR, Sales
    "excel", "spreadsheet", "google sheets", "microsoft office", "data entry", "administration",
    "accounting", "bookkeeping", "tax", "brevet", "accurate", "jurnal", "sap", "audit",
    "recruitment", "talent acquisition", "hris", "payroll", "employee relations",
    "b2b", "b2c", "lead generation", "negotiation", "account management", "project management",
    "agile", "scrum", "jira", "notion", "communication", "problem solving",
)


def _has_term(text_lower: str, term: str) -> bool:
    t = term.strip().lower()
    if not t:
        return False
    esc = re.escape(t)
    pre = r"\b" if t[0].isalnum() else ""
    suf = r"\b" if t[-1].isalnum() else ""
    return bool(re.search(pre + esc + suf, text_lower))


def analyze_skill_gap(
    cv_text: str,
    job_title: str,
    job_text: str = "",
    *,
    keyword_weights: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Compare skills mentioned in the job against candidate CV & profile keywords."""
    jd_lower = f"{job_title}\n{job_text}".lower()
    profile_kws = [k.strip().lower() for k in (keyword_weights or {}).keys() if k.strip()]
    cv_lower = (cv_text or "").lower() + " " + " ".join(profile_kws)

    pool: list[str] = []
    seen: set[str] = set()
    for term in [*profile_kws, *SKILL_LEXICON]:
        tl = term.strip().lower()
        if tl and tl not in seen:
            seen.add(tl)
            pool.append(tl)

    matched: list[str] = []
    missing: list[str] = []
    for term in pool:
        if _has_term(jd_lower, term):
            if _has_term(cv_lower, term):
                matched.append(term)
            else:
                missing.append(term)

    total = len(matched) + len(missing)
    match_pct = round((len(matched) / total) * 100) if total > 0 else (100 if matched else 0)
    return {
        "matched": matched[:14],
        "missing": missing[:12],
        "match_pct": match_pct,
    }


def _offline_synthesize(
    mode: str,
    *,
    job_title: str,
    company: str,
    cfg: AppConfig,
    gap: dict[str, Any],
    question: str = "",
) -> str:
    """Deterministic, concise, non-robotic template generator that works 100% offline."""
    cand = cfg.candidate
    name = cand.full_name or "Applicant"
    exp = f"{cand.years_of_experience} years of experience" if cand.years_of_experience else "hands-on experience"
    skills = gap.get("matched") or list(cfg.filters.keyword_weights.keys())[:4]
    skills_txt = ", ".join(s.title() if len(s) > 3 else s.upper() for s in skills[:4]) or "the core requirements"
    comp = company or "your team"
    portfolio_line = f"Portfolio: {cand.portfolio_url}" if cand.portfolio_url else (f"LinkedIn: {cand.linkedin_url}" if cand.linkedin_url else "")

    if mode == "cold_dm":
        return (
            f"Hi! I saw the {job_title} opening at {comp} and just submitted my application. "
            f"I bring {exp} working with {skills_txt}, and I'd love to contribute right away. "
            f"Happy to share any extra details or jump on a quick intro call if helpful. Thank you!\n"
            f"— {name}" + (f" ({cand.linkedin_url})" if cand.linkedin_url else "")
        )

    if mode == "screening_answer":
        q_clean = question.strip() or f"Why are you a strong fit for {job_title} at {comp}?"
        q_l = q_clean.lower()
        if any(k in q_l for k in ("salary", "gaji", "compensation", "expectation")):
            if cand.expected_salary_idr and cand.expected_salary_max_idr:
                return f"My expected monthly salary is IDR {int(cand.expected_salary_idr):,} – {int(cand.expected_salary_max_idr):,}, open to discussion based on the full role scope and benefits."
            if cand.expected_salary_idr:
                return f"My expected monthly salary is around IDR {int(cand.expected_salary_idr):,}, flexible depending on responsibilities and total package."
        if any(k in q_l for k in ("notice", "start", "join", "available", "mulai")):
            nd = cand.notice_period_days or "14"
            return f"I am available to join within {nd} days (or sooner if needed)."
        return (
            f"With {exp} in {skills_txt}, I can ramp up quickly as a {job_title} at {comp}. "
            f"My recent work aligns directly with what your team is looking for, and I focus on delivering reliable, measurable outcomes from day one."
        )

    # Default: tailored cover_letter
    base_note = cand.resolved_cover_note(job_title)
    parts = [
        f"Dear {comp} Hiring Team,",
        f"I am excited to apply for the {job_title} position at {comp}. With {exp} focused on {skills_txt}, I am confident I can make an immediate impact on your team.",
    ]
    if base_note and base_note.lower() not in parts[1].lower():
        parts.append(base_note)
    if portfolio_line:
        parts.append(portfolio_line)
    parts.append(f"Thank you for your time and consideration.\n\nBest regards,\n{name}")
    return "\n\n".join(parts)


def _call_llm(provider: str, api_key: str, model: str, base_url: str, prompt: str) -> str:
    prov = provider.strip().lower()
    if prov == "gemini":
        if not api_key:
            raise ValueError("Gemini API key is empty")
        mdl = model.strip() or "gemini-2.0-flash"
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent?key={api_key}"
        payload = {"contents": [{"parts": [{"text": prompt}]}]}
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=25) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        cands = data.get("candidates") or []
        parts = (cands[0].get("content") or {}).get("parts") or [] if cands else []
        text = "".join(str(p.get("text") or "") for p in parts).strip()
        if not text:
            raise ValueError("Empty response from Gemini")
        return text

    if prov == "openai":
        if not api_key:
            raise ValueError("OpenAI-compatible API key is empty")
        mdl = model.strip() or "gpt-4o-mini"
        root = (base_url.strip() or "https://api.openai.com/v1").rstrip("/")
        url = f"{root}/chat/completions"
        payload = {
            "model": mdl,
            "messages": [
                {"role": "system", "content": "You are a concise career writing assistant. Never fabricate facts or experience not in the candidate CV."},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.5,
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=25) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        choices = data.get("choices") or []
        text = str((choices[0].get("message") or {}).get("content") or "").strip() if choices else ""
        if not text:
            raise ValueError("Empty response from OpenAI-compatible API")
        return text

    if prov == "ollama":
        mdl = model.strip() or "llama3.2"
        root = (base_url.strip() or "http://127.0.0.1:11434").rstrip("/")
        url = f"{root}/api/generate"
        payload = {"model": mdl, "prompt": prompt, "stream": False}
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=40) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        text = str(data.get("response") or "").strip()
        if not text:
            raise ValueError("Empty response from Ollama")
        return text

    raise ValueError(f"Unsupported AI provider: {provider}")


def generate_application_text(
    mode: str,
    *,
    job_title: str,
    company: str,
    cfg: AppConfig,
    cv_text: str = "",
    jd_text: str = "",
    question: str = "",
    ai_cfg: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Generate a tailored cover letter, HR cold DM, or screening answer (BYOK LLM or offline)."""
    gap = analyze_skill_gap(cv_text, job_title, jd_text, keyword_weights=cfg.filters.keyword_weights)
    ai = ai_cfg or {}
    provider = str(ai.get("provider") or "offline").strip().lower()
    api_key = str(ai.get("api_key") or "").strip()
    model = str(ai.get("model") or "").strip()
    base_url = str(ai.get("base_url") or "").strip()

    if provider in ("gemini", "openai", "ollama") and (provider == "ollama" or api_key):
        task_instruction = {
            "cover_letter": "Write a crisp, natural, 2-3 paragraph tailored cover letter (max 160 words). No buzzword fluff.",
            "cold_dm": "Write a warm, direct LinkedIn message to an HR/Recruiter (max 70 words) mentioning the role and top matching value.",
            "screening_answer": f"Write a concise, confident answer (max 90 words) to this screening question: {question or 'Why do you want to work here?'}",
        }.get(mode, "Write a concise tailored application note (max 120 words).")

        prompt = (
            f"{task_instruction}\n\n"
            f"Candidate: {cfg.candidate.full_name} ({cfg.candidate.years_of_experience or '?'} yrs exp, {cfg.candidate.city})\n"
            f"Target Role: {job_title} at {company}\n"
            f"Matched Skills: {', '.join(gap['matched']) or 'N/A'}\n"
            f"Missing Skills: {', '.join(gap['missing']) or 'None'}\n"
            f"Candidate CV Excerpt:\n{(cv_text or cfg.candidate.cover_note)[:1800]}\n\n"
            f"Job Description Excerpt:\n{(jd_text or job_title)[:1500]}\n\n"
            "Output ONLY the final message text without markdown wrappers."
        )
        try:
            text = _call_llm(provider, api_key, model, base_url, prompt)
            return {"ok": True, "text": text, "engine": f"{provider}:{model or 'default'}", "skill_gap": gap}
        except Exception as exc:
            fallback = _offline_synthesize(mode, job_title=job_title, company=company, cfg=cfg, gap=gap, question=question)
            return {
                "ok": True,
                "text": fallback,
                "engine": "offline-fallback",
                "warning": f"{provider} error ({exc}) — using offline template.",
                "skill_gap": gap,
            }

    text = _offline_synthesize(mode, job_title=job_title, company=company, cfg=cfg, gap=gap, question=question)
    return {"ok": True, "text": text, "engine": "offline", "skill_gap": gap}
