# Run the project from a terminal

Every command here is run in the repository folder, with the virtual environment active:

```bash
cd group-5-mes-test-agent
source .venv/bin/activate          # Windows (PowerShell): .\.venv\Scripts\Activate.ps1
```

## Everything with one command

```bash
python -m src.start
```

This starts the dashboard with the **live workspace** (http://127.0.0.1:8000) and a mini MES to
look at (http://127.0.0.1:8080), and opens both in the browser, the workspace in front.
**Ctrl+C stops everything it started.** What to do in the workspace: [demo.md](demo.md). The
benchmark and the past runs are at http://127.0.0.1:8000/bench.

| Command | What it does |
|---|---|
| `python -m src.start` | Live workspace and mini MES |
| `python -m src.start --demo` | The same, then the free offline demo: a replay of the recorded DEMO-01 run (no internet, no key). The stage opens by itself. |
| `python -m src.start --live` | The same, then the demo with the real model. Needs internet and the key in `.env`; costs about $0.006. It asks before it starts anything. |
| `python -m src.start --defects DEF-03` | The mini MES on port 8080 with a defect switched on (DEF-01, DEF-02 or DEF-03; several with commas) |
| `python -m src.start --no-browser` | Opens no browser tabs; the addresses are printed |

If the dashboard is already running, the command uses it and starts only what is missing.
The script is `src/start.py`.

## The commands one by one

**The dashboard** (live workspace; at `/bench` start, watch and stop runs), then open http://127.0.0.1:8000:

```bash
python -m src.dashboard
```

**The mini MES on its own**, without an agent, then open http://127.0.0.1:8080:

```bash
python -m src.mes --port 8080
```

**The mini MES with the belt bug switched on** (issuing 2 belts takes 4 from stock):

```bash
python -m src.mes --port 8080 --defects DEF-03
```

**The demo, offline and free** (the dashboard must be running to watch it; the command prints
the link to the stage):

```bash
python -m src.agent.runner --scenario DEMO-01 --approach agent_with_verification --defect on --demo --fake-llm data/demo/DEMO-01.json
```

**The demo with the real model** (needs internet and the key; about $0.006):

```bash
python -m src.agent.runner --scenario DEMO-01 --approach agent_with_verification --defect on --demo
```

**The tests** (offline, free, about ten minutes):

```bash
python -m pytest
```

**Prices of the model** from the provider's public list (free, no key), and where the time of a
live session went (`<id>` is a folder in `reports/sessions/`):

```bash
python -m src.workspace.probe --info-only
python -m src.workspace.timing reports/sessions/<id>
```

More commands (one scored test, a benchmark of all 90 runs): [README, section 7](../README.md#7-the-four-commands).
How to show the demo in a presentation: [demo.md](demo.md).

## If a port is already in use

"address already in use" means something already runs on that port, usually a dashboard or mini
MES started earlier. Open its address, or stop it:

```bash
lsof -ti tcp:8000 | xargs kill     # macOS and Linux; use 8080 for the mini MES
```

```powershell
Stop-Process -Id (Get-NetTCPConnection -LocalPort 8000 -State Listen).OwningProcess   # Windows
```
