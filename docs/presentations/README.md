# Presentations

| File | Talk |
|---|---|
| [01_Bibliography_Review_Slides.pptx](01_Bibliography_Review_Slides.pptx) | Bibliography review |
| [02_Methodology_Slides.pptx](02_Methodology_Slides.pptx) | Methodology, 24.11.2026 |
| [03_Modeling_Implementation_Slides.pptx](03_Modeling_Implementation_Slides.pptx) | Modeling, algorithms and implementation, 08.12.2026 (slide 10 plays the demo video) |
| [04_Demo_Experiments_Analysis_Slides.pptx](04_Demo_Experiments_Analysis_Slides.pptx) | Demo, experiments and analysis, 22.12.2026 (slide 3 holds a backup video of the live demo) |

## Where the slides of 22.12.2026 are in the code

For each slide of `04_Demo_Experiments_Analysis_Slides.pptx`. Line numbers are as of 21.12.2026.
The words to say and the steps of the live demo are in the speaker notes of the slides.

| Slide | In the code or the results |
|---|---|
| 2: The test you will see | the hidden bug: [src/mes/service.py, line 130](../../src/mes/service.py#L130); the test: [data/workspace/cases.yaml, line 12](../../data/workspace/cases.yaml#L12); the oracle's balance check: [src/oracle/rules.py, line 42](../../src/oracle/rules.py#L42) |
| 3: Live demo | the live workspace: [src/workspace/](../../src/workspace/) and [src/dashboard/workspace.py](../../src/dashboard/workspace.py); how to run it: [demo.md](../demo.md). The backup video shows the records of the live test of 21.12.2026 again, with their real timing. |
| 4: Three testers, 90 runs | the settings: [data/scored_experiment.yaml](../../data/scored_experiment.yaml); the script: [src/baseline/](../../src/baseline/); the agent: [src/agent/loop.py, line 40](../../src/agent/loop.py#L40); the oracle: [src/oracle/](../../src/oracle/); the three tests: [tests/agent_tests/test_scenarios.yaml](../../tests/agent_tests/test_scenarios.yaml) |
| 5: 14 of 15 bugs | one line per run: [results.csv](../results/experiment_01/results.csv); how a run is counted: [src/benchmark/scoring.py, line 63](../../src/benchmark/scoring.py#L63) |
| 6: Time and cost | [experiment_01/README.md, "Metrics"](../results/experiment_01/README.md#metrics); the times are medians of the finished runs |
| 7: What went wrong | [experiment_01/README.md, the four runs](../results/experiment_01/README.md#what-happened-in-the-four-runs-that-were-not-right) |
| 8: Why the agent needs a judge | run `SP-03-pure_agent-defect-r4` in the same table |
| 9: What we can say | [experiment_01/README.md, "Observations"](../results/experiment_01/README.md#observations). 14 against 12 of 15: Fisher's exact test, p = 0.60 |

## Where the slides of 08.12.2026 are in the code

For each slide of `03_Modeling_Implementation_Slides.pptx`: the files and lines behind what the
slide shows. Line numbers are as of 08.12.2026.

### Slide 1: Cover

No code. The project as a whole: [README](../../README.md).

### Slide 2: The MES as a model

| On the slide | In the code |
|---|---|
| The rules, written down in the MES | [src/mes/service.py, line 3](../../src/mes/service.py#L3): rules R1 to R5 at the top of the file |
| Issue: 10 in stock, issue 2, 8 left | [src/mes/service.py, line 100](../../src/mes/service.py#L100): `issue_part` |
| "Only issue what is in stock" | [src/mes/service.py, line 116](../../src/mes/service.py#L116): the stock check |
| "Low stock always shows a warning" | [src/mes/service.py, line 41](../../src/mes/service.py#L41): `is_low_stock` |
| "The agent reads these rules as sentences" | [src/agent/prompts.py, line 15](../../src/agent/prompts.py#L15): the rules in the agent's prompt |
| "The oracle checks them as code" | [src/oracle/rules.py, line 35](../../src/oracle/rules.py#L35): the first check, no negative stock |
| The rules as a small reference model | [src/main.py, line 32](../../src/main.py#L32): `Inventory` |

### Slide 3: The agent: look, think, act, check

| On the slide | In the code |
|---|---|
| The whole loop | [src/agent/loop.py, line 40](../../src/agent/loop.py#L40): `run_agent` |
| Look | [src/agent/loop.py, line 62](../../src/agent/loop.py#L62) calls [src/agent/observer.py, line 55](../../src/agent/observer.py#L55); the element list comes from [src/agent/page_script.js](../../src/agent/page_script.js) |
| Think | [src/agent/loop.py, line 69](../../src/agent/loop.py#L69) calls [src/agent/planner.py, line 82](../../src/agent/planner.py#L82) |
| Act | [src/agent/loop.py, line 102](../../src/agent/loop.py#L102) calls [src/agent/actuator.py, line 54](../../src/agent/actuator.py#L54) |
| "Repeat until the agent says done" | [src/agent/loop.py, line 87](../../src/agent/loop.py#L87) |
| "At most 20 steps" | [src/agent/loop.py, line 51](../../src/agent/loop.py#L51); the number is in [src/config.py, line 32](../../src/config.py#L32) |
| "The agent only sees what a person sees" | [src/agent/prompts.py, line 11](../../src/agent/prompts.py#L11): the prompt names no page and no part |

### Slide 4: Who decides PASS or FAIL

| On the slide | In the code |
|---|---|
| The three gates | [src/harness/run_one.py, line 246](../../src/harness/run_one.py#L246) |
| "Finished?", if not: agent error | [src/harness/run_one.py, line 248](../../src/harness/run_one.py#L248) |
| "Really done?" (the recorder) | [src/harness/run_one.py, line 251](../../src/harness/run_one.py#L251); the recorder is [src/harness/evidence.py, line 108](../../src/harness/evidence.py#L108) |
| "The judge": the oracle | [src/harness/run_one.py, line 254](../../src/harness/run_one.py#L254) |
| Database, API, page | [src/oracle/db_inspector.py](../../src/oracle/db_inspector.py), [src/oracle/api_inspector.py](../../src/oracle/api_inspector.py), [src/oracle/page_inspector.py, line 25](../../src/oracle/page_inspector.py#L25) |
| "The rules" | [src/oracle/rules.py, line 165](../../src/oracle/rules.py#L165): `run_checks` runs every check |
| "Stock is 6, expected 8" | [src/oracle/rules.py, line 42](../../src/oracle/rules.py#L42): the balance check |
| The verdict | [src/oracle/verdict.py, line 31](../../src/oracle/verdict.py#L31) |

### Slide 5: One test run, fully isolated

| On the slide | In the code |
|---|---|
| One test run | [src/harness/run_one.py, line 182](../../src/harness/run_one.py#L182): `run` |
| Fresh database | [src/mes/seed.py, line 17](../../src/mes/seed.py#L17): `build_database` |
| Own mini MES | [src/harness/mes_instance.py, line 31](../../src/harness/mes_instance.py#L31) |
| Browser with the recorder | [src/harness/evidence.py, line 114](../../src/harness/evidence.py#L114): `attach` |
| Tester: the agent | [src/harness/run_one.py, line 146](../../src/harness/run_one.py#L146) |
| Tester: a script | [src/harness/run_one.py, line 80](../../src/harness/run_one.py#L80) |
| Supervisor | [src/harness/supervisor.py, line 38](../../src/harness/supervisor.py#L38); stopping all processes of a run: [src/harness/proctree.py, line 21](../../src/harness/proctree.py#L21) |
| Dashboard | [src/dashboard/app.py](../../src/dashboard/app.py) |

### Slide 6: Small data, every answer known

| On the slide | In the code |
|---|---|
| 6 spare parts | [data/spare_parts_catalog.csv](../../data/spare_parts_catalog.csv) |
| 2 work orders | [data/work_orders.json](../../data/work_orders.json) |
| 3 planted bugs | [data/injected_defects.yaml](../../data/injected_defects.yaml); where they act in the MES, for example DEF-03, the stock deducted twice: [src/mes/service.py, line 130](../../src/mes/service.py#L130) |
| 6 test scenarios | [tests/agent_tests/dev_scenarios.yaml](../../tests/agent_tests/dev_scenarios.yaml) (3 to build the agent) and [tests/agent_tests/test_scenarios.yaml](../../tests/agent_tests/test_scenarios.yaml) (3 for the test) |
| Public and hidden part | [tests/agent_tests/test_scenarios.yaml, line 27](../../tests/agent_tests/test_scenarios.yaml#L27): SP-03, `instruction` is public, `expected` is hidden |

### Slide 7: The plan: 90 test runs

| On the slide | In the code |
|---|---|
| 3 × 3 × 2 × 5 = 90 | [data/scored_experiment.yaml](../../data/scored_experiment.yaml): all settings of the experiment |
| Building the plan | [src/benchmark/runner.py, line 97](../../src/benchmark/runner.py#L97): `build_plan` |
| The four measures | [src/benchmark/metrics_calculator.py, line 21](../../src/benchmark/metrics_calculator.py#L21): runs finished, bugs found, reports right, false alarms |
| Found, missed, false alarm | [src/benchmark/scoring.py, line 13](../../src/benchmark/scoring.py#L13) |
| "The agent was frozen" | [src/benchmark/manifest.py, line 29](../../src/benchmark/manifest.py#L29): tag `agent-v1` |

The targets on the slide (> 90 %, > 95 %, < 5 %) come from our methodology, not from the code.

### Slide 8: First result

| On the slide | In the code |
|---|---|
| The results | [docs/results/experiment_01/README.md, line 26](../results/experiment_01/README.md#L26) |
| Every single run | [docs/results/experiment_01/results.csv](../results/experiment_01/results.csv) |
| The totals | [docs/results/experiment_01/summary.json](../results/experiment_01/summary.json) |
| "It read 6 belts and called it correct" | [docs/results/experiment_01/README.md, line 51](../results/experiment_01/README.md#L51) |

### Slide 9: Problems we hit, and what we did

| On the slide | In the code |
|---|---|
| OpenMES too heavy: our own mini MES | the folder [src/mes/](../../src/mes/) |
| Some AI answers were cut off | the limit of 600 tokens: [src/llm/client.py, line 107](../../src/llm/client.py#L107); demo runs allow 1,500: [src/agent/runner.py, line 27](../../src/agent/runner.py#L27) |
| The agent has no long memory | [src/agent/prompts.py, line 46](../../src/agent/prompts.py#L46): `HISTORY_STEPS = 8` |
| Runs could disturb each other | [src/harness/mes_instance.py, line 31](../../src/harness/mes_instance.py#L31) and [src/harness/proctree.py, line 21](../../src/harness/proctree.py#L21) |

### Slide 10: Demo: the agent at work

| On the slide | In the code |
|---|---|
| The video | [docs/videos/live-demo-DEMO-01-2026-12-07.webm](../videos/live-demo-DEMO-01-2026-12-07.webm) |
| The task DEMO-01 | [data/demo/scenarios.yaml, line 6](../../data/demo/scenarios.yaml#L6) |
| The yellow cursor | [src/agent/presenter.py, line 166](../../src/agent/presenter.py#L166): `Presenter` |
| The stage (video and run log) | [src/dashboard/app.py, line 156](../../src/dashboard/app.py#L156); the page itself: [src/dashboard/static/live.js](../../src/dashboard/static/live.js) |
| The free replay | [data/demo/DEMO-01.json](../../data/demo/DEMO-01.json): the model's recorded answers |
| Starting it | [src/start.py](../../src/start.py): `python -m src.start --demo` ([run.md](../run.md)) |

### Slide 11: Where we stand

No code. The tests that run on every push: [.github/workflows/benchmark.yml](../../.github/workflows/benchmark.yml).

### The four files to open if someone asks

1. [src/agent/loop.py](../../src/agent/loop.py): the agent
2. [src/oracle/rules.py](../../src/oracle/rules.py): the judge
3. [src/mes/service.py](../../src/mes/service.py): the rules and the bugs
4. [tests/agent_tests/test_scenarios.yaml](../../tests/agent_tests/test_scenarios.yaml): the scenarios
