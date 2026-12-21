# Evaluation Protocol

How the experiment is run and scored. The results of the published experiment are in
[results/experiment_01/](results/experiment_01/README.md); how the system is built is in
[architecture.md](architecture.md).

## Runs

- Scenarios: SP-01, SP-02, SP-03 (`tests/agent_tests/test_scenarios.yaml`).
- States: clean, and defect on. In a defect run only the scenario's own defect is active
  (DEF-01 for SP-01, DEF-02 for SP-02, DEF-03 for SP-03; `data/injected_defects.yaml`).
- Approaches: `playwright_baseline`, `pure_agent`, `agent_with_verification`.
- Repeats: 5.
- Plan: 3 approaches x 3 scenarios x 2 states x 5 repeats = **90 runs**, 30 per approach
  (15 clean, 15 with defect). The order is shuffled with a seed stored in the manifest. Up to 3
  runs are in flight at once.
- All settings of the published experiment are in `data/scored_experiment.yaml`: model
  `z-ai/glm-5.3-flash`, observation mode image, temperature 0, step retries 0 for `pure_agent`
  and 3 for `agent_with_verification`, at most 20 agent steps and 180 s per run.

## State per run

Every run is its own process with its own folder. It builds a fresh SQLite database from the
data files, starts its own mini MES on its own port and checks that instance's identity, and
starts its own browser at the MES home page. Nothing is shared between runs and nothing is
reset, so every run starts from the same state. A supervisor outside the worker enforces the
time limit and writes a record also when the worker is killed.

A tester (script or agent) gets only the public part of a scenario: `precondition` and
`instruction`. The fields `action` and `expected` are used only by the evidence check and the
oracle.

## Verdict flow

The flow is the same for all three approaches.

1. The tester did not finish (error, step limit, deadline): `AGENT_ERROR`.
2. The required execution evidence is missing: `AGENT_ERROR` (`not_carried_out`).
3. Otherwise the judge of the approach decides: the script's assertions, the model's own
   verdict, or the oracle. The result is `PASS`, `FAIL` with one claim, or (oracle only)
   `INCONCLUSIVE`.
4. The final-state facts (database, API, rendered page) are stored for every run.

Execution evidence comes from a recorder that watches the browser from outside:

| Scenario type | Evidence required |
|---|---|
| Issue (SP-01, SP-03) | Exactly one `POST /issue` left the browser, with the scenario's part, quantity and work order. For testers that judge from the screen (`playwright_baseline`, `pure_agent`): the part was seen after the submission. |
| Inspection (SP-02) | No `POST /issue` left the browser, and the part was seen at least once. |

Oracle checks: no negative stock (INV-1); stock equals initial stock minus accepted issues
(INV-2); API equals database (INV-3); the visible warning and the API flag equal "stock below
reorder level" (INV-4a, INV-4b); one movement per accepted request (INV-5); the audit log
matches what the browser sent (INV-6); the scenario's expected values hold (EXP).

## Claims and scoring

A `FAIL` names one claim: `over_issue_accepted`, `negative_stock`, `wrong_balance`,
`low_stock_warning_missing`, `low_stock_warning_unexpected`, `movement_log_wrong` or `other`.
The scorer puts every run in one class. It uses the final-state facts and is the same for all
three approaches; it is not part of any approach's judge.

| State | Verdict | Class |
|---|---|---|
| defect on | `FAIL` whose claim counts for this defect and is true in the facts | detected |
| defect on | any other `FAIL` | unconfirmed report (the defect counts as missed) |
| defect on | `PASS` | missed |
| clean | `FAIL` | false alarm |
| clean | `PASS` | correct pass |
| any | `AGENT_ERROR` or `INCONCLUSIVE` | not completed |

## Metrics

Denominators come from the planned runs of the approach (`src/benchmark/metrics_calculator.py`).

| Metric | Definition |
|---|---|
| TCR, test completion rate | runs with `PASS` or `FAIL` / planned runs |
| DDR, defect detection recall | detected / planned defect runs |
| DRP, defect report precision | detected / all `FAIL` verdicts |
| FPR, false positive rate | false alarms / planned clean runs |
| Time | mean, standard deviation and median of `act` plus `judge`: the work the approach needs to produce its verdict. Start-up, evidence check, fact collection and teardown are stored separately. |
| Cost | mean cost per run, as reported by OpenRouter for each call. The baseline has none. |
| Human interventions | times a person had to restart or repair something during the experiment |

A metric with an empty denominator has no value.

## Eligibility for publication

The summary of an experiment says `eligible: true` only if all of this holds:

- it ran with the real model, started with `--scored`;
- the git worktree was clean at the start;
- the prompt and observer hashes equal those of the tag `agent-v1`;
- the manifest equals `data/scored_experiment.yaml` (all 90 runs, model, observation mode,
  retry settings);
- all planned runs have a verdict record;
- it was never stopped, continued, or helped by a person.

Anything else is a diagnostic result. Every `--scored` start is logged in
`reports/scored/attempts.jsonl`, so the number of attempts it took is published with the
result.

## Model (plan step 0.2)

Checked with `python -m src.llm.smoke --info-only` on 2026-11-27, from OpenRouter's public model list:

| Item | Value |
|---|---|
| Model id | `z-ai/glm-5.3-flash` |
| Input types | text, image, video |
| Price per 1M tokens | input $0.15, output $0.50 |
| JSON response format | listed as supported |

Paid probes, `python -m src.llm.smoke` on 2026-11-27 (saved in `reports/smoke/`):

| Probe | Result | Latency | Tokens in/out | Cost |
|---|---|---|---|---|
| Image (screenshot + element list, code word only in the image) | PASS, chose the right element and read the word | 1.8 s | 496 / 94 | $0.000091 |
| Text only (element list + page text) | PASS, chose the right element | 0.46 s | 127 / 19 | $0.000020 |

- The JSON response format was accepted in both probes.
- OpenRouter returns the cost of each call in its usage data.
- Decision: observation mode **image**. Written into `data/scored_experiment.yaml`.

## Development trials (plan step 5.7)

Run on 2026-12-01 with GLM-5.3 Flash in image mode, on the three development scenarios only
(DEV-01..03). The scored scenarios SP-01..03 were not run with the real model.
27 runs, run one at a time; total cost $0.0385.

| Scenario | agent_with_verification, clean | agent_with_verification, bug on | pure_agent, bug on | Steps | Act time (median) | Cost per run |
|---|---|---|---|---|---|---|
| DEV-01 over-issue | 5/5 completed, all PASS | 2/2 FAIL | 2/2 FAIL | 7 | 11.3 s | $0.0019 |
| DEV-02 low-stock check | 5/5 completed, all PASS | 2/2 FAIL | 2/2 FAIL | 2 | 3.3 s | $0.0006 |
| DEV-03 issue balance | 5/5 completed, all PASS | 2/2 FAIL | 0/2 FAIL (both PASS) | 7 | 10.7 s | $0.0020 |

- Exit check (at least 4 of 5 clean runs completed per scenario): met, 15 of 15.
- No run needed a step retry, a transport retry or a JSON re-ask.
- Finding: with DEF-03 on, the pure agent called the wrong balance correct in both runs. In one
  run it saw 6 and wrote "6, which is 12 minus 3"; in the other it reported seeing 9 when the
  page and the database showed 6. The oracle reported FAIL in both agent_with_verification runs.

Decision (2026-12-01): the prompt and the observation format were not changed after the trials.
The agent is frozen as tag `agent-v1`. Observation mode stays `image`, as in
`data/scored_experiment.yaml`.

| Frozen part | File | SHA-256 (first 16 hex digits) |
|---|---|---|
| System prompt | `src/agent/prompts.py` (`SYSTEM_PROMPT`) | `6a7580083ebce37b` |
| Observer script | `src/agent/page_script.js` | `5c609ae2c885a635` |

### Changes after the freeze (2026-12-02, before the scored experiment)

A review of the agent, benchmark and dashboard code found defects in the harness around the
agent. They were fixed before any scored run. The prompt and the observer script are unchanged
(same hashes as above), so the tag `agent-v1` stays.

- Model client: a provider error that OpenRouter delivers with HTTP 200, and a 200 body that is
  not JSON, are now retried with backoff like HTTP 5xx. Before, such a reply was treated as the
  model's answer and could end a run after one re-ask.
- Deadline: the act deadline ends with the act phase, and a result that arrives after the
  deadline does not count for an agent either (the baseline already had this rule).
- Records: a run stopped from outside keeps the cost and tokens of its ledger.
- Scoring: a low-stock-warning claim is only confirmed if the inventory page could be read.

## The scored experiment (plan step 8.1)

Run on 2026-12-02 from commit `b43c1fe`. It was the first scored attempt and the first time
the scenarios SP-01..03 were run with the real model. All 90 runs ended with a record, the
summary says `eligible: true`, and no intervention was needed. The key was searched for in the
repository, the experiment folder and `docs/results/` with `python -m src.harness.secret_scan`
and was not found.

Results and the speed measurements: [results/experiment_01/](results/experiment_01/README.md).

Changed after the experiment (same day): the benchmark runner now reports a benchmark as
`stopped` when Ctrl+C cancelled its last runs; in a narrow timing window it said `failed`.
An experiment that is not stopped does not reach that code, so the published results are not
affected. The published manifest names the commit the experiment ran from.

Changed on 2026-12-04: a run or benchmark started from the dashboard now stops itself when the
dashboard is killed and cannot stop it any more. Runs started from a terminal, as the scored
experiment was, are not touched by this. The mini MES, the prompt and the observer are
unchanged (tags `mes-v1` and `agent-v1`).

### Found and changed on 2026-12-07

- Cause of two runs without a verdict: the model's answer is limited to 600 tokens per
  request. In `SP-03-pure_agent-defect-r3` and `SP-01-agent_with_verification-defect-r5` the
  answer and its re-ask were both cut off before the JSON object (9 of 338 answers in the
  experiment reached the limit). The published numbers are unchanged; see
  [results/experiment_01/](results/experiment_01/README.md).
- A third scenario set, `demo` (`data/demo/scenarios.yaml`), holds longer workflows to show the
  agent at work. It is never scored and never part of a benchmark. Its runs get 30 steps,
  300 seconds and 1500 tokens per answer; scored and development runs keep 20 steps,
  180 seconds and 600 tokens.
- The agent keeps no notes between steps, only its last actions. A first version of the demo
  task, which asked it to collect two facts on different pages before acting, made it switch
  between those pages until the step limit (30 steps). The task was rewritten as one path.
  The scored tasks do not ask for this.

### Added on 2026-12-21: the live workspace

- `src/workspace/` and new dashboard pages let people chat with the agent and test cases with
  changed numbers ([architecture.md](architecture.md), "Live session"). Nothing of it is scored
  and no number of it belongs to the experiment.
- Unchanged: the experiment's prompt and observer (`tests/workspace/test_frozen.py` compares
  their hashes with the published ones), the scenarios, the data files, the oracle, the scoring
  and the commands `src.benchmark.runner` and `src.agent.runner`. The 18 offline benchmark runs
  and three single runs were recorded before and after the work and compared with
  `python -m src.workspace.compare`: no difference in status, class, claim, error kind, notes,
  steps or evidence.
- The workspace's agent uses its own chat prompt, up to 25 steps, 2 retries, 240 seconds and
  1500 tokens per answer. Its results say nothing about the approaches of the experiment.
- A benchmark's `inputs_hash` covers all of `src/` and `data/`, so a benchmark started after
  this date has another `inputs_hash` than the published one, although what it runs is the same.

## Limitations

- The system under test is our own mini MES on SQLite, not independent production software.
  The first plan, and the report and slides as first presented, named OpenMES on PostgreSQL
  in Docker; the team laptops (8 GB RAM, no Docker) could not run it. To limit the weakness, the mini MES has
  several pages and two ways to reach the issue form, and the defects and the claims that count
  for each defect were fixed before any agent work.
- Development and scored scenarios are the same kinds of task on the same application. The
  result says how the agent performs on unseen cases of known task types, not on unknown
  workflows.
- One model, three scenarios, three defects and five repeats per cell: 15 defect runs and 15
  clean runs per approach. Differences of one or two runs are not statistically secured.
- The interface did not change during the experiment. The baseline's known weakness (scripts
  that break when the interface changes) was therefore not measured.
- Agent run times and costs depend on the provider at the time of the experiment.
- The speed measurements were taken on one macOS machine.
