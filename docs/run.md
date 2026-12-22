# Run the project from a terminal

## The short way: one command

In the repository folder, macOS and Linux:

```bash
./run.sh
```

Windows (PowerShell):

```powershell
.\run.bat
```

It starts the live workspace and the mini MES, opens both in the browser and prints which model
the workspace will use. **Ctrl+C stops everything.** No virtual environment has to be active, and
with its full path the command works from any folder. The first time on a computer it creates
`.venv` and installs the packages and Chromium (internet needed, a few minutes). Only the key has
to be put into `.env` by hand. The options of the next section work here too, for example
`./run.sh --demo`.

Every other command on this page is run in the repository folder, with the virtual environment
active:

```bash
cd group-5-mes-test-agent
source .venv/bin/activate          # Windows (PowerShell): .\.venv\Scripts\Activate.ps1
```

## The same without the script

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
The program is `src/start.py`; `run.sh` and `run.bat` check the installation
(`src/setup_check.py`) and call it.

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

## The model provider of the workspace

The live workspace can run the model on OpenRouter (paid per request) or on an OpenCode Go
subscription. The dashboard looks at `.env` anew for every session, so it need not be restarted.

| In `.env` | The workspace uses |
|---|---|
| `OPENROUTER_API_KEY` only | OpenRouter |
| `OPENCODE_API_KEY` as well | OpenCode Go, with the same model (`glm-5.3-flash`) |
| `OPENCODE_API_KEY` and `OPENCODE_MODEL=deepseek-v4.1-flash` | OpenCode Go with DeepSeek V4.1 Flash |
| both keys and `WORKSPACE_PROVIDER=openrouter` | OpenRouter |

1. Create the key in the [OpenCode Console](https://opencode.ai/docs/console/api/) (account menu,
   API keys) and put it into `.env` as `OPENCODE_API_KEY=...`.
2. On the Go subscription page of the Console, leave "Use balance" off. Then requests stop at the
   plan's limits and are not paid from the balance.
3. Check it with one request: `python -m src.workspace.probe --ceiling`. It must end with
   "PASSED: the plan covers the request".

On a plan the top bar says "Plan usage" instead of "Spent": what the session counts towards the
limits. OpenCode describes Go as made for OpenCode and other coding agents with similar requests;
whether this testing agent is welcome there is a question for OpenCode and the owner of the
account.

DeepSeek V4.1 Flash works only if "Global" is allowed under Regions in the Console (Settings,
Privacy). On workdays from 01:00 to 04:00 and 06:00 to 10:00 UTC it counts double. For any other
model of the plan set `OPENCODE_MODEL`, `OPENCODE_PRICE_INPUT_PER_MTOK` and
`OPENCODE_PRICE_OUTPUT_PER_MTOK`; it must accept pictures and answer in JSON. The published results
were made with GLM-5.3 Flash, so say it if a demo uses another model.

`python -m src.start --live`, single runs and the benchmark always use OpenRouter, like the
published results.

## If a port is already in use

"address already in use" means something already runs on that port, usually a dashboard or mini
MES started earlier. Open its address, or stop it:

```bash
lsof -ti tcp:8000 | xargs kill     # macOS and Linux; use 8080 for the mini MES
```

```powershell
Stop-Process -Id (Get-NetTCPConnection -LocalPort 8000 -State Listen).OwningProcess   # Windows
```
