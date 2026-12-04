# Live demo

A demo shows one run live on the dashboard's stage page, slowed down so people can follow it:

- **Left, the browser the agent works in, as live video.** A yellow cursor marked "Agent" glides
  to the element the agent is about to use, a yellow frame marks it, the tag says what it
  does (`click`, `type "2"`, `select`), and the click shows as a ripple.
- **Right, the run log, like a chat.** The test instruction, then for every step the agent's
  thought and its action, how the page reacted, the agent's own verdict, the oracle's check of
  the database, and the verdict of the run with steps, time and cost.

The cursor and the frame are drawn only between the agent's observations. The model gets
exactly the same screenshots and page text as in the experiment, and a demo run gives the same
actions and verdict as a normal run (tested in `tests/harness/test_demo_runs.py`).

## Before the presentation

1. On the presentation laptop, do the setup from the README and put the key into `.env`.
2. Run the offline demo once (below). It checks that the stage shows the live picture.
3. Run the live demo once. It checks the key and the internet connection (cost: about $0.002).

## Start

```bash
python -m src.dashboard
```

Open http://127.0.0.1:8000 and make the browser full screen. In "Single run":

- Scenario `SP-03`, approach `Agent with verification`.
- Tick "Defect on" and "Demo".
- **Live** (needs internet, about 45 seconds, about $0.002): untick "Scripted replies", press
  "Start run" and confirm the question about the cost.
- **Offline** (no internet, free): leave "Scripted replies" ticked. For SP-03 this replays the
  real answers the model gave in a live run on 2026-12-04; the stage says "Replay of recorded
  answers".

The dashboard opens the stage by itself. A run started from a terminal can be watched there too;
the command prints the link:

```bash
python -m src.agent.runner --scenario SP-03 --approach agent_with_verification --defect on --demo
```

Add `--headed` to see the browser window as well, and
`--fake-llm data/demo/SP-03.json` for the offline replay.

## What happens, and what to say

The bug that is switched on (DEF-03) takes 4 belts from stock when 2 are issued.

| On the stage | What to say |
|---|---|
| The mini MES home page | Every run gets its own fresh database and its own mini MES. The agent only gets one sentence: "Issue 2 conveyor belts to maintenance repair line 3 and verify the updated stock balance." No page names, no selectors. |
| "Looking at the page, deciding step …" in the log | One step is one model call: a screenshot, the page text and a numbered list of the elements it can use. |
| The yellow cursor glides to "Issue spare part", then to the work order, the part, the quantity | The agent finds its way by itself and fills in the form like a person. |
| "Issue part" | The form leaves the browser. The harness records that the issue was really sent. |
| Inventory page, "Says PASS" in the log | The agent read 6 in stock and called it correct, although 10 minus 2 is 8. This is the typical mistake of a model that judges its own result. |
| Oracle: "BELT-010 stock is 6, expected 8", then the red card FAIL | The verdict does not come from the model. The oracle reads the database, the API and the page and checks the business rules. Acting and judging are separate. |

After the run, "Details" in the stage's top bar leads to the run page with every screenshot
the model was shown.

## If something goes differently

- **The live model finds the bug itself** (it says FAIL): good as well. The model is not
  stable from run to run, which is why the oracle gives the verdict.
- **No verdict** ("the test was not carried out"): the model's answer was not valid JSON. This
  happened in 3 of 60 agent runs of the experiment. Start the offline demo.
- **No internet, or the key does not work:** start the offline demo.
- **Show the baseline as well:** the same with approach `Playwright baseline` and "Demo". The
  script is slowed down so it can be followed; it finds the bug with fixed selectors.
- **Show a clean run:** untick "Defect on". The stock becomes 8 and every judge says PASS.
