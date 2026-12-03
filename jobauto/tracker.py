"""SQLite job tracker with deduplication and CSV export."""
from __future__ import annotations

import csv
import datetime
import hashlib
import json
import re
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import urlparse, urlunparse

from .config import DEFAULT_DB_PATH

VALID_STATUSES = ("new", "shortlisted", "applied", "interview", "offer", "rejected", "skipped", "failed", "archived")


@dataclass
class TrackedJob:
    id: int
    platform: str
    external_id: str
    title: str
    company: str
    location: str
    url: str
    easy_apply: bool
    score: int
    match_reason: str
    status: str
    notes: str
    discovered_at: str
    updated_at: str
    cv_used: str = ""
    applied_at: str = ""
    salary: str = ""
    work_mode: str = ""
    description: str = ""
    interview_at: str = ""
    interview_link: str = ""
    hr_name: str = ""
    portal_stage: str = ""
    last_synced_at: str = ""
    intel_json: str = ""


def normalize_url(url: str) -> str:
    parsed = urlparse(url.strip())
    clean = parsed._replace(fragment="")
    return urlunparse(clean).rstrip("/")


def role_company_fingerprint(title: str, company: str) -> str:
    """Normalized key to detect identical job postings across different platforms."""
    comp = company.lower()
    comp = re.sub(r"\([^)]*\)", " ", comp)
    comp = re.sub(r"\b(pt|cv|tbk|persero|inc|ltd|pte|llc|co|corp|indonesia)\b\.?", " ", comp)
    comp_clean = re.sub(r"[^a-z0-9]+", "", comp)

    ttl = title.lower()
    ttl_clean = re.sub(r"[^a-z0-9]+", "", ttl)
    if not comp_clean or not ttl_clean or comp_clean == "unknown":
        return ""
    return f"{comp_clean}::{ttl_clean}"


def _utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()


# Field groups that sync last-writer-wins, each with its own epoch-ms clock column.
_JOB_TS_GROUPS: dict[str, tuple[str, ...]] = {
    "status_ts": ("status", "portal_stage"),
    "notes_ts": ("notes",),
    "interview_ts": ("interview_at", "interview_link", "hr_name"),
    "intel_ts": ("intel_json",),
}
JOB_TS_COLUMNS: tuple[str, ...] = tuple(_JOB_TS_GROUPS)
_SQL_NOW_MS = "CAST((julianday('now') - 2440587.5) * 86400000 AS INTEGER)"


def event_signature(ev: dict[str, Any]) -> str:
    return "|".join(
        (
            str(ev.get("platform") or "").lower(),
            str(ev.get("company") or "").lower(),
            str(ev.get("title") or "").lower(),
            str(ev.get("old_status") or ""),
            str(ev.get("new_status") or ""),
            str(ev.get("new_stage") or ""),
            str(ev.get("created_at") or "")[:16],
        )
    )


def event_uuid(ev: dict[str, Any]) -> str:
    """Deterministic id for legacy events (same on every device that backfills the same row)."""
    return hashlib.sha1(event_signature(ev).encode("utf-8")).hexdigest()[:32]


class JobTracker:
    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = Path(db_path) if db_path else DEFAULT_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    platform TEXT NOT NULL,
                    external_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    company TEXT NOT NULL,
                    location TEXT NOT NULL,
                    url TEXT NOT NULL UNIQUE,
                    easy_apply INTEGER NOT NULL DEFAULT 0,
                    score INTEGER NOT NULL DEFAULT 0,
                    match_reason TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'new',
                    notes TEXT NOT NULL DEFAULT '',
                    discovered_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    cv_used TEXT NOT NULL DEFAULT '',
                    applied_at TEXT NOT NULL DEFAULT '',
                    salary TEXT NOT NULL DEFAULT '',
                    work_mode TEXT NOT NULL DEFAULT '',
                    description TEXT NOT NULL DEFAULT '',
                    interview_at TEXT NOT NULL DEFAULT '',
                    interview_link TEXT NOT NULL DEFAULT '',
                    hr_name TEXT NOT NULL DEFAULT '',
                    portal_stage TEXT NOT NULL DEFAULT '',
                    last_synced_at TEXT NOT NULL DEFAULT '',
                    UNIQUE(platform, external_id)
                )
                """
            )
            # Safe additive migration for existing databases
            existing_cols = {row["name"] for row in conn.execute("PRAGMA table_info(jobs)")}
            for col_name in (
                "cv_used",
                "applied_at",
                "salary",
                "work_mode",
                "description",
                "interview_at",
                "interview_link",
                "hr_name",
                "portal_stage",
                "last_synced_at",
                "intel_json",
            ):
                if col_name not in existing_cols:
                    conn.execute(f"ALTER TABLE jobs ADD COLUMN {col_name} TEXT NOT NULL DEFAULT ''")
            # Cloud sync per-field-group LWW clocks (epoch ms). Backfilled once from updated_at.
            for col_name in JOB_TS_COLUMNS:
                if col_name not in existing_cols:
                    conn.execute(f"ALTER TABLE jobs ADD COLUMN {col_name} INTEGER NOT NULL DEFAULT 0")
                    conn.execute(
                        f"UPDATE jobs SET {col_name} = CAST((julianday(updated_at) - 2440587.5) * 86400000 AS INTEGER) "
                        f"WHERE {col_name} = 0 AND updated_at != '' AND julianday(updated_at) IS NOT NULL"
                    )
            # Triggers stamp a group's clock whenever any writer changes it without setting the clock itself
            # (the cloud merge sets clocks explicitly, so the WHEN guard skips it).
            for col_name, fields in _JOB_TS_GROUPS.items():
                changed = " OR ".join(f"NEW.{f} IS NOT OLD.{f}" for f in fields)
                conn.execute(
                    f"CREATE TRIGGER IF NOT EXISTS trg_jobs_{col_name} AFTER UPDATE OF {', '.join(fields)} ON jobs "
                    f"WHEN NEW.{col_name} = OLD.{col_name} AND ({changed}) BEGIN "
                    f"UPDATE jobs SET {col_name} = MAX(OLD.{col_name} + 1, {_SQL_NOW_MS}) WHERE id = NEW.id; END"
                )
            conn.execute(
                "CREATE TRIGGER IF NOT EXISTS trg_jobs_insert_status_ts AFTER INSERT ON jobs "
                f"WHEN NEW.status_ts = 0 AND NEW.status != 'new' BEGIN UPDATE jobs SET status_ts = {_SQL_NOW_MS} WHERE id = NEW.id; END"
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS status_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id INTEGER NOT NULL,
                    title TEXT NOT NULL DEFAULT '',
                    company TEXT NOT NULL DEFAULT '',
                    platform TEXT NOT NULL DEFAULT '',
                    old_status TEXT NOT NULL DEFAULT '',
                    new_status TEXT NOT NULL DEFAULT '',
                    old_stage TEXT NOT NULL DEFAULT '',
                    new_stage TEXT NOT NULL DEFAULT '',
                    source TEXT NOT NULL DEFAULT 'portal',
                    seen INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_status_events_created ON status_events(created_at DESC)")
            ev_cols = {row["name"] for row in conn.execute("PRAGMA table_info(status_events)")}
            if "uuid" not in ev_cols:
                conn.execute("ALTER TABLE status_events ADD COLUMN uuid TEXT NOT NULL DEFAULT ''")
                for r in conn.execute("SELECT * FROM status_events WHERE uuid = ''").fetchall():
                    conn.execute("UPDATE status_events SET uuid = ? WHERE id = ?", (event_uuid(dict(r)), int(r["id"])))
            conn.execute(
                "CREATE TRIGGER IF NOT EXISTS trg_status_events_uuid AFTER INSERT ON status_events WHEN NEW.uuid = '' BEGIN "
                "UPDATE status_events SET uuid = lower(hex(randomblob(16))) WHERE id = NEW.id; END"
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS company_reviews (
                    company_key TEXT PRIMARY KEY,
                    company_name TEXT NOT NULL DEFAULT '',
                    review_json TEXT NOT NULL DEFAULT '{}',
                    updated_at TEXT NOT NULL DEFAULT ''
                )
                """
            )

    def upsert_job(
        self,
        *,
        platform: str,
        external_id: str,
        title: str,
        company: str,
        location: str,
        url: str,
        easy_apply: bool = False,
        score: int = 0,
        match_reason: str = "",
        salary: str = "",
        work_mode: str = "",
        description: str = "",
    ) -> tuple[bool, int]:
        """Insert a job if not seen before. Returns (is_new, job_id)."""
        norm_url = normalize_url(url)
        ext_id = external_id.strip() or norm_url
        now = _utc_now()
        desc_clean = (description or "").strip()[:4000]
        fp = role_company_fingerprint(title, company)
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT id, salary, work_mode, description FROM jobs WHERE (platform = ? AND external_id = ?) OR url = ?",
                (platform, ext_id, norm_url),
            ).fetchone()
            if not existing and fp:
                # Prevent same-platform duplicates when search & sync use different URLs/IDs
                # (e.g. Glints /opportunities/jobs/ vs /user/applications/, or Indeed placeholder jk)
                plat_rows = conn.execute(
                    "SELECT id, title, company, salary, work_mode, description FROM jobs WHERE platform = ?",
                    (platform,),
                ).fetchall()
                for cand in plat_rows:
                    if role_company_fingerprint(str(cand["title"]), str(cand["company"])) == fp:
                        existing = cand
                        break
            if existing:
                # Backfill salary/work_mode/description if newly discovered on an existing job
                if (
                    (salary and not existing["salary"])
                    or (work_mode and not existing["work_mode"])
                    or (desc_clean and len(desc_clean) > len(str(existing["description"] or "")) + 30)
                ):
                    conn.execute(
                        "UPDATE jobs SET salary = COALESCE(NULLIF(salary, ''), ?), "
                        "work_mode = COALESCE(NULLIF(work_mode, ''), ?), "
                        "description = CASE WHEN length(?) > length(description) + 30 OR description = '' THEN ? ELSE description END, "
                        "updated_at = ? WHERE id = ?",
                        (salary.strip(), work_mode.strip(), desc_clean, desc_clean, now, int(existing["id"])),
                    )
                return False, int(existing["id"])
            cur = conn.execute(
                """
                INSERT INTO jobs (
                    platform, external_id, title, company, location, url,
                    easy_apply, score, match_reason, status, notes,
                    discovered_at, updated_at, salary, work_mode, description
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'new', '', ?, ?, ?, ?, ?)
                """,
                (
                    platform,
                    ext_id,
                    title.strip(),
                    company.strip(),
                    location.strip(),
                    norm_url,
                    1 if easy_apply else 0,
                    int(score),
                    match_reason,
                    now,
                    now,
                    salary.strip(),
                    work_mode.strip(),
                    desc_clean,
                ),
            )
            return True, int(cur.lastrowid)

    def _row_to_job(self, row: sqlite3.Row) -> TrackedJob:
        keys = row.keys()
        return TrackedJob(
            id=int(row["id"]),
            platform=str(row["platform"]),
            external_id=str(row["external_id"]),
            title=str(row["title"]),
            company=str(row["company"]),
            location=str(row["location"]),
            url=str(row["url"]),
            easy_apply=bool(row["easy_apply"]),
            score=int(row["score"]),
            match_reason=str(row["match_reason"]),
            status=str(row["status"]),
            notes=str(row["notes"]),
            discovered_at=str(row["discovered_at"]),
            updated_at=str(row["updated_at"]),
            cv_used=str(row["cv_used"]) if "cv_used" in keys else "",
            applied_at=str(row["applied_at"]) if "applied_at" in keys else "",
            salary=str(row["salary"]) if "salary" in keys else "",
            work_mode=str(row["work_mode"]) if "work_mode" in keys else "",
            description=str(row["description"]) if "description" in keys else "",
            interview_at=str(row["interview_at"]) if "interview_at" in keys else "",
            interview_link=str(row["interview_link"]) if "interview_link" in keys else "",
            hr_name=str(row["hr_name"]) if "hr_name" in keys else "",
            portal_stage=str(row["portal_stage"]) if "portal_stage" in keys else "",
            last_synced_at=str(row["last_synced_at"]) if "last_synced_at" in keys else "",
            intel_json=str(row["intel_json"]) if "intel_json" in keys else "",
        )

    def update_job_intel(
        self,
        job_id: int,
        intel: dict[str, object],
        *,
        hidden_salary: str = "",
        description: str = "",
    ) -> None:
        import json as _json

        now = _utc_now()
        payload = _json.dumps(intel, ensure_ascii=False)
        sal_clean = (hidden_salary or "").strip()[:60]
        desc_clean = (description or "").strip()[:3500]
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE jobs
                SET intel_json = ?,
                    salary = CASE WHEN salary = '' AND ? != '' THEN ? ELSE salary END,
                    description = CASE WHEN ? != '' AND (description = '' OR length(?) > length(description) + 30) THEN ? ELSE description END,
                    updated_at = ?
                WHERE id = ?
                """,
                (payload, sal_clean, sal_clean, desc_clean, desc_clean, desc_clean, now, int(job_id)),
            )

    def get_job(self, job_id: int) -> TrackedJob | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            return self._row_to_job(row) if row else None

    def list_jobs(
        self,
        *,
        status: str | None = None,
        platform: str | None = None,
        limit: int = 50,
    ) -> list[TrackedJob]:
        clauses: list[str] = []
        params: list[object] = []
        if status:
            clauses.append("status = ?")
            params.append(status)
        if platform:
            clauses.append("platform = ?")
            params.append(platform.lower())
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM jobs {where} ORDER BY score DESC, id DESC LIMIT ?"
        params.append(int(limit))
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
            return [self._row_to_job(r) for r in rows]

    def update_status(
        self,
        job_id: int,
        status: str,
        notes: str | None = None,
        cv_used: str | None = None,
    ) -> None:
        if status not in VALID_STATUSES:
            raise ValueError(f"Invalid status '{status}'. Valid: {', '.join(VALID_STATUSES)}")
        now = _utc_now()
        fields = ["status = ?", "updated_at = ?"]
        params: list[object] = [status, now]
        if notes is not None:
            fields.append("notes = ?")
            params.append(notes)
        if cv_used is not None:
            fields.append("cv_used = ?")
            params.append(cv_used)
        if status == "applied":
            fields.append("applied_at = CASE WHEN applied_at = '' THEN ? ELSE applied_at END")
            params.append(now)
        params.append(job_id)
        with self._connect() as conn:
            conn.execute(f"UPDATE jobs SET {', '.join(fields)} WHERE id = ?", params)
            # If marked applied, auto-skip exact cross-platform 'new' twins so user never double-applies
            if status == "applied":
                cur_row = conn.execute("SELECT title, company, platform FROM jobs WHERE id = ?", (job_id,)).fetchone()
                if cur_row:
                    fp = role_company_fingerprint(str(cur_row["title"]), str(cur_row["company"]))
                    if fp:
                        candidates = conn.execute(
                            "SELECT id, title, company FROM jobs WHERE id != ? AND status = 'new'",
                            (job_id,),
                        ).fetchall()
                        twin_ids = [
                            int(r["id"])
                            for r in candidates
                            if role_company_fingerprint(str(r["title"]), str(r["company"])) == fp
                        ]
                        if twin_ids:
                            ph = ",".join("?" for _ in twin_ids)
                            conn.execute(
                                f"UPDATE jobs SET status = 'skipped', notes = ?, updated_at = ? WHERE id IN ({ph})",
                                [f"Duplicate applied on {cur_row['platform']} (#{job_id})", now, *twin_ids],
                            )

    def cross_platform_map(self) -> dict[int, list[str]]:
        """Return job_id -> list of cross-platform twin labels (e.g. 'applied on linkedin', 'also on glints')."""
        groups: dict[str, list[tuple[int, str, str]]] = {}
        with self._connect() as conn:
            rows = conn.execute("SELECT id, platform, status, title, company FROM jobs").fetchall()
        for r in rows:
            fp = role_company_fingerprint(str(r["title"]), str(r["company"]))
            if fp:
                groups.setdefault(fp, []).append((int(r["id"]), str(r["platform"]), str(r["status"])))
        out: dict[int, list[str]] = {}
        for members in groups.values():
            if len(members) < 2:
                continue
            for jid, plat, _ in members:
                badges: list[str] = []
                for other_id, other_plat, other_st in members:
                    if other_id == jid:
                        continue
                    if other_st in ("applied", "interview", "offer"):
                        badges.append(f"{other_st} on {other_plat}")
                    elif other_plat != plat:
                        badges.append(f"also on {other_plat}")
                if badges:
                    out[jid] = list(dict.fromkeys(badges))[:2]
        return out

    def bulk_update_status(self, job_ids: list[int], status: str) -> int:
        if status not in VALID_STATUSES:
            raise ValueError(f"Invalid status '{status}'. Valid: {', '.join(VALID_STATUSES)}")
        clean_ids = [int(i) for i in job_ids if int(i) > 0]
        if not clean_ids:
            return 0
        now = _utc_now()
        placeholders = ",".join("?" for _ in clean_ids)
        with self._connect() as conn:
            cur = conn.execute(
                f"UPDATE jobs SET status = ?, updated_at = ? WHERE id IN ({placeholders})",
                [status, now, *clean_ids],
            )
            return int(cur.rowcount)

    def stats(self) -> dict[str, int]:
        counts = {s: 0 for s in VALID_STATUSES}
        today_prefix = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
        with self._connect() as conn:
            for row in conn.execute("SELECT status, COUNT(*) AS c FROM jobs GROUP BY status"):
                counts[str(row["status"])] = int(row["c"])
            today_row = conn.execute(
                "SELECT COUNT(*) AS c FROM jobs WHERE applied_at LIKE ? OR (status = 'applied' AND last_synced_at = '' AND updated_at LIKE ?)",
                (today_prefix + "%", today_prefix + "%"),
            ).fetchone()
            applied_today = int(today_row["c"]) if today_row else 0
        counts["total"] = sum(counts.values())
        counts["applied_today"] = applied_today
        return counts

    def analytics(self) -> dict[str, object]:
        """Compute conversion rates by platform and by CV file."""
        by_platform: list[dict[str, object]] = []
        by_cv: list[dict[str, object]] = []
        with self._connect() as conn:
            plat_rows = conn.execute(
                """
                SELECT platform,
                       COUNT(*) AS total,
                       SUM(CASE WHEN status IN ('applied','interview','offer','rejected') THEN 1 ELSE 0 END) AS sent,
                       SUM(CASE WHEN status IN ('interview','offer') THEN 1 ELSE 0 END) AS positive
                FROM jobs
                GROUP BY platform
                ORDER BY sent DESC, total DESC
                """
            ).fetchall()
            for r in plat_rows:
                sent = int(r["sent"] or 0)
                pos = int(r["positive"] or 0)
                rate = round((pos / sent) * 100, 1) if sent > 0 else 0.0
                by_platform.append(
                    {"platform": str(r["platform"]), "total": int(r["total"]), "sent": sent, "positive": pos, "rate_pct": rate}
                )

            cv_rows = conn.execute(
                """
                SELECT CASE WHEN cv_used = '' THEN '(Unspecified)' ELSE cv_used END AS cv_label,
                       COUNT(*) AS sent,
                       SUM(CASE WHEN status IN ('interview','offer') THEN 1 ELSE 0 END) AS positive
                FROM jobs
                WHERE status IN ('applied','interview','offer','rejected')
                GROUP BY cv_label
                ORDER BY sent DESC
                """
            ).fetchall()
            for r in cv_rows:
                sent = int(r["sent"] or 0)
                pos = int(r["positive"] or 0)
                rate = round((pos / sent) * 100, 1) if sent > 0 else 0.0
                by_cv.append({"cv": str(r["cv_label"]), "sent": sent, "positive": pos, "rate_pct": rate})

        return {"by_platform": by_platform, "by_cv": by_cv, "counts": self.stats()}

    def update_job_details(
        self,
        job_id: int,
        *,
        notes: str | None = None,
        interview_at: str | None = None,
        interview_link: str | None = None,
        hr_name: str | None = None,
        description: str | None = None,
        status: str | None = None,
    ) -> None:
        """Update editable detail fields (notes, interview schedule, HR contact, JD text)."""
        if status is not None:
            self.update_status(job_id, status)
        now = _utc_now()
        fields = ["updated_at = ?"]
        params: list[object] = [now]
        if notes is not None:
            fields.append("notes = ?")
            params.append(notes)
        if interview_at is not None:
            fields.append("interview_at = ?")
            params.append(interview_at.strip())
        if interview_link is not None:
            fields.append("interview_link = ?")
            params.append(interview_link.strip())
        if hr_name is not None:
            fields.append("hr_name = ?")
            params.append(hr_name.strip())
        if description is not None:
            fields.append("description = ?")
            params.append(description.strip()[:6000])
        if len(fields) == 1:
            return
        params.append(job_id)
        with self._connect() as conn:
            conn.execute(f"UPDATE jobs SET {', '.join(fields)} WHERE id = ?", params)

    def apply_portal_sync(
        self,
        records: list[object],
        *,
        import_missing: bool = True,
    ) -> dict[str, object]:
        """Reconcile synced portal/Gmail application statuses into SQLite without ever downgrading stages."""
        stage_rank = {"new": 0, "shortlisted": 1, "skipped": 1, "failed": 1, "applied": 2, "interview": 3, "offer": 4}

        def _stage_label_priority(lbl: str) -> int:
            low = (lbl or "").strip().lower()
            if not low or low in ("applied", "lamaran terkirim", "synced", "archived", "submitted"):
                return 0
            if any(k in low for k in ("gmail:", "linkedin dm", "interview", "wawancara", "assessment", "psikotes", "undangan", "offer", "not selected", "belum sesuai", "rejected", "ditolak")):
                return 3
            if any(k in low for k in ("chat", "shortlist", "seleksi", "test", "tes")):
                return 2
            if any(k in low for k in ("viewed", "downloaded", "review", "dilihat")):
                return 1
            return 1
        now = _utc_now()
        updated = 0
        imported = 0
        promoted: list[dict[str, object]] = []

        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM jobs").fetchall()
            all_jobs = [self._row_to_job(r) for r in rows]
            by_url = {normalize_url(j.url): j for j in all_jobs}
            by_ext = {(j.platform, j.external_id): j for j in all_jobs if j.external_id}
            by_fp: dict[str, TrackedJob] = {}
            for j in all_jobs:
                fp = role_company_fingerprint(j.title, j.company)
                if fp and (fp not in by_fp or stage_rank.get(j.status, 0) > stage_rank.get(by_fp[fp].status, 0)):
                    by_fp[fp] = j

            for rec in records:
                plat = str(getattr(rec, "platform", "")).lower().strip()
                title = str(getattr(rec, "title", "")).strip()
                company = str(getattr(rec, "company", "")).strip()
                url = normalize_url(str(getattr(rec, "url", "")).strip())
                ext_id = str(getattr(rec, "external_id", "")).strip()
                new_st = str(getattr(rec, "mapped_status", "applied")).strip().lower()
                stage_lbl = str(getattr(rec, "stage_label", "")).strip()[:80]
                src = str(getattr(rec, "source", "portal")).strip()
                if new_st not in VALID_STATUSES:
                    new_st = "applied"

                fp = role_company_fingerprint(title, company)
                existing = by_url.get(url) or (by_ext.get((plat, ext_id)) if ext_id else None) or (by_fp.get(fp) if fp else None)

                if existing:
                    old_st = existing.status
                    # Respect manually archived past/closed applications (e.g. old offers/jobs from prior years)
                    if old_st == "archived":
                        continue
                    target_st = old_st
                    if new_st == "rejected":
                        if old_st not in ("offer", "rejected"):
                            target_st = "rejected"
                    elif old_st not in ("rejected", "offer") and stage_rank.get(new_st, 0) > stage_rank.get(old_st, 0):
                        target_st = new_st

                    old_stage = existing.portal_stage or ""
                    changed_stage = target_st != old_st
                    # Stage Priority Guard: never let a generic portal label ('Applied' / 'Viewed by HR')
                    # overwrite a richer stage label ('Gmail: ...', 'HR Chat Started', 'Interview', etc.)!
                    old_prio = _stage_label_priority(old_stage)
                    new_prio = _stage_label_priority(stage_lbl)
                    allow_label_update = bool(
                        stage_lbl
                        and stage_lbl != old_stage
                        and (changed_stage or new_prio > old_prio or (new_prio == old_prio and old_prio < 3))
                    )
                    changed_label = allow_label_update
                    effective_stage = stage_lbl if (changed_stage or changed_label) else ""
                    rec_date_iso = str(getattr(rec, "applied_date_iso", "") or "").strip()
                    sync_applied_at = (
                        f"{rec_date_iso}T00:00:00+00:00"
                        if rec_date_iso
                        else (now if bool(getattr(rec, "applied_today", False)) else "")
                    )
                    existing_date_only = (existing.applied_at or "")[:10]
                    # Always honor the exact platform applied date when portal sync parsed one
                    needs_date_fix = bool(
                        sync_applied_at
                        and (
                            not existing.applied_at
                            or (src == "portal" and rec_date_iso and existing_date_only != rec_date_iso)
                        )
                    )
                    # Upgrade synthetic '?jobauto_sync=' URL to real public job page URL when portal sync discovers it!
                    needs_url_upgrade = bool(
                        "?jobauto_sync=" in (existing.url or "")
                        and url
                        and "?jobauto_sync=" not in url
                        and url not in by_url
                    )
                    if changed_stage or changed_label or needs_date_fix or needs_url_upgrade:
                        conn.execute(
                            """
                            UPDATE jobs
                            SET status = ?,
                                portal_stage = CASE WHEN ? != '' THEN ? ELSE portal_stage END,
                                applied_at = CASE WHEN ? THEN ? ELSE applied_at END,
                                url = CASE WHEN ? THEN ? ELSE url END,
                                last_synced_at = ?,
                                updated_at = ?
                            WHERE id = ?
                            """,
                            (
                                target_st,
                                effective_stage,
                                effective_stage,
                                1 if needs_date_fix else 0,
                                sync_applied_at,
                                1 if needs_url_upgrade else 0,
                                url,
                                now,
                                now,
                                existing.id,
                            ),
                        )
                        existing.status = target_st
                        if effective_stage:
                            existing.portal_stage = effective_stage
                        if needs_date_fix:
                            existing.applied_at = sync_applied_at
                        if needs_url_upgrade:
                            by_url.pop(normalize_url(existing.url), None)
                            existing.url = url
                            by_url[url] = existing
                        updated += 1
                        meaningful_label_change = bool(
                            changed_label
                            and effective_stage.lower() not in ("applied", "lamaran terkirim", "synced", "")
                        )
                        if changed_stage or meaningful_label_change:
                            conn.execute(
                                """
                                INSERT INTO status_events (
                                    job_id, title, company, platform,
                                    old_status, new_status, old_stage, new_stage,
                                    source, seen, created_at
                                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                                """,
                                (
                                    existing.id,
                                    existing.title,
                                    existing.company,
                                    existing.platform,
                                    old_st,
                                    target_st,
                                    old_stage,
                                    effective_stage or stage_lbl,
                                    src,
                                    now,
                                ),
                            )
                        if changed_stage:
                            promoted.append(
                                {
                                    "job_id": existing.id,
                                    "title": existing.title,
                                    "company": existing.company,
                                    "platform": existing.platform,
                                    "old_status": old_st,
                                    "new_status": target_st,
                                    "portal_stage": stage_lbl,
                                    "source": src,
                                }
                            )
                    # If this job is already applied/interview/offer/rejected on the portal, skip any stale 'new' twin
                    if fp and target_st in ("applied", "interview", "offer", "rejected"):
                        twin_rows = conn.execute(
                            "SELECT id, title, company FROM jobs WHERE id != ? AND status = 'new' AND platform = ?",
                            (existing.id, existing.platform),
                        ).fetchall()
                        for trw in twin_rows:
                            if role_company_fingerprint(str(trw["title"]), str(trw["company"])) == fp:
                                conn.execute(
                                    "UPDATE jobs SET status = 'skipped', notes = CASE WHEN notes = '' THEN ? ELSE notes END, updated_at = ? WHERE id = ?",
                                    (f"Already applied (#{existing.id})", now, int(trw["id"])),
                                )
                elif import_missing and src == "portal" and title and company and url:
                    rec_date_iso = str(getattr(rec, "applied_date_iso", "") or "").strip()
                    imp_applied_at = (
                        f"{rec_date_iso}T00:00:00+00:00"
                        if rec_date_iso
                        else (now if bool(getattr(rec, "applied_today", False)) else "")
                    )
                    imp_loc = str(getattr(rec, "location", "") or "").strip()[:120]
                    imp_sal = str(getattr(rec, "salary", "") or "").strip()[:48]
                    cur = conn.execute(
                        """
                        INSERT OR IGNORE INTO jobs (
                            platform, external_id, title, company, location, url,
                            easy_apply, score, match_reason, status, notes,
                            discovered_at, updated_at, applied_at, salary, portal_stage, last_synced_at
                        ) VALUES (?, ?, ?, ?, ?, ?, 0, 5, 'synced from portal', ?, '', ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            plat,
                            ext_id or url,
                            title,
                            company,
                            imp_loc,
                            url,
                            new_st,
                            now,
                            now,
                            imp_applied_at,
                            imp_sal,
                            stage_lbl,
                            now,
                        ),
                    )
                    if cur.rowcount and cur.lastrowid:
                        imported += 1
                        new_job = TrackedJob(
                            id=int(cur.lastrowid),
                            platform=plat,
                            external_id=ext_id or url,
                            title=title,
                            company=company,
                            location=imp_loc,
                            url=url,
                            easy_apply=False,
                            score=5,
                            match_reason="synced from portal",
                            status=new_st,
                            notes="",
                            discovered_at=now,
                            updated_at=now,
                            applied_at=imp_applied_at,
                            salary=imp_sal,
                            portal_stage=stage_lbl,
                            last_synced_at=now,
                        )
                        by_url[url] = new_job
                        if fp:
                            by_fp[fp] = new_job

        return {"checked": len(records), "updated": updated, "imported": imported, "promoted": promoted}

    def list_status_events(
        self,
        *,
        days: int = 14,
        unread_only: bool = False,
        limit: int = 50,
    ) -> list[dict[str, object]]:
        cutoff = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=max(1, int(days)))).isoformat(timespec="seconds")
        sql = "SELECT * FROM status_events WHERE created_at >= ?"
        params: list[object] = [cutoff]
        if unread_only:
            sql += " AND seen = 0"
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(max(1, min(200, int(limit))))
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [
            {
                "id": int(r["id"]),
                "job_id": int(r["job_id"]),
                "title": str(r["title"] or ""),
                "company": str(r["company"] or ""),
                "platform": str(r["platform"] or ""),
                "old_status": str(r["old_status"] or ""),
                "new_status": str(r["new_status"] or ""),
                "old_stage": str(r["old_stage"] or ""),
                "new_stage": str(r["new_stage"] or ""),
                "source": str(r["source"] or "portal"),
                "seen": bool(r["seen"]),
                "created_at": str(r["created_at"] or ""),
            }
            for r in rows
        ]

    def count_unread_events(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS n FROM status_events WHERE seen = 0").fetchone()
            return int(row["n"]) if row else 0

    def mark_events_seen(self, event_ids: list[int] | None = None) -> int:
        with self._connect() as conn:
            if event_ids:
                clean = [int(x) for x in event_ids]
                qmarks = ",".join("?" for _ in clean)
                cur = conn.execute(f"UPDATE status_events SET seen = 1 WHERE id IN ({qmarks}) AND seen = 0", clean)
            else:
                cur = conn.execute("UPDATE status_events SET seen = 1 WHERE seen = 0")
            return int(cur.rowcount or 0)

    def archive_ghosted_applied(self, *, min_days: int = 30) -> int:
        """Archive stale 'applied' jobs older than min_days that have no active HR progression."""
        cutoff = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=max(7, int(min_days)))).isoformat(timespec="seconds")
        now = _utc_now()
        active_stage_words = ("viewed", "chat", "review", "shortlist", "interview", "assess", "test", "offer", "dilihat")
        archived = 0
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, applied_at, discovered_at, portal_stage FROM jobs WHERE status = 'applied'"
            ).fetchall()
            to_archive: list[int] = []
            for r in rows:
                st_low = str(r["portal_stage"] or "").lower().strip()
                if st_low == "archived":
                    to_archive.append(int(r["id"]))
                    continue
                ref_ts = str(r["applied_at"] or r["discovered_at"] or "").strip()
                if not ref_ts or ref_ts >= cutoff:
                    continue
                if any(w in st_low for w in active_stage_words):
                    continue
                to_archive.append(int(r["id"]))
            if to_archive:
                qmarks = ",".join("?" for _ in to_archive)
                cur = conn.execute(
                    f"UPDATE jobs SET status = 'archived', updated_at = ? WHERE id IN ({qmarks})",
                    [now, *to_archive],
                )
                archived = int(cur.rowcount or 0)
        return archived

    def list_upcoming_interviews(self, limit: int = 10) -> list[TrackedJob]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM jobs
                WHERE status = 'interview' OR interview_at != ''
                ORDER BY CASE WHEN interview_at = '' THEN 1 ELSE 0 END, interview_at ASC, updated_at DESC
                LIMIT ?
                """,
                (int(limit),),
            ).fetchall()
            return [self._row_to_job(r) for r in rows]

    def list_followup_due(self, min_days: int = 5, max_days: int = 14, limit: int = 5) -> list[tuple[TrackedJob, int]]:
        """Return applied jobs aged [min_days..max_days] without response, ordered by best match."""
        now = datetime.datetime.now(datetime.timezone.utc)
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM jobs
                WHERE status = 'applied' AND applied_at != ''
                ORDER BY score DESC, applied_at DESC
                LIMIT 250
                """
            ).fetchall()
        due: list[tuple[TrackedJob, int]] = []
        for r in rows:
            raw_ts = str(r["applied_at"] or "").strip()
            if not raw_ts:
                continue
            try:
                dt = datetime.datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=datetime.timezone.utc)
            except ValueError:
                continue
            days = (now - dt).days
            if min_days <= days <= max_days:
                due.append((self._row_to_job(r), days))
                if len(due) >= limit:
                    break
        return due

    def skip_company(self, company_name: str) -> int:
        target = company_name.strip().lower()
        if not target:
            return 0
        now = _utc_now()
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE jobs SET status = 'skipped', notes = 'Company blocked', updated_at = ? "
                "WHERE lower(company) = ? AND status IN ('new', 'shortlisted')",
                (now, target),
            )
            return int(cur.rowcount)

    def export_csv(self, output_path: Path | str) -> Path:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        jobs = self.list_jobs(limit=10000)
        fieldnames = [
            "id",
            "platform",
            "status",
            "score",
            "easy_apply",
            "title",
            "company",
            "location",
            "work_mode",
            "salary",
            "url",
            "match_reason",
            "cv_used",
            "applied_at",
            "notes",
            "discovered_at",
            "updated_at",
        ]
        with out.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            for j in jobs:
                writer.writerow(
                    {
                        "id": j.id,
                        "platform": j.platform,
                        "status": j.status,
                        "score": j.score,
                        "easy_apply": "yes" if j.easy_apply else "no",
                        "title": j.title,
                        "company": j.company,
                        "location": j.location,
                        "work_mode": j.work_mode,
                        "salary": j.salary,
                        "url": j.url,
                        "match_reason": j.match_reason,
                        "cv_used": j.cv_used,
                        "applied_at": j.applied_at,
                        "notes": j.notes,
                        "discovered_at": j.discovered_at,
                        "updated_at": j.updated_at,
                    }
                )
        return out

    def get_company_review(self, company_key: str) -> dict[str, Any] | None:
        key = (company_key or "").strip().lower()
        if not key:
            return None
        with self._connect() as conn:
            row = conn.execute(
                "SELECT company_key, company_name, review_json, updated_at FROM company_reviews WHERE company_key=?",
                (key,),
            ).fetchone()
            if not row:
                return None
            try:
                data = json.loads(row["review_json"] or "{}")
                if isinstance(data, dict):
                    data.setdefault("company_key", row["company_key"])
                    data.setdefault("company", row["company_name"])
                    data.setdefault("checked_at", row["updated_at"])
                    return data
            except Exception:
                return None
        return None

    def save_company_review(self, company_key: str, company_name: str, payload: dict[str, Any]) -> None:
        key = (company_key or "").strip().lower()
        if not key:
            return
        now = str(payload.get("checked_at") or _utc_now())
        raw = json.dumps(payload, ensure_ascii=False)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO company_reviews (company_key, company_name, review_json, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(company_key) DO UPDATE SET
                    company_name=excluded.company_name,
                    review_json=excluded.review_json,
                    updated_at=excluded.updated_at
                """,
                (key, company_name or "", raw, now),
            )

    def list_company_reviews(self) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT company_key, company_name, review_json, updated_at FROM company_reviews"
            ).fetchall()
            for r in rows:
                try:
                    data = json.loads(r["review_json"] or "{}")
                    if isinstance(data, dict):
                        data.setdefault("company_key", r["company_key"])
                        data.setdefault("company", r["company_name"])
                        data.setdefault("checked_at", r["updated_at"])
                        out[str(r["company_key"])] = data
                except Exception:
                    continue
        return out
