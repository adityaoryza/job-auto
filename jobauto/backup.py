"""1-Click Backup & Restore for Job-Auto Studio profiles, resumes, and SQLite databases."""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

ALLOWED_DIRS = ("profiles", "resumes", "data")
ALLOWED_ROOT_FILES = ("profile.json",)


def export_workspace_zip(root_dir: Path) -> bytes:
    """Bundle local user data (profile.json, profiles/, resumes/, data/) into an in-memory ZIP."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fname in ALLOWED_ROOT_FILES:
            fpath = root_dir / fname
            if fpath.is_file():
                zf.write(fpath, arcname=fname)
        for dirname in ALLOWED_DIRS:
            dpath = root_dir / dirname
            if not dpath.is_dir():
                continue
            for item in sorted(dpath.rglob("*")):
                if item.is_file():
                    rel = item.relative_to(root_dir).as_posix()
                    # Never include local OAuth tokens or nested rolling backup archives inside exported ZIPs
                    # device.json is the per-install sync identity; restoring it elsewhere would clone the device id
                    if rel.endswith("cloud_auth.json") or "/backups/" in rel or rel.endswith(".log") or rel == "data/device.json":
                        continue
                    zf.write(item, arcname=rel)
    return buf.getvalue()


def import_workspace_zip(root_dir: Path, zip_bytes: bytes) -> dict[str, int]:
    """Safely restore profiles, resumes, and databases from a backup ZIP (blocks path traversal)."""
    counts = {"profiles": 0, "resumes": 0, "databases": 0, "skipped": 0}
    root_resolved = root_dir.resolve()
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            raw_name = info.filename.replace("\\", "/").lstrip("/")
            if not raw_name or ".." in raw_name.split("/"):
                counts["skipped"] += 1
                continue
            parts = raw_name.split("/")
            allowed = (len(parts) == 1 and parts[0] in ALLOWED_ROOT_FILES) or (
                len(parts) >= 2 and parts[0] in ALLOWED_DIRS
            )
            if not allowed:
                counts["skipped"] += 1
                continue
            dest = (root_dir / raw_name).resolve()
            if not str(dest).startswith(str(root_resolved)):
                counts["skipped"] += 1
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(zf.read(info))
            if raw_name == "profile.json" or parts[0] == "profiles":
                counts["profiles"] += 1
            elif parts[0] == "resumes":
                counts["resumes"] += 1
            elif parts[0] == "data":
                counts["databases"] += 1
    return counts
