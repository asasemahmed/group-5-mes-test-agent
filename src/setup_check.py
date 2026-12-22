"""Is everything installed that the project needs? Used by run.sh and run.bat before the start.

    python -m src.setup_check       exit code 0: yes; 1: no (the scripts then install it)
"""

import re
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

REQUIREMENTS = Path(__file__).resolve().parents[1] / "requirements.txt"


def missing_packages(requirements: Path = REQUIREMENTS) -> list[str]:
    """The lines of requirements.txt that are not installed in exactly this version."""
    missing = []
    for name, wanted in re.findall(r"^([\w-]+)==(\S+)", requirements.read_text(encoding="utf-8"), re.MULTILINE):
        try:
            if version(name) != wanted:
                missing.append(f"{name}=={wanted}")
        except PackageNotFoundError:
            missing.append(f"{name}=={wanted}")
    return missing


def chromium_installed() -> bool:
    from playwright.sync_api import sync_playwright   # only here: it may not be installed yet

    with sync_playwright() as playwright:
        return Path(playwright.chromium.executable_path).exists()


def main() -> int:
    if missing := missing_packages():
        print(f"not installed yet: {', '.join(missing)}")
        return 1
    if not chromium_installed():
        print("not installed yet: Chromium for Playwright")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
