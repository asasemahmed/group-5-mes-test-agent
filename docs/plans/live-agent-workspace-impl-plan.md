# Implementation plan: live agent workspace

Companion to [live-agent-workspace-design.md](live-agent-workspace-design.md). References like
"design 5.6" point there.

Status: proposed on 21.12.2026. The review ended after four rounds without acceptance; the
findings of the last round were worked in afterwards without another review. Phase 0 is done
(21.12.2026, results in step 0.1). Phase 1 is done: the user approved the mock-up on 21.12.2026
(gate 1.3) with the wish for a more beautiful screen; the new look is described in design 4.3.
Built on 21.12.2026: phase 2 and 3, the speed control and the timing report of 4.3, phase 5 and
the documents and the comparison of phase 6 (6.1, 6.2: 21 runs, no difference). L1 has passed on
21.12.2026 (results in step 2.9) and `LIVE_ENABLED` is `True`. Open: the credit limit on the key,
which only the user can set; the paid steps L2 to L4 with the user's go-ahead; and 4.2, streaming,
which depends on L2 (`STREAM` is `False`). Added on 21.12.2026: OpenCode Go as a second provider
of the workspace (design 10.2). Its first real request passed the check on the same day: answered
in JSON, nothing charged, $0.00041 counted of $0.00181 reserved. A session with three
chat messages on GLM-5.3 Flash worked as well ($0.00165 counted). DeepSeek V4.1 Flash can be
chosen in `.env`; its first request passed the same check ($0.00044 counted of $0.00391
reserved, nothing charged). Sessions with it worked too; one test did not finish, because the
agent went back and forth between two pages. Since then it keeps its thoughts as notes within a
turn (design 6.6); that change is tested offline and not yet with the real model.

## How to read this plan

- Every step lists its files, its tests, how it is verified, and a rough size: S (up to half a
  day), M (about one day), L (about two days), for one person.
- "Offline tests" are what `python -m pytest` runs by default. They need no key and no
  internet. "Verified" means: the named tests pass and the whole offline suite still passes.
- Paid steps are marked **PAID** and named L1 to L4. Each needs the user's go-ahead on the
  day, the key in `.env` and internet. Together they cost about $0.20. They are run by hand,
  never in CI.
- Every phase ends with a program that starts and does something useful.
- Files that must not be edited in any step: everything under `src/agent/`, `src/llm/`,
  `src/harness/`, `src/mes/`, `src/oracle/`, `src/benchmark/`, `src/baseline/`; the files
  `src/claims.py`, `src/scenarios.py`, `src/main.py`, `src/config.py`, `requirements.txt`; the
  existing files under `data/`, `tests/agent_tests/`, `tests/fixtures/` and
  `docs/results/experiment_01/` (design 13). New code imports them.
- Commits are small and go to `main`, as in the first plan.

## Order and size

| Phase | Result that can be shown | Size |
|---|---|---|
| 0 Starting point | the records to compare with at the end | half a day |
| 1 Mock-up | the new main screen as a sample story the user can click through; approval | 4 days |
| 2 Live session | chat with the real agent in a browser that stays open | 9 days |
| 3 Numbers, cases, oracle | one click runs a test; change the numbers; agent and oracle side by side | 6 days |
| 4 Real time | provider probe, streaming if possible, speed control, the ten cases with the real model | 4 days |
| 5 Hardening | failures on the screen, labels on the stage, keyboard and contrast, Windows | 4 days |
| 6 Documentation and rehearsal | documents match the program; a full rehearsal | 2 days |

Inside phase 2 the steps 2.1 to 2.5 have no order among each other and can be shared by two
people. If time runs short, cut in this order: streaming (4.2, the timer stays and `STREAM` stays
`False`), the timing report's command (4.3; the numbers in `turn.json` stay and L3 then reads
them there). The ten cases,
phases 1 to 3 and step 5.4 are never cut.

## Phase 0 Before any change

### 0.1 Record the starting point (done on 21.12.2026)

- Result: commit `864fbe4` is "the commit before this work". `python -m pytest`: 425 passed,
  1 skipped, 3 deselected. The 18 offline benchmark runs (`python -m src.benchmark.runner
  --fake-llm tests/fixtures/fake_llm --repeats 1`) are in
  `reports/experiments/20261221-131437`; the three single runs (`python -m src.agent.runner
  --scenario <S> --defect on --fake-llm tests/fixtures/fake_llm/<S>.json` for SP-01, SP-02,
  SP-03) are in `reports/adhoc/SP-0<n>-agent_with_verification-defect-20261221-1314*`. The
  prompt and observer hashes are compared by `tests/workspace/test_frozen.py` (step 2.4)
  with the published `6a7580083ebce37b` and `5c609ae2c885a635`.
- These records are the "before" of step 6.2. The folder `reports/` is local and not in git;
  it must be kept until then.

## Phase 1 Mock-up of the main screen

### 1.1 The sample story (built)

- Files: `src/dashboard/mock_build.py` (design 4.6: runs the recorded answers
  `data/demo/DEMO-01.json` against a mini MES with DEF-03, offline; for every step it saves
  the browser's picture as `static/mock/f01.jpg` and so on, the target's box, the thought and
  the page's reaction; at the end the oracle's result; then two scripted chat turns, one in
  English and one in Arabic; it writes `static/mock/story.js` as a list of events in the
  format of design 5.5, with `mock_picture` in place of the video),
  `src/dashboard/static/mock/states.js` (for each state of design 4.4 a short list of events),
  `static/mock/player.js` ("Next", "Back", "Play").
- Tests: `tests/dashboard/test_mock_build.py`: the builder runs offline and its story has one
  picture and one box per browser action, the last pictures show the inventory with stock 6,
  and the story ends with agent PASS and oracle FAIL (wrong balance, 6 against 8).
- Size: M.

### 1.2 The page with the sample story (built)

- Files: `src/dashboard/templates/workspace.html`, `src/dashboard/static/workspace.css`,
  `src/dashboard/static/workspace.js`, `src/dashboard/workspace.py` (new, for now only
  `GET /mockup`), `src/dashboard/app.py` (one line that registers it).
- Build: the grid, colours, type and spacing of design 4.2 and 4.3 as CSS variables; one
  state object and one function per event type (design 5.5), the same code the real session
  will feed; top bar, test line, test setup panel, video window with the cursor drawn over it,
  status band with the signal tower and result band with the two plates and the sentence
  (design 4.2, 4.4), chat with messages, step lists, oracle cards, message field; the setup
  panel with the list of cases; light theme. `/mockup` plays the story: "Next", "Back", "Play" (events with their real
  distances in time), so the cursor moves to the right control on the right picture and the
  last steps show the stock of 6 and the oracle's FAIL. `/mockup?state=<name>` shows one
  state alone. The top bar says "Mock-up with sample data"; the chat begins with "Sample
  story with recorded and scripted answers. No model was called."
- Tests: `tests/dashboard/test_workspace_mock.py`: `/mockup` renders; every state name is
  accepted, an unknown one gives 404; the static files name no address outside 127.0.0.1.
  `tests/dashboard/test_workspace_page.py` with `tests/dashboard/conftest.py` (a fixture that
  serves `create_app` with uvicorn on a free port in a thread, and a Chromium page), at
  1280 x 720, 1440 x 900 and 1920 x 1080, for every step of the story and every state: video,
  cursor, status band, test line and message field lie inside the viewport; the document is
  not taller than the viewport; the cursor's tip lies inside the step's box scaled to the
  video; a thought of 60 words and a reason of 40 words are cut by the rule of design 4.2 and
  no other text is clipped (`scrollWidth` and `scrollHeight` against the client size); with
  the setup panel open all its fields are inside the viewport; each state shows the words of
  design 4.4; the result band shows "Agent says" and "Oracle says"; an Arabic sample message
  has the computed direction `rtl`, an English one `ltr`; with "reduce motion" no animation
  runs.
- Verified: the tests pass on macOS and in CI on Ubuntu and Windows; the page opens at
  `http://127.0.0.1:8000/mockup` without internet.
- Size: L + M.

### 1.3 Gate: the user approves the mock-up

- Files: `docs/images/workspace-mockup-1280.png`, `-1440.png`, `-1920.png` (screenshots of the
  story's steps "Acting" and "Verdict" and of the open setup panel), made with the browser
  test's page.
- Do: the user clicks through the story at the three sizes and looks at every state. What the
  user wants changed is written down, changed and shown again.
- Verified: the user says yes. The date and the agreed changes are added to the status line of
  this plan. **No step of phase 2 or later starts before that.**
- Size: S, plus the changes asked for.

## Phase 2 Live session: chat with the real agent

### 2.1 Limits, commands, events

- Files: `src/workspace/__init__.py`; `src/workspace/limits.py` (every number of design 9.1 and 10; `LIVE_ENABLED = False`;
  `STREAM = False`, `REASONING = None`, `MAX_OUTPUT_TOKENS = 1500` for now);
  `src/workspace/inbox.py` (`validate(command)`; `append(folder, command)` for the dashboard;
  `Inbox(folder).next()` returns one command or nothing and remembers its byte offset after
  each; lines are split as bytes and then decoded; ids already handed out are skipped);
  `src/workspace/events.py` (`EventWriter(folder, key)`: numbers the events, scrubs every
  string with `scrub`, flushes, raises when a line cannot be written; `read_after(folder,
  offset)` for the long poll).
- Tests: `tests/workspace/test_inbox.py`: commands come out one at a time and in order; a
  command that arrives while another is handled comes out at the next call; a half-written
  last line and a line cut in the middle of an Arabic character are left for the next read; a
  repeated id comes out once; every invalid command is refused with a reason (unknown type,
  text over 1000 characters, unknown pace, limit outside 0.01 to 2.00, `stop` or `retry`
  without a turn); a refusal names the command's id. `tests/workspace/test_events.py`: numbers without gaps; a marker key in any
  field is removed; a write error raises; `read_after` returns whole lines only and the next
  offset.
- Size: M.

### 2.2 The setup

- Files: `src/workspace/setup.py`: `seed_values()` (reads the two data files), `validate`
  (design 5.4), `merged(setup)`, `write_numbers(db_path, setup)` (design 7.2, one
  transaction), `public(setup)` (the setup without the bug), `starting_state_text(public)`,
  `test_text(public)` (design 7.3).
- Tests: `tests/workspace/test_setup.py`: every out-of-range or unknown value is refused;
  after `write_numbers` on a fresh database the mini MES's API and inventory page show the
  numbers and `initial_stock` equals `stock_qty`; a closed work order is not offered in the
  issue form and its page has no issue button; `public` has no bug; the texts contain the
  numbers.
- Size: M.

### 2.3 Model client for the session

- Files: `src/workspace/model.py`: `reserve(request_text, has_picture, prices, max_tokens)`
  (the worst case of design 10.2); the request body with `provider.max_price`; `Budget(ledger_path, limit)` with `admit(reservation)`; `ask_once(body,
  key)` (the helper thread's whole job: one HTTP request, items into a queue);
  `SessionModel.chat_json(system, user_text, image_jpeg)`, the procedure of design 10.3 on the
  main thread, with `wait(ms)` and `checkpoint()` given by the worker; the same procedure
  around a scripted model (`ScriptedTransport`, which answers from a script, checks
  `for_message` (design 14) and can delay, fail or report a cost). It reuses `build_messages`,
  `parse_json_reply`, `LLMError`, `ChatReply`, `CHAT_URL` of `src/llm/client.py` and the
  ledger functions of `src/harness/records.py`.
- Tests: `tests/workspace/test_model.py` with `httpx.MockTransport` and with the scripted
  transport: a good answer; one retry after a network error (two `call_start`, two
  `call_end`, two reservations); a re-ask after an answer that is not JSON; admission refuses
  before anything is sent; a price that is missing or 0: refused; the body carries
  `provider.max_price` with the configured prices; a reported cost above its reservation ends
  the session's paid requests with a notice; amounts are counted in whole millionths of a
  dollar; with $0.242 spent of $0.25, two requests reserving $0.004 each are both admitted,
  both cancelled, and their late costs within the reservations leave spent plus reserved at
  or below $0.25; with $0.243 spent only the first is admitted and the second never reaches
  the transport; a command "stop" that is waiting when
  `chat_json` is called, alone or behind three messages, ends the turn and the transport sees
  no request; every change of spent, reserved or the stop amount gives one `budget` event,
  also the late answer of a cancelled call while the worker is idle;
  answers without a reported cost keep their reservations and three of them in
  a row reach a small limit; an interrupted call gets `call_end` `cancelled` and keeps its
  reservation; its late answer writes one ledger line, one `budget` event, no model event and no retry, also while
  another call runs; after `close()` no thread of the client is alive; a provider error that
  echoes the key comes out without it.
- Size: L.

### 2.4 The chat agent

- Files: `src/workspace/agent.py`: `CHAT_PROMPT` (design 6.1), `build_chat_message`
  (design 6.2; arguments: conversation, public setup, message, history, error, observation),
  `parse_chat_step` (the browser actions as in `parse_step`; `reply` becomes a `Step` with
  action `done`), `ChatPlanner` (keeps the conversation and the last reply record of
  design 6.3; has `next_step(message, observation, history, error)` and `last_request_text`
  like the experiment's planner; stores every request text).
- Tests: `tests/workspace/test_agent.py`: the five rule lines R1 to R5 of `SYSTEM_PROMPT` are
  in `CHAT_PROMPT` word for word; every action parses; `reply` with verdict, without verdict
  and with `needs_user`; FAIL without a valid claim is a `PlanError`; an answer with the marker key in its thought, value or reply text is a `PlanError`; the message holds the
  user's exact text (also Arabic), the last 8 conversation entries, the starting state, the
  turn's actions and, when given, the error text; for two setups that differ only in the bug,
  with marker values in every private field, the message is byte for byte the same and holds
  no marker. `tests/workspace/test_frozen.py`: the prompt and observer hashes of the tree
  equal the published ones.
- Size: M.

### 2.5 The stage object

- Files: `src/workspace/stage.py`: class `Stage` with the four methods `run_agent` calls on a
  presenter (`clear`, `thinking`, `action`, `done`) and the `on_attempt` recorder, as
  design 5.7 says: target brought into view and bounded box lookup, a checkpoint right after
  every browser action, the audience pause in slices of
  `page.wait_for_timeout(50)` with a checkpoint in each, `result` only for attempted browser
  actions with a fresh title, the page's address at every request, the form's fields after a
  click that sent nothing.
- Tests: `tests/workspace/test_stage.py` (real page of a mini MES, as in
  `tests/agent/conftest.py`): the box of a link matches its place on the page; a reference
  that does not exist gives `box: null` within 1 s and raises nothing; with a viewport of
  1280 x 300 a link below the visible part is scrolled into view first and its box lies
  inside the picture; the page's HTML is the
  same before and after `action`; with pace 0 no wait at all happens; at Normal the
  measured pause is 1.0 s with and without a scroll (glide 0.35, hold 0.35, click 0.3; the
  100 ms picture wait comes out of the hold); a `done` attempt and an invalid
  answer emit no `result`; the `result` after a click has the new page's title; after a click
  on "Issue part" with quantity 0 the noted form state is "not valid" with the three fields.
- Size: M.

### 2.6 The session worker

- Files: `src/workspace/session.py` with `main(folder)`: read `start.json`; owner watch
  (`watch_owner`: kill the own children and exit); the fresh world of design 5.6 as one
  function; `checkpoint()` and `wait()` of design 5.1; the registration handshake of design 5.8
  before any child is started; the state "needs a fresh world" of design 5.6; the command loop with `message`,
  `apply`, `stop`, `retry`, `speed`, `limit`, `end`, a checkpoint that takes all waiting
  commands (design 5.1), the queue and the limits of design 10; one turn as
  in design 5.7 with the unchanged `run_agent`, `ChatPlanner`, `Observer(turn folder)`,
  `Actuator`, the recorder and `Stage`; `turn.json` with the times per step; the note of
  design 6.6 after every turn; `session.json` after every change; a top-level `except` that
  prints only the exception's type and scrubbed message; `finally` closes everything and
  emits `session_ended`. Mode `scripted` (from `start.json`) uses the scripted transport of
  2.3.
- Tests: `tests/workspace/conftest.py` has a fixture that starts the worker as the dashboard
  will: with the owner in the environment, and with `confirm_registration(folder)` (a function
  of `session.py` that the watch thread of 2.7 also uses) writing `registered`.
  `tests/workspace/test_session.py`, real processes, scripts under
  `tests/fixtures/workspace/` with `for_message`: a message makes the agent click through two
  pages and reply; a second message starts on the page the first ended on, with the same mini
  MES process; a plain question gives `reply` and no `action`; a message in Arabic, a
  correction and a queued message each reach the model word for word; `stop` during the model
  wait and during the pause ends the turn within 1 s, during a slowed action within the
  action's bound, and the next message works; after a `stop` sent alone during the slowed action
  the transport sees no further request; after a `stop` behind three queued messages no
  further request belongs to the stopped turn and the three queued turns run in their order;
  after an `end` behind three queued messages the transport sees no further request at all;
  a `stop` for an older turn and
  a repeated id do nothing; two identical queued messages each start a turn whose
  `turn_started` carries their own id, and a fourth queued message is refused with a notice
  that carries its id; a deadline of 3 s ends a turn whose scripted reply comes after 5 s, and that reply
  does not count; a missing element is retried and the next request holds the loop's error
  text; a scripted cost per call reaches the stop amount and nothing more is sent; while a
  scripted answer is delayed 3 s and the page repaints every 200 ms, new pictures keep
  arriving in `live/frame.jpg`; a fresh world whose page shows a blank first frame, and one whose navigation is delayed 1 s:
  `state_applied` comes only with a picture of the loaded home page; with the screencast and
  the screenshot made to fail the fresh world fails with `reset_needed`; an unreadable first
  snapshot does not fail it; events carry the merged setup with the test's part and work
  order, also for a setup without changes, and `turn_ended.ms.total`; the fresh world twice in a row: `back` stays on the home page,
  the recorder is empty, a request to the old port is aborted, a new picture arrives; the page
  is killed while the session is idle: the worker keeps taking commands, `reset_needed` is emitted
  without any command, a message gets the notice "Press Apply …", and `apply` emits
  `reset_started` and gives a working page and picture; a fresh world made to
  fail after the old one was closed (a test hook lets the mini MES start fail once): the same; the model fails right
  after a submitted form: one deduction in the database, `submitted` true, and `retry` is
  refused; `retry` after a failed turn without a form runs the message again; the same
  `retry` after an `apply` with other numbers is refused; a scripted `type` action whose value
  holds the marker key is not carried out, and afterwards the marker is in no file of the
  session folder, the mini MES's log included; the heartbeat
  file is touched during a long model wait; `end` leaves no process; killing the owner leaves
  no process within 5 s; the session folder holds the files of design 5.3; with a marker key
  in the environment and a script whose thought, reply and provider error contain the marker,
  and a worker made to crash, no file of the folder contains it (`secret_scan.scan`).
- Verified: the tests pass. The check by hand is in 2.7, through the dashboard, because a
  worker alone waits for its registration and exits.
- Size: L + L.

### 2.7 Dashboard: session job, watch thread and routes

- Files: `src/dashboard/jobs.py` (`start_session(mode, limit_usd, first_case=None)`, which makes the folder
  `<time>-<6 random hex digits>` with `exist_ok=False` before the spawn; job kind
  `session` with page `/`; the busy message names "a live session"; the watch thread with the
  registration and the clean-up of design 5.8, also called from `shutdown`; `stop(path)`
  refuses a session job unless `path` is its folder), `src/dashboard/workspace.py`
  (`GET /api/workspace`: key and prices set or not, model name, seed values, the running
  session's id and `session.json`, another busy job, for a lost session the scrubbed last log
  lines; `GET /api/session/<id>/events`, which also answers when the job has ended; `POST /session/start`,
  `POST /session/<id>/command`, `POST /session/<id>/end`, each through `checked()`, the
  command route under one lock with the id memory and the key check of design 5.4 and 12;
  `POST /session/start` refuses a live session while `limits.LIVE_ENABLED` is `False`),
  `src/dashboard/app.py` (`/` renders `workspace.html`; `/bench` renders `home.html`; the
  error pages of the job routes keep rendering `home.html`; `create_app(...,
  session_script=None)`: only with this argument, which no command line sets, a session
  starts in scripted mode), `src/dashboard/templates/base.html`, `home.html`, `run.html`,
  `results.html` and `live.html` (job kind "Live session"; a link "Workspace"; the heading
  "Benchmark and past runs"; every link named "Test bench" goes to `/bench`),
  `src/start.py` (the workspace tab is opened last).
- Tests: `tests/dashboard/test_workspace_routes.py`: one parametrised test over all POST
  routes of the app, old and new: no token, a wrong token, a foreign origin and a foreign host
  are refused; start, a command, the long poll returns its event within 0.3 s, end; an empty
  long poll returns after its wait; a command or poll with another session id is refused; two starts
  within the same second (fixed clock), the first worker made to fail at once: two different
  folders, and the second session sees no command, event or `registered` file of the first;
  two clients across "End session" and a new start: the old client's command, stop and end are
  refused and its poll gets 404; twenty commands from four threads give twenty whole lines;
  the same id twice gives one line; a session and a single run exclude each other in both
  directions; without a key or without prices `POST /session/start` is refused and starts
  nothing; with `LIVE_ENABLED` `False` a live start is refused, also from a second app object
  (a restart), while a scripted session starts; a body over 8 kB is refused; a message with the marker key is refused and is in no
  file and no response; a worker killed right after an empty waiting request began: that
  request answers `ended` within 1 s; `POST /jobs/stop` without a path and with an older
  session's path leave the running session alive, while it still stops a single run as today;
  the links on a run page, an experiment page and the stage lead to `/bench`. `tests/dashboard/test_session_cleanup.py`: the worker is killed during
  start, during a fresh world and when idle, with no page open: within 5 s the job counts as
  ended, no descendant is left and the mini MES's port is closed; a worker that never registers starts no child and exits; a worker made to hang is
  ended after a shortened heartbeat limit; the dashboard's shutdown leaves nothing.
  Existing tests: three address changes from `/` to `/bench` (design 14), nothing else.
- Verified: the new tests and the whole suite pass; by hand, a dashboard made with
  `create_app(session_script=…)` starts a scripted session that runs and ends cleanly.
- Size: L + M.

### 2.8 The page on a real session

- Files: `src/dashboard/static/workspace.js`, `workspace.html`, `workspace.css`.
- Build: on load ask `/api/workspace`, choose the state, read the events from offset 0, then
  long-poll; check the event numbers; pictures through the existing `/live-frame/sessions/<id>`;
  "Start live session", the chat field, "Send"/"Queue", "Stop" (with the turn's number),
  "End session", the money line from `budget` events ("Spent … · stops at …", "reserved"); the timer per `call_start`; the cursor from
  `action.box`; the states Starting, Your turn, Thinking, Acting, Waiting for your answer,
  Stopped, Error, Offline, Limit reached with "Raise the limit", Session lost, Live switched off, No key, Busy; the active turn kept from `turn_started` (design 5.5); `reset_started` and `reset_needed` (design 5.5); "Try again" by the rule
  of design 6.7.
- Tests: `tests/dashboard/test_workspace_page.py` (added), with `create_app(session_script=…)`
  behind the real page: after "Start live session" the video shows a picture; a typed message
  appears as a bubble, steps appear, the reply appears; an Arabic message is right to left;
  "Stop" shows the stopped state; a reload shows the same chat; a script with a retry, an
  invalid answer, a cancelled call and a queued message: the list of rendered events (the page
  keeps `n`, the time of rendering and whether the event was restored at load) equals the
  lines of `events.jsonl`, none missing, also after a reload in the middle; every event that
  was not restored at load is rendered at most 0.5 s after its `at`; with the scripted model
  held for 2 s the lamp Model is lit and the band reads "Waiting for the model" after 1 s, with
  a slowed action the lamp Browser, and the timer counts; a second page during a delayed
  `apply` shows Starting, a greyed picture and disabled controls, and after the session's page
  was killed while idle shows Error without any click; a message queued during a long scripted turn stands at the end of the chat below the running turn's steps, and a notice in the middle of a turn leaves its steps in one list; a queued message keeps its bubble through a reload
  and loses the "Queued" tag when the turn with its id starts; a late cost and a raised stop
  amount appear on an idle page and on a second page; each state shows its
  words; after a failed turn with a submitted form no "Try again" is offered.
- Size: L.

### 2.9 L1, first live chat (**PAID**, about $0.02)

- Files: `src/workspace/probe.py`, for now only `--ceiling`: one request with a
  `provider.max_price` below the model's listed price, which the provider must refuse without
  a charge, and one with the configured prices, whose reported cost must be at or below its
  reservation; `tests/workspace/test_probe.py` for both outcomes with a fake transport.
- Do, with the user's go-ahead: first `python -m src.workspace.probe --ceiling`. If the
  ceiling is not honoured, stop here; `LIVE_ENABLED` stays `False`. If it is, tell the user
  the sentence of design 10.2 (the stop is a guard; the only hard cap is the credit limit on
  the key) and look at the key's credit limit together. Only after the user's yes: a commit
  that sets `LIVE_ENABLED = True`. Then `python -m src.start`, "Start live session", then three
  messages: "Open the inventory and tell me which parts are low on stock."; "What is the
  reorder level of the temperature sensor?"; the first message again in Arabic.
- Verified: the agent acts for the first message and answers; answers the second without a
  browser action; answers the third in Arabic, displayed right to left; "Spent" equals the
  ledger's sum of reported costs; each reported cost is at or below its reservation; the price in each answer's usage is at or
  below the `max_price` that was sent; the prices in the settings are compared with the
  provider's price list; the key has a credit limit at the
  provider;
  `python -m src.harness.secret_scan reports/sessions` finds nothing. If the model does not
  keep to the answer format, the prompt wording is corrected and L1 is repeated once.
- Size: S.
- Results on 21.12.2026. Ceiling: a request that allowed a tenth of the listed price was refused
  (HTTP 404, no endpoint within the price, no charge); the one with the configured prices cost
  $0.000567 of $0.001806 reserved. The three messages:

  | Message | Requests | What happened | Time | Cost |
  |---|---|---|---|---|
  | which parts are low on stock | 2 | clicked "Inventory", named the three right parts | 5.6 s | $0.000641 |
  | reorder level of the temperature sensor | 1 | answered 4, no browser action | 1.4 s | $0.000482 |
  | the first one in Arabic | 1 | answered in Arabic, right to left, from the open page, no browser action | 6.0 s | $0.000364 |

  The page showed $0.0015, the ledger's sum. Every request cost less than its reservation ($0.0019
  to $0.0020), and the secret scan found nothing. Two of the four requests were billed at exactly
  the configured prices ($0.15 and $0.50 per million tokens), above the listed $0.042 and $0.184:
  the ceiling allows the provider's dearer endpoints. Not met: the key has no credit limit yet.

## Phase 3 Numbers, cases and the oracle

### 3.1 Expected outcome and cases

- Files: `src/workspace/expect.py` (`expected(setup)` with the reference model of
  `src/main.py`; `scenario_for(setup)`), `data/workspace/cases.yaml` (C1 to C10, design 7.4,
  without expected values), `src/workspace/cases.py` (load and validate),
  `src/dashboard/workspace.py` (`POST /api/workspace/expected`, which returns the request's
  revision number with the answer; `/api/workspace` returns the cases).
- Tests: `tests/workspace/test_expect.py`: for stock 0 to 5, quantity -1 to 6, both work order
  statuses and reorder level 0, 3, 9: `expected(setup)` equals what `MesService` without
  defects does with the same input; the ten cases load, are valid and give the "Rules expect"
  column of design 7.4; the case file has no key named `expected`.
- Size: M.

### 3.2 The oracle for a session

- Files: `src/workspace/oracle.py`: `snapshot` and `readable` (design 8.1), `evidence`
  (design 8.2, the table: only what the agent's browser did; the existing `check` for the
  first and last row, the worker's notes for the other two), `case_verdict` (design 8.2), `claim_true` (design 8.4: `scoring.claim_is_true`,
  with `expect.py` for a wrong balance in a case with a closed work order), `data_check`
  (returns the object of design 5.5: status, reason, findings) with the replay
  check REF and `mark(finding, first, before)`, the one rule of design 8.3, `lines`
  (the sentences for the cards).
- Tests: `tests/workspace/test_oracle.py`: on a real `MesService`, for each of no bug, DEF-01,
  DEF-02, DEF-03 and the grid of 3.1: the case verdict is FAIL exactly when the buggy
  service's outcome for the case's part differs from the clean service's, and the claim equals
  `choose_claim` over the rules that are broken; the named boundary cases of design 14; `claim_true` for DEF-01 with each of its three
  claims, a wrong balance with a wrong observed stock, "other", a false warning claim in C2,
  no claim, and a wrong-balance claim with a closed work order; DEF-02
  with a warning check of BELT-010 (10, level 3): case PASS, six findings "present since the
  data was set" (INV-4a and INV-4b for three parts), shown as three lines; with a running mini MES and a browser: the ten cases give the verdict of
  design 7.4 when carried out as the case says; for C3 and C4 a script that only opens the
  form, for C9 one that opens the form without clicking "Issue part" or with other fields, for
  C7 one that opens only the issue form and one that opens only the list of work orders: "No
  verdict: the test was not carried out"; C7 with the order's page seen by the agent and the
  oracle's order page or form answered with status 500: INCONCLUSIVE; two issue forms sent in one case: "No verdict: the test was not
  carried out" (never INCONCLUSIVE); two issues by chat are judged by REF; a missing
  inventory row, a page answered with status 500 (a route stub in the oracle's own browser
  context), an API answer with status 500 (a stub transport), a stopped mini MES (connection
  refused) and an API list of five parts: each INCONCLUSIVE; `src/claims.py` is not imported for writing.
- Size: L + M.

### 3.3 Cases, "Apply" and one-click start in the worker

- Files: `src/workspace/session.py` (command `case`; `apply` exists since 2.6; `start.json` with a first
  case runs it right after `session_started`; the oracle steps of design 5.7; the precedence
  table of design 6.3; the conversation note "the data was reset"), `src/dashboard/jobs.py`
  and `workspace.py` (`POST /session/start` accepts a validated first case).
- Tests: `tests/workspace/test_session.py` (added), one script per case under
  `tests/fixtures/workspace/`: C2 ends with agent PASS and oracle FAIL, wrong balance,
  observed 6; each of the ten cases ends with the verdict of design 7.4; C2, C5 and C1 one
  after the other in one session each get their own verdict (the recorder of the earlier case
  plays no part); after `apply` with stock 3 the next chat message meets stock 3; under DEF-03 a
  chat message that issues, then one that only opens the inventory, then another issue: the
  wrong balance is "new in this turn", then "from an earlier turn", then "changed in this
  turn" with both values; the same first issue with the oracle's API read made to fail once,
  then a readable inspection: "first seen now; the check before could not be read"; a first
  snapshot that could not be read: the same mark; a successful check after the issue, then an
  inspection whose check fails, then a third inspection: "seen at an earlier check"; a case whose
  script replies at once ends with "Agent says PASS" and "No verdict: the test was not carried
  out"; a case whose script asks a question ends with "Agent gave no verdict"; a stopped case
  ends with "No verdict" and a data check; `apply` during a turn is refused with a notice; a
  session started with a first case runs it without any further command.
- Size: L.

### 3.4 Test line, setup panel, result band and cards on the page

- Files: `src/dashboard/static/workspace.js`, `workspace.html`, `workspace.css`.
- Build: the test line and the setup panel with all fields; "Rules expect" from the server
  with the revision rule; "Apply", "Run test", "Reset to seed data"; on the Ready screen "Run
  test" posts `/session/start` with the selected case; the result band; the oracle card, the
  data card and the "No verdict" card; the state Oracle checking; "Run test again (fresh
  data)" after a failed case.
- Tests: `tests/dashboard/test_workspace_page.py` (added), scripted sessions: from Ready, one
  click on "Run test" and nothing else ends with "Agent says PASS" and "Oracle says FAIL" in
  the result band; "Start live session" and then a message also works; in the page, each of
  stock, reorder level, quantity, work order status and bug is changed in turn, "Run test" is
  clicked, and the value is found in the running mini MES (its API or page) and in the
  verdict; changing a number marks the case "Custom"; with a server made to answer the first
  expected-outcome request after the second, the screen shows the second; with the oracle held for 2 s the
  lamp Oracle is lit and the band reads "Reading the database, the API and the page" after
  1 s; the result band's sentence for each row of the table in design 4.2 (a true claim, an untrue claim, two PASS on a part DEF-02 does not touch, no verdict); a message queued during C2: the result band and "Run test again" are those of the case, the queued message runs as a chat turn afterwards, the same after a reload; C1, whose setup changes nothing, shows its numbers; an unreadable data check, first snapshot and after a turn, shows "The data could not be read" on the card; the panel cannot be
  opened while the agent works; the layout tests of 1.2 hold with a real scripted session.
- Size: L.

## Phase 4 Real time

### 4.1 L2, probe of the provider features (**PAID**, about $0.003)

- Files: `src/workspace/probe.py` (added): `--info-only` prints the model's listed parameters from
  OpenRouter's public model list (free); without the flag it sends the three requests of
  design 9.2 on a stored observation and prints, per request: accepted or not, time to the
  first piece, total time, output tokens, cost reported or not and not above its reservation,
  valid JSON or not. The table is saved under `reports/probe/`. (`--ceiling` exists since
  2.9.)
- Tests: `tests/workspace/test_probe.py` (added): with a fake transport the table is built for
  "accepted", "refused" and "no usage in the stream".
- Verified: the free part first; then, with the user's go-ahead, the paid part once. The
  decisions for A1, A2, A3 and A5 are written into this plan's status line; `REASONING` and
  `MAX_OUTPUT_TOKENS` into `src/workspace/limits.py`. `STREAM` is not set here: it becomes
  `True` only at the end of 4.2.
- Size: M.

### 4.2 Streaming (only if A1 and A2 hold)

- Files: `src/workspace/model.py` (`ask_once` reads the stream and puts the pieces into the
  queue; the main thread cuts the thought out of the growing text and emits `call_delta`; a
  refused stream is sent again plainly as a new request), `src/dashboard/static/workspace.js`
  (the thought grows in the status band).
- Tests: `tests/workspace/test_model.py` (added): pieces arrive in order and give the same
  answer as the plain request; usage is read from the last piece; an error piece ends the call
  as `failed`; the plain repeat has its own reservation and `call_start`; "Stop" between two
  pieces ends the call and later pieces produce no event.
- Verified: the tests pass; only then `STREAM = True` is committed. If A1 or A2 does not
  hold, or the step is cut, `STREAM` stays `False` and the status line says so.
- Size: M.

### 4.3 Speed control and the timing report

- Files: `src/dashboard/static/workspace.js` (the control "Slow", "Normal", "Fast"; "11 steps
  · 38 s" in the result band), `src/workspace/timing.py` (the table of design 9.3).
- Tests: `tests/workspace/test_session.py` (added): at Normal the deliberate wait per step is
  at most 1.0 s and at Fast at most 0.4 s (from `turn.json`; the budget of design 9.1); `speed` during a turn changes
  the following steps. `tests/workspace/test_timing.py`: the report of a stored session.
- Size: M.

### 4.4 L3, the ten cases with the real model and the final settings (**PAID**, about $0.12)

- Needs: 4.1 decided, 4.2 done or skipped. The settings are frozen for this step.
- Do, with the user's go-ahead: C1 to C10 once each from the Ready screen or with "Run test",
  then C2 four more times, at "Normal". If at most five of the ten cases were not carried out
  or ended in an error, each of those is run once more. If more than five did, the step stops
  there and the user decides how to go on.
- Verified: a table with a line per run: settings, steps, model time, total time, cost,
  agent's verdict, oracle's verdict, evidence. Expected: the oracle's verdict equals
  design 7.4 in every run that was carried out. How often agent and oracle differ on C2 is
  counted and written down as it is; the prompt is not changed to move that count.
  `python -m src.workspace.timing` (or, if that command was cut, the `ms` numbers in each
  `turn.json`) shows the deliberate wait at or below 1.0 s per step; the
  model's time per step is written next to the numbers of the run of 08.12.2026 (design 2).
- If a case fails both of its runs and lowered reasoning or streaming is on: the settings go
  back to today's and, with a second go-ahead (about $0.10), the whole matrix is run again
  with them. Only the table of the settings that ship is reported; the other is kept as a
  note. A case that fails twice with the shipped settings is taken out of the ready list, the
  reason goes into `docs/demo.md`, and a replacement of the same kind (design 17 E) is
  written and run (its own go-ahead) before criterion E counts as met.
- Size: M.

## Phase 5 Hardening

### 5.1 Failures on the screen

- Files: `src/dashboard/static/workspace.js`, `src/dashboard/workspace.py`,
  `src/workspace/session.py`.
- Build: "Session lost" with the scrubbed last log lines, shown as soon as the waiting request
  answers `ended`; the idle and age
  endings with their sentence; the note "Your messages are sent to the model provider."
- Tests: `tests/dashboard/test_workspace_page.py` (added): each state is reached with a
  scripted session or a killed worker and shows its words; a killed worker's page shows
  "Session lost" within 3 s without a reload. `tests/workspace/test_session.py` (added): idle
  end and age end with shortened limits.
- Size: M.

### 5.2 The stage says what it shows

- Files: `src/dashboard/store.py` (`live()` and `run()` add `kind` from the run's
  `spec.json`; `run()` rewrites the demo note by kind, design 11), `src/dashboard/templates/live.html` (neutral title, flag and image text; the
  `data-path` attribute and the script's address stay), `run.html` (the button "Open the
  stage"), `home.html` (the checkbox "Demo: watch it on the stage, slowed down"), `src/dashboard/static/live.js`,
  `live.css` (flag and band by `kind`), `src/dashboard/static/workspace.js` (the button "Play
  the recorded run (replay)": ends an open session, posts `/jobs/run` with `scenario=DEMO-01`,
  `approach=agent_with_verification`, `defect=on`, `fake=on`, `demo=on`, opens the stage).
- Tests: `tests/dashboard/test_stage_labels.py`: the rendered template contains no "Live";
  `Store.live` gives `recorded` for a `fake_llm` under `data/demo/`, `scripted` for
  `tests/fixtures/fake_llm/SP-01.json`, `script` for the baseline, `live` for a spec without
  `fake_llm`, `unknown` for a missing or broken `spec.json`; a real replayed run (DEMO-01 with recorded
  answers, run in the test): its whole details page, notes included, contains neither "shown
  live" nor "live stage", and shows "replay of a recorded run"; `/bench` does not contain
  "watch it live"; in a browser each kind shows its flag at the first event and at the end, and
  only `live` shows "Live"; in the No key state the workspace button starts the replay, lands
  on the stage, and the run ends with model PASS and oracle FAIL.
- Verified: the tests pass; `python -m src.start --demo` still works.
- Size: M.

### 5.3 Keyboard, contrast, reduced motion

- Files: `src/dashboard/static/workspace.css`, `workspace.js`. The dark theme and its switch
  exist since phase 1 (`test_the_dark_theme_is_kept`); this step checks them, it does not
  build them.
- Build: Enter sends, Shift+Enter makes a new line; visible focus on every control; contrast
  of text at least 4.5 to 1 in both themes, corrected where it is not.
- Tests: `tests/dashboard/test_workspace_page.py` (added): Enter sends; every control can be
  reached with the keyboard; the contrast is computed from the CSS variables of both themes.
- Size: S.

### 5.4 Windows and CI

- Files: `tests/dashboard/test_session_cleanup.py` (added, skipped where
  `sys.executable` is not a launcher): in the Windows virtual environment job the launcher is
  killed alone, then in a second run the interpreter alone; each time, within 5 s, worker,
  browser and mini MES are gone and the port is closed.
- Do: run the whole suite in CI on Ubuntu, Windows and the Windows virtual environment job
  (`.github/workflows/benchmark.yml` already runs `python -m pytest`).
- Verified: all jobs are green.
- Size: M.

## Phase 6 Documentation and rehearsal

### 6.1 Documents

- Files: `docs/architecture.md` (a section "Live session" with the process picture and a
  walk-through of `src/workspace/` file by file), `docs/demo.md` (the talk with the workspace:
  start, the cases to show, what to say, what to do when something goes differently; the
  measured numbers of L1 to L3; the advice to use 1440 x 900 or more and to set a credit
  limit on the key at the provider, which is the only hard cap; what "stops at" means and on which assumption it rests), `docs/run.md` and `README.md` (the workspace is what
  `python -m src.start` opens; `/bench`; the replay), `docs/evaluation_protocol.md` (a dated
  note: what was added, that prompt, observer, scenarios, data and both commands are
  unchanged, and the note about `inputs_hash` of design 13).
- Verified: every command in the documents was run once as written.
- Size: M.

### 6.2 Nothing frozen was touched

- Files: `src/workspace/compare.py` (`normal(record)`: status, class from
  `src.benchmark.scoring.classify`, claim, error kind, notes and evidence, with the evidence's
  submissions and sightings in their order but without their `time`; no experiment id, run
  id, folder name or timing; `compare(before_folder, after_folder)` pairs benchmark runs by
  scenario, approach, defect state and repeat and prints every difference),
  `tests/workspace/test_compare.py` (two offline single runs of the unchanged code compare
  equal; a changed claim, a missing run and a reordered submission are reported).
- Do: `git diff --stat 864fbe4 -- src/agent src/llm src/harness src/mes src/oracle
  src/benchmark src/baseline src/claims.py src/scenarios.py src/main.py src/config.py
  requirements.txt tests/agent_tests tests/baseline_playwright tests/fixtures data
  docs/results/experiment_01` prints only new files under `data/workspace/` and
  `tests/fixtures/workspace/`. Run the two commands of step 0.1 again and
  `python -m src.workspace.compare` against the folders named there: no difference in any of
  the 18 benchmark runs and the three single runs. `tests/workspace/test_frozen.py` passes.
- Verified: all three.
- Size: S.

### 6.3 L4, rehearsal (**PAID**, about $0.05)

- Do, with the user's go-ahead, on the presentation laptop with the projector's resolution:
  the whole talk once: the key's credit limit at the provider is looked at; start, one click on "Run test" (C2), C1, a changed number, a self-built
  case, two chat messages (one Arabic), "Stop" once, "End session"; then the replay without
  internet.
- Verified: a checklist in `docs/demo.md` is ticked; the total cost is noted; the key is
  searched for with `python -m src.harness.secret_scan reports docs` and not found.
- Size: S.

## Paid steps at a glance

| Step | What | About |
|---|---|---|
| L1 (2.9) | the price ceiling check, then three chat messages, one in Arabic | $0.02 |
| L2 (4.1) | probe of streaming, reasoning and reported cost | $0.003 |
| L3 (4.4) | ten cases once, C2 four more times, up to five repeats, with the candidate settings | $0.12 |
| L4 (6.3) | rehearsal | $0.05 |

About $0.20 in total. A second full matrix after switching the settings back would add about
$0.10 and needs its own go-ahead. Estimates come from the last live run: $0.0067 for 12 model calls
(design 2).

## Acceptance criteria and where they are verified

| Criterion (design 17) | Steps |
|---|---|
| A one command; one click starts a live test; "Live" only when live, on every page | 2.7, 3.3, 3.4, 5.2, L4 |
| B everything visible and unclipped at 1280 x 720 and 1440 x 900 | 1.2, 3.4 |
| C chat: the user's words reach the model; act, answer, continue, plain question | 2.4, 2.6, 2.8, L1 |
| D each number and the bug reach the next test; the verdict right for every combination | 2.2, 3.2, 3.3, 3.4 |
| E ten ready cases; a verdict only for a test that was carried out | 3.1, 3.2, 3.3, L3 |
| F every event on screen within 0.5 s, none lost; who is waited for | 2.1, 2.8, 3.4, 4.3 |
| G offline tests with a scripted model; paid steps separate | every step; L1 to L4 |
| H benchmark and commands give the same records in normal form | 0.1, 2.4 (`test_frozen`), 6.2 |
| I no request past the stop amount (a guard under assumption A5); both numbers shown up to date; no request before a click; no live session while `LIVE_ENABLED` is `False`; the hard cap is the credit limit on the key | 2.3, 2.6, 2.7, 2.8, L1, L4 |
| J no process left after any ending | 2.6, 2.7, 5.4 |
