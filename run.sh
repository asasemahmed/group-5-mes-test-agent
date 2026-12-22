#!/usr/bin/env bash
# Start the whole project with one command, from any folder (macOS and Linux):
#
#     ./run.sh               the live workspace and the mini MES, opened in the browser
#     ./run.sh --demo        the same, then the free offline demo
#
# Every option of src/start.py works here too. Ctrl+C stops everything.
# Nothing has to be prepared: the first time it creates .venv and installs the packages and
# Chromium (needs internet, takes a few minutes). On Windows: run.bat
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
python=.venv/bin/python

ready() { [ -x "$python" ] && "$python" -m src.setup_check; }

if ! ready; then
  if [ ! -x "$python" ]; then
    base=""
    for name in python3 python3.14 python3.13 python3.12 python3.11 python3.10 python; do
      if command -v "$name" >/dev/null && "$name" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
        base=$name
        break
      fi
    done
    if [ -z "$base" ]; then
      echo "Python 3.10 or newer is needed: https://www.python.org/downloads/" >&2
      exit 1
    fi
    echo "first start: creating .venv"
    "$base" -m venv .venv
  fi
  echo "installing the packages and Chromium (needs internet, a few minutes) ..."
  "$python" -m pip install --quiet --disable-pip-version-check -r requirements.txt
  "$python" -m playwright install chromium
fi

exec "$python" -m src.start "$@"
