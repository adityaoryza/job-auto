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
import shutil
import sqlite3
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from pathlib import Path
from typing import Any

from .tracker import _JOB_TS_GROUPS, JOB_TS_COLUMNS, JobTracker, event_signature, event_uuid, normalize_url, role_company_fingerprint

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
) + JOB_TS_COLUMNS


def _utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


# ---------------- Sync v2 primitives: HLC clock, device id, tombstones, prefs, profile LWW ----------------

TOMBSTONE_TTL_MS = 60 * 86400 * 1000
EVENT_MAX_AGE_DAYS = 365
EVENT_MAX_COUNT = 5000
_hlc_lock = threading.Lock()
_hlc_last = 0


def hlc_now() -> int:
    """Hybrid logical clock in epoch ms: never goes backwards and always passes any timestamp observed."""
    global _hlc_last
    with _hlc_lock:
        _hlc_last = max(int(time.time() * 1000), _hlc_last + 1)
        return _hlc_last


def hlc_observe(ts: Any) -> None:
    global _hlc_last
    try:
        v = int(ts or 0)
    except (TypeError, ValueError):
        return
    with _hlc_lock:
        _hlc_last = max(_hlc_last, v)


def iso_to_ms(raw: Any) -> int:
    s = str(raw or "").strip()
    if not s:
        return 0
    try:
        dt = datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return int(dt.timestamp() * 1000)
    except ValueError:
        return 0


def device_identity(root_dir: Path) -> dict[str, str]:
    """Per-install device id (data/device.json, never synced or backed up)."""
    p = root_dir / "data" / "device.json"
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(d, dict) and d.get("device_id"):
            return {"device_id": str(d["device_id"]), "device_name": str(d.get("device_name") or _platform.node() or "Desktop")}
    except Exception:
        pass
    d = {"device_id": uuid.uuid4().hex, "device_name": _platform.node() or "JobAuto-Desktop"}
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d, indent=2), encoding="utf-8")
    return d


def _profile_stem(profile_id: str | None) -> str:
    pid = (profile_id or "default").strip().lower() or "default"
    if pid == "default":
        return "jobs"
    return "".join(ch if (ch.isalnum() or ch in ("-", "_")) else "-" for ch in pid).strip("-")[:48] or "profile"


def _sidecar_path(root_dir: Path, profile_id: str | None, kind: str) -> Path:
    return root_dir / "data" / f"{_profile_stem(profile_id)}_{kind}.json"


def _read_json(p: Path, default: Any) -> Any:
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, type(default)) else default
    except Exception:
        return default


_JSON_WRITE_LOCKS: dict[str, threading.Lock] = {}
_JSON_WRITE_LOCKS_GUARD = threading.Lock()


def _json_write_lock(p: Path) -> threading.Lock:
    key = str(p.resolve())
    with _JSON_WRITE_LOCKS_GUARD:
        lock = _JSON_WRITE_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _JSON_WRITE_LOCKS[key] = lock
        return lock


def _write_json(p: Path, data: Any) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    # Unique temp name per writer + per-path lock & brief PermissionError retry for Windows NTFS
    fd, tmp = tempfile.mkstemp(prefix=f".{p.name}.", suffix=".tmp", dir=p.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(data, indent=2, ensure_ascii=False))
        with _json_write_lock(p):
            for attempt in range(10):
                try:
                    os.replace(tmp, p)
                    break
                except PermissionError:
                    if attempt == 9:
                        raise
                    time.sleep(0.01 * (attempt + 1))
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


_SYNC_LOCKS: dict[str, threading.RLock] = {}
_SYNC_LOCKS_GUARD = threading.Lock()


class CloudSyncBusy(RuntimeError):
    """Another cloud sync for this profile is already running."""


def profile_sync_lock(profile_id: str | None) -> threading.RLock:
    """One re-entrant lock per profile, held by every sync/merge/profile-stamp entry point."""
    with _SYNC_LOCKS_GUARD:
        return _SYNC_LOCKS.setdefault(_profile_stem(profile_id), threading.RLock())


def job_sync_key(row: dict[str, Any]) -> str:
    plat = str(row.get("platform") or "").lower().strip()
    ext = str(row.get("external_id") or "").strip() or normalize_url(str(row.get("url") or ""))
    return f"{plat}|{ext}"


def reachout_key(m: dict[str, Any]) -> str:
    return str(m.get("id") or f"{m.get('sender','')}|{m.get('url','')}").lower()


def merge_tombstones(*lists: Any, now_ms: int | None = None) -> list[dict[str, Any]]:
    """Union by (kind, key) keeping the newest deleted_at; drop entries older than 60 days."""
    cutoff = (now_ms if now_ms is not None else int(time.time() * 1000)) - TOMBSTONE_TTL_MS
    best: dict[tuple[str, str], dict[str, Any]] = {}
    for lst in lists:
        for t in lst if isinstance(lst, list) else []:
            if not isinstance(t, dict) or not t.get("kind") or not t.get("key"):
                continue
            k = (str(t["kind"]), str(t["key"]))
            at = int(t.get("deleted_at") or 0)
            if at < cutoff:
                continue
            if k not in best or at > int(best[k].get("deleted_at") or 0):
                best[k] = {"kind": k[0], "key": k[1], "deleted_at": at, "device": str(t.get("device") or "")}
                if isinstance(t.get("statuses"), list):
                    # Scoped delete (e.g. reset search queue): receivers only drop rows whose status is listed
                    best[k]["statuses"] = sorted({str(x) for x in t["statuses"]})
    return sorted(best.values(), key=lambda t: (t["kind"], t["key"]))


def load_tombstones(root_dir: Path, profile_id: str | None) -> list[dict[str, Any]]:
    return _read_json(_sidecar_path(root_dir, profile_id, "tombstones"), [])


def record_deletions(
    root_dir: Path, profile_id: str | None, kind: str, keys: Any, statuses: list[str] | None = None
) -> int:
    """Write tombstones for deleted items so a stale device's next sync cannot resurrect them.

    statuses (jobs only) scopes the tombstone: other devices delete their copy only while it holds one of them.
    """
    clean = [str(k) for k in keys if str(k or "").strip()]
    if not clean:
        return 0
    now, dev = hlc_now(), device_identity(root_dir)["device_id"]
    new = [{"kind": kind, "key": k, "deleted_at": now, "device": dev} for k in clean]
    if statuses is not None:
        for t in new:
            t["statuses"] = list(statuses)
    p = _sidecar_path(root_dir, profile_id, "tombstones")
    _write_json(p, merge_tombstones(load_tombstones(root_dir, profile_id), new))
    return len(clean)


def _tomb_index(tombs: list[dict[str, Any]], kind: str) -> dict[str, int]:
    return {str(t["key"]): int(t.get("deleted_at") or 0) for t in tombs if t.get("kind") == kind}


def _job_tomb_kills(tomb: dict[str, dict[str, Any]], row: dict[str, Any], touched_ms: int) -> bool:
    """True when a job tombstone covers this row: newer than its last edit and (if scoped) matching its status."""
    t = tomb.get(job_sync_key(row))
    if not t or int(t.get("deleted_at") or 0) < touched_ms:
        return False
    sts = t.get("statuses")
    return not isinstance(sts, list) or str(row.get("status") or "new") in sts


def merge_prefs(local: Any, cloud: Any) -> dict[str, dict[str, Any]]:
    """Per-key last-writer-wins on {key: {v, at, dev}}; device id breaks exact ties."""
    out: dict[str, dict[str, Any]] = {}
    for src in (local, cloud):
        for k, e in (src or {}).items() if isinstance(src, dict) else []:
            if not isinstance(e, dict):
                continue
            cur = out.get(k)
            if cur is None or (int(e.get("at") or 0), str(e.get("dev") or "")) > (int(cur.get("at") or 0), str(cur.get("dev") or "")):
                out[k] = {"v": e.get("v"), "at": int(e.get("at") or 0), "dev": str(e.get("dev") or "")}
    return out


def load_prefs(root_dir: Path, profile_id: str | None) -> dict[str, dict[str, Any]]:
    return _read_json(_sidecar_path(root_dir, profile_id, "prefs"), {})


def set_prefs(root_dir: Path, profile_id: str | None, values: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Stamp changed pref values (None = removed) with the HLC and this device id."""
    cur = load_prefs(root_dir, profile_id)
    dev = device_identity(root_dir)["device_id"]
    for k, v in values.items():
        key = str(k).strip()[:80]
        if not key or (key in cur and cur[key].get("v") == v):
            continue
        cur[key] = {"v": None if v is None else str(v)[:4000], "at": hlc_now(), "dev": dev}
    _write_json(_sidecar_path(root_dir, profile_id, "prefs"), cur)
    return cur


_PSEP = "\x1f"
_SET_LISTS = {("filters", "exclude_companies")}
_SECRET_PATHS = {("ai", "api_key"), ("telegram", "bot_token")}


def _flatten_profile(obj: Any, prefix: tuple[str, ...] = ()) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if not isinstance(obj, dict):
        return out
    for k, v in obj.items():
        p = prefix + (str(k),)
        if p == ("_meta",) or p in _SECRET_PATHS:
            continue
        if isinstance(v, dict):
            out.update(_flatten_profile(v, p))
        elif isinstance(v, list) and p in _SET_LISTS:
            for item in v:
                s = str(item).strip()
                if s:
                    out[_PSEP.join(p + ("[]" + s.lower(),))] = s
        else:
            out[_PSEP.join(p)] = v
    return out


def _profile_set(obj: dict[str, Any], path: str, value: Any, delete: bool = False) -> None:
    parts = path.split(_PSEP)
    if parts[-1].startswith("[]"):
        node: Any = obj
        for part in parts[:-1]:
            if not isinstance(node.get(part), (dict, list)):
                node[part] = [] if part == parts[-2] else {}
            node = node[part]
        item = parts[-1][2:]
        kept = [x for x in node if str(x).strip().lower() != item]
        node[:] = kept if delete else kept + [value]
        return
    node = obj
    for part in parts[:-1]:
        if not isinstance(node.get(part), dict):
            if delete:
                return
            node[part] = {}
        node = node[part]
    if delete:
        node.pop(parts[-1], None)
    else:
        node[parts[-1]] = value


def profile_file_path(root_dir: Path, profile_id: str | None) -> Path:
    pid = (profile_id or "default").strip().lower() or "default"
    return root_dir / "profile.json" if pid == "default" else root_dir / "profiles" / f"{pid}.json"


def stamp_profile_changes(root_dir: Path, profile_id: str | None) -> dict[str, int]:
    """Diff the profile against the last-synced shadow and stamp every changed/deleted leaf with the HLC.

    Returns the per-path clock map (profile._meta.updated_at). Missing paths with a clock are deletions.
    """
    with profile_sync_lock(profile_id):
        return _stamp_profile_changes_locked(root_dir, profile_id)


def _stamp_profile_changes_locked(root_dir: Path, profile_id: str | None) -> dict[str, int]:
    pf = profile_file_path(root_dir, profile_id)
    side_p = _sidecar_path(root_dir, profile_id, "profile_sync")
    side = _read_json(side_p, {})
    meta: dict[str, int] = {k: int(v) for k, v in (side.get("meta") or {}).items()}
    if not pf.is_file():
        return meta
    try:
        flat = _flatten_profile(json.loads(pf.read_text(encoding="utf-8")))
    except Exception:
        return meta
    shadow = side.get("shadow")
    if isinstance(shadow, dict):
        ts = 0
        for p in set(flat) | set(shadow):
            if flat.get(p) != shadow.get(p) or (p in flat) != (p in shadow):
                ts = ts or hlc_now()
                meta[p] = ts
    else:
        # First run: unknown edit times stay 0 so legacy backfill rules apply until real edits happen.
        meta = {p: meta.get(p, 0) for p in flat}
    cutoff = int(time.time() * 1000) - TOMBSTONE_TTL_MS
    meta = {p: t for p, t in meta.items() if p in flat or t >= cutoff}
    _write_json(side_p, {"shadow": flat, "meta": meta})
    return meta


def merge_profile_docs(
    local: dict[str, Any], local_meta: dict[str, int], cloud: dict[str, Any], cloud_meta: dict[str, int]
) -> tuple[dict[str, Any], dict[str, int], bool]:
    """Per-leaf LWW (exclude_companies per item); deletions are clocks without a value. Secrets never move."""
    L, C = _flatten_profile(local), _flatten_profile(cloud)
    out = json.loads(json.dumps(local))
    out.pop("_meta", None)
    meta = dict(local_meta)
    changed = False
    for p in set(L) | set(C) | set(local_meta) | set(cloud_meta):
        tl, tc = int(local_meta.get(p) or 0), int(cloud_meta.get(p) or 0)
        if tc > tl:
            meta[p] = tc
            hlc_observe(tc)
            if p in C and (p not in L or L[p] != C[p]):
                _profile_set(out, p, C[p])
                changed = True
            elif p not in C and p in L:
                _profile_set(out, p, None, delete=True)
                changed = True
        elif tc == tl == 0 and p in C and C[p] not in (None, "", [], False) and L.get(p) in (None, "", [], False):
            _profile_set(out, p, C[p])  # legacy backfill of empty local fields
            changed = True
    return out, meta, changed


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


_DRIVE_FILE_FIELDS = "id,name,modifiedTime,size,version,md5Checksum"


def find_cloud_snapshots(access_token: str, filename: str = CLOUD_SNAPSHOT_NAME) -> list[dict[str, Any]]:
    """All live snapshot files with this name, newest first (duplicates can appear after racing first uploads)."""
    params = urllib.parse.urlencode(
        {
            "spaces": "appDataFolder",
            "q": f"name='{filename}' and trashed=false",
            "fields": f"files({_DRIVE_FILE_FIELDS})",
            "orderBy": "modifiedTime desc",
            "pageSize": "10",
        }
    )
    res = _http_json(
        f"{GOOGLE_DRIVE_FILES_URL}?{params}",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    return list(res.get("files") or [])


def find_cloud_snapshot(access_token: str, filename: str = CLOUD_SNAPSHOT_NAME) -> dict[str, Any] | None:
    files = find_cloud_snapshots(access_token, filename)
    return files[0] if files else None


def get_drive_file_meta(access_token: str, file_id: str) -> dict[str, Any]:
    return _http_json(
        f"{GOOGLE_DRIVE_FILES_URL}/{urllib.parse.quote(file_id)}?fields={_DRIVE_FILE_FIELDS}",
        headers={"Authorization": f"Bearer {access_token}"},
    )


def delete_drive_file(access_token: str, file_id: str) -> None:
    _http_json(
        f"{GOOGLE_DRIVE_FILES_URL}/{urllib.parse.quote(file_id)}",
        method="DELETE",
        headers={"Authorization": f"Bearer {access_token}"},
    )


def list_resume_blobs(access_token: str) -> dict[str, str]:
    """Content-addressed resume files in appDataFolder: {name: file_id} (all pages)."""
    out: dict[str, str] = {}
    page = ""
    for _ in range(50):  # 50 x 200 blobs is far beyond any real resume library
        q = {
            "spaces": "appDataFolder",
            "q": "name contains 'resume-' and trashed=false",
            "fields": "nextPageToken,files(id,name)",
            "pageSize": "200",
        }
        if page:
            q["pageToken"] = page
        res = _http_json(f"{GOOGLE_DRIVE_FILES_URL}?{urllib.parse.urlencode(q)}", headers={"Authorization": f"Bearer {access_token}"})
        out.update({str(f.get("name")): str(f.get("id")) for f in res.get("files") or [] if f.get("name")})
        page = str(res.get("nextPageToken") or "")
        if not page:
            break
    return out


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
        url = f"{GOOGLE_DRIVE_UPLOAD_URL}/{urllib.parse.quote(existing_file_id)}?uploadType=multipart&fields={_DRIVE_FILE_FIELDS}"
        method = "PATCH"
    else:
        url = f"{GOOGLE_DRIVE_UPLOAD_URL}?uploadType=multipart&fields={_DRIVE_FILE_FIELDS}"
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
    for sec, key in _SECRET_PATHS:  # API keys / bot tokens stay on the device that entered them
        if isinstance(out.get(sec), dict):
            out[sec].pop(key, None)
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


def _group_winner(loc: dict[str, Any], c: dict[str, Any], col: str) -> dict[str, Any] | None:
    """LWW pick for one field group: the side with the newer clock, or None on a tie / legacy cloud row."""
    if col not in c:
        return None
    tl, tc = int(loc.get(col) or 0), int(c.get(col) or 0)
    if tc == tl:
        return None
    hlc_observe(tc)
    return c if tc > tl else loc


def merge_job_fields(loc: dict[str, Any], c: dict[str, Any]) -> dict[str, Any]:
    """Merge one matched cloud job row into the local row; returns the winning value of every mergeable field.

    Field groups (status+portal_stage, notes, interview fields, intel) are last-writer-wins on their own
    epoch-ms clock; the legacy rules (stage rank, longer notes, ...) only break ties and handle rows from
    clients that predate the clocks. Mirrored 1:1 by web/sync-engine.js mergeJobFields.
    """
    l_upd, c_upd = str(loc.get("updated_at") or ""), str(c.get("updated_at") or "")
    newer_c = c_upd > l_upd
    w: dict[str, Any] = {}

    src = _group_winner(loc, c, "status_ts")
    if src is not None:
        w["status"] = str(src.get("status") or "new")
        w["portal_stage"] = str(src.get("portal_stage") or "")
    else:
        l_st, c_st = str(loc.get("status") or "new"), str(c.get("status") or "new")
        l_rank, c_rank = _STAGE_RANK.get(l_st, 1), _STAGE_RANK.get(c_st, 1)
        w["status"] = c_st if c_rank > l_rank else l_st if l_rank > c_rank else (c_st if newer_c else l_st)
        l_stg, c_stg = str(loc.get("portal_stage") or ""), str(c.get("portal_stage") or "")
        lp, cp = _cloud_stage_priority(l_stg), _cloud_stage_priority(c_stg)
        w["portal_stage"] = c_stg if cp > lp else l_stg if lp > cp else (c_stg if (newer_c and c_stg) else (l_stg or c_stg))

    src = _group_winner(loc, c, "notes_ts")
    l_notes, c_notes = str(loc.get("notes") or ""), str(c.get("notes") or "")
    if src is not None:
        w["notes"] = str(src.get("notes") or "")  # a newer empty note is a deliberate clear
    else:
        w["notes"] = c_notes if (len(c_notes) > len(l_notes) or (newer_c and c_notes)) else l_notes

    src = _group_winner(loc, c, "interview_ts")
    for f in ("interview_at", "interview_link", "hr_name"):
        lv, cv = str(loc.get(f) or ""), str(c.get(f) or "")
        if src is not None:
            w[f] = str(src.get(f) or "")
        elif f == "hr_name":
            w[f] = lv or cv
        else:
            w[f] = cv if (newer_c and cv) else (lv or cv)

    l_int, c_int = str(loc.get("intel_json") or ""), str(c.get("intel_json") or "")
    if not l_int or not c_int:
        w["intel_json"] = l_int or c_int  # fetched intel is never dropped by a device that lacks it
    else:
        src = _group_winner(loc, c, "intel_ts")
        w["intel_json"] = str(src.get("intel_json") or "") if src is not None else (c_int if len(c_int) > len(l_int) else l_int)

    w["applied_at"] = _pick_best_applied_at(str(loc.get("applied_at") or ""), str(c.get("applied_at") or ""))
    l_desc, c_desc = str(loc.get("description") or ""), str(c.get("description") or "")
    w["description"] = c_desc if len(c_desc) > len(l_desc) else l_desc
    w["salary"] = str(loc.get("salary") or "") or str(c.get("salary") or "")
    w["work_mode"] = str(loc.get("work_mode") or "") or str(c.get("work_mode") or "")
    w["cv_used"] = str(loc.get("cv_used") or "") or str(c.get("cv_used") or "")
    l_comp, company = str(loc.get("company") or ""), str(c.get("company") or "").strip()
    if l_comp.strip().lower() in _GENERIC_COMPANY_BADGES and company.lower() not in _GENERIC_COMPANY_BADGES:
        w["company"] = company
    elif newer_c and company and company.lower() not in _GENERIC_COMPANY_BADGES and l_comp != company:
        w["company"] = company
    else:
        w["company"] = l_comp or company

    # Clocks: max of both sides; if a group's value moved but its clock did not, tick it so it outranks the loser.
    for col, fields in _JOB_TS_GROUPS.items():
        ts = max(int(loc.get(col) or 0), int(c.get(col) or 0))
        if any(w[f] != str(loc.get(f) or "") for f in fields) and ts == int(loc.get(col) or 0):
            ts += 1
        w[col] = ts
    w["updated_at"] = max(l_upd, c_upd) or _utc_now()
    return w


def merge_jobs_into_db(
    db_path: Path, cloud_rows: list[dict[str, Any]], tombstones: list[dict[str, Any]] | None = None
) -> dict[str, int]:
    """Row-level smart merge of cloud job rows into a local SQLite tracker DB (tombstoned jobs are removed)."""
    tr = JobTracker(db_path)
    _ = tr
    stats = {"inserted": 0, "updated": 0, "kept_local": 0, "deleted": 0}
    tomb = {str(t["key"]): t for t in merge_tombstones(tombstones or []) if t["kind"] == "job"}
    if not cloud_rows and not tomb:
        return stats

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        existing_rows = [dict(r) for r in conn.execute("SELECT * FROM jobs").fetchall()]

        def _touched(r: dict[str, Any]) -> int:
            return max([iso_to_ms(r.get("updated_at")), iso_to_ms(r.get("discovered_at"))] + [int(r.get(c) or 0) for c in JOB_TS_COLUMNS])

        if tomb:
            dead = [r for r in existing_rows if _job_tomb_kills(tomb, r, _touched(r))]
            if dead:
                conn.executemany("DELETE FROM jobs WHERE id = ?", [(int(r["id"]),) for r in dead])
                stats["deleted"] = len(dead)
                dead_ids = {int(r["id"]) for r in dead}
                existing_rows = [r for r in existing_rows if int(r["id"]) not in dead_ids]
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
        for c in cloud_rows or []:
            plat = str(c.get("platform") or "").lower().strip()
            title = str(c.get("title") or "").strip()
            company = str(c.get("company") or "").strip()
            url = normalize_url(str(c.get("url") or ""))
            ext = str(c.get("external_id") or "").strip() or url
            if not plat or not title or not url:
                continue
            if _job_tomb_kills(tomb, c, _touched(c)):
                continue
            fp = role_company_fingerprint(title, company)
            loc = by_ext.get((plat, ext)) or by_url.get(url) or (by_fp.get((plat, fp)) if fp else None)

            if not loc:
                c_upd_ms = iso_to_ms(c.get("updated_at"))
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
                ] + [int(c[col] or 0) if col in c else c_upd_ms for col in JOB_TS_COLUMNS]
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

            w = merge_job_fields(loc, c)
            changed_cols = [
                k
                for k, v in w.items()
                if k != "updated_at" and v != (int(loc.get(k) or 0) if k in JOB_TS_COLUMNS else str(loc.get(k) or ""))
            ]
            if changed_cols:
                cols = changed_cols + ["updated_at"]
                conn.execute(
                    f"UPDATE jobs SET {', '.join(f'{k}=?' for k in cols)} WHERE id=?",
                    [w[k] for k in cols] + [int(loc["id"])],
                )
                loc.update({k: w[k] for k in cols})
                if any(k not in JOB_TS_COLUMNS for k in changed_cols):
                    stats["updated"] += 1
                else:
                    stats["kept_local"] += 1
            else:
                stats["kept_local"] += 1
        conn.commit()
    finally:
        conn.close()
    return stats


def _export_status_events(db_path: Path, limit: int = EVENT_MAX_COUNT) -> list[dict[str, Any]]:
    if not db_path.is_file():
        return []
    tr = JobTracker(db_path)
    _ = tr
    cutoff = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=EVENT_MAX_AGE_DAYS)).isoformat(timespec="seconds")
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT uuid, job_id, title, company, platform, old_status, new_status, old_stage, new_stage, source, seen, created_at "
            "FROM status_events WHERE created_at >= ? ORDER BY id DESC LIMIT ?",
            (cutoff, limit),
        ).fetchall()
        return [dict(r) for r in rows]
    except Exception:
        return []
    finally:
        conn.close()


def merge_status_events_into_db(
    db_path: Path, cloud_events: list[dict[str, Any]], tombstones: list[dict[str, Any]] | None = None
) -> int:
    """Union events by uuid (legacy events without one fall back to the minute signature); tombstoned uuids are removed."""
    tomb = _tomb_index(tombstones or [], "event")
    if not cloud_events and not tomb:
        return 0
    tr = JobTracker(db_path)
    _ = tr
    added = 0
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        if tomb:
            conn.executemany("DELETE FROM status_events WHERE uuid = ?", [(k,) for k in tomb])
        existing = [dict(r) for r in conn.execute("SELECT id, uuid, seen, platform, company, title, old_status, new_status, new_stage, created_at FROM status_events").fetchall()]
        by_uuid = {str(r["uuid"]): r for r in existing if r["uuid"]}
        existing_sigs = {event_signature(r) for r in existing}
        job_id_by_fp = {
            (str(r["platform"] or "").lower(), role_company_fingerprint(str(r["title"] or ""), str(r["company"] or ""))): int(r["id"])
            for r in conn.execute("SELECT id, platform, title, company FROM jobs").fetchall()
        }
        for ev in reversed(cloud_events or []):
            plat = str(ev.get("platform") or "").lower()
            comp = str(ev.get("company") or "")
            title = str(ev.get("title") or "")
            uid = str(ev.get("uuid") or "") or event_uuid(ev)
            if uid in tomb:
                continue
            if uid in by_uuid:
                if ev.get("seen") and not by_uuid[uid]["seen"]:
                    conn.execute("UPDATE status_events SET seen = 1 WHERE uuid = ?", (uid,))
                    by_uuid[uid]["seen"] = 1
                continue
            sig = event_signature(ev)
            if sig in existing_sigs:
                continue
            local_jid = job_id_by_fp.get((plat, role_company_fingerprint(title, comp)), int(ev.get("job_id") or 0))
            conn.execute(
                """
                INSERT INTO status_events (
                    job_id, title, company, platform,
                    old_status, new_status, old_stage, new_stage,
                    source, seen, created_at, uuid
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                    uid,
                ),
            )
            existing_sigs.add(sig)
            by_uuid[uid] = {"seen": 1 if ev.get("seen") else 0}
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


def merge_company_reviews_into_db(
    db_path: Path, cloud_reviews: dict[str, Any], tombstones: list[dict[str, Any]] | None = None
) -> int:
    tomb = _tomb_index(tombstones or [], "review")
    if not isinstance(cloud_reviews, dict) or (not cloud_reviews and not tomb):
        return 0
    tr = JobTracker(db_path)
    local = tr.list_company_reviews()
    dead = [k for k, v in local.items() if tomb.get(k, -1) >= iso_to_ms(v.get("checked_at"))]
    if dead:
        with tr._connect() as conn:
            conn.executemany("DELETE FROM company_reviews WHERE company_key = ?", [(k,) for k in dead])
        for k in dead:
            local.pop(k, None)
    merged = 0
    for ckey, cdata in cloud_reviews.items():
        if not isinstance(cdata, dict):
            continue
        k = str(ckey or cdata.get("company_key") or "").strip().lower()
        if not k or tomb.get(k, -1) >= iso_to_ms(cdata.get("checked_at")):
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


def build_cloud_snapshot(
    root_dir: Path, *, profile_id: str | None = None, resume_blobs: dict[str, Path] | None = None
) -> tuple[bytes, dict[str, Any]]:
    """Build a portable ZIP snapshot of profiles, resumes, reachouts, and JSON job exports.

    When profile_id is specified, isolates packing strictly to that profile's config, DB,
    status_events, reachouts, and referenced resumes so multi-user profiles stay 100% separate.
    When resume_blobs is a dict, resumes are not embedded: it is filled with {blob_name: path} for content-addressed
    upload and the manifest lists them under "resume_blobs".
    """
    buf = io.BytesIO()
    job_counts: dict[str, int] = {}
    resumes_packed = 0
    profiles_packed = 0
    reachouts_packed = 0
    scoped_pid = (profile_id or "").strip().lower() if profile_id is not None else None
    allowed_resumes: set[str] = set()
    sync_pid = scoped_pid or "default"
    prof_meta = stamp_profile_changes(root_dir, sync_pid)
    blob_index: dict[str, dict[str, Any]] = {}

    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        # 1. Profile JSON(s) (with portable resume paths)
        if scoped_pid in (None, "", "default"):
            prof_default = root_dir / "profile.json"
            if prof_default.is_file():
                try:
                    raw_def = json.loads(prof_default.read_text(encoding="utf-8"))
                    allowed_resumes.update(_referenced_resume_names(raw_def))
                    p_obj = _normalize_profile_for_cloud(raw_def)
                    if scoped_pid is not None:
                        p_obj["_meta"] = {"updated_at": prof_meta}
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
                    if scoped_pid is not None:
                        p_obj["_meta"] = {"updated_at": prof_meta}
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
                if resume_blobs is None:
                    zf.write(rf, arcname=f"resumes/{rf.name}")
                else:
                    blob = f"resume-{hashlib.sha256(rf.read_bytes()).hexdigest()}{rf.suffix.lower()}"
                    resume_blobs[blob] = rf
                    blob_index[rf.name] = {"blob": blob, "size": rf.stat().st_size, "mtime_ms": int(rf.stat().st_mtime * 1000)}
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
                    # Always written (even empty) so receivers run the merge and apply event/review tombstones
                    ev_rows = _export_status_events(dbf)
                    zf.writestr(f"data/{dbf.stem}_events_snapshot.json", json.dumps(ev_rows, ensure_ascii=False))
                    cr_map = _export_company_reviews(dbf)
                    if cr_map or load_tombstones(root_dir, sync_pid):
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

        # 5. Sync v2 sidecars: deletions and synced UI preferences (old clients pass them through or ignore them)
        tombs = merge_tombstones(load_tombstones(root_dir, sync_pid))
        if tombs:
            zf.writestr("data/tombstones.json", json.dumps(tombs, ensure_ascii=False))
        prefs = load_prefs(root_dir, sync_pid)
        if prefs:
            zf.writestr("data/prefs.json", json.dumps(prefs, ensure_ascii=False))

        now_iso = _utc_now()
        dev = device_identity(root_dir)
        manifest = {
            "format_version": 1,
            "sync_version": 2,
            "device_id": dev["device_id"],
            "device_name": dev["device_name"],
            "hlc": hlc_now(),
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
        if resume_blobs is not None:
            manifest["resume_blobs"] = blob_index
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
        "prefs_changed": 0,
        "deleted": 0,
    }
    root_resolved = root_dir.resolve()
    ro_seen = False
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        infos = [i for i in zf.infolist() if not i.is_dir()]
        names = {i.filename for i in infos}

        def _zjson(name: str, default: Any) -> Any:
            if name not in names:
                return default
            try:
                d = json.loads(zf.read(name).decode("utf-8"))
                return d if isinstance(d, type(default)) else default
            except Exception:
                return default

        # Pass 0: deletions and prefs first, so every later merge step honours them
        tombs = merge_tombstones(load_tombstones(root_dir, profile_id), _zjson("data/tombstones.json", []))
        if tombs or _sidecar_path(root_dir, profile_id, "tombstones").is_file():
            _write_json(_sidecar_path(root_dir, profile_id, "tombstones"), tombs)
        for t in tombs:
            hlc_observe(t.get("deleted_at"))
        cloud_prefs = _zjson("data/prefs.json", {})
        if cloud_prefs:
            loc_prefs = load_prefs(root_dir, profile_id)
            new_prefs = merge_prefs(loc_prefs, cloud_prefs)
            if new_prefs != loc_prefs:
                summary["prefs_changed"] = sum(1 for k, v in new_prefs.items() if loc_prefs.get(k) != v)
                _write_json(_sidecar_path(root_dir, profile_id, "prefs"), new_prefs)
            for e in new_prefs.values():
                hlc_observe(e.get("at"))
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
                c_meta = {k: int(v or 0) for k, v in ((cloud_prof.pop("_meta", None) or {}).get("updated_at") or {}).items()}
                file_pid = "default" if raw_name == "profile.json" else parts[1][: -len(".json")]
                dest.parent.mkdir(parents=True, exist_ok=True)
                try:
                    l_meta = stamp_profile_changes(root_dir, file_pid)
                    if dest.is_file():
                        loc_prof = json.loads(dest.read_text(encoding="utf-8"))
                        merged_prof, merged_meta, changed = merge_profile_docs(loc_prof, l_meta, cloud_prof, c_meta)
                    else:
                        merged_prof, merged_meta, changed = cloud_prof, c_meta, True
                    if changed:
                        dest.write_text(json.dumps(merged_prof, indent=2, ensure_ascii=False), encoding="utf-8")
                        summary["profiles_merged"] += 1
                    _write_json(
                        _sidecar_path(root_dir, file_pid, "profile_sync"),
                        {"shadow": _flatten_profile(merged_prof), "meta": merged_meta},
                    )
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
                ro_tomb = _tomb_index(tombs, "reachout")
                by_key = _drop_tombstoned_reachouts(by_key, ro_tomb, dest)
                ro_seen = True
                for m in cloud_ro:
                    k = reachout_key(m)
                    if k in ro_tomb:
                        continue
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
                st = merge_jobs_into_db(db_path, c_rows, tombs)
                summary["jobs_inserted"] += st["inserted"]
                summary["jobs_updated"] += st["updated"]
                summary["deleted"] += st["deleted"]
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
                        merge_status_events_into_db(db_path, c_evs, tombs)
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
                        merge_company_reviews_into_db(db_path, c_cr, tombs)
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

    if not ro_seen:
        # Snapshot carries no reach-outs file (e.g. sender reset them): still honour reach-out tombstones locally
        ro_p = root_dir / "data" / f"{(profile_id or 'default').strip().lower() or 'default'}_reachouts.json"
        ro_tomb = _tomb_index(tombs, "reachout")
        if ro_tomb and ro_p.is_file():
            local_ro = _read_json(ro_p, [])
            kept = _drop_tombstoned_reachouts({reachout_key(m): m for m in local_ro if isinstance(m, dict)}, ro_tomb, ro_p)
            if len(kept) != len(local_ro):
                ro_p.write_text(json.dumps(list(kept.values()), indent=2, ensure_ascii=False), encoding="utf-8")
    return summary


def _drop_tombstoned_reachouts(by_key: dict[str, dict[str, Any]], ro_tomb: dict[str, int], local_file: Path) -> dict[str, dict[str, Any]]:
    # shortcut: reach-outs have no per-item clock; a local file written after the deletion counts as a re-import.
    loc_mtime = int(local_file.stat().st_mtime * 1000) if local_file.is_file() else 0
    return {k: m for k, m in by_key.items() if ro_tomb.get(k, -1) < loc_mtime}


def _sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def pull_resume_blobs(root_dir: Path, zip_bytes: bytes, blob_ids: dict[str, str], download: Any) -> int:
    """Fetch resumes listed in the snapshot manifest that are missing locally or newer in the cloud."""
    try:
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            index = json.loads(zf.read("manifest.json").decode("utf-8")).get("resume_blobs") or {}
    except Exception:
        return 0
    restored = 0
    for name, info in index.items() if isinstance(index, dict) else []:
        fname = Path(str(name).replace("\\", "/")).name
        blob = str((info or {}).get("blob") or "")
        if not fname or fname.startswith(".") or blob not in blob_ids:
            continue
        dest = root_dir / "resumes" / fname
        want = blob[len("resume-") :].split(".")[0]
        c_mtime = int((info or {}).get("mtime_ms") or 0)
        if dest.is_file() and (_sha256_file(dest) == want or int(dest.stat().st_mtime * 1000) >= c_mtime):
            continue
        payload = download(blob_ids[blob])
        if hashlib.sha256(payload).hexdigest() != want or len(payload) > MAX_RESUME_BYTES:
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(payload)
        if c_mtime:
            os.utime(dest, (c_mtime / 1000, c_mtime / 1000))  # keep cloud mtime so the newer-wins check cannot ping-pong
        restored += 1
    return restored


def _backup_before_v2_merge(root_dir: Path, profile_id: str, auth_path: Path, auth: dict[str, Any]) -> None:
    """One-time safety copy of this profile's DB + profile JSON before the first per-field merge runs."""
    if auth.get("sync_v2_backup_at"):
        return
    pid = (profile_id or "default").strip().lower() or "default"
    bdir = root_dir / "data" / "backups"
    bdir.mkdir(parents=True, exist_ok=True)
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    db = root_dir / "data" / ("jobs.db" if pid == "default" else f"{pid}.db")
    for src in (db, profile_file_path(root_dir, pid)):
        if src.is_file():
            shutil.copy2(src, bdir / f"{src.stem}_pre_sync_v2_{ts}{src.suffix}")
    auth["sync_v2_backup_at"] = _utc_now()
    save_cloud_auth(auth_path, auth)


_VOLATILE_MANIFEST_KEYS = ("synced_at", "desktop_heartbeat_at", "hlc", "device_id", "device_name", "device")


def snapshot_content_hash(zip_bytes: bytes) -> str:
    """Hash of a snapshot's content, ignoring ZIP timestamps and per-upload manifest fields (clock, device, times)."""
    h = hashlib.sha256()
    try:
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            for name in sorted(i.filename for i in zf.infolist() if not i.is_dir()):
                data = zf.read(name)
                if name == "manifest.json":
                    man = json.loads(data.decode("utf-8"))
                    for k in _VOLATILE_MANIFEST_KEYS:
                        man.pop(k, None)
                    data = json.dumps(man, sort_keys=True).encode("utf-8")
                h.update(name.encode("utf-8") + b"\0" + hashlib.sha256(data).digest())
    except Exception:
        return ""
    return h.hexdigest()


def sync_with_google_drive(
    root_dir: Path, auth_path: Path, *, profile_id: str = "default", wait_sec: float | None = None
) -> dict[str, Any]:
    """Full bidirectional cloud sync scoped to profile_id: Pull -> Smart Merge -> Pack -> Push.

    Optimistic concurrency: if the Drive file's version moved while we merged, start over (max 3 tries).
    Duplicate same-name files are all merged; extras are deleted only after a successful upload.
    Single-flight per profile: waits for a running sync (wait_sec=None waits forever), else raises CloudSyncBusy.
    """
    lock = profile_sync_lock(profile_id)
    if not lock.acquire(timeout=-1 if wait_sec is None else max(0.0, wait_sec)):
        raise CloudSyncBusy("Cloud sync untuk profil ini sedang berjalan; coba lagi sebentar lagi.")
    try:
        return _sync_with_google_drive_locked(root_dir, auth_path, profile_id=profile_id)
    finally:
        lock.release()


def _sync_with_google_drive_locked(root_dir: Path, auth_path: Path, *, profile_id: str) -> dict[str, Any]:
    access_token, auth = ensure_valid_access_token(auth_path)
    remote_name = cloud_snapshot_filename(profile_id)
    _backup_before_v2_merge(root_dir, profile_id, auth_path, auth)

    merge_summary: dict[str, Any] = {}
    changed = 0
    restored = 0
    uploaded: dict[str, Any] | None = None
    content_hash = ""
    blob_ids = list_resume_blobs(access_token)
    for _attempt in range(3):
        files = find_cloud_snapshots(access_token, remote_name)
        primary = files[0] if files else None
        base_version = str((primary or {}).get("version") or "")
        changed_before = changed
        remote_hash = ""
        for f in files:
            cloud_bytes = download_cloud_snapshot(access_token, str(f["id"]))
            if f is primary:
                remote_hash = snapshot_content_hash(cloud_bytes)
            restored += pull_resume_blobs(root_dir, cloud_bytes, blob_ids, lambda fid: download_cloud_snapshot(access_token, fid))
            res = merge_cloud_snapshot(root_dir, cloud_bytes, profile_id=profile_id)
            changed += sum(int(res.get(k) or 0) for k in ("jobs_inserted", "jobs_updated", "profiles_merged", "reachouts_merged", "prefs_changed", "deleted"))
            restored += int(res.get("resumes_restored") or 0)
            if f is primary:
                merge_summary = res
            else:
                for k in ("jobs_inserted", "jobs_updated"):
                    merge_summary[k] = int(merge_summary.get(k) or 0) + int(res.get(k) or 0)

        blobs: dict[str, Path] = {}
        zip_bytes, manifest = build_cloud_snapshot(root_dir, profile_id=profile_id, resume_blobs=blobs)
        for blob, path in blobs.items():
            if blob not in blob_ids:
                up = upload_cloud_snapshot(access_token, path.read_bytes(), filename=blob)
                blob_ids[blob] = str(up.get("id") or "")
        content_hash = snapshot_content_hash(zip_bytes)
        if (
            primary
            and len(files) == 1
            and changed == changed_before
            and content_hash
            and content_hash in (remote_hash, str(auth.get("last_upload_hash") or ""))
        ):
            # Nothing new on either side: re-uploading would bump the version and make every other desktop
            # (and then us) sync again forever. Record the remote version so the poll stays quiet.
            uploaded = {"id": str(primary["id"]), "version": base_version}
            break
        if primary and base_version and str(get_drive_file_meta(access_token, str(primary["id"])).get("version") or "") != base_version:
            continue  # another device uploaded meanwhile: re-download and re-merge
        uploaded = upload_cloud_snapshot(
            access_token,
            zip_bytes,
            filename=remote_name,
            existing_file_id=str(primary["id"]) if primary else "",
        )
        for extra in files[1:]:
            try:
                # Another device (e.g. the web app) may have PATCHed this duplicate after we downloaded it:
                # keep it so the next round merges those edits instead of deleting them.
                if str(get_drive_file_meta(access_token, str(extra["id"])).get("version") or "") != str(extra.get("version") or ""):
                    continue
                delete_drive_file(access_token, str(extra["id"]))
            except Exception:
                pass
        break
    if uploaded is None:
        raise RuntimeError("Google Drive file kept changing during sync (3 attempts); will retry.")

    cloud_manifest = merge_summary.get("cloud_manifest") or {}
    remote_dev = str(cloud_manifest.get("device_id") or "")
    synced_at = _utc_now()
    result = {
        "ok": True,
        "synced_at": synced_at,
        "file_id": str(uploaded.get("id") or ""),
        "version": str(uploaded.get("version") or ""),
        "size_kb": round(len(zip_bytes) / 1024, 1),
        "total_jobs": int(manifest.get("total_jobs") or 0),
        "resumes_packed": int(manifest.get("resumes_packed") or 0),
        "pulled_new_jobs": int(merge_summary.get("jobs_inserted") or 0),
        "merged_jobs": int(merge_summary.get("jobs_updated") or 0),
        "restored_resumes": restored,
        "changed_local": changed,
        "remote_device": str(cloud_manifest.get("device_name") or cloud_manifest.get("device") or ""),
        "remote_is_other_device": bool(cloud_manifest) and remote_dev != manifest.get("device_id"),
        "mobile_requests": merge_summary.get("mobile_requests") or load_mobile_requests(root_dir, profile_id),
    }
    auth = load_cloud_auth(auth_path)  # re-read: tokens may have been refreshed meanwhile
    auth["last_sync_at"] = synced_at
    auth["last_remote_version"] = result["version"]
    auth["last_upload_hash"] = content_hash
    auth["last_sync_summary"] = result
    save_cloud_auth(auth_path, auth)
    return result
