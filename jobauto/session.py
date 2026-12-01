"""Manual browser login and Playwright storage_state persistence."""
from __future__ import annotations

import os
import re
from pathlib import Path

from .config import AUTH_DIR

LOGIN_URLS: dict[str, str] = {
    "linkedin": "https://www.linkedin.com/login",
    "jobstreet": "https://id.jobstreet.com/id/oauth/login",
    "glints": "https://glints.com/id/login",
    "dealls": "https://dealls.com/sign-in",
    "kalibrr": "https://www.kalibrr.com/login",
    "indeed": "https://secure.indeed.com/auth",
}


def auth_path(platform: str, auth_dir: Path | None = None) -> Path:
    base = auth_dir or AUTH_DIR
    safe = re.sub(r"[^\w-]+", "_", platform.lower().strip())
    return base / f"{safe}.json"


def has_session(platform: str, auth_dir: Path | None = None) -> bool:
    return auth_path(platform, auth_dir).is_file()


def interactive_login(platform: str, custom_url: str | None = None, auth_dir: Path | None = None) -> Path:
    """Open a visible browser so the user can log in manually (including 2FA/CAPTCHA)."""
    from playwright.sync_api import sync_playwright

    key = platform.lower().strip()
    url = custom_url or LOGIN_URLS.get(key)
    if not url:
        supported = ", ".join(sorted(LOGIN_URLS))
        raise ValueError(f"Unknown platform '{platform}'. Supported: {supported}")

    target = auth_path(key, auth_dir)
    os.makedirs(target.parent, mode=0o700, exist_ok=True)
    os.chmod(target.parent, 0o700)

    print(f"[{key}] Opening login page: {url}")
    print("Log in manually in the browser window (including any 2FA or verification).")
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        ctx = browser.new_context(
            viewport={"width": 1440, "height": 950},
            storage_state=str(target) if target.is_file() else None,
        )
        page = ctx.new_page()
        page.goto(url, timeout=45000)
        input("Press Enter here once you are logged in... ")
        ctx.storage_state(path=str(target))
        os.chmod(target, 0o600)
        browser.close()

    print(f"[{key}] Session saved to {target} (mode 600)")
    return target
