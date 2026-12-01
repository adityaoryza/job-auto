"""CI & pre-release gate: verifies version consistency, local CSS bundle, CHANGELOG entry, and inline JS syntax."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _extract_version(path: Path, pattern: str, label: str) -> str:
    txt = path.read_text(encoding="utf-8")
    m = re.search(pattern, txt, re.M)
    if not m:
        raise SystemExit(f"[FAIL] Could not find {label} in {path.name}")
    return m.group(1).strip()


def main() -> None:
    v_init = _extract_version(ROOT / "jobauto" / "__init__.py", r'^APP_VERSION\s*=\s*"([^"]+)"', "APP_VERSION")
    v_pyproj = _extract_version(ROOT / "pyproject.toml", r'^version\s*=\s*"([^"]+)"', "pyproject version")
    v_win_file = _extract_version(
        ROOT / "windows_version_info.txt", r"StringStruct\('FileVersion',\s*'([^']+)'\)", "Windows FileVersion"
    )
    v_win_prod = _extract_version(
        ROOT / "windows_version_info.txt", r"StringStruct\('ProductVersion',\s*'([^']+)'\)", "Windows ProductVersion"
    )

    versions = {
        "jobauto/__init__.py": v_init,
        "pyproject.toml": v_pyproj,
        "windows_version_info.txt (FileVersion)": v_win_file,
        "windows_version_info.txt (ProductVersion)": v_win_prod,
    }
    if len(set(versions.values())) != 1:
        raise SystemExit(f"[FAIL] Version mismatch across files: {versions}")

    ref_name = os.environ.get("GITHUB_REF_NAME", "").strip()
    if ref_name.startswith("v") and ref_name[1:] != v_init:
        raise SystemExit(f"[FAIL] Git tag {ref_name} does not match APP_VERSION {v_init}")

    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    if f"## [{v_init}]" not in changelog:
        raise SystemExit(f"[FAIL] CHANGELOG.md missing section '## [{v_init}]'")

    css_path = ROOT / "jobauto" / "studio.css"
    if not css_path.is_file() or css_path.stat().st_size < 5000:
        raise SystemExit("[FAIL] jobauto/studio.css missing or too small — rebuild Tailwind CSS")

    ui_html = (ROOT / "jobauto" / "studio_ui.html").read_text(encoding="utf-8")
    if "cdn.tailwindcss.com" in ui_html:
        raise SystemExit("[FAIL] studio_ui.html still references cdn.tailwindcss.com")

    node = shutil.which("node")
    if node:
        scripts = re.findall(r"<script(?![^>]*src=)[^>]*>(.*?)</script>", ui_html, re.S)
        if not scripts:
            raise SystemExit("[FAIL] No inline <script> blocks found in studio_ui.html")
        for idx, sc in enumerate(scripts):
            with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as tmp:
                tmp.write(sc)
                tmp_path = Path(tmp.name)
            try:
                res = subprocess.run([node, "--check", str(tmp_path)], capture_output=True, text=True)
                if res.returncode != 0:
                    raise SystemExit(f"[FAIL] Inline JS syntax error (block #{idx}):\n{res.stderr}")
            finally:
                tmp_path.unlink(missing_ok=True)
        print(f"[OK] JS syntax check passed ({len(scripts)} inline block(s))")
    else:
        print("[WARN] node not found; skipped JS syntax check")

    print(f"[OK] Release gate passed for v{v_init} (versions synced, CHANGELOG present, studio.css {css_path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
