"""Search folders for every API key in use, also the workspace's OpenCode key.

    python -m src.workspace.key_scan <path> [<path> ...]

Like src/harness/secret_scan.py, which knows the OpenRouter key only. The repository's own .env is
skipped. Only the paths of files that contain a key are printed, never the key.
Exit code: 0 nothing found (or no key set), 1 a key was found somewhere.
"""

import sys

from src.config import load_settings
from src.harness.secret_scan import scan
from src.workspace.provider import all_keys


def main(argv: list[str] | None = None) -> int:
    paths = sys.argv[1:] if argv is None else argv
    if not paths:
        print("usage: python -m src.workspace.key_scan <path> [<path> ...]", file=sys.stderr)
        return 2
    keys = all_keys(load_settings())
    hits = sorted({path for key in keys for path in scan(paths, key)})
    for path in hits:
        print(f"KEY FOUND: {path}")
    if not hits:
        print(f"{len(keys)} key(s) searched for in {', '.join(paths)}: not found (the repository's .env is skipped).")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
