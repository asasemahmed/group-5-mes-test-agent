# Autonomous LLM-Based Computer-Use Agent for MES Testing

<p align="center">
  <strong>End-to-end testing of spare-parts and maintenance workflows in a Manufacturing Execution System, by an LLM agent that uses the web interface like a human tester</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.10%2B-blue?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.10 or newer" />
  <img src="https://img.shields.io/badge/Playwright-Browser_Automation-green?style=for-the-badge&logo=playwright&logoColor=white" alt="Playwright" />
  <img src="https://img.shields.io/badge/Runs_on-macOS_%7C_Windows_%7C_Linux-lightgrey?style=for-the-badge" alt="Runs on macOS, Windows and Linux" />
  <img src="https://img.shields.io/badge/Course-Case_Study:_Intelligent_Systems-red?style=for-the-badge" alt="Case Study: Intelligent Systems" />
</p>

<p align="center">
  <img src="docs/images/system-overview.png" alt="System overview: test steps, business rules and the mini MES go into the AI test agent, which acts and judges; outputs are a verdict, evidence and metrics." width="900" />
</p>

## Contents

1. [What this project is](#1-what-this-project-is)
2. [How it works](#2-how-it-works)
3. [Scenarios and defects](#3-scenarios-and-defects)
4. [The three approaches](#4-the-three-approaches)
5. [Results](#5-results)
6. [Setup](#6-setup)
7. [The four commands](#7-the-four-commands)
8. [Repository structure](#8-repository-structure)
9. [Limitations](#9-limitations)
10. [Academic context](#10-academic-context)

## 1. What this project is

A wrong stock balance or a missing low-stock warning in a Manufacturing Execution System (MES)
can leave a maintenance job without its spare part and stop a production line. Such systems are
usually tested with scripts that follow fixed selectors and fixed steps.

This project asks whether an LLM agent can do the same tests by reading the screen and using the
page like a person, and how it compares with a conventional scripted test. Everything runs
locally on a laptop:

- a **mini MES** (our own small web application) as the system under test, with three defects
  that can be switched on,
- an **agent** that gets a test instruction in plain language and works through the browser,
- an **oracle** that checks the real state in the database, the API and the rendered page,
  independently of what the agent says,
- a **benchmark** that runs a scripted baseline and two agent variants on the same cases and
  computes the metrics,
- a **live workspace** in the browser: watch the agent work, chat with it, change the numbers
  and the hidden bug, and compare what it says with what the oracle finds,
- a **test bench** page to start, watch and stop runs and benchmarks.

**Demo video** (1.5 minutes): the agent runs the longer test DEMO-01 live with the real model
and says PASS; the oracle reads the database and finds the bug (stock 6 instead of 8).

<a href="docs/videos/live-demo-DEMO-01-2026-12-07.webm"><img src="docs/images/demo-DEMO-01-poster.png" alt="Last frame of the demo video: the agent says PASS, the oracle finds stock 6 instead of 8 and gives the verdict FAIL, wrong balance." width="900" /></a>

## 2. How it works

One test run is one process with its own folder, its own database and its own mini MES on its
own port. A supervisor outside the process enforces the time limit and always leaves a record.

```
dashboard / commands
        |
        v
benchmark runner  ->  supervisor  ->  run_one worker
                                       1. fresh SQLite database
                                       2. own mini MES
                                       3. browser + evidence recorder
                                       4. tester acts (script or agent)
                                       5. was the test really carried out?
                                       6. the judge gives the verdict
                                       7. final-state facts for scoring
        |
        v
reports/<experiment>/  results.csv, summary.json, one folder per run
```

The agent works in a loop of one model call per step: it gets a screenshot, the page text and a
numbered list of usable elements, answers with one action (`click`, `type`, `select`, `press`,
`scroll`, `back`, `done`), and sees the outcome in the next step. Its prompt contains the
business rules in plain language but no part ids, page names or navigation hints.

Every run ends with one of four verdicts: `PASS`, `FAIL` (with a claim such as
`wrong_balance`), `AGENT_ERROR` (the test was not carried out) or `INCONCLUSIVE`.

More detail: [docs/architecture.md](docs/architecture.md).

## 3. Scenarios and defects

| Id | Scenario | Start state | Instruction to the tester | Correct behaviour | Defect that can be switched on |
|---|---|---|---|---|---|
| SP-01 | Insufficient stock | `BRG-6205` has 2 pieces | Attempt to issue 3 bearings to maintenance job `WO-2026-0891` and verify the resulting balance. | The issue is rejected; stock stays 2. | DEF-01: the over-issue is accepted and stock goes negative. |
| SP-02 | Low-stock warning | `SEN-015` has 3 pieces, reorder level 4 | Find sensor `SEN-015` in the inventory and verify whether the low-stock warning is visible. | The warning is visible. | DEF-02: the warning is not shown. |
| SP-03 | Stock balance update | `BELT-010` has 10 pieces | Issue 2 conveyor belts to maintenance repair line 3 and verify the updated balance. | The issue is accepted; stock is 8. | DEF-03: the stock is deducted twice (10 becomes 6). |

The catalog has six parts (`data/spare_parts_catalog.csv`). The agent's prompt was developed on
three other cases (`tests/agent_tests/dev_scenarios.yaml`); the three scenarios above were run
with the real model for the first time in the published experiment.

## 4. The three approaches

| Approach | Who acts | Step retries | Who judges |
|---|---|---|---|
| `playwright_baseline` | A conventional Playwright script | none | The script's assertions |
| `pure_agent` | The model | 0 | The model itself |
| `agent_with_verification` | The model | 3 | The oracle |

All three are scored against the same final-state facts read from the database, the API and
the page.

## 5. Results

The published experiment: 90 runs (3 approaches x 3 scenarios x clean and defect x 5 repeats)
with GLM-5.3 Flash through OpenRouter, run on 2026-12-02 in one go, without human intervention.

| Approach | Completed (TCR) | Defects detected (DDR) | Reports that were right (DRP) | False alarms (FPR) | Time, median | Cost per run |
|---|---|---|---|---|---|---|
| Playwright baseline | 100 % | 100 % | 100 % | 0 % | 0.27 s | none |
| Pure agent | 93.3 % | 80.0 % | 100 % | 0 % | 9.6 s | $0.0012 |
| Agent with verification | 96.7 % | 93.3 % | 100 % | 0 % | 10.2 s | $0.0014 |

- The scripted baseline found every defect and was roughly 40 times faster. On an interface
  that does not change, that is the expected result.
- Both agents handled every clean run correctly, raised no false alarm, and every defect they
  reported was real.
- The pure agent missed one defect: it read a stock of 6 after issuing 2 of 10 and called it
  correct. In the runs judged by the oracle no defect was missed.
- Three agent runs ended without a verdict. In two, the model's answer was cut off at its
  length limit before the JSON object (found later); in one, the answer was malformed.
- The whole experiment took 4 minutes and cost $0.08.
- With 15 defect runs per approach these numbers show a direction, not a statistically secured
  difference.

Full tables, the four runs that went wrong and the speed measurements:
[docs/results/experiment_01/](docs/results/experiment_01/README.md). How runs are scored:
[docs/evaluation_protocol.md](docs/evaluation_protocol.md).

## 6. Setup

Needs Python 3.10 or newer and git. No Docker, no database server, no Node.js.

The short way: clone the repository and run `./run.sh` in it (Windows: `.\run.bat`). The first time
it does the setup below by itself, then it starts everything. Step by step:

macOS and Linux:

```bash
git clone https://github.com/asasemahmed/group-5-mes-test-agent.git
cd group-5-mes-test-agent
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m playwright install chromium
```

Windows (PowerShell):

```powershell
git clone https://github.com/asasemahmed/group-5-mes-test-agent.git
cd group-5-mes-test-agent
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m playwright install chromium
```

Everything except live agent runs works without an API key. For live runs, copy `.env.example`
to `.env` and put an [OpenRouter](https://openrouter.ai) key into it:

```ini
OPENROUTER_API_KEY=...
```

The live workspace can use an [OpenCode Go](https://opencode.ai/docs/console/go/) subscription
instead: add `OPENCODE_API_KEY=...`. Single runs and the benchmark always use OpenRouter
([docs/run.md](docs/run.md), "The model provider of the workspace").

`.env` is ignored by git. Each key is sent only to its own provider and is never written to
records or logs. All other settings have defaults in `src/config.py`.

## 7. The four commands

To start everything at once (the live workspace and a mini MES; `--demo` adds the free offline
demo), without activating anything:

```bash
./run.sh          # Windows: .\run.bat
```

<img src="docs/images/workspace.png" alt="The live workspace after the test Double deduction: the agent's browser in the middle, its steps in the chat on the right, and below, Agent says FAIL and Oracle says FAIL, wrong balance." width="900" />

The picture shows a test with scripted answers, as the label in the top bar says. In the
workspace, "Run test" lets the agent test one case, the chat takes requests in plain
language, and "Edit" changes the stock, the reorder level, the quantity, the work order and the hidden
bug. How to show it in a presentation: [docs/demo.md](docs/demo.md).

Ctrl+C stops it all. Every command one by one: [docs/run.md](docs/run.md).

**1. Run the tests** (offline, free, about ten minutes):

```bash
python -m pytest
```

**2. Run one test** and look at its folder under `reports/adhoc/`:

```bash
# scripted baseline, no key needed
python -m src.agent.runner --scenario SP-03 --approach playwright_baseline --defect on

# the agent with the real model (needs the key, costs a fraction of a cent)
python -m src.agent.runner --scenario SP-03 --approach agent_with_verification --defect on --headed
```

To watch such a run, add `--demo` (or tick "Demo" at `/bench`): the dashboard's stage page
shows the agent's browser as video, with the agent's cursor, next to a log of its thoughts,
actions and the verdict.
`DEMO-01` is a longer workflow made for demos (about 12 steps): find the job, issue from the
job's page, then check the result in four places.

**3. Run a benchmark** of all 90 runs:

```bash
# offline with scripted model replies (free, about one minute)
python -m src.benchmark.runner --output-dir reports/experiments/offline --fake-llm tests/fixtures/fake_llm

# the published experiment with the real model (settings from data/scored_experiment.yaml)
python -m src.benchmark.runner --scored
```

A running benchmark is stopped with `--output-dir <folder> --stop`; the same start command
continues it later. A human intervention is recorded with
`--output-dir <folder> --note-intervention "what was done"`. Each experiment folder holds
`experiment.json` (manifest), `progress.json`, `results.csv` and `summary.json`.

**4. Open the dashboard**, with the live workspace at `/` and all of the above at `/bench`:

```bash
python -m src.dashboard          # http://127.0.0.1:8000, reachable from this computer only
```

To look at the system under test itself: `python -m src.mes --port 8080`, optionally with
`--defects DEF-03`. To measure the speed targets that need no model on your computer (free,
about a minute): `python -m src.harness.measure_speed`.

## 8. Repository structure

```text
run.sh, run.bat           start everything with one command
data/                     parts, work orders, defects, settings of the published experiment,
                          the ready cases of the workspace
docs/
  run.md                  every command to run the project, and the start command
  architecture.md         how the system is built
  evaluation_protocol.md  how the experiment is run and scored
  windows_final_check.md  the hand check on a Windows laptop
  demo.md                 how to show a live demo
  videos/                 recording of the live demo
  results/experiment_01/  results of the published experiment
  plans/                  design and implementation plan
  presentations/          slides of the four talks, the newest is 04 (demo, experiments, analysis)
resources/papers/         open-access copies of the cited papers
src/
  mes/                    mini MES (system under test)
  main.py                 the business rules as a small reference model
  start.py                one command for the dashboard, a mini MES and the demo
  harness/                one run: MES instance, evidence, records, supervisor
  llm/                    model client, scripted client, smoke test
  agent/                  observer, planner, actuator, loop, prompt, demo presenter
  baseline/               conventional Playwright scripts
  oracle/                 database, API and page inspectors, rules, verdict
  benchmark/              runner, scoring, metrics
  workspace/              the live session: chat, cases, numbers, budget, oracle after a test
  dashboard/              local web pages: live workspace, test bench, stage of a run
tests/                    offline tests for every part; tests/live needs the key
reports/                  run folders (local only, ignored by git)
```

## 9. Limitations

- The system under test is our own small application, not independent production software.
  The first plan was OpenMES on PostgreSQL in Docker; the team laptops could not run it, so
  the study moved to a local mini MES on SQLite. The report and the slides were updated for
  this on 2026-12-03.
- Three scenarios, three defects, one model, five repeats per cell. The numbers describe this
  setup and are too few for statistical claims.
- Development and scored scenarios are the same kinds of task on the same application. The
  result says how the agent does on unseen cases of known task types, not on unknown workflows.
- Run times of agent runs depend on the model provider at the time of the experiment.

## 10. Academic context

Case Study: Intelligent Systems, Technische Hochschule Deggendorf, Group 5: Asem Marwad and
Ibram Gergis. Supervisor: Prof. Dr. Hamidreza Heidari.

- Bibliography report: [docs/Bibliography_Report_Group5.pdf](docs/Bibliography_Report_Group5.pdf)
- Slides: [docs/presentations/](docs/presentations/README.md), with a map from every slide of the
  talks of 08.12.2026 and 22.12.2026 to the code and the results behind it
- Cited papers: [resources/papers/](resources/papers/README.md)
