"""Browser lifecycle helper supporting bundled Chromium or external CDP (Windows Chrome / Brave)."""
from __future__ import annotations

import os
import subprocess
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Iterator

if TYPE_CHECKING:
    from playwright.sync_api import BrowserContext, Playwright

CHROME_WSL_PATH = Path("/mnt/c/Program Files/Google/Chrome/Application/chrome.exe")
BRAVE_WSL_PATH = Path("/mnt/c/Program Files/BraveSoftware/Brave-Browser/Application/brave.exe")

# Distinct default ports so Chrome and Brave never collide
BROWSER_CONFIG: dict[str, dict[str, object]] = {
    "chrome": {
        "exe": CHROME_WSL_PATH,
        "profile": "chrome-job-auto",
        "port": 9222,
    },
    "brave": {
        "exe": BRAVE_WSL_PATH,
        "profile": "brave-job-auto",
        "port": 9223,
    },
}

DEFAULT_CDP_URL = "http://localhost:9222"


def is_cdp_alive(cdp_url: str = DEFAULT_CDP_URL, timeout: float = 1.0) -> bool:
    url = cdp_url.rstrip("/") + "/json/version"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def _stop_debug_profile(profile_name: str) -> bool:
    """Close ONLY a specific Windows debug profile (e.g. brave-job-auto), never touching main browser."""
    safe = "".join(ch for ch in profile_name if ch.isalnum() or ch in ("-", "_"))
    if not safe:
        return False
    ps = (
        f"Get-CimInstance Win32_Process | "
        f"Where-Object {{ $_.CommandLine -like '*--user-data-dir=*{safe}*' }} | "
        f"ForEach-Object {{ Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }}"
    )
    try:
        subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command", ps],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=8,
            check=False,
        )
        return True
    except Exception:
        return False


def _is_debug_profile_running(profile_name: str) -> bool:
    safe = "".join(ch for ch in profile_name if ch.isalnum() or ch in ("-", "_"))
    if not safe:
        return False
    ps = (
        f"$p = Get-CimInstance Win32_Process | "
        f"Where-Object {{ $_.CommandLine -like '*--user-data-dir=*{safe}*' }}; "
        f"if ($p) {{ 'YES' }} else {{ 'NO' }}"
    )
    try:
        out = subprocess.check_output(
            ["powershell.exe", "-NoProfile", "-Command", ps],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=6,
        ).strip()
        return out.endswith("YES")
    except Exception:
        return False


def detect_active_browser() -> tuple[str | None, str | None]:
    """Return (browser_name, cdp_url) for whichever debug browser is currently alive."""
    for name in ("chrome", "brave"):
        cfg = BROWSER_CONFIG[name]
        url = f"http://localhost:{cfg['port']}"
        if is_cdp_alive(url, timeout=0.5):
            # If port 9222 is alive, check whether legacy brave-job-auto is holding it
            if name == "chrome" and _is_debug_profile_running("brave-job-auto") and not _is_debug_profile_running("chrome-job-auto"):
                return "brave", url
            return name, url
    return None, None


def resolve_cdp_url(cdp_url: str | None = None) -> str | None:
    raw = (cdp_url or os.environ.get("CDP_URL") or "").strip()
    if raw:
        return raw
    _, detected_url = detect_active_browser()
    return detected_url


def launch_windows_browser(
    browser: str = "chrome",
    *,
    port: int | None = None,
    profile_name: str | None = None,
) -> str:
    """Launch Windows Chrome or Brave from WSL with remote debugging enabled.

    Automatically frees port 9222 if a legacy brave-job-auto debug window was holding it.
    """
    key = browser.lower().strip()
    if key not in BROWSER_CONFIG:
        raise ValueError(f"Unsupported browser '{browser}'. Choose: chrome, brave")

    cfg = BROWSER_CONFIG[key]
    exe_path = Path(str(cfg["exe"]))
    target_port = int(port if port is not None else cfg["port"])
    prof = profile_name or str(cfg["profile"])
    cdp_url = f"http://localhost:{target_port}"

    # If launching Chrome on 9222 while legacy brave-job-auto is holding 9222, close only brave-job-auto
    if key == "chrome" and is_cdp_alive(cdp_url, timeout=0.8):
        if _is_debug_profile_running("brave-job-auto") and not _is_debug_profile_running(prof):
            print("Closing previous brave-job-auto debug window to switch to Chrome...")
            _stop_debug_profile("brave-job-auto")
            for _ in range(10):
                time.sleep(0.3)
                if not is_cdp_alive(cdp_url, timeout=0.5):
                    break

    if is_cdp_alive(cdp_url, timeout=0.8):
        print(f"{key.title()} CDP is already running at {cdp_url}")
        return cdp_url

    if not exe_path.is_file():
        raise FileNotFoundError(
            f"{key.title()} executable not found at {exe_path}. "
            f"Launch {key.title()} manually on Windows with --remote-debugging-port={target_port}."
        )

    win_user = "Public"
    try:
        out = subprocess.check_output(
            ["cmd.exe", "/c", "echo", "%USERNAME%"],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
        ).strip()
        if out and "%" not in out:
            win_user = out
    except Exception:
        pass

    user_data_dir = f"C:\\Users\\{win_user}\\{prof}"
    cmd = [
        str(exe_path),
        f"--remote-debugging-port={target_port}",
        f"--user-data-dir={user_data_dir}",
    ]
    subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )

    print(f"Launching Windows {key.title()} (profile: {user_data_dir})...")
    for _ in range(24):
        time.sleep(0.5)
        if is_cdp_alive(cdp_url, timeout=1.0):
            print(f"{key.title()} CDP ready at {cdp_url}")
            return cdp_url

    print(f"{key.title()} launched, waiting for CDP at {cdp_url} timed out. Check the browser window.")
    return cdp_url


def launch_windows_brave(port: int = 9223, profile_name: str = "brave-job-auto") -> str:
    return launch_windows_browser("brave", port=port, profile_name=profile_name)


def launch_windows_chrome(port: int = 9222, profile_name: str = "chrome-job-auto") -> str:
    return launch_windows_browser("chrome", port=port, profile_name=profile_name)


@contextmanager
def open_context(
    playwright: Playwright,
    *,
    headless: bool,
    slow_mo: int = 0,
    storage_state: str | None = None,
    cdp_url: str | None = None,
) -> Iterator[tuple[BrowserContext, bool]]:
    """Yield (context, is_external_cdp).

    When connecting over CDP (Windows Chrome/Brave), reuses the existing browser profile
    context and leaves the user's browser running when finished.
    """
    target_cdp = resolve_cdp_url(cdp_url)
    if target_cdp:
        browser = playwright.chromium.connect_over_cdp(target_cdp)
        ctx = browser.contexts[0] if browser.contexts else browser.new_context()
        try:
            yield ctx, True
        finally:
            pass
        return

    browser = playwright.chromium.launch(headless=headless, slow_mo=slow_mo)
    ctx = browser.new_context(
        viewport={"width": 1440, "height": 950},
        storage_state=storage_state,
    )
    try:
        yield ctx, False
    finally:
        ctx.close()
        browser.close()
