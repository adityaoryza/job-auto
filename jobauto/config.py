"""Configuration loading and validation for job-auto."""
from __future__ import annotations

import json
import os
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

IS_FROZEN = bool(getattr(sys, "frozen", False))
BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
ROOT_DIR = Path(sys.executable).resolve().parent if IS_FROZEN else Path(__file__).resolve().parent.parent

AUTH_DIR = ROOT_DIR / ".auth"
DATA_DIR = ROOT_DIR / "data"
EVIDENCE_DIR = ROOT_DIR / "evidence"
DEFAULT_PROFILE_PATH = ROOT_DIR / "profile.json"
EXAMPLE_PROFILE_PATH = BUNDLE_DIR / "profile.example.json"
DEFAULT_DB_PATH = DATA_DIR / "jobs.db"


def ensure_default_profile(target: Path | None = None) -> Path:
    """Create profile.json from profile.example.json on first launch if missing."""
    dest = target or DEFAULT_PROFILE_PATH
    if not dest.is_file() and EXAMPLE_PROFILE_PATH.is_file():
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(EXAMPLE_PROFILE_PATH, dest)
    (ROOT_DIR / "resumes").mkdir(parents=True, exist_ok=True)
    return dest


@dataclass
class CandidateProfile:
    full_name: str = ""
    first_name: str = ""
    last_name: str = ""
    email: str = ""
    phone: str = ""
    city: str = ""
    country: str = ""
    linkedin_url: str = ""
    portfolio_url: str = ""
    resume_path: str = ""
    years_of_experience: str = ""
    current_salary_idr: str = ""
    expected_salary_idr: str = ""
    expected_salary_max_idr: str = ""
    notice_period_days: str = ""
    work_authorization: str = ""
    cover_note: str = ""
    cover_note_by_keyword: dict[str, str] = field(default_factory=dict)
    resume_by_keyword: dict[str, str] = field(default_factory=dict)

    def _resolve_file(self, raw_path: str) -> Path | None:
        if not raw_path:
            return None
        path = Path(os.path.expanduser(raw_path))
        if not path.is_absolute():
            path = ROOT_DIR / path
        return path if path.is_file() else None

    def resolved_resume_path(self, job_title: str = "") -> Path | None:
        title_l = job_title.lower()
        for kw, raw_path in self.resume_by_keyword.items():
            if kw and kw in title_l and raw_path:
                candidate = self._resolve_file(raw_path)
                if candidate:
                    return candidate
        return self._resolve_file(self.resume_path)

    def resolved_cover_note(self, job_title: str = "") -> str:
        title_l = job_title.lower()
        for kw, note in self.cover_note_by_keyword.items():
            if kw and kw in title_l and note:
                return note
        return self.cover_note


@dataclass
class SearchConfig:
    keywords: list[str] = field(default_factory=list)
    locations: list[str] = field(default_factory=list)
    remote_only: bool = False
    easy_apply_only: bool = True
    early_applicant_only: bool = False
    posted_within_minutes: int | None = None
    max_results_per_query: int = 20
    platforms: list[str] = field(
        default_factory=lambda: ["linkedin", "jobstreet", "glints", "kalibrr", "indeed"]
    )


@dataclass
class FilterConfig:
    must_include_any: list[str] = field(default_factory=list)
    keyword_weights: dict[str, int] = field(default_factory=dict)
    exclude_title_keywords: list[str] = field(default_factory=list)
    exclude_companies: list[str] = field(default_factory=list)
    allowed_locations: list[str] = field(default_factory=list)
    min_score: int = 1


@dataclass
class AppConfig:
    candidate: CandidateProfile
    search: SearchConfig
    filters: FilterConfig
    screening_answers: dict[str, str] = field(default_factory=dict)


def _as_str_list(value: Any) -> list[str]:
    if not value:
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def load_config(path: Path | str | None = None) -> AppConfig:
    cfg_path = Path(path) if path else DEFAULT_PROFILE_PATH
    if not cfg_path.exists():
        raise FileNotFoundError(
            f"Profile config not found at {cfg_path}. "
            f"Copy profile.example.json to profile.json and fill in your details."
        )
    with cfg_path.open("r", encoding="utf-8") as handle:
        raw = json.load(handle)

    cand_raw = raw.get("candidate", {})
    candidate = CandidateProfile(
        full_name=str(cand_raw.get("full_name", "")).strip(),
        first_name=str(cand_raw.get("first_name", "")).strip(),
        last_name=str(cand_raw.get("last_name", "")).strip(),
        email=str(cand_raw.get("email", "")).strip(),
        phone=str(cand_raw.get("phone", "")).strip(),
        city=str(cand_raw.get("city", "")).strip(),
        country=str(cand_raw.get("country", "")).strip(),
        linkedin_url=str(cand_raw.get("linkedin_url", "")).strip(),
        portfolio_url=str(cand_raw.get("portfolio_url", "")).strip(),
        resume_path=str(cand_raw.get("resume_path", "")).strip(),
        years_of_experience=str(cand_raw.get("years_of_experience", "")).strip(),
        current_salary_idr=str(cand_raw.get("current_salary_idr", "")).strip(),
        expected_salary_idr=str(cand_raw.get("expected_salary_idr", "")).strip(),
        expected_salary_max_idr=str(cand_raw.get("expected_salary_max_idr", "")).strip(),
        notice_period_days=str(cand_raw.get("notice_period_days", "")).strip(),
        work_authorization=str(cand_raw.get("work_authorization", "")).strip(),
        cover_note=str(cand_raw.get("cover_note", "")).strip(),
        cover_note_by_keyword={
            str(k).strip().lower(): str(v).strip()
            for k, v in (cand_raw.get("cover_note_by_keyword") or {}).items()
            if str(k).strip() and str(v).strip()
        },
        resume_by_keyword={
            str(k).strip().lower(): str(v).strip()
            for k, v in (cand_raw.get("resume_by_keyword") or {}).items()
            if str(k).strip() and str(v).strip()
        },
    )

    search_raw = raw.get("search", {})
    raw_within = search_raw.get("posted_within_minutes")
    posted_within = int(raw_within) if raw_within not in (None, "", 0) else None
    search = SearchConfig(
        keywords=_as_str_list(search_raw.get("keywords")),
        locations=_as_str_list(search_raw.get("locations")),
        remote_only=bool(search_raw.get("remote_only", False)),
        easy_apply_only=bool(search_raw.get("easy_apply_only", True)),
        early_applicant_only=bool(search_raw.get("early_applicant_only", False)),
        posted_within_minutes=posted_within,
        max_results_per_query=max(1, int(search_raw.get("max_results_per_query", 20))),
        platforms=[p.lower() for p in _as_str_list(search_raw.get("platforms"))]
        or ["linkedin", "jobstreet", "glints", "kalibrr", "indeed"],
    )

    filter_raw = raw.get("filters", {})
    filters = FilterConfig(
        must_include_any=[k.lower() for k in _as_str_list(filter_raw.get("must_include_any"))],
        keyword_weights={
            str(k).strip().lower(): int(v)
            for k, v in (filter_raw.get("keyword_weights") or {}).items()
            if str(k).strip()
        },
        exclude_title_keywords=[k.lower() for k in _as_str_list(filter_raw.get("exclude_title_keywords"))],
        exclude_companies=[c.lower() for c in _as_str_list(filter_raw.get("exclude_companies"))],
        allowed_locations=[loc.lower() for loc in _as_str_list(filter_raw.get("allowed_locations"))],
        min_score=int(filter_raw.get("min_score", 1)),
    )

    screening_raw = raw.get("screening_answers", {})
    screening_answers = {
        str(k).strip().lower(): str(v).strip()
        for k, v in screening_raw.items()
        if str(k).strip()
    }

    return AppConfig(
        candidate=candidate,
        search=search,
        filters=filters,
        screening_answers=screening_answers,
    )
