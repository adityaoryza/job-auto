"""Backendless, zero-cost Google Drive appDataFolder Cloud Sync for Job-Auto Studio.

Uses standard OAuth 2.0 + PKCE (S256) on localhost loopback with scope:
  - https://www.googleapis.com/auth/drive.appdata (private hidden app folder only)
  - openid email profile

Zero third-party dependencies (pure Python stdlib) so the standalone Windows build stays tiny.
"""
from __future__ import annotations

import base64
import datetime
import hashlib
import io
import json
import os
import platform as _platform
import secrets
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

from .tracker import JobTracker, normalize_url, role_company_fingerprint

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://www.googleapis.com/oauth2/v3/userinfo"
GOOGLE_DRIVE_FILES_URL = "https://www.googleapis.com/drive/v3/files"
GOOGLE_DRIVE_UPLOAD_URL = "https://www.googleapis.com/upload/drive/v3/files"

GOOGLE_SCOPES = "https://www.googleapis.com/auth/drive.appdata openid email profile"
CLOUD_SNAPSHOT_NAME = "jobauto-cloud-sync-v1.zip"
MAX_RESUME_BYTES = 15 * 1024 * 1024


def cloud_snapshot_filename(profile_id: str = "default") -> str:
    """Return isolated remote Google Drive snapshot filename for a profile."""
    pid = (profile_id or "default").strip().lower()
    if not pid or pid == "default":
        return CLOUD_SNAPSHOT_NAME
    safe = "".join(ch if (ch.isalnum() or ch in ("-", "_")) else "-" for ch in pid).strip("-")[:48] or "profile"
    return f"jobauto-cloud-sync-{safe}.zip"

# Optional built-in Desktop OAuth Client ID injected at build time via GitHub Secrets (jobauto/_cloud_defaults.py)
try:
    from ._cloud_defaults import EMBEDDED_GOOGLE_CLIENT_ID as _EMB_CID
    from ._cloud_defaults import EMBEDDED_GOOGLE_CLIENT_SECRET as _EMB_CSEC
except Exception:
    _EMB_CID = ""
    _EMB_CSEC = ""

DEFAULT_GOOGLE_CLIENT_ID = (os.environ.get("JOBAUTO_GOOGLE_CLIENT_ID", "").strip() or str(_EMB_CID or "").strip())
DEFAULT_GOOGLE_CLIENT_SECRET = (os.environ.get("JOBAUTO_GOOGLE_CLIENT_SECRET", "").strip() or str(_EMB_CSEC or "").strip())

_STAGE_RANK: dict[str, int] = {
    "new": 0,
    "skipped": 1,
    "failed": 1,
    "shortlisted": 2,
    "applied": 3,
    "interview": 4,
    "offer": 5,
    "rejected": 5,
    "archived": 6,
}

_GENERIC_COMPANY_BADGES = {
    "", "unknown", "penuh waktu", "full time", "full-time", "part time",
    "part-time", "kontrak", "contract", "magang", "internship", "remote", "hybrid", "onsite",
}


def _cloud_stage_priority(lbl: str) -> int:
    low = (lbl or "").strip().lower()
    if not low or low in ("applied", "lamaran terkirim", "synced", "archived", "submitted"):
        return 0
    if any(k in low for k in ("gmail:", "linkedin dm", "interview", "wawancara", "assessment", "psikotes", "undangan", "offer", "not selected", "belum sesuai", "rejected", "ditolak")):
        return 3
    if any(k in low for k in ("chat", "shortlist", "seleksi", "test", "tes")):
        return 2
    return 1

_JOB_COLUMNS: tuple[str, ...] = (
    "platform",
    "external_id",
    "title",
    "company",
    "location",
    "url",
    "easy_apply",
    "score",
    "match_reason",
    "status",
    "notes",
    "discovered_at",
    "updated_at",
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
)


def _utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def generate_pkce_pair() -> tuple[str, str]:
    """Generate RFC 7636 PKCE (code_verifier, S256 code_challenge)."""
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def load_cloud_auth(auth_path: Path) -> dict[str, Any]:
    if not auth_path.is_file():
        return {}
    try:
        data = json.loads(auth_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_cloud_auth(auth_path: Path, data: dict[str, Any]) -> None:
    auth_path.parent.mkdir(parents=True, exist_ok=True)
    auth_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def resolve_oauth_credentials(auth_data: dict[str, Any]) -> tuple[str, str]:
    cid = str(auth_data.get("client_id") or os.environ.get("JOBAUTO_GOOGLE_CLIENT_ID") or DEFAULT_GOOGLE_CLIENT_ID).strip()
    csec = str(
        auth_data.get("client_secret") or os.environ.get("JOBAUTO_GOOGLE_CLIENT_SECRET") or DEFAULT_GOOGLE_CLIENT_SECRET
    ).strip()
    return cid, csec


def build_google_auth_url(
    *,
    client_id: str,
    redirect_uri: str,
    state: str,
    code_challenge: str,
) -> str:
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": GOOGLE_SCOPES,
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    }
    return f"{GOOGLE_AUTH_URL}?{urllib.parse.urlencode(params)}"


def _http_json(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    data: bytes | None = None,
    timeout: int = 25,
) -> dict[str, Any]:
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:400]
        try:
            err_obj = json.loads(body)
            msg = err_obj.get("error_description") or err_obj.get("error", {}).get("message") or err_obj.get("error") or body
        except Exception:
            msg = body or str(exc)
        raise RuntimeError(f"Google API HTTP {exc.code}: {msg}") from exc


def exchange_code_for_tokens(
    *,
    code: str,
    client_id: str,
    client_secret: str,
    redirect_uri: str,
    code_verifier: str,
) -> dict[str, Any]:
    payload: dict[str, str] = {
        "code": code,
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "grant_type": "authorization_code",
        "code_verifier": code_verifier,
    }
    if client_secret:
        payload["client_secret"] = client_secret
    body = urllib.parse.urlencode(payload).encode("utf-8")
    tok = _http_json(
        GOOGLE_TOKEN_URL,
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        data=body,
    )
    expires_in = int(tok.get("expires_in") or 3500)
    tok["expires_at"] = int(time.time()) + expires_in
    return tok


def refresh_access_token(
    *,
    refresh_token: str,
    client_id: str,
    client_secret: str,
) -> dict[str, Any]:
    payload: dict[str, str] = {
        "refresh_token": refresh_token,
        "client_id": client_id,
        "grant_type": "refresh_token",
    }
    if client_secret:
        payload["client_secret"] = client_secret
    body = urllib.parse.urlencode(payload).encode("utf-8")
    tok = _http_json(
        GOOGLE_TOKEN_URL,
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        data=body,
    )
    expires_in = int(tok.get("expires_in") or 3500)
    tok["expires_at"] = int(time.time()) + expires_in
    return tok


def fetch_google_userinfo(access_token: str) -> dict[str, str]:
    info = _http_json(
        GOOGLE_USERINFO_URL,
        headers={"Authorization": f"Bearer {access_token}"},
    )
    return {
        "email": str(info.get("email") or ""),
        "name": str(info.get("name") or ""),
        "picture": str(info.get("picture") or ""),
    }


def ensure_valid_access_token(auth_path: Path) -> tuple[str, dict[str, Any]]:
    auth = load_cloud_auth(auth_path)
    access_token = str(auth.get("access_token") or "")
    refresh_tok = str(auth.get("refresh_token") or "")
    expires_at = int(auth.get("expires_at") or 0)
    if not access_token and not refresh_tok:
        raise RuntimeError("Belum login Google. Klik 'Sign in with Google' terlebih dahulu.")
    if access_token and expires_at > int(time.time()) + 60:
        return access_token, auth
    if not refresh_tok:
        raise RuntimeError("Sesi Google berakhir. Silakan klik 'Sign in with Google' ulang.")
    cid, csec = resolve_oauth_credentials(auth)
    if not cid:
        raise RuntimeError("Google OAuth Client ID belum dikonfigurasi.")
    refreshed = refresh_access_token(refresh_token=refresh_tok, client_id=cid, client_secret=csec)
    auth["access_token"] = str(refreshed.get("access_token") or "")
    auth["expires_at"] = int(refreshed.get("expires_at") or 0)
    if refreshed.get("refresh_token"):
        auth["refresh_token"] = str(refreshed["refresh_token"])
    save_cloud_auth(auth_path, auth)
    return auth["access_token"], auth


# ---------------- Google Drive appDataFolder REST v3 ----------------


def find_cloud_snapshot(access_token: str, filename: str = CLOUD_SNAPSHOT_NAME) -> dict[str, Any] | None:
    params = urllib.parse.urlencode(
        {
            "spaces": "appDataFolder",
            "q": f"name='{filename}' and trashed=false",
            "fields": "files(id,name,modifiedTime,size)",
            "pageSize": "5",
        }
    )
    res = _http_json(
        f"{GOOGLE_DRIVE_FILES_URL}?{params}",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    files = res.get("files") or []
    return files[0] if files else None


def download_cloud_snapshot(access_token: str, file_id: str) -> bytes:
    url = f"{GOOGLE_DRIVE_FILES_URL}/{urllib.parse.quote(file_id)}?alt=media"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {access_token}"}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            return resp.read()
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"Drive download HTTP {exc.code}: {body}") from exc


def upload_cloud_snapshot(
    access_token: str,
    zip_bytes: bytes,
    *,
    existing_file_id: str = "",
    filename: str = CLOUD_SNAPSHOT_NAME,
) -> dict[str, Any]:
    boundary = f"jobauto_sync_{secrets.token_hex(10)}"
    metadata: dict[str, Any] = {"name": filename, "mimeType": "application/zip"}
    if not existing_file_id:
        metadata["parents"] = ["appDataFolder"]

    body = (
        f"--{boundary}\r\n"
        f"Content-Type: application/json; charset=UTF-8\r\n\r\n"
        f"{json.dumps(metadata)}\r\n"
        f"--{boundary}\r\n"
        f"Content-Type: application/zip\r\n\r\n"
    ).encode("utf-8") + zip_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")

    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": f"multipart/related; boundary={boundary}",
        "Content-Length": str(len(body)),
    }
    if existing_file_id:
        url = f"{GOOGLE_DRIVE_UPLOAD_URL}/{urllib.parse.quote(existing_file_id)}?uploadType=multipart&fields=id,name,modifiedTime,size"
        method = "PATCH"
    else:
        url = f"{GOOGLE_DRIVE_UPLOAD_URL}?uploadType=multipart&fields=id,name,modifiedTime,size"
        method = "POST"
    return _http_json(url, method=method, headers=headers, data=body, timeout=60)


# ---------------- Portable Snapshot & Smart Multi-Device Merge ----------------


def _portable_resume_path(raw_path: str) -> str:
    s = (raw_path or "").strip()
    if not s:
        return ""
    norm = s.replace("\\", "/")
    if "/resumes/" in norm.lower():
        idx = norm.lower().rfind("/resumes/")
        return "resumes/" + norm[idx + len("/resumes/") :].lstrip("/")
    if norm.lower().startswith("resumes/"):
        return norm
    return Path(norm).name


def _localize_resume_path(raw_path: str, root_dir: Path) -> str:
    s = (raw_path or "").strip()
    if not s:
        return ""
    norm = s.replace("\\", "/")
    if "/resumes/" in norm.lower():
        fname = norm[norm.lower().rfind("/resumes/") + len("/resumes/") :].lstrip("/")
    elif norm.lower().startswith("resumes/"):
        fname = norm[len("resumes/") :].lstrip("/")
    else:
        fname = Path(norm).name
    cand = root_dir / "resumes" / fname
    return str(cand) if cand.is_file() else s


def _normalize_profile_for_cloud(prof: dict[str, Any]) -> dict[str, Any]:
    out = json.loads(json.dumps(prof))
    cand = out.get("candidate")
    if isinstance(cand, dict):
        if cand.get("resume_path"):
            cand["resume_path"] = _portable_resume_path(str(cand["resume_path"]))
        rbk = cand.get("resume_by_keyword")
        if isinstance(rbk, dict):
            cand["resume_by_keyword"] = {k: _portable_resume_path(str(v)) for k, v in rbk.items() if v}
    return out


def _localize_profile_from_cloud(prof: dict[str, Any], root_dir: Path) -> dict[str, Any]:
    out = json.loads(json.dumps(prof))
    cand = out.get("candidate")
    if isinstance(cand, dict):
        if cand.get("resume_path"):
            cand["resume_path"] = _localize_resume_path(str(cand["resume_path"]), root_dir)
        rbk = cand.get("resume_by_keyword")
        if isinstance(rbk, dict):
            cand["resume_by_keyword"] = {k: _localize_resume_path(str(v), root_dir) for k, v in rbk.items() if v}
    return out


def _export_db_rows(db_path: Path) -> list[dict[str, Any]]:
    if not db_path.is_file():
        return []
    tr = JobTracker(db_path)  # ensures schema migrations exist
    _ = tr
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(f"SELECT {', '.join(_JOB_COLUMNS)} FROM jobs ORDER BY id ASC").fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def _pick_best_applied_at(local_ts: str, cloud_ts: str) -> str:
    a = (local_ts or "").strip()
    b = (cloud_ts or "").strip()
    if not a:
        return b
    if not b:
        return a
    # Prefer exact midnight platform dates ("T00:00:00") over sync-time timestamps
    a_mid = "T00:00:00" in a
    b_mid = "T00:00:00" in b
    if a_mid and not b_mid:
        return a
    if b_mid and not a_mid:
        return b
    return min(a, b)


def merge_jobs_into_db(db_path: Path, cloud_rows: list[dict[str, Any]]) -> dict[str, int]:
    """Row-level smart merge of cloud job rows into a local SQLite tracker DB."""
    tr = JobTracker(db_path)
    _ = tr
    stats = {"inserted": 0, "updated": 0, "kept_local": 0}
    if not cloud_rows:
        return stats

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        existing_rows = [dict(r) for r in conn.execute("SELECT * FROM jobs").fetchall()]
        by_ext: dict[tuple[str, str], dict[str, Any]] = {}
        by_url: dict[str, dict[str, Any]] = {}
        by_fp: dict[tuple[str, str], dict[str, Any]] = {}
        for r in existing_rows:
            plat = str(r.get("platform") or "").lower()
            ext = str(r.get("external_id") or "")
            u = normalize_url(str(r.get("url") or ""))
            fp = role_company_fingerprint(str(r.get("title") or ""), str(r.get("company") or ""))
            if plat and ext:
                by_ext[(plat, ext)] = r
            if u:
                by_url[u] = r
            if plat and fp:
                by_fp[(plat, fp)] = r

        now = _utc_now()
        for c in cloud_rows:
            plat = str(c.get("platform") or "").lower().strip()
            title = str(c.get("title") or "").strip()
            company = str(c.get("company") or "").strip()
            url = normalize_url(str(c.get("url") or ""))
            ext = str(c.get("external_id") or "").strip() or url
            if not plat or not title or not url:
                continue
            fp = role_company_fingerprint(title, company)
            loc = by_ext.get((plat, ext)) or by_url.get(url) or (by_fp.get((plat, fp)) if fp else None)

            if not loc:
                vals = [
                    plat,
                    ext,
                    title,
                    company,
                    str(c.get("location") or ""),
                    url,
                    1 if c.get("easy_apply") else 0,
                    int(c.get("score") or 0),
                    str(c.get("match_reason") or ""),
                    str(c.get("status") or "new"),
                    str(c.get("notes") or ""),
                    str(c.get("discovered_at") or now),
                    str(c.get("updated_at") or now),
                    str(c.get("cv_used") or ""),
                    str(c.get("applied_at") or ""),
                    str(c.get("salary") or ""),
                    str(c.get("work_mode") or ""),
                    str(c.get("description") or "")[:4000],
                    str(c.get("interview_at") or ""),
                    str(c.get("interview_link") or ""),
                    str(c.get("hr_name") or ""),
                    str(c.get("portal_stage") or ""),
                    str(c.get("last_synced_at") or ""),
                    str(c.get("intel_json") or ""),
                ]
                placeholders = ", ".join(["?"] * len(_JOB_COLUMNS))
                cur = conn.execute(
                    f"INSERT OR IGNORE INTO jobs ({', '.join(_JOB_COLUMNS)}) VALUES ({placeholders})",
                    vals,
                )
                if cur.rowcount:
                    stats["inserted"] += 1
                    new_row = dict(zip(_JOB_COLUMNS, vals))
                    new_row["id"] = cur.lastrowid
                    by_ext[(plat, ext)] = new_row
                    by_url[url] = new_row
                    if fp:
                        by_fp[(plat, fp)] = new_row
                continue

            # Merge existing row: higher status rank wins, else newer updated_at
            l_st = str(loc.get("status") or "new")
            c_st = str(c.get("status") or "new")
            l_rank = _STAGE_RANK.get(l_st, 1)
            c_rank = _STAGE_RANK.get(c_st, 1)
            l_upd = str(loc.get("updated_at") or "")
            c_upd = str(c.get("updated_at") or "")

            if c_rank > l_rank:
                win_st = c_st
            elif l_rank > c_rank:
                win_st = l_st
            else:
                win_st = c_st if c_upd > l_upd else l_st

            win_applied = _pick_best_applied_at(str(loc.get("applied_at") or ""), str(c.get("applied_at") or ""))
            win_notes = str(c.get("notes") or "") if (len(str(c.get("notes") or "")) > len(str(loc.get("notes") or "")) or (c_upd > l_upd and c.get("notes"))) else str(loc.get("notes") or "")
            win_desc = str(c.get("description") or "") if len(str(c.get("description") or "")) > len(str(loc.get("description") or "")) else str(loc.get("description") or "")
            win_sal = str(loc.get("salary") or "") or str(c.get("salary") or "")
            win_mode = str(loc.get("work_mode") or "") or str(c.get("work_mode") or "")
            win_iv_at = str(c.get("interview_at") or "") if (c_upd > l_upd and c.get("interview_at")) else (str(loc.get("interview_at") or "") or str(c.get("interview_at") or ""))
            win_iv_link = str(c.get("interview_link") or "") if (c_upd > l_upd and c.get("interview_link")) else (str(loc.get("interview_link") or "") or str(c.get("interview_link") or ""))
            win_hr = str(loc.get("hr_name") or "") or str(c.get("hr_name") or "")
            win_cv = str(loc.get("cv_used") or "") or str(c.get("cv_used") or "")
            l_stg = str(loc.get("portal_stage") or "")
            c_stg = str(c.get("portal_stage") or "")
            lp_stg, cp_stg = _cloud_stage_priority(l_stg), _cloud_stage_priority(c_stg)
            if cp_stg > lp_stg:
                win_stage = c_stg
            elif lp_stg > cp_stg:
                win_stage = l_stg
            else:
                win_stage = c_stg if (c_upd > l_upd and c_stg) else (l_stg or c_stg)
            l_comp = str(loc.get("company") or "")
            if l_comp.strip().lower() in _GENERIC_COMPANY_BADGES and company.strip().lower() not in _GENERIC_COMPANY_BADGES:
                win_comp = company
            elif c_upd > l_upd and company and company.strip().lower() not in _GENERIC_COMPANY_BADGES and l_comp != company:
                win_comp = company
            else:
                win_comp = l_comp or company
            win_intel = str(c.get("intel_json") or "") if len(str(c.get("intel_json") or "")) > len(str(loc.get("intel_json") or "")) else str(loc.get("intel_json") or "")
            win_upd = max(l_upd, c_upd) or now

            changed = (
                win_st != l_st
                or win_comp != l_comp
                or win_applied != str(loc.get("applied_at") or "")
                or win_notes != str(loc.get("notes") or "")
                or win_desc != str(loc.get("description") or "")
                or win_sal != str(loc.get("salary") or "")
                or win_mode != str(loc.get("work_mode") or "")
                or win_iv_at != str(loc.get("interview_at") or "")
                or win_iv_link != str(loc.get("interview_link") or "")
                or win_hr != str(loc.get("hr_name") or "")
                or win_cv != str(loc.get("cv_used") or "")
                or win_stage != l_stg
                or win_intel != str(loc.get("intel_json") or "")
            )
            if changed:
                conn.execute(
                    """
                    UPDATE jobs
                    SET status=?, company=?, applied_at=?, notes=?, description=?, salary=?, work_mode=?,
                        interview_at=?, interview_link=?, hr_name=?, cv_used=?, portal_stage=?,
                        intel_json=?, updated_at=?
                    WHERE id=?
                    """,
                    (
                        win_st,
                        win_comp,
                        win_applied,
                        win_notes,
                        win_desc[:4000],
                        win_sal,
                        win_mode,
                        win_iv_at,
                        win_iv_link,
                        win_hr,
                        win_cv,
                        win_stage,
                        win_intel,
                        win_upd,
                        int(loc["id"]),
                    ),
                )
                stats["updated"] += 1
            else:
                stats["kept_local"] += 1
        conn.commit()
    finally:
        conn.close()
    return stats


def _export_status_events(db_path: Path, limit: int = 200) -> list[dict[str, Any]]:
    if not db_path.is_file():
        return []
    tr = JobTracker(db_path)
    _ = tr
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT job_id, title, company, platform, old_status, new_status, old_stage, new_stage, source, seen, created_at "
            "FROM status_events ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]
    except Exception:
        return []
    finally:
        conn.close()


def merge_status_events_into_db(db_path: Path, cloud_events: list[dict[str, Any]]) -> int:
    if not cloud_events:
        return 0
    tr = JobTracker(db_path)
    _ = tr
    added = 0
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        existing_sigs = {
            (
                str(r["platform"] or "").lower(),
                str(r["company"] or "").lower(),
                str(r["title"] or "").lower(),
                str(r["old_status"] or ""),
                str(r["new_status"] or ""),
                str(r["new_stage"] or ""),
                str(r["created_at"] or "")[:16],
            )
            for r in conn.execute(
                "SELECT platform, company, title, old_status, new_status, new_stage, created_at FROM status_events"
            ).fetchall()
        }
        job_id_by_fp = {
            (str(r["platform"] or "").lower(), role_company_fingerprint(str(r["title"] or ""), str(r["company"] or ""))): int(r["id"])
            for r in conn.execute("SELECT id, platform, title, company FROM jobs").fetchall()
        }
        for ev in reversed(cloud_events):
            plat = str(ev.get("platform") or "").lower()
            comp = str(ev.get("company") or "")
            title = str(ev.get("title") or "")
            sig = (
                plat,
                comp.lower(),
                title.lower(),
                str(ev.get("old_status") or ""),
                str(ev.get("new_status") or ""),
                str(ev.get("new_stage") or ""),
                str(ev.get("created_at") or "")[:16],
            )
            if sig in existing_sigs:
                continue
            local_jid = job_id_by_fp.get((plat, role_company_fingerprint(title, comp)), int(ev.get("job_id") or 0))
            conn.execute(
                """
                INSERT INTO status_events (
                    job_id, title, company, platform,
                    old_status, new_status, old_stage, new_stage,
                    source, seen, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    local_jid,
                    title,
                    comp,
                    plat,
                    str(ev.get("old_status") or ""),
                    str(ev.get("new_status") or ""),
                    str(ev.get("old_stage") or ""),
                    str(ev.get("new_stage") or ""),
                    str(ev.get("source") or "portal"),
                    1 if ev.get("seen") else 0,
                    str(ev.get("created_at") or _utc_now()),
                ),
            )
            existing_sigs.add(sig)
            added += 1
        conn.commit()
    finally:
        conn.close()
    return added


def _referenced_resume_names(prof_obj: dict[str, Any]) -> set[str]:
    names: set[str] = set()
    cand = prof_obj.get("candidate") if isinstance(prof_obj, dict) else None
    if isinstance(cand, dict):
        rp = str(cand.get("resume_path") or "").strip()
        if rp:
            names.add(Path(rp.replace("\\", "/")).name)
        rbk = cand.get("resume_by_keyword")
        if isinstance(rbk, dict):
            for v in rbk.values():
                if v:
                    names.add(Path(str(v).replace("\\", "/")).name)
    return {n for n in names if n}


def mobile_requests_path(root_dir: Path, profile_id: str = "default") -> Path:
    pid = (profile_id or "default").strip().lower() or "default"
    if pid == "default":
        return root_dir / "data" / "mobile_requests.json"
    safe = "".join(ch if (ch.isalnum() or ch in ("-", "_")) else "-" for ch in pid).strip("-")[:48] or "profile"
    return root_dir / "data" / f"{safe}_mobile_requests.json"


def load_mobile_requests(root_dir: Path, profile_id: str = "default") -> dict[str, Any]:
    p = mobile_requests_path(root_dir, profile_id)
    if not p.is_file():
        return {"intel_urls": [], "request_sync": False, "request_search": False, "search_query": "", "requested_at": "", "last_fulfilled_at": "", "last_fulfilled_summary": ""}
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def save_mobile_requests(root_dir: Path, profile_id: str, req: dict[str, Any]) -> None:
    p = mobile_requests_path(root_dir, profile_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(req, indent=2, ensure_ascii=False), encoding="utf-8")


def _export_company_reviews(db_path: Path) -> dict[str, dict[str, Any]]:
    if not db_path.is_file():
        return {}
    try:
        return JobTracker(db_path).list_company_reviews()
    except Exception:
        return {}


def merge_company_reviews_into_db(db_path: Path, cloud_reviews: dict[str, Any]) -> int:
    if not isinstance(cloud_reviews, dict) or not cloud_reviews:
        return 0
    tr = JobTracker(db_path)
    local = tr.list_company_reviews()
    merged = 0
    for ckey, cdata in cloud_reviews.items():
        if not isinstance(cdata, dict):
            continue
        k = str(ckey or cdata.get("company_key") or "").strip().lower()
        if not k:
            continue
        loc = local.get(k)
        c_ts = str(cdata.get("checked_at") or "")
        l_ts = str((loc or {}).get("checked_at") or "")
        c_ext = bool(cdata.get("has_external"))
        l_ext = bool((loc or {}).get("has_external"))
        if (not loc) or (c_ext and not l_ext) or (c_ts > l_ts):
            tr.save_company_review(k, str(cdata.get("company") or k), cdata)
            merged += 1
    return merged


def _merge_mobile_requests(local_req: dict[str, Any], cloud_req: dict[str, Any]) -> dict[str, Any]:
    a = local_req if isinstance(local_req, dict) else {}
    b = cloud_req if isinstance(cloud_req, dict) else {}
    ful_a = str(a.get("last_fulfilled_at") or "")
    ful_b = str(b.get("last_fulfilled_at") or "")
    last_ful_at = ful_a if ful_a >= ful_b else ful_b
    last_ful_sum = (
        str(a.get("last_fulfilled_summary") or b.get("last_fulfilled_summary") or "")
        if ful_a >= ful_b
        else str(b.get("last_fulfilled_summary") or a.get("last_fulfilled_summary") or "")
    )
    req_a = str(a.get("requested_at") or "")
    req_b = str(b.get("requested_at") or "")
    req_at = max(req_a, req_b)

    # Critical anti-loop guard: if Desktop already fulfilled at or after requested_at,
    # stale cloud flags MUST NOT resurrect the completed request!
    if last_ful_at and (not req_at or last_ful_at >= req_at):
        return {
            "intel_urls": [],
            "company_names": [],
            "request_sync": False,
            "request_search": False,
            "search_query": "",
            "requested_at": req_at,
            "last_fulfilled_at": last_ful_at,
            "last_fulfilled_summary": last_ful_sum,
        }

    # Only take pending flags from sides whose requested_at is strictly newer than last_ful_at
    a_active = bool(req_a and (not last_ful_at or req_a > last_ful_at))
    b_active = bool(req_b and (not last_ful_at or req_b > last_ful_at))
    urls: list[str] = []
    seen: set[str] = set()
    raw_urls = (list(a.get("intel_urls") or []) if a_active else []) + (list(b.get("intel_urls") or []) if b_active else [])
    for raw_u in raw_urls:
        nu = normalize_url(str(raw_u or ""))
        if nu and nu not in seen:
            seen.add(nu)
            urls.append(nu)
    cnames: list[str] = []
    seen_c: set[str] = set()
    raw_c = (list(a.get("company_names") or []) if a_active else []) + (list(b.get("company_names") or []) if b_active else [])
    for rc in raw_c:
        sc = str(rc or "").strip()
        if sc and sc.lower() not in seen_c:
            seen_c.add(sc.lower())
            cnames.append(sc)
    return {
        "intel_urls": urls[:50],
        "company_names": cnames[:25],
        "request_sync": bool((a.get("request_sync") if a_active else False) or (b.get("request_sync") if b_active else False)),
        "request_search": bool((a.get("request_search") if a_active else False) or (b.get("request_search") if b_active else False)),
        "search_query": str((a.get("search_query") if a_active else "") or (b.get("search_query") if b_active else "") or "").strip(),
        "requested_at": req_at,
        "last_fulfilled_at": last_ful_at,
        "last_fulfilled_summary": last_ful_sum,
    }


def build_cloud_snapshot(root_dir: Path, *, profile_id: str | None = None) -> tuple[bytes, dict[str, Any]]:
    """Build a portable ZIP snapshot of profiles, resumes, reachouts, and JSON job exports.

    When profile_id is specified, isolates packing strictly to that profile's config, DB,
    status_events, reachouts, and referenced resumes so multi-user profiles stay 100% separate.
    """
    buf = io.BytesIO()
    job_counts: dict[str, int] = {}
    resumes_packed = 0
    profiles_packed = 0
    reachouts_packed = 0
    scoped_pid = (profile_id or "").strip().lower() if profile_id is not None else None
    allowed_resumes: set[str] = set()

    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        # 1. Profile JSON(s) (with portable resume paths)
        if scoped_pid in (None, "", "default"):
            prof_default = root_dir / "profile.json"
            if prof_default.is_file():
                try:
                    raw_def = json.loads(prof_default.read_text(encoding="utf-8"))
                    allowed_resumes.update(_referenced_resume_names(raw_def))
                    p_obj = _normalize_profile_for_cloud(raw_def)
                    zf.writestr("profile.json", json.dumps(p_obj, indent=2, ensure_ascii=False))
                    profiles_packed += 1
                except Exception:
                    pass
        profs_dir = root_dir / "profiles"
        if profs_dir.is_dir():
            if scoped_pid is None:
                prof_files = sorted(profs_dir.glob("*.json"))
            elif scoped_pid != "default":
                cand_pf = profs_dir / f"{scoped_pid}.json"
                prof_files = [cand_pf] if cand_pf.is_file() else []
            else:
                prof_files = []
            for pf in prof_files:
                try:
                    raw_p = json.loads(pf.read_text(encoding="utf-8"))
                    allowed_resumes.update(_referenced_resume_names(raw_p))
                    p_obj = _normalize_profile_for_cloud(raw_p)
                    zf.writestr(f"profiles/{pf.name}", json.dumps(p_obj, indent=2, ensure_ascii=False))
                    profiles_packed += 1
                except Exception:
                    pass

        # 2. Resumes (PDF/DOCX, capped at MAX_RESUME_BYTES)
        res_dir = root_dir / "resumes"
        if res_dir.is_dir():
            for rf in sorted(res_dir.iterdir()):
                if not rf.is_file() or rf.stat().st_size > MAX_RESUME_BYTES:
                    continue
                if scoped_pid is not None and allowed_resumes and rf.name not in allowed_resumes:
                    continue
                zf.write(rf, arcname=f"resumes/{rf.name}")
                resumes_packed += 1

        # 3. Reach-outs JSON + portable JSON export of SQLite DB(s) in data/
        data_dir = root_dir / "data"
        if data_dir.is_dir():
            if scoped_pid is None:
                ro_files = sorted(data_dir.glob("*_reachouts.json"))
                db_files = sorted(data_dir.glob("*.db"))
            elif scoped_pid in ("", "default"):
                ro_f = data_dir / "default_reachouts.json"
                db_f = data_dir / "jobs.db"
                ro_files = [ro_f] if ro_f.is_file() else []
                db_files = [db_f] if db_f.is_file() else []
            else:
                ro_f = data_dir / f"{scoped_pid}_reachouts.json"
                db_f = data_dir / f"{scoped_pid}.db"
                ro_files = [ro_f] if ro_f.is_file() else []
                db_files = [db_f] if db_f.is_file() else []

            for rof in ro_files:
                if rof.is_file():
                    zf.write(rof, arcname=f"data/{rof.name}")
                    reachouts_packed += 1
            for dbf in db_files:
                if dbf.is_file():
                    rows = _export_db_rows(dbf)
                    job_counts[dbf.name] = len(rows)
                    zf.writestr(f"data/{dbf.stem}_jobs_snapshot.json", json.dumps(rows, ensure_ascii=False))
                    ev_rows = _export_status_events(dbf)
                    if ev_rows:
                        zf.writestr(f"data/{dbf.stem}_events_snapshot.json", json.dumps(ev_rows, ensure_ascii=False))
                    cr_map = _export_company_reviews(dbf)
                    if cr_map:
                        zf.writestr(f"data/{dbf.stem}_company_reviews.json", json.dumps(cr_map, ensure_ascii=False))

        # 4. Mobile Companion Remote Handoff state (if present for this profile)
        mreq_path = mobile_requests_path(root_dir, scoped_pid or "default")
        if mreq_path.is_file():
            try:
                mreq_obj = json.loads(mreq_path.read_text(encoding="utf-8"))
                if isinstance(mreq_obj, dict) and (
                    mreq_obj.get("intel_urls")
                    or mreq_obj.get("company_names")
                    or mreq_obj.get("request_sync")
                    or mreq_obj.get("request_search")
                    or mreq_obj.get("last_fulfilled_at")
                ):
                    zf.writestr("data/mobile_requests.json", json.dumps(mreq_obj, indent=2, ensure_ascii=False))
            except Exception:
                pass

        now_iso = _utc_now()
        manifest = {
            "format_version": 1,
            "profile_id": scoped_pid or "all",
            "device": _platform.node() or "JobAuto-Device",
            "synced_at": now_iso,
            "desktop_heartbeat_at": now_iso,
            "profiles_packed": profiles_packed,
            "resumes_packed": resumes_packed,
            "reachouts_packed": reachouts_packed,
            "job_counts": job_counts,
            "total_jobs": sum(job_counts.values()),
        }
        zf.writestr("manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False))

    return buf.getvalue(), manifest


def merge_cloud_snapshot(root_dir: Path, zip_bytes: bytes, *, profile_id: str = "default") -> dict[str, Any]:
    """Safely smart-merge a cloud snapshot ZIP into the local workspace (never overwrites newer local work)."""
    summary: dict[str, Any] = {
        "jobs_inserted": 0,
        "jobs_updated": 0,
        "profiles_merged": 0,
        "resumes_restored": 0,
        "reachouts_merged": 0,
        "cloud_manifest": {},
        "mobile_requests": {},
    }
    root_resolved = root_dir.resolve()
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        infos = [i for i in zf.infolist() if not i.is_dir()]
        # Pass 1: Extract resumes first so profile localization resolves paths to existing local files
        for info in infos:
            raw_name = info.filename.replace("\\", "/").lstrip("/")
            if not raw_name or ".." in raw_name.split("/"):
                continue
            parts = raw_name.split("/")
            if len(parts) == 2 and parts[0] == "resumes":
                dest = (root_dir / "resumes" / parts[1]).resolve()
                if not str(dest).startswith(str(root_resolved)):
                    continue
                payload = zf.read(info)
                if len(payload) > MAX_RESUME_BYTES:
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                if not dest.is_file() or dest.stat().st_size != len(payload):
                    dest.write_bytes(payload)
                    summary["resumes_restored"] += 1

        # Pass 2: Merge manifest, profiles, reach-outs, and SQLite job snapshots
        for info in infos:
            raw_name = info.filename.replace("\\", "/").lstrip("/")
            if not raw_name or ".." in raw_name.split("/"):
                continue
            if raw_name == "manifest.json":
                try:
                    summary["cloud_manifest"] = json.loads(zf.read(info).decode("utf-8"))
                except Exception:
                    pass
                continue

            parts = raw_name.split("/")
            if len(parts) == 2 and parts[0] == "resumes":
                continue

            # 2. Profiles (profile.json or profiles/*.json)
            if raw_name == "profile.json" or (len(parts) == 2 and parts[0] == "profiles" and parts[1].endswith(".json")):
                dest = (root_dir / raw_name).resolve()
                if not str(dest).startswith(str(root_resolved)):
                    continue
                try:
                    cloud_prof = _localize_profile_from_cloud(json.loads(zf.read(info).decode("utf-8")), root_dir)
                except Exception:
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                if not dest.is_file():
                    dest.write_text(json.dumps(cloud_prof, indent=2, ensure_ascii=False), encoding="utf-8")
                    summary["profiles_merged"] += 1
                else:
                    # Backfill empty candidate fields & union resume_by_keyword / screening_answers
                    try:
                        loc_prof = json.loads(dest.read_text(encoding="utf-8"))
                        changed = False
                        lc = loc_prof.setdefault("candidate", {})
                        cc = cloud_prof.get("candidate") or {}
                        for k, v in cc.items():
                            if isinstance(v, dict):
                                ld = lc.setdefault(k, {})
                                for dk, dv in v.items():
                                    if dv and not ld.get(dk):
                                        ld[dk] = dv
                                        changed = True
                            elif v and not lc.get(k):
                                lc[k] = v
                                changed = True
                        lsa = loc_prof.setdefault("screening_answers", {})
                        for k, v in (cloud_prof.get("screening_answers") or {}).items():
                            if v and not lsa.get(k):
                                lsa[k] = v
                                changed = True
                        if changed:
                            dest.write_text(json.dumps(loc_prof, indent=2, ensure_ascii=False), encoding="utf-8")
                            summary["profiles_merged"] += 1
                    except Exception:
                        pass
                continue

            # 3. Reach-outs JSON
            if len(parts) == 2 and parts[0] == "data" and parts[1].endswith("_reachouts.json"):
                dest = (root_dir / raw_name).resolve()
                if not str(dest).startswith(str(root_resolved)):
                    continue
                try:
                    cloud_ro = json.loads(zf.read(info).decode("utf-8"))
                    if not isinstance(cloud_ro, list):
                        continue
                except Exception:
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                local_ro: list[dict[str, Any]] = []
                if dest.is_file():
                    try:
                        tmp = json.loads(dest.read_text(encoding="utf-8"))
                        if isinstance(tmp, list):
                            local_ro = tmp
                    except Exception:
                        pass
                by_key: dict[str, dict[str, Any]] = {}
                for m in local_ro:
                    k = str(m.get("id") or f"{m.get('sender','')}|{m.get('url','')}").lower()
                    by_key[k] = dict(m)
                added_ro = 0
                for m in cloud_ro:
                    k = str(m.get("id") or f"{m.get('sender','')}|{m.get('url','')}").lower()
                    if k not in by_key:
                        by_key[k] = dict(m)
                        added_ro += 1
                    else:
                        if m.get("tracked_job_id") and not by_key[k].get("tracked_job_id"):
                            by_key[k]["tracked_job_id"] = m["tracked_job_id"]
                            by_key[k]["tracked_status"] = m.get("tracked_status") or "shortlisted"
                            added_ro += 1
                merged_ro = list(by_key.values())
                merged_ro.sort(key=lambda x: (1 if x.get("unread") else 0, x.get("date_iso") or "0000-00-00"), reverse=True)
                dest.write_text(json.dumps(merged_ro[:60], indent=2, ensure_ascii=False), encoding="utf-8")
                summary["reachouts_merged"] += added_ro
                continue

            # 4. Portable JSON job snapshots -> smart-merge into matching SQLite DB
            if len(parts) == 2 and parts[0] == "data" and parts[1].endswith("_jobs_snapshot.json"):
                db_stem = parts[1][: -len("_jobs_snapshot.json")]
                if not db_stem:
                    continue
                db_path = (root_dir / "data" / f"{db_stem}.db").resolve()
                if not str(db_path).startswith(str(root_resolved)):
                    continue
                try:
                    c_rows = json.loads(zf.read(info).decode("utf-8"))
                    if not isinstance(c_rows, list):
                        continue
                except Exception:
                    continue
                st = merge_jobs_into_db(db_path, c_rows)
                summary["jobs_inserted"] += st["inserted"]
                summary["jobs_updated"] += st["updated"]
                continue

            # 5. Portable status_events snapshots -> dedupe-merge into matching SQLite DB
            if len(parts) == 2 and parts[0] == "data" and parts[1].endswith("_events_snapshot.json"):
                db_stem = parts[1][: -len("_events_snapshot.json")]
                if not db_stem:
                    continue
                db_path = (root_dir / "data" / f"{db_stem}.db").resolve()
                if not str(db_path).startswith(str(root_resolved)):
                    continue
                try:
                    c_evs = json.loads(zf.read(info).decode("utf-8"))
                    if isinstance(c_evs, list):
                        merge_status_events_into_db(db_path, c_evs)
                except Exception:
                    continue

            # 5b. Portable company_reviews cache -> merge into matching SQLite DB
            if len(parts) == 2 and parts[0] == "data" and parts[1].endswith("_company_reviews.json"):
                db_stem = parts[1][: -len("_company_reviews.json")]
                if not db_stem:
                    continue
                db_path = (root_dir / "data" / f"{db_stem}.db").resolve()
                if not str(db_path).startswith(str(root_resolved)):
                    continue
                try:
                    c_cr = json.loads(zf.read(info).decode("utf-8"))
                    if isinstance(c_cr, dict):
                        merge_company_reviews_into_db(db_path, c_cr)
                except Exception:
                    continue

            # 6. Mobile Companion remote handoff commands (intel_urls, company_names, request_sync, request_search)
            if raw_name == "data/mobile_requests.json":
                try:
                    c_mreq = json.loads(zf.read(info).decode("utf-8"))
                    if isinstance(c_mreq, dict):
                        loc_mreq = load_mobile_requests(root_dir, profile_id)
                        merged_mreq = _merge_mobile_requests(loc_mreq, c_mreq)
                        save_mobile_requests(root_dir, profile_id, merged_mreq)
                        summary["mobile_requests"] = merged_mreq
                except Exception:
                    continue

    return summary


def sync_with_google_drive(root_dir: Path, auth_path: Path, *, profile_id: str = "default") -> dict[str, Any]:
    """Full bidirectional cloud sync scoped to profile_id: Pull -> Smart Merge -> Pack -> Push."""
    access_token, auth = ensure_valid_access_token(auth_path)
    remote_name = cloud_snapshot_filename(profile_id)

    existing = find_cloud_snapshot(access_token, filename=remote_name)
    merge_summary: dict[str, Any] = {
        "jobs_inserted": 0,
        "jobs_updated": 0,
        "profiles_merged": 0,
        "resumes_restored": 0,
        "reachouts_merged": 0,
    }
    if existing and existing.get("id"):
        cloud_bytes = download_cloud_snapshot(access_token, str(existing["id"]))
        merge_summary = merge_cloud_snapshot(root_dir, cloud_bytes, profile_id=profile_id)

    zip_bytes, manifest = build_cloud_snapshot(root_dir, profile_id=profile_id)
    uploaded = upload_cloud_snapshot(
        access_token,
        zip_bytes,
        filename=remote_name,
        existing_file_id=str(existing["id"]) if existing and existing.get("id") else "",
    )

    synced_at = _utc_now()
    result = {
        "ok": True,
        "synced_at": synced_at,
        "file_id": str(uploaded.get("id") or ""),
        "size_kb": round(len(zip_bytes) / 1024, 1),
        "total_jobs": int(manifest.get("total_jobs") or 0),
        "resumes_packed": int(manifest.get("resumes_packed") or 0),
        "pulled_new_jobs": int(merge_summary.get("jobs_inserted") or 0),
        "merged_jobs": int(merge_summary.get("jobs_updated") or 0),
        "restored_resumes": int(merge_summary.get("resumes_restored") or 0),
        "mobile_requests": merge_summary.get("mobile_requests") or load_mobile_requests(root_dir, profile_id),
    }
    auth["last_sync_at"] = synced_at
    auth["last_sync_summary"] = result
    save_cloud_auth(auth_path, auth)
    return result
