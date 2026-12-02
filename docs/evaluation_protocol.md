# Evaluation Protocol

- Scenarios: SP-01, SP-02, SP-03 (`tests/agent_tests/test_scenarios.yaml`).
- Injected defects: `data/injected_defects.yaml`.
- Approaches: Playwright baseline, pure agent, agent with verification and self-correction.
- Metrics: TCR, DDR, DRP, FPR, run time, token cost, human interventions (`src/benchmark/metrics_calculator.py`).

TODO: number of runs per scenario and how the MES is reset between runs.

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
