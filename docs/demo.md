# Live demo

There are two ways to show the agent:

1. **The live workspace** (the start page): a session that stays open. Run a test, change the
   numbers, talk to the agent. This is the demo for a talk.
2. **The stage of one run**: a single run from start to end, slowed down, with a free replay
   that needs no internet. This is the fallback.

> **State on 21.12.2026:** the price check below has passed and live sessions are switched on
> (`LIVE_ENABLED` in `src/workspace/limits.py`). A first session with the real model answered three
> messages correctly, one of them in Arabic: 1.4 to 6 seconds per message, $0.0015 together.
> With DeepSeek V4.1 Flash on an OpenCode Go plan, tests were run as well: "Double deduction" was
> found (9 steps, 26 s), the same numbers without the bug got a PASS (9 steps, 26 s). One test did
> not finish: 13 pieces were to be issued with 10 in stock. The issue was refused as it should be,
> but the agent then went back and forth between "Inventory" and "Movements" until its 25 steps
> were used up. Since then the agent keeps notes of what it has read and is told when it returns to
> a page that has not changed. This is tested offline, not yet with the real model: try such a case
> once before you show it, or keep the quantity at or below the stock. The other ready cases were
> not tried yet with the real model.

## Before the presentation

1. On the presentation laptop, do the setup from the README and put the key into `.env`.
2. **Set a credit limit on the key** at https://openrouter.ai (Settings, Keys). It is the only hard
   cap on what can be spent. The "stops at" amount in the workspace is a guard of our program: it
   reserves the most each request can cost and sends nothing beyond the amount, but it rests on
   how the provider bills.
   On an OpenCode Go subscription ([run.md](run.md), "The model provider of the workspace") leave
   "Use balance" off instead: then the plan's limits are the cap.
3. Once per key and model: `python -m src.workspace.probe --ceiling` (paid, below $0.001; it asks
   first). It checks that the provider refuses a request above the allowed price, or that the
   plan covers a request, and shows how much of the plan is used.
4. Use a window of at least 1280 x 720, better 1440 x 900 or more, in full screen.
5. Go through the whole talk once, and start the offline replay once.

## The workspace

```bash
./run.sh          # Windows: .\run.bat
```

| On the screen | What it is |
|---|---|
| Large picture | The agent's own browser with the mini MES, as live video. The yellow cursor shows what it is about to use. |
| Line above the picture | The test: part, stock, quantity, what the rules expect, and whether a bug is hidden. |
| Dark band below | Who is at work now (model, browser, oracle or you), and after a test the two verdicts side by side: "Agent says" and "Oracle says". |
| Chat on the right | The agent's steps and answers, the oracle's findings, and the field to write to the agent. |
| Top bar | Speed, what was spent, "End session". |

### A talk of about five minutes

1. **"Run test" on "Double deduction".** One click starts everything. The agent issues 2 of 10
   belts. A hidden bug takes 4. Say: "The agent knows the rules and the numbers, but nobody told
   it about the bug. Will it notice?" At the end the band shows both verdicts. If they differ,
   that is the point of the project: the one who acts must not be the only one who judges.
2. **The same without the bug.** "Edit", case "Normal issue", "Run test". Both say PASS.
3. **A number from the audience.** "Edit", change the stock or the quantity. The line "Rules
   expect" changes at once, computed from the business rules. "Run test".
4. **Talk to it.** Type "Which parts are low on stock?". It opens the inventory and answers.
   Ask a second question about its answer.
5. **"End session".** The browser, the mini MES and the agent are gone.

While the agent works, a message is queued and "Stop" ends the turn. The browser stays where it
is and the session goes on.

### The ten ready cases

| Case | Hidden bug | What must happen |
|---|---|---|
| Normal issue | none | accepted, 8 of 10 belts left |
| Double deduction | DEF-03 | accepted, 8 left, but the bug leaves 6 |
| Over-issue is rejected | none | refused, 2 bearings stay |
| Over-issue is accepted | DEF-01 | refused, but the bug lets it through: stock -1 |
| Low-stock warning | none | the warning is visible |
| Missing low-stock warning | DEF-02 | the warning is visible, but the bug hides it |
| Closed work order | none | not offered in the form, 4 motors stay |
| Issue the whole stock | none | accepted, 0 left, warning |
| Invalid quantity | none | the form refuses 0 |
| Issue below the reorder level | DEF-02 | accepted, 2 left with a warning, but the bug hides it |

"Edit" changes every number of a case, the state of the work order and the bug. Then the case is
called "Custom" and the rules' expectation is computed again.

### If something goes differently

- **The agent finds the bug, or misses it:** both happen, and both are good for the talk. The
  oracle's verdict does not depend on it.
- **"No verdict":** the agent did not carry out the test, so the oracle does not judge it. Press
  "Run test again (fresh data)".
- **"The model could not be reached":** check the internet connection, or press "Play the
  recorded run (replay)".
- **"Stopped at $0.25":** raise the limit with the button in the band, or start a new session.
- **The page is empty or was closed:** open http://127.0.0.1:8000 again. The session goes on and the
  chat is still there.

## The stage of one run

The stage shows one run, slowed down so people can follow it:

- **Left, the browser the agent works in, as video.** A yellow cursor marked "Agent" glides
  to the element the agent is about to use, a yellow frame marks it, the tag says what it
  does (`click`, `type "2"`, `select`), and the click shows as a ripple.
- **Right, the run log, like a chat.** The test instruction, then for every step the agent's
  thought and its action, how the page reacted, the agent's own verdict, the oracle's check of
  the database, and the verdict of the run with steps, time and cost.

The cursor and the frame are drawn only between the agent's observations. The model gets
exactly the same screenshots and page text as in the experiment, and a demo run gives the same
actions and verdict as a normal run (tested in `tests/harness/test_demo_runs.py`).

### Start

Open http://127.0.0.1:8000/bench. In "Single run":

- Scenario **`DEMO-01`** (under "Demo (longer workflow)") for the full demo, about 1.5 minutes
  and 12 steps, or `SP-03` for a short one, about 45 seconds.
- Approach `Agent with verification`, with "Defect on" and "Demo" ticked.
- **Offline** (no internet, free): leave "Scripted replies" ticked. This replays the real
  answers the model gave in a live run (DEMO-01 on 2026-12-07, SP-03 on 2026-12-04). The stage
  says "Replay of a recorded run. Not a live model."
- **Live** (needs internet; about $0.006 for DEMO-01, $0.002 for SP-03): untick "Scripted
  replies", press "Start run" and confirm the question about the cost.

Shorter: `./run.sh --demo` starts everything, runs the offline demo and opens the
stage (`--live` for the real model); see [run.md](run.md). A run started from a terminal can be
watched there too; the command prints the link:

```bash
python -m src.agent.runner --scenario DEMO-01 --approach agent_with_verification --defect on --demo
```

Add `--headed` to see the browser window as well, and `--fake-llm data/demo/DEMO-01.json` for
the offline replay.

A recording of the live DEMO-01 run of 2026-12-07 is in the repository:
[videos/live-demo-DEMO-01-2026-12-07.webm](videos/live-demo-DEMO-01-2026-12-07.webm)
(1.5 minutes, 12 MB). It is the fallback if nothing else works.

### The longer test, DEMO-01

The agent gets this task (bug DEF-03 switched on: 4 belts leave the stock when 2 are issued):

> Act as the maintenance planner for repair line 3. Open the work orders, open the job for
> repair line 3 and check that it is open. Use the button on that job's page to issue 2 conveyor
> belts (BELT-010) to it. Then check the result in four places, in this order: the stock balance
> in the inventory, the entry in the movement log, the detail page of BELT-010, and the list of
> parts issued on the job's page. Report whether all four agree with the issue.

| On the stage | What to say |
|---|---|
| Work orders, then the job WO-2026-0903 | The agent finds the right job by itself from "repair line 3". |
| The job's "Issue spare part" button, the form | The work order is already chosen; the agent picks the part and types 2. |
| Inventory, movement log, part page, job page | It checks four places, like a careful planner would. |
| "Says PASS" in the log | In the recorded run the model read 6 in stock, called it "10 minus 2", and in its summary even claimed it saw 8. A model judging its own work is not reliable. |
| Oracle: "BELT-010 stock is 6, expected 8", red card FAIL | The oracle reads the database. The verdict is right although the model was wrong. |

What the longer test also shows, if asked: the agent keeps no notes between steps, only its
last actions. A first version of this task asked it to collect two facts on different pages
before acting; it went back and forth between the two pages until its 30 steps ran out. That
is a known weakness of agents without memory, and it is why the task is now one path. (The agent of
the live workspace does keep such notes since 21.12.2026.)

### The short test, SP-03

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

### If something goes differently on the stage

- **The live model finds the bug itself** (it says FAIL): good as well. The model is not
  stable from run to run, which is why the oracle gives the verdict.
- **No verdict**: the model's answer could not be read. In the experiment this happened in 2 of
  60 agent runs, both times because the answer was cut off at its length limit; DEMO-01 runs
  allow longer answers. Start the offline demo.
- **No internet, or the key does not work:** start the offline demo.
- **Show the baseline as well:** the same with approach `Playwright baseline` and "Demo". The
  script is slowed down so it can be followed; it finds the bug with fixed selectors.
- **Show a clean run:** untick "Defect on". The stock becomes 8 and every judge says PASS.
