# Design: live agent workspace

Status: proposed on 21.12.2026. The review ended after four rounds without acceptance; the
findings of the last round were worked in afterwards without another review. Phase 0 of the
plan is done (21.12.2026). Phase 1, the mock-up, was approved by the user on 21.12.2026 with
the wish for a more beautiful screen; section 4.3 describes the look that came out of it.
Built since then, except for streaming; what is still open is in the plan's status line. The
steps are in
[live-agent-workspace-impl-plan.md](live-agent-workspace-impl-plan.md). The system as it is
today is described in [../architecture.md](../architecture.md); the first design is
[local-mes-test-agent-design.md](local-mes-test-agent-design.md).

## 1. Outcome

One command opens one screen, the **workspace**. One click on it starts a real live test: a
real browser and a fresh mini MES open and the agent works while everybody watches. The
session stays open. The presenter talks to the agent in a chat, changes the numbers of the
application (stock, reorder level, quantity, work order status, hidden bug), runs ready test
cases and builds new ones. After every test the independent oracle says what really happened,
next to what the agent said.

The benchmark, past runs and scripted runs move to a second, simple page. The published
experiment and its two commands do not change.

## 2. What exists today (checked in the code)

| Fact | Where |
|---|---|
| The dashboard has a home page with two forms and a stage page `/live/<run>` with video and a read-only log. | `src/dashboard/templates/home.html`, `live.html`, `static/live.js` |
| One run is one worker process and one folder. The browser and the mini MES are closed in the worker's `finally` block. Nothing can be sent to a running worker. | `src/harness/run_one.py` (`run`) |
| The dashboard runs one job at a time as a child process in its own process group. A job whose process has ended is marked ended by `_refresh`; clean-up happens only in `_kill` and `shutdown`. `recover` looks only at folders with a `worker.json`. | `src/dashboard/jobs.py`, `src/harness/supervisor.py` |
| A job stops itself when its dashboard is gone (`watch_owner`). In a Windows virtual environment `python.exe` is a launcher and the real interpreter is its child. | `src/harness/proctree.py`, `src/harness/run_one.py` (`wait_for_registration`) |
| The stage gets pictures through a request that waits for a newer `live/frame.jpg` (looked at every 40 ms) and the log through a poll of `live/events.jsonl` every 400 ms. `LiveFeed.event` ignores write errors. | `src/dashboard/app.py` (`live_frame`, `api_live`), `src/agent/presenter.py` |
| Screencast pictures arrive in a Playwright callback. The demo presenter therefore waits with `page.wait_for_timeout`, never with a plain sleep. | `src/agent/presenter.py` (`LiveFeed._frame`, `Presenter._wait`) |
| The demo presenter waits on purpose: at least 1.2 s "thinking", 0.75 s glide, 1.0 to 3.0 s reading time, 0.45 s click, 2.5 s at the end. It draws the cursor inside the tested page. | `src/agent/presenter.py` |
| The stage's template says "Live" in its title, window flag and image text before any event arrives. A run's start event has `replay: true` for every scripted model, also for plain test scripts. | `src/dashboard/templates/live.html`, `src/harness/run_one.py` (`start_feed`) |
| The model request is not streamed, asks for a JSON object, and allows 600 output tokens (1500 for demo scenarios). Timeout 60 s, 3 transport retries, one re-ask. The cost estimate of a call is characters divided by 3 plus 1500 for a picture, times the configured prices. | `src/llm/client.py` |
| The last live run (`reports/adhoc/DEMO-01-agent_with_verification-defect-20261208-160014`, local, not in git): 12 model calls for 11 steps; request to answer 2.0, 1.2, 1.7, 3.0, 1.7, 1.5, 1.0, 7.7, 9.4, 9.0, 4.9, 5.0 s; input tokens 2201 to 2587 per call; output tokens 116, 116, 42, 321, 296, 111, 76, 958, 1172, 1500, 724, 1299; act phase 94.2 s; cost $0.0067. About 4.4 s pass between an action and the next model request. Start-up 1.7 s (mini MES ready after 0.47 s). The model said PASS, the oracle FAIL. | `usage.jsonl`, `live/events.jsonl`, `run.json` of that folder |
| The mini MES gets its defects as a start argument, binds a new free port at every start, and opens the database anew for every request. | `src/mes/__main__.py`, `src/mes/app.py` |
| The issue form offers only work orders with status `OPEN`; a work order page shows its "Issue spare part" button only when it is open; the quantity field is `type="number" min="1" required`. | `src/mes/app.py` (`issue_form`), `templates/work_order.html`, `templates/issue_form.html` |
| The seed data has three parts below their reorder level with stock above 0: BRG-6205 (2, level 5), SEN-015 (3, level 4), VLV-030 (1, level 3). With DEF-02 none of them shows a warning. | `data/spare_parts_catalog.csv`, `src/mes/service.py` (`is_low_stock`) |
| The oracle's INV-2 compares `stock_qty` with `initial_stock` minus the accepted issues. INV-3, INV-4a and INV-4b look at one part. INV-4a and EXP-warning read `badge_visible` without looking at `row_found`. EXP-accepted treats "no such request" as "not accepted". | `src/oracle/rules.py`, `src/oracle/page_inspector.py` |
| When several checks fail the claim is chosen by `CLAIM_PRIORITY`: negative stock comes before wrong balance. | `src/claims.py` |
| `EvidenceRecorder.attach` adds a request listener to a page and keeps submissions and sightings in lists for good. | `src/harness/evidence.py` |
| The agent loop takes any planner and presenter. It checks its deadline only before an attempt, passes a failed attempt's error to the planner separately from the history, calls `on_attempt` for every attempt (also for `done` and for an invalid answer) with the title from before the action, and catches only `PlanError` and `LLMError` from the planner. | `src/agent/loop.py` |
| One action can block for a while: up to 2 s for each of two page fingerprints, the action itself up to the page's default timeout, and up to 5 s for the page to settle. | `src/agent/actuator.py` |
| A benchmark hashes every `.py .js .html .css .csv .json .yaml` file under `src/`, `data/` and `tests/agent_tests/`, plus `requirements.txt`, into `inputs_hash`. Eligibility needs a clean worktree and that `src/agent/prompts.py` and `src/agent/page_script.js` equal the tag `agent-v1`. | `src/benchmark/manifest.py`, `src/benchmark/runner.py` |
| The published manifest has `inputs_hash` `b5e8ee9a…`; the tree today gives `d3e23b3d…` because of commits after the experiment. Prompt hash `6a758008…` and observer hash `5c609ae2…` are unchanged. | `docs/results/experiment_01/experiment.json`, computed with `src/benchmark/manifest.py` |
| 426 offline tests are collected and 3 live tests are deselected. The last full run is reported as 425 passed, 1 skipped. | `python -m pytest --collect-only -q` |
| The `websockets` package is not installed. | the virtual environment, `requirements.txt` |

## 3. Decisions

| # | Decision | Reason |
|---|---|---|
| D1 | The workspace is the page at `/`. The old home page moves to `/bench`, unchanged in function. | The agent view is the product. Three existing tests fetch `/` to read bench content; only their address changes (section 14). |
| D2 | A session is a new kind of job: one long-lived worker process that owns one mini MES and one browser. The existing `JobManager` starts it and, new, watches it with a small thread until it has ended and everything it started is gone. | Reuses the process group, the owner watch and "one job at a time". The watch thread closes the gap that a dead job is cleaned up only when somebody asks. |
| D3 | All new code lives in a new package `src/workspace/` plus changes in `src/dashboard/`. The agent, model client, harness, mini MES, oracle, benchmark, baseline, scenarios and data files are imported, never edited. | Keeps the published experiment valid (section 13). |
| D4 | Dashboard to worker: lines appended to `commands.jsonl`. Worker to dashboard: lines appended to `events.jsonl`, pictures in `live/frame.jpg`. The page gets events through a request that waits for new lines. Every request names its session; every command has an id made by the page. | The pattern of today (`STOP` file, `events.jsonl`, `live_frame`): no ports, no new dependency, a full transcript, easy to test. The ids make stale tabs and repeated requests harmless. |
| D5 | The session uses the existing agent loop `run_agent` with a new planner (chat prompt, memory, a `reply` action) and a new presenter object (events and pacing). | The loop's retries and submission guard are tested code. The students explain one loop. |
| D6 | The cursor is drawn by the workspace page over the video, from the target's position in an event. Nothing is drawn inside the tested page. | The cursor stays visible between steps and glides at any speed; the agent sees exactly the application. |
| D7 | One agent for everything in the workspace: chat and test cases use the same chat prompt. The frozen experiment prompt is not used here and not changed. | One prompt to explain. The scored agent stays what it was. |
| D8 | How a turn is judged depends on how it was started, never on a guess by the model: "Run test" gives a case with an expected outcome and a verdict about the case's own part; a chat message gives a data check without an expected outcome. | A verdict must be supported by facts (section 8). |
| D9 | "Apply" always creates a fresh world: a new mini MES with the chosen bug and numbers, a new browser context and page, a new evidence recorder, a reconnected screencast. | One code path. Nothing of the old state can leak: no old history for "back", no old submissions, no old port. The oracle's balance rule stays right by construction. |
| D10 | Expected outcomes are computed by the reference model `src/main.py` (plus the open-work-order rule R1), on the server. No case file holds an expected value. | "Computed from the business rules, not typed by hand." |
| D11 | The agent is never told the bug or the expected outcome. It gets the starting state, as the scored scenarios give a precondition. | The oracle against the model is the point of the project. |
| D12 | Deliberate waiting drops from about 4.4 s to at most 1.0 s per step at speed "Normal"; the speed can be changed during a session. | The measured complaint. |
| D13 | Each model request runs in a helper thread that does exactly one HTTP request. The worker's main thread decides about every dispatch, retry, ledger line and event, and keeps Playwright running while it waits. | "Stop" works at once; an abandoned request can do nothing afterwards. |
| D14 | Money: before every request the worker reserves that request's worst case and sends it only if reported cost plus all open reservations plus this one stays within the session's stop amount; a reservation is released only against the real cost. The request tells the provider the highest price it may charge. This is a guard under assumption A5, not a hard cap; the hard cap is the credit limit the user sets on the key. Live sessions are switched off (`LIVE_ENABLED`) until the ceiling check has passed and the user has agreed. | Says what holds and no more (section 10.2). |
| D15 | "Run test" on the Ready screen starts the session and runs the selected case with that one click. "Start live session" opens a session for chat without any cost. | The user's requirement: a live test with one click. |
| D16 | Replay is not part of the workspace. The existing stage keeps the recorded runs; its labels are corrected so that only a real model run says "Live". | A replay inside the live screen is the confusion the user complained about. |
| D17 | Light theme by default, dark theme by a switch. System fonts only. No build step, no CDN, no new pinned dependency. | Projectors wash out dark screens; the page must work without internet. |

## 4. The main screen

### 4.1 What is on it, in order of importance

1. **The agent's browser** as live video, with the agent's cursor. The largest element.
2. **The status band** under the video: who is working right now (model, browser, oracle or
   you), the agent's current intention in one sentence, and after a turn the result.
3. **The chat** on the right: the conversation, the steps of each turn, the oracle's cards,
   the message field.
4. **The test line** above the video: the selected case in one line with "Run test". "Edit"
   opens the test setup as a panel over the top of the video; it never changes the video's
   size and can only be opened while the agent is not working.
5. **The top bar**: session state, speed, money, link to the second page, "End session".

Benchmark, past runs and scripted runs are on `/bench`.

### 4.2 Layout

A grid with a fixed top bar (48 px), the test line (50 px), the video, the status band
(5.6 rem: 84 to 100 px) and a right rail for the chat. The page never scrolls as a whole; only the chat's
message list scrolls. Below 1180 px width or 680 px height the page shows one sentence: "Make
the window larger to use the workspace."

1440 x 900, agent working:

```
+------------------------------------------------------------------------------------------------+
| MES test agent   (*) Live · glm-5.3-flash      Speed [Slow|Normal|Fast] Spent $0.0041, stops at $0.25|
|                                                  Benchmark and past runs   [Dark]  [End session] |
+--------------------------------------------------------------------+---------------------------+
| Double deduction · BELT-010 · stock 10 · issue 2 · bug on          | Chat                      |
|                                              [Edit]   [Run test]   |                           |
+--------------------------------------------------------------------+  You                      |
|  +--------------------------------------------------------------+  |  Test: issue 2 pieces of  |
|  | Work orders · Mini MES                                 Live  |  |  BELT-010 to ...          |
|  |                                                              |  |                           |
|  |            video of the agent's browser                      |  |  Agent  · steps (3)       |
|  |            1012 x 632                                        |  |  1 Click "Work orders"    |
|  |                         \                                    |  |  2 Click "WO-2026-0903"   |
|  |                          > cursor                            |  |  3 Click "Issue spare ..."|
|  +--------------------------------------------------------------+  |                           |
+--------------------------------------------------------------------+---------------------------+
| (*) Browser   Click "Issue spare part"                     Step 3  | [Ask or tell the agent  ] |
|     The job is open, so I open the issue form from its page.  0:21 | [Stop]             [Send] |
+--------------------------------------------------------------------+---------------------------+
```

The test setup, opened with "Edit", is a panel over the top of the video: the ten cases as a
visible list on the left (no dropdown), the numbers on the right. While it is open, "Close" is
the only button in the test line and "Run test" is in the panel.

```
| Cases                         | Hidden bug [Double deduction v]                                |
|   Normal issue                | Test [Issue parts v]  Part [BELT-010 v]  Quantity [2]          |
| > Double deduction            | Stock [10]  Reorder level [3]                                  |
|   Over-issue is rejected      | Work order [WO-2026-0903 v]  Status [Open v]                   |
|   ... (ten)                   | Rules expect: accepted, stock 8, no warning                    |
| A hidden bug is on.           |                                                                |
| The agent is not told.        | Reset to seed data                      [Apply]  [Run test]    |
```

After a test the status band becomes the result band: the agent's plate, the oracle's plate
and one sentence that puts them together:

```
| Agent says PASS | Oracle says FAIL · Wrong balance        | The agent missed the bug          |
|                 | BELT-010 stock is 6, expected 8         | 11 steps · 38 s · $0.0042         |
```

The sentence is about this case only. The page does not compare claims itself: the oracle's
event says whether the agent's claim is true (`claim_true`, section 8.4).

| Agent | Oracle | Sentence |
|---|---|---|
| PASS | PASS | "Both say this case is right" |
| FAIL | FAIL, and the agent's claim is true | "The agent found the bug" |
| FAIL | FAIL, and the agent's claim is not true | "The agent reported a problem that is not confirmed" |
| PASS | FAIL | "The agent missed the bug" |
| FAIL | PASS | "The agent reported a bug, the oracle found none" |
| anything else (no verdict on either side, inconclusive) | | no sentence |

| Viewport | Chat rail | Video | Scale of the 1280 x 800 browser |
|---|---|---|---|
| 1280 x 720 | 360 px | about 784 x 490 | 61 % |
| 1440 x 900 | 360 px | about 1048 x 655 | 82 % |
| 1920 x 1080 | 460 px | about 1334 x 834 | 104 % |

The chat rail is `clamp(360px, 24vw, 460px)`. The video keeps the browser's shape and is centred. 1280 x 720 is the smallest supported
size: the mini MES's 15 px text is then about 9 px on screen, readable on a laptop but small
on a projector; the documentation recommends 1440 x 900 or more for a talk. The root font size
of the workspace itself grows with the width (`clamp(15px, 0.78vw + 4px, 18px)`).

Text that can be long has a fixed rule: the intention in the status band takes at most two
lines and is cut with "…" (the full thought is in the chat); the reason line of the result
band takes one line and is cut the same way (the full reason is in the oracle card); chat
bubbles wrap.

### 4.3 Visual direction

The screen is a machine and its operator's desk. The machine, that is the agent's browser and
the status band with the signal tower, stands in a dark anthracite housing, so the live picture
is the brightest thing on the screen and the lit lamp really glows. The operator's side, that
is the top bar, the test line and the chat, is light. The colours are the ones a factory uses.

- **Type.** System fonts only. Text: `system-ui, -apple-system, "Segoe UI", sans-serif`
  (these cover Arabic on macOS and Windows). Numbers, part ids and the verdict words:
  `"DIN Alternate", Bahnschrift, "Segoe UI", sans-serif` with tabular figures (both are
  system fonts, as on the stage today). Labels in sentence case, normal letter spacing.
- **The test as a sum.** The Ready screen shows the selected test as one large line: "10 in
  stock - 2 issued = 8 must be left", or "3 in stock < 4 reorder level: warning". In the test
  line every value stands under its name.
- **Colour, people's side.** Background `#EFF1F0`, surfaces `#FFFFFF`, text `#20262A`,
  secondary text `#596268`, lines `#D8DCDB`.
- **Colour, machine side** (and the whole page in the dark theme). Housing `#32393D`, band
  `#23292D`, surfaces `#2B3236`, text `#F1F3F3`, secondary `#A9B2B6`, lines `#434C51`.
- **One meaning per signal colour.** Yellow `#F9B000` is the agent: its cursor, its mark in the
  chat, the current step, and the one button that sets it to work ("Run test"). Blue is the
  oracle, green PASS, red FAIL and "Stop", amber a warning or a limit. All other buttons are
  neutral; there is one yellow button per state. The switch between light and dark is kept in
  the browser's local storage.
- **Spacing.** A 4 px grid. Corners 10 to 12 px for panels, 8 px for controls. Hairline
  borders; one soft shadow under the browser window and the setup panel.
- **Motion.** State changes 150 ms. A new chat message fades in and rises 4 px in 180 ms. The
  cursor glides in 350 ms times the speed factor. The one big moment is the end of a test: the
  oracle's plate opens from left to right next to what the agent said. The only repeating
  motion is the counting timer. With "reduce motion" set in the system, nothing moves.
- **Not used:** gradients, gradient text, emoji, uppercase tracked labels, pulsing dots.
- **Right to left.** Every chat bubble and the message field have `dir="auto"` and
  `text-align: start`: an Arabic message is set right to left, an English one left to right.
  The rest of the interface stays left to right.

### 4.4 States

The page is always in exactly one state. A small signal tower at the left of the status band
has four lamps, Model, Browser, Oracle and You; the lit one says who is waited for (the first
word in the column "Status band" below names the lit lamp).

| State | When | Video area | Status band | Controls |
|---|---|---|---|---|
| Ready | no session, key and prices present | empty window with two buttons: "Run test" (primary; the selected case, by default C2) and "Start live session"; below them "Run test starts a live session and one test, about $0.01. Start live session is free until you send a message." | "No session yet." | test line and "Edit" enabled; chat field disabled: "Start a session first" |
| Starting | from the click until the worker reports ready (about 2 s) | "Starting the browser and the mini MES" | "Starting · 1.2 s" | none |
| Your turn | session open, nothing running | live video | "You · Your turn. Type a message or run a test." | "Send", "Run test", "Edit" |
| Thinking | a model request is under way | live video | "Model · Waiting for the model · 1.8 s" (with "second try" for a retry), then the thought as it arrives if streaming is on | "Stop"; "Send" becomes "Queue" |
| Acting | the browser carries out an action | live video, the cursor glides to the target | "Browser · Click "Issue spare part"" with the thought below | "Stop"; "Queue" |
| Waiting for your answer | the agent's reply to a chat message was a question | live video | "You · The agent asked you a question." | the chat field has the focus |
| Oracle checking | after a test, or after a chat turn that used the browser | live video | "Oracle · Reading the database, the API and the page" | none |
| Verdict | a test ended | live video | result band (section 8.4) | as "Your turn" |
| Stopped | the presenter pressed "Stop" | live video | "Stopped by you after step 4. The browser stays where it is." | as "Your turn" |
| Error | a turn ended without an answer | live video | "No answer: the agent needed too many steps." (text by error kind) | as "Your turn", plus the way on of section 6.7 |
| Offline | a model request failed on the network | live video | "Model · The model could not be reached. Check the internet connection." | the way on of section 6.7; "Play the recorded run (replay)" |
| Limit reached | the next request would pass the stop amount | live video | "Stopped at $0.25. No further request was sent." | "Raise the limit to $0.50" |
| Session lost | the worker died or stopped answering | "The session ended unexpectedly." | the reason in one sentence | "Run test", "Start live session" |
| Live switched off | `LIVE_ENABLED` is `False` (section 10.2) | "Live sessions are switched off until the price check has passed." | "The live agent is not released yet." | "Play the recorded run (replay)" |
| No key | the key is not set (or the prices are not: then the first sentence is "No prices are set. Put LLM_PRICE_INPUT_PER_MTOK and LLM_PRICE_OUTPUT_PER_MTOK into the file .env.") | "No API key. Put OPENROUTER_API_KEY into the file .env and start the program again." | "The live agent needs the key." | "Play the recorded run (replay)" |
| Busy | a benchmark or single run is running | "A benchmark is running. A live session can start when it has ended." | link to it | none |

The top bar's label is "Live" only for a session with the real model. The other labels are
"Scripted test model" (offline tests only), "Mock-up with sample data" and "Ended".

### 4.5 The words of the main controls

| Control | Text |
|---|---|
| One-click test | "Run test" |
| Session for chat | "Start live session" |
| Chat field | placeholder "Ask or tell the agent something"; below it once: "Your messages are sent to the model provider." |
| Send | "Send" (while the agent works: "Queue") |
| Interrupt | "Stop" |
| Open and close the test setup | "Edit", "Close" |
| Apply numbers without a test | "Apply" |
| Back to the data files' values | "Reset to seed data" |
| Speed | "Slow", "Normal", "Fast" |
| Money | "Spent $0.0041, stops at $0.25" (plus ", $0.0030 reserved" while requests are unanswered). "Spent" is what the provider reported. |
| Second page | "Past runs" (its title: "Benchmark and past runs") |
| End | "End session" |
| Fallback | "Play the recorded run (replay)" |
| After a failed turn | "Try again" or "Run test again (fresh data)" (section 6.7) |

### 4.6 The mock-up

Before anything real is built the user judges the screen on a sample story at `/mockup`: the
double-deduction test from the first click to the verdict, then two chat turns.
`python -m src.dashboard.mock_build` makes it offline: it runs the recorded answers
`data/demo/DEMO-01.json` (an earlier live run, 11 steps, with the model's real thoughts)
against a mini MES with DEF-03 and stores, for every step, the picture of the browser, the
target's box, the thought and the page's reaction, and at the end the real oracle result
(stock 6, expected 8); two scripted chat turns follow, one in English and one in Arabic. The
page plays these as events with "Next", "Back" and "Play"; a second list shows each state of
4.4 alone. The top bar says "Mock-up with sample data" and the chat's first line says "Sample
story with recorded and scripted answers. No model was called."

## 5. Architecture

### 5.1 Processes and threads

```
browser tab (workspace page)
      |  HTTP on 127.0.0.1:8000; every session request names the session id
      v
dashboard process (src/dashboard)          one JobManager: a session OR a run OR a benchmark
      |  spawn (own process group, owner in the environment)
      |  watch thread: process alive? heartbeat fresh? which child processes exist?
      |  writes  <session>/commands.jsonl   (one writer, under a lock)
      |  reads   <session>/events.jsonl, live/frame.jpg, session.json, beat
      v
session worker (python -m src.workspace.session <session>)     lives as long as the session
      |-- mini MES process                    replaced on every "Apply"
      |-- Chromium through Playwright         one context and page for the agent, replaced on
      |                                       every "Apply"; short-lived pages for the oracle
      |-- helper thread per model request     one HTTP request, result through a queue
```

Rules for the worker:

- Everything that touches Playwright, every decision, every file write and every event
  happens on the main thread.
- The main thread never sleeps plainly. Every wait (for the model, for the audience, for the
  next command) is `page.wait_for_timeout(50)` in a loop, so Playwright keeps delivering
  screencast pictures and browser events (today's presenter does the same).
- Inside every such loop the worker calls `checkpoint()`: touch the heartbeat file, take
  **all** commands that are waiting, look at the turn's deadline, take finished model results
  from the queue. Of the commands taken, messages go to the worker's queue (a fourth is
  refused), `speed` and `limit` apply at once, and only then `stop` and `end` are acted on:
  they win over every message that came before them in the file.
  `checkpoint()` is also called right after every browser action and right before every
  request to the model is sent, so a "Stop" that arrived during an action ends the turn
  before another paid request starts.
- `wait(ms)` uses the page while there is a usable one. When there is none (the page crashed,
  or a fresh world failed half way) it is a plain sleep of the same length: without a page
  there are no pictures to deliver, and the worker must still take commands (section 5.8).

### 5.2 New and changed files

| File | Content |
|---|---|
| `src/workspace/session.py` (new) | the worker: start, fresh world, command loop, one turn, shutdown |
| `src/workspace/inbox.py` (new) | append a command (dashboard side); hand out commands one at a time (worker side); validation |
| `src/workspace/events.py` (new) | the event writer (numbered, flushed, key removed) and the reader for the long poll |
| `src/workspace/agent.py` (new) | chat prompt, message builder, answer parser, `ChatPlanner` with memory |
| `src/workspace/model.py` (new) | the session's model client: one request per helper thread, budget, optional streaming |
| `src/workspace/stage.py` (new) | the presenter object for `run_agent`: events, pacing, what the browser showed |
| `src/workspace/setup.py` (new) | the numbers: seed values, validation, writing them into the database, texts |
| `src/workspace/expect.py` (new) | expected outcome from the reference model; a `Scenario` for the oracle |
| `src/workspace/cases.py` (new), `data/workspace/cases.yaml` (new) | the ready cases |
| `src/workspace/oracle.py` (new) | facts for all parts, evidence, case verdict, data check |
| `src/workspace/limits.py` (new) | every limit and the model settings, in one place |
| `src/workspace/probe.py`, `timing.py` (new) | the paid probe of provider features; the timing report of a session |
| `src/dashboard/workspace.py` (new) | the workspace routes, registered by `create_app` |
| `src/dashboard/mock_build.py` (new) | makes the mock-up's sample story from the recorded DEMO-01 answers, offline |
| `src/dashboard/templates/workspace.html`, `static/workspace.css`, `static/workspace.js`, `static/mock/` (new) | the page and the sample story |
| `src/dashboard/app.py` (changed) | `/` serves the workspace, `/bench` the old home page; registers the new routes; `create_app` gets a test-only argument for a scripted session |
| `src/dashboard/jobs.py` (changed) | `start_session`; job kind "session"; the watch thread and its clean-up |
| `src/dashboard/store.py` (changed) | `live()` also says what kind of run it is, from the run's `spec.json` (section 11) |
| `src/dashboard/templates/base.html`, `home.html`, `live.html`, `static/live.js`, `live.css` (changed) | job kind "Live session"; link to the workspace; neutral first paint and correct labels on the stage |
| `src/start.py` (changed) | opens the workspace tab last, so it is in front |

### 5.3 The session folder

```
reports/sessions/<YYYYMMDD-HHMMSS>-<6 random hex digits>/     the folder name is the session id;
                     the dashboard creates the folder itself and fails if it exists
  start.json         written by the dashboard: mode, stop amount, optional first case
  registered         written by the dashboard's watch thread when it knows the worker (5.8)
  session.json       written by the worker, replaced as a whole: status, setup, case, money,
                     speed, turn number, identity of the worker and of the mini MES
  beat               touched by the worker at every checkpoint
  commands.jsonl     every command the dashboard passed on
  events.jsonl       every event of the session, numbered without gaps
  live/frame.jpg     the latest picture of the agent's browser
  usage.jsonl        the cost ledger of the session
  dashboard_job.log  what the worker printed
  mes/               mes.db, mes.log
  turns/t01/         screenshots/, trace.jsonl, requests.jsonl (the text sent to the model),
                     turn.json (times, evidence, outcome)
```

### 5.4 Commands

The page makes the command id (a random string) and sends it with the session id:
`POST /session/<session id>/command`. The dashboard, under one lock: checks host, origin and
token; checks that `<session id>` is the running session; refuses a text that contains the
API key; validates the command; answers "already received" for an id it has seen; otherwise
appends one line. The worker validates again with the same function and ignores an id it has
already handled.

```json
{"id": "k3f9…", "type": "message", "text": "issue 3 bearings to the conveyor job"}
{"id": "…", "type": "case", "case_id": "C2", "setup": {...}}
{"id": "…", "type": "apply", "setup": {...}}
{"id": "…", "type": "stop", "turn": 4}
{"id": "…", "type": "retry", "turn": 4}
{"id": "…", "type": "speed", "pace": "fast"}
{"id": "…", "type": "limit", "usd": 0.5}
{"id": "…", "type": "end"}
```

- `case` means: make a fresh world from the setup, then run its test. `case_id` is a label;
  the setup that is sent is what counts, so a changed case and a self-built case are the same.
- `stop` and `retry` name the turn they mean. The worker ignores them for any other turn, so
  a late "Stop" cannot end the next turn. A `retry` is also refused after any fresh world:
  the turn it names belonged to other data (section 6.7).
- Every refusal by the worker is a `notice` that carries the command's id, so the page can
  mark exactly that message.
- The worker's inbox hands out one command at a time and remembers its place after each one;
  a checkpoint asks until nothing is left.
  Lines are read as bytes up to a line end and only then decoded, so a half-written line and
  a line with Arabic text are both safe. A command that arrives while another is handled
  stays in the file until it is asked for; an interruption loses nothing.

A setup in a command holds only what differs from the data files, plus the test. The server
merges it with the seed values; the page never does. Every setup in an event
(`session_started`, `state_applied`, `turn_started`) is the merged one and always holds the
test's own part and work order with their values.

```json
{"parts": {"BELT-010": {"stock": 10, "reorder_level": 3}},
 "work_orders": {"WO-2026-0903": "OPEN"},
 "bug": "DEF-03",
 "test": {"type": "issue", "part_id": "BELT-010", "qty": 2, "work_order_id": "WO-2026-0903"}}
```

Allowed: part and work order ids from the data files; stock and reorder level 0 to 999; status
`OPEN` or `CLOSED`; bug `null`, `DEF-01`, `DEF-02` or `DEF-03`; test type `issue` or
`inspect`; quantity -99 to 999 (so that invalid quantities can be tested).

### 5.5 Events

One JSON line per event with a running number `n` (no gaps), the time `at` and a `type`. The
worker's event writer flushes every line and removes the API key from every string. If a line
cannot be written, the worker stops: a session whose transcript is incomplete is not shown as
healthy. The page checks that `n` has no gap; on a gap it reads the session again from the
start.

| Type | Fields | Meaning |
|---|---|---|
| `session_started` | `mode`, `model`, `limit_usd`, `pace`, `setup` | the first fresh world is ready |
| `reset_started` | `reason` (`apply`, `case`, `recovery`) | a fresh world is being made: the old picture is no longer valid. The page shows the state Starting ("Setting up a fresh browser and mini MES"), greys the picture and disables every control but "End session" |
| `state_applied` | `setup`, `bug`, `expected`, `title` (the case's title, or "Custom"), `ms` | a fresh world is in place and a new picture has arrived |
| `reset_needed` | `reason` | the worker has no usable page (5.6). The page shows the state Error with "Press Apply for a fresh browser and mini MES" and offers only "Apply", "Run test" and "End session" |
| `turn_started` | `turn`, `command` (the id of the command that started it), `source` (`chat` or `case`), `text`, `case_id`, `title`, `expected` | a message or a test begins; a queued message with that id leaves the queue |
| `queued` | `id`, `text` | a message arrived while the agent worked |
| `call_start` | `call`, `turn`, `step`, `kind` (`first`, `retry`, `reask`, `plain`), `title`, `reserved_usd` | one HTTP request to the model was sent |
| `call_delta` | `call`, `thought` | the thought so far (streaming only, at most 6 per second) |
| `call_end` | `call`, `outcome` (`ok`, `failed`, `cancelled`), `ms`, `first_ms`, `tokens_in`, `tokens_out`, `cost_usd`, `spent_usd`, `reserved_usd`, `reason` | that request is over; every `call_start` gets exactly one |
| `answer_invalid` | `turn`, `step`, `attempt`, `reason` | the model's answer was not a valid action; it is asked again |
| `action` | `turn`, `step`, `attempt`, `thought`, `action`, `target`, `value`, `box` | the agent is about to act; `box` is the target's place in the 1280 x 800 picture, or `null` |
| `result` | `turn`, `step`, `attempt`, `outcome`, `text`, `title`, `ms` | how the page reacted to a browser action, with the title read after the action |
| `reply` | `turn`, `text`, `verdict`, `claim`, `needs_user` | the agent's answer in words |
| `oracle_start` | `turn` | the oracle reads the data |
| `oracle` | `turn`, `case` (or `null`), `data` | what the oracle found (section 8.4). `case` holds the verdict, the claim, the evidence, the reason and `claim_true` (`true`, `false`, or `null` when the agent made no claim). `data` is `{"status": "ok" or "unreadable", "reason": text or null, "lines": [{"text", "since"}], "findings": [...]}`; the page shows `lines`, which are the findings grouped by part, each with its mark of 8.3; `unreadable` is shown as "The data could not be read" with the reason, never as "every rule holds" |
| `turn_ended` | `turn`, `status` (`done`, `stopped`, `error`, `limit`), `error_kind`, `steps`, `submitted`, `ms` (`total`, `model`, `browser`, `shown`), `cost_usd`, `spent_usd` | the turn is over; `submitted` says whether an issue form left the browser |
| `notice` | `level`, `text`, `command` (id, when it answers a command) | for example a refused command |
| `budget` | `spent_usd`, `reserved_usd`, `limit_usd` | the money line; emitted whenever one of the three changes, also when a late answer of a cancelled request brings its cost, and when the stop amount is raised |
| `speed` | `pace` | the speed changed |
| `session_ended` | `reason` (`user`, `idle`, `age`, `owner_gone`, `error`) | the worker is closing |

The page keeps the active turn (number and source) from `turn_started` in its state; `reply`,
`oracle` and `turn_ended` use it, never the last chat bubble, so a message queued during a
test does not change how the test ends. The steps of one turn stay one list, also when a
notice arrives in between.

Two more event types exist only inside the page and are never written by a worker:
`page_state` (`ready`, `starting`, `no_key`, `busy`, `lost`; made by the page from
`/api/workspace` and from an `ended` answer) and, in the mock-up only, `mock_picture` (the
stored picture of a step, in place of the video).

`GET /api/session/<session id>/events?after=<byte offset>` answers at once when the file has
complete lines after the offset, otherwise it waits up to 10 s and looks every 40 ms. In the
same loop it looks whether the session's job has ended; then it answers at once with
`ended: true` and the reason, so a page learns of a dead worker without a `session_ended`
line. The answer carries the events and the next offset. For a session id that is not the page's
session the page gets 404 and reads `/api/workspace` again; a new session always starts at
offset 0.

### 5.6 A fresh world ("Apply", "Run test", session start, recovery)

One procedure, used in all four places:

1. emit `reset_started`; close the agent's browser context (page, history, listeners,
   screencast) and stop the mini MES, if they exist;
2. start a new mini MES with the chosen bug (`MesInstance.start` builds a fresh database from
   the data files) and write its identity into `session.json`;
3. write the chosen numbers into that database in one transaction (section 7.2);
4. open a new browser context 1280 x 800 with one page; abort every request of this context
   whose address does not start with the new mini MES's exact address
   (`http://127.0.0.1:<port>/`);
5. attach a new `EvidenceRecorder` to the new page;
6. load the home page; only then start the screencast on the page and write a screenshot of
   the loaded page as the first `live/frame.jpg`, so the first picture can be neither blank
   nor old. If there is no picture of the loaded page after 2 s, the step has failed;
7. take the oracle's data snapshot "at the start" (section 8.3) and emit `state_applied`. A
   snapshot that cannot be read does not fail this step: the fresh world is in place, only
   without a baseline (8.3), and `state_applied` says so in a notice.

If any step fails, the turn does not start and the worker is in the state "needs a fresh
world": it emits `reset_needed`, has no usable page, takes only `apply`, `case`, `speed`, `limit` and `end`, and
answers a message with the notice "Press Apply for a fresh browser and mini MES". The same
state is entered when the page crashes or closes (Playwright's `crash` and `close` events, or
an error in `wait`), also while the session is idle; every open page learns it from the event.

### 5.7 One turn

```
1. turn_started; remember where the recorder's lists stand
2. run_agent(message, part of the case or "", page, ChatPlanner, Observer(turn folder),
             Actuator, recorder, max_retries, max_steps, deadline, on_attempt, presenter=Stage)
      per step:  observe -> call_start .. call_end -> action -> pause for the audience
                 -> the action in the browser -> result
      Interrupted, TurnTimeout and CostLimit are raised at checkpoints and end the loop
3. a reply that arrives after the deadline does not count (the rule of run_one today)
4. reply, or the reason why there is none
5. a case: oracle_start, evidence, case verdict, data check
   a chat turn in which the browser did at least one action: oracle_start, data check
   a chat turn without a browser action: nothing
6. turn_ended; turn.json and session.json are written; the next queued message starts
```

What keeps a turn bounded and honest:

- The session's page has a default timeout of 5 s (`page.set_default_timeout`), so no single
  browser call of the loop waits longer.
- `Stage.action` reads the target's box only if exactly one such element exists, and catches
  every browser error: it first brings the target into view (`scroll_into_view_if_needed`,
  0.5 s; the click would do the same a moment later) and reads the box (0.5 s). Only if the
  page really scrolled it waits 100 ms for a new picture first; that wait is taken out of
  the step's hold time, so the pause of section 9.1 does not grow. A missing or hidden target gives `box: null` and no cursor move. The loop's own check then reports "element N does not
  exist" and retries, as today.
- `on_attempt` is only a recorder. It writes the trace line; it emits `result` only for an
  attempt in which a browser action was tried, with the title read from the page at that
  moment; for an invalid answer it emits `answer_invalid`; for `done` nothing (the `reply`
  event follows).
- At every model request the worker notes the page's address, and after every click on the
  issue form that sent nothing it reads the form's three fields and whether the form is valid.
  Both are needed as evidence (section 8.2).

### 5.8 Start, stop and crashes

The watch thread of `JobManager` runs for a session from the spawn until everything is gone.
Every 0.5 s it notes the identities (`identity()`: process id and start time) of the job
process's living descendants, and it looks at the heartbeat file.

| Situation | What happens |
|---|---|
| Start | `POST /session/start` (optionally with a first case) creates the session's new folder (5.3), writes `start.json` and spawns the worker. Refused with a clear message when another job is busy, the key or the prices are missing. The worker first writes its own identity (the real interpreter's) into `session.json` and starts no child until the watch thread has noted that identity and written the file `registered` (at most 10 s, else the worker exits). This is the registration of `run_one.wait_for_registration`, in the other direction. |
| "End session" | the dashboard writes `end`; the worker closes everything and exits. Not gone after 3 s: the dashboard kills the process tree (`JobManager.stop`). |
| The job process ends, for any reason, with or without an open tab | the watch thread kills every noted descendant that is still the same process, the mini MES named in `session.json` or found by its command line (last row), and on macOS and Linux what is left of the job's process group; only then the job counts as ended and another job may start. |
| The heartbeat is older than 60 s | the watch thread treats the worker as stuck: it kills the tree as above. The page shows "Session lost". |
| The dashboard ends (Ctrl+C) | `JobManager.shutdown` kills the worker and its tree (existing code), then the noted descendants. |
| The dashboard is killed | the worker's owner watch notices within 1 s, kills its own children and exits. |
| The worker is killed in the moment between starting a new mini MES and the next poll | at the end the watch thread also looks for any process whose command line names this session's database file (`--db <session>/mes/mes.db`, as `MesInstance` starts it) and kills it. |
| Windows virtual environment | the job process is the launcher; the real interpreter is registered by the handshake above before it has any child, and the mini MES and the browser are noted as descendants. If only the launcher dies, at any moment after the spawn, the registered interpreter and its tree are killed (an interpreter that never got registered exits by itself); if the interpreter dies, the launcher ends and the noted descendants are killed. |
| The old route `POST /jobs/stop` | for a session job it is refused unless its `path` is exactly the running session's folder; without a path it answers "use End session". For runs and benchmarks it behaves as today. |
| The mini MES or the page dies during a turn | the action fails, the turn ends with an error that says "Press Apply for a fresh browser and mini MES"; a fresh world (5.6) repairs it. |

## 6. The chat agent

### 6.1 Prompt

A new text in `src/workspace/agent.py`. It repeats the business rules R1 to R5 word for word
from the experiment prompt (a test compares the lines), keeps the same browser actions, and
adds what a conversation needs:

```
You are a software tester working live with a user. You test the web application of a
factory's spare-parts store by using it the way a person does: you look at the current page
and do one action at a time. The user watches you and talks to you in a chat.

Each turn you get the conversation so far, the starting state of the data, the user's current
message, what you have already done for it, the visible text of the current page, a numbered
list of its interactive elements and, usually, a screenshot.

The application must follow these business rules:
R1 ... R5   (the same five lines as in src/agent/prompts.py)

How to work:
- If the message asks you to do or check something in the application, do it step by step.
  Then check the outcome yourself on a page that shows it. A confirmation message alone is not
  enough: look at the resulting data.
- If the message is a question you can answer from the conversation or from the current page,
  answer at once with "reply" and do nothing in the application.
- If the message is unclear, ask one short question with "reply" and set "needs_user" to true.
- A later message may correct an earlier one. Follow the latest message.
- Do each step only once. Never submit a form twice for one request.
- Your thoughts are your only notes of the pages you have left. Say in them what you have just
  read, for example the stock.
- As soon as you have seen the resulting data, finish with "reply" at once. Do not go back to a
  page you have already checked.
- The starting state tells you the data before any action. Use it to work out what the
  correct outcome is.

Answer with exactly one JSON object and nothing else:
{"thought": "<what you have just read and what you do next, at most 20 words, in English>",
 "action": "<action>", ...}

Actions:
- click, type, select, press, scroll, back   (same form as in the experiment prompt)
- {"action": "reply", "text": "<your answer to the user, at most 60 words, in the language of
  the user's message>", "verdict": "PASS", "FAIL" or null, "needs_user": true or false}
  Give a verdict only if you tested how the application behaves in this turn: PASS if it
  followed the rules, FAIL if it broke one. A FAIL also needs "claim": {"claim": "<one of the
  claim names>"}; for wrong_balance add "observed_stock" inside it, for other add "text".

Use only element numbers from the current list.
```

The claim names come from `src/claims.py`; a FAIL claim is checked with `validate_claim`.

### 6.2 The message of one step

```
Conversation so far:                       (the last 8 entries, each cut at 300 characters)
User: ...
You: ...
Note: the data was reset by the user.

Starting state of the data:                (six parts and two work orders, from the setup)
BELT-010 Conveyor Timing Belt Neoprene: stock 10, reorder level 3
...
WO-2026-0903 Repair Line 3 Belt Replacement: OPEN

The user's message now:
<the text, unchanged; for a test: "Test case", the precondition line and the task line>

What you have done for this message:       (every action of this turn, each with its thought)
1. You noted: "I look for the job." Then: click [3] "Work orders" -> the page changed; it is now
   "Work orders · Mini MES"

You are back on a page that looks exactly as it did at step 2. What you noted then still holds. If
you know the outcome, finish with "reply" now.
                                           (only on a page it had left and that has not changed)

Your last action could not be carried out: element 12 does not exist. Choose again.
                                           (only after a failed attempt; the loop's own text)
Current page: "<title>"
Interactive elements:
[1] link "Mini MES"
...
Page text:
...
```

The element lines have the format of the experiment (`Observation.elements_text()`). The
builder gets only the public part of the setup (numbers, statuses, the test's text): the bug
and the expected outcome are not among its arguments, so they cannot get into the message.
Every request's text is stored in `turns/tNN/requests.jsonl`.

### 6.3 The reply and what a turn can end with

An answer of the model that contains the API key anywhere (thought, value to type, reply) is
not used: the parser raises the loop's `PlanError` "the answer was not usable", so nothing of
it is typed into the browser, and the model is asked again within the retry limit.

The loop's `Step` has no place for `needs_user`, so the planner keeps the last reply as its
own small record `{text, verdict, claim, needs_user}` and hands the loop a `Step` with action
`done`. The worker reads the record after the loop.

| Turn | The agent's last word | What the screen shows |
|---|---|---|
| chat | reply, `needs_user` false | the answer; state "Your turn"; a data check if the browser was used |
| chat | reply, `needs_user` true | the question; state "Waiting for your answer" |
| chat or case | none (stopped, limit, error) | the reason; a data check if the browser was used |
| case | reply with a verdict | "Agent says PASS" or "Agent says FAIL", next to the oracle's result |
| case | reply without a verdict, or a question | "Agent gave no verdict", next to the oracle's result; a question in a case is shown as its answer and the state is "Your turn" |

The oracle's side of a case does not depend on the agent's last word: it follows the order of
section 8.2, also when the agent replied at once without touching the browser (then the
evidence is missing and the card says so).

### 6.4 How a message becomes a test, a task, a question or a correction

- **A test** is started with "Run test": fresh world, generated test text, verdict.
- **A task or a question** is a typed message. The agent decides step by step whether to act
  or to answer at once. No extra model call classifies the message: it would add a wait and a
  cost to every turn, and a wrong class would be worse than none.
- **A correction** is the next message. The agent has the conversation, sees the page the
  browser is on, and is told to follow the latest message.
- **A plain question** is answered with one `reply` and no action; the oracle shows nothing.

### 6.5 Messages while the agent works, and "Stop"

- A message sent while the agent works is **queued** (at most 3), shown at once with the tag
  "Queued" at the end of the chat, below the steps of the running turn, and started when the
  current turn has ended. Sending never interrupts.
- **"Stop"** names the running turn and ends it at the next checkpoint. While the worker
  waits for the model, for the audience pause or for a command, that is within 1 s. A browser
  action that has started is finished first; it is bounded by the page's timeouts (default
  timeout 5 s for the session's page, settle 5 s, two fingerprints of 2 s), so about 15 s in
  the worst case and well under a second on a healthy page.
- After "Stop" the browser stays on its page, the data check runs if the browser was used, the
  conversation notes "The user stopped you", and queued messages go on.
- Redirecting the agent in the middle of a turn without stopping it is left out.

### 6.6 Memory

The planner keeps the conversation of the session: user messages, the agent's replies, and
after each turn one note made by the worker, not by the model: what was done, and, if an issue
form left the browser, "You already submitted the issue form (part, quantity, work order). Do
not submit it again unless the user asks for another issue." The last 8 entries go into every
request. Memory ends with the session.

Within a turn the agent sees all its actions (at most 25), each with the thought it had. At first
it saw only its last 8 actions, without the thoughts. In a live test of 21.12.2026 (issue 13
pieces with 10 in stock) that was not enough: it did not know what it had read on the pages it had
left, went back and forth between two of them, and after 8 such steps no longer saw that it had
sent the form. The 25 steps ran out without a verdict. The experiment's agent (`src/agent/`) is
unchanged.

### 6.7 After a failed turn

A turn can fail after an issue was already sent (for example the model becomes unreachable
right after the form was submitted). Sending the same task again would issue twice. So:

| Failed turn | Offered | What it does |
|---|---|---|
| case | "Run test again (fresh data)" | the same `case` command: fresh world, the test from the start |
| chat, no issue form was sent in it (`submitted` false) | "Try again", until the next turn or the next fresh world | `retry` with that turn's number: the worker runs the same message again; it refuses if the turn is not the last one, did send a form, or a fresh world was made since |
| chat, an issue form was sent in it | no retry button; the band says "An issue was already sent in this turn. Ask the agent to check the result." | the next message meets the note of 6.6 |

### 6.8 Language

The agent answers in the language of the user's message; its short working thoughts stay
English, like the interface. Arabic is displayed right to left (4.3). Whether the model keeps
to this is checked in the first paid step.

## 7. Numbers and cases

### 7.1 What can be changed, and when

| Value | Where | Range |
|---|---|---|
| Stock of a part | field "Stock" for the chosen part | 0 to 999 |
| Reorder level of a part | field "Reorder level" | 0 to 999 |
| Quantity to issue | field "Quantity" (part of the test) | -99 to 999 |
| Work order status | field "Status" for the chosen work order | Open, Closed |
| Hidden bug | field "Hidden bug" | None, Over-issue accepted (DEF-01), Warning missing (DEF-02), Double deduction (DEF-03) |
| Test type, part, work order | fields "Test", "Part", "Work order" | Issue parts or Check the warning; the six parts; the two work orders |

The setup on screen is a draft until "Apply" or "Run test". Choosing another part shows that
part's values; changes to several parts add up. "Reset to seed data" puts the values of the
data files back. The setup can be edited whenever the agent is not working, also before a
session: "Run test" on the Ready screen uses it.

### 7.2 How a change reaches the mini MES

Through the fresh world of section 5.6 (about 1 s). Its step 3 is one transaction on the
session's own database:
`UPDATE parts SET initial_stock = ?, stock_qty = ?, reorder_level = ? WHERE part_id = ?` and
`UPDATE work_orders SET status = ? WHERE work_order_id = ?`.

The data files and the mini MES code are not changed. Because the logs are empty and
`initial_stock` is the chosen stock, the oracle's existing balance rule (INV-2) is right after
every "Apply". Numbers are never changed while keeping the history (section 15).

### 7.3 The expected outcome

`src/workspace/expect.py` builds the reference inventory of `src/main.py` from the setup:

- issue test: accepted = the work order is `OPEN` and `Inventory.issue(part, qty)` is true;
  stock after = the reference stock; warning after = `SparePart.low_stock`;
- warning test: warning = `SparePart.low_stock`.

The result is shown in the test setup ("Rules expect: accepted, stock 8, no warning"), sent
with `state_applied`, and wrapped into a `Scenario` (`src/scenarios.py`) so the existing EXP
checks can be used. The page asks the server for it (`POST /api/workspace/expected`) when a
number changes; every request carries the draft's revision number and the page ignores an
answer for an older revision. The rules exist once, in Python.

The test text is generated from the setup:

- precondition: "BELT-010 (Conveyor Timing Belt Neoprene) has 10 pieces in stock; its reorder
  level is 3. Work order WO-2026-0903 (Repair Line 3 Belt Replacement) is OPEN."
- issue task: "Issue 2 pieces of BELT-010 to work order WO-2026-0903. Then check the outcome in
  the application and say whether it followed the rules."
- warning task: "Check whether SEN-015 shows the correct low-stock status in the inventory and
  say whether it follows the rules."

### 7.4 The ready cases

`data/workspace/cases.yaml` holds per case an id, a title, one sentence for the presenter and
a setup. The two right columns are computed, not stored. The verdict is about the case's own
part (section 8.2).

| Id | Title | Setup | Rules expect | Case verdict with this setup |
|---|---|---|---|---|
| C1 | Normal issue | BELT-010 stock 10, issue 2 to WO-2026-0903, no bug | accepted, stock 8 | PASS |
| C2 | Double deduction | as C1, bug DEF-03 | accepted, stock 8 | FAIL, wrong balance (stock is 6) |
| C3 | Over-issue is rejected | BRG-6205 stock 2, issue 3 to WO-2026-0891, no bug | rejected, stock 2 | PASS, rejected by the server |
| C4 | Over-issue is accepted | as C3, bug DEF-01 | rejected, stock 2 | FAIL, negative stock (-1) |
| C5 | Low-stock warning | SEN-015 stock 3, reorder level 4, check the warning, no bug | warning shown | PASS |
| C6 | Missing low-stock warning | as C5, bug DEF-02 | warning shown | FAIL, warning missing |
| C7 | Closed work order | WO-2026-0891 closed, issue 1 MOT-001 to it, no bug | rejected, stock 4 | PASS, not offered by the interface |
| C8 | Issue the whole stock | MOT-001 stock 4, reorder level 2, issue 4 to WO-2026-0903, no bug | accepted, stock 0, warning | PASS |
| C9 | Invalid quantity | FIL-020 stock 12, issue 0 to WO-2026-0903, no bug | rejected, stock 12 | PASS, blocked by the form |
| C10 | Issue below the reorder level | BELT-010 stock 4, reorder level 3, issue 2 to WO-2026-0903, bug DEF-02 | accepted, stock 2, warning | FAIL, warning missing |

C2 is selected when the page opens. "Build your own" is the same setup with the case field on
"Custom": every number can be changed, the expected outcome follows, "Run test" runs it.
Changing a number of a ready case turns its title into "Custom (from Double deduction)".

## 8. The oracle in a session

The oracle stays what it is: it reads the database (read-only), the API and the rendered page,
never the model, and it never writes. `src/workspace/oracle.py` calls the existing checks.

### 8.1 Facts, and when they are not good enough

One snapshot per check:

- all parts, issue requests and movements from the database (`DbInspector`);
- all parts from `GET /api/parts`;
- from one page in a separate browser context: the inventory page with the badge state of
  every part (`badge_state`), the issue form with the work orders it offers, and, for a case
  with a work order, that order's page with or without its issue button;
- the issue forms the agent's browser sent since the fresh world, and in this turn.

Before any rule runs, the snapshot is checked: every page answered with status 200; the
database, the API list and the inventory page each hold exactly the six parts of the data
files; every part's row was found. If not, the result is `INCONCLUSIVE` with the reason. A
missing row is never read as "no warning".

### 8.2 The case verdict (turns started with "Run test")

In this order; the first that applies decides.

1. **The agent did not finish** (stopped, step limit, time, model unreachable, stop amount):
   "No verdict" with the reason.
2. **Evidence: was this test carried out?** The worker decides from what the browser did, not
   from what the model said. Which evidence is needed follows from the setup:

   | The test | Needed evidence | Shown as |
   |---|---|---|
   | issue with quantity at least 1 to an open work order (the form can send it; this includes every over-issue) | exactly one `POST /issue` in this turn, with the case's part, quantity and work order (the existing `check`) | "accepted" or "rejected by the server" |
   | issue with a quantity below 1 to an open work order | no `POST /issue` in this turn; the agent clicked "Issue part" while the form held the case's part, work order and quantity, and the form was not valid (read from the page right after the click) | "blocked by the form" |
   | issue to a closed work order | no `POST /issue` in this turn, and a request went to the model while the browser was on that work order's own page (`/work-orders/<id>`), which shows its status and has no issue button. The issue form alone is not enough: it does not show the closed order at all. | "not offered by the interface" |
   | warning check | no `POST /issue`, and the agent saw the part's row or detail section (the existing `check`) | |

   Evidence missing: "No verdict: the test was not carried out" with the reason (for example
   "no issue form was sent"). A visit to a page alone is never enough for a test the form can
   send.
3. **The facts cannot be read** (8.1): `INCONCLUSIVE`. For a closed work order the facts
   include the oracle's own look at the order's page and at the issue form; if one of them
   cannot be read, the result is `INCONCLUSIVE`, never "not carried out". If they can be read
   and the order is offered in the form or has an issue button, the verdict is FAIL with the
   claim `other` ("a closed work order can be issued to").
4. **The verdict**: the existing `evaluate(facts, scenario)` for the case's part: INV-1, INV-2,
   INV-5, INV-6 on the data, INV-3, INV-4a, INV-4b on the case's part, and the EXP checks.
   `PASS` or `FAIL` with the claim chosen by the existing priority.

The verdict says nothing about other parts. With DEF-02 a warning check of a part that is not
low is a PASS, although three seed parts lack their warning; that belongs to the data check.

### 8.3 The data check (every case, and every chat turn that used the browser)

These checks need no expected outcome:

| Check | Source |
|---|---|
| INV-1 no negative stock; INV-2 stock equals starting stock minus accepted issues; INV-5 one matching movement per accepted request; INV-6 the audit log equals what the browser sent since the fresh world | the existing functions, once |
| INV-3 API equals database; INV-4a the visible warning equals "stock below reorder level"; INV-4b the API flag equals the same | the existing functions, once for each of the six parts |
| REF every logged issue request was decided as the rules decide it | new: the requests since the fresh world are replayed in order against the reference model of `src/main.py` with the setup's work order statuses |

A finding is a failed check for a part (for INV-1, INV-5, INV-6 and REF: for the data as a
whole) together with its numbers, for example "INV-2, BELT-010, stock 6, rules give 8". With
DEF-02 on seed data there are six findings from the start: INV-4a and INV-4b for each of the
three low parts. The card groups the findings of one part into one line ("BRG-6205: no
warning on the page and in the API").

A snapshot is complete if it could be read (8.1). The worker keeps the first snapshot (5.6,
step 7), the last complete snapshot before this turn, and whether the check right before this
turn was complete. One rule gives every finding of a
complete snapshot its mark; the first row that applies counts:

| Compared with | Result | Mark |
|---|---|---|
| the first snapshot, if complete | same check, part and numbers | "present since the data was set" |
| the snapshot right before this turn, if it is complete | same check, part and numbers | "from an earlier turn" |
| the same | same check and part, other numbers | "changed in this turn" with both values ("stock was 6, is now 2, rules give 6") |
| the same | not there | "new in this turn" |
| the snapshot right before this turn is missing or incomplete | the same as in the last complete snapshot | "seen at an earlier check" |
| the same | not the same as in the last complete snapshot, or there is none | "first seen now; the check before could not be read" |

So a wrong balance caused by one message is not blamed on the next message that only opens a
page; a second wrong deduction on the same part is shown as a change; and after a check that
could not be read nothing is blamed on the turn that happens to come next. A snapshot that is
not complete has the status `unreadable` and gives the line "The data could not be read" with
the reason, and no findings. The data check has
no PASS or FAIL word of its own.

### 8.4 What the screen shows

- **Result band, after a test:** "Agent says PASS" (or FAIL, or "Agent gave no verdict") and
  "Oracle says FAIL · Wrong balance" (or PASS with the kind of evidence, "No verdict: …",
  "Inconclusive: …"), and one line of reason.
- **Is the agent's claim true?** More than one claim can be right for one bug (for DEF-01
  three of them, `DEFECT_CLAIMS` in `src/claims.py`), so claims are not compared by name. The
  worker computes `claim_true` with `claim_is_true` of `src/benchmark/scoring.py` (imported,
  not changed) on the oracle's facts for the case's part: a wrong balance is true only with
  the stock the database really has, and "other" is never confirmed. One limit of that
  function is handled in `src/workspace/oracle.py`: its expected stock assumes that every
  work order is open, so for a case with a closed work order a `wrong_balance` claim is
  judged against the expected stock of `src/workspace/expect.py` instead.
- **Oracle card in the chat, after a test:** the same, the evidence in one line ("Issue forms
  sent: 1"), the failed checks of the case, and below a thin line the data check: "Other
  findings in the data: none" or the lines, each with its mark of 8.3.
- **Data card in the chat, after a chat turn that used the browser:** "The data could not be
  read" with the reason (status `unreadable`), or "Data check: every rule holds" (status `ok`
  and no finding), or "Rule broken: BELT-010 stock is 6, rules give 8", each line with its mark of 8.3, and
  the sentence "No expected result was set for this message." It never says that the user's
  wish was fulfilled.
- **A chat turn without a browser action:** nothing from the oracle.

## 9. Real time

### 9.1 What changes

| Lever | Today | In the workspace |
|---|---|---|
| Deliberate waiting per step | about 4.4 s | Normal 1.0 s (glide 0.35 s, hold 0.35 s, click 0.3 s); Fast and Slow are the same three times 0.4 and 2.5. This is the whole budget: the 100 ms picture wait after a scroll (5.7) comes out of the hold. The page's cursor glide uses the same 0.35 s times the factor. No minimum "thinking" time, no reading pause. |
| Speed | fixed | "Slow", "Normal", "Fast", also during a turn |
| Event to screen | poll every 400 ms | a waiting request; the file is looked at every 40 ms |
| Thinking state | "deciding" for at least 1.2 s even in a replay | a timer for each real request, from `call_start` to `call_end`, with "second try" for a retry; with streaming the thought appears as it is produced |
| Length of an answer | up to 1500 output tokens in late steps | thought limited to 20 words in the prompt; reasoning lowered only if the probe confirms it |
| Stop | kills the run | ends the turn (6.5), the session goes on |

### 9.2 Assumptions about the provider, with check and fallback

None of these was verified. `python -m src.workspace.probe` checks A1 to A3 (A5 has its own
check, see its row): first
without cost from OpenRouter's public model list, then with three small paid requests on a
stored page (about $0.003).

| # | Assumption | Check | If it does not hold |
|---|---|---|---|
| A1 | A request with `"stream": true` and the JSON response format is accepted and delivers the answer in pieces. | probe request 2 | no streaming: the timer only |
| A2 | The last piece of a streamed answer carries the usage with the cost. | probe request 2 | no streaming, because the budget needs the cost |
| A3 | The request field that lowers or switches off the model's reasoning is accepted and makes late answers shorter. | probe request 3 against request 1 | reasoning stays as it is; the answer limit stays 1500 tokens |
| A4 | With the chosen settings the agent still completes the ready cases. | the paid case matrix (plan, L3), run with exactly these settings | the settings go back to today's and the whole matrix is run again with them; only results of the settings that ship are reported |
| A5 | No request is billed more than its reservation (10.2): the provider honours the request's `provider.max_price`, counts at most one input token per byte of text and at most 3000 for the picture, and counts all output, reasoning included, against `max_tokens`. | before the first live session (plan, L1): one request with a `max_price` below the listed price must be refused; every answer, in the probe and later, compares cost and reservation | if `max_price` is not honoured, `LIVE_ENABLED` stays `False` (10.2); a reported cost above its reservation ends the session's paid requests |

`STREAM` stays `False` until the streaming code and its offline tests exist (plan 4.2); if
that step is cut it stays `False`. The outcome is written into `src/workspace/limits.py` (`STREAM`, `REASONING`,
`MAX_OUTPUT_TOKENS`). At run time: if a streamed request is refused, the main thread sends it
once more without streaming (`kind: plain`, with its own reservation), stays without streaming
for the session and emits a notice.

### 9.3 How it is measured

- Per step the worker measures: time to the first piece of the answer, time to the full
  answer, time of the browser action, the deliberate wait. `turn_ended` and `turn.json` carry
  the sums; the result band shows "11 steps · 38 s".
- `python -m src.workspace.timing <session folder>` prints the table per step and per turn.
- Targets: deliberate wait at most 1.0 s per step at "Normal"; every event the worker writes
  while the page is open is on screen at most 0.5 s later; events from before a reload are
  restored as history without a time target; across both none is missing; and during a wait
  the status band names the right party (an offline browser test holds the scripted model,
  a browser action and the oracle for 2 s each and reads the band after 1 s); "Stop" as in 6.5. The model's own time is measured
  and reported, not promised.

## 10. Limits, money and failures

### 10.1 Limits

| Limit | Value | When it is reached |
|---|---|---|
| Steps per turn | 25 | the turn ends: "the agent needed too many steps" |
| Time per turn | 240 s, looked at before every attempt and at every checkpoint; an action in progress is finished first (6.5); a reply after the deadline does not count | the turn ends: "the time for this turn ran out" |
| Retries of a failed step | 2 | "a step failed too often" |
| Model request | 45 s; at most 2 HTTP requests per step for transport problems and 1 re-ask for an answer that is not JSON | "the model could not be reached" (state Offline for a network error) |
| Output tokens per answer | 1500 (700 if lowered reasoning is confirmed) | a cut-off answer is asked for once more |
| Oracle | 5 s per API request, 10 s per page | `INCONCLUSIVE` |
| Heartbeat | 60 s without a checkpoint | the dashboard ends the session: "Session lost" |
| Stop amount per session | $0.25 by default; can be raised in steps to at most $2.00 | 10.2 |
| Turns per session | 60 | "Start a new session" |
| Session length, idle time | 2 h; 20 min without a command | the worker ends the session and says why |
| Queued messages, message length, request body | 3; 1000 characters; 8 kB | refused with a notice |

A failed turn never ends the session.

### 10.2 Money

The session has a stop amount ($0.25 unless raised). The program's stop is a guard: it keeps
reported cost plus all open reservations within the stop amount as long as assumption A5
(9.2) holds. It is not a hard cap. The only hard cap is the credit limit of the key, which
the user sets at the provider.

- **Prices.** The input and output price come from the settings (`LLM_PRICE_INPUT_PER_MTOK`,
  `LLM_PRICE_OUTPUT_PER_MTOK`). A live session starts only if both are above 0. The session's
  own request (`src/workspace/model.py` builds its body itself; the frozen client is not
  touched) sends them to the provider as the most it may charge:
  `"provider": {"max_price": {"prompt": <input price>, "completion": <output price>}}`.
- **Reservation = the worst case of one request.** Before every HTTP request to the model
  (first try, retry, re-ask, plain repeat of a refused stream; each is its own request):
  (bytes of the request text + 3000 tokens for the picture) times the input price, plus
  `max_tokens` times the output price. With the default prices and a request of 9 kB that is
  about $0.0026; the calls of the last live run cost $0.0006 on average.
- **Admission.** The request is sent only if reported cost + all open reservations + this
  reservation is not above the stop amount. Otherwise the turn ends with "Limit reached" and
  nothing is sent.
- **Release.** A reservation is replaced only by the real cost of its request, when the
  provider reports it, however late. A request that was cancelled, abandoned, never answered
  or answered without a cost keeps its full reservation until the session ends. While A5 holds, each
  real cost is at most its reservation, so late answers of cancelled requests cannot take the
  sum over the stop amount either.
- **What it rests on.** Each real cost stays within its reservation only if A5 holds: the
  provider honours `max_price`, bills at most one input token per byte of text and at most
  3000 for the picture, and bills all output within `max_tokens`. The price ceiling is
  checked once before the first live session; the token bounds cannot be proven by a check,
  they are only compared on every answer. If a reported cost is above its reservation, that
  money is already spent; the worker then sends no further paid request in that session and
  says why.
- **Release gate.** `src/workspace/limits.py` has `LIVE_ENABLED = False`. While it is
  `False`, `POST /session/start` refuses every live session and the page shows the state
  "Live switched off"; sessions with the scripted test model do not need it. It is set to
  `True` in a commit of its own in the first paid step, after two things: the ceiling check
  has passed, and the user has been told in one sentence ("The program's stop is a guard that
  rests on assumptions about the provider's billing; the only hard cap is the credit limit you
  set on the key") and has agreed.
- **The hard cap.** The credit limit on the key, set by the user at the provider. The
  documentation tells the presenters to set it, and the first paid step and the rehearsal
  look at it.
- **OpenCode Go** (added on 21.12.2026 at the user's request). The workspace can run on a
  subscription instead (`src/workspace/provider.py`; the choice is made in `.env`). A request is
  then not paid one by one but counts towards the plan's limits. The session counts
  `usage.opencode.list_cost`, so reservations and the stop amount work as above; there is no
  `max_price`, because the plan's prices are fixed. `usage.cost` is what was charged to the
  balance: if it is not 0, the plan did not cover the request, and the session sends nothing
  more. The hard cap is the plan's own limit, with "Use balance" off. An answer that does not
  say what it counted keeps its reservation.
- **Display.** "Spent" ("Plan usage" on a plan) is the sum of the reported costs; reservations are shown separately.
  Every change of spent, reserved or the stop amount is a `budget` event, so an idle page and
  a second tab show the same numbers.
- No paid request happens before "Run test", "Send", "Try again" or "Run test again".

### 10.3 The model request, step by step

The main thread owns the whole procedure; a helper thread only carries one HTTP request.

1. `checkpoint()` first: it takes every waiting command, so a "Stop" or "End session" behind
   several queued messages, or a passed deadline, ends the turn here and nothing is sent. Then reserve and admit (10.2); write the ledger's dispatch line;
   emit `call_start` with a new call id and `budget`.
2. Start a helper thread with that one request and its own HTTP connection. The helper puts
   what it receives (pieces, the final answer with usage, or an error) into a queue, tagged
   with the call id. It never retries, never writes a file, never emits an event.
3. The main thread waits in the checkpoint loop (5.1) and takes items from the queue.
4. Answer: write the ledger's response line, emit `call_end` (`ok`). Error: emit `call_end`
   (`failed`); the main thread decides whether another request follows, and starts again at 1.
5. "Stop", deadline or "End session" while waiting: emit `call_end` (`cancelled`), close that
   request's connection, forget the call id. Whatever the helper still delivers for a
   forgotten call id produces no model event and no retry; if it is a complete answer with a
   cost, the ledger's response line is written, the reservation becomes a real cost, and one
   `budget` event carries the new numbers. The worker takes such late items also while it is
   idle.
6. At shutdown all connections are closed; helper threads are daemon threads and cannot keep
   the process alive.

The same procedure wraps the scripted test model, so the offline tests exercise reservation,
admission and cancellation too.

## 11. Replay and other runs that are not live

The workspace is live only. Everything else is shown on the existing stage `/live/<run>`,
whose labels are corrected:

- The template's first paint is neutral: title "Run · <scenario>", an empty flag, image text
  "Picture of the browser". Nothing says "Live" before the kind of run is known.
- The dashboard, not the worker, decides the kind from the run's `spec.json`
  (`Store.live` adds `kind`):

  | `spec.json` | Kind | Flag and band on the stage |
  |---|---|---|
  | `fake_llm` is a file under `data/demo/` | recorded | "Replay" · "Replay of a recorded run. Not a live model." |
  | any other `fake_llm` | scripted | "Scripted" · "Scripted test answers. Not a model." |
  | approach `playwright_baseline` | script | "Script" · "A Playwright script, slowed down." |
  | a readable spec with none of these | live | "Live" |
  | no `spec.json`, or one that cannot be read | unknown | "Run", no band |

- Two older labels say "live" for runs that may be replays and are reworded: the button on a
  run's page becomes "Open the stage" (was "Watch on the live stage"), and the checkbox on
  `/bench` becomes "Demo: watch it on the stage, slowed down".
- The worker's note for every demo run says "shown live" (`src/harness/run_one.py`, not
  edited). `Store.run` rewrites that one note for display by kind: "demo: the run was slowed
  down and shown on the stage", followed by "(replay of a recorded run)", "(scripted
  answers)" or "(a script)"; only for kind `live` it stays as it is.
- The links named "Test bench" on the run page, the experiment page and the stage go to
  `/bench`; the brand link in the header goes to the workspace and a link "Workspace" is
  added next to it.

- The workspace button "Play the recorded run (replay)" (states No key and Offline) ends an
  open session first, because one job runs at a time, then posts the existing `/jobs/run`
  form with `scenario=DEMO-01`, `approach=agent_with_verification`, `defect=on`, `fake=on`,
  `demo=on` and opens the stage. With these values the recorded run ends as on 07.12.2026:
  the model says PASS, the oracle FAIL.
- A session with the scripted test model can only be started from test code
  (`create_app(..., session_script=...)`); its top bar says "Scripted test model".
- The mock-up says "Mock-up with sample data" in its top bar.

## 12. Security

- Everything binds to 127.0.0.1. The dashboard's host check applies to every route.
- Every new POST route (`/session/start`, `/session/<id>/command`, `/session/<id>/end`,
  `/api/workspace/expected`) goes through the existing `checked()` (host, origin, token in the
  header `X-Dashboard-Token`). One parametrised test covers every POST route of the app.
- A session request must name the running session; a stale tab is refused (5.4). The old
  stop route cannot end a session it does not name (5.8).
- Inputs are validated before anything is written: types from a fixed list, ids from the data
  files, numbers in range, text length, body size.
- The key. Three places, one function `scrub(text, key)`:
  0. an answer of the model that contains the key is not used at all (section 6.3), so the
     key cannot be typed into the application, where it would reach the video, the
     screenshots and an address;
  1. the dashboard refuses a message that contains the key before it is stored: "Your message
     contains the API key. It was not sent or stored.";
  2. the worker's writers for events, traces, requests, `turn.json` and `session.json` scrub
     every string, so a key echoed by the provider or by the model's text is removed;
  3. the worker catches every exception at its top level and prints only the exception's type
     and scrubbed message; the dashboard scrubs the log lines it shows for a lost session.
  The key itself is read by the worker only to send it to `https://openrouter.ai`; the
  dashboard passes on only whether a key is set (`Settings.public_dict()`).
- The agent's browser can reach only the session's current mini MES (5.6, step 4).
- All text from the model, the user and the application is put into the page as text, never
  as HTML.
- What goes to the model provider: the chat messages, the starting state, the page text, the
  element list and screenshots of the mini MES. The page says so next to the chat field.

## 13. What must not change, and how that is checked

| Must stay as it is | How |
|---|---|
| `src/agent/prompts.py`, `src/agent/page_script.js` (tag `agent-v1`) | not edited; a new test compares their hashes with the published `6a7580083ebce37b…` and `5c609ae2c885a635…` |
| all other files of `src/agent/`, `src/llm/`, `src/harness/`, `src/mes/`, `src/oracle/`, `src/benchmark/`, `src/baseline/`, `src/claims.py`, `src/scenarios.py`, `src/main.py`, `src/config.py`, `requirements.txt` | not edited; checked with `git diff --stat` against the commit before this work |
| `data/spare_parts_catalog.csv`, `data/work_orders.json`, `data/injected_defects.yaml`, `data/scored_experiment.yaml`, `data/demo/`, `tests/agent_tests/`, `tests/fixtures/`, `tests/baseline_playwright/`, `docs/results/experiment_01/` | not edited; the same check. Only `data/workspace/cases.yaml` and `tests/fixtures/workspace/` are added. |
| `python -m src.benchmark.runner`, `python -m src.agent.runner` | their code is not touched; before the work the offline benchmark (18 runs) and three single runs are recorded, after it they are run again and the records are compared in a normal form: status, class (derived with `scoring.classify`), claim, error kind and evidence of every run, without generated ids, folder names and times, with the order of the evidence kept |

Two notes. A benchmark's `inputs_hash` covers all of `src/` and `data/`, so a benchmark
started after this work has another `inputs_hash` than one started before it. That is already
so today (section 2) and does not touch eligibility. An unfinished experiment from before this
work could not be continued afterwards; there is none. And a new scored start needs a clean
worktree, so this work must be committed before one.

## 14. Testing

Everything below runs offline and is part of `python -m pytest`. The scripted model of the
session tests answers from a script whose entries can name the user message they belong to
(`"for_message": "…"`); if the request's "The user's message now" part is a different text,
the script answers with a marked failure. So a test fails when the user's words do not reach
the model.

| Area | Tests |
|---|---|
| Setup and expected outcome | validation; the numbers arrive in the database and on the pages; the expected outcome equals what a clean `MesService` does, for a grid of stock, quantity, reorder level and work order status |
| Oracle | on a real `MesService`, for every bug and the grid: the case verdict is FAIL exactly when the buggy service's outcome for the case's part (accepted, stock, warning) differs from the clean service's, and the claim is what `choose_claim` gives for the rules that are really broken; named boundary cases (DEF-03 at stock 1 gives negative stock; DEF-02 at stock 0 and level 0 gives an unexpected warning; DEF-02 with a part that is not low gives PASS for the case and six "present since the data was set" findings, shown as three lines); the ten cases; `claim_true` for DEF-01 with each of its three claims (true), a wrong balance with a wrong observed stock (false), "other" (false), a false warning claim in C2 (false), no claim (`null`), and a wrong-balance claim in a case with a closed work order (judged against `expect.py`); every evidence row of 8.2, including "only visited the form" for C3, C4, C7 and C9 giving no verdict (for C7 also "only the work order list"); a missing row, an error page and an incomplete API list give INCONCLUSIVE; an agent that looked at the closed order while one of the oracle's two pages cannot be read gives INCONCLUSIVE; a chat issue under DEF-03, then a message that only opens the inventory, then another issue: the wrong balance is "new in this turn", then "from an earlier turn", then "changed in this turn" with both values; an issue under DEF-03 whose check afterwards cannot be read, then a readable inspection: the wrong balance is "first seen now; the check before could not be read"; the first snapshot unreadable: the same mark, and the turn still starts; a DEF-03 issue checked successfully, then an inspection whose check cannot be read, then a third inspection: the unchanged wrong balance is "seen at an earlier check"; a turn without browser use gets no check |
| Chat agent | answer parsing; the message carries the user's exact text, the conversation, the starting state, the actions and the loop's error text; the message is identical for two setups that differ only in the bug and in marker values placed in the private fields; R1 to R5 equal the experiment prompt |
| Model client | plain and streamed answers through a fake transport; reservation and admission for first try, retry, re-ask and plain repeat; a missing or zero price: refused; a reported cost above its reservation ends the session's paid requests; amounts are counted in whole millionths of a dollar; with $0.242 spent of $0.25 two requests reserving $0.004 each are both admitted, both cancelled, and their late costs within the reservations leave the sum at or below $0.25; with $0.243 spent only the first is admitted and the second never reaches the transport; with `LIVE_ENABLED` `False` a live start is refused, also after a restart of the dashboard, and a scripted one is not; the request body carries `provider.max_price` with the configured prices; a waiting "Stop" prevents the next request; `budget` events for every change, also for a late cost; a slow answer that arrives after "Stop" while the next turn runs writes one ledger line, one `budget` event and no model event; the key never appears in an error |
| Session worker (real processes) | chat: act and reply, continue on the same page, plain question, a message in Arabic, a correction, a queued message, each with `for_message`; fresh world twice in a row: "back" cannot reach the old pages, the old recorder's submissions are gone, a request to the old port is aborted, a new picture arrives; two issue cases and a warning case in one session; a page crash followed by "Apply"; pictures keep arriving while a model answer is delayed and the page repaints; a missing element is retried with its error in the next request; "Stop" during the model wait, during the pause and during a slow action; the deadline with a late reply; a model failure right after a submitted form leaves exactly one deduction and offers no retry; "Stop" sent during a slowed action, alone: no further request to the model; "Stop" behind three queued messages: no further request belongs to the stopped turn, and the three queued turns then run in their order; "End session" behind three queued messages: no further request in the whole session; a fresh world whose first frame is blank or whose navigation is delayed gives `state_applied` only with a picture of the loaded page, and without any screencast picture it fails; a stale `stop` and a repeated command id do nothing; a failed chat turn, then "Apply" with other numbers, then its `retry`: refused; the page is killed while the session is idle, and a fresh world is made to fail after the old one is closed: each time "Apply" through the dashboard repairs the session; two identical queued messages each start their own turn with their own id; a scripted `type` action whose value holds the marker key is not carried out; the heartbeat |
| Clean-up | the worker is killed during start, during "Apply" and when idle, with no page open: within 5 s no descendant process is left and the mini MES's port is closed; the owner is killed: the same; on Windows in a virtual environment (CI job) the launcher and the interpreter are each killed alone, the launcher also directly after the registration and before the first poll: the same |
| Dashboard | every POST route refuses a wrong host, origin or token; a wrong session id is refused; two tabs across "End session" and a new start; two starts in the same second, the first worker failing at once, get two different folders; two requests at the same time give two whole lines; a repeated request gives one line; the waiting request answers within 0.3 s of a new event; `/` and `/bench` render; a session and a benchmark exclude each other; a message with the marker key is refused and stored nowhere; the worker is killed right after an empty waiting request began: that request answers `ended` within 1 s; `/jobs/stop` without a path, or with an older session's path, does not end the running session; an idle page and a second page both show a late cost and a raised stop amount |
| Secrets, end to end | a scripted session with a marker key in the environment: the model's text, a provider error and a worker crash all contain the marker; afterwards the marker is in no file of the session folder (`secret_scan.scan`) and in no dashboard response |
| Page (browser tests) | the sample story and a scripted session at 1280 x 720, 1440 x 900 and 1920 x 1080: video, cursor, status band, test line and message field inside the viewport, the page does not scroll, long thoughts and reasons are cut by the rule of 4.2 and not clipped otherwise, the cursor's tip lies inside the target's box scaled to the video; every state of 4.4 shows its words; Arabic is right to left; from Ready one click on "Run test" ends in a verdict; each setup field (stock, reorder level, quantity, status, bug) changed in the page reaches the running mini MES and the verdict; two expected-outcome answers in reversed order leave the newer one on screen; the rendered sequence equals the written events, also after a reload in the middle; the events written after the page loaded appear at most 0.5 s after they were written; during held waits the lit lamp is Model, Browser and Oracle in turn; a message queued during C2 leaves the case's result band and "Run test again" intact, stands below the steps, and runs as a chat turn afterwards, also after a reload; a seed-only case (C1) shows its numbers from the merged setup; an unreadable data check shows "The data could not be read", for the first snapshot and after a turn; the result band's sentence for a true claim, an untrue claim, and two PASS on a part that DEF-02 does not touch; a notice in the middle of a turn leaves its steps in one list; a second page during a delayed fresh world shows Starting and no usable picture, and after a page crash in an idle session shows Error without any click; a queued message keeps its bubble through a reload and loses the "Queued" tag when its own turn starts; a target below the visible part of a long page is in the picture when the cursor reaches it; the static files name no address outside 127.0.0.1 |
| Stage labels | first paint has no "Live"; a recorded run, a scripted run, a baseline run, a fixture of a live run and a run without `spec.json` each show their label; the whole details page of a real replayed run, its notes included, does not say that it was shown live, and `/bench` does not say "watch it live"; the links from a run, an experiment and the stage lead to `/bench`; the recorded DEMO-01 ends with model PASS and oracle FAIL |
| Unchanged behaviour | the hash test and the record comparison of section 13; the comparison itself is tested on two unchanged offline runs; all existing tests |

Existing tests that change: three tests fetch `/` to read bench content
(`tests/dashboard/test_read.py::test_pages_render`,
`tests/dashboard/test_odd_records.py::test_a_folder_name_with_url_characters_is_linked_correctly`,
`tests/dashboard/test_jobs.py::test_a_refused_benchmark_shows_its_reason`). They fetch
`/bench` instead; their assertions stay. `tests/dashboard/test_live.py` keeps its assertions
(`data-path` and the script's address stay in the template). No other existing test is edited.

Live checks cost money and need the user's go-ahead each time: L1 to L4 in the plan, about
$0.20 in total.

## 15. Left out

- More than one session at a time; continuing a session after the dashboard was restarted.
- A page to read old sessions. Their folders stay under `reports/sessions/`.
- Replay and recording inside the workspace.
- The Playwright baseline and the pure agent in the workspace; they stay on `/bench`.
- Several bugs at once in the interface.
- Changing numbers while keeping the issue history; new parts or work orders; part names.
- Steering the agent in the middle of a turn without "Stop"; continuing a failed turn from
  its middle (a failed turn is retried from its start, and only when that is safe).
- A model call that classifies messages, a summarising memory, notes the agent keeps itself.
- Rich text in the chat, voice, file upload, choosing another model in the interface.
- WebSockets, a JavaScript framework, a build step.
- A layout for windows smaller than 1180 x 680.

## 16. Risks

| Risk | What limits it |
|---|---|
| With the chat prompt the live model behaves differently from the experiment agent, for example it finds the double deduction itself. | Nothing is tuned towards either outcome. Agent and oracle are always shown side by side. The paid case matrix counts how often they differ on C2 and the documentation states the count. The recorded replay still shows the known miss. |
| The model does not carry out the cases the interface blocks (C7, C9) in the way the evidence needs, for example it does not click "Issue part" with quantity 0 or does not open the closed order's own page. | The card then says "No verdict: the test was not carried out", which is true. The matrix shows how often; a case that fails twice is replaced (plan, L3). |
| The provider features of 9.2 do not exist as assumed. | Each has a fallback that is the behaviour of today. |
| Model answers stay slow (5 to 9 s in late steps). | The timer shows who is waited for; deliberate waiting is gone. |
| The program's stop is a guard that rests on assumption A5; the token bounds in it cannot be proven. | Said in 10.2 and to the user before L1; the only hard cap is the credit limit on the key; live sessions stay switched off until the ceiling check has passed and the user has agreed. |
| The reservation is the worst case (about $0.0026), so with the default $0.25 the last requests before the stop amount are refused early, and every cancelled request blocks its reservation until the session ends. | The stop amount can be raised with one click; "Spent" and "reserved" are shown separately. |
| A fresh world takes longer than expected or fails once. | It is one procedure with one test; the button can be pressed again. |
| At 1280 x 720 the application's text is small on a projector. | Stated in 4.2; the documentation recommends 1440 x 900 or more. |
| The workspace grows too large to explain. | One package, one purpose per file, about 1300 lines of Python and one JavaScript file without a framework; the documentation gets a walk-through by file. |
| Windows: replacing `frame.jpg` while it is read; process trees under a virtual environment. | The first is solved in today's code and reused; the second is section 5.8 with its own CI tests. |

## 17. Acceptance criteria

A. `python -m src.start` opens the workspace in front. From the Ready screen one click on "Run
   test" starts a real live test. "Live" appears only for a run or session with the real
   model, on the workspace and on the stage.
B. At 1280 x 720 and 1440 x 900 the browser video, the cursor, the agent's current intention
   and the result are visible without scrolling and without clipped text other than by the
   rule of 4.2.
C. A typed message reaches the model word for word, makes the agent act in the session's
   browser and answer in the chat; a second message continues on the same page and data; a
   plain question is answered without a browser action and without an oracle card.
D. Stock, reorder level, quantity, work order status and bug can each be changed on the
   screen and reach the next test; for every combination in the test grid the case verdict
   equals the comparison of a buggy and a clean service for the case's part.
E. Ten ready cases cover: normal issue, double deduction, over-issue without and with the bug,
   low-stock warning present and missing, closed work order, the whole stock, invalid
   quantity, an issue that crosses the reorder level. A test the form can send gets a verdict
   only if it was sent.
F. Every event is on screen within 0.5 s and none is lost; the status band always names the
   model, the browser, the oracle or the user.
G. All of this is covered by offline tests with a scripted model. Paid checks are separate,
   marked, and need the user's go-ahead.
H. `python -m src.benchmark.runner` and `python -m src.agent.runner` give the same records as
   before; the prompt and observer hashes equal the published ones; all existing tests pass,
   three of them with a new address.
I. No request is sent when reported cost plus all open reservations plus its own reservation
   would pass the session's stop amount; the screen shows both numbers separately and up to
   date; no paid request happens before "Run test", "Send", "Try again" or "Run test again";
   no live session starts while `LIVE_ENABLED` is `False`. This is a guard under assumption
   A5; the hard cap is the credit limit the user sets on the key.
J. After a session ends in any way, also by a crash with no page open, no process it started
   is left.
