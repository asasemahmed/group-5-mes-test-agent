# Architecture

This page describes the system as it is built. The full design with its reasons is in
[plans/local-mes-test-agent-design.md](plans/local-mes-test-agent-design.md).

## The central rule

**One test run = one worker process = one folder.** Every worker has a supervisor outside it.

```
dashboard (127.0.0.1:8000)          commands (python -m src....)
        |                                   |
        +---------------+-------------------+
                        v
              benchmark runner            lock, manifest, up to N supervised workers
                        |
                        v   supervisor (outside the worker): deadline, kill, record
   +--------------------------------------------------------------+
   | run_one worker                                               |
   |  1. build a fresh SQLite database from the data files        |
   |  2. start a mini MES for this run and check its identity     |
   |  3. start the browser at the MES home page, attach the       |
   |     evidence recorder                                        |
   |  4. the tester acts (baseline script or agent loop)          |
   |  5. execution evidence is checked                            |
   |  6. the judge of this approach gives the verdict; run.json   |
   |     is written                                               |
   |  7. final-state facts are collected; everything is stopped   |
   +--------------------------------------------------------------+
                        |
                        v
        reports/<experiment>/<run_id>/...   +   results.csv, summary.json
```

Because every run builds its own database and starts its own mini MES on its own port, all runs
start from the same state and parallel runs cannot influence each other. There is no reset step
that could fail.

## Parts

| Part | Folder | What it does |
|---|---|---|
| Mini MES | `src/mes/` | The system under test: a small web application (FastAPI, server-rendered pages, SQLite) with inventory, part pages, work orders, an issue form and a movement log. Three defects can be switched on at start. |
| Reference model | `src/main.py` | The business rules in a few lines of plain Python. The mini MES is tested against it. |
| Run harness | `src/harness/` | Starts and stops one run: MES instance, browser, evidence recorder, run record, supervisor, process clean-up, secret scan. |
| Model client | `src/llm/` | One HTTP client for OpenRouter with retries and a cost ledger per run; a scripted client for offline tests. |
| Agent | `src/agent/` | The observe, decide, act, check loop. |
| Baseline | `src/baseline/` | One conventional Playwright script per scenario with fixed selectors. |
| Oracle | `src/oracle/` | Reads the database, the API and the rendered page after the run and checks the business rules. Never uses the model, never writes. |
| Benchmark | `src/benchmark/` | Plans and runs an experiment, scores every run and computes the metrics. |
| Live workspace | `src/workspace/` | A session that stays open: chat with the agent, ready cases, changed numbers, the oracle after every test. |
| Dashboard | `src/dashboard/` | Local web pages: the live workspace, and the test bench to start, watch and stop runs and to read the results. |

## Mini MES

- Pages: home, inventory, part, work orders, work order, issue form, issue result, movements.
  The issue form can be reached in two ways (from a part and from a work order).
- Data: six spare parts (`data/spare_parts_catalog.csv`) and the work orders
  (`data/work_orders.json`).
- Read-only API under `/api/` for the oracle; `/health` reports the run id and the active
  defects, so a run never talks to another run's instance.
- Defects (`data/injected_defects.yaml`):

| Id | Scenario | What goes wrong |
|---|---|---|
| DEF-01 | SP-01 | An over-issue is accepted and the stock goes negative. |
| DEF-02 | SP-02 | The low-stock warning is not shown although stock is below the reorder level. |
| DEF-03 | SP-03 | One issue deducts the stock twice (10 becomes 6 instead of 8). |

## Agent loop

One model call per step. The model is `z-ai/glm-5.3-flash` through OpenRouter.

1. **Observe** (`observer.py`, `page_script.js`): a JPEG screenshot of fixed size, the visible
   page text and a short numbered list of the elements that can be used. No selectors, element
   ids or test ids are sent.
2. **Decide** (`planner.py`, `prompts.py`): the model gets the instruction, the precondition,
   the observation and its last 8 steps, and answers with one JSON object: a short thought and
   one action.
3. **Act** (`actuator.py`): `click`, `type`, `select`, `press`, `scroll`, `back` or `done`.
   Elements are addressed by their number. `done` carries a summary and the model's verdict; a
   `FAIL` must name one claim from a fixed list.
4. **Check** (`loop.py`): the loop waits for the page to settle and records whether the URL or
   the text changed. The outcome is part of the next request.

A failed step is retried up to `max_retries` times with a short fixed error message
(`self_correction.py`). If a step failed after the form had already left the browser, it is not
retried; the model is told that the form was submitted.

In a demo (`--demo`, never in a benchmark) `presenter.py` slows the run down and draws the
agent's cursor on the page: it glides to the target element, marks it and clicks with a ripple.
It removes its drawing before every observation and every action, so the model sees the same
page as in any other run. The worker also writes `live/frame.jpg` (Chromium's screencast) and
`live/events.jsonl` (thoughts, actions, verdict); the dashboard's stage page `/live/<run>`
plays them as video next to a log of the run ([demo.md](demo.md)).

The system prompt is generic: action format, claim list and the business rules in plain
language. It contains no part ids, page names or navigation hints. The only scenario-specific
input is the `precondition` and `instruction` of the scenario file. A test checks that the
requests to the model do not change when the private scenario data changes.

## Execution evidence and oracle

The evidence recorder (`harness/evidence.py`) watches the browser from outside and answers one
question: was the test actually carried out?

- Issue scenarios (SP-01, SP-03): exactly one `POST /issue` with the scenario's part, quantity
  and work order; for testers that judge from the screen, the part must have been seen
  afterwards.
- Inspection scenario (SP-02): no `POST /issue`, and the part was seen.

If the evidence is missing, the run is `AGENT_ERROR`, whatever any judge says.

The oracle checks the final state: no negative stock, stock equals initial stock minus accepted
issues, API equals database, the visible warning equals "stock below reorder level", one
movement per accepted request, the audit log matches what the browser sent, and the scenario's
expected values. Its verdict is `PASS`, `FAIL` with the failed checks, or `INCONCLUSIVE` if a
source cannot be read.

## Three approaches, one verdict flow

| Approach | Who acts | Step retries | Judge |
|---|---|---|---|
| `playwright_baseline` | Script | none | The script's assertions |
| `pure_agent` | Model | 0 | The model, in its `done` action |
| `agent_with_verification` | Model | 3 | The oracle |

1. The tester did not finish (error, step limit, deadline): `AGENT_ERROR`.
2. The required execution evidence is missing: `AGENT_ERROR`.
3. Otherwise the judge of the approach decides: `PASS`, `FAIL` with a claim, or (oracle only)
   `INCONCLUSIVE`.
4. The final-state facts are stored for every run of every approach. Scoring uses them to
   confirm or reject a claim, so all three approaches are scored against the same truth.

## Run folder

```
<run_id>/
  run.json          status, verdict, judge, claim, evidence, final-state facts, timing, usage
  spec.json         what the worker was asked to do
  worker.json       identity of the worker process, for clean-up
  worker.log        what the worker printed
  trace.jsonl       one line per attempt of the agent
  screenshots/      what the model was shown (agent runs)
  usage.jsonl       one line per model call: tokens and cost (never the key)
  mes/              the run's own database (mes.db) and server log (mes.log)
```

## Benchmark

- Plan: 3 approaches x 3 scenarios x 2 states (clean, defect on) x 5 repeats = 90 runs, in a
  shuffled order with a stored seed, up to 3 at once.
- A file lock allows one runner per experiment folder.
- `experiment.json` (manifest) is written once: settings, plan, content hashes of the inputs,
  prompt and observer hashes, git commit. Workers run from a frozen copy of the inputs in
  `snapshot/`.
- A stopped experiment can be continued; it is then no longer eligible for publication.
- The published experiment is started with `--scored`. It takes its settings only from
  `data/scored_experiment.yaml` and refuses any override. The rules for scoring, metrics and
  eligibility are in [evaluation_protocol.md](evaluation_protocol.md).

## Dashboard

`python -m src.dashboard` serves the live workspace at `127.0.0.1:8000` (next section) and, at
`/bench`, the test bench (start a single run or a benchmark), with the run page (latest
screenshot, steps, verdict; refreshed every second), the stage of a demo run and the experiment
page (progress, metrics table, runs). It reads only the files under `reports/` and uses the
same supervisor and runner as the commands. One job runs at a time: a session, a run or a
benchmark. The stage names what drove a run (live, replay, scripted answers or a script),
taken from the run's `spec.json`.
When the dashboard ends, it stops its job; if it is killed and cannot, the job notices that
its dashboard is gone and stops itself.
State-changing requests need the page's token and a matching `Host` and `Origin`.

## Live session

A benchmark run answers one question and ends. A **session** stays open: one mini MES, one
browser page and one agent over many turns. A turn is one chat message or one test case.

```
workspace page  --commands-->  dashboard  --commands.jsonl-->  session worker
     ^                             |                              |  mini MES (own database)
     |                             |                              |  browser page, live picture
     +--events and pictures--------+<-----events.jsonl------------+  agent loop, oracle, budget
```

- The page never talks to the worker directly. It posts a command (`message`, `case`, `apply`,
  `stop`, `retry`, `limit`, `speed`) to the dashboard, which appends it to `commands.jsonl`.
  The worker writes numbered events to `events.jsonl`; the page asks for the next ones and the
  dashboard answers as soon as there are any. A reload reads the same events from the start.
- **The agent is the one of the experiment:** the same loop, observer and actuator. Only the
  prompt is another one, because a conversation needs a user, a memory and the action `reply`.
  The business rules in it are copied word for word from the experiment's prompt.
- **A test case** gets a fresh database, mini MES and browser page with the chosen numbers and
  the chosen bug. What the rules expect is computed from the reference model (`src/main.py`),
  for any numbers. The agent is told the numbers, never the bug or the expected result.
- **After a test the oracle gives the verdict**, next to what the agent said. After a chat turn
  in which the agent used the browser it only checks the data against the general rules,
  because nobody defined an expected result for a free message.
- **Money.** Before every request the session reserves the most it can cost, and sends it only
  if that stays below the stop amount ($0.25, can be raised). This is a guard that rests on how
  the provider bills. The only hard cap is the credit limit on the key, set at the provider.
- **On an OpenCode Go plan** nothing is paid per request. The session counts what each request
  is worth towards the plan's limits, so the stop amount works the same way. If OpenCode ever
  charges the balance instead of the plan, the session sends nothing more.
- **Nothing is left behind.** The dashboard registers the worker, its mini MES and its browser
  and removes all of them, whether the session ends normally, crashes, hangs or is killed.

| File in `src/workspace/` | What it does |
|---|---|
| `session.py` | The worker: commands, turns, fresh worlds, the end of a session |
| `agent.py` | The chat prompt, the memory and the action `reply` |
| `provider.py` | Who runs the model: OpenRouter or an OpenCode Go plan; address, key, request fields, how the cost is read |
| `model.py` | One request at a time that "Stop" can interrupt, reservations and costs |
| `stage.py` | Shows an action before it happens: the target's place, the pause, the times |
| `setup.py` | The changeable numbers: checks them and writes them into the database |
| `cases.py`, `expect.py` | The ten ready cases (`data/workspace/cases.yaml`) and what the rules expect |
| `oracle.py` | The verdict of a test and the data check after a chat turn |
| `inbox.py`, `events.py` | Commands in, events out |
| `limits.py` | Every limit and model setting, and the switch `LIVE_ENABLED` |
| `probe.py` | Checks of the provider before it is relied on (paid ones ask first) |
| `key_scan.py` | Searches folders for every API key in use |
| `timing.py` | Where the time of a session went, per step |
| `compare.py` | Are two sets of run records the same? Used to prove that the experiment did not change |

A session's folder is `reports/sessions/<id>/`: `start.json`, `commands.jsonl`, `events.jsonl`,
`session.json`, `usage.jsonl`, and per turn `turns/t<nn>/` with `turn.json`, `trace.jsonl`, the
requests and the screenshots the model was shown.

The design with its reasons: [plans/live-agent-workspace-design.md](plans/live-agent-workspace-design.md).

## Security

- The API keys are read from `.env` (ignored by git). The OpenRouter key is sent only to
  `https://openrouter.ai`, the optional OpenCode key only to `https://opencode.ai`. Neither is
  ever written to records, logs or child output. `python -m src.workspace.key_scan reports docs`
  checks this.
- Both web applications bind to `127.0.0.1`.
- The data sent to the model provider is the instruction, the page text, the element list and
  screenshots of the mini MES, all of it synthetic, and in a live session the messages that the
  user types into the chat. A message that contains an API key is refused and not stored.
