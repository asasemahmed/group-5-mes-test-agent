# Live demo

A demo shows one run in a real browser window, slowed down. Before every action the agent's
thought appears at the bottom of the page and an orange box marks the element it is about to
use. At the end a card shows what the agent said, what the oracle found and the verdict.

The demo only draws on the page between the agent's observations. The model gets exactly the
same screenshots and page text as in the experiment (tested in `tests/harness/test_demo_runs.py`).

## Before the presentation

1. On the presentation laptop, do the setup from the README and put the key into `.env`.
2. Run the offline demo once (below). It checks that the browser window opens.
3. Run the live demo once. It checks the key and the internet connection (cost: about $0.002).

## Start

```bash
python -m src.dashboard
```

Open http://127.0.0.1:8000. Put the dashboard on the right half of the screen; the demo's
browser window opens on the left.

**Live demo** (needs internet, about 45 seconds, about $0.002). In "Single run":
- Scenario `SP-03`, approach `Agent with verification`.
- Tick "Defect on" and "Demo".
- Untick "Scripted replies".
- Press "Start run" and confirm the question about the cost.

**Offline demo** (no internet, free). The same, but leave "Scripted replies" ticked. For SP-03
this replays the real answers the model gave in a live run on 2026-12-04, step by step. Say
that it is a replay.

The same from a terminal:

```bash
python -m src.agent.runner --scenario SP-03 --approach agent_with_verification --defect on --demo
```

```bash
python -m src.agent.runner --scenario SP-03 --approach agent_with_verification --defect on --demo --fake-llm data/demo/SP-03.json
```

## What happens, and what to say

The bug that is switched on (DEF-03) takes 4 belts from stock when 2 are issued.

| On screen | What to say |
|---|---|
| The mini MES home page | Every run gets its own fresh database and its own mini MES. The agent only gets one sentence: "Issue 2 conveyor belts to maintenance repair line 3 and verify the updated stock balance." No page names, no selectors. |
| "The agent looks at the screenshot …" | One step is one model call: a screenshot, the page text and a numbered list of the elements it can use. |
| Orange box on "Issue spare part", then the work order, the part, the quantity | The agent finds its way by itself and fills in the form like a person. |
| "Issue part" | The form leaves the browser. The harness records that the issue was really sent. |
| Inventory page, green card "Agent says: PASS" | The agent read 6 in stock and called it correct, although 10 minus 2 is 8. This is the typical mistake of a model that judges its own result. |
| Red card: "The oracle checked the database: FAIL — stock is 6, expected 8" | The verdict does not come from the model. The oracle reads the database, the API and the page and checks the business rules. Acting and judging are separate. |

The dashboard shows the same steps live ("Now, step …") and keeps the screenshots, the steps
and the cost of the run.

## If something goes differently

- **The live model finds the bug itself** (it says FAIL): good as well. The model is not
  stable from run to run, which is why the oracle gives the verdict.
- **No verdict** ("the test was not carried out"): the model's answer was not valid JSON. This
  happened in 3 of 60 agent runs of the experiment. Start the offline demo.
- **No internet, or the key does not work:** start the offline demo.
- **Show the baseline as well:** the same with approach `Playwright baseline` and "Demo". The
  script is slowed down so it can be followed; it finds the bug with fixed selectors.
- **Show a clean run:** untick "Defect on". The stock becomes 8 and every judge says PASS.
