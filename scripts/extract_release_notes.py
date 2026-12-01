"""Extract the latest version section from CHANGELOG.md into GitHub Release notes."""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def extract_notes(version: str) -> str:
    clean_v = version.strip().lstrip("vV")
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    m = re.search(rf"^## \[{re.escape(clean_v)}\][^\n]*\n(.*?)(?=^## \[|\Z)", changelog, re.M | re.S)
    body = m.group(1).strip() if m else ""
    header = (
        "Standalone Windows 10/11 Desktop App (no Python installation required). "
        "Download **JobAutoStudio-Windows-x64.zip**, extract, and double-click **JobAutoStudio.exe**.\n\n"
        "Verify integrity with **SHA256SUMS.txt** (auto-verified by the built-in 1-click updater)."
    )
    return f"{header}\n\n{body}\n" if body else f"{header}\n"


def main() -> None:
    ver = sys.argv[1] if len(sys.argv) > 1 else ""
    out_path = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("release_notes.md")
    if not ver:
        init_txt = (ROOT / "jobauto" / "__init__.py").read_text(encoding="utf-8")
        m = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', init_txt, re.M)
        ver = m.group(1) if m else "0.0.0"
    out_path.write_text(extract_notes(ver), encoding="utf-8")
    print(f"[OK] Wrote release notes for v{ver.lstrip('vV')} to {out_path}")


if __name__ == "__main__":
    main()
