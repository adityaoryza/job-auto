"""Automatic version check and 1-click self-updater (Windows EXE & Git installs)."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

from . import APP_VERSION, GITHUB_REPO
from .config import APP_DIR, IS_FROZEN

_CACHE: dict[str, Any] = {"ts": 0.0, "data": None}
CACHE_TTL_SEC = 900  # 15 minutes


def _parse_ver(v: str) -> tuple[int, ...]:
    clean = v.strip().lstrip("vV").split("-")[0]
    parts: list[int] = []
    for p in clean.split("."):
        try:
            parts.append(int(p))
        except ValueError:
            parts.append(0)
    return tuple(parts)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def verify_sha256_manifest(file_path: Path, manifest_text: str, filename: str = "JobAutoStudio-Windows-x64.zip") -> tuple[bool, str]:
    """Verify file_path against a SHA256SUMS.txt manifest line (`<hex>  <filename>`)."""
    expected = ""
    for line in (manifest_text or "").splitlines():
        parts = line.strip().split()
        if len(parts) >= 2 and parts[-1].lstrip("*").lower() == filename.lower():
            expected = parts[0].strip().lower()
            break
    if not expected:
        return True, "no-manifest-entry"
    actual = _sha256_file(file_path)
    if actual != expected:
        return False, f"SHA-256 mismatch (expected {expected[:12]}..., got {actual[:12]}...)"
    return True, actual


def _verify_release_checksum(zip_path: Path, dl_url: str) -> tuple[bool, str]:
    """Fetch sibling SHA256SUMS.txt from the GitHub Release when available and verify the downloaded ZIP."""
    if not dl_url or "/" not in dl_url:
        return True, "skipped"
    sums_url = dl_url.rsplit("/", 1)[0] + "/SHA256SUMS.txt"
    try:
        req = urllib.request.Request(sums_url, headers={"User-Agent": f"JobAutoStudio/{APP_VERSION}"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            manifest = resp.read().decode("utf-8", errors="ignore")
    except Exception:
        # Older releases without SHA256SUMS.txt remain compatible
        return True, "manifest-unavailable"
    return verify_sha256_manifest(zip_path, manifest, dl_url.rsplit("/", 1)[-1])


def _fetch_latest_via_redirect() -> tuple[str, str, str]:
    """Resolve latest release tag via github.com/releases/latest redirect (zero API rate limit)."""
    latest_url = f"https://github.com/{GITHUB_REPO}/releases/latest"
    req = urllib.request.Request(
        latest_url,
        method="HEAD",
        headers={"User-Agent": f"JobAutoStudio/{APP_VERSION}"},
    )
    with urllib.request.urlopen(req, timeout=8) as resp:
        final_url = str(resp.geturl() or "")
    if "/releases/tag/" not in final_url:
        raise ValueError(f"Unexpected redirect URL: {final_url}")
    latest_tag = final_url.rstrip("/").split("/releases/tag/")[-1].strip()
    if not latest_tag:
        raise ValueError("Empty release tag from redirect")
    win_asset_url = f"https://github.com/{GITHUB_REPO}/releases/download/{latest_tag}/JobAutoStudio-Windows-x64.zip"
    return latest_tag, final_url, win_asset_url


def check_for_update(*, force: bool = False) -> dict[str, Any]:
    """Query GitHub Releases for a newer version (cached for 15m)."""
    now = time.time()
    if not force and _CACHE["data"] is not None and (now - float(_CACHE["ts"])) < CACHE_TTL_SEC:
        return dict(_CACHE["data"])

    mode = "exe" if IS_FROZEN else ("git" if (APP_DIR / ".git").is_dir() else "source")
    try:
        try:
            latest_tag, release_url, win_asset_url = _fetch_latest_via_redirect()
        except Exception:
            # Fallback to GitHub REST API if redirect check fails
            api_url = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
            req = urllib.request.Request(
                api_url,
                headers={"Accept": "application/vnd.github+json", "User-Agent": f"JobAutoStudio/{APP_VERSION}"},
            )
            with urllib.request.urlopen(req, timeout=6) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            latest_tag = str(payload.get("tag_name") or "").strip()
            release_url = str(payload.get("html_url") or f"https://github.com/{GITHUB_REPO}/releases")
            win_asset_url = ""
            for asset in payload.get("assets") or []:
                name = str(asset.get("name") or "")
                if name.lower().endswith(".zip") and "windows" in name.lower():
                    win_asset_url = str(asset.get("browser_download_url") or "")
                    break

        latest_ver = latest_tag.lstrip("vV")
        has_update = bool(latest_ver) and _parse_ver(latest_ver) > _parse_ver(APP_VERSION)
        result = {
            "ok": True,
            "current_version": APP_VERSION,
            "latest_version": latest_ver or APP_VERSION,
            "has_update": has_update,
            "release_url": release_url,
            "download_url": win_asset_url,
            "mode": mode,
        }
    except Exception as exc:
        result = {
            "ok": False,
            "current_version": APP_VERSION,
            "latest_version": APP_VERSION,
            "has_update": False,
            "error": str(exc),
            "mode": mode,
        }

    _CACHE["ts"] = now
    _CACHE["data"] = result
    return dict(result)


def install_update() -> tuple[bool, str]:
    """Perform 1-click update:

    - On packaged Windows .exe: downloads latest ZIP via Python (no browser Mark-of-the-Web!),
      stages it, spawns a hidden updater batch script that replaces program files while keeping
      profile.json / resumes/ / data/ intact, and restarts JobAutoStudio.exe automatically.
    - On git clone: runs `git pull --ff-only origin main`.
    """
    info = check_for_update(force=True)

    # 1. Git repository mode (WSL / developer setup)
    if not IS_FROZEN and (APP_DIR / ".git").is_dir():
        try:
            out = subprocess.check_output(
                ["git", "pull", "--ff-only", "origin", "main"],
                cwd=str(APP_DIR),
                stderr=subprocess.STDOUT,
                text=True,
                timeout=30,
            ).strip()
            _CACHE["data"] = None
            return True, f"Git updated: {out.splitlines()[-1] if out else 'OK'}. Restart Studio to reload backend."
        except Exception as exc:
            return False, f"Git pull failed: {exc}"

    # 2. Packaged Windows .exe mode
    if IS_FROZEN and sys.platform == "win32":
        dl_url = str(info.get("download_url") or "")
        if not dl_url:
            return False, "Asset ZIP Windows belum tersedia atau repo masih Private."

        staging = APP_DIR / "_update_staging"
        zip_path = staging / "update.zip"
        extract_dir = staging / "extracted"
        try:
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)
            extract_dir.mkdir(parents=True, exist_ok=True)

            req = urllib.request.Request(dl_url, headers={"User-Agent": f"JobAutoStudio/{APP_VERSION}"})
            with urllib.request.urlopen(req, timeout=120) as resp, zip_path.open("wb") as out_f:
                shutil.copyfileobj(resp, out_f)

            ok_hash, hash_msg = _verify_release_checksum(zip_path, dl_url)
            if not ok_hash:
                return False, f"Verifikasi keamanan paket gagal: {hash_msg}"

            with zipfile.ZipFile(zip_path, "r") as zf:
                zf.extractall(extract_dir)

            # Locate extracted JobAutoStudio folder containing JobAutoStudio.exe
            src_dir = extract_dir / "JobAutoStudio"
            if not (src_dir / "JobAutoStudio.exe").is_file():
                found = list(extract_dir.rglob("JobAutoStudio.exe"))
                if not found:
                    return False, "File JobAutoStudio.exe tidak ditemukan di dalam paket update."
                src_dir = found[0].parent

            # Write hidden helper script to swap binaries after current process exits and relaunch
            bat_path = APP_DIR / "_apply_update.bat"
            exe_target = APP_DIR / "JobAutoStudio.exe"
            pid = os.getpid()
            bat_content = (
                "@echo off\r\n"
                f"timeout /t 2 /nobreak >nul\r\n"
                f"taskkill /PID {pid} /F >nul 2>&1\r\n"
                f"timeout /t 1 /nobreak >nul\r\n"
                f'xcopy "{src_dir}\\*" "{APP_DIR}\\" /E /Y /Q >nul\r\n'
                f'rmdir /S /Q "{staging}" >nul 2>&1\r\n'
                f'start "" "{exe_target}"\r\n'
                f'del "%~f0"\r\n'
            )
            bat_path.write_text(bat_content, encoding="utf-8")

            subprocess.Popen(
                ["cmd.exe", "/c", str(bat_path)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=0x08000000 | 0x00000008,  # CREATE_NO_WINDOW | DETACHED_PROCESS
            )
            return True, "RESTARTING"
        except Exception as exc:
            return False, f"Gagal mengunduh/memasang update: {exc}"

    return False, f"Silakan unduh rilis terbaru di {info.get('release_url', '')}"
