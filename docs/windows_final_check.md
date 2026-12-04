# Final check on Windows (plan step 8.3)

This check is done once by hand on the Windows laptop. It takes about 20 minutes and costs
less than one cent. What CI already covers on Windows is listed at the end; this list is what
only a real laptop can show.

Use PowerShell. Tick each step and write the result at the bottom.

## 1. Fresh clone and setup

```powershell
git clone https://github.com/asasemahmed/group-5-mes-test-agent.git
cd group-5-mes-test-agent
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m playwright install chromium
```

- [ ] All six commands end without an error.

## 2. Offline tests

```powershell
python -m pytest
```

- [ ] The last line says `passed` and no test failed. (A few minutes.)

## 3. Speed on this laptop

```powershell
python -m src.harness.measure_speed
```

- [ ] The last line says `all three targets met`. Copy the four printed lines into the result.

## 4. One live development run

Copy `.env.example` to `.env` and put the OpenRouter key into it. Never send the key by chat
or mail and never commit it.

```powershell
python -m src.agent.runner --set dev --scenario DEV-02 --approach agent_with_verification --defect on --headed
```

- [ ] A browser window opens and the agent works in the mini MES by itself.
- [ ] The command prints a verdict and the cost (a fraction of a cent).

## 5. The dashboard

```powershell
python -m src.dashboard
```

Open http://127.0.0.1:8000 in the browser.

- [ ] **Single run:** keep "Scripted replies (offline, no cost)" ticked and press "Start run".
      The run page shows screenshots and steps and ends with a verdict.
- [ ] **Benchmark and stop:** choose "Offline, scripted replies", set "Repeats" to 5 and press
      "Start benchmark". After a few seconds press "Stop benchmark". The page shows `stopped`
      and the button "Continue this experiment".
- [ ] **Continue:** press "Continue this experiment". It runs to the end (`complete`).

## 6. Nothing is left running

Start one more offline benchmark from the dashboard (Repeats 5). While it runs:

- [ ] **Ctrl+C:** press Ctrl+C in the PowerShell window of the dashboard. The dashboard ends.
- [ ] Run the command below. It must list no line with `src.benchmark`, `src.harness` or
      `src.mes`.

```powershell
Get-CimInstance Win32_Process -Filter "Name like 'python%'" | Select-Object ProcessId, CommandLine
```

- [ ] **Hard kill:** start the dashboard and an offline benchmark again. End the dashboard in
      the Task Manager ("End task" on its `python.exe`). Wait 10 seconds and run the command
      above again: again nothing of the benchmark is left.
- [ ] **Benchmark in the terminal:** run the line below, press Ctrl+C after about 10 seconds.
      It prints `stopped: ...`, and the process list is clean again.

```powershell
python -m src.benchmark.runner --output-dir reports/experiments/stop-check --fake-llm tests/fixtures/fake_llm
```

## Result

| | |
|---|---|
| Date | |
| Laptop (model, RAM, Windows version) | |
| Commit (`git rev-parse --short HEAD`) | |
| Steps that failed, with the error text | |
| Output of step 3 | |

## What CI already checks on Windows

On every push, on a Windows machine of GitHub: the full offline test suite, once directly and
once inside a virtual environment set up as above; stopping a benchmark with Ctrl+Break; a
benchmark that stops itself when its dashboard is killed; and the speed targets that need no
model. CI cannot do a live run, show a real browser window, or press keys in a real terminal.
