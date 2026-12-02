"""Start the dashboard on this computer only.

Usage:  python -m src.dashboard              (http://127.0.0.1:8000)
        python -m src.dashboard --port 8050
"""

import argparse

import uvicorn

from src.dashboard.app import create_app


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.dashboard", description="Start the local dashboard.")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)
    print(f"dashboard: http://127.0.0.1:{args.port}", flush=True)
    uvicorn.run(create_app(), host="127.0.0.1", port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
