# Experiment 01: the published experiment

Run on 2026-12-02 with `python -m src.benchmark.runner --scored`.

| Item | Value |
|---|---|
| Runs | 90 = 3 approaches x 3 scenarios x 2 states x 5 repeats |
| Model | `z-ai/glm-5.3-flash` through OpenRouter, image mode, temperature 0 |
| Code | commit `b43c1fe`, agent as in tag `agent-v1` |
| Machine | Apple M2, 8 GB RAM, macOS 27.2, Python 3.11 |
| Runs in parallel | 3 |
| Wall-clock time | 4 min 9 s |
| Model calls, cost | 338 calls, $0.080 in total |
| Scored attempts needed | 1 (this one), 0 human interventions |
| Eligible for publication | yes |

Files in this folder: `summary.json` (metrics), `results.csv` (one row per run),
`experiment.json` (manifest with all settings and hashes), `attempts.jsonl` (every scored
start), `speed.json` (speed measurements). The definitions are in
[../../evaluation_protocol.md](../../evaluation_protocol.md).

## Metrics

30 runs per approach: 15 on a clean MES and 15 with the scenario's defect switched on.

| Approach | TCR | DDR | DRP | FPR | Time, median | Time, mean ± sd | Cost per run | Interventions |
|---|---|---|---|---|---|---|---|---|
| Playwright baseline | 100 % | 100 % | 100 % | 0 % | 0.27 s | 0.22 ± 0.08 s | none | 0 |
| Pure agent | 93.3 % | 80.0 % | 100 % | 0 % | 9.6 s | 9.4 ± 4.7 s | $0.0012 | 0 |
| Agent with verification | 96.7 % | 93.3 % | 100 % | 0 % | 10.2 s | 10.5 ± 4.7 s | $0.0014 | 0 |

TCR: runs that ended with `PASS` or `FAIL`. DDR: defects detected. DRP: `FAIL` reports that
were right. FPR: false alarms on clean runs. Time is act plus judge over the completed runs.

## Outcomes

| Approach | Detected | Missed | Unconfirmed report | False alarm | Correct pass | Not completed |
|---|---|---|---|---|---|---|
| Playwright baseline | 15 | 0 | 0 | 0 | 15 | 0 |
| Pure agent | 12 | 1 | 0 | 0 | 15 | 2 |
| Agent with verification | 14 | 0 | 0 | 0 | 15 | 1 |

Per scenario, completed runs (median time, median number of agent steps, mean cost):

| Scenario | Baseline | Pure agent | Agent with verification |
|---|---|---|---|
| SP-01 insufficient stock | 0.27 s | 11.4 s, 7 steps, $0.0015 | 13.2 s, 7 steps, $0.0019 |
| SP-02 low-stock warning | 0.11 s | 4.7 s, 2 steps, $0.0005 | 5.7 s, 3 steps, $0.0007 |
| SP-03 stock balance | 0.27 s | 10.5 s, 7 steps, $0.0017 | 11.4 s, 7 steps, $0.0018 |

## What happened in the four runs that were not right

All four are runs with the defect switched on. No clean run failed in any approach.

| Run | Result | What happened |
|---|---|---|
| `SP-03-pure_agent-defect-r4` | `PASS`, defect missed | The model opened the inventory, read the stock as 6 and reported it as correct: "BELT-010 now shows stock 6, which is exactly 10 minus the issued 2". The oracle found the wrong balance in the same run. |
| `SP-03-pure_agent-defect-r5` | `AGENT_ERROR` | At step 5 the model put its action inside a second `action` object. That is not a valid answer; the pure agent has no step retry, so the run ended before the form was submitted. |
| `SP-03-pure_agent-defect-r3` | `AGENT_ERROR` | After submitting, the model's answer contained no JSON object, also after the one re-ask. The run ended before a verdict. Both answers were cut off at the 600-token limit (found later, see below). |
| `SP-01-agent_with_verification-defect-r5` | `AGENT_ERROR` | Same as above: no JSON object twice at the last step, both answers cut off at the 600-token limit. |

## Observations

- The scripted baseline found every defect and was roughly 40 times faster than the agent. On
  an interface that does not change, with assertions written by someone who knows the rules,
  that is the expected result.
- Both agent variants completed every clean run correctly and raised no false alarm.
- Every `FAIL` the agents reported was confirmed by the final state (DRP 100 %).
- In the 29 completed runs with verification, the model's own verdict and the oracle agreed
  every time. The one wrong model verdict of the experiment happened in a pure-agent run,
  where nothing checks it. The same kind of error (a wrong subtraction accepted as correct)
  was seen in the development trials.
- The step retries of the verification variant were never used (0 of 173 model calls needed
  one). The JSON re-ask was used 7 times over both variants and failed twice. An answer
  without JSON is not covered by the step retries, so it ends a run in both variants.
- With 15 defect runs per approach, the gap between 12 and 14 detected defects is two runs.
  It shows a direction, not a statistically secured difference.
- Found later (2026-12-07), from the usage records of the run folders: every request lets the
  model answer with at most 600 tokens. 9 of the 338 answers reached that limit and were cut
  off, mostly before their JSON object. One such answer is repaired by the re-ask; in the two
  `AGENT_ERROR` runs above, the answer and its re-ask were both cut off. So these two failures
  come from the answer limit, not from the model ignoring the format. A higher limit would
  probably have prevented them. The published results stay as they are, with the limit they
  were measured with.

## Speed

Measured on the machine above; details in `speed.json`.

| Item | Target | Measured | Statistic | Runs in parallel |
|---|---|---|---|---|
| Mini MES page (`/inventory`, `/issue`) | under 50 ms | 0.8 ms | median of 50 requests | 1 |
| Run start-up | under 3 s | 0.51 s | median of 30 baseline runs | 1 |
| Baseline run, end to end | under 5 s | 1.09 s | median of 30 runs | 3 |
| Agent run, act plus judge | under 45 s | 9.6 s and 10.2 s | median of completed runs | 3 |
| Full benchmark of 90 runs | under 20 min | 4 min 9 s | one measurement | 3 |

### On Windows

The three targets that need no model were also measured on Windows, on a machine that GitHub
provides for CI (`windows-latest`, Python 3.11.9), on 2026-12-04 with
`python -m src.harness.measure_speed`. Raw result: `speed_windows_runner.json`.

| Item | Target | Measured | Statistic | Runs in parallel |
|---|---|---|---|---|
| Mini MES page (`/inventory`, `/issue`) | under 50 ms | 2.1 ms | median of 50 requests | 1 |
| Run start-up | under 3 s | 1.45 s | median of 30 baseline runs | 1 |
| Baseline run, end to end | under 5 s | 2.18 s | median of 30 runs | 1 |

The agent run and the full benchmark need the real model and were measured on the Mac only.
A measurement on the team's Windows laptop is part of
[the final check](../../windows_final_check.md).
