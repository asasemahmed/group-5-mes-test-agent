"""Search folders for the API key (design sections 6.2 and 10).

Usage:  python -m src.harness.secret_scan <path> [<path> ...]

The key is read from the environment or .env. The repository's own .env is the one
and only place where the key may be, so it is the only file skipped. Only the paths
of files that contain the key are printed, never the key itself.
Exit code: 0 nothing found (or no key set), 1 the key was found somewhere.
"""

import sys
from pathlib import Path

from src.config import ENV_FILE, load_settings

SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache"}


def scan(paths: list[Path | str], secret: str, allowed_file: Path | None = ENV_FILE) -> list[Path]:
    """Files under `paths` that contain `secret`, except `allowed_file`."""
    if not secret:
        raise ValueError("nothing to search for")
    needle = secret.encode()
    allowed = Path(allowed_file).resolve() if allowed_file else None
    hits = []
    for root in map(Path, paths):
        files = [root] if root.is_file() else (p for p in root.rglob("*") if p.is_file())
        for path in files:
            if SKIP_DIRS.intersection(path.parts) or (allowed and path.resolve() == allowed):
                continue
            try:
                if needle in path.read_bytes():
                    hits.append(path)
            except OSError:
                continue
    return sorted(set(hits))


def main(argv: list[str] | None = None) -> int:
    paths = sys.argv[1:] if argv is None else argv
    if not paths:
        print("usage: python -m src.harness.secret_scan <path> [<path> ...]", file=sys.stderr)
        return 2
    key = load_settings().openrouter_api_key
    if not key:
        print("No API key is set, so there is nothing to search for.")
        return 0
    hits = scan(paths, key)
    for path in hits:
        print(f"KEY FOUND: {path}")
    if not hits:
        print(f"The key was not found in {', '.join(paths)} (the repository's .env is skipped).")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
