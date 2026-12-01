"""Browser lifecycle helper supporting bundled Chromium or external CDP (Windows native / WSL2)."""
from __future__ import annotations

import os
import subprocess
import sys
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterator

if TYPE_CHECKING:
    from playwright.sync_api import BrowserContext, Playwright

IS_WINDOWS = sys.platform == "win32"
WIN_NO_WINDOW = 0x08000000 if IS_WINDOWS else 0

BROWSER_DEFAULTS: dict[str, dict[str, object]] = {
    "chrome": {"profile": "chrome-job-auto", "port": 9222},
    "brave": {"profile": "brave-job-auto", "port": 9223},
}

DEFAULT_CDP_URL = "http://localhost:9222"


def _candidate_executables(browser: str) -> list[Path]:
    key = browser.lower().strip()
    if IS_WINDOWS:
        local_app = os.environ.get("LOCALAPPDATA", "")
        if key == "chrome":
            return [
                Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
                Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
                Path(local_app) / r"Google\Chrome\Application\chrome.exe",
            ]
        return [
            Path(r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe"),
            Path(r"C:\Program Files (x86)\BraveSoftware\Brave-Browser\Application\brave.exe"),
            Path(local_app) / r"BraveSoftware\Brave-Browser\Application\brave.exe",
        ]

    # WSL2 paths
    if key == "chrome":
        return [
            Path("/mnt/c/Program Files/Google/Chrome/Application/chrome.exe"),
            Path("/mnt/c/Program Files (x86)/Google/Chrome/Application/chrome.exe"),
        ]
    return [
        Path("/mnt/c/Program Files/BraveSoftware/Brave-Browser/Application/brave.exe"),
        Path("/mnt/c/Program Files (x86)/BraveSoftware/Brave-Browser/Application/brave.exe"),
    ]


def _find_browser_exe(browser: str) -> Path | None:
    for path in _candidate_executables(browser):
        if path.is_file():
            return path
    return None


def _get_windows_user_dir(profile_name: str) -> str:
    if IS_WINDOWS:
        base = os.environ.get("USERPROFILE") or str(Path.home())
        return str(Path(base) / profile_name)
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
    return f"C:\\Users\\{win_user}\\{profile_name}"


def is_cdp_alive(cdp_url: str = DEFAULT_CDP_URL, timeout: float = 1.0) -> bool:
    url = cdp_url.rstrip("/") + "/json/version"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def _ps_exe() -> str:
    return "powershell" if IS_WINDOWS else "powershell.exe"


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
    run_kw: dict[str, object] = {
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "timeout": 8,
        "check": False,
    }
    if IS_WINDOWS:
        run_kw["creationflags"] = WIN_NO_WINDOW
    try:
        subprocess.run([_ps_exe(), "-NoProfile", "-NonInteractive", "-Command", ps], **run_kw)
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
    out_kw: dict[str, object] = {
        "stderr": subprocess.DEVNULL,
        "text": True,
        "timeout": 6,
    }
    if IS_WINDOWS:
        out_kw["creationflags"] = WIN_NO_WINDOW
    try:
        out = subprocess.check_output([_ps_exe(), "-NoProfile", "-NonInteractive", "-Command", ps], **out_kw).strip()
        return out.endswith("YES")
    except Exception:
        return False


def detect_active_browser() -> tuple[str | None, str | None]:
    """Return (browser_name, cdp_url) using fast pure-HTTP checks (zero subprocesses)."""
    for name in ("chrome", "brave"):
        cfg = BROWSER_DEFAULTS[name]
        url = f"http://localhost:{cfg['port']}"
        if is_cdp_alive(url, timeout=0.4):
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
    headless: bool = False,
) -> str:
    """Launch Google Chrome or Brave (native Windows or WSL2) with remote debugging enabled.

    When headless=True, uses `--headless=new` against the exact same saved `chrome-job-auto`
    user-data-dir so all cookies, localStorage, and IndexedDB login sessions work silently in
    the background with zero visible window.
    """
    key = browser.lower().strip()
    if key not in BROWSER_DEFAULTS:
        raise ValueError(f"Unsupported browser '{browser}'. Choose: chrome, brave")

    cfg = BROWSER_DEFAULTS[key]
    target_port = int(port if port is not None else cfg["port"])
    prof = profile_name or str(cfg["profile"])
    cdp_url = f"http://localhost:{target_port}"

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

    exe_path = _find_browser_exe(key)
    if not exe_path:
        raise FileNotFoundError(
            f"{key.title()} tidak ditemukan di komputer ini. Pastikan Google Chrome sudah terinstall."
        )

    user_data_dir = _get_windows_user_dir(prof)
    cmd = [
        str(exe_path),
        f"--remote-debugging-port={target_port}",
        f"--user-data-dir={user_data_dir}",
        "--no-first-run",
        "--no-default-browser-check",
    ]
    popen_kwargs: dict[str, object] = {
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
    }
    if headless:
        # Use a real normal Chrome window started minimized (SW_SHOWMINNOACTIVE) so it never
        # steals focus or covers the screen, while remaining a normal user browser (avoiding
        # HeadlessChrome blocks on job boards and letting the user click taskbar if login/CAPTCHA appears).
        cmd.append("--start-minimized")
        if IS_WINDOWS:
            si = subprocess.STARTUPINFO()  # type: ignore[attr-defined]
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW  # type: ignore[attr-defined]
            si.wShowWindow = 7  # SW_SHOWMINNOACTIVE (minimized, never steals focus)
            popen_kwargs["startupinfo"] = si
    if IS_WINDOWS:
        popen_kwargs["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        popen_kwargs["start_new_session"] = True

    subprocess.Popen(cmd, **popen_kwargs)

    mode_str = "minimized background" if headless else "headed"
    print(f"Launching {key.title()} ({mode_str}, profile: {user_data_dir})...")
    for _ in range(24):
        time.sleep(0.5)
        if is_cdp_alive(cdp_url, timeout=1.0):
            print(f"{key.title()} CDP ready at {cdp_url}")
            return cdp_url

    print(f"{key.title()} launched, waiting for CDP at {cdp_url} timed out. Check the browser window.")
    return cdp_url


def ensure_task_cdp(
    preferred_cdp: str | None = None,
    *,
    browser: str = "chrome",
    headed: bool = False,
) -> tuple[str | None, bool]:
    """Ensure a CDP browser is ready for Search/Sync.

    Returns (cdp_url, spawned_headless). If a browser CDP is already running, reuses it
    (spawned_headless=False). Otherwise launches Chrome/Brave in `--headless=new` mode by
    default (when headed=False) or visibly (when headed=True) using the saved profile.
    """
    existing = resolve_cdp_url(preferred_cdp)
    if existing and is_cdp_alive(existing, timeout=0.8):
        return existing, False
    try:
        url = launch_windows_browser(browser, headless=not headed)
        if is_cdp_alive(url, timeout=1.0):
            return url, (not headed)
    except Exception:
        pass
    return None, False


def set_browser_window_state(ctx: Any, page: Any, state: str = "minimized") -> None:
    """Use Chrome DevTools Protocol Browser.setWindowBounds to reliably minimize or restore Chrome."""
    try:
        cdp_sess = ctx.new_cdp_session(page)
        try:
            win = cdp_sess.send("Browser.getWindowForTarget")
            win_id = win.get("windowId")
            if win_id is not None:
                cdp_sess.send("Browser.setWindowBounds", {"windowId": win_id, "bounds": {"windowState": state}})
        finally:
            try:
                cdp_sess.detach()
            except Exception:
                pass
    except Exception:
        pass


def stop_headless_cdp(browser: str = "chrome") -> None:
    """Cleanly stop the temporary headless debug profile after a background task completes."""
    cfg = BROWSER_DEFAULTS.get(browser.lower().strip(), BROWSER_DEFAULTS["chrome"])
    _stop_debug_profile(str(cfg["profile"]))


def check_environment_requirements() -> dict[str, bool]:
    """Check whether Chrome/Brave is installed and whether a Job-Auto debug profile has been initialized."""
    chrome_ok = _find_browser_exe("chrome") is not None
    brave_ok = _find_browser_exe("brave") is not None
    profile_init = False
    for bname in ("chrome", "brave"):
        prof = str(BROWSER_DEFAULTS[bname]["profile"])
        if IS_WINDOWS:
            base = Path(os.environ.get("USERPROFILE") or str(Path.home()))
            if (base / prof / "Default").is_dir():
                profile_init = True
                break
        else:
            win_dir = _get_windows_user_dir(prof)
            if win_dir.startswith("C:\\"):
                wsl_path = Path("/mnt/c/" + win_dir[3:].replace("\\", "/"))
                if (wsl_path / "Default").is_dir():
                    profile_init = True
                    break
    return {
        "chrome_installed": chrome_ok,
        "brave_installed": brave_ok,
        "browser_installed": chrome_ok or brave_ok,
        "browser_profile_initialized": profile_init,
    }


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
    """Yield (context, is_external_cdp)."""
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
