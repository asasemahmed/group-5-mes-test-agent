@echo off
rem Start the whole project with one command, from any folder (Windows):
rem
rem     .\run.bat              the live workspace and the mini MES, opened in the browser
rem     .\run.bat --demo       the same, then the free offline demo
rem
rem Every option of src\start.py works here too. Ctrl+C stops everything.
rem Nothing has to be prepared: the first time it creates .venv and installs the packages and
rem Chromium (needs internet, takes a few minutes). On macOS and Linux: run.sh
setlocal
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"

if not exist "%PY%" goto create
"%PY%" -m src.setup_check
if errorlevel 1 goto install
goto start

:create
set "BASE=python"
python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul
if not errorlevel 1 goto venv
set "BASE=py -3"
py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul
if not errorlevel 1 goto venv
echo Python 3.10 or newer is needed: https://www.python.org/downloads/
exit /b 1

:venv
echo first start: creating .venv
%BASE% -m venv .venv
if errorlevel 1 exit /b 1

:install
echo installing the packages and Chromium (needs internet, a few minutes) ...
"%PY%" -m pip install --quiet --disable-pip-version-check -r requirements.txt
if errorlevel 1 exit /b 1
"%PY%" -m playwright install chromium
if errorlevel 1 exit /b 1

:start
"%PY%" -m src.start %*
