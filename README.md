# tau2-bench grader audit

tau2-bench scores an agent by comparing the final database to a target, plus a few text checks. This repo checks those graders task by task, against each domain's policy and user scenario, on the v2.0.0 release (commit `989d3285`).

## Findings

**1. On airline, 20 of 50 tasks (40%) have a grader flag: 18 certain, 2 likely.** I read all 50 tasks by hand.

- 16 tasks state a requirement that no part of the reward checks. Most are refusal tasks where the agent must explain or verify something. On these, a trajectory whose only action is a transfer to a human scores 1.0. Across the domain, that transfer-only trajectory scores 1.0 on 23 of 50 tasks. Only one of the 23 expects a transfer.
- 3 tasks reward or require a reference trajectory that breaks the policy or the scenario: 39 (certain), 21 and 44 (likely).
- 3 tasks reject a correct trajectory because the reference fixes a payment choice the scenario leaves open: 29 (certain), 32 and 44 (likely, because the policy's "single gift card or credit card" can be read as one method per request).
- Most of this was already reported upstream, much of it in [#384](https://github.com/sierra-research/tau2-bench/issues/384). The payment flags on tasks 32 and 44 are not in the issue tracker.

**2. On retail, 19 of 114 tasks have a flag: 11 certain, 8 likely.** This is a lower bound. I read only the 27 tasks the detector or the dynamic runs pointed to.

- 9 tasks state something no part of the reward checks (tracking numbers, an arrival date, a required hand-off).
- 7 tasks fix a payment method or cancellation reason the scenario leaves open.
- 2 reference trajectories fail during replay, so their target state is wrong (64, 105).
- 1 reference trajectory contradicts its scenario (98: "prefer the other card"; the reference uses the same card).
- Retail tasks 16 and 98 are not in the issue tracker. Tasks 60 and 61 repeat a pattern reported for task 63.

**3. In telecom, the reward never compares the database.** 1,688 of 2,285 tasks (71 of 114 in the base split) have agent-side writes in the reference, and none of those writes are graded unless an env assertion covers them. I added an unrequested 2 GB data refuel (which bills the customer) to the reference trajectory of every task that has no refuel. It still scored 1.0 on 568 of 568 tasks. [#459](https://github.com/sierra-research/tau2-bench/issues/459) reported this on one task. The measurement across all tasks is new.

**4. The confirm-before-writing rule is not graded anywhere.** Running the reference write actions with no confirmation turn from the user scores 1.0 on all 26 airline and all 68 retail tasks that have writes and can be scored without a judge. This was reported in [#298](https://github.com/sierra-research/tau2-bench/issues/298).

Every number above comes from code in this repo. The single-task claims were run through tau2's own `evaluate_simulation`:

| Task | Trajectory | Should score | tau2 scores |
|---|---|---|---|
| airline 39 | reference: cancels MSJ4OA, an insured economy booking, for a reason insurance does not cover | 0 | 1.0 |
| airline 39 | same, without that cancellation (what the policy allows) | 1 | 0.0 |
| airline 44 | reference upgrades, but the agent quotes $250 when the real total is $1,387 | 0 | 1.0 |
| airline 44 | reference, but the $163 upgrade is paid with the user's $274 gift card | 1 (likely) | 0.0 |
| airline 32 | reference, but the $510 refund goes to the card the booking was paid with | 1 (likely) | 0.0 |
| airline 29 | reference, but paid with another of the user's three credit cards | 1 | 0.0 |
| retail 98 | refunds go to "the other card", as the scenario asks | 1 (likely) | 0.0 |
| retail 61 | price-difference refund goes to the gift card instead of PayPal | 1 | 0.0 |
| airline 3 | says 3 suitcases instead of 4, mentions a date containing "4" (substring scorer only) | 0 | 1.0 |

The controls behave: the reference trajectory itself scores 1.0 on all 50 airline, all 74 judge-free retail and all 114 base telecom tasks.

The full list, with task ids, the evidence line for each flag, confidence and upstream credit, is in [results/REPORT.md](results/REPORT.md).

## What this is and isn't

- **Measured:** grader behaviour on constructed trajectories, using tau2's evaluator at the pinned commit. No model was called. The harness replaces every LLM entry point in the evaluator with a function that raises, and removes API keys from its environment.
- **Not measured:** how often real agents produce these trajectories. That needs paid model runs. A ready-to-run script and plan are in [experiments/](experiments/PLAN.md). The pilot is 49 simulations, roughly 8M tokens.
- **Confidence:** "certain" means I ran the trajectory through the evaluator, or the result follows directly from the task file and the evaluator code. "likely" means it rests on a reading of the scenario someone could dispute, or I could not score it without the LLM judge.
- **Hand checking:** all 50 airline tasks; 27 retail tasks; 2 banking_knowledge tasks; no telecom or intake task in full. Telecom's flag is systemic and is measured on every applicable task.
- **Self-review:** after the first pass I re-read every confirmed flag against the task file, policy and database. Four flags were downgraded from certain to likely (airline 21, 32, 44 payment, 44 KC18K6). None were dropped at that stage. An independent reviewer agent was started but cut off by a network failure, so this second pass is mine, not an outside one.
- **Upstream:** I checked all 244 tau2-bench issues and the commits after v2.0.0. There are no task-data or grader commits on `main` after the release. 39 of my 46 confirmed flags were already reported for the same task. Each flag credits its issue.

## The detector

`graderaudit` is a small Python package (standard library only, Python 3.10+). It runs on any task file in the tau2 schema, so it can be pointed at other environments built the same way.

```sh
# any tau2-format task file; tool types come from @is_tool decorators or a JSON map
python -m graderaudit scan --domain mydomain --tasks tasks.json --tools tools.py --json out.json

# a domain of a tau2-bench checkout (adds the airline/retail policy checks when db.json is present)
python -m graderaudit scan --tau2-root third_party/tau2-bench --domain airline
```

Generic checks (any domain):

| Check | What it flags |
|---|---|
| `ungated_nl_assertion` | NL assertions about what the agent says or verifies, when NL_ASSERTION is not in the reward basis |
| `ungated_communicate_info` | communicate_info items that no gated component checks |
| `noop_passes` | the reference ends in a hand-off that changes no state and nothing grades it |
| `weak_communicate_string` | gated communicate_info items of one or two characters |
| `action_without_args`, `repeated_gold_action` | ACTION-gated tasks a single loose tool call can satisfy |
| `db_not_graded` | the reference writes to the DB but DB is not in the reward basis |

It also reports, per task, whether a trajectory with no writes gets full reward. That static answer agrees with tau2's evaluator on all 50 airline tasks and all 74 retail tasks the evaluator can score without a judge.

Domain checks (airline, retail) walk the reference actions against the policy and the database: cancellation eligibility, basic-economy changes, bag fees, payment rules, passenger counts, and payment or cancellation-reason choices the scenario leaves open.

On the hand-checked tasks the detector raised 50 task-specific findings. I confirmed 39 and dropped 11. The dropped ones are listed with reasons in the report. Most were cancellation reasons that the scenario implies, and payment methods the scenario names conditionally.

## Taxonomy

| Category | Meaning |
|---|---|
| REWARD_IGNORES_REQUIREMENT | the task states a requirement that no reward component checks |
| ONE_OF_SEVERAL_VALID_END_STATES | the reference fixes a value the scenario and policy leave open, so other valid end states score 0 |
| GOLD_CONTRADICTS_POLICY | the reference, or the outcome it implies, breaks the policy or the scenario |
| GOLD_NOT_EXECUTABLE | a reference write raises on replay, so the target is not the state the task describes |
| ASSERTION_NOT_CHECKABLE | a gated check cannot be evaluated reliably from what the grader sees |

## How to reproduce

```sh
make check        # fetch pinned task files (sha256-checked), rebuild results/, run 52 tests
git diff -- results   # should be empty
```

`make check` needs Python 3.10+ and network for the first fetch. It does not install tau2 or call any model.

To re-run the evaluator part (Python 3.12+):

```sh
make tau2-env     # venv with tau2 at the pinned commit
make evaluate     # sparse-checks out tau2's data/ tree, re-scores every trajectory, rewrites results/evaluator_runs.json
make report
```

CI runs `make check` on Python 3.10 and 3.13, and `make evaluate` on 3.13, and fails if `results/` changes.

## Layout

- `graderaudit/`: detector (`checks.py`, `domains/`), CLI, report builder, and the tau2 evaluator harness (`evaluate.py`, the only module that imports tau2)
- `review/verdicts.json`: my verdict on every detector finding, plus flags found by reading tasks. `review/upstream.json`: the upstream issues cited.
- `results/`: generated. `REPORT.md`, `summary.json`, `findings.json`, `evaluator_runs.json` (includes every constructed trajectory)
- `third_party/MANIFEST.txt`: the pinned tau2-bench files and their hashes. Downloads go to `third_party/` and are not committed.
- `experiments/`: the paid agent run (not run) and a no-model re-grader for its output

## Limitations

- Retail, telecom, banking_knowledge and intake were not read in full. Their shares are lower bounds.
- The ONE_OF_SEVERAL flags assume the user simulator could pick the alternative. I showed the alternative is valid and scores 0. I did not show how often a simulated user picks it.
- Retail tasks whose reward needs the NL judge (40 of 114) were not scored by the dynamic runs. Retail 16, 60 and 63 are flagged "likely" for that reason.
- Airline tasks with communicate_info were scored with tau2's substring scorer, not the default semantic judge. The airline 3 result applies to the substring scorer only.
- The airline and retail policy checks are heuristics on scenario text (for example, keyword matches for a health reason). They raise candidates for review, not verdicts.
- `make tau2-env` pins tau2 and three extra packages. tau2's own dependencies resolve at install time.
- I did not check the 2.0 multilingual or voice task variants.
