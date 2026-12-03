"""Browser lifecycle helper supporting bundled Chromium or external CDP (Windows native / WSL2)."""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
import threading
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

# Background tasks run in a REAL browser window parked off-screen (never headless, never minimized).
OFFSCREEN_LEFT = -32000
OFFSCREEN_TOP = -32000
OFFSCREEN_WIDTH = 1366
OFFSCREEN_HEIGHT = 900
# Windows ShowWindow code: show in normal state WITHOUT activating (never steals focus).
SW_SHOWNOACTIVATE = 4

# Extra flags only for a browser Job-Auto spawns itself for a background task.
# - occluded/renderer/timer flags: an off-screen window counts as occluded, which would
#   otherwise throttle timers and pause rendering of the task pages.
# - Translate + MediaRouter (Cast discovery) do background work no task needs.
# Not added: --disable-extensions (the profile may rely on password managers) and
# --renderer-process-limit (site isolation still forces per-site processes, so it saves little
# while risking cross-site process sharing).
BACKGROUND_LAUNCH_FLAGS: tuple[str, ...] = (
    f"--window-position={OFFSCREEN_LEFT},{OFFSCREEN_TOP}",
    f"--window-size={OFFSCREEN_WIDTH},{OFFSCREEN_HEIGHT}",
    "--disable-backgrounding-occluded-windows",
    "--disable-renderer-backgrounding",
    "--disable-background-timer-throttling",
    "--disable-features=Translate,MediaRouter",
)

# Cap concurrent background tabs (and Playwright drivers) across the whole app.
MAX_BACKGROUND_TABS = 3
_BG_SLOTS = threading.BoundedSemaphore(MAX_BACKGROUND_TABS)
BG_SLOT_TIMEOUT_SEC = 90.0

# Requests aborted on background task pages (CDP Network.setBlockedURLs wildcard syntax).
# Never applied to user-visible pages. Keeps the HTTP cache (unlike page.route()).
BLOCKED_URL_PATTERNS: tuple[str, ...] = (
    # images / media / fonts (Chrome matches '*'-separated parts as ordered substrings)
    "*.png", "*.jpg", "*.jpeg", "*.gif", "*.webp", "*.avif", "*.ico", "*.bmp",
    "*.woff", "*.ttf", "*.otf", "*.eot",
    "*.mp4", "*.webm", "*.mp3", "*.m3u8",
    "*://media.licdn.com/dms/image/*",
    "*://images.glints.com/*",
    # analytics / ads / trackers
    "*google-analytics.com/*",
    "*googletagmanager.com/*",
    "*doubleclick.net/*",
    "*googlesyndication.com/*",
    "*googleadservices.com/*",
    "*://connect.facebook.net/*",
    "*facebook.com/tr*",
    "*hotjar.com/*",
    "*segment.com/*",
    "*segment.io/*",
    "*clarity.ms/*",
    "*mixpanel.com/*",
    "*amplitude.com/*",
    "*fullstory.com/*",
    "*://analytics.tiktok.com/*",
    "*://bat.bing.com/*",
    "*://px.ads.linkedin.com/*",
    "*://snap.licdn.com/*",
)


def _cdp_pattern_match(url: str, pattern: str) -> bool:
    # Same rule as Chrome's InspectorNetworkAgent: '*'-separated parts must occur in order.
    pos = 0
    for part in pattern.split("*"):
        idx = url.find(part, pos)
        if idx < 0:
            return False
        pos = idx + len(part)
    return True


def should_block_url(url: str) -> bool:
    """Python mirror of the CDP blocklist for tests and diagnostics."""
    low = (url or "").lower()
    if not low.startswith(("http://", "https://")):
        return False
    return any(_cdp_pattern_match(low, pat) for pat in BLOCKED_URL_PATTERNS)


def browser_for_cdp(cdp_url: str | None) -> str:
    """Infer 'chrome' or 'brave' from a Job-Auto CDP url (9223 / 9330-9399 are Brave ports)."""
    m = re.search(r":(\d{2,5})", cdp_url or "")
    port = int(m.group(1)) if m else 0
    return "brave" if port == 9223 or 9330 <= port <= 9399 else "chrome"


def build_launch_args(exe: str, *, port: int, user_data_dir: str, background: bool) -> list[str]:
    """Command line for a Job-Auto debug browser. background=True parks the window off-screen."""
    cmd = [
        str(exe),
        f"--remote-debugging-port={port}",
        f"--user-data-dir={user_data_dir}",
        "--no-first-run",
        "--no-default-browser-check",
    ]
    if background:
        cmd.extend(BACKGROUND_LAUNCH_FLAGS)
    return cmd


def plan_task_window(*, headed: bool, spawned: bool, external_cdp: bool = True) -> dict[str, Any]:
    """Decide how a task opens its pages.

    - own context (bundled Chromium, no CDP): plain new_page, resources blocked.
    - headed (developer view): normal tab in the user's window, nothing blocked, no slot.
    - background: dedicated off-screen window per page. If Job-Auto spawned the browser itself
      (whole browser already off-screen) a plain new_page is an acceptable fallback; on a browser
      the user opened, the fallback is a background tab (never activated).
    """
    if not external_cdp:
        return {"mode": "own", "block": True, "new_page_fallback": True}
    if headed:
        return {"mode": "visible", "block": False, "new_page_fallback": True}
    return {"mode": "offscreen", "block": True, "new_page_fallback": bool(spawned)}


def window_is_user_visible(bounds: dict[str, Any] | None) -> bool:
    """True when a window is on-screen and not minimized (i.e. the user may be looking at it)."""
    b = bounds or {}
    if str(b.get("windowState") or "normal") == "minimized":
        return False
    try:
        return int(b.get("left") or 0) > -10000 and int(b.get("top") or 0) > -10000
    except (TypeError, ValueError):
        return True


def profile_browser_spec(profile_id: str = "default", browser: str = "chrome") -> tuple[int, str, str]:
    """Return isolated (port, user_data_profile_name, cdp_url) for a Job-Auto profile.

    - 'default' preserves the original chrome-job-auto:9222 / brave-job-auto:9223 session.
    - Every additional profile gets its own dedicated user-data-dir and deterministic CDP port
      (9230-9299 for Chrome, 9330-9399 for Brave) so 2+ people never share cookies or logins.
    """
    key = browser.lower().strip()
    if key not in BROWSER_DEFAULTS:
        key = "chrome"
    cfg = BROWSER_DEFAULTS[key]
    pid = (profile_id or "default").strip().lower()
    if not pid or pid == "default":
        port = int(cfg["port"])
        prof = str(cfg["profile"])
        return port, prof, f"http://localhost:{port}"
    slug = re.sub(r"[^a-z0-9]+", "-", pid).strip("-")[:32] or "user"
    digest = int(hashlib.sha256(pid.encode("utf-8")).hexdigest()[:8], 16)
    base_port = 9230 if key == "chrome" else 9330
    port = base_port + (digest % 70)
    prof = f"{cfg['profile']}-{slug}"
    return port, prof, f"http://localhost:{port}"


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

    headless=True is a legacy name: it never runs headless. It starts the normal browser with the
    same saved user-data-dir (so logins work) but parks its window off-screen
    (--window-position=-32000,-32000) and, on Windows, shows it without activation, so it never
    steals focus or covers the screen. See BACKGROUND_LAUNCH_FLAGS.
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
    cmd = build_launch_args(str(exe_path), port=target_port, user_data_dir=user_data_dir, background=headless)
    popen_kwargs: dict[str, object] = {
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
    }
    if headless and IS_WINDOWS:
        # Real window shown in normal state at an off-screen position, never activated:
        # it can't steal focus or cover the screen, and is not headless (job boards block that).
        si = subprocess.STARTUPINFO()  # type: ignore[attr-defined]
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW  # type: ignore[attr-defined]
        si.wShowWindow = SW_SHOWNOACTIVATE
        popen_kwargs["startupinfo"] = si
    if IS_WINDOWS:
        popen_kwargs["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        popen_kwargs["start_new_session"] = True

    subprocess.Popen(cmd, **popen_kwargs)

    mode_str = "off-screen background" if headless else "headed"
    print(f"Launching {key.title()} ({mode_str}, profile: {user_data_dir})...")
    for _ in range(24):
        time.sleep(0.5)
        if is_cdp_alive(cdp_url, timeout=1.0):
            print(f"{key.title()} CDP ready at {cdp_url}")
            return cdp_url

    print(f"{key.title()} launched, waiting for CDP at {cdp_url} timed out. Check the browser window.")
    return cdp_url


# cdp_url -> number of running tasks using a browser Job-Auto spawned itself.
# Slow launch/close work runs outside the lock; _SPAWN_BUSY marks a cdp_url being launched or closed,
# so only callers for that same browser wait (on _SPAWN_COND) and other profiles are never blocked.
_SPAWN_LOCK = threading.Lock()
_SPAWN_COND = threading.Condition(_SPAWN_LOCK)
_SPAWN_REFS: dict[str, int] = {}
_SPAWN_BUSY: set[str] = set()
# Self-spawned browsers the user has been shown (developer mode): never auto-closed.
_USER_OWNED: set[str] = set()


def _claim_spawn_slot(url: str) -> None:
    with _SPAWN_COND:
        _SPAWN_COND.wait_for(lambda: url not in _SPAWN_BUSY)
        _SPAWN_BUSY.add(url)


def _release_spawn_slot(url: str) -> None:
    with _SPAWN_COND:
        _SPAWN_BUSY.discard(url)
        _SPAWN_COND.notify_all()


def ensure_task_cdp(
    preferred_cdp: str | None = None,
    *,
    browser: str = "chrome",
    headed: bool = False,
    profile_id: str = "default",
) -> tuple[str | None, bool]:
    """Ensure a CDP browser is ready for a task (strictly isolated per profile_id).

    Returns (cdp_url, holds_spawn_ref). holds_spawn_ref=True means the browser was spawned by
    Job-Auto for background work and this caller now holds a reference: it MUST call
    stop_headless_cdp(browser, profile_id=...) exactly once when done. A browser the user already
    had open is reused as-is (False) and is never closed by tasks.
    """
    pid = (profile_id or "default").strip().lower()
    port, prof_name, spec_cdp = profile_browser_spec(pid, browser)
    _claim_spawn_slot(spec_cdp)
    try:
        if _SPAWN_REFS.get(spec_cdp, 0) > 0 and is_cdp_alive(spec_cdp, timeout=0.8):
            if headed:
                # Our off-screen background browser is running: developer mode must see it, so bring it
                # on-screen and hand it to the user (never auto-closed from now on).
                _show_spawned_windows(spec_cdp)
            with _SPAWN_COND:
                if headed:
                    _USER_OWNED.add(spec_cdp)
                _SPAWN_REFS[spec_cdp] += 1
            return spec_cdp, True
        if pid != "default":
            # Strict isolation: NEVER fall back to default profile's port 9222/9223!
            if is_cdp_alive(spec_cdp, timeout=0.8):
                return spec_cdp, False
        else:
            existing = resolve_cdp_url(preferred_cdp)
            if existing and is_cdp_alive(existing, timeout=0.8):
                return existing, False
        try:
            url = launch_windows_browser(browser, port=port, profile_name=prof_name, headless=not headed)
        except Exception:
            return None, False
        if not is_cdp_alive(url, timeout=1.0):
            return None, False
        if headed:
            return url, False
        with _SPAWN_COND:
            _SPAWN_REFS[url] = _SPAWN_REFS.get(url, 0) + 1
        return url, True
    finally:
        _release_spawn_slot(spec_cdp)


def set_browser_window_state(ctx: Any, page: Any, state: str = "normal") -> None:
    """Set the window state of `page` via CDP. Only for user-triggered actions (open/apply).

    "normal" also pulls a window parked off-screen by a background task back on-screen.
    Background tasks must not call this: they use TaskPages (dedicated off-screen windows).
    """
    try:
        cdp_sess = ctx.new_cdp_session(page)
        try:
            win = cdp_sess.send("Browser.getWindowForTarget")
            win_id = win.get("windowId")
            if win_id is not None:
                cdp_sess.send("Browser.setWindowBounds", {"windowId": win_id, "bounds": {"windowState": state}})
                bounds = win.get("bounds") or {}
                if state == "normal" and int(bounds.get("left") or 0) <= -10000:
                    cdp_sess.send(
                        "Browser.setWindowBounds",
                        {"windowId": win_id, "bounds": {"left": 60, "top": 40, "width": OFFSCREEN_WIDTH, "height": OFFSCREEN_HEIGHT}},
                    )
        finally:
            try:
                cdp_sess.detach()
            except Exception:
                pass
    except Exception:
        pass


def _with_browser_session(cdp_url: str, fn: Any, timeout_sec: float) -> None:
    """Run fn(browser_cdp_session) against cdp_url in its own thread (callers may be inside sync_playwright())."""

    def _run() -> None:
        try:
            from playwright.sync_api import sync_playwright

            with sync_playwright() as p:
                fn(p.chromium.connect_over_cdp(cdp_url, timeout=5000).new_browser_cdp_session())
        except Exception:
            pass

    t = threading.Thread(target=_run, daemon=True)
    t.start()
    t.join(timeout_sec)


def _page_windows(sess: Any) -> list[dict[str, Any]]:
    wins = []
    for info in sess.send("Target.getTargets").get("targetInfos", []):
        if info.get("type") != "page":
            continue
        try:
            wins.append(sess.send("Browser.getWindowForTarget", {"targetId": info["targetId"]}))
        except Exception:
            continue
    return wins


def _show_spawned_windows(cdp_url: str, *, timeout_sec: float = 8.0) -> None:
    """Pull every window of a background (off-screen) browser on-screen, like set_browser_window_state('normal')."""

    def _show(sess: Any) -> None:
        for win in _page_windows(sess):
            bounds: dict[str, Any] = {"windowState": "normal"}
            sess.send("Browser.setWindowBounds", {"windowId": win["windowId"], "bounds": bounds})
            if int((win.get("bounds") or {}).get("left") or 0) <= -10000:
                bounds = {"left": 60, "top": 40, "width": OFFSCREEN_WIDTH, "height": OFFSCREEN_HEIGHT}
                sess.send("Browser.setWindowBounds", {"windowId": win["windowId"], "bounds": bounds})

    _with_browser_session(cdp_url, _show, timeout_sec)


def _close_spawned_browser(cdp_url: str, profile_name: str, *, timeout_sec: float = 8.0) -> str:
    """Graceful CDP Browser.close; Stop-Process only as fallback. Returns 'kept'|'closed'|'killed'.

    Kept when any window is on-screen or minimized (the user has it), or when visibility could not be checked.
    """
    outcome: dict[str, str] = {}

    def _check_and_close(sess: Any) -> None:
        for win in _page_windows(sess):
            b = win.get("bounds") or {}
            if str(b.get("windowState") or "") == "minimized" or window_is_user_visible(b):
                outcome["state"] = "kept"  # the user brought a window on-screen (maybe minimized it since): leave it
                return
        outcome["state"] = "closing"
        try:
            sess.send("Browser.close")
        except Exception:
            pass  # connection drops as the browser exits

    _with_browser_session(cdp_url, _check_and_close, timeout_sec)
    if outcome.get("state") != "closing":
        return "kept"  # visible, or the check failed: never kill a browser we could not inspect
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        if not is_cdp_alive(cdp_url, timeout=0.5):
            return "closed"
        time.sleep(0.3)
    _stop_debug_profile(profile_name)
    return "killed"


def stop_headless_cdp(browser: str = "chrome", *, profile_id: str = "default") -> None:
    """Release one task reference on a Job-Auto-spawned background browser.

    The browser is closed (gracefully) only when the last task releases it, and only if it was
    spawned by Job-Auto in this process. A browser the user opened is never touched.
    """
    _, prof_name, url = profile_browser_spec(profile_id, browser)
    with _SPAWN_COND:
        _SPAWN_COND.wait_for(lambda: url not in _SPAWN_BUSY)
        refs = _SPAWN_REFS.get(url, 0)
        if refs > 1:
            _SPAWN_REFS[url] = refs - 1
            return
        _SPAWN_REFS.pop(url, None)
        if refs != 1:
            return
        if url in _USER_OWNED:
            _USER_OWNED.discard(url)  # the user has it now: drop our ref, leave it open
            return
        # Mark busy so a new task can't grab a browser that is exiting; other browsers are not blocked.
        _SPAWN_BUSY.add(url)
    try:
        _close_spawned_browser(url, prof_name)
    finally:
        _release_spawn_slot(url)


def _page_target_id(ctx: Any, page: Any) -> str:
    sess = ctx.new_cdp_session(page)
    try:
        return str(sess.send("Target.getTargetInfo").get("targetInfo", {}).get("targetId") or "")
    finally:
        try:
            sess.detach()
        except Exception:
            pass


def _open_page_via_target(ctx: Any, *, new_window: bool, timeout_sec: float = 8.0) -> Any | None:
    """Create a never-activated target (off-screen window or background tab) and return its Page."""
    bsess = ctx.browser.new_browser_cdp_session()
    try:
        known = {id(pg) for pg in ctx.pages}
        params: dict[str, Any] = {"url": "about:blank", "background": True}
        if new_window:
            params.update(
                newWindow=True, left=OFFSCREEN_LEFT, top=OFFSCREEN_TOP, width=OFFSCREEN_WIDTH, height=OFFSCREEN_HEIGHT
            )
        try:
            target_id = bsess.send("Target.createTarget", params)["targetId"]
        except Exception:
            if not new_window:
                raise
            # Older Chrome without left/top/width/height on createTarget.
            target_id = bsess.send("Target.createTarget", {"url": "about:blank", "background": True, "newWindow": True})["targetId"]
        if new_window:
            try:
                win = bsess.send("Browser.getWindowForTarget", {"targetId": target_id})
                bsess.send(
                    "Browser.setWindowBounds",
                    {
                        "windowId": win["windowId"],
                        "bounds": {"left": OFFSCREEN_LEFT, "top": OFFSCREEN_TOP, "width": OFFSCREEN_WIDTH, "height": OFFSCREEN_HEIGHT},
                    },
                )
            except Exception:
                pass
        deadline = time.monotonic() + timeout_sec
        while time.monotonic() < deadline:
            for pg in ctx.pages:
                if id(pg) in known:
                    continue
                known.add(id(pg))
                try:
                    if _page_target_id(ctx, pg) == target_id:
                        return pg
                except Exception:
                    continue
            try:
                ctx.wait_for_event("page", timeout=400)
            except Exception:
                pass
        try:
            bsess.send("Target.closeTarget", {"targetId": target_id})
        except Exception:
            pass
        return None
    finally:
        try:
            bsess.detach()
        except Exception:
            pass


def _block_page_resources(ctx: Any, page: Any) -> Any | None:
    """Abort images/media/fonts/trackers for one page. Returns the CDP session (keep it attached)."""
    try:
        sess = ctx.new_cdp_session(page)
        # Tiny buffers: this session never reads bodies, so don't keep a second copy of them.
        sess.send("Network.enable", {"maxTotalBufferSize": 1024, "maxResourceBufferSize": 1024})
        sess.send("Network.setBlockedURLs", {"urls": list(BLOCKED_URL_PATTERNS)})
        return sess
    except Exception:
        return None


class TaskPages:
    """Pages owned by one task. Closes every page (and its off-screen window) it opened."""

    def __init__(self, ctx: Any, plan: dict[str, Any]) -> None:
        self.ctx = ctx
        self.plan = plan
        self._pages: list[Any] = []
        self._sessions: dict[int, Any] = {}

    def new_page(self) -> Any:
        page = None
        if self.plan["mode"] == "offscreen":
            for new_window in (True, False):
                try:
                    page = _open_page_via_target(self.ctx, new_window=new_window)
                except Exception:
                    page = None
                if page is not None:
                    break
                if new_window and self.plan["new_page_fallback"]:
                    break  # self-spawned browser is off-screen as a whole: plain new_page is fine
        if page is None:
            if self.plan["mode"] == "offscreen" and not self.plan["new_page_fallback"]:
                raise RuntimeError("Gagal membuka jendela background off-screen di browser (CDP Target.createTarget).")
            page = self.ctx.new_page()
        if self.plan["block"]:
            sess = _block_page_resources(self.ctx, page)
            if sess is not None:
                self._sessions[id(page)] = sess
        self._pages.append(page)
        return page

    def close_page(self, page: Any) -> None:
        sess = self._sessions.pop(id(page), None)
        if sess is not None:
            try:
                sess.detach()
            except Exception:
                pass
        try:
            if not page.is_closed():
                if self.plan["mode"] == "visible" and len(self.ctx.pages) <= 1:
                    page.goto("about:blank")  # never close the user's last tab (would quit the browser)
                else:
                    page.close(run_before_unload=False)
        except Exception:
            pass
        if page in self._pages:
            self._pages.remove(page)

    def close_all(self) -> None:
        for page in list(self._pages):
            self.close_page(page)


@contextmanager
def task_pages(ctx: Any, plan: dict[str, Any]) -> Iterator[TaskPages]:
    """Yield a TaskPages; background plans take one of MAX_BACKGROUND_TABS global slots."""
    use_slot = bool(plan.get("block"))
    if use_slot and not _BG_SLOTS.acquire(timeout=BG_SLOT_TIMEOUT_SEC):
        raise RuntimeError(f"Semua {MAX_BACKGROUND_TABS} slot tab background sedang dipakai. Coba lagi setelah tugas lain selesai.")
    tp = TaskPages(ctx, plan)
    try:
        yield tp
    finally:
        tp.close_all()
        if use_slot:
            _BG_SLOTS.release()


@contextmanager
def open_task_browser(cdp_url: str, *, headed: bool, spawned: bool) -> Iterator[TaskPages]:
    """One Playwright driver + CDP connection for a task; yields its TaskPages."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(cdp_url)
        ctx = browser.contexts[0] if browser.contexts else browser.new_context()
        with task_pages(ctx, plan_task_window(headed=headed, spawned=spawned)) as tp:
            yield tp


def check_environment_requirements(profile_id: str = "default") -> dict[str, bool]:
    """Check whether Chrome/Brave is installed and whether this profile's Job-Auto debug browser has been initialized."""
    chrome_ok = _find_browser_exe("chrome") is not None
    brave_ok = _find_browser_exe("brave") is not None
    profile_init = False
    for bname in ("chrome", "brave"):
        _, prof, _ = profile_browser_spec(profile_id, bname)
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
